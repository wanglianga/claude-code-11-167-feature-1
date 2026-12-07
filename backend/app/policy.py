"""公司立场 / 三风险事实核对 / 依赖绑定范围引擎（纯函数，无 IO）。

本题采用的偏离审批组织（二选一，本实现只实现这一套）：

**依赖绑定的有限许可（dependency-bound scope）**
- 公司立场（管理员设定的虚构立场）：预付款 ≤ 合同总价 30%；责任上限 ≤ 总价 1 倍；
  保修 ≤ 12 个月。超过任一项即构成偏离，须由**对应岗位**负责人批准例外。
- 批准不是“某条原文的一次性通过记录”，而是绑定到「此合同 + 该风险的确认事实及其
  全部依赖」的**适用范围**：范围显式写明币种、上限、期间与不可移用的条款组合
  （稳定条款 id + 正文哈希 + 显式引用闭包 + 变量身份/单位/币种）。
- 联系人等与三风险依赖闭包无关的改动：结构指纹不变，只需一次 3 分钟依赖复核即可
  沿原批准范围；系统会真实记录专家任务与被保留的批准依据。
- 总价、责任定义、排除项、显式引用或变量单位/币种变化都会改变依赖闭包：旧范围
  指纹失配或上限不再覆盖当前事实，门禁必须阻断并要求重新取得该风险的例外/改约。
- 不同风险的批准互不挪用：保修批准永远不能替责任上限放行。

事实口径（题目硬性约束）：
- 商务事实只来自**已确认的金额/币种/比例/月数变量**与**显式条款引用**，不做自然
  语言自动读合同；正文数字仅在“与同一子句中经标记引用的确认变量同维数”时做
  确定性比对，发现冲突只列问题，绝不挑较有利的一边计算。
- 缺金额/单位/依赖（如跨币种且无明确换算约定）时状态为 pending_supplement /
  unverifiable_currency，保留“待补”，绝不默认 0 或默认 1 倍。
- 所有阈值、岗位、专家工时均为本虚构公司的演示设定，不解释真实法律效力。
"""

from __future__ import annotations

import hashlib
import re
from typing import Any

from . import protocol as P

ENGINE_VERSION = "cc-deviation-policy/1.0"
POLICY_VERSION = "company-stance-2026-12-v1"

RISK_ADVANCE = "advance_ratio"        # 预付款比例
RISK_LIABILITY = "liability_multiple"  # 责任上限 / 合同总价倍数
RISK_WARRANTY = "warranty_months"     # 保修期限（月）
RISK_KEYS = (RISK_ADVANCE, RISK_LIABILITY, RISK_WARRANTY)

# 每个风险对应的审批岗位（不同岗位）与真实专家复核工时（分钟）。
EXPERT_REVIEW_MINUTES = 10   # 全风险表送相关专家：每位专家一次完整审阅 10 分钟
DEPENDENCY_RECHECK_MINUTES = 3  # 依赖闭包核对（无关改动沿原范围）

# 虚构公司立场默认值（管理员可在“公司立场”页调整；调整写入审计并改变策略版本指纹）。
DEFAULT_POLICY: dict[str, dict[str, Any]] = {
    RISK_ADVANCE: {
        "risk_key": RISK_ADVANCE,
        "title": "预付款比例",
        "metric": "ratio",
        "limit": 0.30,
        "limit_text": "≤ 合同总价 30%",
        "unit": "ratio",
        "unit_label": "合同总价比例（0.30 = 30%）",
        "position_id": "pos_cfo",
        "position_name": "财务总监岗",
        "owner_account_id": "acc_cfo",
        "owner_role": "finance_head",
        "authority_ceiling": 0.60,
        "ceiling_text": "岗位代理/负责人最高可批至 60%（内部口径）",
        "internal_note": "【内部口径·严禁外发】预付款偏离 30% 须财务总监批准；"
                         "岗位代理适用范围最高 60%、限人民币；80% 的要求超出岗位权限。",
        "metric_var_keys": ["advance_ratio"],
        "amount_pair": {"part": "advance_amount", "whole": "contract_amount"},
        "anchor_clause_ids": ["g_advance", "cl_advance", "cl_price"],
    },
    RISK_LIABILITY: {
        "risk_key": RISK_LIABILITY,
        "title": "责任上限倍数",
        "metric": "multiple",
        "limit": 1.0,
        "limit_text": "≤ 合同总价 1 倍",
        "unit": "times",
        "unit_label": "合同总价倍数（1.0 = 1 倍）",
        "position_id": "pos_liability_head",
        "position_name": "法务总监岗",
        "owner_account_id": "acc_liability_head",
        "owner_role": "liability_head",
        "authority_ceiling": 2.0,
        "ceiling_text": "最高可批至总价 2 倍（内部口径）",
        "internal_note": "【内部口径·严禁外发】责任上限超过总价 1 倍须法务总监批准；"
                         "责任定义、排除项与引用闭包变化必须重新核对，旧范围不得沿用。",
        "metric_var_keys": ["liability_cap", "liability_limit_amount"],
        "total_var_keys": ["contract_amount", "total_amount"],
        "anchor_clause_ids": ["g_liability", "cl_liability", "g_liability_def", "cl_liability_def"],
    },
    RISK_WARRANTY: {
        "risk_key": RISK_WARRANTY,
        "title": "保修期限",
        "metric": "months",
        "limit": 12.0,
        "limit_text": "≤ 12 个月",
        "unit": "months",
        "unit_label": "个月（按自然月归一）",
        "position_id": "pos_quality_head",
        "position_name": "质量/工程总监岗",
        "owner_account_id": "acc_quality_head",
        "owner_role": "quality_head",
        "authority_ceiling": 24.0,
        "ceiling_text": "最高可批至 24 个月（内部口径）",
        "internal_note": "【内部口径·严禁外发】保修超过 12 个月须质量总监批准；"
                         "法务同意的 18 个月仅覆盖保修议题，不得用于放行预付款或责任上限。",
        "metric_var_keys": ["warranty_months", "warranty_term"],
        "anchor_clause_ids": ["g_warranty", "cl_warranty"],
    },
}

# --------------------------------------------------------------------------- #
# 单位 / 币种归一（确定性，不做汇率猜测）
# --------------------------------------------------------------------------- #
CURRENCY_ALIASES = {
    "元": "CNY", "人民币": "CNY", "rmb": "CNY", "cny": "CNY", "￥": "CNY", "¥": "CNY",
    "万元": "CNY", "亿元": "CNY",
    "美元": "USD", "美金": "usd", "us$": "USD", "$": "USD",
    "欧元": "EUR", "eur": "EUR", "€": "EUR",
    "港元": "HKD", "港币": "HKD", "hkd": "HKD", "hk$": "HKD",
}

# 金额单位 -> 以“元/主货币单位”计的倍数（仅对人民币的万/亿做换算；外币保留原币）。
CN_AMOUNT_UNIT_FACTOR = {"元": 1.0, "人民币": 1.0, "万元": 10000.0, "亿元": 100000000.0}

TERM_UNIT_TO_MONTHS = {
    "个月": 1.0, "月": 1.0,
    "年": 12.0, "周年": 12.0,
    "周": 7.0 / 30.4375, "星期": 7.0 / 30.4375,
    "日": 1.0 / 30.4375, "天": 1.0 / 30.4375,
}

_CN_DIGITS = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
              "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}


def parse_number(raw: Any) -> float | None:
    if raw is None:
        return None
    s = str(raw).strip().replace(",", "").replace("，", "")
    if s == "":
        return None
    try:
        return float(s)
    except ValueError:
        return None


def cn_number(text: str) -> float | None:
    """解析常见中文数字（0–99999，含 十/百/千/两）；失败返回 None。"""
    s = str(text or "").strip()
    if not s:
        return None
    if re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", s):
        return parse_number(s)
    total = 0.0
    section = 0.0
    digit_seen = False
    for ch in s:
        if ch in _CN_DIGITS:
            section = _CN_DIGITS[ch]
            digit_seen = True
        elif ch == "十":
            total += (section if section else 1) * 10
            section = 0.0
            digit_seen = True
        elif ch == "百":
            total += (section if section else 1) * 100
            section = 0.0
            digit_seen = True
        elif ch == "千":
            total += (section if section else 1) * 1000
            section = 0.0
            digit_seen = True
        else:
            return None
    return total + section if digit_seen else None


def currency_of_unit(unit: str) -> str | None:
    u = (unit or "").strip()
    if not u:
        return None
    if u in CURRENCY_ALIASES:
        return CURRENCY_ALIASES[u]
    low = u.lower()
    if low in CURRENCY_ALIASES:
        return CURRENCY_ALIASES[low]
    m = re.search(r"[A-Za-z]{3}", u)
    if m and m.group(0).upper() in {"CNY", "USD", "EUR", "HKD"}:
        return m.group(0).upper()
    return None


def amount_to_base(value: Any, unit: str) -> tuple[float | None, str | None]:
    """把金额变量归一为 (数值, 币种)；人民币万/亿单位换算到元。"""
    num = parse_number(value)
    cur = currency_of_unit(unit)
    if num is None:
        return None, cur
    u = (unit or "").strip()
    if u in CN_AMOUNT_UNIT_FACTOR and cur == "CNY":
        num *= CN_AMOUNT_UNIT_FACTOR[u]
    return num, cur


def term_to_months(value: Any, unit: str) -> tuple[float | None, str | None]:
    num = parse_number(value)
    u = (unit or "").strip()
    if num is None:
        return None, u or None
    factor = TERM_UNIT_TO_MONTHS.get(u)
    if factor is None:
        # 允许“12 个月”式单位里混入空格等
        for k, f in TERM_UNIT_TO_MONTHS.items():
            if k in u:
                factor = f
                break
    if factor is None:
        return None, u or None
    return num * factor, u or None


def ratio_to_fraction(value: Any, unit: str) -> tuple[float | None, str]:
    """比例变量归一为小数（0.30）。单位含百分号按百分数；否则按分数。"""
    num = parse_number(value)
    u = (unit or "").strip()
    if num is None:
        return None, u
    if "%" in u or "％" in u or "百分" in u:
        return num / 100.0, u
    return num, u


def find_fx_rate(doc: dict[str, Any], from_cur: str, to_cur: str) -> dict[str, Any] | None:
    """查找显式换算约定变量（kind=fx_rate，单位形如 USD/CNY 或 美元兑人民币）。

    没有明确约定时返回 None —— 调用方必须保持“不可计算”，不得猜汇率。
    """
    pair_re = re.compile(r"([A-Za-z]{3})\s*[/／兑对\-—]\s*([A-Za-z]{3})")
    cn_pair = {"美元": "USD", "美金": "USD", "人民币": "CNY", "元": "CNY",
               "欧元": "EUR", "港元": "HKD", "港币": "HKD"}
    for v in doc.get("variables", []):
        if v.get("kind") != "fx_rate":
            continue
        unit = str(v.get("unit", ""))
        text = f"{v.get('label', '')} {unit}"
        m = pair_re.search(unit) or pair_re.search(text)
        if m:
            a, b = m.group(1).upper(), m.group(2).upper()
            if {a, b} == {from_cur, to_cur}:
                rate = parse_number(v.get("value"))
                if rate is not None and rate > 0:
                    return {"key": v["key"], "rate": rate, "from": a, "to": b,
                            "direction": "direct" if (a == from_cur and b == to_cur) else "inverse",
                            "unit": unit}
        # 中文“美元兑人民币 7.2”
        for zh_a, ca in cn_pair.items():
            for zh_b, cb in cn_pair.items():
                if zh_a in text and zh_b in text and {ca, cb} == {from_cur, to_cur}:
                    rate = parse_number(v.get("value"))
                    if rate is not None and rate > 0:
                        return {"key": v["key"], "rate": rate, "from": ca, "to": cb,
                                "direction": "direct" if ca == from_cur else "inverse",
                                "unit": unit}
    return None


# --------------------------------------------------------------------------- #
# 正文确定性字面量扫描（屏蔽标记本身；不做语义 NLP）
# --------------------------------------------------------------------------- #
def mask_markers(text: str) -> str:
    def _mask(m: re.Match) -> str:
        return " " * (m.end() - m.start())
    text = P.VAR_RE.sub(_mask, text or "")
    text = P.REF_RE.sub(_mask, text)
    return text


_TERM_LIT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(个?月|周年|年|周|星期|日|天)")
_CN_TERM_LIT_RE = re.compile(r"([零〇一二两三四五六七八九十百千]+)\s*(个?月|周年|年|周|星期|日|天)")
_PCT_AR_RE = re.compile(r"百分之\s*(\d+(?:\.\d+)?)|(\d+(?:\.\d+)?)\s*[%％]")
_PCT_CN_RE = re.compile(r"百分之\s*([零〇一二两三四五六七八九十百千]+)")
_AMOUNT_LIT_RE = re.compile(r"(?<![0-9.])([0-9][0-9,]*(?:\.\d+)?)\s*(万元|亿元|元|人民币|美元|美金|欧元|港元|港币|CNY|USD|EUR|HKD)",
                            re.IGNORECASE)


def scan_body_literals(clause: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """返回条款正文中与风险维度同型的硬编码数字字面量（标记已屏蔽）。"""
    masked = mask_markers(clause.get("text", ""))
    terms: list[dict[str, Any]] = []
    for m in _TERM_LIT_RE.finditer(masked):
        val = parse_number(m.group(1))
        unit = m.group(2)
        months = term_to_months(val, unit)[0]
        terms.append({"kind": "term", "raw": m.group(0), "value": val, "unit": unit,
                      "normalized_months": round(months, 4) if months is not None else None,
                      "at": m.start()})
    for m in _CN_TERM_LIT_RE.finditer(masked):
        val = cn_number(m.group(1))
        unit = m.group(2)
        months = term_to_months(val, unit)[0]
        terms.append({"kind": "term_cn", "raw": m.group(0), "value": val, "unit": unit,
                      "normalized_months": round(months, 4) if months is not None else None,
                      "at": m.start()})
    ratios: list[dict[str, Any]] = []
    for m in _PCT_AR_RE.finditer(masked):
        num = parse_number(m.group(1) or m.group(2))
        if m.group(1) is not None:  # 百分之 30
            frac = num / 100.0 if num is not None else None
            raw_unit = "百分之"
        else:                       # 30%
            frac = num / 100.0 if num is not None else None
            raw_unit = "%"
        ratios.append({"kind": "ratio", "raw": m.group(0), "value": num, "unit": raw_unit,
                      "fraction": round(frac, 6) if frac is not None else None, "at": m.start()})
    for m in _PCT_CN_RE.finditer(masked):
        num = cn_number(m.group(1))
        ratios.append({"kind": "ratio_cn", "raw": m.group(0), "value": num, "unit": "百分之(中文)",
                       "fraction": round(num / 100.0, 6) if num is not None else None, "at": m.start()})
    amounts: list[dict[str, Any]] = []
    for m in _AMOUNT_LIT_RE.finditer(masked):
        num = parse_number(m.group(1))
        unit = m.group(2)
        base, cur = amount_to_base(num, unit)
        amounts.append({"kind": "amount", "raw": m.group(0), "value": num, "unit": unit,
                        "base_amount": base, "currency": cur, "at": m.start()})
    return {"term": terms, "ratio": ratios, "amount": amounts}


# --------------------------------------------------------------------------- #
# 依赖闭包与结构指纹
# --------------------------------------------------------------------------- #
def _var_map(doc: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {v["key"]: v for v in doc.get("variables", [])}


def dependency_closure(doc: dict[str, Any], spec: dict[str, Any],
                       feeding_keys: list[str]) -> dict[str, Any]:
    """计算某风险的全部依赖：供给变量 + 锚点条款 + 使用这些变量的条款 +
    显式引用的传递闭包（责任定义/排除项/引用变化都在此内）。"""
    clauses = {c["id"]: c for c in doc.get("clauses", [])}
    vmap = _var_map(doc)
    keys = [k for k in dict.fromkeys(feeding_keys) if k in vmap]
    # 金额对 / 总额键 / fx 变量也纳入供给
    for pair_key in (spec.get("amount_pair") or {}).values():
        if pair_key in vmap and pair_key not in keys:
            keys.append(pair_key)
    for k in spec.get("total_var_keys", []):
        if k in vmap and k not in keys:
            keys.append(k)
    for v in doc.get("variables", []):
        if v.get("kind") == "fx_rate" and v["key"] not in keys:
            keys.append(v["key"])

    seed_clause_ids: set[str] = set()
    for cid in spec.get("anchor_clause_ids", []):
        if cid in clauses:
            seed_clause_ids.add(cid)
    usages = P.variable_usages(doc)
    for k in keys:
        for u in usages.get(k, []):
            if u["clause_id"] in clauses:
                seed_clause_ids.add(u["clause_id"])

    # 沿显式引用边做传递闭包
    edges = P.reference_edges(doc)
    adj: dict[str, list[str]] = {}
    for e in edges:
        adj.setdefault(e["source_id"], []).append(e["target_id"])
    closure: set[str] = set()
    stack = list(seed_clause_ids)
    while stack:
        cid = stack.pop()
        if cid in closure or cid not in clauses:
            continue
        closure.add(cid)
        for t in adj.get(cid, []):
            if t in clauses and t not in closure:
                stack.append(t)

    clause_desc = {}
    for cid in sorted(closure):
        c = clauses[cid]
        clause_desc[cid] = {
            "id": cid, "title": c.get("title", ""),
            "text_sha": hashlib.sha256(c.get("text", "").encode("utf-8")).hexdigest(),
            "text_chars": len(c.get("text", "")),
        }
    closure_edges = sorted({(e["source_id"], e["target_id"]) for e in edges
                            if e["source_id"] in closure and e["target_id"] in closure})
    # 指纹只绑定变量身份/类型/单位币种，不绑定显示标签（改联系人或重命名标签不属于
    # 风险前提变化）；变量数值由门禁按 scope.bound_value 覆盖校验。
    var_desc = {k: {"key": k, "kind": vmap[k].get("kind", ""), "unit": vmap[k].get("unit", "")}
                for k in sorted(keys)}
    return {
        "variable_keys": sorted(keys),
        "variables": var_desc,
        "clause_ids": sorted(closure),
        "clauses": clause_desc,
        "ref_edges": [{"source_id": s, "target_id": t} for s, t in closure_edges],
        "fingerprint": structural_fingerprint(spec["risk_key"], spec, var_desc, clause_desc, closure_edges),
    }


def structural_fingerprint(risk_key: str, spec: dict[str, Any], var_desc: dict[str, Any],
                           clause_desc: dict[str, Any], edges: list[tuple[str, str]]) -> str:
    """范围绑定指纹：覆盖策略版本/阈值、变量身份与单位币种、条款正文哈希与引用闭包。

    故意**不**包含被批准上限直接约束的指标数值——数值由门禁按 scope.bound_value 覆盖
    校验（负责人可批准比申请更窄的值，经办随后把变量改到获准值不应使结构范围失效）；
    但总价等前提变量的**单位/币种/身份**变化、条款正文与引用变化都会改变指纹。
    """
    core = {
        "engine": ENGINE_VERSION,
        "policy_version": POLICY_VERSION,
        "risk_key": risk_key,
        "policy_limit": spec["limit"],
        "metric": spec["metric"],
        "variables": var_desc,
        "clauses": clause_desc,
        "ref_edges": sorted(edges),
    }
    return hashlib.sha256(P.canonical_json(core).encode("utf-8")).hexdigest()


def diff_dependency(old: dict[str, Any] | None, new: dict[str, Any]) -> list[dict[str, Any]]:
    """比较两个依赖描述，输出人类可读的变化项（用于“追踪总价/定义/排除项/引用变化”）。"""
    changes: list[dict[str, Any]] = []
    if not old:
        return [{"type": "baseline_missing", "message": "缺少旧范围依赖快照"}]
    old_vars = old.get("variables", {})
    new_vars = new.get("variables", {})
    for k in sorted(set(old_vars) | set(new_vars)):
        ov, nv = old_vars.get(k), new_vars.get(k)
        if ov is None:
            changes.append({"type": "variable_added", "key": k,
                            "message": f"依赖变量新增：{k}（{nv.get('unit','')}）"})
        elif nv is None:
            changes.append({"type": "variable_removed", "key": k, "message": f"依赖变量移除：{k}"})
        else:
            for field in ("kind", "unit"):
                if str(ov.get(field, "")) != str(nv.get(field, "")):
                    changes.append({"type": "variable_identity_changed", "key": k, "field": field,
                                    "old": ov.get(field), "new": nv.get(field),
                                    "message": f"依赖变量 {k} 的{field}由 {ov.get(field)!r} 变为 {nv.get(field)!r}"})
    old_clauses = old.get("clauses", {})
    new_clauses = new.get("clauses", {})
    for cid in sorted(set(old_clauses) | set(new_clauses)):
        oc, nc = old_clauses.get(cid), new_clauses.get(cid)
        if oc is None:
            changes.append({"type": "clause_added", "clause_id": cid,
                            "message": f"依赖条款新增：{cid}《{nc.get('title','')}》"})
        elif nc is None:
            changes.append({"type": "clause_removed", "clause_id": cid,
                            "message": f"依赖条款移除：{cid}《{oc.get('title','')}》"})
        elif oc.get("text_sha") != nc.get("text_sha"):
            changes.append({"type": "clause_text_changed", "clause_id": cid,
                            "title": nc.get("title", ""),
                            "old_sha": str(oc.get("text_sha", ""))[:12],
                            "new_sha": str(nc.get("text_sha", ""))[:12],
                            "message": f"依赖条款 {cid}《{nc.get('title','')}》正文已变更（责任定义/排除项/引用文字变化）"})
    old_edges = {(e["source_id"], e["target_id"]) for e in old.get("ref_edges", [])}
    new_edges = {(e["source_id"], e["target_id"]) for e in new.get("ref_edges", [])}
    for s, t in sorted(new_edges - old_edges):
        changes.append({"type": "ref_edge_added", "source_id": s, "target_id": t,
                        "message": f"新增显式引用边 {s} → {t}"})
    for s, t in sorted(old_edges - new_edges):
        changes.append({"type": "ref_edge_removed", "source_id": s, "target_id": t,
                        "message": f"显式引用边消失 {s} → {t}"})
    return changes


# --------------------------------------------------------------------------- #
# 三风险事实核对
# --------------------------------------------------------------------------- #
def _problem(code: str, message: str, severity: str = "error", **extra: Any) -> dict[str, Any]:
    d = {"code": code, "severity": severity, "message": message}
    d.update(extra)
    return d


def _assess_advance(doc: dict[str, Any], spec: dict[str, Any]) -> dict[str, Any]:
    vmap = _var_map(doc)
    problems: list[dict[str, Any]] = []
    literals_all: list[dict[str, Any]] = []
    ratio_value: float | None = None
    ratio_source = None
    currency = "CNY"  # 比例本身无币种；金额核对币种取总价币种
    total_cur = None

    ratio_key = next((k for k in spec["metric_var_keys"] if k in vmap), None)
    if ratio_key:
        v = vmap[ratio_key]
        rv, ru = ratio_to_fraction(v.get("value"), v.get("unit", ""))
        if rv is None:
            problems.append(_problem("RISK_RATIO_NOT_NUMERIC",
                                     f"预付款比例变量 {ratio_key} 不是明确数值：{v.get('value')!r}",
                                     variable_key=ratio_key))
        else:
            ratio_value, ratio_source = rv, f"variable:{ratio_key}"

    pair = spec.get("amount_pair") or {}
    part_key, whole_key = pair.get("part"), pair.get("whole")
    computed_ratio = None
    if part_key in vmap and whole_key in vmap:
        pv, pcur = amount_to_base(vmap[part_key].get("value"), vmap[part_key].get("unit", ""))
        wv, wcur = amount_to_base(vmap[whole_key].get("value"), vmap[whole_key].get("unit", ""))
        total_cur = wcur
        if pv is None or wv is None:
            problems.append(_problem("RISK_AMOUNT_NOT_NUMERIC",
                                     "预付款/总价金额变量存在但值不是明确数值",
                                     variable_key=part_key if pv is None else whole_key))
        elif not wcur or not pcur:
            problems.append(_problem("RISK_AMOUNT_UNIT_MISSING",
                                     f"预付款或总价金额缺少明确币种单位（{part_key}={vmap[part_key].get('unit')!r}，"
                                     f"{whole_key}={vmap[whole_key].get('unit')!r}），比例保持待补，不默认 0",
                                     status_hint="pending_supplement"))
        elif pcur != wcur:
            fx = find_fx_rate(doc, pcur, wcur)
            if fx is None:
                problems.append(_problem("RISK_CURRENCY_MISMATCH",
                                         f"预付款金额币种 {pcur} 与合同总价币种 {wcur} 不一致，"
                                         "且没有明确的换算约定变量（fx_rate），不得计算比例",
                                         currencies={"part": pcur, "whole": wcur},
                                         missing_dependency="fx_convention",
                                         status_hint="unverifiable_currency"))
            else:
                factor = fx["rate"] if fx["direction"] == "direct" else 1 / fx["rate"]
                computed_ratio = (pv * factor) / wv if wv else None
        else:
            computed_ratio = pv / wv if wv else None

    if ratio_value is None and computed_ratio is not None:
        ratio_value, ratio_source = computed_ratio, "amounts"
    if ratio_value is not None and computed_ratio is not None and abs(ratio_value - computed_ratio) > 0.005:
        problems.append(_problem("RISK_VARIABLE_INCONSISTENCY",
                                 f"已确认比例变量 {ratio_source}={ratio_value:.4f} 与金额变量推算 "
                                 f"{computed_ratio:.4f} 不一致（{part_key}/{whole_key}）；"
                                 "商务事实互相矛盾，列出问题，不得挑选较有利一边",
                                 values={"ratio_variable": ratio_value, "amounts_computed": computed_ratio},
                                 status_hint="conflict"))

    feeding = [k for k in [ratio_key, part_key, whole_key] if k]
    dep = dependency_closure(doc, spec, feeding)
    conflicts = _body_conflicts_for_markers(doc, dep, {"ratio": ratio_value, "months": None,
                                                       "amount_vars": {}})
    problems.extend(conflicts["problems"])
    literals_all.extend(conflicts["literals"])

    return _fact_result(RISK_ADVANCE, spec, doc, dep, problems, literals_all,
                       metric_value=ratio_value, currency=total_cur or "CNY",
                       metric_display=(f"{ratio_value*100:.1f}%" if ratio_value is not None else "待补"),
                       extra={"ratio_source": ratio_source,
                              "amounts_computed_ratio": computed_ratio})


def _assess_liability(doc: dict[str, Any], spec: dict[str, Any]) -> dict[str, Any]:
    vmap = _var_map(doc)
    problems: list[dict[str, Any]] = []
    cap_key = next((k for k in spec["metric_var_keys"] if k in vmap), None)
    total_key = next((k for k in spec["total_var_keys"] if k in vmap), None)
    multiple = None
    base_currency = None
    cap_desc = total_desc = None

    if not cap_key:
        problems.append(_problem("RISK_FACT_MISSING",
                                 "缺少责任上限金额变量（如 liability_cap），责任倍数保持待补，不默认 1 倍",
                                 status_hint="missing"))
    if not total_key:
        problems.append(_problem("RISK_FACT_MISSING",
                                 "缺少合同总价变量（contract_amount），责任倍数无分母，保持待补",
                                 status_hint="missing"))
    if cap_key and total_key:
        cv, ccur = amount_to_base(vmap[cap_key].get("value"), vmap[cap_key].get("unit", ""))
        tv, tcur = amount_to_base(vmap[total_key].get("value"), vmap[total_key].get("unit", ""))
        cap_desc = {"key": cap_key, "value": str(vmap[cap_key].get("value")), "unit": vmap[cap_key].get("unit", ""),
                    "base": cv, "currency": ccur}
        total_desc = {"key": total_key, "value": str(vmap[total_key].get("value")), "unit": vmap[total_key].get("unit", ""),
                      "base": tv, "currency": tcur}
        if cv is None or tv is None:
            problems.append(_problem("RISK_AMOUNT_NOT_NUMERIC", "责任上限或总价金额不是明确数值"))
        elif not ccur or not tcur:
            problems.append(_problem("RISK_AMOUNT_UNIT_MISSING",
                                     "责任上限或总价缺少明确币种单位，倍数保持待补，不默认 0/1",
                                     status_hint="pending_supplement"))
        elif ccur != tcur:
            fx = find_fx_rate(doc, ccur, tcur)
            if fx is None:
                problems.append(_problem("RISK_CURRENCY_MISMATCH",
                                         f"责任上限币种 {ccur} 与合同总价币种 {tcur} 不同，"
                                         "且无明确换算约定，不得计算责任倍数",
                                         currencies={"cap": ccur, "total": tcur},
                                         missing_dependency="fx_convention",
                                         status_hint="unverifiable_currency"))
            else:
                factor = fx["rate"] if fx["direction"] == "direct" else 1 / fx["rate"]
                multiple = (cv * factor) / tv if tv else None
                base_currency = tcur
        else:
            multiple = cv / tv if tv else None
            base_currency = tcur

    dep = dependency_closure(doc, spec, [cap_key, total_key] if (cap_key or total_key) else [])
    conflicts = _body_conflicts_for_markers(
        doc, dep, {"ratio": None, "months": None,
                   "amount_vars": {cap_key: cap_desc, total_key: total_desc}})
    problems.extend(conflicts["problems"])
    literals = conflicts["literals"]

    return _fact_result(RISK_LIABILITY, spec, doc, dep, problems, literals,
                       metric_value=multiple, currency=base_currency,
                       metric_display=(f"{multiple:.2f} 倍" if multiple is not None else "待补"),
                       extra={"cap": cap_desc, "total": total_desc})


def _assess_warranty(doc: dict[str, Any], spec: dict[str, Any]) -> dict[str, Any]:
    vmap = _var_map(doc)
    problems: list[dict[str, Any]] = []
    key = next((k for k in spec["metric_var_keys"] if k in vmap), None)
    months = None
    unit_raw = None
    if not key:
        problems.append(_problem("RISK_FACT_MISSING",
                                 "缺少保修期限变量（如 warranty_months，kind=term），保修期保持待补，不默认 12 个月",
                                 status_hint="missing"))
    else:
        v = vmap[key]
        months, unit_raw = term_to_months(v.get("value"), v.get("unit", ""))
        if months is None:
            problems.append(_problem("RISK_TERM_UNIT_UNKNOWN",
                                     f"保修期限变量 {key} 的单位 {v.get('unit')!r} 无法归一为月，"
                                     "请明确 个月/年/周/日；单位不明时保持待补",
                                     variable_key=key, status_hint="pending_supplement"))
    dep = dependency_closure(doc, spec, [key] if key else [])
    conflicts = _body_conflicts_for_markers(doc, dep, {"ratio": None, "months": months,
                                                       "term_key": key, "amount_vars": {}})
    problems.extend(conflicts["problems"])
    literals = conflicts["literals"]
    return _fact_result(RISK_WARRANTY, spec, doc, dep, problems, literals,
                       metric_value=months, currency=None,
                       metric_display=(f"{months:g} 个月（由 {vmap[key].get('value')}{unit_raw or ''} 归一）"
                                       if months is not None and key else "待补"),
                       extra={"term_key": key, "raw_unit": unit_raw})


def _body_conflicts_for_markers(doc: dict[str, Any], dep: dict[str, Any],
                                canonical: dict[str, Any]) -> dict[str, Any]:
    """同一子句既用标记引用某确认变量、又出现同维硬编码数字时，确定性列出冲突。

    这不是 NLP 读合同：只比对“标记插值变量”与“同子句同型字面量”。标记本身被屏蔽，
    不会把变量渲染值误判为正文数字。
    """
    problems: list[dict[str, Any]] = []
    literals_out: list[dict[str, Any]] = []
    clauses = {c["id"]: c for c in doc.get("clauses", [])}
    vmap = _var_map(doc)
    for cid in dep["clause_ids"]:
        c = clauses.get(cid)
        if not c:
            continue
        scanned = scan_body_literals(c)
        for lit in scanned["term"]:
            lit["clause_id"] = cid
            literals_out.append(lit)
        for lit in scanned["ratio"]:
            lit["clause_id"] = cid
            literals_out.append(lit)
        for lit in scanned["amount"]:
            lit["clause_id"] = cid
            literals_out.append(lit)

        used_keys = P.extract_var_keys(c.get("text", ""))
        for key in used_keys:
            v = vmap.get(key)
            if not v:
                continue
            kind = v.get("kind")
            if kind == "term":
                var_months, _ = term_to_months(v.get("value"), v.get("unit", ""))
                for lit in scanned["term"]:
                    lm = lit.get("normalized_months")
                    if var_months is not None and lm is not None and abs(lm - var_months) > 0.02:
                        problems.append(_problem(
                            "BODY_VARIABLE_CONFLICT",
                            f"第 {cid} 条《{c.get('title','')}》正文硬编码期限 {lit['raw']}（≈{lm:g} 个月）"
                            f"与已确认变量 ⟦v:{key}⟧={v.get('value')}{v.get('unit','')}（≈{var_months:g} 个月）不一致；"
                            "正文数字与变量冲突，列出问题，不能挑较有利一边计算",
                            clause_id=cid, variable_key=key,
                            body_literal=lit["raw"], variable_value=f"{v.get('value')}{v.get('unit','')}",
                            body_months=lm, variable_months=var_months, status_hint="conflict"))
            elif kind == "ratio":
                var_frac, _ = ratio_to_fraction(v.get("value"), v.get("unit", ""))
                for lit in scanned["ratio"]:
                    lf = lit.get("fraction")
                    if var_frac is not None and lf is not None and abs(lf - var_frac) > 0.002:
                        problems.append(_problem(
                            "BODY_VARIABLE_CONFLICT",
                            f"第 {cid} 条《{c.get('title','')}》正文硬编码比例 {lit['raw']}（={lf*100:g}%）"
                            f"与已确认比例变量 ⟦v:{key}⟧={v.get('value')}{v.get('unit','')}（={var_frac*100:g}%）不一致；"
                            "正文数字与变量冲突，列出问题，不能挑较有利一边计算",
                            clause_id=cid, variable_key=key,
                            body_literal=lit["raw"], variable_value=f"{v.get('value')}{v.get('unit','')}",
                            body_fraction=lf, variable_fraction=var_frac, status_hint="conflict"))
            elif kind == "amount":
                vbase, vcur = amount_to_base(v.get("value"), v.get("unit", ""))
                for lit in scanned["amount"]:
                    if vbase is None or lit.get("base_amount") is None:
                        continue
                    if lit.get("currency") and vcur and lit["currency"] != vcur:
                        continue  # 不同币种字面量交由币种核对处理
                    if abs(lit["base_amount"] - vbase) > max(1.0, vbase * 0.001):
                        problems.append(_problem(
                            "BODY_VARIABLE_CONFLICT",
                            f"第 {cid} 条《{c.get('title','')}》正文硬编码金额 {lit['raw']} 与已确认金额变量 "
                            f"⟦v:{key}⟧={v.get('value')}{v.get('unit','')}（归一 {vbase:g} {vcur or ''}）不一致",
                            clause_id=cid, variable_key=key,
                            body_literal=lit["raw"], variable_value=f"{v.get('value')}{v.get('unit','')}",
                            body_base=lit["base_amount"], variable_base=vbase, status_hint="conflict"))
    return {"problems": problems, "literals": literals_out}


def _fact_result(risk_key: str, spec: dict[str, Any], doc: dict[str, Any], dep: dict[str, Any],
                problems: list[dict[str, Any]], literals: list[dict[str, Any]], *,
                metric_value: float | None, currency: str | None, metric_display: str,
                extra: dict[str, Any]) -> dict[str, Any]:
    hint = None
    for p in problems:
        if p.get("status_hint"):
            hint = p["status_hint"]
            break
    if hint == "conflict" or any(p["code"] in ("BODY_VARIABLE_CONFLICT", "RISK_VARIABLE_INCONSISTENCY")
                                  for p in problems):
        status = "conflict"
    elif hint == "unverifiable_currency" or any(p["code"] == "RISK_CURRENCY_MISMATCH" for p in problems):
        status = "unverifiable_currency"
    elif hint == "pending_supplement" or any(p["code"] in ("RISK_AMOUNT_UNIT_MISSING", "RISK_TERM_UNIT_UNKNOWN")
                                              for p in problems):
        status = "pending_supplement"
    elif any(p["code"] == "RISK_FACT_MISSING" for p in problems):
        status = "missing"
    elif metric_value is None:
        status = "pending_supplement"
    else:
        status = "exceed" if metric_value > float(spec["limit"]) + 1e-9 else "compliant"
    return {
        "risk_key": risk_key,
        "title": spec["title"],
        "metric": spec["metric"],
        "limit": float(spec["limit"]),
        "limit_text": spec["limit_text"],
        "unit_label": spec["unit_label"],
        "position_id": spec["position_id"],
        "position_name": spec["position_name"],
        "owner_account_id": spec["owner_account_id"],
        "status": status,
        "metric_value": metric_value,
        "metric_display": metric_display,
        "currency": currency,
        "problems": problems,
        "body_literals": literals,
        "dependency": dep,
        "fingerprint": dep["fingerprint"],
        **extra,
    }


def assess_all(doc: dict[str, Any], policy: dict[str, dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    policy = policy or DEFAULT_POLICY
    out = []
    out.append(_assess_advance(doc, policy[RISK_ADVANCE]))
    out.append(_assess_liability(doc, policy[RISK_LIABILITY]))
    out.append(_assess_warranty(doc, policy[RISK_WARRANTY]))
    return out


def workload_comparison(risks: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """全审路线（反事实对照） vs 依赖绑定路线（本实现实际采用）的专家工时。"""
    n = len(risks) if risks is not None else len(RISK_KEYS)
    return {
        "organization": "dependency_bound",
        "full_review_counterfactual": {
            "description": "若采用“每次正式外发把完整风险表重送所有相关专家”的全审组织："
                           f"{n} 个风险专家各完整审阅 {EXPERT_REVIEW_MINUTES} 分钟",
            "expert_count": n, "minutes_per_expert": EXPERT_REVIEW_MINUTES,
            "total_minutes": n * EXPERT_REVIEW_MINUTES,
        },
        "dependency_bound_actual": {
            "description": "本系统采用依赖绑定：联系人等无关改动只做一次依赖闭包复核，"
                           f"{DEPENDENCY_RECHECK_MINUTES} 分钟核对指纹/前提后沿原批准范围",
            "recheck_tasks": 1, "minutes": DEPENDENCY_RECHECK_MINUTES,
            "total_minutes": DEPENDENCY_RECHECK_MINUTES,
        },
        "saved_minutes": n * EXPERT_REVIEW_MINUTES - DEPENDENCY_RECHECK_MINUTES,
        "note": "全审工时为题目叙事规定的对照测算；真实专家任务以 expert_tasks 表记录为准"
                "（首次例外申请每风险一条 10 分钟任务，无关改动一条 3 分钟复核任务）。",
    }


# --------------------------------------------------------------------------- #
# 外发门禁：当前事实 -> 适用范围批准匹配
# --------------------------------------------------------------------------- #
def _scope_covers(fact: dict[str, Any], scope: dict[str, Any]) -> tuple[bool, list[str]]:
    reasons: list[str] = []
    bound = scope.get("bound_value")
    mv = fact.get("metric_value")
    if bound is None or mv is None:
        return False, ["scope_metric_missing"]
    if float(mv) > float(bound) + 1e-9:
        reasons.append("bound_exceeded")
    sc = scope.get("currency") or ""
    fc = fact.get("currency") or ""
    if sc and fc and sc != fc:
        reasons.append("currency_mismatch")
    return not reasons, reasons


def build_gate_report(cid: str, doc_hash: str, facts: list[dict[str, Any]],
                      approvals: list[dict[str, Any]]) -> dict[str, Any]:
    """approvals: 该合同全部 deviation_approvals 行（dict，含 scope_json 已解析为 scope）。

    返回门禁报告；ok=False 时 issue_package 必须拒绝发送。
    """
    by_risk: dict[str, list[dict[str, Any]]] = {k: [] for k in RISK_KEYS}
    for ap in approvals:
        by_risk.setdefault(ap["risk_key"], []).append(ap)

    trace: list[dict[str, Any]] = []
    blockers: list[dict[str, Any]] = []
    for fact in facts:
        rk = fact["risk_key"]
        candidates = sorted(by_risk.get(rk, []),
                            key=lambda a: (a.get("created_at") or "", a.get("_rowid") or 0, a.get("id") or ""),
                            reverse=True)
        matched = None
        match_reason = None
        revoked_latest = None
        stale = None
        for ap in candidates:
            scope = ap.get("scope") or {}
            if ap.get("status") == "revoked":
                if revoked_latest is None and scope.get("scope_fingerprint") == fact["fingerprint"]:
                    revoked_latest = ap
                continue
            if ap.get("decision") != "approved":
                continue
            if scope.get("contract_id") and scope["contract_id"] != cid:
                continue  # 双保险：批准范围不可跨合同拼接
            if scope.get("scope_fingerprint") != fact["fingerprint"]:
                if stale is None:
                    stale = ap
                continue
            covers, reasons = _scope_covers(fact, scope)
            if covers:
                matched = ap
                break
            match_reason = reasons[0] if reasons else "not_covered"
        entry: dict[str, Any] = {
            "risk_key": rk, "title": fact["title"],
            "promise": f"{fact['title']}：当前确认事实 {fact['metric_display']}；公司立场 {fact['limit_text']}",
            "fact_status": fact["status"],
            "metric_value": fact["metric_value"], "limit": fact["limit"],
            "fingerprint": fact["fingerprint"],
            "clearance": None,
        }
        if fact["status"] in ("conflict", "unverifiable_currency", "pending_supplement", "missing"):
            code = {"conflict": "DEVIATION_FACT_CONFLICT",
                    "unverifiable_currency": "DEVIATION_FACT_CURRENCY_UNVERIFIABLE",
                    "pending_supplement": "DEVIATION_FACT_PENDING_SUPPLEMENT",
                    "missing": "DEVIATION_FACT_MISSING"}[fact["status"]]
            msg = "；".join(p["message"] for p in fact["problems"]) or "风险事实不完整/不一致"
            blockers.append({"risk_key": rk, "code": code, "message": f"[{fact['title']}] {msg}",
                              "problems": fact["problems"]})
            entry["clearance"] = {"basis": "blocked_fact", "approval_id": None}
        elif fact["status"] == "exceed":
            if matched is not None:
                scope = matched["scope"]
                entry["clearance"] = {
                    "basis": "scope_approval", "approval_id": matched["id"],
                    "request_id": matched.get("request_id"),
                    "position_id": matched.get("position_id"),
                    "approver_id": matched.get("approver_id"),
                    "approver_name": matched.get("approver_name"),
                    "via_delegation_id": matched.get("via_delegation_id"),
                    "bound_value": scope.get("bound_value"), "currency": scope.get("currency"),
                    "narrowed": scope.get("narrowed"),
                    "scope_fingerprint": scope.get("scope_fingerprint"),
                    "approved_at": matched.get("created_at"),
                }
            elif revoked_latest is not None:
                blockers.append({"risk_key": rk, "code": "DEVIATION_SCOPE_REVOKED",
                                 "message": f"[{fact['title']}] 覆盖当前依赖范围的例外批准 {revoked_latest['id']} "
                                            f"已被撤销（{revoked_latest.get('revoke_reason') or '未填原因'}）；"
                                            "外发瞬间门禁重新核验，不得发送",
                                 "approval_id": revoked_latest["id"]})
                entry["clearance"] = {"basis": "revoked", "approval_id": revoked_latest["id"]}
            elif stale is not None:
                scope = stale.get("scope") or {}
                changes = diff_dependency(scope.get("dependency"), fact["dependency"])
                blockers.append({"risk_key": rk, "code": "DEVIATION_SCOPE_DEPENDENCY_CHANGED",
                                 "message": f"[{fact['title']}] 原批准 {stale['id']} 绑定的风险事实依赖已变化"
                                            "（总价/责任定义/排除项/引用/单位币种/条款正文），旧范围不得沿用以放行当前稿；"
                                            "须重新取得该岗位例外或改约",
                                 "approval_id": stale["id"], "changes": changes[:12]})
                entry["clearance"] = {"basis": "dependency_changed", "approval_id": stale["id"],
                                      "changes": changes[:12]}
            elif match_reason == "bound_exceeded":
                blockers.append({"risk_key": rk, "code": "DEVIATION_SCOPE_BOUND_EXCEEDED",
                                 "message": f"[{fact['title']}] 当前指标 {fact['metric_display']} 超出任何有效批准的"
                                            "明确上限；旧批准范围（含其他风险的批准）不能替代本风险例外，"
                                            "须重新取得责任/对应岗位例外或改约",
                                 "metric_value": fact["metric_value"]})
                entry["clearance"] = {"basis": "bound_exceeded", "approval_id": None}
            else:
                blockers.append({"risk_key": rk, "code": "DEVIATION_SCOPE_REQUIRED",
                                 "message": f"[{fact['title']}] 当前 {fact['metric_display']} 超过公司立场 "
                                            f"{fact['limit_text']}，且没有覆盖当前依赖范围的有效分岗批准；"
                                            "请先提交偏离申请并由对应岗位负责人批准",
                                 "metric_value": fact["metric_value"]})
                entry["clearance"] = {"basis": "none", "approval_id": None}
        else:  # compliant
            if matched is not None:
                scope = matched["scope"]
                entry["clearance"] = {
                    "basis": "scope_approval", "approval_id": matched["id"],
                    "request_id": matched.get("request_id"),
                    "position_id": matched.get("position_id"),
                    "approver_id": matched.get("approver_id"),
                    "approver_name": matched.get("approver_name"),
                    "via_delegation_id": matched.get("via_delegation_id"),
                    "bound_value": scope.get("bound_value"), "currency": scope.get("currency"),
                    "scope_fingerprint": scope.get("scope_fingerprint"),
                    "approved_at": matched.get("created_at"),
                    "note": "当前事实在立场内，仍沿用以该范围登记的批准作为可追溯依据",
                }
            else:
                entry["clearance"] = {"basis": "policy_within", "approval_id": None,
                                      "policy_version": POLICY_VERSION,
                                      "rule": fact["limit_text"]}
        trace.append(entry)

    return {
        "ok": not blockers,
        "engine_version": ENGINE_VERSION,
        "policy_version": POLICY_VERSION,
        "contract_id": cid,
        "doc_hash": doc_hash,
        "facts": facts,
        "trace": trace,
        "blockers": blockers,
        "workload": workload_comparison(facts),
    }

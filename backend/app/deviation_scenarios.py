"""偏离治理端到端情景电池：题目给定的完整叙事与六个规定验证点都在这里真实执行。

采用的审批组织：**依赖绑定的有限许可**（见 policy.py 模块说明）。
所有合同均带 demo_tag，可被 /api/demo/verify 重置重建；本模块只通过 services /
deviation_service 的真实函数操作 SQLite，与 HTTP 外部视角共用同一套服务代码。
"""

from __future__ import annotations

import json
from typing import Any

from . import deviation_service as D
from . import services as S
from .db import connect

POL_KEYS = ("advance_ratio", "liability_multiple", "warranty_months")


def actors() -> dict[str, dict[str, Any]]:
    return {
        "officer": S.get_account("acc_officer"),
        "officer2": S.get_account("acc_officer2"),
        "legal": S.get_account("acc_legal"),
        "approver": S.get_account("acc_approver"),
        "admin": S.get_account("acc_admin"),
        "cfo": S.get_account("acc_cfo"),
        "deputy": S.get_account("acc_cfo_deputy"),
        "liab": S.get_account("acc_liability_head"),
        "quality": S.get_account("acc_quality_head"),
        "counter": S.get_account("acc_counter"),
    }


def _new_contract(officer: dict[str, Any], tag: str, title: str) -> str:
    d = S.create_contract(officer, {"template": "blank", "title": title, "demo_tag": tag})
    return d["contract"]["id"]


def _cl(officer: dict[str, Any], cid: str, clid: str, title: str, text: str) -> None:
    S.add_clause(officer, cid, {"id": clid, "title": title, "text": text})


def _var(officer: dict[str, Any], cid: str, key: str, label: str, kind: str,
         value: str, unit: str) -> None:
    S.upsert_variable(officer, cid, {"key": key, "label": label, "kind": kind,
                                     "value": str(value), "unit": unit})


def _legacy_approve(a: dict[str, dict[str, Any]], cid: str, submitter: str = "officer") -> None:
    sub = S.submit_review(a[submitter], cid)
    S.legal_decide(a["legal"], sub["review_id"],
                   {"decision": "clear", "comment": "已核对变量、币种单位与显式引用依赖"})
    S.approve_review(a["approver"], sub["review_id"],
                      {"decision": "approved", "comment": "同意按当前工作稿出具正式稿（通用文书批准）"})


def _rev(officer: dict[str, Any], cid: str) -> int:
    return S.contract_detail(officer, cid)["contract"]["work_revision"]


def _gate(officer: dict[str, Any], cid: str) -> dict[str, Any]:
    return D.overview(officer, cid)["gate"]


def _fact(gate: dict[str, Any], key: str) -> dict[str, Any]:
    return next(f for f in gate["facts"] if f["risk_key"] == key)


def _clearance(gate: dict[str, Any], key: str) -> dict[str, Any]:
    return next(t for t in gate["trace"] if t["risk_key"] == key)["clearance"]


# 每个小合同共用的标准条款组合（稳定 id 在各合同内独立，不跨合同借用）
def _standard_clauses(officer, cid: str, *, warranty_text: str | None = None,
                     advance_text: str | None = None, def_text: str | None = None,
                     liab_text: str | None = None) -> None:
    _cl(officer, cid, "c_contact", "联系人与送达",
        "本合同联系人：⟦v:contact_name⟧，联系电话 ⟦v:contact_phone⟧。")
    _cl(officer, cid, "c_price", "合同总价", "本合同含税总价为 ⟦v:contract_amount⟧。")
    _cl(officer, cid, "c_adv", "预付款比例",
        advance_text or "预付款比例为 ⟦v:advance_ratio⟧。")
    _cl(officer, cid, "c_liab_def", "责任定义与排除项",
        def_text or "本合同赔偿责任上限指累计直接损失最高限额；故意或重大过失、人身伤害、保密义务违反不受上限限制（排除项）。")
    _cl(officer, cid, "c_liab", "赔偿责任上限",
        liab_text or "除 ⟦r:c_liab_def⟧ 的排除情形外，累计赔偿责任上限为 ⟦v:liability_cap⟧，以 ⟦v:contract_amount⟧ 为基数核对倍数。")
    _cl(officer, cid, "c_warr", "质量保修期限",
        warranty_text or "工程保修期为 ⟦v:warranty_months⟧，自竣工验收合格签署移交文件之日起算。")
    _cl(officer, cid, "c_misc", "附则", "本平台全部条款为虚构商业约定，不构成真实法律效力，不调用电子签服务。")


def _standard_vars(officer, cid: str, *, total=("1000000", "元"), cap=("1000000", "元"),
                   ratio=("0.30", "（合同总价比例）"), warranty=("18", "个月"),
                   contact=("王经办", "")) -> None:
    _var(officer, cid, "contact_name", "联系人", "text", contact[0], contact[1])
    _var(officer, cid, "contact_phone", "联系电话", "text", "13800000000", "")
    _var(officer, cid, "contract_amount", "合同含税总价", "amount", total[0], total[1])
    _var(officer, cid, "advance_ratio", "预付款比例", "ratio", ratio[0], ratio[1])
    _var(officer, cid, "liability_cap", "赔偿责任上限", "amount", cap[0], cap[1])
    _var(officer, cid, "warranty_months", "质量保修期", "term", warranty[0], warranty[1])


# --------------------------------------------------------------------------- #
# 主情景：样例叙事 + 六个规定验证点
# --------------------------------------------------------------------------- #
def scenario_deviation_governance(_a: dict[str, dict[str, Any]], c) -> dict[str, Any]:
    # 本情景需要新增的管理员/三岗负责人/代理/第二经办账号，自行装载完整演员表
    a = actors()
    out: dict[str, Any] = {"contracts": {}}

    # ======================================================================= #
    # G：题目样例主线 —— 总价100万/责任100万/预付30%/保修18月，三岗窄范围批准；
    #    仅改联系人沿原批；总价改50万、责任仍100万 -> 2倍 -> 新责任例外。
    # ======================================================================= #
    G = _new_contract(a["officer"], "deviation_golden",
                      "偏离治理样例合同（100万/100万/预付30%/保修18月）")
    out["contracts"]["golden"] = G
    # 夹带稿（申请时的诉求值）：预付 80%、责任 2 倍、保修 18 月
    _cl(a["officer"], G, "g_contact", "联系人与送达",
        "本合同联系人：⟦v:contact_name⟧，联系电话 ⟦v:contact_phone⟧；送达地址以本条登记为准。")
    _cl(a["officer"], G, "g_price", "合同总价", "2.1 本合同含税总价为 ⟦v:contract_amount⟧。")
    _cl(a["officer"], G, "g_advance", "预付款比例",
        "2.2 预付款比例为 ⟦v:advance_ratio⟧，预付款金额为 ⟦v:advance_amount⟧。")
    _cl(a["officer"], G, "g_liability_def", "责任定义与排除项",
        "3.1 本合同所称赔偿责任上限，指承包人违约应承担的直接损失累计赔偿最高限额；"
        "因故意或重大过失、人身伤害、保密义务违反产生的赔偿不受该上限限制（排除项）。")
    _cl(a["officer"], G, "g_liability", "赔偿责任上限",
        "3.2 除 ⟦r:g_liability_def⟧ 约定的排除情形外，累计赔偿责任上限为 ⟦v:liability_cap⟧，"
        "并以 ⟦v:contract_amount⟧ 为基数核对倍数。")
    _cl(a["officer"], G, "g_warranty", "质量保修期限",
        "4.1 工程保修期为 ⟦v:warranty_months⟧，自竣工验收合格签署移交文件之日起算。")
    _cl(a["officer"], G, "g_misc", "附则", "7.1 本合同为虚构商业约定，不构成真实法律意见。")
    _var(a["officer"], G, "contact_name", "联系人", "text", "王经办", "")
    _var(a["officer"], G, "contact_phone", "联系电话", "text", "138-0000-0000", "")
    _var(a["officer"], G, "contract_amount", "合同含税总价", "amount", "1000000", "元")
    _var(a["officer"], G, "advance_ratio", "预付款比例", "ratio", "0.80", "（合同总价比例）")
    _var(a["officer"], G, "advance_amount", "预付款金额", "amount", "800000", "元")
    _var(a["officer"], G, "liability_cap", "赔偿责任上限金额", "amount", "2000000", "元")
    _var(a["officer"], G, "warranty_months", "质量保修期", "term", "18", "个月")

    ov = D.overview(a["officer"], G)
    gate0 = ov["gate"]
    f_adv, f_liab, f_warr = (_fact(gate0, k) for k in
                             ("advance_ratio", "liability_multiple", "warranty_months"))
    c.add("样例·风险事实全部来自确认变量：预付80%/责任2.0倍/保修18月均判为偏离",
          f_adv["status"] == "exceed" and abs(f_adv["metric_value"] - 0.8) < 1e-9
          and f_liab["status"] == "exceed" and abs(f_liab["metric_value"] - 2.0) < 1e-9
          and f_warr["status"] == "exceed" and abs(f_warr["metric_value"] - 18.0) < 1e-9,
          {"advance": f_adv["metric_display"], "liability": f_liab["metric_display"],
           "warranty": f_warr["metric_display"]})
    c.add("样例·依赖闭包追踪条款组合与显式引用：责任闭包含 g_liability→g_liability_def，联系人条不在任何闭包",
          {"liab_clauses": f_liab["dependency"]["clause_ids"],
           "warr_clauses": f_warr["dependency"]["clause_ids"]},
          "g_liability_def" in f_liab["dependency"]["clause_ids"]
          and any(e["source_id"] == "g_liability" and e["target_id"] == "g_liability_def"
                  for e in f_liab["dependency"]["ref_edges"])
          and "g_contact" not in f_warr["dependency"]["clause_ids"]
          and "g_contact" not in f_adv["dependency"]["clause_ids"])
    c.add("样例·尚无批准时外发门禁阻断三项偏离（DEVIATION_SCOPE_REQUIRED）",
          not gate0["ok"] and {b["risk_key"] for b in gate0["blockers"]} == set(POL_KEYS)
          and all(b["code"] == "DEVIATION_SCOPE_REQUIRED" for b in gate0["blockers"]),
          {"blockers": [b["code"] for b in gate0["blockers"]]})

    # ---- 三岗例外申请：真实专家任务各 10 分钟 ----
    r_adv = D.create_request(a["officer"], G, {"risk_key": "advance_ratio",
        "reason": "业务员借法务同意保修放宽至18个月的话题，顺手要求预付款从三成改到八成",
        "requested_metric": 0.8})
    r_liab = D.create_request(a["officer"], G, {"risk_key": "liability_multiple",
        "reason": "对方要求赔偿责任上限提高到合同总价两倍", "requested_metric": 2.0})
    r_warr = D.create_request(a["officer"], G, {"risk_key": "warranty_months",
        "reason": "法务已同意保修期由12个月放宽到18个月（仅保修议题）", "requested_metric": 18})
    ov = D.overview(a["officer"], G)
    full_tasks = [t for t in ov["tasks"] if t["kind"] == "full_review"]
    task_by_risk = {t["risk_key"]: t for t in full_tasks if t["request_id"] in
                    {r_adv["request_id"], r_liab["request_id"], r_warr["request_id"]}}
    c.add("样例·三个偏离申请各生成一条真实专家审阅任务（10分钟，指派对应岗位负责人）",
          len(task_by_risk) == 3
          and all(t["workload_minutes"] == 10 and t["status"] == "pending" for t in task_by_risk.values())
          and task_by_risk["advance_ratio"]["expert_account_id"] == "acc_cfo"
          and task_by_risk["liability_multiple"]["expert_account_id"] == "acc_liability_head"
          and task_by_risk["warranty_months"]["expert_account_id"] == "acc_quality_head",
          {"tasks": [{"risk": t["risk_key"], "expert": t["expert_name"], "min": t["workload_minutes"]}
                     for t in task_by_risk.values()]})

    # ---- 审批权限红线：本人不能批本人申请 ----
    r_self = D.create_request(a["cfo"], G, {"risk_key": "advance_ratio",
        "reason": "财务总监本人发起的预付款申请（用于验证自批禁止）", "requested_metric": 0.5})
    c.expect_raises("审批人不能批准本人申请（CFO 自申请自批被 SELF_APPROVAL_FORBIDDEN 拒绝）",
                    lambda: D.decide_request(a["cfo"], r_self["request_id"],
                                             {"decision": "approved", "scope": {"bound_value": 0.5}}),
                    code="SELF_APPROVAL_FORBIDDEN", status=403)
    c.expect_raises("法务账号无权批准保修偏离（非对应岗位且无代理）",
                    lambda: D.decide_request(a["legal"], r_warr["request_id"],
                                             {"decision": "approved", "scope": {"bound_value": 18}}),
                    code="POSITION_NOT_AUTHORIZED", status=403)

    # ---- 岗位代理：须有适用范围（风险/上限/币种/有效期） ----
    delg = D.create_delegation(a["admin"], {
        "position_id": "pos_cfo", "delegate_account_id": "acc_cfo_deputy",
        "risk_keys": ["advance_ratio"], "max_bound": 0.60, "currency_scope": "CNY",
        "valid_days": 30,
        "reason": "CFO 出差期间授权副总监审批预付款偏离，仅限人民币、比例上限60%"})
    c.expect_raises("岗位代理不能批授权范围外风险（副总监批保修 -> POSITION_NOT_AUTHORIZED）",
                    lambda: D.decide_request(a["deputy"], r_warr["request_id"],
                                             {"decision": "approved", "scope": {"bound_value": 18}}),
                    code="POSITION_NOT_AUTHORIZED", status=403)
    c.expect_raises("岗位代理不能超出代理上限（副总监批预付80% > 授权60% -> DELEGATION_SCOPE_EXCEEDED）",
                    lambda: D.decide_request(a["deputy"], r_adv["request_id"],
                                            {"decision": "approved", "scope": {"bound_value": 0.8}}),
                    code="DELEGATION_SCOPE_EXCEEDED", status=403)
    # 代理批准可以比申请更窄：80% 申请 -> 只批 30%（正是样例立场值）
    a1 = D.decide_request(a["deputy"], r_adv["request_id"],
                          {"decision": "approved", "comment": "同意按公司立场上限30%执行，超出部分不批",
                           "scope": {"bound_value": 0.30, "currency": "CNY"}})
    c.add("岗位代理在适用范围内批准更窄范围（申请80%→批准30%，记录代理授权 id）",
          a1["status"] == "approved" and a1["bound_value"] == 0.30 and a1["narrowed"] is True
          and a1["authority"] == "delegation" and a1["via_delegation_id"] == delg["id"], a1)
    # 负责人批准比申请更窄：责任 2 倍申请 -> 只批 1 倍（样例值）
    l1 = D.decide_request(a["liab"], r_liab["request_id"],
                          {"decision": "approved", "comment": "责任上限收敛到总价1倍，明确币种CNY与条款组合",
                           "scope": {"bound_value": 1.0, "currency": "CNY"}})
    c.add("法务总监窄批责任上限（申请2倍→批准1倍，明确币种/上限/条款组合指纹）",
          l1["status"] == "approved" and l1["bound_value"] == 1.0 and l1["narrowed"] is True
          and l1["authority"] == "primary" and bool(l1["scope_fingerprint"]), l1)
    w1 = D.decide_request(a["quality"], r_warr["request_id"],
                           {"decision": "approved", "comment": "同意保修18个月，仅限保修议题，不得移用",
                            "scope": {"bound_value": 18}})
    c.add("质量总监批准保修18个月（与法务同意范围一致）",
          w1["status"] == "approved" and w1["bound_value"] == 18.0, w1)
    # 批准宽于申请被拒（用一个新的保修申请）
    r_w2 = D.create_request(a["officer"], G, {"risk_key": "warranty_months",
        "reason": "补充申请用于验证不能批准比申请更宽", "requested_metric": 12})
    c.expect_raises("负责人不能批准比申请更宽的范围（申请12→批20 被 SCOPE_WIDER_THAN_REQUEST 拒绝）",
                    lambda: D.decide_request(a["quality"], r_w2["request_id"],
                                             {"decision": "approved", "scope": {"bound_value": 20}}),
                    code="SCOPE_WIDER_THAN_REQUEST", status=422)

    # ---- 经办按获准的窄范围把稿子改回样例值：30% / 30万 / 责任100万 ----
    _var(a["officer"], G, "advance_ratio", "预付款比例", "ratio", "0.30", "（合同总价比例）")
    _var(a["officer"], G, "advance_amount", "预付款金额", "amount", "300000", "元")
    _var(a["officer"], G, "liability_cap", "赔偿责任上限金额", "amount", "1000000", "元")
    gate_base = _gate(a["officer"], G)
    c.add("改到获准窄范围后：预付30%/责任1倍回到立场边界，保修18仍偏离但有 W1 覆盖",
          _fact(gate_base, "advance_ratio")["status"] == "compliant"
          and _fact(gate_base, "liability_multiple")["status"] == "compliant"
          and _fact(gate_base, "warranty_months")["status"] == "exceed"
          and gate_base["ok"] is True,
          {"statuses": {f["risk_key"]: f["status"] for f in gate_base["facts"]},
           "blockers": gate_base["blockers"]})
    cl_base = {t["risk_key"]: t["clearance"] for t in gate_base["trace"]}
    c.add("样例基线·每项外发承诺都追到适用批准（A1代理预付/L1责任/W1保修，指纹匹配）",
          cl_base["advance_ratio"]["basis"] == "scope_approval" and cl_base["advance_ratio"]["approval_id"] == a1["approval_id"]
          and cl_base["liability_multiple"]["approval_id"] == l1["approval_id"]
          and cl_base["warranty_months"]["approval_id"] == w1["approval_id"]
          and cl_base["advance_ratio"]["via_delegation_id"] == delg["id"],
          {k: {"basis": v.get("basis"), "approval": (v.get("approval_id") or "")[:16],
               "bound": v.get("bound_value"), "narrowed": v.get("narrowed")} for k, v in cl_base.items()})

    # ---- 通用审核闸门 + 首次正式外发（全稿），门禁追溯落包 ----
    _legacy_approve(a, G)
    rev_g1 = _rev(a["officer"], G)
    sent1 = S.issue_package(a["officer"], G, {"format": "full", "base_revision": rev_g1,
                                              "note": "样例基线正式稿（三岗范围批准齐备）"})
    pid_g1 = sent1["package"]["id"]
    trace1 = {t["risk_key"]: (t["clearance"] or {}).get("approval_id") for t in sent1["deviation_trace"]}
    c.add("样例基线·正式整稿发送成功且包内追溯三岗批准",
          bool(pid_g1) and trace1["advance_ratio"] == a1["approval_id"]
          and trace1["liability_multiple"] == l1["approval_id"]
          and trace1["warranty_months"] == w1["approval_id"], {"package": pid_g1, "trace": trace1})
    tr_pkg = D.package_trace(a["officer"], pid_g1)
    c.add("发包后可凭包 ID 读取偏离追溯（内部接口），对方账号读取被 403",
          tr_pkg["deviation_trace"] is not None and len(tr_pkg["deviation_trace"]) == 3,
          {"trace_keys": [t["risk_key"] for t in (tr_pkg["deviation_trace"] or [])]})
    c.expect_raises("对方账号访问偏离总览被 403（内部审批数据不外泄）",
                    lambda: D.overview(a["counter"], G), code="FORBIDDEN_ROLE", status=403)
    c.expect_raises("对方账号读取包偏离追溯被 403",
                    lambda: D.package_trace(a["counter"], pid_g1), code="FORBIDDEN_ROLE", status=403)
    applied_g1 = S.apply_package(a["counter"], pid_g1)
    c.add("样例基线·对方收件端核验应用整稿成功", applied_g1["ok"] is True, {"snapshot": applied_g1["snapshot_id"]})

    # ---- 仅改联系人：依赖复核 3 分钟沿原范围；全审反事实 3×10=30 ----
    _var(a["officer"], G, "contact_name", "联系人", "text", "王经理（联系人变更）", "")
    recheck = D.dependency_recheck(a["officer"], G)
    reused_ids = {r["approval_id"] for r in recheck["reused"]}
    c.add("仅改联系人·依赖闭包指纹不变，三项原批准全部沿原范围保留（被保留依据=批准ID+条款组合）",
          len(recheck["reused"]) == 3
          and reused_ids == {a1["approval_id"], l1["approval_id"], w1["approval_id"]}
          and all(not ch["changes"] for ch in recheck["dependency_changes"]),
          {"reused": [{"risk": r["risk_key"], "approval": r["approval_id"][:16]} for r in recheck["reused"]],
           "changes": recheck["dependency_changes"]})
    wl = recheck["workload"]
    c.add("仅改联系人·真实工时对照：全审反事实三专家各10分钟共30；依赖复核真实任务3分钟（省27）",
          wl["full_review_counterfactual"]["total_minutes"] == 30
          and wl["dependency_bound_actual"]["total_minutes"] == 3
          and wl["saved_minutes"] == 27 and recheck["task_id"],
          {"full_review": wl["full_review_counterfactual"]["total_minutes"],
           "recheck_task": recheck["task_id"]})
    ov = D.overview(a["officer"], G)
    recheck_tasks = [t for t in ov["tasks"] if t["kind"] == "dependency_recheck"]
    full_after_contact = [t for t in ov["tasks"] if t["kind"] == "full_review"]
    c.add("仅改联系人·数据库存在真实的3分钟依赖复核专家任务，且没有为联系人改动新建10分钟全审任务",
          len(recheck_tasks) == 1 and recheck_tasks[0]["workload_minutes"] == 3
          and recheck_tasks[0]["status"] == "done"
          and len(full_after_contact) == 5,  # 3 主线 + r_self + r_w2
          {"recheck_tasks": len(recheck_tasks), "full_tasks": len(full_after_contact)})
    _legacy_approve(a, G)
    rev_g2 = _rev(a["officer"], G)
    sent2 = S.issue_package(a["officer"], G, {"format": "delta", "base_revision": rev_g2,
                                              "note": "仅变更联系人（依赖复核后沿原偏离范围）"})
    trace2 = {t["risk_key"]: (t["clearance"] or {}).get("approval_id") for t in sent2["deviation_trace"]}
    c.add("仅改联系人·变更包发送成功，追溯仍指向原三岗批准（无重复审批）",
          bool(sent2["package"]["id"]) and trace2["warranty_months"] == w1["approval_id"]
          and trace2["liability_multiple"] == l1["approval_id"]
          and trace2["advance_ratio"] == a1["approval_id"],
          {"package": sent2["package"]["id"], "trace": trace2})
    S.apply_package(a["counter"], sent2["package"]["id"])

    # ---- 总价改 50 万、责任仍 100 万 -> 责任 2 倍；旧保修批准绝不替责任放行 ----
    _var(a["officer"], G, "contract_amount", "合同含税总价", "amount", "500000", "元")
    gate_h = _gate(a["officer"], G)
    liab_h = _fact(gate_h, "liability_multiple")
    c.add("总价50万/责任100万·责任倍数实时变为 2.0（追踪总价前提变化）",
          liab_h["status"] == "exceed" and abs(liab_h["metric_value"] - 2.0) < 1e-9,
          {"metric": liab_h["metric_display"]})
    blocker_codes = {(b["risk_key"], b["code"]) for b in gate_h["blockers"]}
    c.add("总价变化后责任旧范围 L1 上限1倍不再覆盖2倍 -> DEVIATION_SCOPE_BOUND_EXCEEDED 阻断",
          ("liability_multiple", "DEVIATION_SCOPE_BOUND_EXCEEDED") in blocker_codes,
          {"blockers": [{"risk": b["risk_key"], "code": b["code"]} for b in gate_h["blockers"]]})
    c.add("旧保修批准 W1 仍只覆盖保修（18月），门禁中保修条目仍为 scope_approval=W1，未被挪用替责任放行",
          _clearance(gate_h, "warranty_months")["basis"] == "scope_approval"
          and _clearance(gate_h, "warranty_months")["approval_id"] == w1["approval_id"]
          and _clearance(gate_h, "liability_multiple")["basis"] == "bound_exceeded",
          {"warranty_clearance": _clearance(gate_h, "warranty_months"),
           "liability_clearance": _clearance(gate_h, "liability_multiple")})
    # 预付金额未随总价调整导致变量间冲突——引擎同样列出，不挑有利一边
    c.add("总价变动引发预付金额与比例变量不一致时被列为 RISK_VARIABLE_INCONSISTENCY（不默认仍30%）",
          any(b["risk_key"] == "advance_ratio" and b["code"] == "DEVIATION_FACT_CONFLICT"
              for b in gate_h["blockers"]),
          {"advance_problems": [p["code"] for p in _fact(gate_h, "advance_ratio")["problems"]]})

    _legacy_approve(a, G)
    rev_g3 = _rev(a["officer"], G)
    pkgs_before = len(S.contract_detail(a["officer"], G)["outbound_packages"])
    err_block = c.expect_raises(
        "总价改50万后直接外发被服务端门禁 403 DEVIATION_GATE_BLOCKED（前端无法改状态绕过）",
        lambda: S.issue_package(a["officer"], G, {"format": "full", "base_revision": rev_g3,
                                                  "deviation_approved": True, "skip_gate": True}),
        code="DEVIATION_GATE_BLOCKED", status=403)
    pkgs_after = len(S.contract_detail(a["officer"], G)["outbound_packages"])
    c.add("门禁阻断时数据库不产生新发包事实", pkgs_after == pkgs_before,
          {"before": pkgs_before, "after": pkgs_after,
           "liability_blocker": [b for b in (err_block.details.get("blockers") if err_block else [])
                                 if b["risk_key"] == "liability_multiple"]})

    # ---- 路线一：重新取得责任例外（2倍新范围 L2）；并把预付金额改回与30%一致 ----
    r_liab2 = D.create_request(a["officer"], G, {"risk_key": "liability_multiple",
        "reason": "总价下调至50万但责任上限维持100万，倍数变为2倍，重新申请责任例外",
        "requested_metric": 2.0})
    l2 = D.decide_request(a["liab"], r_liab2["request_id"],
                          {"decision": "approved", "comment": "按新总价前提批准2倍范围，绑定当前条款组合",
                           "scope": {"bound_value": 2.0, "currency": "CNY"}})
    _var(a["officer"], G, "advance_amount", "预付款金额", "amount", "150000", "元")  # 50万×30%
    gate_resolved = _gate(a["officer"], G)
    cl_resolved = {t["risk_key"]: t["clearance"] for t in gate_resolved["trace"]}
    c.add("重新取得责任例外 L2 且修正预付金额后门禁恢复通过；责任追溯指向新批准 L2 而非旧 L1/W1",
          gate_resolved["ok"] is True
          and cl_resolved["liability_multiple"]["approval_id"] == l2["approval_id"]
          and cl_resolved["warranty_months"]["approval_id"] == w1["approval_id"]
          and cl_resolved["advance_ratio"]["approval_id"] == a1["approval_id"],
          {"liability": cl_resolved["liability_multiple"].get("approval_id"),
           "new_l2": l2["approval_id"], "ok": gate_resolved["ok"],
           "blockers": gate_resolved["blockers"]})
    _legacy_approve(a, G)
    rev_g4 = _rev(a["officer"], G)
    sent3 = S.issue_package(a["officer"], G, {"format": "full", "base_revision": rev_g4,
                                              "note": "总价调整后取得新责任例外的正式稿"})
    trace3 = {t["risk_key"]: (t["clearance"] or {}).get("approval_id") for t in sent3["deviation_trace"]}
    c.add("新责任例外下正式发送成功，三项承诺各自追到正确适用批准",
          bool(sent3["package"]["id"]) and trace3["liability_multiple"] == l2["approval_id"]
          and trace3["warranty_months"] == w1["approval_id"]
          and trace3["advance_ratio"] == a1["approval_id"], {"trace": trace3})
    out["golden_final_package"] = sent3["package"]["id"]

    # ======================================================================= #
    # G2：引用责任定义变化（条款正文/引用闭包变化）-> 旧范围失配 -> 新批准
    # ======================================================================= #
    G2 = _new_contract(a["officer"], "dev_ref_change", "验证点·引用责任定义变化")
    out["contracts"]["ref_change"] = G2
    _standard_clauses(a["officer"], G2)
    # 责任处于 2 倍偏离（cap 200万 / total 100万）并已取得 2 倍范围批准，
    # 这样责任定义/排除项引用一变化，旧范围指纹失配就必须阻断并重新批准。
    _standard_vars(a["officer"], G2, cap=("2000000", "元"), warranty=("12", "个月"))
    r0 = D.create_request(a["officer"], G2, {"risk_key": "liability_multiple",
        "reason": "责任上限2倍偏离，绑定当前责任定义与排除项条款组合", "requested_metric": 2.0})
    l0 = D.decide_request(a["liab"], r0["request_id"],
                          {"decision": "approved", "scope": {"bound_value": 2.0, "currency": "CNY"}})
    _legacy_approve(a, G2)
    S.issue_package(a["officer"], G2, {"format": "full", "base_revision": _rev(a["officer"], G2)})
    # 仅改责任定义条款正文（增加排除项措辞），数字变量不动
    d = S.contract_detail(a["officer"], G2)
    def_cl = next(cl for cl in d["clauses"] if cl["id"] == "c_liab_def")
    S.update_clause(a["officer"], G2, "c_liab_def",
                    {"title": def_cl["title"],
                     "text": def_cl["text"] + "另：监理指令导致的返工损失亦计入排除项范围。"})
    gate_r = _gate(a["officer"], G2)
    b_ref = next((b for b in gate_r["blockers"] if b["risk_key"] == "liability_multiple"), None)
    c.add("引用责任定义变化·即使金额变量不变，责任依赖指纹失配，报 DEVIATION_SCOPE_DEPENDENCY_CHANGED",
          b_ref is not None and b_ref["code"] == "DEVIATION_SCOPE_DEPENDENCY_CHANGED"
          and any(ch.get("type") == "clause_text_changed" and ch.get("clause_id") == "c_liab_def"
                  for ch in (b_ref.get("changes") or [])),
          {"blocker": b_ref})
    _legacy_approve(a, G2)
    c.expect_raises("责任定义变化后旧批准不能放行，外发被阻断",
                    lambda: S.issue_package(a["officer"], G2,
                                            {"format": "full", "base_revision": _rev(a["officer"], G2)}),
                    code="DEVIATION_GATE_BLOCKED", status=403)
    r1 = D.create_request(a["officer"], G2, {"risk_key": "liability_multiple",
        "reason": "责任定义与排除项已修订，按新条款组合重新申请2倍范围", "requested_metric": 2.0})
    l1n = D.decide_request(a["liab"], r1["request_id"],
                            {"decision": "approved", "scope": {"bound_value": 2.0, "currency": "CNY"}})
    _legacy_approve(a, G2)
    sent_r = S.issue_package(a["officer"], G2, {"format": "full", "base_revision": _rev(a["officer"], G2)})
    tr_r = {t["risk_key"]: (t["clearance"] or {}).get("approval_id") for t in sent_r["deviation_trace"]}
    c.add("按新责任定义取得新范围批准后发送成功，追溯到新批准（旧批准行保留不删）",
          tr_r["liability_multiple"] == l1n["approval_id"] and tr_r["liability_multiple"] != l0["approval_id"],
          {"old": l0["approval_id"], "new": l1n["approval_id"]})
    conn = connect()
    try:
        old_ap = conn.execute("SELECT status FROM deviation_approvals WHERE id=?", (l0["approval_id"],)).fetchone()
    finally:
        conn.close()
    c.add("旧范围批准记录仍在且状态 active（只追加、不抹历史）", old_ap["status"] == "active", {"status": old_ap["status"]})

    # ======================================================================= #
    # G3：同金额不同币种、无换算约定不得算比例；有明确 fx 约定后可算
    # ======================================================================= #
    G3 = _new_contract(a["officer"], "dev_currency", "验证点·同金额不同币种")
    out["contracts"]["currency"] = G3
    _standard_clauses(a["officer"], G3)
    _standard_vars(a["officer"], G3, total=("1000000", "元"), cap=("1000000", "美元"),
                   warranty=("12", "个月"))
    gate_c = _gate(a["officer"], G3)
    f_liab_c = _fact(gate_c, "liability_multiple")
    b_cur = next((b for b in gate_c["blockers"] if b["risk_key"] == "liability_multiple"), None)
    c.add("同金额不同币种·总价100万元(CNY)与责任100万(USD)无换算约定：倍数保持待补(None)，不默认1倍/0",
          f_liab_c["status"] == "unverifiable_currency" and f_liab_c["metric_value"] is None
          and b_cur is not None and b_cur["code"] == "DEVIATION_FACT_CURRENCY_UNVERIFIABLE"
          and any(p["code"] == "RISK_CURRENCY_MISMATCH" for p in f_liab_c["problems"]),
          {"fact_status": f_liab_c["status"], "metric": f_liab_c["metric_value"],
           "problems": [p["code"] for p in f_liab_c["problems"]]})
    _legacy_approve(a, G3)
    c.expect_raises("跨币种无换算约定时外发被门禁阻断",
                    lambda: S.issue_package(a["officer"], G3,
                                            {"format": "full", "base_revision": _rev(a["officer"], G3)}),
                    code="DEVIATION_GATE_BLOCKED", status=403)
    # 明确换算约定变量 USD/CNY=7.2 -> 责任 720 万 CNY / 总价 100 万 = 7.2 倍
    _var(a["officer"], G3, "fx_usd_cny", "美元兑人民币折算约定", "fx_rate", "7.2", "USD/CNY")
    gate_fx = _gate(a["officer"], G3)
    f_fx = _fact(gate_fx, "liability_multiple")
    c.add("补充明确换算约定 fx_rate(USD/CNY=7.2) 后倍数可算为 7.2（仍超立场，需例外）",
          f_fx["status"] == "exceed" and abs(f_fx["metric_value"] - 7.2) < 1e-6,
          {"metric": f_fx["metric_display"]})
    # 岗位内部权限上限 2 倍，7.2 倍超出 -> 管理员先调整立场岗位权限（审计留痕），再批准
    D.update_policy(a["admin"], "liability_multiple", {"authority_ceiling": 8.0})
    r_fx = D.create_request(a["officer"], G3, {"risk_key": "liability_multiple",
        "reason": "美元责任上限按明确换算约定折算后为7.2倍，申请例外", "requested_metric": 7.2})
    l_fx = D.decide_request(a["liab"], r_fx["request_id"],
                             {"decision": "approved", "scope": {"bound_value": 7.2, "currency": "CNY"}})
    c.add("管理员调整岗位权限上限后，法务总监在新权限内批准7.2倍换算范围",
          l_fx["status"] == "approved" and l_fx["bound_value"] == 7.2, l_fx)
    _legacy_approve(a, G3)
    sent_c = S.issue_package(a["officer"], G3, {"format": "full", "base_revision": _rev(a["officer"], G3)})
    c.add("币种换算路径闭环：发送成功且责任追溯到该批准",
          (sent_c["deviation_trace"][1]["clearance"] or {}).get("approval_id") == l_fx["approval_id"],
          {"trace": [t["clearance"].get("approval_id") for t in sent_c["deviation_trace"]]})

    # ======================================================================= #
    # G4：月数改单位（18个月 -> 18日 -> 18年 -> 恢复），单位归一与指纹追踪
    # ======================================================================= #
    G4 = _new_contract(a["officer"], "dev_unit", "验证点·月数改单位")
    out["contracts"]["unit"] = G4
    _standard_clauses(a["officer"], G4)
    _standard_vars(a["officer"], G4, warranty=("18", "个月"))
    r_u1 = D.create_request(a["officer"], G4, {"risk_key": "warranty_months",
        "reason": "保修18个月例外", "requested_metric": 18})
    w_u1 = D.decide_request(a["quality"], r_u1["request_id"],
                              {"decision": "approved", "scope": {"bound_value": 18}})
    _legacy_approve(a, G4)
    S.issue_package(a["officer"], G4, {"format": "full", "base_revision": _rev(a["officer"], G4)})
    # 单位改成“日”，数值仍 18
    _var(a["officer"], G4, "warranty_months", "质量保修期", "term", "18", "日")
    gate_day = _gate(a["officer"], G4)
    f_day = _fact(gate_day, "warranty_months")
    c.add("月数改单位·18日归一为约0.59个月（不再被当成18个月），事实回到立场内",
          f_day["status"] == "compliant" and f_day["metric_value"] is not None
          and f_day["metric_value"] < 1.0 and abs(f_day["metric_value"] - 18 / 30.4375) < 0.01,
          {"months": f_day["metric_value"], "display": f_day["metric_display"]})
    c.add("单位变化使旧保修范围指纹失配，但当前事实合规 -> 按立场规则放行（不沿用旧例外也不阻断）",
          gate_day["ok"] is True and _clearance(gate_day, "warranty_months")["basis"] == "policy_within",
          {"clearance": _clearance(gate_day, "warranty_months")})
    _legacy_approve(a, G4)
    sent_day = S.issue_package(a["officer"], G4, {"format": "full", "base_revision": _rev(a["officer"], G4)})
    c.add("18日单位下发送成功，保修承诺按当前变量渲染为18日且无需例外", bool(sent_day["package"]["id"]),
          {"package": sent_day["package"]["id"]})
    # 单位改成“年”，18 年 = 216 个月，旧 18 个月批准绝不能覆盖
    _var(a["officer"], G4, "warranty_months", "质量保修期", "term", "18", "年")
    gate_year = _gate(a["officer"], G4)
    b_year = next((b for b in gate_year["blockers"] if b["risk_key"] == "warranty_months"), None)
    c.add("月数改单位·18年=216个月严重偏离；旧18月批准因单位身份变化+上限不足被阻断",
          _fact(gate_year, "warranty_months")["metric_value"] == 216.0
          and b_year is not None and b_year["code"] == "DEVIATION_SCOPE_DEPENDENCY_CHANGED"
          and any(ch.get("field") == "unit" for ch in (b_year.get("changes") or [])),
          {"blocker_code": b_year and b_year["code"], "changes": b_year and b_year.get("changes")})
    _legacy_approve(a, G4)
    c.expect_raises("18年状态下外发被门禁阻断",
                    lambda: S.issue_package(a["officer"], G4,
                                            {"format": "full", "base_revision": _rev(a["officer"], G4)}),
                    code="DEVIATION_GATE_BLOCKED", status=403)
    # 恢复“个月”，旧 W_U1 指纹与上限重新匹配，沿原批准放行
    _var(a["officer"], G4, "warranty_months", "质量保修期", "term", "18", "个月")
    gate_back = _gate(a["officer"], G4)
    c.add("单位恢复为个月后，原18月批准 W_U1 指纹重新匹配并覆盖，门禁通过",
          gate_back["ok"] is True
          and _clearance(gate_back, "warranty_months")["approval_id"] == w_u1["approval_id"],
          {"clearance": _clearance(gate_back, "warranty_months")})
    _legacy_approve(a, G4)
    sent_back = S.issue_package(a["officer"], G4, {"format": "full", "base_revision": _rev(a["officer"], G4)})
    c.add("恢复单位后发送成功并追溯原保修批准",
          (sent_back["deviation_trace"][2]["clearance"] or {}).get("approval_id") == w_u1["approval_id"],
          {"package": sent_back["package"]["id"]})

    # ======================================================================= #
    # G5：正文与变量冲突（硬编码 24 个月 / 百分之八十 vs 确认变量）
    # ======================================================================= #
    G5 = _new_contract(a["officer"], "dev_body_conflict", "验证点·正文与变量冲突")
    out["contracts"]["body_conflict"] = G5
    _standard_clauses(a["officer"], G5,
                       warranty_text="4.1 工程保修期为 ⟦v:warranty_months⟧（特别约定：本工程保修期统一为24个月），自验收合格起算。",
                       advance_text="2.2 预付款比例为 ⟦v:advance_ratio⟧；双方特别约定预付款比例按百分之八十执行。")
    _standard_vars(a["officer"], G5, warranty=("18", "个月"))
    gate_bc = _gate(a["officer"], G5)
    codes_bc = {(b["risk_key"], b["code"]) for b in gate_bc["blockers"]}
    c.add("正文与变量冲突·保修硬编码24个月 vs 变量18个月 -> BODY_VARIABLE_CONFLICT",
          ("warranty_months", "DEVIATION_FACT_CONFLICT") in codes_bc
          and any(p["code"] == "BODY_VARIABLE_CONFLICT" and p.get("body_months") == 24.0
                  and p.get("variable_months") == 18.0
                  for p in _fact(gate_bc, "warranty_months")["problems"]),
          {"warranty_problems": _fact(gate_bc, "warranty_months")["problems"]})
    c.add("正文与变量冲突·预付正文“百分之八十” vs 变量0.30 -> 同样列冲突（不挑有利一边）",
          ("advance_ratio", "DEVIATION_FACT_CONFLICT") in codes_bc
          and any(p["code"] == "BODY_VARIABLE_CONFLICT" and p.get("body_fraction") == 0.8
                  and abs(p.get("variable_fraction") - 0.3) < 1e-9
                  for p in _fact(gate_bc, "advance_ratio")["problems"]),
          {"advance_problems": _fact(gate_bc, "advance_ratio")["problems"]})
    _legacy_approve(a, G5)
    c.expect_raises("存在正文/变量冲突时即使走完通用批准也被偏离门禁阻断",
                    lambda: S.issue_package(a["officer"], G5,
                                            {"format": "full", "base_revision": _rev(a["officer"], G5)}),
                    code="DEVIATION_GATE_BLOCKED", status=403)
    # 消除正文冲突：改为只保留标记引用
    d5 = S.contract_detail(a["officer"], G5)
    cw = next(cl for cl in d5["clauses"] if cl["id"] == "c_warr")
    ca = next(cl for cl in d5["clauses"] if cl["id"] == "c_adv")
    S.update_clause(a["officer"], G5, "c_warr", {"title": cw["title"],
        "text": "4.1 工程保修期为 ⟦v:warranty_months⟧，自竣工验收合格签署移交文件之日起算。"})
    S.update_clause(a["officer"], G5, "c_adv", {"title": ca["title"],
        "text": "2.2 预付款比例为 ⟦v:advance_ratio⟧。"})
    gate_fix = _gate(a["officer"], G5)
    c.add("删除矛盾硬编码后冲突清零；保修18月仍偏离，走正常例外批准",
          all(f["status"] != "conflict" for f in gate_fix["facts"])
          and _fact(gate_fix, "warranty_months")["status"] == "exceed",
          {"statuses": {f["risk_key"]: f["status"] for f in gate_fix["facts"]}})
    r_bc = D.create_request(a["officer"], G5, {"risk_key": "warranty_months",
        "reason": "正文冲突已消除，保修18个月申请例外", "requested_metric": 18})
    w_bc = D.decide_request(a["quality"], r_bc["request_id"],
                             {"decision": "approved", "scope": {"bound_value": 18}})
    _legacy_approve(a, G5)
    sent_bc = S.issue_package(a["officer"], G5, {"format": "full", "base_revision": _rev(a["officer"], G5)})
    c.add("冲突解决并取得批准后发送成功", bool(sent_bc["package"]["id"])
          and (sent_bc["deviation_trace"][2]["clearance"] or {}).get("approval_id") == w_bc["approval_id"],
          {"package": sent_bc["package"]["id"]})

    # ======================================================================= #
    # G6：审批后换申请人（第二经办）；批准归属与不可跨合同拼接
    # ======================================================================= #
    G6 = _new_contract(a["officer"], "dev_applicant", "验证点·审批后换申请人")
    out["contracts"]["applicant"] = G6
    _standard_clauses(a["officer"], G6)
    _standard_vars(a["officer"], G6, warranty=("18", "个月"))
    r_a = D.create_request(a["officer"], G6, {"risk_key": "warranty_months",
        "reason": "原经办王立业发起的保修18月申请", "requested_metric": 18})
    w_a = D.decide_request(a["quality"], r_a["request_id"],
                            {"decision": "approved", "scope": {"bound_value": 18}})
    c.expect_raises("第二经办人不能撤回原申请人的申请（NOT_APPLICANT）",
                    lambda: D.withdraw_request(a["officer2"], r_a["request_id"]),
                    code="NOT_APPLICANT", status=403)
    r_b = D.create_request(a["officer2"], G6, {"risk_key": "warranty_months",
        "reason": "经办人交接后张敏复核并重新发起申请", "requested_metric": 18})
    ov6 = D.overview(a["officer2"], G6)
    req_b = next(r for r in ov6["requests"] if r["id"] == r_b["request_id"])
    c.add("换申请人·新申请归属第二经办张敏且生成新的专家任务；原批准仍绑定原申请/原申请人",
          req_b["applicant_id"] == "acc_officer2" and req_b["status"] == "submitted"
          and any(t["request_id"] == r_b["request_id"] and t["expert_account_id"] == "acc_quality_head"
                  for t in ov6["tasks"])
          and w_a["approval_id"], {"new_applicant": req_b["applicant_name"]})
    w_b = D.decide_request(a["quality"], r_b["request_id"],
                            {"decision": "approved", "scope": {"bound_value": 18}})
    _legacy_approve(a, G6, submitter="officer2")
    sent_a6 = S.issue_package(a["officer2"], G6, {"format": "full",
                                                  "base_revision": _rev(a["officer2"], G6)})
    tr6 = {t["risk_key"]: (t["clearance"] or {}).get("approval_id") for t in sent_a6["deviation_trace"]}
    c.add("换申请人后发送成功，门禁匹配最新申请对应的 W_B（旧 W_A 记录保留但不被拼接冒用）",
          tr6["warranty_months"] == w_b["approval_id"] and w_b["approval_id"] != w_a["approval_id"],
          {"used": tr6["warranty_months"], "old": w_a["approval_id"], "new": w_b["approval_id"]})
    # 跨合同拼接：G7 是另一份全立场内合同，门禁只查本合同批准，W_A/W_B 不可能被带入
    G7 = _new_contract(a["officer"], "dev_splice_target", "验证点·批准不可跨合同拼接")
    out["contracts"]["splice_target"] = G7
    _standard_clauses(a["officer"], G7)
    _standard_vars(a["officer"], G7, warranty=("12", "个月"))
    conn = connect()
    try:
        doc7 = S.load_working_doc(conn, G7)
        gate7 = D.issue_gate(conn, G7, doc7)
    finally:
        conn.close()
    c.add("员工不能拿 A 合同的通过记录拼接其他合同范围：G7 门禁中无任何 G6 批准，保修按立场内放行",
          gate7["ok"] is True
          and _clearance(gate7, "warranty_months")["basis"] == "policy_within"
          and all((t["clearance"] or {}).get("approval_id") not in (w_a["approval_id"], w_b["approval_id"])
                  for t in gate7["trace"]),
          {"warranty": _clearance(gate7, "warranty_months")})

    # ======================================================================= #
    # G8：外发瞬间撤例外 + 前端伪造状态发送被拒 + 内部原因不泄露
    # ======================================================================= #
    G8 = _new_contract(a["officer"], "dev_revoke", "验证点·外发瞬间撤例外")
    out["contracts"]["revoke"] = G8
    _standard_clauses(a["officer"], G8)
    _standard_vars(a["officer"], G8, warranty=("18", "个月"))
    r_v = D.create_request(a["officer"], G8, {"risk_key": "warranty_months",
        "reason": "保修18月例外（撤销测试）", "requested_metric": 18})
    w_v = D.decide_request(a["quality"], r_v["request_id"],
                            {"decision": "approved", "scope": {"bound_value": 18}})
    _legacy_approve(a, G8)
    rev8 = _rev(a["officer"], G8)
    pre = D.outgoing_check(a["officer"], G8)["gate"]
    c.add("撤例外前外发检查通过，保修依据 W_V",
          pre["ok"] is True and _clearance(pre, "warranty_months")["approval_id"] == w_v["approval_id"],
          {"clearance": _clearance(pre, "warranty_months")})
    REVOKE_MARKER = "REVOKE-INTERNAL-MARKER-7Q2-撤例外内部原因"
    D.revoke_approval(a["quality"], w_v["approval_id"],
                      {"reason": f"复核发现范围条款组合有误，立即撤销。{REVOKE_MARKER}"})
    post = D.outgoing_check(a["officer"], G8)["gate"]
    b_rev = next((b for b in post["blockers"] if b["risk_key"] == "warranty_months"), None)
    c.add("外发瞬间撤销例外后，门禁实时读到 revoked 状态并报 DEVIATION_SCOPE_REVOKED",
          post["ok"] is False and b_rev is not None and b_rev["code"] == "DEVIATION_SCOPE_REVOKED",
          {"blocker": b_rev})
    pkgs8_before = len(S.contract_detail(a["officer"], G8)["outbound_packages"])
    c.expect_raises("撤销后即使请求体伪造 deviation_approved/skip 标记，服务端仍拒绝发送",
                    lambda: S.issue_package(a["officer"], G8,
                                            {"format": "full", "base_revision": rev8,
                                             "deviation_approved": True, "client_gate_passed": True,
                                             "skip_deviation_gate": True,
                                             "scope_approval_ids": [w_v["approval_id"]]}),
                    code="DEVIATION_GATE_BLOCKED", status=403)
    pkgs8_after = len(S.contract_detail(a["officer"], G8)["outbound_packages"])
    c.add("撤销/伪造场景均未产生发包记录（未获范围不得发送）", pkgs8_after == pkgs8_before == 0,
          {"before": pkgs8_before, "after": pkgs8_after})
    ext8 = json.dumps(S.contract_detail(a["counter"], G8), ensure_ascii=False)
    ext_list = json.dumps(S.list_contracts(a["counter"]), ensure_ascii=False)
    c.add("撤销的内部原因/标记不出现在对方账号任何外部接口表面",
          REVOKE_MARKER not in ext8 and "撤例外内部原因" not in ext8 and REVOKE_MARKER not in ext_list,
          {"counter_detail_bytes": len(ext8)})

    # ======================================================================= #
    # G9：双方接受后才发现依赖算错 -> 保留已发稿/接受，停止定稿，开更正协商
    # ======================================================================= #
    G9 = _new_contract(a["officer"], "dev_correction", "验证点·接受后依赖算错更正")
    out["contracts"]["correction"] = G9
    _standard_clauses(a["officer"], G9)
    _standard_vars(a["officer"], G9, warranty=("18", "个月"))
    r_c = D.create_request(a["officer"], G9, {"risk_key": "warranty_months",
        "reason": "保修18月例外（更正案保留审批测试）", "requested_metric": 18})
    w_c = D.decide_request(a["quality"], r_c["request_id"],
                            {"decision": "approved", "scope": {"bound_value": 18}})
    _legacy_approve(a, G9)
    sent9 = S.issue_package(a["officer"], G9, {"format": "full", "base_revision": _rev(a["officer"], G9)})
    pid9 = sent9["package"]["id"]
    S.apply_package(a["counter"], pid9)
    b_acc = S.accept_draft(a["counter"], G9, {})
    a_acc = S.accept_draft(a["officer"], G9, {})
    c.add("更正场景·双方就同一哈希稿齐备接受进入待定稿",
          bool(b_acc.get("acceptance"))
          and a_acc["readiness"]["ready"] is True
          and a_acc["readiness"]["a"]["content_hash"] == a_acc["readiness"]["b"]["content_hash"],
          {"ready": a_acc["readiness"]["ready"], "hash": (a_acc["readiness"]["hash"] or "")[:12],
           "b_accepted": bool(b_acc.get("acceptance"))})
    corr = D.open_correction(a["admin"], G9, {
        "title": "双方接受后复核发现责任依赖计算错误",
        "finding": "重新核对 g_liab_def 排除项与总价变量依赖时发现：责任倍数口径误用未换算金额，"
                   "已发稿与双方接受事实保持不变，需开更正协商，不得删除过往审批",
        "package_id": pid9})
    c.add("开启更正协商案（open）并记录被保留的接受哈希",
          corr["status"] == "open" and bool(corr["case_id"]) and bool(corr["kept_accepted_hash"]), corr)
    c.expect_raises("存在未关闭更正案时定稿被 CORRECTION_OPEN 阻断（停止后续定稿）",
                    lambda: S.finalize_contract(a["approver"], G9), code="CORRECTION_OPEN", status=409)
    conn = connect()
    try:
        acc_n = conn.execute("SELECT COUNT(*) n FROM acceptances WHERE contract_id=?", (G9,)).fetchone()["n"]
        pkg_status = conn.execute("SELECT status FROM packages WHERE id=?", (pid9,)).fetchone()["status"]
        ap_status = conn.execute("SELECT status FROM deviation_approvals WHERE id=?",
                                (w_c["approval_id"],)).fetchone()["status"]
        fact_kinds = [r["kind"] for r in conn.execute(
            "SELECT kind FROM facts WHERE contract_id=? ORDER BY seq", (G9,)).fetchall()]
        corr_n = conn.execute("SELECT COUNT(*) n FROM correction_cases WHERE contract_id=? AND status='open'",
                              (G9,)).fetchone()["n"]
    finally:
        conn.close()
    c.add("更正后历史完整保留：2条接受、已发包状态、保修批准仍 active、更正事实在时间线、更正案 open",
          acc_n == 2 and pkg_status == "applied" and ap_status == "active" and corr_n == 1
          and "acceptance_recorded" in fact_kinds and "both_accepted" in fact_kinds
          and "correction_opened" in fact_kinds and "deviation_approved" in fact_kinds,
          {"acceptances": acc_n, "package_status": pkg_status, "approval_status": ap_status,
           "fact_kinds": fact_kinds})
    ext9 = S.contract_detail(a["counter"], G9)
    c.add("更正期间对方仍可看到已发稿与接受事实（外部视角就绪状态不变）",
          ext9["readiness"]["ready"] is True and ext9["packages"][0]["id"] == pid9,
          {"ready": ext9["readiness"]["ready"]})

    # ======================================================================= #
    # G10：改约路线 —— 总价下调致2倍后，把责任上限改回50万（1倍）即恢复放行
    # ======================================================================= #
    G10 = _new_contract(a["officer"], "dev_amend_route", "验证点·改约路线恢复")
    out["contracts"]["amend_route"] = G10
    _standard_clauses(a["officer"], G10)
    _standard_vars(a["officer"], G10, warranty=("12", "个月"))
    r_m = D.create_request(a["officer"], G10, {"risk_key": "liability_multiple",
        "reason": "责任1倍边界范围确认", "requested_metric": 1.0})
    l_m = D.decide_request(a["liab"], r_m["request_id"],
                            {"decision": "approved", "scope": {"bound_value": 1.0, "currency": "CNY"}})
    _var(a["officer"], G10, "contract_amount", "合同含税总价", "amount", "500000", "元")
    _legacy_approve(a, G10)
    c.expect_raises("改约前：总价50万/责任100万=2倍，门禁阻断",
                    lambda: S.issue_package(a["officer"], G10,
                                            {"format": "full", "base_revision": _rev(a["officer"], G10)}),
                    code="DEVIATION_GATE_BLOCKED", status=403)
    # 改约：责任上限同步降到 50 万，回到 1 倍（标签/单位/条款组合保持不变）
    _var(a["officer"], G10, "liability_cap", "赔偿责任上限", "amount", "500000", "元")
    gate_amend = _gate(a["officer"], G10)
    c.add("改约后责任倍数回到1.0，旧1倍范围组合仍匹配（结构未变、上限覆盖），门禁通过",
          gate_amend["ok"] is True
          and abs(_fact(gate_amend, "liability_multiple")["metric_value"] - 1.0) < 1e-9
          and _clearance(gate_amend, "liability_multiple")["approval_id"] == l_m["approval_id"],
          {"liability": _fact(gate_amend, "liability_multiple")["metric_value"],
           "clearance": _clearance(gate_amend, "liability_multiple")})
    _legacy_approve(a, G10)
    sent_m = S.issue_package(a["officer"], G10, {"format": "full", "base_revision": _rev(a["officer"], G10)})
    c.add("改约路线发送成功（重新取得例外或改约二选一均可闭环）", bool(sent_m["package"]["id"]),
          {"package": sent_m["package"]["id"]})

    out["checks_summary"] = {"golden": G, "scenarios": list(out["contracts"].values())}
    out["contract_id"] = G  # 供演示页“打开合同”按钮使用（样例主线合同）
    return out

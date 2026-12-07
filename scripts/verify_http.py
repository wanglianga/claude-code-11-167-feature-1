#!/usr/bin/env python3
"""HTTP 端到端验证：对正在运行的 FastAPI 服务执行登录/鉴权/自检电池/泄露扫描。

用法：
    # 先启动后端：cd backend && .venv/bin/uvicorn app.main:app --port 8000
    python scripts/verify_http.py [base_url]

仅使用标准库；退出码 0 表示全部通过。
"""

from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
MARKER = "LEAK-MARKER-9F3K2-XYZ-内部秘密"
failures: list[str] = []
passes = 0


def call(method: str, path: str, account: str | None = None, body: dict | None = None,
         raw: bool = False):
    url = BASE + path
    data = None
    headers = {"Accept": "application/json"}
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if account:
        headers["X-Account-Id"] = account
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            text = resp.read().decode("utf-8")
            status = resp.status
    except urllib.error.HTTPError as e:
        text = e.read().decode("utf-8")
        status = e.code
    if raw:
        return status, text
    try:
        return status, json.loads(text)
    except json.JSONDecodeError:
        return status, {"_raw": text[:500]}


def check(name: str, ok: bool, detail: str = "") -> None:
    global passes
    if ok:
        passes += 1
        print(f"  [PASS] {name} {detail}")
    else:
        failures.append(f"{name} {detail}")
        print(f"  [FAIL] {name} {detail}")


def main() -> int:
    print(f"== HTTP 验证目标：{BASE} ==")
    status, health = call("GET", "/api/health")
    check("健康检查 200", status == 200 and health.get("ok") is True, str(health)[:120])

    status, _ = call("GET", "/api/contracts")
    check("无 X-Account-Id 访问受保护接口返回 401", status == 401, f"status={status}")

    for username in ("officer", "legal", "approver", "counterparty"):
        st, r = call("POST", "/api/auth/login", body={"username": username, "password": "demo1234"})
        check(f"登录 {username}/demo1234", st == 200 and r.get("account", {}).get("role"),
              f"status={st} role={r.get('account', {}).get('role')}")
    st, r = call("POST", "/api/auth/login", body={"username": "officer", "password": "wrong"})
    check("错误密码登录被拒 401", st == 401 and r.get("error", {}).get("code") == "LOGIN_FAILED",
          f"status={st}")

    print("\n== 运行服务端完整自检电池（/api/demo/verify） ==")
    st, rep = call("POST", "/api/demo/verify", body={})
    check("自检接口 200", st == 200, f"status={st}")
    if st == 200:
        check("自检电池 overall_ok=true", rep.get("ok") is True,
              f"{rep.get('passed_checks')}/{rep.get('total_checks')} checks")
        for s in rep.get("scenarios", []):
            check(f"场景 {s['key']}", s.get("ok") is True,
                  f"{sum(1 for c in s['checks'] if c['ok'])}/{len(s['checks'])}"
                  + (f" ERROR={s['error']['message']}" if s.get("error") else ""))
        m = rep.get("metrics", {})
        fp, dp = m.get("full_path", {}), m.get("delta_path", {})
        check("整稿两路计量 60000 字", fp.get("total_document_text_chars") == 60000,
              str(fp.get("total_document_text_chars")))
        check("增量计量 11000 字（改文 1000）",
              dp.get("total_content_text_chars") == 11000 and dp.get("changed_text_total") == 1000,
              str({k: dp.get(k) for k in ("initial_chars", "changed_text_total", "total_content_text_chars")}))

    print("\n== 真实 HTTP 外部视角泄露扫描（对方账号） ==")
    st, lst = call("GET", "/api/contracts", account="acc_counter")
    leak_c = next((c for c in lst.get("contracts", []) if c.get("demo_tag") == "leak_check"), None)
    check("找到泄露演示合同", leak_c is not None, str(leak_c and leak_c["id"]))
    if leak_c:
        cid = leak_c["id"]
        st, detail = call("GET", f"/api/contracts/{cid}", account="acc_counter")
        blob = json.dumps(detail, ensure_ascii=False)
        check("对方合同详情无内部泄露标记", MARKER not in blob and "真实底线是违约金" not in blob,
              f"status={st} bytes={len(blob)}")
        for p in detail.get("packages", []):
            st, pkg = call("GET", f"/api/packages/{p['id']}", account="acc_counter")
            b = json.dumps(pkg, ensure_ascii=False)
            check(f"对方读取包 {p['format']} {p['id'][:12]} 无备注泄露",
                  MARKER not in b and "法务私域" not in b, f"status={st}")
        st, r = call("POST", f"/api/contracts/{cid}/notes", account="acc_counter",
                     body={"content": "counter attempt"})
        check("对方尝试写法务备注被 403", st == 403 and r.get("error", {}).get("code") == "FORBIDDEN_ROLE",
              f"status={st}")
        st, r = call("PATCH", f"/api/contracts/{cid}/clauses/cl_breach", account="acc_counter",
                     body={"text": "hack"})
        check("对方尝试改条款被 403", st == 403, f"status={st}")
        st, raw = call("GET", f"/api/packages/{detail['packages'][0]['id']}/download",
                       account="acc_counter", raw=True)
        check("对方下载原始包为 200 且无泄露", st == 200 and MARKER not in raw, f"status={st}")

    print("\n== 偏离治理 HTTP 验证（公司立场/三岗批准/依赖门禁/撤销/伪造绕过） ==")
    for username in ("admin", "cfo", "cfo_deputy", "liability_head", "quality_head", "officer2"):
        st, r = call("POST", "/api/auth/login", body={"username": username, "password": "demo1234"})
        check(f"新岗位账号登录 {username}", st == 200 and bool(r.get("account", {}).get("role")),
              f"status={st} role={r.get('account', {}).get('role')}")

    st, pol = call("GET", "/api/policy/positions", account="acc_officer")
    positions = {p["risk_key"]: p for p in pol.get("positions", [])} if st == 200 else {}
    check("公司立场接口 200 且三条红线为 30%/1倍/12月",
          st == 200 and len(positions) == 3
          and positions.get("advance_ratio", {}).get("limit") == 0.3
          and positions.get("liability_multiple", {}).get("limit") == 1.0
          and positions.get("warranty_months", {}).get("limit") == 12.0,
          f"status={st} limits={ {k: v.get('limit') for k, v in positions.items()} }")
    st, r = call("GET", "/api/policy/positions", account="acc_counter")
    check("对方账号访问公司立场接口被 403", st == 403 and r.get("error", {}).get("code") == "FORBIDDEN_ROLE",
          f"status={st}")
    st, r = call("POST", "/api/policy/delegations", account="acc_counter",
                 body={"position_id": "pos_cfo", "delegate_account_id": "acc_cfo_deputy",
                       "risk_keys": ["advance_ratio"], "max_bound": 0.6, "currency_scope": "CNY",
                       "valid_days": 30, "reason": "counter attempt"})
    check("对方账号创建岗位代理被 403", st == 403, f"status={st} code={r.get('error', {}).get('code')}")

    dev_scn = next((s for s in rep.get("scenarios", []) if s.get("key") == "deviation_governance"), None)
    check("自检电池含 deviation_governance 且 69/69 通过",
          dev_scn is not None and dev_scn.get("ok") is True
          and sum(1 for c in dev_scn.get("checks", []) if c["ok"]) == 69
          and len(dev_scn.get("checks", [])) == 69,
          f"{sum(1 for c in dev_scn.get('checks', []) if c['ok']) if dev_scn else 0}/"
          f"{len(dev_scn.get('checks', [])) if dev_scn else 0}"
          + (f" ERROR={dev_scn['error']['message']}" if dev_scn and dev_scn.get("error") else ""))

    st, lst = call("GET", "/api/contracts", account="acc_officer")
    by_tag = {c.get("demo_tag"): c["id"] for c in lst.get("contracts", [])}
    gid = by_tag.get("deviation_golden")
    rid_c = by_tag.get("dev_revoke")
    check("找到偏离样例合同 deviation_golden 与撤例外合同 dev_revoke", bool(gid) and bool(rid_c),
          f"golden={gid} revoke={rid_c}")

    if gid:
        st, ov = call("GET", f"/api/contracts/{gid}/deviation/overview", account="acc_officer")
        gate = ov.get("gate", {})
        trace_ap = {t["risk_key"]: (t.get("clearance") or {}).get("approval_id")
                    for t in gate.get("trace", [])}
        check("样例主线终态门禁通过且三风险均追到适用批准",
              st == 200 and gate.get("ok") is True
              and all(trace_ap.get(k) for k in ("advance_ratio", "liability_multiple", "warranty_months")),
              f"status={st} ok={gate.get('ok')} approvals={ {k: (v or '')[:12] for k, v in trace_ap.items()} }")
        st, r = call("GET", f"/api/contracts/{gid}/deviation/overview", account="acc_counter")
        check("对方账号读取偏离总览被 403（内部审批数据不外泄）",
              st == 403 and r.get("error", {}).get("code") == "FORBIDDEN_ROLE", f"status={st}")

    if rid_c:
        st, ov = call("GET", f"/api/contracts/{rid_c}/deviation/overview", account="acc_officer")
        gate = ov.get("gate", {})
        rev_block = next((b for b in gate.get("blockers", []) if b.get("risk_key") == "warranty_months"), None)
        check("撤例外合同实时门禁报 DEVIATION_SCOPE_REVOKED",
              st == 200 and gate.get("ok") is False and rev_block is not None
              and rev_block.get("code") == "DEVIATION_SCOPE_REVOKED",
              f"codes={[b.get('code') for b in gate.get('blockers', [])]}")
        st, detail = call("GET", f"/api/contracts/{rid_c}", account="acc_officer")
        rev = detail.get("contract", {}).get("work_revision")
        st, r = call("POST", f"/api/contracts/{rid_c}/packages", account="acc_officer",
                     body={"format": "full", "base_revision": rev, "note": "HTTP 伪造状态尝试",
                           "deviation_approved": True, "client_gate_passed": True,
                           "skip_deviation_gate": True, "scope_approval_ids": ["forged"]})
        check("HTTP 伪造前端批准标记发送仍被 403 DEVIATION_GATE_BLOCKED",
              st == 403 and r.get("error", {}).get("code") == "DEVIATION_GATE_BLOCKED",
              f"status={st} code={r.get('error', {}).get('code')}")
        st, ext = call("GET", f"/api/contracts/{rid_c}", account="acc_counter")
        blob = json.dumps(ext, ensure_ascii=False)
        check("撤例外内部原因标记不出现在对方合同详情表面",
              st == 200 and "REVOKE-INTERNAL-MARKER-7Q2" not in blob, f"bytes={len(blob)}")

    print("\n== 前端托管检查（若已构建） ==")
    st, html = call("GET", "/", raw=True)
    if st == 200 and "<div id=\"root\"" in html:
        check("FastAPI 托管 frontend/dist index.html", True, f"bytes={len(html)}")
    else:
        print(f"  [INFO] 前端 dist 尚未构建或未托管（status={st}）；开发模式可用 Vite 5173")

    print(f"\n== 结果：{passes} 通过，{len(failures)} 失败 ==")
    if failures:
        for f in failures:
            print("  -", f)
        return 1
    print("HTTP_VERIFY_ALL_PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())

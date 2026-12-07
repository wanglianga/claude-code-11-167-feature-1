"""偏离治理服务层：公司立场、风险核对、偏离申请、分岗批准（含岗位代理）、
依赖绑定范围匹配、外发门禁、专家任务与接受后更正协商。

所有写操作在 SQLite 事务内完成；批准记录只追加、可撤销但不删除；
本模块的任何内部数据（申请理由、最高让步、批准范围）都不进入对方视角接口或文书包。
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from typing import Any

from . import policy as POL
from .db import (
    INTERNAL_ROLES,
    add_fact,
    connect,
    new_id,
    now_iso,
)
from .services import ApiError, account_name_map, get_contract_row, load_working_doc, require_roles


# --------------------------------------------------------------------------- #
# 策略装载 / 种子
# --------------------------------------------------------------------------- #
def _spec_from_row(row: dict[str, Any]) -> dict[str, Any]:
    key = row["risk_key"]
    spec = dict(POL.DEFAULT_POLICY[key])
    spec.update({
        "policy_limit": row["policy_limit"],
        "limit": float(row["policy_limit"]),
        "limit_text": row["limit_text"],
        "unit_label": row["unit_label"],
        "position_id": row["position_id"],
        "position_name": row["position_name"],
        "owner_account_id": row["owner_account_id"],
        "owner_role": row["owner_role"],
        "authority_ceiling": float(row["authority_ceiling"]),
        "ceiling_text": row["ceiling_text"],
        "internal_note": row["internal_note"],
        "policy_version": row["policy_version"],
    })
    return spec


def seed_policy(conn) -> None:
    ts = now_iso()
    for key, spec in POL.DEFAULT_POLICY.items():
        conn.execute(
            "INSERT OR IGNORE INTO policy_positions(risk_key,title,metric,policy_limit,limit_text,"
            "unit_label,position_id,position_name,owner_account_id,owner_role,authority_ceiling,"
            "ceiling_text,internal_note,policy_version,updated_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (key, spec["title"], spec["metric"], spec["limit"], spec["limit_text"],
             spec["unit_label"], spec["position_id"], spec["position_name"],
             spec["owner_account_id"], spec["owner_role"], spec["authority_ceiling"],
             spec["ceiling_text"], spec["internal_note"], POL.POLICY_VERSION, ts),
        )


def reset_policy(conn) -> None:
    """演示重置：把管理员调整过的立场/权限恢复为题目规定的虚构默认值（审计表已清空）。"""
    ts = now_iso()
    for key, spec in POL.DEFAULT_POLICY.items():
        conn.execute(
            "INSERT INTO policy_positions(risk_key,title,metric,policy_limit,limit_text,unit_label,"
            "position_id,position_name,owner_account_id,owner_role,authority_ceiling,ceiling_text,"
            "internal_note,policy_version,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(risk_key) DO UPDATE SET title=excluded.title, metric=excluded.metric, "
            "policy_limit=excluded.policy_limit, limit_text=excluded.limit_text, "
            "unit_label=excluded.unit_label, position_id=excluded.position_id, "
            "position_name=excluded.position_name, owner_account_id=excluded.owner_account_id, "
            "owner_role=excluded.owner_role, authority_ceiling=excluded.authority_ceiling, "
            "ceiling_text=excluded.ceiling_text, internal_note=excluded.internal_note, "
            "policy_version=excluded.policy_version, updated_at=excluded.updated_at",
            (key, spec["title"], spec["metric"], spec["limit"], spec["limit_text"],
             spec["unit_label"], spec["position_id"], spec["position_name"],
             spec["owner_account_id"], spec["owner_role"], spec["authority_ceiling"],
             spec["ceiling_text"], spec["internal_note"], POL.POLICY_VERSION, ts),
        )


def load_policy_map(conn) -> dict[str, dict[str, Any]]:
    rows = conn.execute("SELECT * FROM policy_positions").fetchall()
    if not rows:
        return {k: dict(v) for k, v in POL.DEFAULT_POLICY.items()}
    out = {}
    for r in rows:
        d = dict(r)
        out[d["risk_key"]] = _spec_from_row(d)
    for k, spec in POL.DEFAULT_POLICY.items():
        out.setdefault(k, dict(spec))
    return out


def list_policy(actor: dict[str, Any]) -> dict[str, Any]:
    require_roles(actor, *INTERNAL_ROLES)
    conn = connect()
    try:
        policy = load_policy_map(conn)
        names = account_name_map(conn)
        positions = []
        for key in POL.RISK_KEYS:
            s = policy[key]
            positions.append({
                "risk_key": key, "title": s["title"], "metric": s["metric"],
                "limit": s["limit"], "limit_text": s["limit_text"], "unit_label": s["unit_label"],
                "position_id": s["position_id"], "position_name": s["position_name"],
                "owner_account_id": s["owner_account_id"],
                "owner_name": names.get(s["owner_account_id"], s["owner_account_id"]),
                "owner_role": s["owner_role"],
                "authority_ceiling": s["authority_ceiling"], "ceiling_text": s["ceiling_text"],
                "internal_note": s["internal_note"], "policy_version": s["policy_version"],
                "editable": actor["role"] == "admin",
            })
        delegations = [_delegation_dict(dict(r), names) for r in conn.execute(
            "SELECT * FROM position_delegations ORDER BY created_at DESC").fetchall()]
        accounts = [{"id": r["id"], "username": r["username"], "display_name": r["display_name"],
                     "role": r["role"], "org": r["org"]}
                    for r in conn.execute("SELECT id,username,display_name,role,org FROM accounts ORDER BY rowid").fetchall()]
        audits = [dict(r) for r in conn.execute(
            "SELECT id,kind,actor_id,detail_json,created_at FROM policy_audit ORDER BY created_at DESC LIMIT 30").fetchall()]
        for a in audits:
            try:
                a["detail"] = json.loads(a.pop("detail_json"))
            except json.JSONDecodeError:
                a["detail"] = {}
        return {"policy_version": POL.POLICY_VERSION, "positions": positions,
                "delegations": delegations, "accounts": accounts, "audits": audits}
    finally:
        conn.close()


def update_policy(actor: dict[str, Any], risk_key: str, body: dict[str, Any]) -> dict[str, Any]:
    require_roles(actor, "admin")
    if risk_key not in POL.RISK_KEYS:
        raise ApiError(404, "RISK_NOT_FOUND", f"未知风险项：{risk_key}")
    conn = connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT * FROM policy_positions WHERE risk_key=?", (risk_key,)).fetchone()
        if row is None:
            raise ApiError(500, "POLICY_NOT_SEEDED", "公司立场尚未初始化")
        changes: dict[str, Any] = {}
        if "policy_limit" in body and body["policy_limit"] is not None:
            val = float(body["policy_limit"])
            if val <= 0:
                raise ApiError(422, "VALIDATION", "立场阈值必须为正数")
            changes["policy_limit"] = val
        if "authority_ceiling" in body and body["authority_ceiling"] is not None:
            val = float(body["authority_ceiling"])
            if val <= 0:
                raise ApiError(422, "VALIDATION", "岗位权限上限必须为正数")
            changes["authority_ceiling"] = val
        if "internal_note" in body:
            changes["internal_note"] = str(body["internal_note"])
        if not changes:
            raise ApiError(422, "VALIDATION", "没有可更新的字段")
        ts = now_iso()
        sets = ", ".join(f"{k}=?" for k in changes) + ", updated_by=?, updated_at=?"
        conn.execute(f"UPDATE policy_positions SET {sets} WHERE risk_key=?",
                     (*changes.values(), actor["id"], ts, risk_key))
        aid = new_id("paudit")
        conn.execute("INSERT INTO policy_audit(id,kind,actor_id,detail_json,created_at) VALUES (?,?,?,?,?)",
                     (aid, "policy_updated", actor["id"],
                      json.dumps({"risk_key": risk_key, "changes": changes}, ensure_ascii=False), ts))
        conn.commit()
        return {"ok": True, "risk_key": risk_key, "changes": changes, "updated_at": ts}
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _delegation_dict(d: dict[str, Any], names: dict[str, str] | None = None) -> dict[str, Any]:
    names = names or {}
    try:
        risk_keys = json.loads(d.get("risk_keys_json") or "[]")
    except json.JSONDecodeError:
        risk_keys = []
    return {**d, "risk_keys": risk_keys,
            "grantor_name": names.get(d["grantor_account_id"], d["grantor_account_id"]),
            "delegate_name": names.get(d["delegate_account_id"], d["delegate_account_id"])}


def create_delegation(actor: dict[str, Any], body: dict[str, Any]) -> dict[str, Any]:
    require_roles(actor, "admin")
    position_id = body.get("position_id")
    spec_by_pos = {s["position_id"]: s for s in POL.DEFAULT_POLICY.values()}
    spec = spec_by_pos.get(position_id)
    if spec is None:
        raise ApiError(422, "VALIDATION", f"未知审批岗位：{position_id}")
    risk_keys = body.get("risk_keys") or []
    if not isinstance(risk_keys, list) or not risk_keys:
        raise ApiError(422, "VALIDATION", "岗位代理必须明确适用风险范围（至少一个风险项）")
    for rk in risk_keys:
        if rk not in POL.RISK_KEYS or POL.DEFAULT_POLICY[rk]["position_id"] != position_id:
            raise ApiError(422, "DELEGATION_SCOPE_INVALID",
                           f"代理风险 {rk} 不属于岗位 {position_id}；岗位代理须有与岗位匹配的适用范围")
    delegate_id = body.get("delegate_account_id")
    if not delegate_id:
        raise ApiError(422, "VALIDATION", "必须指定代理执行人账号")
    max_bound = body.get("max_bound")
    try:
        max_bound = float(max_bound)
        if max_bound <= 0:
            raise ValueError
    except (TypeError, ValueError):
        raise ApiError(422, "VALIDATION", "代理批准上限 max_bound 必须为明确正数")
    currency_scope = (body.get("currency_scope") or "").strip()
    if not currency_scope:
        raise ApiError(422, "DELEGATION_SCOPE_INVALID",
                       "岗位代理必须明确币种适用范围（如 CNY；不得留空表示无限）")
    reason = (body.get("reason") or "").strip()
    if not reason:
        raise ApiError(422, "VALIDATION", "代理授权必须填写内部原因（仅内部可见）")
    if body.get("valid_from") and body.get("valid_to"):
        valid_from, valid_to = str(body["valid_from"])[:10], str(body["valid_to"])[:10]
    else:
        days = int(body.get("valid_days") or 30)
        if days <= 0 or days > 365:
            raise ApiError(422, "VALIDATION", "代理有效期天数须在 1–365 之间")
        valid_from = date.today().isoformat()
        valid_to = (date.today() + timedelta(days=days)).isoformat()
    if valid_to < valid_from:
        raise ApiError(422, "VALIDATION", "代理有效期结束早于开始")
    conn = connect()
    try:
        delegate = conn.execute("SELECT * FROM accounts WHERE id=?", (delegate_id,)).fetchone()
        if delegate is None:
            raise ApiError(404, "ACCOUNT_NOT_FOUND", f"代理账号不存在：{delegate_id}")
        grantor = conn.execute("SELECT * FROM accounts WHERE id=?", (spec["owner_account_id"],)).fetchone()
        did = new_id("delg")
        ts = now_iso()
        conn.execute(
            "INSERT INTO position_delegations(id,position_id,grantor_account_id,delegate_account_id,"
            "risk_keys_json,max_bound,currency_scope,valid_from,valid_to,reason,status,created_by,created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (did, position_id, spec["owner_account_id"], delegate_id,
             json.dumps(risk_keys, ensure_ascii=False), max_bound, currency_scope,
             valid_from, valid_to, reason, "active", actor["id"], ts))
        conn.execute("INSERT INTO policy_audit(id,kind,actor_id,detail_json,created_at) VALUES (?,?,?,?,?)",
                     (new_id("paudit"), "delegation_created", actor["id"],
                      json.dumps({"delegation_id": did, "position_id": position_id,
                                  "delegate": delegate_id, "risk_keys": risk_keys,
                                  "max_bound": max_bound, "currency": currency_scope,
                                  "valid_from": valid_from, "valid_to": valid_to}, ensure_ascii=False), ts))
        conn.commit()
        row = conn.execute("SELECT * FROM position_delegations WHERE id=?", (did,)).fetchone()
        return _delegation_dict(dict(row), account_name_map(conn))
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def revoke_delegation(actor: dict[str, Any], did: str) -> dict[str, Any]:
    require_roles(actor, "admin")
    conn = connect()
    try:
        row = conn.execute("SELECT * FROM position_delegations WHERE id=?", (did,)).fetchone()
        if row is None:
            raise ApiError(404, "DELEGATION_NOT_FOUND", did)
        ts = now_iso()
        conn.execute("UPDATE position_delegations SET status='revoked', revoked_at=?, revoked_by=? WHERE id=?",
                     (ts, actor["id"], did))
        conn.commit()
        return {"ok": True, "id": did, "status": "revoked"}
    finally:
        conn.close()


# --------------------------------------------------------------------------- #
# 风险核对
# --------------------------------------------------------------------------- #
def _assess_current(conn, cid: str) -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, Any]]:
    get_contract_row(conn, cid)
    doc = load_working_doc(conn, cid)
    policy = load_policy_map(conn)
    facts = POL.assess_all(doc, policy)
    return doc, facts, policy


def run_risk_check(actor: dict[str, Any], cid: str) -> dict[str, Any]:
    require_roles(actor, *INTERNAL_ROLES)
    conn = connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        doc, facts, _ = _assess_current(conn, cid)
        c = get_contract_row(conn, cid)
        rid = new_id("rchk")
        ts = now_iso()
        report = {"engine_version": POL.ENGINE_VERSION, "policy_version": POL.POLICY_VERSION,
                  "doc_hash": POL.P.doc_hash(doc), "facts": facts}
        conn.execute(
            "INSERT INTO risk_check_runs(id,contract_id,doc_hash,work_revision,actor_id,engine_version,report_json,created_at) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (rid, cid, POL.P.doc_hash(doc), c["work_revision"], actor["id"],
             POL.ENGINE_VERSION, json.dumps(report, ensure_ascii=False), ts))
        add_fact(conn, cid, "risk_check_run", account_id=actor["id"], side="A",
                 detail={"run_id": rid, "doc_hash": POL.P.doc_hash(doc)[:12],
                         "statuses": {f["risk_key"]: f["status"] for f in facts}}, created_at=ts)
        conn.commit()
        return {"run_id": rid, "doc_hash": POL.P.doc_hash(doc), "facts": facts,
                "workload": POL.workload_comparison(facts)}
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


# --------------------------------------------------------------------------- #
# 偏离申请
# --------------------------------------------------------------------------- #
def _request_dict(row: dict[str, Any], names: dict[str, str], approvals: list[dict[str, Any]] | None = None,
                  tasks: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    d = dict(row)
    for col in ("requested_json", "risk_fact_json"):
        try:
            d[col.replace("_json", "")] = json.loads(d.pop(col) or "{}")
        except json.JSONDecodeError:
            d[col.replace("_json", "")] = {}
    d["applicant_name"] = names.get(d.get("applicant_id"), d.get("applicant_name", ""))
    d["approvals"] = approvals or []
    d["tasks"] = tasks or []
    return d


def create_request(actor: dict[str, Any], cid: str, body: dict[str, Any]) -> dict[str, Any]:
    require_roles(actor, *INTERNAL_ROLES)
    risk_key = body.get("risk_key")
    if risk_key not in POL.RISK_KEYS:
        raise ApiError(422, "VALIDATION", f"risk_key 必须是 {POL.RISK_KEYS} 之一")
    reason = (body.get("reason") or "").strip()
    if not reason:
        raise ApiError(422, "VALIDATION", "偏离申请必须填写内部原因（仅内部审批可见，不会外发）")
    conn = connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        doc, facts, policy = _assess_current(conn, cid)
        fact = next(f for f in facts if f["risk_key"] == risk_key)
        if fact["status"] in ("conflict", "unverifiable_currency", "pending_supplement", "missing"):
            raise ApiError(422, "RISK_FACT_NOT_READY",
                           "该风险事实尚不完整/存在冲突，不能提交例外申请；请先补齐金额/单位/换算约定或解决正文变量冲突",
                           details={"risk_key": risk_key, "status": fact["status"],
                                    "problems": fact["problems"]})
        spec = policy[risk_key]
        requested_metric = body.get("requested_metric")
        if requested_metric is None:
            requested_metric = fact["metric_value"]
        try:
            requested_metric = float(requested_metric)
        except (TypeError, ValueError):
            raise ApiError(422, "VALIDATION", "申请的批准上限 requested_metric 必须是明确数值")
        if requested_metric <= 0:
            raise ApiError(422, "VALIDATION", "申请上限必须为正数")
        seq = int(conn.execute("SELECT COALESCE(MAX(seq),0)+1 s FROM deviation_requests WHERE contract_id=?",
                               (cid,)).fetchone()["s"])
        rid = new_id("devreq")
        ts = now_iso()
        requested = {"metric": spec["metric"], "requested_metric": requested_metric,
                     "fact_metric_value": fact["metric_value"], "limit": spec["limit"],
                     "currency": fact.get("currency"), "unit_label": spec["unit_label"],
                     "display": body.get("display") or fact["metric_display"],
                     "note": "申请人填写的诉求值；负责人可批准更窄范围"}
        conn.execute(
            "INSERT INTO deviation_requests(id,contract_id,risk_key,seq,applicant_id,applicant_name,reason,"
            "requested_json,risk_fact_json,fingerprint,status,parent_request_id,created_at,updated_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (rid, cid, risk_key, seq, actor["id"], actor["display_name"], reason,
             json.dumps(requested, ensure_ascii=False),
             json.dumps(fact, ensure_ascii=False), fact["fingerprint"], "submitted",
             body.get("parent_request_id"), ts, ts))
        # 真实专家任务：对应岗位负责人完整审阅风险表与依赖上下文，10 分钟
        tid = new_id("etask")
        conn.execute(
            "INSERT INTO expert_tasks(id,contract_id,request_id,risk_key,position_id,expert_account_id,kind,"
            "workload_minutes,title,status,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (tid, cid, rid, risk_key, spec["position_id"], spec["owner_account_id"], "full_review",
             POL.EXPERT_REVIEW_MINUTES, f"{spec['title']}偏离·第{seq}次申请完整专家审阅",
             "pending", ts))
        add_fact(conn, cid, "deviation_requested", account_id=actor["id"], side="A",
                 detail={"request_id": rid, "risk_key": risk_key, "seq": seq,
                         "requested_metric": requested_metric, "fingerprint": fact["fingerprint"][:12],
                         "expert_task_id": tid, "workload_minutes": POL.EXPERT_REVIEW_MINUTES}, created_at=ts)
        conn.commit()
        return {"request_id": rid, "seq": seq, "risk_key": risk_key, "status": "submitted",
                "expert_task_id": tid, "fingerprint": fact["fingerprint"]}
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def withdraw_request(actor: dict[str, Any], rid: str) -> dict[str, Any]:
    require_roles(actor, *INTERNAL_ROLES)
    conn = connect()
    try:
        r = conn.execute("SELECT * FROM deviation_requests WHERE id=?", (rid,)).fetchone()
        if r is None:
            raise ApiError(404, "REQUEST_NOT_FOUND", rid)
        if r["applicant_id"] != actor["id"]:
            raise ApiError(403, "NOT_APPLICANT", "只有申请人本人可以撤回该偏离申请")
        if r["status"] != "submitted":
            raise ApiError(409, "REQUEST_NOT_PENDING", f"申请状态为 {r['status']}，不能撤回")
        ts = now_iso()
        conn.execute("UPDATE deviation_requests SET status='withdrawn', updated_at=? WHERE id=?", (ts, rid))
        conn.execute("UPDATE expert_tasks SET status='cancelled', completed_at=? WHERE request_id=? AND status='pending'",
                     (ts, rid))
        add_fact(conn, r["contract_id"], "deviation_request_withdrawn", account_id=actor["id"], side="A",
                 detail={"request_id": rid}, created_at=ts)
        conn.commit()
        return {"ok": True, "id": rid, "status": "withdrawn"}
    finally:
        conn.close()


# --------------------------------------------------------------------------- #
# 分岗批准（本人不可批本人申请；岗位代理须有匹配适用范围）
# --------------------------------------------------------------------------- #
def _resolve_authority(conn, req: dict[str, Any], actor: dict[str, Any], spec: dict[str, Any]):
    """返回 (kind, delegation_row|None)；无权则抛 403。"""
    if actor["id"] == spec["owner_account_id"] and actor.get("role") == spec["owner_role"]:
        return "primary", None
    today = date.today().isoformat()
    rows = conn.execute(
        "SELECT * FROM position_delegations WHERE position_id=? AND delegate_account_id=? AND status='active'",
        (spec["position_id"], actor["id"])).fetchall()
    for r in rows:
        d = dict(r)
        keys = json.loads(d.get("risk_keys_json") or "[]")
        if req["risk_key"] not in keys:
            continue
        if not (d["valid_from"] <= today <= d["valid_to"]):
            continue
        return "delegation", d
    raise ApiError(403, "POSITION_NOT_AUTHORIZED",
                   f"你（{actor['display_name']}·{actor['role']}）不是「{spec['position_name']}」的负责人，"
                   "也没有覆盖该风险、币种与有效期的有效岗位代理授权，无权批准此偏离申请")


def decide_request(actor: dict[str, Any], rid: str, body: dict[str, Any]) -> dict[str, Any]:
    require_roles(actor, *INTERNAL_ROLES)
    decision = body.get("decision")
    if decision not in ("approved", "rejected", "changes_requested"):
        raise ApiError(422, "VALIDATION", "decision 必须是 approved / rejected / changes_requested")
    comment = (body.get("comment") or "").strip()
    conn = connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        r = conn.execute("SELECT * FROM deviation_requests WHERE id=?", (rid,)).fetchone()
        if r is None:
            raise ApiError(404, "REQUEST_NOT_FOUND", rid)
        req = dict(r)
        cid = req["contract_id"]
        if req["status"] != "submitted":
            raise ApiError(409, "REQUEST_NOT_PENDING",
                           f"该申请已处理（状态 {req['status']}）；批准记录不可改写，如需新范围请重新申请")
        # 审批人不能批准本人申请（无论其岗位多高）
        if req["applicant_id"] == actor["id"]:
            raise ApiError(403, "SELF_APPROVAL_FORBIDDEN",
                           "审批人不能批准本人提交的偏离申请；请由对应岗位的其他负责人或有效代理审批")
        policy = load_policy_map(conn)
        spec = policy[req["risk_key"]]
        authority, delegation = _resolve_authority(conn, req, actor, spec)

        ts = now_iso()
        if decision != "approved":
            new_status = "rejected" if decision == "rejected" else "changes_requested"
            conn.execute("UPDATE deviation_requests SET status=?, decided_at=?, decision_by=?, updated_at=? WHERE id=?",
                          (new_status, ts, actor["id"], ts, rid))
            conn.execute("UPDATE expert_tasks SET status='done', completed_at=? WHERE request_id=? AND status='pending'",
                         (ts, rid))
            add_fact(conn, cid, f"deviation_{new_status}", account_id=actor["id"], side="A",
                     detail={"request_id": rid, "risk_key": req["risk_key"], "comment": comment[:200],
                             "authority": authority}, created_at=ts)
            conn.commit()
            return {"request_id": rid, "status": new_status, "authority": authority}

        requested = json.loads(req["requested_json"] or "{}")
        requested_metric = float(requested.get("requested_metric") or requested.get("fact_metric_value") or 0)
        scope_in = body.get("scope") or {}
        bound = scope_in.get("bound_value", body.get("bound_value"))
        if bound is None:
            bound = requested_metric
        try:
            bound = float(bound)
        except (TypeError, ValueError):
            raise ApiError(422, "VALIDATION", "批准范围上限 bound_value 必须是明确数值")
        if bound <= 0:
            raise ApiError(422, "VALIDATION", "批准上限必须为正数")
        # 负责人批准可以比申请更窄，但不能借批准把范围放到比申请更宽
        if bound > requested_metric + 1e-9:
            raise ApiError(422, "SCOPE_WIDER_THAN_REQUEST",
                           f"批准上限 {bound} 宽于申请值 {requested_metric}；负责人只能批准等于或更窄的范围"
                           "（明确币种、上限、期间与不可移用条款组合）")
        # 岗位权限 / 代理适用范围
        currency = (scope_in.get("currency") or requested.get("currency") or "").strip()
        if authority == "delegation":
            dmax = float(delegation["max_bound"])
            if bound > dmax + 1e-9:
                raise ApiError(403, "DELEGATION_SCOPE_EXCEEDED",
                                f"岗位代理授权上限为 {dmax:g}{delegation['currency_scope']}，"
                                f"本次批准 {bound:g} 超出代理适用范围；代理不能批准授权外让步",
                                details={"delegation_id": delegation["id"], "max_bound": dmax,
                                          "currency_scope": delegation["currency_scope"]})
            if delegation["currency_scope"] != "ANY" and currency and currency != delegation["currency_scope"]:
                raise ApiError(403, "DELEGATION_CURRENCY_MISMATCH",
                               f"代理授权币种范围为 {delegation['currency_scope']}，本次范围币种为 {currency}")
        else:
            ceiling = float(spec["authority_ceiling"])
            if bound > ceiling + 1e-9:
                raise ApiError(403, "ABOVE_POSITION_AUTHORITY",
                               f"该岗位内部最高让步权限为 {ceiling:g}{spec['unit_label']}；"
                               "超出岗位权限的例外须按公司制度上报，本演示流程不允许该批准",
                               details={"ceiling": ceiling})

        # 以当前工作稿重新计算依赖闭包（批准绑定“当前风险事实及其全部依赖”）
        doc = load_working_doc(conn, cid)
        facts = POL.assess_all(doc, policy)
        fact = next(f for f in facts if f["risk_key"] == req["risk_key"])
        if fact["status"] in ("conflict", "unverifiable_currency", "pending_supplement", "missing"):
            raise ApiError(422, "RISK_FACT_NOT_READY",
                           "批准时风险事实处于冲突/待补/不可换算状态，不能出具范围批准",
                           details={"status": fact["status"], "problems": fact["problems"]})
        scope_currency = currency or (fact.get("currency") or "")
        clause_combo = [{"id": cid, "title": cd["title"], "text_sha": cd["text_sha"]}
                        for cid, cd in fact["dependency"]["clauses"].items()]
        scope = {
            "contract_id": cid,
            "request_id": rid,
            "risk_key": req["risk_key"],
            "risk_title": spec["title"],
            "metric": spec["metric"],
            "bound_value": bound,
            "unit_label": spec["unit_label"],
            "currency": scope_currency,
            "policy_limit": float(spec["limit"]),
            "policy_version": POL.POLICY_VERSION,
            "narrowed": bound < requested_metric - 1e-9,
            "requested_metric": requested_metric,
            "clause_combination": clause_combo,
            "dependency": fact["dependency"],
            "scope_fingerprint": fact["fingerprint"],
            "applicant_id": req["applicant_id"],
            "approver_id": actor["id"],
            "authority": authority,
            "delegation_id": delegation["id"] if delegation else None,
            "comment": comment,
            "approved_at": ts,
        }
        aid = new_id("devappr")
        conn.execute(
            "INSERT INTO deviation_approvals(id,request_id,contract_id,risk_key,position_id,approver_id,"
            "approver_name,via_delegation_id,decision,comment,scope_json,scope_fingerprint,bound_value,"
            "currency,status,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (aid, rid, cid, req["risk_key"], spec["position_id"], actor["id"], actor["display_name"],
             delegation["id"] if delegation else None, "approved", comment,
             json.dumps(scope, ensure_ascii=False), fact["fingerprint"], bound, scope_currency,
             "active", ts))
        conn.execute("UPDATE deviation_requests SET status='approved', decided_at=?, decision_by=?, updated_at=? WHERE id=?",
                     (ts, actor["id"], ts, rid))
        conn.execute("UPDATE expert_tasks SET status='done', completed_at=?, result_approval_id=? "
                     "WHERE request_id=? AND status='pending'", (ts, aid, rid))
        add_fact(conn, cid, "deviation_approved", account_id=actor["id"], side="A",
                 detail={"approval_id": aid, "request_id": rid, "risk_key": req["risk_key"],
                         "bound_value": bound, "currency": scope_currency,
                         "narrowed": scope["narrowed"], "authority": authority,
                         "via_delegation_id": scope["delegation_id"],
                         "scope_fingerprint": fact["fingerprint"][:12],
                         "clause_combo": [c["id"] for c in clause_combo]}, created_at=ts)
        conn.commit()
        return {"approval_id": aid, "request_id": rid, "status": "approved", "bound_value": bound,
                "currency": scope_currency, "narrowed": scope["narrowed"],
                "authority": authority,
                "via_delegation_id": delegation["id"] if delegation else None,
                "scope_fingerprint": fact["fingerprint"]}
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def revoke_approval(actor: dict[str, Any], aid: str, body: dict[str, Any]) -> dict[str, Any]:
    require_roles(actor, *INTERNAL_ROLES)
    reason = (body.get("reason") or "").strip()
    conn = connect()
    try:
        ap = conn.execute("SELECT * FROM deviation_approvals WHERE id=?", (aid,)).fetchone()
        if ap is None:
            raise ApiError(404, "APPROVAL_NOT_FOUND", aid)
        d = dict(ap)
        policy = load_policy_map(conn)
        spec = POL.DEFAULT_POLICY.get(d["risk_key"])
        is_owner = spec is not None and actor["id"] == spec["owner_account_id"]
        if actor["role"] != "admin" and not is_owner:
            raise ApiError(403, "FORBIDDEN", "只有该风险岗位负责人或管理员可以撤销其范围批准")
        if d["status"] == "revoked":
            return {"approval_id": aid, "status": "revoked", "idempotent": True}
        ts = now_iso()
        conn.execute("UPDATE deviation_approvals SET status='revoked', revoked_by=?, revoked_at=?, revoke_reason=? WHERE id=?",
                     (actor["id"], ts, reason, aid))
        add_fact(conn, d["contract_id"], "deviation_approval_revoked", account_id=actor["id"], side="A",
                 detail={"approval_id": aid, "risk_key": d["risk_key"], "reason": reason[:200],
                         "revoked_by": actor["id"]}, created_at=ts)
        conn.commit()
        return {"approval_id": aid, "status": "revoked", "revoked_at": ts}
    finally:
        conn.close()


# --------------------------------------------------------------------------- #
# 依赖复核（联系人等无关改动后沿原范围）
# --------------------------------------------------------------------------- #
def dependency_recheck(actor: dict[str, Any], cid: str) -> dict[str, Any]:
    require_roles(actor, *INTERNAL_ROLES)
    conn = connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        doc, facts, _ = _assess_current(conn, cid)
        approvals = [_approval_row_to_dict(r) for r in conn.execute(
            "SELECT *, rowid AS _rowid FROM deviation_approvals WHERE contract_id=? ORDER BY created_at", (cid,)).fetchall()]
        gate = POL.build_gate_report(cid, POL.P.doc_hash(doc), facts, approvals)
        names = account_name_map(conn)
        reused, changed_all = [], []
        for entry in gate["trace"]:
            cl = entry.get("clearance") or {}
            if cl.get("basis") != "scope_approval" or not cl.get("approval_id"):
                continue
            ap = next(a for a in approvals if a["id"] == cl["approval_id"])
            scope = ap.get("scope") or {}
            fact = next(f for f in facts if f["risk_key"] == entry["risk_key"])
            changes = POL.diff_dependency(scope.get("dependency"), fact["dependency"])
            changed_all.append({"risk_key": entry["risk_key"], "changes": changes})
            if not changes and scope.get("scope_fingerprint") == fact["fingerprint"]:
                reused.append({"risk_key": entry["risk_key"], "approval_id": ap["id"],
                               "approver_name": ap.get("approver_name"),
                               "bound_value": scope.get("bound_value"),
                               "currency": scope.get("currency"),
                               "clause_combination": [c["id"] for c in scope.get("clause_combination", [])]})
        ts = now_iso()
        tid = new_id("etask")
        basis = {"reused": reused, "dependency_changes": changed_all,
                 "workload": gate["workload"], "doc_hash": gate["doc_hash"][:12]}
        conn.execute(
            "INSERT INTO expert_tasks(id,contract_id,request_id,risk_key,position_id,expert_account_id,kind,"
            "workload_minutes,title,status,basis_json,created_at,completed_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (tid, cid, None, "*", "pos_admin", "acc_admin", "dependency_recheck",
             POL.DEPENDENCY_RECHECK_MINUTES, "依赖绑定复核：核对总价/责任定义/排除项/引用与联系人等无关改动",
             "done", json.dumps(basis, ensure_ascii=False), ts, ts))
        add_fact(conn, cid, "deviation_dependency_rechecked", account_id=actor["id"], side="A",
                 detail={"task_id": tid, "reused_approval_count": len(reused),
                         "changed_risks": [c["risk_key"] for c in changed_all if c["changes"]],
                         "minutes": POL.DEPENDENCY_RECHECK_MINUTES}, created_at=ts)
        conn.commit()
        return {"task_id": tid, "reused": reused, "dependency_changes": changed_all,
                "workload": gate["workload"], "gate_ok": gate["ok"], "blockers": gate["blockers"]}
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


# --------------------------------------------------------------------------- #
# 外发门禁（services.issue_package 在同一事务内调用）
# --------------------------------------------------------------------------- #
def _approval_row_to_dict(r) -> dict[str, Any]:
    d = dict(r)
    try:
        d["scope"] = json.loads(d.pop("scope_json") or "{}")
    except json.JSONDecodeError:
        d["scope"] = {}
    return d


def issue_gate(conn, cid: str, doc: dict[str, Any]) -> dict[str, Any]:
    policy = load_policy_map(conn)
    facts = POL.assess_all(doc, policy)
    approvals = [_approval_row_to_dict(r) for r in conn.execute(
        "SELECT *, rowid AS _rowid FROM deviation_approvals WHERE contract_id=?", (cid,)).fetchall()]
    return POL.build_gate_report(cid, POL.P.doc_hash(doc), facts, approvals)


def outgoing_check(actor: dict[str, Any], cid: str) -> dict[str, Any]:
    require_roles(actor, *INTERNAL_ROLES)
    conn = connect()
    try:
        doc, facts, _ = _assess_current(conn, cid)
        approvals = [_approval_row_to_dict(r) for r in conn.execute(
            "SELECT *, rowid AS _rowid FROM deviation_approvals WHERE contract_id=?", (cid,)).fetchall()]
        gate = POL.build_gate_report(cid, POL.P.doc_hash(doc), facts, approvals)
        runs = [dict(r) for r in conn.execute(
            "SELECT id,doc_hash,work_revision,actor_id,created_at FROM risk_check_runs WHERE contract_id=? "
            "ORDER BY created_at DESC LIMIT 5", (cid,)).fetchall()]
        return {"gate": gate, "recent_runs": runs}
    finally:
        conn.close()


def package_trace(actor: dict[str, Any], pid: str) -> dict[str, Any]:
    require_roles(actor, *INTERNAL_ROLES)
    conn = connect()
    try:
        p = conn.execute("SELECT id,contract_id,deviation_trace_json FROM packages WHERE id=?", (pid,)).fetchone()
        if p is None:
            raise ApiError(404, "PACKAGE_NOT_FOUND", pid)
        trace = None
        if p["deviation_trace_json"]:
            try:
                trace = json.loads(p["deviation_trace_json"])
            except json.JSONDecodeError:
                trace = None
        return {"package_id": pid, "contract_id": p["contract_id"], "deviation_trace": trace}
    finally:
        conn.close()


# --------------------------------------------------------------------------- #
# 总览（偏离工作区页面一次取齐）
# --------------------------------------------------------------------------- #
def overview(actor: dict[str, Any], cid: str) -> dict[str, Any]:
    require_roles(actor, *INTERNAL_ROLES)
    conn = connect()
    try:
        c = get_contract_row(conn, cid)
        doc, facts, policy = _assess_current(conn, cid)
        names = account_name_map(conn)
        approvals_rows = [_approval_row_to_dict(r) for r in conn.execute(
            "SELECT *, rowid AS _rowid FROM deviation_approvals WHERE contract_id=? ORDER BY rowid", (cid,)).fetchall()]
        gate = POL.build_gate_report(cid, POL.P.doc_hash(doc), facts, approvals_rows)

        requests = []
        for r in conn.execute("SELECT * FROM deviation_requests WHERE contract_id=? ORDER BY seq, rowid",
                              (cid,)).fetchall():
            rd = dict(r)
            apvs = [a for a in approvals_rows if a["request_id"] == rd["id"]]
            tasks = [dict(t) for t in conn.execute(
                "SELECT * FROM expert_tasks WHERE request_id=? ORDER BY created_at", (rd["id"],)).fetchall()]
            requests.append(_request_dict(rd, names, apvs, tasks))
        tasks = [dict(t) for t in conn.execute(
            "SELECT * FROM expert_tasks WHERE contract_id=? ORDER BY created_at, rowid", (cid,)).fetchall()]
        for t in tasks:
            t["expert_name"] = names.get(t["expert_account_id"], t["expert_account_id"])
        delegations = [_delegation_dict(dict(r), names) for r in conn.execute(
            "SELECT * FROM position_delegations WHERE status='active' ORDER BY created_at DESC").fetchall()]
        correction_row = conn.execute(
            "SELECT * FROM correction_cases WHERE contract_id=? ORDER BY created_at DESC LIMIT 1", (cid,)).fetchone()
        correction = dict(correction_row) if correction_row else None
        if correction:
            try:
                correction["detail"] = json.loads(correction.pop("detail_json") or "{}")
            except json.JSONDecodeError:
                correction["detail"] = {}
        positions = []
        for key in POL.RISK_KEYS:
            s = policy[key]
            positions.append({"risk_key": key, "title": s["title"], "limit_text": s["limit_text"],
                              "position_id": s["position_id"], "position_name": s["position_name"],
                              "owner_account_id": s["owner_account_id"],
                              "owner_name": names.get(s["owner_account_id"], s["owner_account_id"]),
                              "authority_ceiling": s["authority_ceiling"]})
        my_delegations = [d for d in delegations if d["delegate_account_id"] == actor["id"]]
        return {
            "contract": {"id": c["id"], "code": c["code"], "title": c["title"],
                         "status": c["status"], "work_revision": c["work_revision"],
                         "doc_hash": POL.P.doc_hash(doc)},
            "policy_version": POL.POLICY_VERSION,
            "positions": positions,
            "facts": facts,
            "gate": gate,
            "requests": requests,
            "approvals": [_approval_public(a) for a in approvals_rows],
            "tasks": tasks,
            "delegations": delegations,
            "my_delegations": my_delegations,
            "correction": correction,
            "actor": {"id": actor["id"], "role": actor["role"], "display_name": actor["display_name"]},
        }
    finally:
        conn.close()


def _approval_public(a: dict[str, Any]) -> dict[str, Any]:
    """列表用批准视图（scope 已解析；页面内部使用，不经过对方接口）。"""
    return {k: a.get(k) for k in ("id", "request_id", "contract_id", "risk_key", "position_id",
                                  "approver_id", "approver_name", "via_delegation_id", "decision",
                                  "comment", "scope_fingerprint", "bound_value", "currency",
                                  "status", "revoked_by", "revoked_at", "revoke_reason", "created_at")} | {
        "scope": a.get("scope", {})}


# --------------------------------------------------------------------------- #
# 接受后依赖算错 -> 更正协商（保留已发稿与接受事实，停止定稿，不删审批）
# --------------------------------------------------------------------------- #
def open_correction(actor: dict[str, Any], cid: str, body: dict[str, Any]) -> dict[str, Any]:
    require_roles(actor, *INTERNAL_ROLES)
    title = (body.get("title") or "双方接受后发现风险依赖计算错误").strip()
    finding = (body.get("finding") or "").strip()
    if not finding:
        raise ApiError(422, "VALIDATION", "必须填写发现的依赖算错/事实偏差说明")
    conn = connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        c = get_contract_row(conn, cid)
        existing = conn.execute(
            "SELECT id FROM correction_cases WHERE contract_id=? AND status='open'", (cid,)).fetchone()
        if existing:
            raise ApiError(409, "CORRECTION_ALREADY_OPEN", "该合同已有进行中的更正协商案，不能重复开启")
        # 记录触发时双方接受绑定的哈希（若有）
        acc = conn.execute(
            "SELECT content_hash, package_id FROM acceptances WHERE contract_id=? AND side='A' "
            "ORDER BY created_at DESC, rowid DESC LIMIT 1", (cid,)).fetchone()
        cid_case = new_id("corr")
        ts = now_iso()
        detail = {"source": body.get("source", "post_acceptance_recalculation"),
                  "accepted_hash": acc["content_hash"] if acc else None,
                  "trigger_package_id": body.get("package_id") or (acc["package_id"] if acc else None)}
        conn.execute(
            "INSERT INTO correction_cases(id,contract_id,trigger_package_id,acceptance_hash,kind,title,"
            "finding,detail_json,status,created_by,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (cid_case, cid, detail["trigger_package_id"], detail["accepted_hash"],
             "dependency_miscalculation", title, finding,
             json.dumps(detail, ensure_ascii=False), "open", actor["id"], ts))
        add_fact(conn, cid, "correction_opened", account_id=actor["id"], side="A",
                 detail={"case_id": cid_case, "title": title, "finding": finding[:200],
                         "kept_accepted_hash": detail["accepted_hash"][:12] if detail["accepted_hash"] else None,
                         "note": "已发稿与双方接受事实保留；停止后续定稿，开启更正协商；不删除过往审批"},
                 created_at=ts)
        conn.commit()
        return {"case_id": cid_case, "status": "open", "created_at": ts,
                "kept_accepted_hash": detail["accepted_hash"]}
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def close_correction(actor: dict[str, Any], case_id: str, body: dict[str, Any]) -> dict[str, Any]:
    require_roles(actor, *INTERNAL_ROLES)
    conn = connect()
    try:
        row = conn.execute("SELECT * FROM correction_cases WHERE id=?", (case_id,)).fetchone()
        if row is None:
            raise ApiError(404, "CORRECTION_NOT_FOUND", case_id)
        if row["status"] == "closed":
            return {"case_id": case_id, "status": "closed", "idempotent": True}
        ts = now_iso()
        conn.execute("UPDATE correction_cases SET status='closed', closed_at=?, closed_by=? WHERE id=?",
                     (ts, actor["id"], case_id))
        add_fact(conn, row["contract_id"], "correction_closed", account_id=actor["id"], side="A",
                 detail={"case_id": case_id, "resolution": (body or {}).get("resolution", "")[:200]},
                 created_at=ts)
        conn.commit()
        return {"case_id": case_id, "status": "closed", "closed_at": ts}
    finally:
        conn.close()


def assert_no_open_correction(conn, cid: str) -> None:
    row = conn.execute("SELECT id,title,finding,created_at FROM correction_cases WHERE contract_id=? AND status='open'",
                       (cid,)).fetchone()
    if row is not None:
        raise ApiError(409, "CORRECTION_OPEN",
                       f"合同存在未关闭的更正协商案（{row['id']}：{row['title']}）。"
                       "双方已接受的已发稿与接受事实保持不变，系统已停止后续定稿；"
                       "请先完成更正协商（改约/重新偏离批准/重新双方接受）并关闭更正案。",
                       details={"case_id": row["id"], "title": row["title"], "finding": row["finding"]})

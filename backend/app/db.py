"""SQLite 数据层：连接、schema、幂等种子。

所有协商事实（起草、内部备注、审核、批准、发包、收件、应用、回稿、接受、拒绝、
撤回、退出、定稿）均落库为只追加/可追溯记录；SQLite 文件即本题要求的事实存储。
"""

from __future__ import annotations

import os
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "platform.db"
DB_PATH = Path(os.environ.get("PLATFORM_DB", str(DEFAULT_DB_PATH)))

ROLE_OFFICER = "officer"        # 采购经办（我方起草）
ROLE_LEGAL = "legal"            # 法务（内部风险/意见私域）
ROLE_APPROVER = "approver"      # 业务批准人（批准后才能正式回稿）
ROLE_COUNTER = "counterparty"   # 对方模拟账号（本地收件模拟端）

# 偏离治理新增岗位（本题虚构公司立场与分岗批准）
ROLE_ADMIN = "admin"                      # 制度/管理员：维护公司立场与岗位代理
ROLE_FINANCE_HEAD = "finance_head"       # 财务总监岗：预付款比例例外
ROLE_LIABILITY_HEAD = "liability_head"   # 法务总监岗：责任上限倍数例外
ROLE_QUALITY_HEAD = "quality_head"       # 质量/工程总监岗：保修期限例外
ROLE_FINANCE_DEPUTY = "finance_deputy"   # 财务副总监：CFO 岗位代理（适用范围受限）

INTERNAL_ROLES = {
    ROLE_OFFICER, ROLE_LEGAL, ROLE_APPROVER,
    ROLE_ADMIN, ROLE_FINANCE_HEAD, ROLE_LIABILITY_HEAD,
    ROLE_QUALITY_HEAD, ROLE_FINANCE_DEPUTY,
}
SIDE_BY_ROLE = {
    ROLE_OFFICER: "A",
    ROLE_LEGAL: "A",
    ROLE_APPROVER: "A",
    ROLE_COUNTER: "B",
    ROLE_ADMIN: "A",
    ROLE_FINANCE_HEAD: "A",
    ROLE_LIABILITY_HEAD: "A",
    ROLE_QUALITY_HEAD: "A",
    ROLE_FINANCE_DEPUTY: "A",
}

ACCOUNTS_SEED = [
    {
        "id": "acc_officer", "username": "officer", "password": "demo1234",
        "display_name": "王立业", "role": ROLE_OFFICER,
        "org": "华晟建设发展有限公司 · 采购部（采购经办）",
    },
    {
        "id": "acc_officer2", "username": "officer2", "password": "demo1234",
        "display_name": "张敏", "role": ROLE_OFFICER,
        "org": "华晟建设发展有限公司 · 采购部（第二采购经办）",
    },
    {
        "id": "acc_legal", "username": "legal", "password": "demo1234",
        "display_name": "李慎言", "role": ROLE_LEGAL,
        "org": "华晟建设发展有限公司 · 法务部（法务）",
    },
    {
        "id": "acc_approver", "username": "approver", "password": "demo1234",
        "display_name": "赵宏图", "role": ROLE_APPROVER,
        "org": "华晟建设发展有限公司 · 工程管理中心（业务批准人）",
    },
    {
        "id": "acc_admin", "username": "admin", "password": "demo1234",
        "display_name": "周正纲", "role": ROLE_ADMIN,
        "org": "华晟建设发展有限公司 · 风控与制度管理（管理员）",
    },
    {
        "id": "acc_cfo", "username": "cfo", "password": "demo1234",
        "display_name": "钱守正", "role": ROLE_FINANCE_HEAD,
        "org": "华晟建设发展有限公司 · 财务部总监（预付款例外审批岗）",
    },
    {
        "id": "acc_cfo_deputy", "username": "cfo_deputy", "password": "demo1234",
        "display_name": "孙敏", "role": ROLE_FINANCE_DEPUTY,
        "org": "华晟建设发展有限公司 · 财务部副总监（CFO 岗位代理）",
    },
    {
        "id": "acc_liability_head", "username": "liability_head", "password": "demo1234",
        "display_name": "沈明法", "role": ROLE_LIABILITY_HEAD,
        "org": "华晟建设发展有限公司 · 法务部总监（责任上限例外审批岗）",
    },
    {
        "id": "acc_quality_head", "username": "quality_head", "password": "demo1234",
        "display_name": "石坚", "role": ROLE_QUALITY_HEAD,
        "org": "华晟建设发展有限公司 · 工程管理中心质量总监（保修例外审批岗）",
    },
    {
        "id": "acc_counter", "username": "counterparty", "password": "demo1234",
        "display_name": "陈慕白", "role": ROLE_COUNTER,
        "org": "宏基建设集团有限公司（对方 · 本地模拟收件端）",
    },
]


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), timeout=30, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=30000")
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
  id TEXT PRIMARY KEY,
  username TEXT UNIQUE NOT NULL,
  password TEXT NOT NULL,
  display_name TEXT NOT NULL,
  role TEXT NOT NULL,
  org TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS contracts (
  id TEXT PRIMARY KEY,
  code TEXT UNIQUE NOT NULL,
  title TEXT NOT NULL,
  party_a TEXT NOT NULL,
  party_b TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'drafting',
  owner_id TEXT NOT NULL,
  base_snapshot_id TEXT,
  work_revision INTEGER NOT NULL DEFAULT 1,
  demo_tag TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  exited_by TEXT,
  exit_reason TEXT,
  exited_at TEXT
);
CREATE TABLE IF NOT EXISTS clauses (
  id TEXT NOT NULL,
  contract_id TEXT NOT NULL,
  position INTEGER NOT NULL,
  title TEXT NOT NULL,
  text TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  PRIMARY KEY (contract_id, id)
);
CREATE INDEX IF NOT EXISTS idx_clauses_contract ON clauses(contract_id, position);
CREATE TABLE IF NOT EXISTS variables (
  id TEXT PRIMARY KEY,
  contract_id TEXT NOT NULL,
  key TEXT NOT NULL,
  label TEXT NOT NULL,
  kind TEXT NOT NULL,
  value TEXT NOT NULL DEFAULT '',
  unit TEXT NOT NULL DEFAULT '',
  source_clause_id TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE (contract_id, key)
);
CREATE TABLE IF NOT EXISTS legal_notes (
  id TEXT PRIMARY KEY,
  contract_id TEXT NOT NULL,
  clause_id TEXT,
  author_id TEXT NOT NULL,
  risk_level TEXT NOT NULL,
  category TEXT NOT NULL,
  content TEXT NOT NULL,
  suggestion TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'open',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS review_rounds (
  id TEXT PRIMARY KEY,
  contract_id TEXT NOT NULL,
  seq INTEGER NOT NULL,
  submitted_by TEXT NOT NULL,
  submitted_at TEXT NOT NULL,
  work_revision INTEGER NOT NULL,
  work_hash TEXT NOT NULL,
  legal_status TEXT NOT NULL DEFAULT 'pending',
  legal_by TEXT, legal_at TEXT, legal_comment TEXT DEFAULT '',
  decision TEXT NOT NULL DEFAULT 'pending',
  decision_by TEXT, decision_at TEXT, decision_comment TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS snapshots (
  id TEXT PRIMARY KEY,
  contract_id TEXT NOT NULL,
  seq INTEGER NOT NULL,
  side TEXT NOT NULL,
  author_id TEXT,
  kind TEXT NOT NULL,
  format TEXT,
  doc_json TEXT NOT NULL,
  content_hash TEXT NOT NULL,
  package_id TEXT,
  parent_snapshot_id TEXT,
  round_no INTEGER NOT NULL DEFAULT 0,
  note TEXT DEFAULT '',
  created_at TEXT NOT NULL,
  UNIQUE (contract_id, seq)
);
CREATE INDEX IF NOT EXISTS idx_snapshots_contract ON snapshots(contract_id, seq);
CREATE TABLE IF NOT EXISTS packages (
  id TEXT PRIMARY KEY,
  contract_id TEXT NOT NULL,
  direction TEXT NOT NULL,
  sender_side TEXT NOT NULL,
  recipient_side TEXT NOT NULL,
  format TEXT NOT NULL,
  round_no INTEGER NOT NULL,
  spec_version TEXT NOT NULL,
  payload_json TEXT NOT NULL,
  payload_hash TEXT NOT NULL,
  baseline_hash TEXT,
  result_hash TEXT,
  status TEXT NOT NULL DEFAULT 'sent',
  summary TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  applied_snapshot_id TEXT,
  apply_problems_json TEXT,
  applied_at TEXT,
  withdrawn_at TEXT,
  withdrawn_by TEXT
);
CREATE INDEX IF NOT EXISTS idx_packages_contract ON packages(contract_id, created_at);
CREATE TABLE IF NOT EXISTS acceptances (
  id TEXT PRIMARY KEY,
  contract_id TEXT NOT NULL,
  side TEXT NOT NULL,
  account_id TEXT NOT NULL,
  snapshot_id TEXT NOT NULL,
  package_id TEXT,
  content_hash TEXT NOT NULL,
  round_no INTEGER,
  comment TEXT NOT NULL DEFAULT '',
  superseded INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS rejections (
  id TEXT PRIMARY KEY,
  contract_id TEXT NOT NULL,
  side TEXT NOT NULL,
  account_id TEXT NOT NULL,
  snapshot_id TEXT,
  package_id TEXT,
  reason TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS facts (
  id TEXT PRIMARY KEY,
  contract_id TEXT NOT NULL,
  seq INTEGER NOT NULL,
  kind TEXT NOT NULL,
  account_id TEXT,
  side TEXT,
  detail_json TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS inbox_state (
  contract_id TEXT PRIMARY KEY,
  recipient_side TEXT NOT NULL DEFAULT 'B',
  current_snapshot_id TEXT,
  baseline_hash TEXT,
  cleared INTEGER NOT NULL DEFAULT 0,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS final_contracts (
  id TEXT PRIMARY KEY,
  contract_id TEXT UNIQUE NOT NULL,
  content_hash TEXT NOT NULL,
  doc_json TEXT NOT NULL,
  a_acceptance_id TEXT NOT NULL,
  b_acceptance_id TEXT NOT NULL,
  finalized_by TEXT NOT NULL,
  finalized_at TEXT NOT NULL
);
-- --------------------------------------------------------------------------- #
-- 偏离治理：公司立场 / 岗位代理 / 风险核对运行 / 偏离申请 / 分岗批准范围 /
-- 真实专家任务 / 接受后更正协商。全部只追加或状态留痕，不删过往审批。
-- --------------------------------------------------------------------------- #
CREATE TABLE IF NOT EXISTS policy_positions (
  risk_key TEXT PRIMARY KEY,
  title TEXT NOT NULL,
  metric TEXT NOT NULL,
  policy_limit REAL NOT NULL,
  limit_text TEXT NOT NULL,
  unit_label TEXT NOT NULL,
  position_id TEXT NOT NULL,
  position_name TEXT NOT NULL,
  owner_account_id TEXT NOT NULL,
  owner_role TEXT NOT NULL,
  authority_ceiling REAL NOT NULL,
  ceiling_text TEXT NOT NULL,
  internal_note TEXT NOT NULL DEFAULT '',
  policy_version TEXT NOT NULL,
  updated_by TEXT,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS policy_audit (
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL,
  actor_id TEXT,
  detail_json TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS position_delegations (
  id TEXT PRIMARY KEY,
  position_id TEXT NOT NULL,
  grantor_account_id TEXT NOT NULL,
  delegate_account_id TEXT NOT NULL,
  risk_keys_json TEXT NOT NULL,
  max_bound REAL NOT NULL,
  currency_scope TEXT NOT NULL,
  valid_from TEXT NOT NULL,
  valid_to TEXT NOT NULL,
  reason TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'active',
  created_by TEXT NOT NULL,
  created_at TEXT NOT NULL,
  revoked_at TEXT,
  revoked_by TEXT
);
CREATE INDEX IF NOT EXISTS idx_delegations_delegate ON position_delegations(delegate_account_id, status);
CREATE TABLE IF NOT EXISTS risk_check_runs (
  id TEXT PRIMARY KEY,
  contract_id TEXT NOT NULL,
  doc_hash TEXT NOT NULL,
  work_revision INTEGER,
  actor_id TEXT,
  engine_version TEXT NOT NULL,
  report_json TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_risk_runs_contract ON risk_check_runs(contract_id, created_at);
CREATE TABLE IF NOT EXISTS deviation_requests (
  id TEXT PRIMARY KEY,
  contract_id TEXT NOT NULL,
  risk_key TEXT NOT NULL,
  seq INTEGER NOT NULL,
  applicant_id TEXT NOT NULL,
  applicant_name TEXT NOT NULL,
  reason TEXT NOT NULL DEFAULT '',
  requested_json TEXT NOT NULL,
  risk_fact_json TEXT NOT NULL,
  fingerprint TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'submitted',
  parent_request_id TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  decided_at TEXT,
  decision_by TEXT
);
CREATE INDEX IF NOT EXISTS idx_dev_requests_contract ON deviation_requests(contract_id, risk_key);
CREATE TABLE IF NOT EXISTS deviation_approvals (
  id TEXT PRIMARY KEY,
  request_id TEXT NOT NULL,
  contract_id TEXT NOT NULL,
  risk_key TEXT NOT NULL,
  position_id TEXT NOT NULL,
  approver_id TEXT NOT NULL,
  approver_name TEXT NOT NULL,
  via_delegation_id TEXT,
  decision TEXT NOT NULL,
  comment TEXT NOT NULL DEFAULT '',
  scope_json TEXT NOT NULL,
  scope_fingerprint TEXT NOT NULL,
  bound_value REAL,
  currency TEXT DEFAULT '',
  status TEXT NOT NULL DEFAULT 'active',
  revoked_by TEXT,
  revoked_at TEXT,
  revoke_reason TEXT DEFAULT '',
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_dev_approvals_contract ON deviation_approvals(contract_id, risk_key, status);
CREATE TABLE IF NOT EXISTS expert_tasks (
  id TEXT PRIMARY KEY,
  contract_id TEXT NOT NULL,
  request_id TEXT,
  risk_key TEXT NOT NULL,
  position_id TEXT NOT NULL,
  expert_account_id TEXT NOT NULL,
  kind TEXT NOT NULL,
  workload_minutes INTEGER NOT NULL,
  title TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending',
  basis_json TEXT,
  created_at TEXT NOT NULL,
  completed_at TEXT,
  result_approval_id TEXT
);
CREATE INDEX IF NOT EXISTS idx_expert_tasks_contract ON expert_tasks(contract_id, status);
CREATE TABLE IF NOT EXISTS correction_cases (
  id TEXT PRIMARY KEY,
  contract_id TEXT NOT NULL,
  trigger_package_id TEXT,
  acceptance_hash TEXT,
  kind TEXT NOT NULL DEFAULT 'dependency_miscalculation',
  title TEXT NOT NULL,
  finding TEXT NOT NULL,
  detail_json TEXT NOT NULL DEFAULT '{}',
  status TEXT NOT NULL DEFAULT 'open',
  created_by TEXT,
  created_at TEXT NOT NULL,
  closed_at TEXT,
  closed_by TEXT
);
CREATE INDEX IF NOT EXISTS idx_corrections_contract ON correction_cases(contract_id, status);
"""


def init_db(seed_story: bool = True) -> None:
    conn = connect()
    try:
        conn.executescript(SCHEMA)
        # 轻量迁移：旧库 packages 缺少偏离门禁追溯列时补上（新库建表已含/或后续加列）
        pkg_cols = {r["name"] for r in conn.execute("PRAGMA table_info(packages)").fetchall()}
        if "deviation_trace_json" not in pkg_cols:
            conn.execute("ALTER TABLE packages ADD COLUMN deviation_trace_json TEXT")
        ts = now_iso()
        for a in ACCOUNTS_SEED:
            conn.execute(
                "INSERT OR IGNORE INTO accounts(id,username,password,display_name,role,org,created_at) "
                "VALUES (?,?,?,?,?,?,?)",
                (a["id"], a["username"], a["password"], a["display_name"], a["role"], a["org"], ts),
            )
        if seed_story and conn.execute("SELECT COUNT(*) FROM contracts").fetchone()[0] == 0:
            from . import services  # 延迟导入避免循环
            services.seed_story_contract(conn)
        # 公司立场默认值（管理员后续修改走 UPDATE + 审计；重启不覆盖）
        from . import deviation_service as D
        D.seed_policy(conn)
        conn.commit()
    finally:
        conn.close()


def row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


def fetch_account(conn: sqlite3.Connection, account_id: str | None) -> dict[str, Any] | None:
    if not account_id:
        return None
    return row_to_dict(conn.execute("SELECT * FROM accounts WHERE id=?", (account_id,)).fetchone())


def next_fact_seq(conn: sqlite3.Connection, contract_id: str) -> int:
    row = conn.execute("SELECT COALESCE(MAX(seq),0)+1 AS s FROM facts WHERE contract_id=?",
                       (contract_id,)).fetchone()
    return int(row["s"])


def add_fact(conn: sqlite3.Connection, contract_id: str, kind: str, *,
             account_id: str | None = None, side: str | None = None,
             detail: dict[str, Any] | None = None, created_at: str | None = None) -> dict[str, Any]:
    import json
    fid = new_id("fact")
    seq = next_fact_seq(conn, contract_id)
    ts = created_at or now_iso()
    conn.execute(
        "INSERT INTO facts(id,contract_id,seq,kind,account_id,side,detail_json,created_at) "
        "VALUES (?,?,?,?,?,?,?,?)",
        (fid, contract_id, seq, kind, account_id, side,
         json.dumps(detail or {}, ensure_ascii=False), ts),
    )
    return {"id": fid, "seq": seq, "kind": kind, "created_at": ts, "detail": detail or {}}

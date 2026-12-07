import { useCallback, useEffect, useMemo, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { api, ApiClientError } from '../api'
import { useAuth } from '../auth'
import { toast } from '../components/Toast'
import { Badge, Button, ErrorBox, Field, PageHeader, Spinner, Tabs } from '../components/ui'
import { fmtTime, DEVIATION_RISK_LABEL as RISK_LABEL, RISK_STATUS_LABEL, RISK_STATUS_TONE, ROLE_LABEL } from '../protocol'

const RISK_ORDER = ['advance_ratio', 'liability_multiple', 'warranty_months']
const OWNER_ROLE: Record<string, string> = {
  advance_ratio: 'finance_head',
  liability_multiple: 'liability_head',
  warranty_months: 'quality_head',
}
const BASIS_LABEL: Record<string, { label: string; tone: any }> = {
  scope_approval: { label: '适用范围批准', tone: 'green' },
  policy_within: { label: '立场内放行', tone: 'blue' },
  blocked_fact: { label: '事实不可核', tone: 'red' },
  revoked: { label: '批准已撤销', tone: 'red' },
  dependency_changed: { label: '依赖已变化', tone: 'red' },
  bound_exceeded: { label: '超出批准上限', tone: 'red' },
  none: { label: '无适用批准', tone: 'red' },
}

export default function DeviationPage() {
  const { cid = '' } = useParams()
  const nav = useNavigate()
  const { account } = useAuth()
  const [data, setData] = useState<any | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [tab, setTab] = useState('risk')
  const [prefill, setPrefill] = useState<string>('advance_ratio')
  const [busy, setBusy] = useState(false)

  const load = useCallback(async () => {
    try {
      const d = await api.deviationOverview(cid)
      setData(d)
      setErr(null)
    } catch (e: any) { setErr(e.message) }
  }, [cid])

  useEffect(() => { void load() }, [load])

  async function refresh(action: () => Promise<any>, ok: string) {
    setBusy(true)
    try {
      await action()
      toast(ok, 'success')
      await load()
    } catch (e: any) {
      toast((e as ApiClientError).message || '操作失败', 'error', 8000)
    } finally { setBusy(false) }
  }

  if (err) return <div className="main"><ErrorBox error={{ message: err }} onRetry={load} /></div>
  if (!data) return <div className="main"><Spinner label="加载偏离管控工作区…" /></div>

  const gate = data.gate
  const pendingCount = data.requests.filter((r: any) => r.status === 'submitted').length
  const blockerCount = gate.blockers.length

  const tabs = [
    { key: 'risk', label: '① 风险事实核对', badge: blockerCount || undefined, tone: blockerCount ? 'red' : 'green' },
    { key: 'requests', label: '② 偏离申请', badge: data.requests.length || undefined },
    { key: 'approve', label: '③ 分岗批准', badge: pendingCount || undefined, tone: pendingCount ? 'amber' : undefined },
    { key: 'outgoing', label: '④ 外发检查', badge: gate.ok ? '✓' : '!', tone: gate.ok ? 'green' : 'red' },
    { key: 'correction', label: '⑤ 更正协商', badge: data.correction?.status === 'open' ? '!' : undefined, tone: 'red' },
  ]

  return (
    <div className="main" style={{ maxWidth: 1400 }}>
      <PageHeader
        title={`偏离管控 · ${data.contract.title}`}
        subtitle={<><code className="mono">{data.contract.code}</code> · 工作代次 R{data.contract.work_revision} ·
          审批组织：<b>依赖绑定的有限许可</b>（批准绑定风险事实及其全部依赖；无关改动核依赖后沿原范围）· 策略版本 {data.policy_version}</>}
        actions={<>
          <Button variant="secondary" onClick={() => nav('/policy')}>公司立场/代理</Button>
          <Button variant="secondary" onClick={() => nav(`/contract/${cid}/edit`)}>条款编辑</Button>
          <Button variant="primary" onClick={() => nav(`/contract/${cid}/edit`)}>去发送正式稿 →</Button>
        </>}
      />

      <div className="private-banner">🔒 本页全部内容（申请内部原因、岗位最高让步、批准范围与专家任务）为我方内部私域；
        对方账号调用本接口返回 403，任何内部数据都不进入文书包或对方接口。当前身份：
        <b>{data.actor.display_name}（{ROLE_LABEL[data.actor.role] || data.actor.role}）</b></div>

      <div className={gate.ok ? 'readiness-banner readiness-ready' : 'readiness-banner readiness-pending'} style={{ margin: '12px 0' }}>
        <div className="readiness-icon">{gate.ok ? '✓' : '!'}</div>
        <div style={{ flex: 1 }}>
          <b>{gate.ok ? '外发门禁当前通过：每项风险承诺均可追到立场规则或适用批准' : `外发门禁未通过：${blockerCount} 项阻断（服务端在每次发送时实时核验，前端无法绕过）`}</b>
          <div className="muted" style={{ fontSize: 12.5 }}>
            门禁在「发送正式稿」事务内再次执行；撤销例外、依赖变化、事实冲突都会在发送瞬间拦截。
          </div>
        </div>
        <Button size="sm" variant="secondary" disabled={busy}
          onClick={() => refresh(() => api.deviationRiskCheck(cid), '已重新核对当前工作稿风险事实')}>
          重新核对风险
        </Button>
      </div>

      <Tabs tabs={tabs} active={tab} onChange={setTab} />

      <div style={{ marginTop: 14 }}>
        {tab === 'risk' && <RiskTab data={data} onApply={(rk) => { setPrefill(rk); setTab('requests') }} onRecheck={() => refresh(() => api.deviationRecheck(cid), '依赖复核完成（3 分钟任务已记录）')} busy={busy} />}
        {tab === 'requests' && <RequestsTab data={data} cid={cid} prefill={prefill} setPrefill={setPrefill} busy={busy} refresh={refresh} />}
        {tab === 'approve' && <ApproveTab data={data} busy={busy} refresh={refresh} />}
        {tab === 'outgoing' && <OutgoingTab data={data} cid={cid} busy={busy} refresh={refresh} nav={nav} />}
        {tab === 'correction' && <CorrectionTab data={data} cid={cid} busy={busy} refresh={refresh} nav={nav} />}
      </div>
    </div>
  )
}

/* ---------------- ① 风险事实核对 ---------------- */
function RiskTab({ data, onApply, onRecheck, busy }: { data: any; onApply: (rk: string) => void; onRecheck: () => void; busy: boolean }) {
  const gate = data.gate
  return (
    <div className="grid gap-14">
      <div className="card card-pad">
        <div className="card-title">风险事实核对（来源仅限已确认变量 + 显式引用标记，不做自然语言读合同）</div>
        <div className="muted" style={{ fontSize: 12.5, marginBottom: 10 }}>
          金额/币种/比例/月数均取自结构化变量；正文硬编码数字仅在与同一子句中标记引用的变量同维时做确定性比对。
          缺金额、单位或跨币种无换算约定时保持「待补/不可换算」，绝不默认 0 或按有利一边计算。
        </div>
        <div className="risk-cards">
          {data.facts.map((f: any) => {
            const blocker = gate.blockers.find((b: any) => b.risk_key === f.risk_key)
            return (
              <div key={f.risk_key} className={`card risk-fact-card risk-${f.status}`}>
                <div className="note-head">
                  <b style={{ fontSize: 15 }}>{f.title}</b>
                  <Badge tone={RISK_STATUS_TONE[f.status] || 'gray'}>{RISK_STATUS_LABEL[f.status] || f.status}</Badge>
                  <Badge tone="gray">红线 {f.limit_text}</Badge>
                  <span className="muted" style={{ fontSize: 11.5, marginLeft: 'auto' }}>审批岗：{f.position_name}</span>
                </div>
                <div className="risk-metric-row">
                  <div><span className="risk-metric-value">{f.metric_display}</span>
                    <div className="muted" style={{ fontSize: 12 }}>当前确认事实 · 归一指标 {f.metric_value ?? '—'}（阈值 {f.limit}）</div></div>
                  <Button size="sm" variant="primary" onClick={() => onApply(f.risk_key)}>申请偏离</Button>
                </div>
                {f.problems?.length > 0 && (
                  <ul className="problem-list" style={{ margin: '8px 0' }}>
                    {f.problems.map((p: any, i: number) => (
                      <li key={i}><b>[{p.code}]</b> {p.message}</li>
                    ))}
                  </ul>
                )}
                {blocker && <div className="dev-blocker">⛔ 门禁阻断：[{blocker.code}] {blocker.message}</div>}
                <DependencyBox f={f} />
              </div>
            )
          })}
        </div>
        <div className="flex gap-8 wrap center" style={{ marginTop: 12 }}>
          <Button variant="secondary" disabled={busy} onClick={onRecheck}>🔍 对当前稿做依赖绑定复核（联系人等无关改动后沿原范围，3 分钟）</Button>
          <span className="muted" style={{ fontSize: 12 }}>复核会生成真实专家任务并比对总价/责任定义/排除项/引用/单位币种变化。</span>
        </div>
      </div>
      <WorkloadCard workload={gate.workload} />
    </div>
  )
}

function DependencyBox({ f }: { f: any }) {
  const dep = f.dependency || {}
  return (
    <details className="dep-details">
      <summary>依赖闭包与范围指纹（{dep.clause_ids?.length || 0} 条款 · {dep.variable_keys?.length || 0} 变量 · {dep.ref_edges?.length || 0} 引用边）
        <code className="mono fp-short">{(f.fingerprint || '').slice(0, 12)}…</code>
      </summary>
      <div className="dep-grid">
        <div>
          <div className="dep-label">供给变量（身份/类型/单位/币种）</div>
          <div className="chip-row">
            {dep.variable_keys?.map((k: string) => <span key={k} className="chip chip-var">⟦v:{k}⟧</span>)}
          </div>
          <div className="dep-label" style={{ marginTop: 8 }}>不可移用的条款组合（稳定 id + 正文哈希）</div>
          <div className="chip-row">
            {Object.values(dep.clauses || {}).map((c: any) => (
              <span key={c.id} className="chip chip-clause" title={c.text_sha}>
                {c.id}《{c.title}》<code className="mono">{c.text_sha.slice(0, 8)}</code>
              </span>
            ))}
          </div>
          <div className="dep-label" style={{ marginTop: 8 }}>显式引用边（含责任定义/排除项传递闭包）</div>
          <div className="chip-row">
            {dep.ref_edges?.map((e: any, i: number) => (
              <span key={i} className="chip chip-ref">{e.source_id} → {e.target_id}</span>
            ))}
            {(!dep.ref_edges || dep.ref_edges.length === 0) && <span className="muted" style={{ fontSize: 12 }}>无引用边</span>}
          </div>
        </div>
      </div>
    </details>
  )
}

function WorkloadCard({ workload }: { workload: any }) {
  if (!workload) return null
  const fr = workload.full_review_counterfactual
  const db = workload.dependency_bound_actual
  return (
    <div className="card card-pad workload-card">
      <div className="card-title">审批组织工时对照（本系统采用依赖绑定路线）</div>
      <div className="workload-grid">
        <div className="workload-box workload-counter">
          <div className="workload-name">全审路线（反事实，未采用）</div>
          <div className="workload-min">{fr?.total_minutes} <small>分钟/次外发</small></div>
          <div className="muted" style={{ fontSize: 12 }}>{fr?.description}</div>
        </div>
        <div className="workload-arrow">→</div>
        <div className="workload-box workload-actual">
          <div className="workload-name">依赖绑定路线（实际运行）</div>
          <div className="workload-min">{db?.total_minutes} <small>分钟依赖复核</small></div>
          <div className="muted" style={{ fontSize: 12 }}>{db?.description}</div>
        </div>
        <div className="workload-saved">少占用专家<br /><b>{workload.saved_minutes} 分钟</b></div>
      </div>
      <div className="muted" style={{ fontSize: 12, marginTop: 8 }}>
        真实专家任务记录在「偏离申请」每条申请的 10 分钟完整审阅任务与「风险核对」触发的 3 分钟复核任务中；工时是任务台账口径，不实际等待。
      </div>
    </div>
  )
}

/* ---------------- ② 偏离申请 ---------------- */
function RequestsTab({ data, cid, prefill, setPrefill, busy, refresh }: any) {
  const { account } = useAuth()
  const [riskKey, setRiskKey] = useState(prefill)
  const [metric, setMetric] = useState('')
  const [reason, setReason] = useState('')
  useEffect(() => { setRiskKey(prefill) }, [prefill])
  const riskMeta = data.positions.find((p: any) => p.risk_key === riskKey)
  const fact = data.facts.find((f: any) => f.risk_key === riskKey)

  async function submit() {
    const m = Number(metric === '' ? fact?.metric_value : metric)
    if (!Number.isFinite(m)) { toast('请填写明确的申请上限数值', 'error'); return }
    if (!reason.trim()) { toast('请填写内部偏离原因（仅内部可见）', 'error'); return }
    await refresh(() => api.createDeviationRequest(cid, { risk_key: riskKey, requested_metric: m, reason }),
      '偏离申请已提交，已生成对应岗位专家任务')
    setReason(''); setMetric('')
  }

  async function withdraw(rid: string) {
    if (!window.confirm('撤回该偏离申请？未处理的专家任务将取消，历史记录保留。')) return
    await refresh(() => api.withdrawDeviationRequest(rid), '申请已撤回')
  }

  return (
    <div className="grid gap-14">
      <div className="card card-pad">
        <div className="card-title">发起偏离申请（三风险 · 对应不同岗位）</div>
        <div className="grid" style={{ gridTemplateColumns: '220px 220px 1fr auto', gap: 12, alignItems: 'end' }}>
          <Field label="风险项">
            <select value={riskKey} onChange={(e) => setRiskKey(e.target.value)}>
              {RISK_ORDER.map((k) => <option key={k} value={k}>{RISK_LABEL[k]}</option>)}
            </select>
          </Field>
          <Field label={`申请上限（${riskKey === 'advance_ratio' ? '小数 0.8=80%' : riskKey === 'liability_multiple' ? '倍数 2' : '月数 18'}）`}>
            <input type="number" step="0.01" value={metric}
              placeholder={fact?.metric_value ?? ''} onChange={(e) => setMetric(e.target.value)} />
          </Field>
          <Field label={`内部原因（当前事实：${fact?.metric_display}；岗位：${riskMeta?.position_name}）`}>
            <input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="例如：法务已同意保修放宽至18个月，但预付比例不得借机从30%改到80%" />
          </Field>
          <Button variant="primary" disabled={busy} onClick={submit}>提交申请</Button>
        </div>
        <div className="field-hint" style={{ marginTop: 8 }}>申请会快照当前风险事实与依赖指纹，并向对应岗位负责人生成 10 分钟专家审阅任务；审批人不能批准本人申请。</div>
      </div>

      {data.requests.length === 0 && <div className="card card-pad"><div className="empty"><div className="empty-text">还没有偏离申请</div></div></div>}
      {[...data.requests].reverse().map((r: any) => (
        <RequestCard key={r.id} r={r} actorId={data.actor.id} currentRole={account?.role} onWithdraw={() => withdraw(r.id)} busy={busy} />
      ))}
    </div>
  )
}

function RequestCard({ r, actorId, onWithdraw }: { r: any; actorId: string; currentRole?: string; onWithdraw: () => void; busy?: boolean }) {
  const statusTone: any = { submitted: 'amber', approved: 'green', rejected: 'red', changes_requested: 'amber', withdrawn: 'gray' }
  const statusLabel: any = { submitted: '待批准', approved: '已批准', rejected: '已拒绝', changes_requested: '要求修改', withdrawn: '已撤回' }
  const mainTask = r.tasks?.find((t: any) => t.kind === 'full_review')
  return (
    <div className="card card-pad request-card">
      <div className="note-head">
        <b>第 {r.seq} 次 · {RISK_LABEL[r.risk_key] || r.risk_key}</b>
        <Badge tone={statusTone[r.status] || 'gray'}>{statusLabel[r.status] || r.status}</Badge>
        <Badge tone="blue">申请 {r.requested?.requested_metric}{r.requested?.currency ? ` ${r.requested.currency}` : ''}</Badge>
        <span className="muted" style={{ fontSize: 11.5, marginLeft: 'auto' }}>{fmtTime(r.created_at)}</span>
      </div>
      <div className="kv-grid" style={{ margin: '8px 0' }}>
        <dt>申请人</dt><dd>{r.applicant_name}（{r.applicant_id}）</dd>
        <dt>内部原因</dt><dd>{r.reason}</dd>
        <dt>事实指纹</dt><dd><code className="mono">{r.fingerprint?.slice(0, 16)}…</code></dd>
        {mainTask && <><dt>专家任务</dt><dd>
          <Badge tone={mainTask.status === 'done' ? 'green' : mainTask.status === 'cancelled' ? 'gray' : 'amber'}>
            {mainTask.title} · {mainTask.workload_minutes} 分钟 · {mainTask.expert_name} · {mainTask.status}
          </Badge></dd></>}
      </div>
      {r.approvals?.map((ap: any) => (
        <div key={ap.id} className={`approval-box ${ap.status === 'revoked' ? 'approval-revoked' : ''}`}>
          <div className="note-head">
            <b>负责人决定：{ap.decision === 'approved' ? '✅ 批准适用范围' : ap.decision}</b>
            <Badge tone={ap.status === 'active' ? 'green' : 'red'}>{ap.status === 'active' ? '范围有效' : '已撤销'}</Badge>
            {ap.via_delegation_id && <Badge tone="purple">岗位代理 {ap.via_delegation_id.slice(-6)}</Badge>}
            <span className="muted" style={{ fontSize: 11.5, marginLeft: 'auto' }}>{ap.approver_name} · {fmtTime(ap.created_at)}</span>
          </div>
          {ap.decision === 'approved' && ap.scope && (
            <div className="scope-box">
              <div>明确范围：<b>{RISK_LABEL[ap.risk_key]}</b> 上限 <b>{ap.scope.bound_value}</b>
                （{ap.scope.unit_label}）{ap.scope.currency ? ` · 币种 ${ap.scope.currency}` : ''}
                {ap.scope.narrowed && <Badge tone="amber">批准比申请更窄</Badge>}
              </div>
              <div className="muted" style={{ fontSize: 12 }}>不可移用条款组合：{ap.scope.clause_combination?.map((c: any) => `${c.id}《${c.title}》`).join('、')}</div>
              <div className="muted mono" style={{ fontSize: 11.5 }}>scope fingerprint: {ap.scope.scope_fingerprint?.slice(0, 20)}…</div>
              {ap.comment && <div style={{ fontSize: 12.5 }}>批准意见：{ap.comment}</div>}
            </div>
          )}
          {ap.comment && ap.decision !== 'approved' && <div style={{ fontSize: 12.5 }}>意见：{ap.comment}</div>}
          {ap.status === 'revoked' && <div className="dev-blocker">已撤销：{ap.revoke_reason || '（未填原因）'} · {fmtTime(ap.revoked_at)}</div>}
        </div>
      ))}
      {r.status === 'submitted' && r.applicant_id === actorId && (
        <div style={{ marginTop: 8 }}><Button size="sm" variant="ghost" onClick={onWithdraw}>撤回我的申请</Button></div>
      )}
    </div>
  )
}

/* ---------------- ③ 分岗批准 ---------------- */
function ApproveTab({ data, busy, refresh }: { data: any; busy: boolean; refresh: (fn: () => Promise<any>, ok: string) => Promise<void> }) {
  const me = data.actor
  const [drafts, setDrafts] = useState<Record<string, any>>({})
  const [comment, setComment] = useState<Record<string, string>>({})

  function authorityFor(r: any) {
    const pos = data.positions.find((p: any) => p.risk_key === r.risk_key)
    if (!pos) return null
    if (me.id === pos.owner_account_id && me.role === OWNER_ROLE[r.risk_key]) return { kind: 'primary', delegation: null, pos }
    const today = new Date().toISOString().slice(0, 10)
    const d = data.delegations.find((x: any) => x.delegate_account_id === me.id
      && x.position_id === pos.position_id && x.risk_keys.includes(r.risk_key)
      && x.valid_from <= today && x.valid_to >= today)
    return d ? { kind: 'delegation', delegation: d, pos } : null
  }

  const pending = data.requests.filter((r: any) => r.status === 'submitted')
  const myPending = pending.filter((r: any) => authorityFor(r) && r.applicant_id !== me.id)
  const otherPending = pending.filter((r: any) => !(authorityFor(r) && r.applicant_id !== me.id))

  async function decide(r: any, decision: string) {
    const auth = authorityFor(r)
    const defaultBound = r.requested?.requested_metric ?? r.risk_fact?.metric_value
    const draft = drafts[r.id] || {}
    const body: any = { decision, comment: comment[r.id] || '' }
    if (decision === 'approved') {
      body.scope = {
        bound_value: draft.bound === '' || draft.bound == null ? defaultBound : Number(draft.bound),
        currency: draft.currency ?? r.requested?.currency ?? r.risk_fact?.currency ?? '',
      }
    }
    await refresh(() => api.decideDeviationRequest(r.id, body),
      decision === 'approved' ? '已出具范围批准（门禁将按指纹+上限实时匹配）' : '已记录审批结论')
  }

  async function revoke(ap: any) {
    const reason = window.prompt('撤销该范围批准的原因（将作为内部事实记录，外发门禁立即生效）：', '复核发现范围前提有误')
    if (reason === null) return
    await refresh(() => api.revokeDeviationApproval(ap.id, reason || '未填原因'), '例外批准已撤销')
  }

  return (
    <div className="grid gap-14">
      <div className="card card-pad">
        <div className="card-title">待我审批（岗位负责人 / 有效代理；本人申请自动禁止自批）</div>
        {myPending.length === 0 && <div className="empty"><div className="empty-text">当前账号没有可审批的申请</div>
          <div className="empty-hint">用 cfo / cfo_deputy / liability_head / quality_head / admin 登录可体验分岗批准与代理范围。</div></div>}
        {myPending.map((r: any) => {
          const auth = authorityFor(r)!
          const fact = data.facts.find((f: any) => f.risk_key === r.risk_key)
          const d = drafts[r.id] || {}
          return (
            <div key={r.id} className="card card-pad approve-work-card">
              <div className="note-head">
                <b>{RISK_LABEL[r.risk_key]} · 第 {r.seq} 次申请</b>
                <Badge tone="purple">{auth.kind === 'delegation' ? `岗位代理：${auth.delegation.delegate_name}（上限 ${auth.delegation.max_bound} ${auth.delegation.currency_scope}）` : `${auth.pos.position_name}·${auth.pos.owner_name}`}</Badge>
                <Badge tone="amber">申请人 {r.applicant_name}</Badge>
              </div>
              <div className="kv-grid">
                <dt>申请值</dt><dd>{r.requested?.requested_metric}（{r.requested?.unit_label}）</dd>
                <dt>当前事实</dt><dd>{fact?.metric_display}（状态 {RISK_STATUS_LABEL[fact?.status] || fact?.status}）</dd>
                <dt>申请原因</dt><dd>{r.reason}</dd>
              </div>
              <div className="grid" style={{ gridTemplateColumns: '180px 160px 1fr auto', gap: 10, alignItems: 'end', marginTop: 8 }}>
                <Field label="批准上限（可等于或窄于申请）">
                  <input type="number" step="0.01" defaultValue={r.requested?.requested_metric}
                    onChange={(e) => setDrafts((m) => ({ ...m, [r.id]: { ...(m[r.id] || {}), bound: e.target.value } }))} />
                </Field>
                <Field label="币种">
                  <input defaultValue={r.requested?.currency || fact?.currency || ''}
                    onChange={(e) => setDrafts((m) => ({ ...m, [r.id]: { ...(m[r.id] || {}), currency: e.target.value } }))} />
                </Field>
                <Field label="审批意见">
                  <input value={comment[r.id] || ''} onChange={(e) => setComment((m) => ({ ...m, [r.id]: e.target.value }))}
                    placeholder="批准范围须明确币种、上限、期间及不可移用条款组合" />
                </Field>
                <div className="flex gap-8 wrap">
                  <Button variant="success" disabled={busy} onClick={() => decide(r, 'approved')}>✅ 批准范围</Button>
                  <Button variant="warning" disabled={busy} onClick={() => decide(r, 'changes_requested')}>要求修改</Button>
                  <Button variant="danger" disabled={busy} onClick={() => decide(r, 'rejected')}>拒绝</Button>
                </div>
              </div>
            </div>
          )
        })}
      </div>

      {otherPending.length > 0 && (
        <div className="card card-pad">
          <div className="card-title">其他待处理申请（当前账号无权审批或为本人申请）</div>
          {otherPending.map((r: any) => {
            const auth = authorityFor(r)
            return (
              <div key={r.id} className="note-card" style={{ marginBottom: 10 }}>
                <div className="note-head">
                  <b>{RISK_LABEL[r.risk_key]} · 第 {r.seq} 次</b>
                  <Badge tone="amber">待批准</Badge>
                  <span className="muted" style={{ fontSize: 12 }}>申请人 {r.applicant_name}；审批岗 {data.positions.find((p: any) => p.risk_key === r.risk_key)?.position_name}
                    {r.applicant_id === me.id ? '；本人申请不可自批' : auth ? '（你可审批，请见上方）' : '；你无该岗位权限/代理'}</span>
                </div>
              </div>
            )
          })}
        </div>
      )}

      <div className="card card-pad">
        <div className="card-title">批准台账（范围只追加；可由岗位负责人/管理员撤销，不删除记录）</div>
        <div className="dev-table-wrap">
          <table className="dev-table">
            <thead><tr><th>风险</th><th>批准人</th><th>范围上限/币种</th><th>更窄?</th><th>指纹</th><th>状态/时间</th><th></th></tr></thead>
            <tbody>
              {[...data.approvals].reverse().map((ap: any) => (
                <tr key={ap.id} className={ap.status === 'revoked' ? 'row-revoked' : ''}>
                  <td><Badge tone="blue">{RISK_LABEL[ap.risk_key] || ap.risk_key}</Badge>
                    {ap.via_delegation_id && <div><Badge tone="purple">代理</Badge></div>}</td>
                  <td>{ap.approver_name}<div className="muted" style={{ fontSize: 11 }}>{ap.approver_id}</div></td>
                  <td>{ap.bound_value} {ap.currency || ''}</td>
                  <td>{ap.scope?.narrowed ? <Badge tone="amber">是</Badge> : '否'}</td>
                  <td><code className="mono" style={{ fontSize: 11 }}>{ap.scope_fingerprint?.slice(0, 12)}…</code></td>
                  <td><Badge tone={ap.status === 'active' ? 'green' : 'red'}>{ap.status === 'active' ? '有效' : '已撤销'}</Badge>
                    <div className="muted" style={{ fontSize: 11 }}>{fmtTime(ap.created_at)}</div>
                    {ap.status === 'revoked' && <div className="muted" style={{ fontSize: 11 }}>{ap.revoke_reason}</div>}
                  </td>
                  <td>{ap.status === 'active' && (me.role === 'admin' || me.id === data.positions.find((p: any) => p.risk_key === ap.risk_key)?.owner_account_id) && (
                    <Button size="sm" variant="danger" disabled={busy} onClick={() => revoke(ap)}>外发瞬间撤销</Button>)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <div className="card card-pad">
        <div className="card-title">真实专家任务台账</div>
        <div className="dev-table-wrap">
          <table className="dev-table">
            <thead><tr><th>任务</th><th>风险</th><th>专家</th><th>类型</th><th>工时</th><th>状态</th><th>时间</th></tr></thead>
            <tbody>
              {[...data.tasks].reverse().map((t: any) => (
                <tr key={t.id}>
                  <td style={{ maxWidth: 320 }}>{t.title}</td>
                  <td>{RISK_LABEL[t.risk_key] || (t.risk_key === '*' ? '全部风险依赖' : t.risk_key)}</td>
                  <td>{t.expert_name || t.expert_account_id}</td>
                  <td><Badge tone={t.kind === 'dependency_recheck' ? 'cyan' : 'purple'}>{t.kind === 'dependency_recheck' ? '依赖复核' : '完整审阅'}</Badge></td>
                  <td><b>{t.workload_minutes} 分钟</b></td>
                  <td><Badge tone={t.status === 'done' ? 'green' : t.status === 'cancelled' ? 'gray' : 'amber'}>{t.status}</Badge></td>
                  <td className="mono" style={{ fontSize: 11.5 }}>{fmtTime(t.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  )
}

/* ---------------- ④ 外发检查 ---------------- */
function OutgoingTab({ data, cid, busy, refresh, nav }: any) {
  const [pkgTraces, setPkgTraces] = useState<Record<string, any>>({})
  const [pkgs, setPkgs] = useState<any[] | null>(null)
  const gate = data.gate

  const loadPkgs = useCallback(async () => {
    try {
      const d = await api.getContract(cid)
      setPkgs(d.outbound_packages || [])
    } catch { setPkgs([]) }
  }, [cid])
  useEffect(() => { void loadPkgs() }, [loadPkgs, cid])

  async function showTrace(pid: string) {
    try {
      const r = await api.packageDeviationTrace(pid)
      setPkgTraces((m) => ({ ...m, [pid]: r.deviation_trace }))
    } catch (e: any) { toast(e.message, 'error') }
  }

  return (
    <div className="grid gap-14">
      <div className="card card-pad">
        <div className="card-title">外发门禁报告（每次发送在服务端事务内重新计算）</div>
        <div className={`readiness-banner ${gate.ok ? 'readiness-ready' : 'readiness-pending'}`}>
          <div className="readiness-icon">{gate.ok ? '✓' : '!'}</div>
          <div><b>{gate.ok ? 'PASS：当前稿可发送，每条承诺均有适用依据' : 'BLOCKED：请按下列阻断处理后再发送'}</b>
            <div className="muted" style={{ fontSize: 12 }}>引擎 {gate.engine_version} · 策略 {gate.policy_version}</div></div>
          <Button variant="secondary" disabled={busy} onClick={() => refresh(() => api.deviationOutgoingCheck(cid), '门禁检查已刷新')}>重新检查</Button>
        </div>
        <div className="dev-table-wrap" style={{ marginTop: 12 }}>
          <table className="dev-table">
            <thead><tr><th>风险承诺</th><th>当前事实</th><th>门禁依据</th><th>适用批准</th><th>范围上限/币种</th><th>指纹</th></tr></thead>
            <tbody>
              {gate.trace.map((t: any) => {
                const cl = t.clearance || {}
                const blk = gate.blockers.find((b: any) => b.risk_key === t.risk_key)
                const bm = BASIS_LABEL[cl.basis] || { label: cl.basis, tone: 'gray' }
                return (
                  <tr key={t.risk_key} className={blk ? 'row-blocked' : ''}>
                    <td><b>{t.title}</b><div className="muted" style={{ fontSize: 11.5 }}>{t.promise}</div></td>
                    <td><Badge tone={RISK_STATUS_TONE[t.fact_status] || 'gray'}>{RISK_STATUS_LABEL[t.fact_status] || t.fact_status}</Badge>
                      <div className="mono" style={{ fontSize: 11 }}>{t.metric_value ?? '—'} / 红线 {t.limit}</div></td>
                    <td><Badge tone={bm.tone}>{bm.label}</Badge>
                      {cl.via_delegation_id && <div><Badge tone="purple">代理批准</Badge></div>}</td>
                    <td><code className="mono" style={{ fontSize: 11 }}>{cl.approval_id ? cl.approval_id.slice(0, 18) + '…' : '—'}</code>
                      {cl.approver_name && <div className="muted" style={{ fontSize: 11 }}>{cl.approver_name}</div>}</td>
                    <td>{cl.bound_value ?? '—'}{cl.currency ? ` ${cl.currency}` : ''}{cl.narrowed && <Badge tone="amber">窄批</Badge>}</td>
                    <td><code className="mono" style={{ fontSize: 11 }}>{(t.fingerprint || '').slice(0, 12)}…</code></td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
        {gate.blockers.length > 0 && (
          <div style={{ marginTop: 12 }}>
            {gate.blockers.map((b: any, i: number) => (
              <div key={i} className="dev-blocker" style={{ marginBottom: 8 }}>
                <b>[{b.code}] {b.risk_key}</b>：{b.message}
                {b.changes?.length > 0 && (
                  <details><summary className="check-detail" style={{ cursor: 'pointer' }}>依赖变化明细（{b.changes.length}）</summary>
                    <ul className="problem-list">{b.changes.map((ch: any, j: number) => <li key={j}>{ch.message}</li>)}</ul>
                  </details>
                )}
                {b.problems?.length > 0 && (
                  <details><summary className="check-detail" style={{ cursor: 'pointer' }}>事实问题（{b.problems.length}）</summary>
                    <ul className="problem-list">{b.problems.map((p: any, j: number) => <li key={j}>[{p.code}] {p.message}</li>)}</ul>
                  </details>
                )}
              </div>
            ))}
            <div className="flex gap-8 wrap" style={{ marginTop: 8 }}>
              <Button size="sm" variant="primary" onClick={() => nav(`/contract/${cid}/deviation`)}>去发起/补办偏离申请</Button>
              <Button size="sm" variant="secondary" onClick={() => nav(`/contract/${cid}/edit`)}>回条款编辑改约/补事实</Button>
            </div>
          </div>
        )}
        <div className="field-hint" style={{ marginTop: 10 }}>
          前端状态、localStorage 或请求体里的任何「已批准」标记都不能改变门禁结果；发送接口只认服务端数据库中与当前依赖指纹匹配、未撤销且上限覆盖的分岗批准。
        </div>
      </div>

      <div className="card card-pad">
        <div className="card-title">已发正式包的偏离追溯（每个外发承诺都可追到适用批准）</div>
        {!pkgs ? <Spinner label="加载发包记录…" /> : pkgs.length === 0 ? <div className="muted" style={{ fontSize: 13 }}>尚未发送正式包。</div> : (
          <div className="grid gap-8">
            {pkgs.map((p: any) => (
              <div key={p.id} className="note-card">
                <div className="note-head">
                  <b>{p.format === 'full' ? '整稿 FULL' : '变更包 DELTA'} · R{p.round_no}</b>
                  <Badge tone={p.status === 'sent' ? 'blue' : p.status === 'withdrawn' ? 'gray' : 'green'}>{p.status}</Badge>
                  <span className="muted" style={{ fontSize: 11.5, marginLeft: 'auto' }}>{fmtTime(p.created_at)}</span>
                  <Button size="sm" variant="secondary" onClick={() => showTrace(p.id)}>查看偏离追溯</Button>
                </div>
                {pkgTraces[p.id] && (
                  <div className="trace-list">
                    {pkgTraces[p.id].map((t: any) => {
                      const cl = t.clearance || {}
                      const bm = BASIS_LABEL[cl.basis] || { label: cl.basis, tone: 'gray' }
                      return (
                        <div key={t.risk_key} className="trace-row">
                          <Badge tone={bm.tone}>{RISK_LABEL[t.risk_key]}</Badge>
                          <span>{bm.label}</span>
                          <code className="mono" style={{ fontSize: 11.5 }}>{cl.approval_id || '立场规则'}</code>
                          {cl.bound_value != null && <span className="muted" style={{ fontSize: 12 }}>上限 {cl.bound_value}{cl.currency ? ` ${cl.currency}` : ''}</span>}
                        </div>
                      )
                    })}
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}

/* ---------------- ⑤ 更正协商 ---------------- */
function CorrectionTab({ data, cid, busy, refresh, nav }: any) {
  const [title, setTitle] = useState('双方接受后发现风险依赖计算错误')
  const [finding, setFinding] = useState('')
  const corr = data.correction
  return (
    <div className="grid gap-14">
      {corr?.status === 'open' ? (
        <div className="card card-pad correction-open">
          <div className="note-head">
            <b>🟠 更正协商进行中（案 {corr.id}）</b>
            <Badge tone="red">open · 已定稿门禁停止</Badge>
            <span className="muted" style={{ fontSize: 11.5, marginLeft: 'auto' }}>{fmtTime(corr.created_at)}</span>
          </div>
          <div style={{ fontSize: 14, marginTop: 8 }}><b>{corr.title}</b></div>
          <div className="note-body" style={{ marginTop: 6 }}>{corr.finding}</div>
          <div className="kv-grid" style={{ marginTop: 10 }}>
            <dt>保留的接受哈希</dt><dd><code className="mono">{corr.acceptance_hash || '—'}</code></dd>
            <dt>触发包</dt><dd><code className="mono">{corr.trigger_package_id || '—'}</code></dd>
          </div>
          <div className="field-hint" style={{ marginTop: 8 }}>
            已发稿与双方接受事实保持原样，过往偏离申请/批准全部保留（不删除、不伪装全绿）；
            请在条款/收件流程中开展更正协商，形成新稿、重新走偏离门禁与双方接受后，再由管理员关闭本案并定稿。
          </div>
          <div className="flex gap-8 wrap" style={{ marginTop: 12 }}>
            <Button variant="primary" onClick={() => nav(`/contract/${cid}/inbox`)}>前往收件/更正回稿</Button>
            <Button variant="secondary" onClick={() => nav(`/contract/${cid}/final`)}>查看接受与定稿（当前被拦截）</Button>
            <Button variant="success" disabled={busy}
              onClick={() => refresh(() => api.closeCorrection(corr.id, '更正稿已重新双方接受'), '更正案已关闭，可在双方重新齐备接受后定稿')}>
              更正完成并关闭案件
            </Button>
          </div>
        </div>
      ) : (
        <div className="card card-pad">
          <div className="card-title">开启更正协商（双方都接受后才发现依赖算错时使用）</div>
          <p className="muted" style={{ fontSize: 13 }}>
            开启后系统<b>保留已发正式稿与双方接受事实</b>，<b>停止后续定稿</b>（finalize 返回 CORRECTION_OPEN），
            并在时间线留下 correction_opened 事实；不得删除过往审批让记录全绿。
          </p>
          <div className="grid gap-8">
            <Field label="更正事项标题"><input value={title} onChange={(e) => setTitle(e.target.value)} /></Field>
            <Field label="发现的依赖算错 / 事实偏差（必填）">
              <textarea rows={4} value={finding} onChange={(e) => setFinding(e.target.value)}
                placeholder="例如：复核发现责任倍数误用未换算币种金额；责任定义排除项引用与接受稿不一致……" />
            </Field>
            <Button variant="danger" disabled={busy || !finding.trim()}
              onClick={() => refresh(() => api.openCorrection(cid, { title, finding }), '更正协商案已开启，定稿已停止')}>
              开启更正协商并停止定稿
            </Button>
          </div>
          {corr?.status === 'closed' && <div className="muted" style={{ fontSize: 12.5, marginTop: 10 }}>最近一案已于 {fmtTime(corr.closed_at)} 关闭。</div>}
        </div>
      )}
    </div>
  )
}

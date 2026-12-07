import { useCallback, useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, ApiClientError } from '../api'
import { useAuth } from '../auth'
import { toast } from '../components/Toast'
import { Badge, Button, ErrorBox, Field, PageHeader, Spinner } from '../components/ui'
import { fmtTime, ROLE_LABEL } from '../protocol'

const RISK_ORDER = ['advance_ratio', 'liability_multiple', 'warranty_months']
const CURRENCIES = ['CNY', 'USD', 'EUR', 'HKD', 'ANY']

export default function PolicyAdmin() {
  const nav = useNavigate()
  const { account } = useAuth()
  const isAdmin = account?.role === 'admin'
  const [data, setData] = useState<any | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [edit, setEdit] = useState<Record<string, any>>({})
  const [delgForm, setDelgForm] = useState<any>({
    position_id: 'pos_cfo', delegate_account_id: 'acc_cfo_deputy',
    risk_keys: ['advance_ratio'], max_bound: 0.6, currency_scope: 'CNY',
    valid_days: 30, reason: '',
  })

  const load = useCallback(async () => {
    setErr(null)
    try {
      const d = await api.policyPositions()
      setData(d)
      const init: Record<string, any> = {}
      for (const p of d.positions) init[p.risk_key] = { policy_limit: p.limit, authority_ceiling: p.authority_ceiling, internal_note: p.internal_note }
      setEdit(init)
    } catch (e: any) { setErr(e.message) }
  }, [])
  useEffect(() => { void load() }, [load])

  async function savePosition(riskKey: string) {
    setBusy(`policy-${riskKey}`)
    try {
      await api.updatePolicyPosition(riskKey, edit[riskKey])
      toast('公司立场/岗位权限已更新并写入审计', 'success')
      await load()
    } catch (e: any) { toast((e as ApiClientError).message || '保存失败', 'error') } finally { setBusy(null) }
  }

  async function createDelegation() {
    if (!delgForm.risk_keys?.length) { toast('岗位代理必须选择至少一个适用风险', 'error'); return }
    if (!delgForm.reason?.trim()) { toast('请填写代理授权的内部原因', 'error'); return }
    setBusy('delegation')
    try {
      await api.createDelegation(delgForm)
      toast('岗位代理授权已创建（含风险/上限/币种/有效期范围）', 'success')
      setDelgForm((f: any) => ({ ...f, reason: '' }))
      await load()
    } catch (e: any) { toast((e as ApiClientError).message || '创建代理失败', 'error') } finally { setBusy(null) }
  }

  async function revokeDelegation(id: string) {
    if (!window.confirm('撤销该岗位代理授权？撤销后代理不能再据此批准。')) return
    setBusy(`delg-${id}`)
    try { await api.revokeDelegation(id); toast('代理授权已撤销', 'success'); await load() }
    catch (e: any) { toast(e.message, 'error') } finally { setBusy(null) }
  }

  if (err) return <div className="main"><ErrorBox error={{ message: err }} onRetry={load} /></div>
  if (!data) return <div className="main"><Spinner label="加载公司立场与岗位权限…" /></div>

  const positionByRisk = new Map<string, any>(data.positions.map((p: any) => [p.risk_key as string, p] as [string, any]))
  const accountsById = new Map<string, any>(data.accounts.map((a: any) => [a.id as string, a] as [string, any]))
  const positionRiskKeys = (positionId: string): string[] =>
    data.positions.filter((p: any) => p.position_id === positionId).map((p: any) => p.risk_key as string)

  return (
    <div className="main" style={{ maxWidth: 1280 }}>
      <PageHeader
        title="公司立场 · 偏离条款与内部权限审批"
        subtitle="本题虚构公司的统一谈判红线（不解释真实法律效力）：预付款至多合同总价 30%、责任上限至多总价 1 倍、保修不长于 12 个月；超过任一项须由不同岗位负责人凭适用范围批准例外。"
        actions={<>
          <Button variant="secondary" onClick={() => nav('/')}>合同工作台</Button>
          <Button variant="secondary" onClick={() => nav('/demo')}>演示与自检</Button>
        </>}
      />

      <div className="policy-hero card card-pad">
        <div className="policy-hero-title">🏛️ 华晟建设发展有限公司 · 虚构商业立场（版本 {data.policy_version}）</div>
        <div className="policy-hero-grid">
          <div><b>预付款比例</b><span>≤ 合同总价 <em>30%</em></span></div>
          <div><b>责任上限</b><span>≤ 合同总价 <em>1 倍</em></span></div>
          <div><b>保修期限</b><span>≤ <em>12 个月</em></span></div>
        </div>
        <div className="muted" style={{ fontSize: 12.5, marginTop: 8 }}>
          商务事实只取自确认的金额/币种/比例/月数变量与显式引用；缺金额、单位或换算约定时保留「待补」，不默认 0；
          批准绑定合同风险事实及其全部依赖（总价、责任定义、排除项、引用、单位币种），不同岗位的批准互不挪用。
        </div>
        {!isAdmin && <div className="private-banner" style={{ marginTop: 12 }}>
          当前身份 <b>{account?.display_name}（{ROLE_LABEL[account?.role || ''] || account?.role}）</b> 仅可查看立场；
          调整阈值、岗位权限与代理授权请使用 <code className="mono">admin / demo1234</code>（周正纲 · 制度管理员）登录。
        </div>}
      </div>

      <div className="grid grid-3" style={{ marginTop: 16 }}>
        {RISK_ORDER.map((rk) => {
          const p = positionByRisk.get(rk)!
          const e = edit[rk] || {}
          return (
            <div key={rk} className="card card-pad policy-position-card">
              <div className="note-head">
                <b style={{ fontSize: 15 }}>{p.title}</b>
                <Badge tone="red">红线 {p.limit_text.replace(/^≤\s*/, '')}</Badge>
              </div>
              <div className="kv-grid" style={{ margin: '10px 0' }}>
                <dt>审批岗位</dt><dd>{p.position_name} · {p.owner_name}</dd>
                <dt>岗位权限上限</dt><dd>{p.ceiling_text}</dd>
                <dt>内部口径</dt><dd className="policy-internal-note">{p.internal_note}</dd>
              </div>
              {isAdmin ? (
                <div className="grid gap-8">
                  <Field label="立场阈值（归一值：比例 0.30 / 倍数 1 / 月数 12）">
                    <input type="number" step="0.01" value={e.policy_limit ?? ''}
                      onChange={(ev) => setEdit((m) => ({ ...m, [rk]: { ...m[rk], policy_limit: ev.target.value } }))} />
                  </Field>
                  <Field label="该岗位最高让步权限（内部）">
                    <input type="number" step="0.01" value={e.authority_ceiling ?? ''}
                      onChange={(ev) => setEdit((m) => ({ ...m, [rk]: { ...m[rk], authority_ceiling: ev.target.value } }))} />
                  </Field>
                  <Field label="内部口径 / 最高让步说明（仅内部，绝不外发）">
                    <textarea rows={2} value={e.internal_note ?? ''}
                      onChange={(ev) => setEdit((m) => ({ ...m, [rk]: { ...m[rk], internal_note: ev.target.value } }))} />
                  </Field>
                  <Button size="sm" variant="primary" disabled={busy === `policy-${rk}`}
                    onClick={() => savePosition(rk)}>{busy === `policy-${rk}` ? '保存中…' : '保存立场/权限（写审计）'}</Button>
                </div>
              ) : (
                <div className="muted" style={{ fontSize: 12 }}>阈值与内部口径由管理员维护；本岗位负责人在偏离工作区按此范围审批。</div>
              )}
            </div>
          )
        })}
      </div>

      <div className="grid" style={{ gridTemplateColumns: 'minmax(0,1fr) 380px', alignItems: 'start', marginTop: 16 }}>
        <div className="card card-pad">
          <div className="card-title">岗位代理授权（代理必须有明确适用范围：风险项 + 上限 + 币种 + 有效期）</div>
          {data.delegations.length === 0 && <div className="empty"><div className="empty-text">暂无代理授权</div>
            <div className="empty-hint">可在右侧为财务总监岗创建副总监代理；偏离情景自检也会自动创建一条。</div></div>}
          <div className="dev-table-wrap">
            <table className="dev-table">
              <thead><tr><th>岗位</th><th>代理执行人</th><th>适用风险</th><th>上限/币种</th><th>有效期</th><th>原因</th><th>状态</th><th></th></tr></thead>
              <tbody>
                {data.delegations.map((d: any) => (
                  <tr key={d.id} className={d.status === 'revoked' ? 'row-revoked' : ''}>
                    <td>{d.position_id}</td>
                    <td>{d.delegate_name}<div className="muted" style={{ fontSize: 11 }}>{d.delegate_account_id}</div></td>
                    <td>{d.risk_keys.map((k: string) => <Badge key={k} tone="blue">{k}</Badge>)}</td>
                    <td>{d.max_bound} · {d.currency_scope}</td>
                    <td className="mono" style={{ fontSize: 11.5 }}>{d.valid_from}<br />~ {d.valid_to}</td>
                    <td style={{ maxWidth: 220 }}><span className="muted" style={{ fontSize: 12 }}>{d.reason}</span></td>
                    <td><Badge tone={d.status === 'active' ? 'green' : 'gray'}>{d.status === 'active' ? '有效' : '已撤销'}</Badge></td>
                    <td>{d.status === 'active' && isAdmin && (
                      <Button size="sm" variant="danger" disabled={busy === `delg-${d.id}`}
                        onClick={() => revokeDelegation(d.id)}>撤销</Button>)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="muted" style={{ fontSize: 12, marginTop: 8 }}>
            审批时服务端实时校验：本人申请本人不可批；代理仅能在授权风险、上限、币种与有效期内批准；越权返回 403。
          </div>
        </div>

        <div className="card card-pad">
          <div className="card-title">新建岗位代理（管理员）</div>
          {!isAdmin ? <div className="muted" style={{ fontSize: 13 }}>仅管理员可创建代理授权。</div> : (
            <div className="grid gap-8">
              <Field label="授权岗位">
                <select value={delgForm.position_id} onChange={(e) => {
                  const pid = e.target.value
                  setDelgForm((f: any) => ({ ...f, position_id: pid, risk_keys: positionRiskKeys(pid) }))
                }}>
                  {data.positions.map((p: any) => <option key={p.position_id} value={p.position_id}>{p.position_name}（{p.position_id}）</option>)}
                </select>
              </Field>
              <Field label="代理执行人账号">
                <select value={delgForm.delegate_account_id} onChange={(e) => setDelgForm((f: any) => ({ ...f, delegate_account_id: e.target.value }))}>
                  {data.accounts.filter((x: any) => x.role !== 'counterparty').map((x: any) =>
                    <option key={x.id} value={x.id}>{x.display_name}（{ROLE_LABEL[x.role] || x.role} · {x.username}）</option>)}
                </select>
              </Field>
              <Field label="适用风险（可多选，仅限该岗位对应风险）">
                <div className="checkbox-row">
                  {positionRiskKeys(delgForm.position_id).map((rk) => (
                    <label key={rk} className="checkbox-label">
                      <input type="checkbox" checked={delgForm.risk_keys.includes(rk)}
                        onChange={(e) => setDelgForm((f: any) => ({
                          ...f, risk_keys: e.target.checked ? [...f.risk_keys, rk] : f.risk_keys.filter((k: string) => k !== rk) }))} />
                      {positionByRisk.get(rk)?.title || rk}
                    </label>
                  ))}
                </div>
              </Field>
              <div className="grid grid-2 gap-8">
                <Field label="批准上限（归一值）">
                  <input type="number" step="0.01" value={delgForm.max_bound}
                    onChange={(e) => setDelgForm((f: any) => ({ ...f, max_bound: Number(e.target.value) }))} />
                </Field>
                <Field label="币种范围">
                  <select value={delgForm.currency_scope} onChange={(e) => setDelgForm((f: any) => ({ ...f, currency_scope: e.target.value }))}>
                    {CURRENCIES.map((c) => <option key={c} value={c}>{c}</option>)}
                  </select>
                </Field>
              </div>
              <Field label="有效期（天，1–365）">
                <input type="number" min={1} max={365} value={delgForm.valid_days}
                  onChange={(e) => setDelgForm((f: any) => ({ ...f, valid_days: Number(e.target.value) }))} />
              </Field>
              <Field label="授权内部原因（仅内部可见）">
                <textarea rows={3} value={delgForm.reason} onChange={(e) => setDelgForm((f: any) => ({ ...f, reason: e.target.value }))}
                  placeholder="例如：CFO 出差期间授权副总监审批预付款偏离，限人民币 60%" />
              </Field>
              <Button variant="primary" disabled={busy === 'delegation'} onClick={createDelegation}>
                {busy === 'delegation' ? '创建中…' : '创建代理授权'}
              </Button>
            </div>
          )}
        </div>
      </div>

      <div className="card card-pad mt-16">
        <div className="card-title">立场变更 / 代理审计（最近 30 条）</div>
        {data.audits.length === 0 ? <div className="muted" style={{ fontSize: 12.5 }}>暂无审计记录。</div> : (
          <div className="dev-table-wrap">
            <table className="dev-table">
              <thead><tr><th>时间</th><th>类型</th><th>操作人</th><th>明细</th></tr></thead>
              <tbody>
                {data.audits.map((a: any) => (
                  <tr key={a.id}>
                    <td className="mono" style={{ fontSize: 11.5 }}>{fmtTime(a.created_at)}</td>
                    <td><Badge tone="purple">{a.kind}</Badge></td>
                    <td>{accountsById.get(a.actor_id)?.display_name || a.actor_id}</td>
                    <td><code className="mono" style={{ fontSize: 11.5 }}>{JSON.stringify(a.detail)}</code></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <ContractEntries />
    </div>
  )
}

function ContractEntries() {
  const nav = useNavigate()
  const [list, setList] = useState<any[] | null>(null)
  useEffect(() => { api.listContracts().then((r) => setList(r.contracts)).catch(() => setList([])) }, [])
  return (
    <div className="card card-pad mt-16">
      <div className="card-title">合同偏离工作区入口（风险核对 / 申请 / 批准 / 外发检查）</div>
      {!list ? <Spinner label="加载合同…" /> : (
        <div className="contract-grid" style={{ gridTemplateColumns: 'repeat(auto-fill, minmax(320px, 1fr))' }}>
          {list.map((c) => (
            <div key={c.id} className="card contract-card" style={{ boxShadow: 'none' }}>
              <div className="cc-top">
                <div>
                  <div className="cc-code">{c.code}</div>
                  <div className="cc-title" style={{ fontSize: 14 }}>{c.title}</div>
                </div>
              </div>
              <div className="cc-actions" style={{ marginTop: 8 }}>
                <Button size="sm" variant="primary" onClick={() => nav(`/contract/${c.id}/deviation`)}>偏离管控</Button>
                <Button size="sm" variant="secondary" onClick={() => nav(`/contract/${c.id}/edit`)}>条款编辑</Button>
                <Button size="sm" variant="secondary" onClick={() => nav(`/contract/${c.id}/final`)}>定稿</Button>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

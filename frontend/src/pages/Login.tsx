import { useState } from 'react'
import { useAuth } from '../auth'
import { api } from '../api'
import { toast } from '../components/Toast'
import { Button } from '../components/ui'
import type { Account } from '../types'

const DEMO_ACCOUNTS: { username: string; password: string; name: string; role: string; org: string; color: string }[] = [
  { username: 'officer', password: 'demo1234', name: '王立业 · 采购经办', role: '起草/发起偏离申请', org: '华晟建设 · 采购部', color: '#1d4ed8' },
  { username: 'officer2', password: 'demo1234', name: '张敏 · 第二采购经办', role: '交接后换申请人', org: '华晟建设 · 采购部', color: '#2563eb' },
  { username: 'legal', password: 'demo1234', name: '李慎言 · 法务', role: '内部风险私域', org: '华晟建设 · 法务部', color: '#6d28d9' },
  { username: 'approver', password: 'demo1234', name: '赵宏图 · 业务批准人', role: '通用稿批准/定稿', org: '华晟建设 · 工程管理中心', color: '#15803d' },
  { username: 'admin', password: 'demo1234', name: '周正纲 · 制度管理员', role: '公司立场/岗位代理', org: '华晟建设 · 风控与制度管理', color: '#0f766e' },
  { username: 'cfo', password: 'demo1234', name: '钱守正 · 财务总监', role: '预付款例外审批岗', org: '华晟建设 · 财务部', color: '#b45309' },
  { username: 'cfo_deputy', password: 'demo1234', name: '孙敏 · 财务副总监', role: 'CFO 岗位代理(有限范围)', org: '华晟建设 · 财务部', color: '#ca8a04' },
  { username: 'liability_head', password: 'demo1234', name: '沈明法 · 法务总监', role: '责任上限例外审批岗', org: '华晟建设 · 法务部', color: '#be185d' },
  { username: 'quality_head', password: 'demo1234', name: '石坚 · 质量/工程总监', role: '保修期限例外审批岗', org: '华晟建设 · 工程管理中心', color: '#0e7490' },
  { username: 'counterparty', password: 'demo1234', name: '陈慕白 · 对方模拟', role: '收件/回稿/接受/拒绝', org: '宏基建设集团（本地模拟端）', color: '#b45309' },
]

export default function Login() {
  const { login } = useAuth()
  const [username, setUsername] = useState('officer')
  const [password, setPassword] = useState('demo1234')
  const [busy, setBusy] = useState<string | null>(null)

  async function doLogin(u: string, p: string) {
    setBusy(u)
    try {
      const acc: Account = await login(u, p)
      toast(`欢迎，${acc.display_name}（${acc.role}）`, 'success')
    } catch (e: any) {
      toast(e.message || '登录失败', 'error')
    } finally {
      setBusy(null)
    }
  }

  return (
    <div className="login-wrap">
      <div className="login-card">
        <div className="login-hero">
          <div className="brand-logo" style={{ width: 46, height: 46, fontSize: 24 }}>🏗️</div>
          <h1>建设企业合同条款<br />协商平台</h1>
          <p>围绕稳定条款身份、具名变量与显式条款引用，落实「整稿 / 变更包」双规范文书交换协议。</p>
          <ul>
            <li>100 条 × 100 字规模语料，五轮每轮改两条，双路真实生成与回读核验</li>
            <li>插条不改旧身份；删定义留悬空即阻断；差异与受影响引用同屏呈现</li>
            <li>公司立场三红线（预付≤30%、责任≤1倍、保修≤12月）与分岗偏离批准、依赖绑定范围</li>
            <li>法务备注与内部最高让步仅存内部私域，外部接口与文书包绝不携带</li>
            <li>双方接受绑定同一哈希的完整可读稿；接受后发现依赖算错即停定稿开更正</li>
            <li>全部条款为虚构商业约定，不推断法律效力，不调用电子签</li>
          </ul>
          <div style={{ marginTop: 18, fontSize: 12, opacity: .8 }}>
            后端 FastAPI · SQLite 事实库 · 前端 React + TypeScript · 本地一键启动
          </div>
        </div>
        <div className="login-side">
          <h2>选择本地模拟账号进入</h2>
          <div className="sub">十个账号覆盖经办、法务、通用批准、制度管理员、三个偏离审批岗位与岗位代理、对方端；密码统一 <code className="mono">demo1234</code>；也可使用下方表单登录。</div>
          <div className="role-grid login-account-grid">
            {DEMO_ACCOUNTS.map((a) => (
              <button key={a.username} className="role-card" disabled={busy !== null}
                onClick={() => { setUsername(a.username); setPassword(a.password); void doLogin(a.username, a.password) }}>
                <div className="rc-name">
                  <span className="role-dot" style={{ background: a.color }} />
                  {a.name}
                </div>
                <div className="rc-org">{a.org}</div>
                <div style={{ marginTop: 6 }}><span className="badge badge-gray">{a.role}</span></div>
                {busy === a.username && <div className="field-hint" style={{ marginTop: 6 }}>登录中…</div>}
              </button>
            ))}
          </div>
          <form onSubmit={(e) => { e.preventDefault(); void doLogin(username, password) }}>
            <div className="field">
              <span className="field-label">用户名</span>
              <input value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" />
            </div>
            <div className="field">
              <span className="field-label">密码</span>
              <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" />
            </div>
            <Button type="submit" variant="primary" style={{ width: '100%' }} disabled={busy !== null}>
              {busy ? '登录中…' : '登录平台'}
            </Button>
          </form>
          <div className="login-foot">
            验证方式：登录后进入「演示与自检」一键运行 133 项检查（含偏离治理 69 项）；<br />
            或运行 <code className="mono">python scripts/verify_http.py</code> 做 HTTP 端到端验证。
            <div style={{ marginTop: 6 }}>
              <button className="btn-link" onClick={() => api.health().then(() => toast('后端连接正常', 'success')).catch((e) => toast(e.message, 'error'))}>
                检查后端连接
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}

import { NavLink, Navigate, Route, Routes, useNavigate, useParams } from 'react-router-dom'
import { useAuth } from './auth'
import { ROLE_LABEL } from './protocol'
import { Button } from './components/ui'
import Login from './pages/Login'
import Contracts from './pages/Contracts'
import Editor from './pages/Editor'
import ReviewPage from './pages/Review'
import Inbox from './pages/Inbox'
import ComparePage from './pages/Compare'
import FinalPage from './pages/Final'
import DemoPage from './pages/Demo'
import PolicyAdmin from './pages/PolicyAdmin'
import DeviationPage from './pages/Deviation'
import { Spinner } from './components/ui'

function TopBar() {
  const { account, logout } = useAuth()
  const nav = useNavigate()
  if (!account) return null
  const initial = account.display_name.slice(0, 1)
  return (
    <header className="topbar">
      <div className="brand" onClick={() => nav('/')} style={{ cursor: 'pointer' }}>
        <span className="brand-logo">🏗️</span>
        <span>
          建设企业合同条款协商平台
          <small>稳定条款 · 显式引用 · 双规范文书交换 · 偏离分级审批 · 本地模拟</small>
        </span>
      </div>
      <nav className="topnav">
        <NavLink to="/" end className={({ isActive }) => (isActive ? 'active' : '')}>合同工作台</NavLink>
        <NavLink to="/policy" className={({ isActive }) => (isActive ? 'active' : '')}>公司立场·偏离管控</NavLink>
        <NavLink to="/demo" className={({ isActive }) => (isActive ? 'active' : '')}>演示与自检</NavLink>
      </nav>
      <div className="account-chip">
        <span className="avatar">{initial}</span>
        <span className="acct-meta">
          <span className="acct-name">{account.display_name}</span>
          <span className="acct-role">{ROLE_LABEL[account.role] || account.role} · {account.username}</span>
        </span>
        <button className="icon-btn" title="切换测试账号 / 退出登录" onClick={() => { logout(); nav('/') }}>切换</button>
      </div>
    </header>
  )
}

function CounterNotice({ cid }: { cid?: string }) {
  const navigate = useNavigate()
  return (
    <div className="main">
      <div className="role-notice">
        <h2>对方模拟账号请使用「对方收件模拟端」</h2>
        <p className="muted">公司立场、风险事实核对、偏离申请与分岗批准均为我方内部管控数据；
          内部原因与最高让步不会出现在任何对方可见的文书或接口中。</p>
        <div style={{ marginTop: 16 }}>
          <Button onClick={() => navigate(cid ? `/contract/${cid}/inbox` : '/')}>
            {cid ? '前往对方收件模拟端' : '返回合同列表（对方收件端）'}
          </Button>
        </div>
      </div>
    </div>
  )
}

function InternalOnly({ children }: { children: React.ReactNode }) {
  const { account } = useAuth()
  const { cid } = useParams()
  if (account?.role === 'counterparty') return <CounterNotice cid={cid} />
  return <>{children}</>
}

function RequireInternal({ children }: { children: React.ReactNode }) {
  const { account } = useAuth()
  if (account?.role === 'counterparty') return <CounterNotice />
  return <>{children}</>
}

export default function App() {
  const { account, loading } = useAuth()
  if (loading) return <div className="login-wrap"><Spinner label="正在加载平台…" /></div>
  if (!account) return <Login />
  return (
    <div className="app-shell">
      <TopBar />
      <Routes>
        <Route path="/" element={<Contracts />} />
        <Route path="/policy" element={<RequireInternal><PolicyAdmin /></RequireInternal>} />
        <Route path="/demo" element={<DemoPage />} />
        <Route path="/contract/:cid/edit" element={<InternalOnly><Editor /></InternalOnly>} />
        <Route path="/contract/:cid/review" element={<InternalOnly><ReviewPage /></InternalOnly>} />
        <Route path="/contract/:cid/deviation" element={<InternalOnly><DeviationPage /></InternalOnly>} />
        <Route path="/contract/:cid/inbox" element={<Inbox />} />
        <Route path="/contract/:cid/compare" element={<ComparePage />} />
        <Route path="/contract/:cid/final" element={<FinalPage />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
      <div className="footer-note">
        本平台为课程/评测用本地模拟系统：合同条款、公司立场与审批安排均为虚构，不推断真实法律效力，不调用电子签服务；
        数据保存在本机 SQLite。
      </div>
    </div>
  )
}

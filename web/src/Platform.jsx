import { lazy, Suspense, useEffect, useLayoutEffect, useRef, useState } from 'react'

import FeatureBoundary from './components/FeatureBoundary'
import { PageVisibility } from './hooks/usePageVisible'
import NavIcon from './components/NavIcon'
import brandMark from './assets/favicon.svg?no-inline'
import { whenIdle } from './lib/idle'

// One promise per page chunk, shared by lazy() and the idle prefetch below. A failed
// load is forgotten, so a network blip during prefetch does not break the page for good.
const once = (load) => {
  let promise
  return () => (promise ??= load().catch((error) => { promise = undefined; throw error }))
}
const loadChat = once(() => import('./chat/AgentChat'))
const loadMarket = once(() => import('./market/StockDashboard'))
const loadReports = once(() => import('./Reports'))
const AgentChat = lazy(loadChat)
const Reports = lazy(loadReports)
const ChainView = lazy(() => import('./ChainView'))
const UserAdmin = lazy(() => import('./UserAdmin'))
const Monitor = lazy(() => import('./monitor/Monitor'))
const StockDashboard = lazy(loadMarket)
const QuantDashboard = lazy(() => import('./quant/QuantDashboard'))

// The daily pages stay mounted once opened: switching back keeps filters, the selected
// stock and scroll position, and an answer still streaming in the chat keeps going.
const KEEP_ALIVE = new Set(['chat', 'market', 'reports', 'quant', 'chain'])

// Navigation definition: items with adminOnly are greyed out and unclickable for non-admins

const NAV = [
  { key: 'chat', label: '智能对话' },
  { key: 'market', label: '股票行情' },
  { key: 'quant', label: '量化策略' },
  { key: 'chain', label: '行业挖掘' },
  { key: 'reports', label: '研报中心' },
  { key: 'monitor', label: '实时监控', adminOnly: true },
  { key: 'users', label: '用户管理', superOnly: true },       // rendered for super admin only
]

const SIDEBAR_PREFERENCE = 'alpha:sidebar-collapsed'

// Platform shell: sidebar nav + top bar (user info/logout) + role gating
export default function Platform({ user, onLogout }) {
  const isAdmin = user?.role === 'admin'
  const isSuper = isAdmin && user?.is_super_admin === true
  const sidebarToggle = useRef(null)
  const [narrow, setNarrow] = useState(() => window.matchMedia('(max-width: 700px)').matches)
  const [drawerOpen, setDrawerOpen] = useState(false)
  const [desktopCollapsed, setDesktopCollapsed] = useState(() => {
    try {
      const saved = localStorage.getItem(SIDEBAR_PREFERENCE)
      if (saved === 'true' || saved === 'false') return saved === 'true'
    } catch { /* Storage restrictions must not prevent navigation. */ }
    return false
  })
  const sidebarCollapsed = narrow ? !drawerOpen : desktopCollapsed
  useEffect(() => {
    const media = window.matchMedia('(max-width: 700px)')
    const resize = () => { setNarrow(media.matches); setDrawerOpen(false) }
    media.addEventListener('change', resize)
    return () => media.removeEventListener('change', resize)
  }, [])
  const [nav, setNav] = useState(() => {
    const target = NAV.find((n) => n.key === window.location.hash.slice(1))
    return target && !(target.adminOnly && !isAdmin) && !(target.superOnly && !isSuper) ? target.key : 'chat'
  })
  const [opened, setOpened] = useState(() => new Set(KEEP_ALIVE.has(nav) ? [nav] : []))
  if (KEEP_ALIVE.has(nav) && !opened.has(nav)) setOpened(new Set(opened).add(nav))
  const mainRef = useRef(null)
  const navRef = useRef(nav)
  const scrollTops = useRef(new Map())

  useEffect(() => whenIdle(() => { for (const load of [loadChat, loadMarket, loadReports]) load().catch(() => {}) }), [])

  // Each page keeps its own place in the shared scroll container.
  useLayoutEffect(() => {
    navRef.current = nav
    if (mainRef.current) mainRef.current.scrollTop = scrollTops.current.get(nav) ?? 0
  }, [nav])

  useEffect(() => {
    const onExpired = () => onLogout()
    window.addEventListener('auth:expired', onExpired)
    return () => window.removeEventListener('auth:expired', onExpired)
  }, [onLogout])

  useEffect(() => {
    const syncHash = () => {
      const hash = window.location.hash.replace('#', '')
      const target = NAV.find((n) => n.key === hash)
      // Direct hash navigation to an under-privileged target (adminOnly/superOnly) -> fall back to chat page
      if (target && !(target.adminOnly && !isAdmin) && !(target.superOnly && !isSuper)) {
        setNav(hash)
      } else if (target) setNav('chat')
    }
    syncHash()
    window.addEventListener('hashchange', syncHash)
    return () => window.removeEventListener('hashchange', syncHash)
  }, [isAdmin, isSuper])

  useEffect(() => {
    window.location.hash = nav
  }, [nav])

  useEffect(() => {
    try { localStorage.setItem(SIDEBAR_PREFERENCE, String(desktopCollapsed)) }
    catch { /* Keep the current layout usable without persistent storage. */ }
  }, [desktopCollapsed])

  function collapseSidebar() {
    if (narrow) setDrawerOpen(false)
    else setDesktopCollapsed(true)
    sidebarToggle.current?.focus()
  }

  return (
    <div className={`platform ${sidebarCollapsed ? 'sidebar-collapsed' : 'sidebar-expanded'}`}>
      {!sidebarCollapsed && <button className="sidebar-backdrop" aria-label="收起侧边栏" onClick={collapseSidebar} />}
      <aside className={`sidebar ${sidebarCollapsed ? 'is-collapsed' : ''}`} aria-label="Alpha Finance Radar 导航" onKeyDown={(e) => { if (e.key === 'Escape') collapseSidebar() }}>
        <div className="side-brand">
          <img className="logo-mark" src={brandMark} alt="" width="24" height="24" />
          <div className="brand-copy">
            <div className="brand-name">Alpha Finance Radar</div>
            <div className="brand-sub">Insight Engine</div>
          </div>
          <button ref={sidebarToggle} type="button" className="sidebar-toggle" onClick={() => narrow ? setDrawerOpen(!drawerOpen) : setDesktopCollapsed(!desktopCollapsed)} aria-label={sidebarCollapsed ? '展开侧边栏' : '收起侧边栏'} title={sidebarCollapsed ? '展开侧边栏' : '收起侧边栏'} aria-expanded={!sidebarCollapsed} aria-controls="platform-navigation">
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><rect x="3" y="4" width="18" height="16" rx="3" /><path d="M9 4v16" /><path d={sidebarCollapsed ? 'm13 9 3 3-3 3' : 'm16 9-3 3 3 3'} /></svg>
          </button>
        </div>
        <nav className="side-nav" id="platform-navigation" aria-label="主导航">
          {NAV.filter((n) => !n.superOnly || isSuper).map((n) => {
            const locked = n.adminOnly && !isAdmin
            return (
              <button
                key={n.key}
                className={nav === n.key ? 'on' : ''}
                data-section={n.key === 'monitor' ? 'admin' : undefined}
                disabled={locked}
                title={locked ? `${n.label}（仅管理员可用）` : n.label}
                aria-label={locked ? `${n.label}（仅管理员可用）` : n.label}
                aria-current={nav === n.key ? 'page' : undefined}
                onClick={() => { setNav(n.key); if (drawerOpen) collapseSidebar() }}
              >
                <span className="nav-icon" aria-hidden="true"><NavIcon name={locked ? 'lock' : n.key} /></span><span className="nav-label">{n.label}</span>
              </button>
            )
          })}
        </nav>
        <div className="side-foot">
          <div className="user-chip" title={`${user.display_name || user.username} · ${isSuper ? '超级管理员' : isAdmin ? '管理员' : '研究员'}`}>
            <span className="avatar">{(user.display_name || user.username || '?').slice(0, 1).toUpperCase()}</span>
            <div className="user-meta">
              <div className="user-name">{user.display_name || user.username}</div>
              <div className="user-role">{isSuper ? '超级管理员' : isAdmin ? '管理员' : '研究员'}</div>
            </div>
          </div>
          <button className="btn ghost logout-btn" onClick={onLogout} aria-label="退出登录" title="退出登录"><svg className="logout-icon" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M9 5H5a2 2 0 0 0-2 2v10a2 2 0 0 0 2 2h4M9 12h12m-4-4 4 4-4 4" /></svg><span className="nav-label">退出登录</span></button>
        </div>
      </aside>

      <main className="main" data-page={nav} inert={narrow && drawerOpen} ref={mainRef} onScroll={(e) => scrollTops.current.set(navRef.current, e.currentTarget.scrollTop)}>
        {[...opened].map((key) => <div key={key} className="page-host" hidden={key !== nav}>
          <FeatureBoundary><Suspense fallback={<PageLoading />}>
            {key === 'chat' && <AgentChat />}
            {key === 'market' && <StockDashboard key={user.username} user={user} />}
            {key === 'reports' && <Reports visible={nav === key} />}
            {key === 'chain' && <ChainView visible={nav === key} canEdit={isAdmin} />}
            {key === 'quant' && <PageVisibility.Provider value={nav === key}><QuantDashboard /></PageVisibility.Provider>}
          </Suspense></FeatureBoundary>
        </div>)}
        {!KEEP_ALIVE.has(nav) && <FeatureBoundary key={nav}><Suspense fallback={<PageLoading />}>
        {nav === 'monitor' && isAdmin && <Monitor />}
        {nav === 'users' && isSuper && <UserAdmin currentUserId={user.user_id} />}
        </Suspense></FeatureBoundary>}
      </main>
    </div>
  )
}

function PageLoading() {
  return <div className="loading"><div className="spinner" />正在加载页面…</div>
}

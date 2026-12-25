import { lazy, Suspense, useEffect, useLayoutEffect, useRef, useState } from 'react'

import FeatureBoundary from './components/FeatureBoundary'
import ChangePasswordDialog from './components/ChangePasswordDialog'
import { PageVisibility } from './hooks/usePageVisible'
import NavIcon from './components/NavIcon'
import brandMark from './assets/favicon.svg?no-inline'
import { parseHash } from './lib/deepLink'
import { whenIdle } from './lib/idle'
import { readReportsTheme, readReportsThemePreference, REPORTS_THEME_EVENT, REPORTS_THEME_QUERY } from './lib/reportsTheme'
import { auth } from './platformApi'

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
const UserAdmin = retryablePage(() => import('./UserAdmin'))
const Monitor = retryablePage(() => import('./monitor/Monitor'))
const StockDashboard = lazy(loadMarket)
const QuantDashboard = lazy(() => import('./quant/QuantDashboard'))

function retryStylesheet(failedUrl, retryUrl) {
  const failed = Array.from(document.querySelectorAll('link[rel="stylesheet"]')).find((link) => link.href === failedUrl)
  const link = failed?.cloneNode() ?? document.createElement('link')
  link.rel = 'stylesheet'
  link.href = retryUrl
  return new Promise((resolve, reject) => {
    link.onload = resolve
    link.onerror = () => reject(new Error(`Unable to preload CSS for ${retryUrl}`))
    if (failed) failed.replaceWith(link)
    else document.head.appendChild(link)
  })
}

function retryablePage(load) {
  let loaded
  let failedResource
  let attempt = 0
  async function loadPage() {
    if (loaded) return loaded
    try {
      // A fresh Lazy component resets React's cache. A fresh resource URL also
      // bypasses the browser's cached import failure and Vite's preload cache.
      const failedUrl = failedResource?.url && new URL(failedResource.url, window.location.href)
      if (failedUrl && failedUrl.origin === window.location.origin) {
        const retryUrl = new URL(failedUrl)
        retryUrl.searchParams.set('module-retry', String(++attempt))
        if (failedResource.kind === 'script') {
          loaded = await import(/* @vite-ignore */ retryUrl.href)
          return loaded
        }
        await retryStylesheet(failedUrl.href, retryUrl.href)
      }
      loaded = await load()
      return loaded
    } catch (error) {
      failedResource = FeatureBoundary.resourceError(error)
      throw error
    }
  }
  let Page = lazy(loadPage)
  return function RetryablePage(props) {
    const [CurrentPage, setPage] = useState(() => Page)
    function retry() {
      Page = lazy(loadPage)
      setPage(() => Page)
    }
    return <FeatureBoundary onRetry={retry}><Suspense fallback={<PageLoading />}>
      <CurrentPage {...props} />
    </Suspense></FeatureBoundary>
  }
}

// The daily pages stay mounted once opened: switching back keeps filters, the selected
// stock and scroll position, and an answer still streaming in the chat keeps going.
const KEEP_ALIVE = new Set(['chat', 'market', 'reports', 'quant', 'chain'])

// Navigation definition: items with adminOnly are greyed out and unclickable for non-admins

const NAV = [
  { key: 'chat', label: '智能对话' },
  { key: 'reports', label: '研报中心' },
  { key: 'chain', label: '行业挖掘' },
  { key: 'market', label: '股票行情' },
  { key: 'quant', label: '量化策略' },
  { key: 'monitor', label: '实时监控', adminOnly: true },
  { key: 'users', label: '用户管理', superOnly: true },       // rendered for super admin only
]

const SIDEBAR_PREFERENCE = 'alpha:sidebar-collapsed'

function allowedPage(page, isAdmin, isSuper) {
  const target = NAV.find(n => n.key === page)
  return target && (!target.adminOnly || isAdmin) && (!target.superOnly || isSuper) ? page : 'chat'
}

// Platform shell: sidebar nav + top bar (user info/logout) + role gating
export default function Platform({ user, onLogout }) {
  const isAdmin = user?.role === 'admin'
  const isSuper = isAdmin && user?.is_super_admin === true
  const sidebarToggle = useRef(null)
  const mobileToggle = useRef(null)
  const sidebarRef = useRef(null)
  const [narrow, setNarrow] = useState(() => window.matchMedia('(max-width: 700px)').matches)
  const [drawerOpen, setDrawerOpen] = useState(false)
  const [passwordOpen, setPasswordOpen] = useState(false)
  const [notice, setNotice] = useState(null)
  const noticeTimer = useRef(null)
  const storageNoticeUntil = useRef(0)
  const deferredNoticeTimer = useRef(null)
  const [offline, setOffline] = useState(() => navigator.onLine === false)
  useEffect(() => {
    const update = () => setOffline(navigator.onLine === false)
    window.addEventListener('online', update)
    window.addEventListener('offline', update)
    return () => { window.removeEventListener('online', update); window.removeEventListener('offline', update) }
  }, [])
  useEffect(() => {
    if (!auth.isPersistent()) {
      storageNoticeUntil.current = Date.now() + 4000
      showNotice('浏览器存储不可用，登录状态仅在本次页面有效。', true)
    }
    return () => clearTimeout(deferredNoticeTimer.current)
  }, [])
  const [desktopCollapsed, setDesktopCollapsed] = useState(() => {
    try {
      const saved = localStorage.getItem(SIDEBAR_PREFERENCE)
      if (saved === 'true' || saved === 'false') return saved === 'true'
    } catch { /* Storage restrictions must not prevent navigation. */ }
    return false
  })
  const sidebarCollapsed = narrow ? !drawerOpen : desktopCollapsed
  // The reports page owns this preference; the shell only applies it to the dark token block.
  const [reportsTheme, setReportsTheme] = useState(readReportsTheme)
  useEffect(() => {
    const media = window.matchMedia(REPORTS_THEME_QUERY)
    const followSystem = (event) => setReportsTheme(event.matches ? 'dark' : 'light')
    const stopFollowingSystem = () => media.removeEventListener('change', followSystem)
    const onTheme = (event) => {
      stopFollowingSystem()
      setReportsTheme(event.detail)
    }
    if (!readReportsThemePreference()) media.addEventListener('change', followSystem)
    window.addEventListener(REPORTS_THEME_EVENT, onTheme)
    return () => {
      stopFollowingSystem()
      window.removeEventListener(REPORTS_THEME_EVENT, onTheme)
    }
  }, [])
  useEffect(() => {
    const media = window.matchMedia('(max-width: 700px)')
    const resize = () => { setNarrow(media.matches); setDrawerOpen(false) }
    media.addEventListener('change', resize)
    return () => media.removeEventListener('change', resize)
  }, [])
  // Narrow screens float the drawer over the page, so Esc must work even before focus
  // moves inside the navigation.
  useEffect(() => {
    if (!narrow || !drawerOpen) return
    const onKey = (event) => {
      if (event.key !== 'Escape') return
      setDrawerOpen(false)
      mobileToggle.current?.focus()
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [narrow, drawerOpen])
  // Land keyboard focus on the current page item when the drawer opens.
  useEffect(() => {
    if (!narrow || !drawerOpen) return
    const active = sidebarRef.current?.querySelector('.side-nav button[aria-current="page"]')
    const first = sidebarRef.current?.querySelector('.side-nav button:not(:disabled)')
    const target = active || first
    target?.focus()
  }, [narrow, drawerOpen])
  useEffect(() => () => clearTimeout(noticeTimer.current), [])
  const [nav, setNav] = useState(() => allowedPage(parseHash(window.location.hash).page, isAdmin, isSuper))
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
    const onExpired = () => onLogout({ expired: true })
    window.addEventListener('auth:expired', onExpired)
    return () => window.removeEventListener('auth:expired', onExpired)
  }, [onLogout])

  useEffect(() => {
    const syncHash = () => {
      const { page } = parseHash(window.location.hash)
      const next = allowedPage(page, isAdmin, isSuper)
      // Normalize rejected links even when chat is already active.
      if (next !== page) window.history.replaceState(window.history.state, '', '#chat')
      setNav(next)
    }
    syncHash()
    window.addEventListener('hashchange', syncHash)
    return () => window.removeEventListener('hashchange', syncHash)
  }, [isAdmin, isSuper])

  useEffect(() => {
    if (parseHash(window.location.hash).page !== nav) window.location.hash = nav
  }, [nav])

  useEffect(() => {
    try { localStorage.setItem(SIDEBAR_PREFERENCE, String(desktopCollapsed)) }
    catch { /* Keep the current layout usable without persistent storage. */ }
  }, [desktopCollapsed])

  function collapseSidebar() {
    if (narrow) {
      setDrawerOpen(false)
      mobileToggle.current?.focus()
    } else {
      setDesktopCollapsed(true)
      sidebarToggle.current?.focus()
    }
  }

  function showNotice(text, priority = false) {
    if (!priority && Date.now() < storageNoticeUntil.current) {
      clearTimeout(deferredNoticeTimer.current)
      deferredNoticeTimer.current = setTimeout(() => showNotice(text), storageNoticeUntil.current - Date.now())
      return
    }
    setNotice(text)
    clearTimeout(noticeTimer.current)
    noticeTimer.current = setTimeout(() => setNotice(null), 4000)
  }

  const currentLabel = NAV.find((n) => n.key === nav)?.label ?? ''
  const offlineNotice = offline && <div className="shell-offline" role="status" aria-live="polite">网络已断开，恢复连接后会自动继续。</div>

  return (
    <div className={`platform ${sidebarCollapsed ? 'sidebar-collapsed' : 'sidebar-expanded'}`}>
      {!sidebarCollapsed && <button className="sidebar-backdrop" aria-label="收起侧边栏" onClick={collapseSidebar} />}
      <aside ref={sidebarRef} id="platform-sidebar" className={`sidebar ${sidebarCollapsed ? 'is-collapsed' : ''}`} aria-label="Alpha Radar 导航" onKeyDown={(e) => { if (e.key === 'Escape') collapseSidebar() }}>
        <div className="side-brand">
          <img className="logo-mark" src={brandMark} alt="" width="24" height="24" />
          <div className="brand-copy">
            <div className="brand-name">Alpha Radar</div>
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
                onClick={() => { window.location.hash = n.key; setNav(n.key); if (drawerOpen) collapseSidebar() }}
              >
                <span className="nav-icon" aria-hidden="true"><NavIcon name={locked ? 'lock' : n.key} /></span><span className="nav-label">{n.label}</span>
              </button>
            )
          })}
        </nav>
        {(!narrow || drawerOpen) && offlineNotice}
        <div className="side-foot">
          <div className="user-chip" title={`${user.display_name || user.username} · ${isSuper ? '超级管理员' : isAdmin ? '管理员' : '研究员'}`}>
            <span className="avatar">{(user.display_name || user.username || '?').slice(0, 1).toUpperCase()}</span>
            <div className="user-meta">
              <div className="user-name">{user.display_name || user.username}</div>
              <div className="user-role">{isSuper ? '超级管理员' : isAdmin ? '管理员' : '研究员'}</div>
            </div>
          </div>
          <button type="button" className="btn ghost logout-btn" onClick={() => setPasswordOpen(true)} aria-label="修改密码" title="修改密码"><svg className="logout-icon" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><circle cx="8" cy="15" r="4" /><path d="m10.8 12.2 8.7-8.7M16.5 6.5l3 3M13.8 9.2l2.5 2.5" /></svg><span className="nav-label">修改密码</span></button>
          <button className="btn ghost logout-btn" onClick={() => onLogout()} aria-label="退出登录" title="退出登录"><svg className="logout-icon" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M9 5H5a2 2 0 0 0-2 2v10a2 2 0 0 0 2 2h4M9 12h12m-4-4 4 4-4 4" /></svg><span className="nav-label">退出登录</span></button>
        </div>
      </aside>

      {narrow && (
        <header className="mobile-bar">
          <button ref={mobileToggle} type="button" className="mobile-menu-btn" onClick={() => setDrawerOpen((open) => !open)} aria-label={drawerOpen ? '关闭导航' : '打开导航'} aria-controls="platform-navigation" aria-expanded={drawerOpen}>
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" aria-hidden="true"><path d="M4 7h16M4 12h16M4 17h16" /></svg>
          </button>
          <span className="mobile-title">{currentLabel}</span>
          {!drawerOpen && offlineNotice}
        </header>
      )}

      <main className="main" data-page={nav} data-reports-theme={reportsTheme} inert={narrow && drawerOpen} ref={mainRef} onScroll={(e) => scrollTops.current.set(navRef.current, e.currentTarget.scrollTop)}>
        {[...opened].map((key) => <div key={key} className="page-host" hidden={key !== nav}>
          <FeatureBoundary><Suspense fallback={<PageLoading />}>
            {key === 'chat' && <AgentChat user={user} />}
            {key === 'market' && <StockDashboard key={user.username} user={user} />}
            {key === 'reports' && <Reports visible={nav === key} theme={reportsTheme} />}
            {key === 'chain' && <ChainView visible={nav === key} canEdit={isAdmin} user={user} />}
            {key === 'quant' && <PageVisibility.Provider value={nav === key}><QuantDashboard /></PageVisibility.Provider>}
          </Suspense></FeatureBoundary>
        </div>)}
        {nav === 'monitor' && isAdmin && <Monitor />}
        {nav === 'users' && isSuper && <UserAdmin currentUserId={user.user_id} navigation={NAV} />}
      </main>

      <ChangePasswordDialog open={passwordOpen} onClose={() => setPasswordOpen(false)} onChanged={() => { setPasswordOpen(false); showNotice('密码修改成功，下次登录请使用新密码') }} />
      <div className="shell-notice" role="status" aria-live="polite">{notice}</div>
    </div>
  )
}

function PageLoading() {
  return <div className="loading"><div className="spinner" />正在加载页面…</div>
}

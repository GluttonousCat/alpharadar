import Login from './Login.jsx'
import { lazy, Suspense, useCallback } from 'react'
import useSession from './hooks/useSession'
import FeatureBoundary from './components/FeatureBoundary'

const Platform = lazy(() => import('./Platform.jsx'))
import { auth } from './platformApi'

// Root component: with a logged-in session -> platform; without -> login page
export default function Root() {
  const { user, checked, expired, login, setUser, setExpired } = useSession()

  // An expired token is not a manual logout: the login page has to explain why the user is back there.
  const logout = useCallback((options) => {
    auth.clear()
    setExpired(Boolean(options?.expired))
    setUser(null)
  }, [setUser, setExpired])

  if (!checked) {
    return <div className="login-page"><div className="loading"><div className="spinner" />检查登录态…</div></div>
  }

  if (!user) return <Login onLogin={login} expired={expired} />
  return <FeatureBoundary><Suspense fallback={<div className="loading"><div className="spinner" />正在加载工作台…</div>}><Platform user={user} onLogout={logout} /></Suspense></FeatureBoundary>
}

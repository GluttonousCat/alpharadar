import { useEffect, useState } from 'react'
import { platformApi } from './platformApi'
import './styles/users.css'

// User management (admin only): account list + role toggle (grant/revoke admin)
export default function UserAdmin({ currentUserId }) {
  const [items, setItems] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [actionError, setActionError] = useState(null)
  const [busyId, setBusyId] = useState(null)

  const load = async () => {
    setLoading(true)
    setError(null)
    setActionError(null)
    try {
      const res = await platformApi.listUsers()
      setItems(res.items || [])
    } catch (e) {
      setError(e.message)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => { load() }, [])

  async function toggleRole(u) {
    const next = u.role === 'admin' ? 'user' : 'admin'
    if (!window.confirm(`确认将 ${u.username} ${next === 'admin' ? '提升为' : '降级为'}${next === 'admin' ? '管理员' : '普通用户'}？`)) return
    setActionError(null)
    setBusyId(u.user_id)
    try {
      await platformApi.setUserRole(u.user_id, next)
      await load()
    } catch (e) {
      setActionError({ id: u.user_id, message: e.message })
    } finally {
      setBusyId(null)
    }
  }

  return (
    <div className="page page-frame">
      <div className="page-head">
        <div>
          <h1>用户管理</h1>
          <p>账号列表与角色管理 · 仅超级管理员可见</p>
        </div>
        <div className="page-actions">
          <button className="btn ghost" onClick={load} disabled={loading || busyId !== null}>刷新</button>
        </div>
      </div>

      <div className="table-wrap">
        {loading ? (
          <div className="loading"><div className="spinner" />加载中…</div>
        ) : error ? (
          <div className="error" role="alert">{error}</div>
        ) : (
          <table className="grid user-grid" aria-label="用户账号与角色">
            <thead>
              <tr>
                <th>ID</th><th>用户名</th><th>角色</th><th>状态</th>
                <th>最后登录</th><th>注册时间</th><th>操作</th>
              </tr>
            </thead>
            <tbody>
              {items.map((u) => (
                <tr key={u.user_id}>
                  <td className="dim">#{u.user_id}</td>
                  <td className="sym">{u.username}</td>
                  <td>
                    <span className={`badge${u.role === 'admin' ? ' accent' : ''}`}>
                      {currentUserId === u.user_id ? '超级管理员' : u.role === 'admin' ? '管理员' : '用户'}
                    </span>
                  </td>
                  <td className="dim">{u.is_active ? '正常' : '停用'}</td>
                  <td className="dim" data-label="最后登录">{u.last_login_at || '—'}</td>
                  <td className="dim" data-label="注册时间">{u.created_at || '—'}</td>
                  <td>
                    {currentUserId === u.user_id ? <span className="current-user">当前账号</span> : <button
                      className="btn ghost sm"
                      disabled={busyId !== null}
                      onClick={() => toggleRole(u)}
                    >
                      {busyId === u.user_id ? '处理中…'
                        : u.role === 'admin' ? '降为用户' : '设为管理员'}
                    </button>}
                    {actionError?.id === u.user_id && <div role="alert" className="role-error">{actionError.message}</div>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  )
}

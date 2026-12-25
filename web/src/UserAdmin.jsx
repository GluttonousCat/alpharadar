import { useEffect, useRef, useState } from 'react'
import TableCopy from './components/TableCopy'
import { platformApi } from './platformApi'
import useConfirm from './components/useConfirm'
import './styles/users.css'

// User management (admin only): account list + role toggle (grant/revoke admin)
export default function UserAdmin({ currentUserId }) {
  const tableRef = useRef(null)
  const [items, setItems] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [actionError, setActionError] = useState(null)
  const [busyId, setBusyId] = useState(null)
  const [confirm, confirmDialog] = useConfirm()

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
    const label = next === 'admin' ? '管理员' : '普通用户'
    const ok = await confirm({
      title: '变更角色',
      message: `确认将 ${u.username} ${next === 'admin' ? '提升为' : '降级为'}${label}？`,
      confirmLabel: next === 'admin' ? '设为管理员' : '降为普通用户',
      danger: next === 'user',
    })
    if (!ok) return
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
        <div className="page-head-copy">
          <h1 id="users-heading" className="page-title">用户管理</h1>
          <p>账号列表与角色管理 · 仅超级管理员可见</p>
        </div>
        <div className="page-actions">
          <button className="btn ghost" onClick={load} disabled={loading || busyId !== null}>刷新</button>
        </div>
      </div>

      {!loading && !error && items.length > 0 && <TableCopy tableRef={tableRef} />}
      <div className="table-wrap data-table-scroll" tabIndex={0} role="region" aria-labelledby="users-heading">
        {loading ? (
          <div className="loading"><div className="spinner" />加载中…</div>
        ) : error ? (
          <div className="error" role="alert">{error}</div>
        ) : (
          <table ref={tableRef} className="grid data-table user-grid" aria-label="用户账号与角色">
            <thead>
              <tr>
                <th scope="col">ID</th><th scope="col">用户名</th><th scope="col">角色</th><th scope="col">状态</th>
                <th scope="col">最后登录</th><th scope="col">注册时间</th><th scope="col">操作</th>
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
      {confirmDialog}
    </div>
  )
}

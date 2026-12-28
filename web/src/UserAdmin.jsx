import { useEffect, useRef, useState } from 'react'
import TableCopy from './components/TableCopy'
import { platformApi } from './platformApi'
import useConfirm from './components/useConfirm'
import './styles/users.css'

const ROLE_LABEL = { admin: '管理员', user: '普通用户' }
const HEADERS = ['ID', '用户名', '角色', '状态', '最后登录', '注册时间', '操作']
const COPY_OPTIONS = [
  { label: '仅用户名与角色', columns: [1, 2] },
  { label: '全部字段（不含操作列）', columns: [0, 1, 2, 3, 4, 5] },
]

// User management (admin only): account list + role toggle (grant/revoke admin)
export default function UserAdmin({ currentUserId, navigation }) {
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
    const adminPages = navigation.filter((page) => page.adminOnly && !page.superOnly).map((page) => page.label).join('、')
    const superPages = navigation.filter((page) => page.superOnly).map((page) => page.label).join('、')
    const capability = next === 'admin' ? `可进入${adminPages}` : `将失去${adminPages}入口`
    const ok = await confirm({
      title: '变更角色',
      message: <>
        {u.username}：{ROLE_LABEL[u.role]} → {ROLE_LABEL[next]}<br />
        {!u.is_active && '账号当前停用，恢复使用后'}{capability}<br />
        立即生效；{superPages}仍仅超级管理员可见
      </>,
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
    <div className="page page-frame users-page">
      <div className="page-head">
        <div className="page-head-copy">
          <h1 id="users-heading" className="page-title">用户管理</h1>
          <p>仅超级管理员可见</p>
        </div>
        <div className="page-actions">
          <button className="btn ghost" onClick={load} disabled={loading || busyId !== null}>刷新</button>
        </div>
        {!loading && !error && items.length > 0 && <TableCopy tableRef={tableRef} scope={{ rowCount: items.length, headers: HEADERS, options: COPY_OPTIONS }} />}
      </div>
      <div className="table-wrap data-table-scroll" tabIndex={0} role="region" aria-labelledby="users-heading">
        {loading ? (
          <div className="loading"><div className="spinner" />加载中…</div>
        ) : error ? (
          <div className="error" role="alert">{error}</div>
        ) : (
          <table ref={tableRef} className="grid data-table user-grid" aria-label="用户账号与角色">
            <thead>
              <tr>
                {HEADERS.map((header) => <th key={header} scope="col">{header}</th>)}
              </tr>
            </thead>
            <tbody>
              {items.map((u) => (
                <tr key={u.user_id}>
                  <td className="dim">#{u.user_id}</td>
                  <td className="sym">{u.username}</td>
                  <td>
                    <span className={u.role === 'admin' ? 'admin-role' : undefined}>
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

import { useEffect, useRef, useState } from 'react'
import useDialog from './useDialog'
import { platformApi, auth } from '../platformApi'

// Self-service password change: a native modal like every other dialog on the platform,
// validated here first so the user gets Chinese messages before a round trip.
export default function ChangePasswordDialog({ open, onClose, onChanged }) {
  const [oldPassword, setOldPassword] = useState('')
  const [newPassword, setNewPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)
  const oldRef = useRef(null)
  const ref = useDialog(open, () => { if (!busy) onClose() })

  useEffect(() => {
    if (!open) return
    setOldPassword('')
    setNewPassword('')
    setConfirmPassword('')
    setError(null)
    setBusy(false)
    oldRef.current?.focus()
  }, [open])

  function validate() {
    if (!oldPassword) return '请输入原密码'
    if (!newPassword) return '请输入新密码'
    if (newPassword.length < 8) return '新密码至少 8 位'
    if (newPassword.length > 128) return '新密码不能超过 128 位'
    if (confirmPassword !== newPassword) return '两次输入的新密码不一致'
    return null
  }

  async function submit(event) {
    event.preventDefault()
    setError(null)
    const invalid = validate()
    if (invalid) {
      setError(invalid)
      return
    }
    setBusy(true)
    try {
      const res = await platformApi.changePassword(oldPassword, newPassword)
      // The backend currently keeps the session token; if it ever rotates it, save it.
      if (res?.token && res?.user) auth.save(res.token, res.user)
      onChanged?.()
    } catch (err) {
      setError(err.message || '修改密码失败，请稍后重试')
    } finally {
      setBusy(false)
    }
  }

  return (
    <dialog className="modal change-password-dialog" ref={ref} aria-labelledby="change-password-title">
      <div className="modal-head">
        <h2 id="change-password-title">修改密码</h2>
        <button type="button" className="modal-close" onClick={() => { if (!busy) onClose() }} disabled={busy} aria-label="关闭">×</button>
      </div>
      <form className="login-form change-password-form" onSubmit={submit}>
        <label>
          <span>原密码</span>
          <input
            ref={oldRef}
            type="password"
            value={oldPassword}
            onChange={(e) => setOldPassword(e.target.value)}
            placeholder="请输入原密码"
            autoComplete="current-password"
          />
        </label>
        <label>
          <span>新密码 <em className="field-hint">至少 8 位</em></span>
          <input
            type="password"
            value={newPassword}
            onChange={(e) => setNewPassword(e.target.value)}
            placeholder="请输入新密码"
            autoComplete="new-password"
          />
        </label>
        <label>
          <span>确认新密码</span>
          <input
            type="password"
            value={confirmPassword}
            onChange={(e) => setConfirmPassword(e.target.value)}
            placeholder="请再次输入新密码"
            autoComplete="new-password"
          />
        </label>
        {error && <div className="login-msg error" role="alert">{error}</div>}
        <div className="page-actions change-password-actions">
          <button type="button" className="btn ghost" onClick={onClose} disabled={busy}>取消</button>
          <button type="submit" className="btn" disabled={busy}>{busy ? '提交中…' : '确认修改'}</button>
        </div>
      </form>
    </dialog>
  )
}

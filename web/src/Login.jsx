import { useRef, useState } from 'react'
import { flushSync } from 'react-dom'
import { mergeFieldError, validateLoginForm } from './loginRules.js'
import { platformApi, auth } from './platformApi'
import NavIcon from './components/NavIcon'
import { draftRecovery } from './lib/storage'
import brandMark from './assets/favicon.svg?no-inline'

export default function Login({ onLogin, expired = false }) {
  const [mode, setMode] = useState('login')
  const [fields, setFields] = useState({ username: '', inviteCode: '', password: '' })
  const { username, inviteCode, password } = fields
  const [errors, setErrors] = useState({})
  const usernameRef = useRef(null)
  const inviteRef = useRef(null)
  const passwordRef = useRef(null)
  const [showPwd, setShowPwd] = useState(false)
  const [msg, setMsg] = useState(() => expired ? { type: 'info', text: draftRecovery.persisted
    ? '登录已过期，请重新登录。未发送的草稿和对话记录仍保存在本机浏览器，重新登录后可以看到。'
    : '登录已过期，请重新登录。浏览器存储不可用，未发送的草稿仅在本次页面内保留，请使用同一账户重新登录。' } : null)
  const [busy, setBusy] = useState(false)

  function switchMode(nextMode) {
    setMode(nextMode)
    setErrors({})
    setMsg(null)
  }

  function changeField(field, value) {
    const next = { ...fields, [field]: value }
    setFields(next)
    const error = validateLoginForm({ mode, ...next }).errors[field]
    setErrors((previous) => mergeFieldError(previous, field, error))
  }

  async function submit(e) {
    e.preventDefault()
    setMsg(null)
    const { errors: nextErrors, first } = validateLoginForm({ mode, ...fields })
    if (first) {
      // Mount the description before moving focus so it can be read with the input.
      flushSync(() => setErrors(nextErrors))
      const refs = { username: usernameRef, inviteCode: inviteRef, password: passwordRef }
      refs[first].current.focus()
      return
    }
    setErrors({})
    setBusy(true)
    try {
      if (mode === 'login') {
        const res = await platformApi.login(username.trim(), password)
        auth.save(res.token, res.user)
        onLogin(res.user)
      } else {
        await platformApi.register(username.trim(), password, inviteCode.trim())
        // Log in immediately after successful registration
        const res = await platformApi.login(username.trim(), password)
        auth.save(res.token, res.user)
        onLogin(res.user)
      }
    } catch (err) {
      setMsg({ type: 'error', text: err.message })
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="login-page">
      <div className="login-card">
        <div className="login-brand">
          <img className="logo-mark" src={brandMark} alt="" width="44" height="44" />
          <h1>Alpha Finance Radar</h1>
        </div>

        <div className="seg login-seg">
          <button disabled={busy} aria-pressed={mode === 'login'} className={mode === 'login' ? 'on' : ''} onClick={() => switchMode('login')}>登录</button>
          <button disabled={busy} aria-pressed={mode === 'register'} className={mode === 'register' ? 'on' : ''} onClick={() => switchMode('register')}>注册</button>
        </div>

        <form onSubmit={submit} className="login-form">
          <label>
            <span>用户名{mode === 'register' && <em className="field-hint">至少 6 位，限英文、数字和下划线</em>}</span>
            <input
              id="login-username"
              ref={usernameRef}
              aria-invalid={Boolean(errors.username)}
              aria-describedby={errors.username ? 'login-username-error' : undefined}
              value={username}
              onChange={(e) => changeField('username', e.target.value)}
              placeholder="请输入用户名"
              autoComplete="username"
              autoFocus
            />
            {errors.username && <p id="login-username-error" className="field-error" role="alert">{errors.username}</p>}
          </label>
          {mode === 'register' && (
            <div className="login-field">
              <div><label htmlFor="login-invite">注册码</label><em id="login-invite-help" className="field-hint">向团队管理员索取</em></div>
              <input
                id="login-invite"
                ref={inviteRef}
                aria-invalid={Boolean(errors.inviteCode)}
                aria-describedby={errors.inviteCode ? 'login-invite-help login-invite-error' : 'login-invite-help'}
                value={inviteCode}
                onChange={(e) => changeField('inviteCode', e.target.value)}
                placeholder="请输入注册码"
                autoComplete="off"
              />
              {errors.inviteCode && <p id="login-invite-error" className="field-error" role="alert">{errors.inviteCode}</p>}
            </div>
          )}
          <div className="login-field">
            <label htmlFor="login-password">
              密码
              {mode === 'register' && <em className="field-hint">至少 8 位</em>}
            </label>
            <div className="pwd-wrap">
              <input id="login-password"
                ref={passwordRef}
                aria-invalid={Boolean(errors.password)}
                aria-describedby={errors.password ? 'login-password-error' : undefined}
                type={showPwd ? 'text' : 'password'}
                value={password}
                onChange={(e) => changeField('password', e.target.value)}
                placeholder="请输入密码"
                autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
                className="pwd-input"
              />
              <button type="button" className="pwd-toggle" aria-label={showPwd ? '隐藏密码' : '显示密码'}
                onClick={() => setShowPwd((v) => !v)}>
                <NavIcon name={showPwd ? 'eyeOff' : 'eye'} />
              </button>
            </div>
            {errors.password && <p id="login-password-error" className="field-error" role="alert">{errors.password}</p>}
          </div>

          {msg && <div role={msg.type === 'error' ? 'alert' : 'status'} className={`login-msg ${msg.type}`}>{msg.text}</div>}

          <button className="btn login-btn" type="submit" disabled={busy}>
            {mode === 'login' ? (busy ? '正在登录…' : '登录') : (busy ? '正在注册并登录…' : '注册并登录')}
          </button>
          {mode === 'login' && <p className="login-recovery">忘记密码？请联系团队管理员。</p>}
        </form>
      </div>
    </div>
  )
}

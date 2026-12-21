export const USERNAME_RE = /^[A-Za-z0-9_]{6,}$/

export function validateLoginForm({ mode, username, password, inviteCode }) {
  const errors = {}
  const name = username.trim()
  if (!name) errors.username = '请输入用户名'
  else if (!USERNAME_RE.test(name)) errors.username = '用户名至少 6 位，只能使用英文字母、数字或下划线'

  if (mode === 'register' && !inviteCode.trim()) errors.inviteCode = '请输入注册码'

  if (!password) errors.password = '请输入密码'
  else if (mode === 'register' && password.length < 8) errors.password = '密码至少 8 位'

  // Insert errors in the same order as the inputs.
  return { errors, first: Object.keys(errors)[0] ?? null }
}

export function mergeFieldError(previous, field, error) {
  if (!Object.hasOwn(previous, field) || previous[field] === error) return previous
  const updated = { ...previous }
  if (error) updated[field] = error
  else delete updated[field]
  return updated
}

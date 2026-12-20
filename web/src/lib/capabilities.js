import { createElement, Fragment, useEffect, useState } from 'react'

export const TREND_SCREEN_HINT = '当前账号未开放趋势筛选（仅超级管理员）。'

export function trendScreenAccess(user) {
  if (user == null) return 'unknown'
  return user.is_super_admin === true ? 'allowed' : 'locked'
}

// Stable props for memoized chat results. Only the dashboard decides access.
const jump = Object.freeze({ mode: 'jump', hint: '' })
const explain = Object.freeze({ mode: 'explain', hint: TREND_SCREEN_HINT })

export function marketJumpPlan(user) {
  return trendScreenAccess(user) === 'locked' ? explain : jump
}

export function TrendScreenNote({ className, hint }) {
  return createElement('div', {
    className, role: 'status', style: { fontSize: 13, color: 'var(--text-2)', marginBlock: 8 },
  }, hint, '可复制代码，或在研报中心查看该公司资料。')
}

export function CopyStockCode({ name, code }) {
  const [status, setStatus] = useState(null)
  useEffect(() => {
    if (!status?.copied) return
    const timer = setTimeout(() => setStatus(null), 2500)
    return () => clearTimeout(timer)
  }, [status])

  async function copy() {
    try {
      await navigator.clipboard.writeText(name ? `${name} ${code}` : code)
      setStatus({ copied: true })
    } catch {
      setStatus({ copied: false })
    }
  }

  return createElement(Fragment, null,
    createElement('button', { type: 'button', className: 'btn ghost sm', onClick: copy, 'aria-live': 'polite' },
      status?.copied ? '已复制' : '复制代码'),
    status?.copied === false && createElement('span', {
      role: 'alert', style: { color: 'var(--danger)', whiteSpace: 'normal', overflowWrap: 'anywhere' },
    }, `复制失败，请手动复制：${code}`))
}

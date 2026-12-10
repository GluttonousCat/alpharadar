const accountKey = (user) => `alpha:quant:v2:account:${user?.username || user?.id || 'local'}`

export function accountPreference(user) {
  try { return localStorage.getItem(accountKey(user)) === 'all' ? 'all' : 'main' }
  catch { return 'main' }
}

export function rememberAccount(user, run) {
  const mode = researchAccount(run)
  if (!mode || run.diagnostics.superseded) return
  try { localStorage.setItem(accountKey(user), mode) }
  catch { /* The selected report still works when storage is unavailable. */ }
}

export function researchAccount(run) {
  if (run?.strategy_id !== 'dual_volume_elastic' || run.strategy_version !== 'v2.0'
    || run.execution_version !== 'elastic-2-0' || run.universe_mode !== 'combined') return null
  const mode = run.diagnostics?.access_mode
  return mode === 'main' || mode === 'all' ? mode : null
}

export function accountPair(items, current) {
  const mode = researchAccount(current)
  if (!mode || current.diagnostics.superseded) return null
  const other = mode === 'main' ? 'all' : 'main'
  const peer = current.suite_id && items.find((r) => r.suite_id === current.suite_id
    && researchAccount(r) === other && !r.diagnostics.superseded)
  return { [mode]: current, [other]: peer }
}

// Rejected experiments remain manually reviewable, but cannot become defaults.
export function preferredRun(items, activeVersion, account = 'main') {
  const allowed = items.filter((r) => !r.diagnostics?.superseded && r.diagnostics?.eligible_for_default !== false && r.diagnostics?.research_status !== 'rejected')
  const combined = allowed.filter((r) => r.universe_mode === 'combined')
  const main = combined.find((r) => researchAccount(r) === 'main')
  const preferred = account === 'all' && (main ? accountPair(combined, main).all : combined.find((r) => researchAccount(r) === 'all'))
  return preferred || main
    || combined.find((r) => r.strategy_id === 'dual_volume_release' && r.strategy_version === activeVersion)
    || combined.find((r) => r.strategy_id === 'dual_volume_release')
    || allowed.find((r) => r.strategy_id === 'dual_volume_release' && r.universe_mode === 'all')
    || allowed.find((r) => r.diagnostics?.research_selected && r.strategy_id?.startsWith('swing_'))
    || allowed.find((r) => r.strategy_id === 'mtf_reversal_v6' && r.diagnostics?.exit_profile === 'structure_2r' && r.universe_mode === 'fixed_snapshot')
    || allowed.find((r) => r.strategy_id === 'mtf_dual_v5' && r.universe_mode === 'fixed_snapshot')
    || allowed.find((r) => r.strategy_id !== 'dual_volume_elastic')
}

export function marketPolicyText(policy) {
  if (!policy) return ''
  const modes = { none: '保留60F个股机会', any_fast: '至少一指数短线修复', any_trend: '至少一指数趋势修复',
    both_trend: '两指数趋势修复', avoid_both_down: '两指数同时走弱则暂停', daily_trend: '至少一指数日级环境修复' }
  return `参考沪深300与中证1000：${modes[policy.entry_mode] || policy.entry_mode}；${policy.relative_filter ? '要求个股近期表现强于按历史波动估计的大盘影响；' : ''}${policy.guard_adds ? '市场共跌时暂停加仓；' : ''}${policy.soft_grace_days ? '市场共跌且个股相对抗跌时，软结构离场最多多观察一个交易日，每个持仓周期一次；' : ''}原价格止损、失败反弹和持仓超时照常处理，缺少指数数据不放宽离场。`
}

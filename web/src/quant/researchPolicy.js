export function isPoolRun(run) {
  return run?.strategy_id === 'dual_volume_elastic' && run.strategy_version === 'v2.0'
    && run.execution_version === 'elastic-2-0-pool' && run.universe_mode === 'combined'
    && run.diagnostics?.access_mode === 'pool'
}

export function reportLabel(run) {
  if (run.strategy_id === 'dual_volume_elastic' && !isPoolRun(run)) {
    return ({ main: '历史 · 原主板账户', all: '历史 · 原跨板账户' })[run.diagnostics?.access_mode] || '历史研究'
  }
  return run.diagnostics?.group_label || run.universe_mode
}

const triggers = {
  probe: '首次试仓', confirmed_add: '上涨确认后加仓',
  tranche_profit_1: '第一档止盈', tranche_profit_2: '第二档止盈',
  stop_loss: '收盘触及初始止损线', protected_stop: '收盘触及上移保护线',
  structure_failed: '60F 趋势结构失效', rebound_failed: '反弹未达到预期进度',
  holding_timeout: '达到持仓期限', market_exposure_trim: '组合超出仓位上限，按比例减仓',
}

export function tradeTrigger(code) {
  return triggers[code] || '报告未标注触发原因'
}

export function entryLane(code) {
  return ({ sector: '行业领先', gap: '深跌后向上跳空并守住缺口', peer: '同行相对强度', steps: '阶梯缩量回调' })[code]
}

// Daily policy can change within one market state. Group only identical trading terms.
export function tradingPolicies(equity) {
  const unique = new Map()
  for (const { decision_policy: p } of equity || []) {
    if (!p?.state) continue
    const key = JSON.stringify([p.state, p.exposure_cap, p.risk_multiplier, p.allow_add, p.entry_weights,
      p.exit_weights, p.take_profit_pct, p.protect_at_pct, p.max_entry_risk_pct])
    if (!unique.has(key)) unique.set(key, p)
  }
  return [...unique.values()]
}

// Rejected experiments remain manually reviewable, but cannot become defaults.
export function preferredRun(items, activeVersion) {
  const allowed = items.filter((r) => !r.diagnostics?.superseded && r.diagnostics?.eligible_for_default !== false && r.diagnostics?.research_status !== 'rejected')
  const combined = allowed.filter((r) => r.universe_mode === 'combined')
  return combined.find(isPoolRun)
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

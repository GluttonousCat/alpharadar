import { opportunityFor } from './opportunities.js'
import { compareStockScores, searchStockRows } from './stockList.js'
import { isRetiredScreen } from './screenVersion.js'

export const probeStates = {
  trial: '首笔试仓候选', watch: '放量上试', risk: '突破确认 · 超出风险上限',
  policy: '突破确认 · 暂停试仓', tracking: '跟踪此前试仓信号', broken: '支撑失守', expired: '未获确认', missing: '缺少确认线',
}
export const probeFilters = {
  signals: '观察及突破记录', active: '当前观察与试仓', ...probeStates, all: '全部记录',
}

function matchesProbeState(row, filter) {
  if (filter === 'all') return true
  if (filter === 'signals') return !['expired', 'missing'].includes(row.state)
  if (filter === 'active') return ['trial', 'watch'].includes(row.state)
  return row.state === filter
}

// 本轮分母保留当前状态、机会与阶段条件，只有分子再应用搜索。分页不参与计数。
export function intradayViews(report, { query = '', industries, kind = '', stage = 'new', filter = 'signals' } = {}) {
  const signals = (report?.data || []).filter(r => (!kind || opportunityFor(r).key === kind)
    && (!stage || (stage === 'new' ? r.new_today : !r.new_today)))
  const probes = (report?.half_probes?.data || []).filter(r => matchesProbeState(r, filter))
  function view(label, source, compare) {
    const rows = searchStockRows(source, query, industries)
    // Only signals and probes have a comparator, both already copied by filter().
    if (compare) rows.sort(compare)
    const total = source?.length || 0
    const count = query.trim() ? `匹配 ${rows?.length || 0} / 本轮 ${total}` : `本轮 ${total}`
    return { label, rows, count }
  }
  return {
    signals: view('盘中观察信号', signals, compareStockScores),
    followup: view('历史跟踪', report?.follow_up?.filter(row => !isRetiredScreen(row.source_version))),
    watches: view('量价观察', report?.hourly_watches),
    confirmations: view('底部确认', report?.base_confirmations),
    probes: view('30F 提前观察', probes, (a, b) => b.at.localeCompare(a.at) || b.volume_ratio - a.volume_ratio),
  }
}

export function eventSummary(rows = []) {
  return `事件 ${rows.length} 条 · 去重股票 ${new Set(rows.map(r => r.ts_code)).size} 只`
}

export function searchSummary(views) {
  return Object.values(views).map(({ label, count }) => `${label} ${count}`).join(' · ')
}

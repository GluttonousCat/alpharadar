export const trackingViews = { active: '跟踪中', archive: '已归档', daily: '按日复盘' }

export function thresholdText(rule) {
  if (!rule?.operator || !rule.label) return '门限待核实'
  return [rule.label, rule.relation].filter(Boolean).join(' · ')
}

export function trackingSummary(view, report, visibleCount) {
  const sample = report?.summary?.measured ? null : '暂无可统计样本'
  if (visibleCount) return { sample, showRows: true }
  if (report?.data?.length) return { sample, message: '没有匹配记录，请调整筛选条件。', clear: true }
  if (view === 'daily' && report?.signal_date) {
    const date = report.previous_candidate_date
    return { sample, message: '该交易日快照没有达标标的', date,
      action: date ? '查看上一个有记录的日期' : null,
      note: date === null ? '已是最早有记录的日期' : null }
  }
  return { sample, message: view === 'archive' ? '暂无归档机会。' : '暂无跟踪中的机会。' }
}

export const trackingTime = value => value?.replace('T', ' ').slice(0, 16) || '暂无'

export function trackingDates(report) {
  const days = report.signal_dates
  const signal = report.signal_date || (days?.length > 1 ? `${days[0]} 至 ${days.at(-1)}` : days?.[0] || report.cohort)
  return {
    heading: report.query_date && report.as_of ? `最近交易日 ${trackingTime(report.as_of).slice(5)}` : '交易日待核实',
    signal: signal && signal !== 'latest' ? signal : report.data?.length ? '见各轮首见日' : '暂无',
    quote: trackingTime(report.quote_as_of),
    query: report.query_date || '未返回',
  }
}

// Leave room to the right even when the signal is the last available bar.
export function trackingWindow(rows, signalDate) {
  let index = rows.findIndex(row => row.tracking_signal)
  if (index < 0 && signalDate) index = rows.findIndex(row => row.bar_end?.slice(0, 10) >= signalDate)
  if (index < 0) return { from: Math.max(0, rows.length - 120), to: rows.length + 4 }
  return { from: Math.max(0, index - 60), to: Math.max(index + 12, Math.min(rows.length + 4, index + 60)) }
}

export function trackingKey(view, cohort, signalDate) {
  if (view === 'archive') return `archive:${cohort ?? ''}`
  if (view === 'daily') return `daily:${signalDate ?? ''}`
  return view
}

const shanghaiTime = new Intl.DateTimeFormat('sv-SE', {
  timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit',
  hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
})

export function trackingState(state, action) {
  const { key, view, requestId } = action
  if (action.type === 'start') return { ...state, key, requestId, loading: true, error: null }
  if (key !== state.key || requestId !== state.requestId) return state
  if (action.type === 'failure') return { ...state, loading: false, error: action.message || '未能读取跟踪记录' }
  const { report, receivedAt, ready } = action
  const entry = { report, requestId: report.request_id || requestId, readTime: shanghaiTime.format(receivedAt), ready }
  const cache = { ...state.cache, [key]: entry }
  // A default date may later be selected explicitly. Index only the date
  // confirmed by the server, never an assumed latest trading day.
  if ((view === 'daily' && report.signal_date) || (view === 'archive' && report.cohort)) {
    cache[trackingKey(view, report.cohort, report.signal_date)] = entry
  }
  return {
    key, requestId, loading: false, error: null, cache,
    dates: view === 'daily' ? report.dates : state.dates,
    cohorts: view === 'archive' ? report.cohorts : state.cohorts,
  }
}

export function trackingDisplay(state, key, view) {
  const current = state.key === key
  const entry = state.cache?.[key]
  const error = current && state.error
  const loading = !current || state.loading
  const previous = entry && (loading || error)
    ? `当前显示的是上次成功结果，读取时间 ${entry.readTime}，口径 ${trackingViews[view]}`
    : ''
  return {
    entry, loading, error, previous,
    actions: error ? ['重试跟踪', '改看按日复盘'] : [],
  }
}

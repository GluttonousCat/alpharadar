import { isRetiredScreen } from './screenVersion.js'

export const trackingViews = { active: '跟踪中', archive: '已归档', daily: '按日复盘' }

// Older servers return mixed editions. Rebuild the visible totals before caching the result.
function currentEpisodes(report) {
  if (report.view !== 'active' || !report.data?.some(row => isRetiredScreen(row.source_version))) return report
  const data = report.data.filter(row => !isRetiredScreen(row.source_version))
  const returns = data.map(row => row.follow_up.latest_return_pct).filter(Number.isFinite)
  const thresholds = [...new Set(data.map(row => row.threshold).filter(Boolean))]
  const dates = [...new Set(data.map(row => row.first_seen).filter(Boolean))].sort()
  const quotes = data.map(row => row.quote_as_of).filter(Boolean).sort()
  return {
    ...report, data, signal_dates: dates, quote_as_of: quotes.at(-1) || null,
    counts: { ...report.counts, active: data.length },
    thresholds, threshold: thresholds.length === 1 ? thresholds[0] : null,
    merged_occurrences: null, latest_scan_date: null,
    summary: {
      count: data.length, stocks: new Set(data.map(row => row.ts_code)).size,
      measured: returns.length, positive: returns.filter(value => value > 0).length,
      mean_return_pct: returns.length ? returns.reduce((sum, value) => sum + value, 0) / returns.length : null,
    },
  }
}

// Daily snapshots and older servers already return ordinary row objects.
export function decodeTracking(report) {
  if (!report.columns) return currentEpisodes(report)
  const { columns, dictionaries, follow_columns, data, ...header } = report
  const fields = columns.map(key => [key, key === 'threshold' ? header.thresholds : dictionaries[key]])
  const rows = data.map(values => {
    const row = {}
    fields.forEach(([key, dictionary], i) => {
      row[key] = dictionary ? dictionary[values[i]] : values[i]
    })
    row.startup = { phase: row.startup_phase }
    const follow = {}
    follow_columns.forEach((key, i) => { follow[key] = row.follow_up[i] })
    const horizons = {}
    for (const [h, value] of Object.entries(follow.horizons)) {
      horizons[h] = typeof value === 'number'
        ? { status: 'ready', return_pct: value } : { status: value, return_pct: null }
    }
    follow.horizons = horizons
    follow.path = follow.path.map(return_pct => ({ return_pct }))
    row.follow_up = follow
    return row
  })
  return currentEpisodes({ ...header, data: rows })
}

// The history disclosure and chart share pending, successful and failed reads.
export function createEpisodeDetails(read) {
  const entries = new Map()
  const listeners = new Set()
  function publish(id, entry) {
    entries.set(id, entry)
    listeners.forEach(listener => listener())
  }
  return {
    subscribe(listener) {
      listeners.add(listener)
      return () => listeners.delete(listener)
    },
    get: id => entries.get(id),
    async load(row, retry = false) {
      const id = row.episode_id
      const current = entries.get(id)
      if (current && !(retry && current.error)) return
      const controller = new AbortController()
      publish(id, { controller })
      try {
        const data = await read(row, controller.signal)
        if (data?.episode_id !== id || !Array.isArray(data.observations)) throw new Error('返回的轮次明细不匹配')
        if (!controller.signal.aborted) publish(id, { data })
      } catch (error) {
        if (!controller.signal.aborted) publish(id, { error: error.message || '无法读取明细' })
      }
    },
    clear() {
      entries.forEach(entry => entry.controller?.abort())
      entries.clear()
    },
  }
}

export function thresholdText(rule, { requireOperator = true } = {}) {
  if (!rule?.label || (requireOperator && !rule.operator)) return '门限待核实'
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

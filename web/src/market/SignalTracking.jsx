import ScreenVersionBadge from './ScreenVersionBadge'
import { isRetiredScreen } from './screenVersion'
import IndustryLabel from './IndustryLabel'
import { stockSearchText } from './stockList'
import { useEffect, useLayoutEffect, useMemo, useReducer, useRef, useState, useSyncExternalStore } from 'react'
import { platformApi } from '../platformApi'
import { authorizedFetch, transportError } from '../lib/http'
import { createEpisodeDetails, decodeTracking, thresholdText, trackingDates, trackingDisplay, trackingKey, trackingState, trackingSummary, trackingTime, trackingViews } from './trackingState'
import OpportunityBadge from './OpportunityBadge'
import { opportunityFor } from './opportunities'
import TrendChart from './TrendChart'
import './tracking.css'

const HORIZONS = [1, 3, 5, 10]
const percent = (value) => value == null ? '—' : `${value > 0 ? '+' : ''}${value.toFixed(2)}%`
const tone = (value) => value == null ? '' : value > 0 ? 'positive' : value < 0 ? 'negative' : ''
const EMPTY = []
const TRACKING = { selection_mode: 'tracking' }

function measureTracking(stage, start, end, detail) {
  try {
    const name = `tracking.${detail.view}.${stage}`
    performance.clearMeasures(name)
    performance.measure(name, { start, end, detail })
  } catch { /* User Timing support is optional. */ }
}

// The shared JSON wrapper doesn't forward custom headers. Send the ID before
// waiting for headers so even a client-side timeout can be found in the API log.
async function readTracking(view, archiveDate, requestedDate, signal, requestId) {
  const query = new URLSearchParams()
  const daily = view === 'daily'
  if (!daily) query.set('view', view)
  if (view === 'archive') query.set('cohort', archiveDate)
  if (daily && requestedDate) query.set('signal_date', requestedDate)
  const path = '/api/v1/market/tracking' + (daily ? '' : '/episodes')
  const response = await authorizedFetch(query.size ? `${path}?${query}` : path, {
    signal, headers: { 'X-Request-ID': requestId },
  })
  const report = await response.json().catch(error => { throw transportError(error) })
  if ((report.view && report.view !== view)
    || (daily && requestedDate && report.signal_date !== requestedDate)
    || (view === 'archive' && archiveDate !== 'latest' && report.cohort !== archiveDate)) {
    throw new Error('返回的跟踪口径与所选条件不一致')
  }
  return decodeTracking({ ...report, view })
}

function Sparkline({ path = [] }) {
  const values = path.map((p) => p.return_pct).filter((v) => v != null)
  if (values.length < 2) return <span className="tracking-muted">等待后续走势</span>
  const minimum = Math.min(0, ...values), maximum = Math.max(0, ...values)
  const span = Math.max(maximum - minimum, 1), low = (minimum + maximum - span) / 2
  const y = (value) => 31 - (value - low) / span * 26
  let connected = false
  const line = path.map((p, i) => {
    if (p.return_pct == null) { connected = false; return '' }
    const point = `${connected ? 'L' : 'M'}${(i / (path.length - 1) * 106 + 2).toFixed(1)},${y(p.return_pct).toFixed(1)}`
    connected = true
    return point
  }).join(' ')
  return <svg width="110" height="36" viewBox="0 0 110 36" role="img" aria-label="入选后日K走势，缺失行情断开显示"><path d={`M0,${y(0)}H110`} className="tracking-spark-zero" strokeDasharray="2 3" /><path d={line} fill="none" className={values.at(-1) >= 0 ? 'tracking-spark-up' : 'tracking-spark-down'} strokeWidth="1.8" /></svg>
}

function Horizon({ value }) {
  if (value?.status === 'ready') return <span className={tone(value.return_pct)}>{percent(value.return_pct)}</span>
  return <span className="tracking-muted" title={value?.status === 'missing' ? '已到期，但行情或真实复权因子缺失（含停牌），不顺延到下一根K线' : '尚未到对应交易日'}>{value?.status === 'missing' ? '缺数据' : '未到期'}</span>
}

const rowKey = (row) => row.episode_id || row.ts_code

function EpisodeContent({ row, cache, explanation = false }) {
  const entry = useSyncExternalStore(cache.subscribe, () => cache.get(row.episode_id))
  useEffect(() => {
    if (!row.observations) cache.load(row)
  }, [cache, row])
  const data = row.observations ? row : entry?.data
  if (entry?.error) return <span role="alert">明细读取失败 · {entry.error} <button type="button" className="btn ghost" onClick={() => cache.load(row, true)}>重试明细</button></span>
  if (!data) return <span role="status">正在读取明细…</span>
  if (explanation) return data.reason || '暂无筛选解释'
  return <ul>{data.observations.map((item) => <li key={item.date} title={item.reason}><b>{item.date}</b>　{item.score}分<br />{item.eligible ? '入场候选' : '观察候选'} · {item.state}</li>)}</ul>
}

function TrackingRow({ row, selected, onSelect, onChart, daily, signalDate, version, industries, cache }) {
  const [open, setOpen] = useState(false)
  const result = row.follow_up
  return <tr className={selected ? 'selected' : ''} onClick={onSelect}>
    <td><button className="tracking-stock" onClick={(event) => { event.stopPropagation(); onSelect() }} aria-pressed={selected}><span className="stock-name-line"><b>{row.name}</b><IndustryLabel code={row.ts_code} industries={industries} /></span><small>{row.ts_code} · {row.board}</small></button>
      <span className={`tracking-state ${row.eligible || row.ever_eligible ? 'entry' : ''}`}>{row.eligible ? '初次入场候选' : row.ever_eligible ? '观察 → 已确认' : '观察候选'}</span>
      {!daily && <small>{row.retired_at ? `${row.retired_at.slice(0, 16)} 连续两根60F收破参考位` : isRetiredScreen(version) ? '策略已下线' : row.in_latest_scan ? '最新扫描仍入选' : '已离开候选 · 继续复盘'}</small>}
      <div className="tracking-chart-controls" style={{ marginTop: 6 }}>
        <button type="button" aria-label={`查看图表 · ${row.name} ${row.first_seen || signalDate}`} onClick={event => { event.stopPropagation(); onChart() }}>查看图表</button>
      </div>
    </td>
    <td><b>{row.first_seen || signalDate}</b>
      {row.reconstructed && <small>按历史日K重筛</small>}
      {daily ? !row.reconstructed && <small>当日发布快照</small> : <><small>最近 {row.last_seen} · {row.age_sessions}个交易日</small><small>{row.round_reason}</small><details className="tracking-history" onClick={(e) => e.stopPropagation()} onToggle={event => setOpen(event.currentTarget.open)}>
        <summary>出现 {row.seen_count} 次 · 每日记录</summary>
        {open && cache ? <EpisodeContent row={row} cache={cache} /> : <small>{open ? '等待列表更新…' : '展开后读取每日记录'}</small>}
      </details>{row.confirmed_at && <small>确认 {row.confirmed_at}</small>}</>}
    </td>
    <td><ScreenVersionBadge version={version} /> <OpportunityBadge value={row} /><small className="tracking-score">首见 {row.score} 分</small></td>
    <td><Sparkline path={result.path} /></td>
    {HORIZONS.map((h) => <td key={h}><Horizon value={result.horizons[h]} /></td>)}
    <td><span className={tone(result.latest_return_pct)}>{percent(result.latest_return_pct)}</span><small>{result.latest_date || '等待后续行情'}</small>
      {row.quote_as_of && <small>行情截至 {trackingTime(row.quote_as_of)}</small>}</td>
    <td className={tone(result.max_up_pct)} title={result.issue || ''}>{percent(result.max_up_pct)}</td>
    <td className={tone(result.max_down_pct)} title={result.issue || ''}>{percent(result.max_down_pct)}</td>
  </tr>
}

export default function SignalTracking({ revision, industries }) {
  const [view, setView] = useState('active')
  const [requestedDate, setRequestedDate] = useState('')
  const [archiveDate, setArchiveDate] = useState('latest')
  const [visibleRows, setVisibleRows] = useState(100)
  const [state, dispatch] = useReducer(trackingState, {})
  const [retry, setRetry] = useState(0)
  const [query, setQuery] = useState('')
  const [group, setGroup] = useState('')
  const [pattern, setPattern] = useState('')
  const [board, setBoard] = useState('')
  const [sort, setSort] = useState('recent')
  const [selection, setSelection] = useState('')
  const [opened, setOpened] = useState('')
  const [timeframe, setTimeframe] = useState('1D')
  const [chart, setChart] = useState(null)
  const [chartBusy, setChartBusy] = useState(false)
  const [chartError, setChartError] = useState('')
  const [reset, setReset] = useState(0)
  const [focusSignal, setFocusSignal] = useState(0)
  const listRef = useRef(null)
  const panelRef = useRef(null)
  const daily = view === 'daily'
  const key = trackingKey(view, archiveDate, requestedDate)
  const { entry, loading, error, previous, actions } = trackingDisplay(state, key, view)
  const report = entry?.report
  const dates = report && trackingDates(report)
  const cache = useMemo(() => daily || loading || !report ? null : createEpisodeDetails(
    (row, signal) => platformApi.marketTrackingEpisode(row, report, { signal }),
  ), [daily, loading, report])
  useEffect(() => () => cache?.clear(), [cache])
  useEffect(() => { setOpened('') }, [key])

  useEffect(() => {
    const controller = new AbortController()
    const requestId = Array.from(crypto.getRandomValues(new Uint8Array(16)), n => n.toString(16).padStart(2, '0')).join('')
    const request = { key, view, requestId }
    dispatch({ ...request, type: 'start' })
    const start = performance.now()
    readTracking(view, archiveDate, requestedDate, controller.signal, requestId).then(report => {
      if (controller.signal.aborted) return
      dispatch({ ...request, type: 'success', report, receivedAt: Date.now(), ready: { start, end: performance.now() } })
    }).catch(e => {
      if (controller.signal.aborted) return
      measureTracking('failure', start, performance.now(), {
        view, request_id: requestId, key, timeout: Boolean(e.timeout), status: e.status,
      })
      dispatch({ ...request, type: 'failure', message: e.message })
    })
    return () => controller.abort()
  }, [key, requestedDate, archiveDate, view, revision, retry])

  useLayoutEffect(() => {
    if (!entry || loading || error) return
    const { start, end } = entry.ready
    const detail = { view, request_id: entry.requestId, as_of: report.as_of,
      cohort: report.cohort ?? report.signal_date, rows: report.data?.length }
    // User Timing: JSON ready → first commit of the summary and visible rows.
    const commit = performance.now()
    measureTracking('request', start, end, detail)
    measureTracking('render', end, commit, detail)
  }, [entry, report, view, loading, error])
  useEffect(() => { setVisibleRows(100) }, [view, requestedDate, archiveDate, query, board, pattern, group, sort])

  const rows = useMemo(() => (report?.data || []).filter((r) =>
    (!query || stockSearchText(r, industries).includes(query.trim().toUpperCase()))
    && (!group || (group === 'entry' ? (daily ? r.eligible : r.ever_eligible) : !(daily ? r.eligible : r.ever_eligible)))
    && (!pattern || opportunityFor(r).key === pattern) && (!board || r.board === board))
    .sort((a, b) => sort === 'return' ? (b.follow_up.latest_return_pct ?? -Infinity) - (a.follow_up.latest_return_pct ?? -Infinity)
      : sort === 'recent' ? String(b.first_seen || '').localeCompare(a.first_seen || '') || b.score - a.score : b.score - a.score), [report, query, group, pattern, board, sort, daily, industries])
  useEffect(() => { if (!rows.some((r) => rowKey(r) === selection)) setSelection(rows[0] ? rowKey(rows[0]) : '') }, [rows, selection])
  const selected = rows.find((r) => rowKey(r) === selection)
  const chartOpen = selected && (daily || opened === selection)
  const summary = trackingSummary(view, report, rows.length)
  const firstSeen = selected?.first_seen || report?.signal_date
  function selectRow(row) {
    setSelection(rowKey(row))
    setOpened(rowKey(row))
  }
  function showChart(row) {
    selectRow(row)
    requestAnimationFrame(() => {
      panelRef.current?.focus({ preventScroll: true })
      panelRef.current?.scrollIntoView({ block: 'start' })
    })
  }
  function returnToList() {
    const target = listRef.current?.querySelector('.tracking-stock[aria-pressed="true"]') || listRef.current
    target?.focus({ preventScroll: true })
    target?.scrollIntoView({ block: 'nearest' })
  }
  const code = chartOpen ? selected.ts_code : null
  const runId = selected?.first_run_id || report?.run_id
  const chartIdentity = runId && code ? `${runId}:${code}:${timeframe}` : ''
  // Keep an old response out of a new instrument's viewport cache.
  const detail = chart?.identity === chartIdentity ? chart.detail : null
  useEffect(() => {
    if (!code || !runId) return
    const controller = new AbortController()
    setChartBusy(true); setChartError('')
    platformApi.marketTrackingChart(code, runId, timeframe, { signal: controller.signal }).then((r) => {
      if (!controller.signal.aborted) setChart({ identity: chartIdentity, detail: r })
    }).catch((e) => { if (!controller.signal.aborted) setChartError(e.message) })
      .finally(() => { if (!controller.signal.aborted) setChartBusy(false) })
    return () => controller.abort()
  }, [code, runId, timeframe, chartIdentity, entry])

  return <section className="signal-tracking">
    <div className="tracking-intro"><div><h2 id="tracking-heading">信号跟踪{dates && ` · ${dates.heading}`}</h2>
      {dates && <p style={{ display: 'flex', flexWrap: 'wrap', gap: '4px 16px' }}>
        <span>信号日 {dates.signal}</span><span>{report.quote_as_of ? `样本行情最晚截至 ${dates.quote}` : '暂无样本行情截止时间'}</span><span>查询日 {dates.query}</span>
      </p>}</div>
      {daily && <label>入选日期 <select aria-label="入选日期" disabled={loading} value={requestedDate || report?.signal_date || ''} onChange={(e) => setRequestedDate(e.target.value)}>
        {!state.dates?.length && <option value="">{loading ? '正在读取日期' : error ? '日期读取失败' : '暂无历史快照'}</option>}{state.dates?.map((d) => <option key={d.run_id} value={d.date}>{d.date}</option>)}
      </select></label>}
      {view === 'archive' && state.cohorts?.length > 0 && <label>首次入选日期 <select aria-label="首次入选日期" value={report?.cohort || archiveDate} disabled={loading} onChange={(e) => setArchiveDate(e.target.value)}>
        {state.cohorts.map((day) => <option key={day}>{day}</option>)}
      </select></label>}
    </div>
    <div className="tracking-view-tabs" role="group" aria-label="信号跟踪视图">
      {Object.entries(trackingViews).map(([key, label]) => <button key={key} className={view === key ? 'active' : ''} aria-pressed={view === key} onClick={() => setView(key)}>{label}</button>)}
      {!daily && report?.merged_occurrences != null && <span>近 {report.scan_days} 个扫描日 · 合并 {report.merged_occurrences} 条连续重复记录</span>}
    </div>
    {error && <div className="trend-notice" role="alert" style={{ overflowWrap: 'anywhere' }}>
      <strong>{trackingViews[view]}实时读取失败</strong> · {error} · 请求标识 {state.requestId}
      {previous && <div>{previous}</div>}
      <div className="tracking-chart-controls" style={{ marginTop: 6 }}>
        <button type="button" onClick={() => setRetry(n => n + 1)}>{actions[0]}</button>
        <button type="button" onClick={() => daily ? setRetry(n => n + 1) : setView('daily')}>{actions[1]}</button>
      </div>
    </div>}
    {loading && <div role="status" className={entry ? 'trend-notice' : 'trend-placeholder'}>
      {daily ? '正在读取按日复盘…' : '正在整理机会轮次与后续行情…'}{previous}
    </div>}
    {entry && <div className="tracking-muted" style={{ overflowWrap: 'anywhere', marginBottom: 10 }}>
      {previous ? '上次结果' : `读取时间 ${entry.readTime}`} · 查询截止 {report.as_of || '未返回'} · 请求标识 {entry.requestId}
    </div>}
    {report?.summary ? <>
      <div className="tracking-stats">
        <div><span>{daily ? '信号日候选' : view === 'active' ? '跟踪中的机会' : '已归档机会'}</span><strong>{report.summary.count}<small>{daily ? '只' : '轮'}</small></strong><p>{daily ? '保留快照原始状态' : `${report.summary.stocks}只股票 · 以首见日为基准`}</p></div>
        <div><span>已有后续行情</span><strong>{report.summary.measured}<small>{daily ? '只' : '轮'}</small></strong><p>{summary.sample && report.summary.count ? '候选尚无可用后续行情' : '未到期与缺数据分别显示'}</p></div>
        <div><span>较首见日上涨</span>{summary.sample ? <p>{summary.sample}</p> : <><strong>{report.summary.positive}<small>/ {report.summary.measured}</small></strong><p>按各自最新有效日K统计</p></>}</div>
        <div><span>平均变化</span>{summary.sample ? <p>{summary.sample}</p> : <><strong className={tone(report.summary.mean_return_pct)}>{percent(report.summary.mean_return_pct)}</strong><p>不同观察期 · 非组合收益</p></>}</div>
        <div style={{ gridColumn: '1 / -1', overflowWrap: 'anywhere' }}>
          {report.thresholds?.length > 1 && <span>各轮按首见快照判断，所选股票的门限见图表。</span>}
          {!daily && !report.summary.count && report.latest_scan_date && <span>最近快照 {report.latest_scan_date} · </span>}
          {(report.thresholds?.length ? report.thresholds : [report.threshold]).map((rule, index) => <p key={index} style={{ color: 'var(--text-dim)' }}>{thresholdText(rule)}</p>)}
        </div>
      </div>
      {!!report.data.length && <div className="tracking-toolbar">
        <input aria-label="搜索跟踪股票" placeholder="名称 / 代码 / 二级行业" value={query} onChange={(e) => setQuery(e.target.value)} />
        <select aria-label="跟踪候选状态" value={group} onChange={(e) => setGroup(e.target.value)}><option value="">全部状态</option><option value="entry">{daily ? '当时入场候选' : '本轮曾确认入场'}</option><option value="watch">{daily ? '当时观察候选' : '本轮仍为观察'}</option></select>
        <select aria-label="跟踪机会类型" value={pattern} onChange={(e) => setPattern(e.target.value)}><option value="">全部机会</option><option value="trend_pullback">趋势回调</option><option value="base_rebound">底部反转</option></select>
        <select aria-label="跟踪板块" value={board} onChange={(e) => setBoard(e.target.value)}><option value="">全部板块</option>{['主板', '创业板', '科创板', '北交所'].map((b) => <option key={b}>{b}</option>)}</select>
        <select aria-label="跟踪排序" value={sort} onChange={(e) => setSort(e.target.value)}><option value="recent">最近发现</option><option value="score">首见评分排序</option><option value="return">最新涨幅排序</option></select>
        {summary.showRows && <span>{rows.length} {daily ? '只' : '轮'} · 点击行看K线 · 横向滑动看各周期</span>}
      </div>}
      {!summary.showRows ? <div className="trend-placeholder trend-guide" style={{ minHeight: 120 }} role="status">
        <strong>{summary.message}</strong>
        {summary.action && <button type="button" className="btn ghost" disabled={loading} onClick={() => setRequestedDate(summary.date)}>{summary.action}（{summary.date}）</button>}
        {summary.note && <span>{summary.note}</span>}
        {summary.clear && <button type="button" className="btn ghost" onClick={() => { setQuery(''); setGroup(''); setBoard(''); setPattern('') }}>清除筛选</button>}
      </div> : <div ref={listRef} className="tracking-table-wrap" tabIndex={0} role="region" aria-labelledby="tracking-heading"><table className="tracking-table" aria-label="信号跟踪记录"><thead><tr>
        <th scope="col">股票 / 本轮状态</th><th scope="col">{daily ? '入选日期' : '首见 / 最近入选'}</th><th scope="col">机会 / 首见评分</th><th scope="col">后续走势</th>
        {HORIZONS.map((h) => <th scope="col" key={h}>T+{h}<small>交易日</small></th>)}<th scope="col">最新变化<small>有效日期 / 行情截止</small></th><th scope="col">期间最高<small>相对首见价</small></th><th scope="col">期间最低<small>相对首见价</small></th>
      </tr></thead><tbody>{rows.slice(0, visibleRows).map((r) => <TrackingRow key={rowKey(r)} row={r} selected={selection === rowKey(r)} onSelect={() => selectRow(r)} onChart={() => showChart(r)} daily={daily} signalDate={report.signal_date} version={daily ? report.version : r.source_version} industries={industries} cache={cache} />)}</tbody></table>
        {visibleRows < rows.length && <button className="btn ghost" onClick={() => setVisibleRows(n => n + 100)}>显示更多（{visibleRows} / {rows.length}）</button>}
      </div>}
      {chartOpen && <section ref={panelRef} tabIndex={-1} aria-labelledby="tracking-chart-heading" className="tracking-chart-panel">
        <header><div style={{ minWidth: 0 }}><h3 id="tracking-chart-heading">{selected.name} <small>{selected.ts_code} · {timeframe === '1D' ? '日K' : timeframe} · 数据截至 {trackingTime(detail?.quote_as_of || detail?.data?.at(-1)?.bar_end)}</small><IndustryLabel code={selected.ts_code} industries={industries} /></h3>
          <p>首见日 {firstSeen} · 首次{selected.eligible ? '入场候选' : '观察候选'} · {selected.score}分 <ScreenVersionBadge version={daily ? report.version : selected.source_version} /> <OpportunityBadge value={selected} /></p>
          <p>{thresholdText(selected.threshold || report.threshold || detail?.threshold)}</p></div>
          <div className="tracking-chart-controls">{['1D', '60F'].map((tf) => <button type="button" aria-pressed={tf === timeframe} className={tf === timeframe ? 'active' : ''} key={tf} onClick={() => setTimeframe(tf)}>{tf === '1D' ? '日K' : '60F'}</button>)}<button type="button" onClick={() => setFocusSignal((v) => v + 1)}>定位入选日</button><button type="button" onClick={() => setReset((v) => v + 1)}>回到最新</button><button type="button" onClick={returnToList}>回到列表</button></div>
        </header>
        <div className="tracking-chart-note" role="status">
          {detail && <span>{detail.data?.some(bar => bar.tracking_signal) ? `金色标记为首见日 · 首见价 ${detail.signal_close ?? '暂无'}` : '首见日缺少可用K线'}</span>}
          <span>查询日 {detail?.query_date || dates.query} · 查询截止 {trackingTime(detail?.as_of || report.as_of)}</span>
        </div>
        {selected.follow_up.issue && <div className="trend-notice" role="status">{selected.follow_up.issue}</div>}
        {chartError && <div className="trend-notice error" role="alert">{chartError}</div>}
        {detail?.issue && <div className="trend-notice" role="status">{detail.issue}，不能据此计算复权收益。</div>}
        <div className="tracking-chart-canvas"><TrendChart key={`${runId}:${code}`} data={detail?.data || EMPTY} stop={detail?.signal_close} stopLabel="首见价" referenceLabel="首见日" initialSignalDate={firstSeen} instrumentKey={`tracking:${chartIdentity}`} config={detail?.config || TRACKING} timeframe={timeframe} resetView={reset} focusSignal={focusSignal} />{chartBusy && <div role="status" className="tracking-loading">读取历史与后续K线…</div>}</div>
        <p className="tracking-original">首见时的筛选解释：{daily ? selected.reason : cache ? <EpisodeContent row={selected} cache={cache} explanation /> : '等待列表更新…'}</p>
      </section>}
      <details className="tracking-method"><summary>合并规则、统计口径与快照信息</summary>
        <p>同一股票、策略版本/参数、60F起点在连续已有扫描日入选，合为一轮。观察升级为入场保留在本轮，不重置基准；起点或策略改变、已有扫描日中断后重新入选，会新建一轮。缺失整个扫描日不会臆造退出。</p>
        <p>跟踪最长20个交易日。首次入选后，连续两根已完成的60F均收在当时的参考位以下，本轮提前归档。价格按真实复权因子换算，缺失的K线会打断计数。归档后仍可复盘后续走势。</p>
        <p>以首见日 15:00 的价格为基准，按交易所日历及真实复权因子计算T+1/3/5/10。停牌不顺延、不填零。期间最高和最低统计后续有效日K高低价相对基准的变化。各轮起点和实际报价截止可能不同，平均值不代表组合收益。</p>
        <p>日K默认定位首见日，可切换至近5年。当前所选版本为 {selected?.source_version || report.version || '—'}。{selected?.reconstructed ? '此名单按历史日K重筛，实际重算入库时间' : '首次发布于'} {String(selected?.first_published_at || report.published_at || '未知').replace('T', ' ').slice(0, 19)}。</p>
      </details>
    </> : !loading && !error && <div role="status" className="trend-placeholder">暂无已发布快照，扫描完成后会自动出现跟踪记录。</div>}
  </section>
}

import { memo, useEffect, useMemo, useRef, useState } from 'react'
import { CandlestickSeries, CrosshairMode, HistogramSeries, LineSeries, createChart, createSeriesMarkers } from 'lightweight-charts'
import { boundedCache, captureView, isReleaseMode, chartMarkers, chartRows, probeEvents, restoreView, seriesUpdate } from './chartData'
import OpportunityBadge from './OpportunityBadge'
import { opportunityFor } from './opportunities'
import { alpha, chartChrome, token } from '../lib/theme'
import { trackingWindow } from './trackingState'

const dateFormat = new Intl.DateTimeFormat('zh-CN', { timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit' })
const minuteFormat = new Intl.DateTimeFormat('zh-CN', { timeZone: 'Asia/Shanghai', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false })
const timeLabel = (time, timeframe) => typeof time === 'number' ? (timeframe === '1D' ? dateFormat : minuteFormat).format(time * 1000) : ''
const candle = ({ time, open, high, low, close }) => ({ time, open, high, low, close })
const average = (row, field) => Number.isFinite(row[field]) ? { time: row.time, value: row[field] } : { time: row.time }
let volumeTone = null
const turnover = (row) => {
  if (!(Number.isFinite(row.volume) && row.volume >= 0)) return { time: row.time }
  volumeTone ||= { up: alpha(token('--up'), 0.4), down: alpha(token('--down'), 0.4) }
  return { time: row.time, value: row.volume, color: row.close >= row.open ? volumeTone.up : volumeTone.down }
}
const latestRange = (length) => ({ from: Math.max(0, length - 120), to: length + 4 })

function applyRange(state, range, isCurrent) {
  const request = ++state.rangeRequest
  state.chart.timeScale().setVisibleLogicalRange(range)
  // Autoscale can widen price labels and shrink the time axis by a few pixels.
  // Reapply once after layout, without letting an old request move a new chart.
  requestAnimationFrame(() => requestAnimationFrame(() => {
    if (isCurrent() && state.rangeRequest === request) state.chart.timeScale().setVisibleLogicalRange(range)
  }))
}

export function ChartPeriods({ value, onChange, periods, label }) {
  return <div className="trend-chart-period" role="group" aria-label={label}>
    {periods.map((period) => <button key={period} type="button" aria-pressed={period === value}
      className={period === value ? 'on' : ''} onClick={() => onChange(period)}>{period === '1D' ? '日K' : period}</button>)}
  </div>
}

const TrendChart = memo(function TrendChart({ data, instrumentKey, stop, stopLabel = '参考止损', referenceLabel = '入选日', config, timeframe = '60F', resetView = 0, focusSignal = 0, initialSignalDate }) {
  const host = useRef(null)
  const api = useRef(null)
  const frames = useRef(null)
  const lastReset = useRef(resetView)
  const lastFocus = useRef(focusSignal)
  const [hover, setHover] = useState(null)
  const rows = useMemo(() => chartRows(data), [data])
  const probes = useMemo(() => timeframe === '30F' && config?.selection_mode === 'tracking' ? probeEvents(rows) : [],
    [rows, timeframe, config?.selection_mode])
  const markers = useMemo(() => chartMarkers(rows, config?.selection_mode, timeframe, config?.fresh_reversal, referenceLabel, config?.release_label, config?.show_replay_watches, probes),
    [rows, config?.selection_mode, timeframe, config?.fresh_reversal, referenceLabel, config?.release_label, config?.show_replay_watches, probes])
  const watches = useMemo(() => {
    const byTime = new Map()
    for (const { time, text } of markers) {
      if (!byTime.has(time)) byTime.set(time, [])
      byTime.get(time).push(text)
    }
    return [...byTime.entries()].reverse()
  }, [markers])

  // The canvas and series live for this component's lifetime, not per response.
  useEffect(() => {
    const chrome = chartChrome()
    const container = host.current
    const chart = createChart(container, {
      layout: { ...chrome.layout, fontFamily: 'Segoe UI, Microsoft YaHei, sans-serif', panes: { separatorColor: token('--chart-border') } },
      grid: chrome.grid,
      crosshair: { ...chrome.crosshair, mode: CrosshairMode.Normal },
      kineticScroll: { mouse: true, touch: true },
      handleScroll: { mouseWheel: true, pressedMouseMove: true, horzTouchDrag: true, vertTouchDrag: false },
      handleScale: { mouseWheel: true, pinch: true, axisPressedMouseMove: true, axisDoubleClickReset: true },
      rightPriceScale: chrome.rightPriceScale,
      timeScale: { ...chrome.timeScale, rightOffset: 4, barSpacing: 8, minBarSpacing: .1, lockVisibleTimeRangeOnResize: true },
    })
    const up = token('--up'), down = token('--down')
    const candles = chart.addSeries(CandlestickSeries, { upColor: up, downColor: down, wickUpColor: up, wickDownColor: down, borderVisible: false })
    const fast = chart.addSeries(LineSeries, { color: token('--ma-fast'), lineWidth: 2, priceLineVisible: false, lastValueVisible: false })
    const quick = chart.addSeries(LineSeries, { color: token('--ma-quick'), lineWidth: 1, priceLineVisible: false, lastValueVisible: false })
    const slow = chart.addSeries(LineSeries, { color: token('--ma-slow'), lineWidth: 2, priceLineVisible: false, lastValueVisible: false })
    const volume = chart.addSeries(HistogramSeries, { priceFormat: { type: 'volume' }, priceLineVisible: false, lastValueVisible: false }, 1)
    const markers = createSeriesMarkers(candles, [])
    chart.panes()[0].setStretchFactor(4)
    chart.panes()[1].setStretchFactor(1)
    const state = { chart, candles, quick, fast, slow, volume, markers, rows: [], byTime: new Map(), views: boundedCache(20), key: '', priceLine: null, shown: null, pending: null, hoverTime: null, rangeRequest: 0 }
    api.current = state
    const move = (param) => {
      state.hoverTime = state.byTime.has(param.time) ? param.time : null
      state.pending = state.byTime.get(state.hoverTime) || state.rows.at(-1) || null
      if (state.pending === state.shown || frames.current != null) return
      frames.current = requestAnimationFrame(() => {
        frames.current = null
        if (state.pending !== state.shown) {
          state.shown = state.pending
          setHover({ key: state.key, row: state.shown })
        }
      })
    }
    chart.subscribeCrosshairMove(move)
    // Defer canvas writes until the chart's own resize observers finish this frame.
    let resizeFrame
    const observer = new ResizeObserver(([{ contentRect: { width, height } }]) => {
      cancelAnimationFrame(resizeFrame)
      if (width > 0 && height > 0) {
        resizeFrame = requestAnimationFrame(() => chart.resize(width, height, true))
      }
    })
    observer.observe(container)
    return () => {
      observer.disconnect()
      cancelAnimationFrame(resizeFrame)
      if (frames.current != null) cancelAnimationFrame(frames.current)
      frames.current = null
      chart.unsubscribeCrosshairMove(move)
      markers.detach()
      chart.remove()
      api.current = null
    }
  }, [])

  useEffect(() => {
    const state = api.current
    state.rangeRequest += 1
    const range = state.chart.timeScale().getVisibleLogicalRange()
    if (state.key && state.rows.length && range) state.views.set(state.key, captureView(state.rows, range))
    const changed = state.key !== instrumentKey
    const previous = changed ? [] : state.rows
    const plan = seriesUpdate(previous, rows)
    if (plan.type === 'replace') {
      state.candles.setData(rows.map(candle))
      state.fast.setData(rows.map((r) => average(r, 'ma13')))
      state.quick.setData(rows.map((r) => average(r, 'ma8')))
      state.slow.setData(rows.map((r) => average(r, 'ma21')))
      state.volume.setData(rows.map(turnover))
    } else if (plan.type === 'update') {
      for (const row of rows.slice(plan.from)) {
        state.candles.update(candle(row))
        state.fast.update(average(row, 'ma13'))
        state.quick.update(average(row, 'ma8'))
        state.slow.update(average(row, 'ma21'))
        state.volume.update(turnover(row))
      }
    }
    state.key = instrumentKey
    state.rows = rows
    state.byTime = new Map(rows.map((r) => [r.time, r]))
    if (changed) state.hoverTime = null
    state.shown = state.byTime.get(state.hoverTime) || rows.at(-1) || null
    state.pending = state.shown
    setHover({ key: instrumentKey, row: state.shown })
    if (rows.length) {
      const saved = restoreView(rows, state.views.get(instrumentKey))
      const initial = initialSignalDate ? trackingWindow(rows, initialSignalDate)
        : timeframe === '1D' ? { from: 0, to: rows.length + 4 }
          : config?.selection_mode === 'tracking' ? trackingWindow(rows) : latestRange(rows.length)
      applyRange(state, saved || initial, () => api.current === state)
    }
    if (changed) state.candles.priceScale().applyOptions({ autoScale: true })
  }, [rows, instrumentKey, config?.selection_mode, timeframe, initialSignalDate])

  useEffect(() => {
    api.current.chart.applyOptions({
      timeScale: { timeVisible: timeframe !== '1D', secondsVisible: false, minBarSpacing: timeframe === '1D' ? .1 : 2, tickMarkFormatter: (time) => timeLabel(time, timeframe) },
      localization: { timeFormatter: (time) => timeLabel(time, timeframe) },
    })
  }, [timeframe])

  useEffect(() => {
    api.current.markers.setMarkers(markers)
  }, [markers])

  useEffect(() => {
    const state = api.current
    if (state.priceLine) { state.candles.removePriceLine(state.priceLine); state.priceLine = null }
    if (rows.length && stop > 0) state.priceLine = state.candles.createPriceLine({ price: stop, color: config?.selection_mode === 'tracking' ? token('--ma-fast') : token('--danger'), lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: stopLabel })
  }, [stop, stopLabel, rows.length, config?.selection_mode])

  useEffect(() => {
    if (initialSignalDate && lastReset.current === resetView) return
    lastReset.current = resetView
    const state = api.current
    state.rangeRequest += 1
    if (state.rows.length) {
      state.chart.clearCrosshairPosition()
      state.hoverTime = null
      state.shown = state.pending = state.rows.at(-1)
      setHover({ key: state.key, row: state.shown })
      applyRange(state, latestRange(state.rows.length), () => api.current === state)
      state.candles.priceScale().applyOptions({ autoScale: true })
    }
  }, [resetView, initialSignalDate])

  useEffect(() => {
    if (initialSignalDate && lastFocus.current === focusSignal) return
    lastFocus.current = focusSignal
    if (focusSignal && rows.length) {
      api.current.rangeRequest += 1
      const state = api.current
      applyRange(state, trackingWindow(rows, initialSignalDate), () => api.current === state)
      api.current.candles.priceScale().applyOptions({ autoScale: true })
    }
  }, [focusSignal, rows, initialSignalDate])

  const active = hover?.key === instrumentKey ? hover.row : rows.at(-1)
  const activeIndex = active ? rows.indexOf(active) : -1
  function seekBar(event) {
    if (!rows.length || event.altKey || event.ctrlKey || event.metaKey) return
    const positions = {
      ArrowDown: activeIndex - 1, ArrowLeft: activeIndex - 1,
      ArrowUp: activeIndex + 1, ArrowRight: activeIndex + 1,
      Home: 0, End: rows.length - 1,
    }
    if (!Object.hasOwn(positions, event.key)) return
    event.preventDefault()
    locateBar(Math.max(0, Math.min(rows.length - 1, positions[event.key])))
  }
  function locateBar(index) {
    const row = rows[index]
    const state = api.current
    const range = state.chart.timeScale().getVisibleLogicalRange()
    if (range && (index < range.from || index > range.to)) {
      const span = range.to - range.from
      const from = Math.max(0, Math.min(index - span / 2, rows.length + 4 - span))
      applyRange(state, { from, to: from + span }, () => api.current === state)
    }
    state.hoverTime = row.time
    state.shown = state.pending = row
    state.chart.setCrosshairPosition(row.close, row.time, state.candles)
    setHover({ key: instrumentKey, row })
  }
  const showDays = (count) => {
    const state = api.current
    if (state.rows.length) {
      const range = { from: Math.max(0, state.rows.length - count), to: state.rows.length + 4 }
      state.candles.priceScale().applyOptions({ autoScale: true })
      applyRange(state, range, () => api.current === state)
    }
  }
  return <>
    {timeframe === '60F' && isReleaseMode(config?.selection_mode) && watches.length > 0 &&
      <label className="trend-history-range">定位策略信号 <select aria-label="定位历史60F信号" value="" onChange={(e) => {
        const index = rows.findIndex((row) => row.time === Number(e.target.value))
        const state = api.current
        if (state && index >= 0) applyRange(state, { from: Math.max(0, index - 40), to: index + 12 }, () => api.current === state)
      }}>
        <option value="">选择信号时间</option>
        {watches.map(([time, labels]) => <option key={time} value={time}>
          {timeLabel(time, timeframe)} · {labels.join(' / ')}
        </option>)}
      </select></label>}
    {timeframe === '1D' && <div className="trend-history-range" role="group" aria-label="日K历史范围"><span>日K · 近5年可用历史</span><button onClick={() => showDays(63)}>近3月</button><button onClick={() => showDays(252)}>近1年</button><button onClick={() => showDays(rows.length)}>近5年</button></div>}
    <div className="trend-chart-legend">
      <span className="trend-legend-quick">M8{Number.isFinite(active?.ma8) ? ` · ${active.ma8.toFixed(2)}` : ''}</span><span className="trend-legend-fast">M13{Number.isFinite(active?.ma13) ? ` · ${active.ma13.toFixed(2)}` : ''}</span><span className="trend-legend-slow">M21{Number.isFinite(active?.ma21) ? ` · ${active.ma21.toFixed(2)}` : ''}</span>
      {config?.selection_mode === 'mtf' && active?.trend_state && <span>60F背景：{active.trend_state}</span>}
      {config?.selection_mode !== 'tracking' && active && opportunityFor(active).key !== 'unknown' && <OpportunityBadge value={active} />}
      {config?.selection_mode !== 'tracking' && active?.parent_trend_label && <span>母趋势：{active.parent_trend_label}{active.parent_pullback_bars > 0 ? ` · 回调${active.parent_pullback_bars}根日K` : ''}{active.local_trigger_label ? ` · ${active.local_trigger_label}` : ''}</span>}
      {active && <span className="trend-ohlc"><time>{timeLabel(active.time, timeframe)}</time><span>开 {active.open.toFixed(2)}</span><span>高 {active.high.toFixed(2)}</span><span>低 {active.low.toFixed(2)}</span><span>收 {active.close.toFixed(2)}</span></span>}
      {active?.startup_count > 0 && ['early', 'dual'].includes(config?.selection_mode) && <span className="trend-legend-fast">{active.pattern_label || ''} · {active.setup_phase === 'pullback_resume' ? '回调再起，本轮' : '本段'}第 {active.startup_count} 阳 / {active.startup_age} 根K线</span>}
    </div>
    {isReleaseMode(config?.selection_mode) && timeframe === '1D' ? <div className="trend-signal-legend">切换到 60F 可查看本版观察与入场候选</div> :
      config?.selection_mode !== 'tracking' && <div className="trend-signal-legend" aria-label="信号类型图例"><OpportunityBadge value="trend_pullback" /><OpportunityBadge value="base_rebound" /><span>{isReleaseMode(config?.selection_mode) ? '圆点为观察 · 方块为盘后入场候选 · 箭头为全池回测买卖' : '箭头 / 方块为确认 · 圆点为观察 · 灰色为起势背景'}</span></div>}
    <div ref={host} className="trend-chart"
      role={rows.length ? 'slider' : 'img'} tabIndex={rows.length ? 0 : undefined}
      aria-label={`${timeframe === '1D' ? '日K' : timeframe === '30F' ? '30分钟K线' : '60分钟K线'}、均线及成交量，可拖动缩放，左右键逐根查看`}
      aria-valuemin={rows.length ? 1 : undefined} aria-valuemax={rows.length || undefined}
      aria-valuenow={activeIndex >= 0 ? activeIndex + 1 : undefined}
      aria-valuetext={active && `${timeLabel(active.time, timeframe)}，开 ${active.open.toFixed(2)}，高 ${active.high.toFixed(2)}，低 ${active.low.toFixed(2)}，收 ${active.close.toFixed(2)}，成交量 ${active.volume?.toLocaleString('zh-CN') ?? '暂无'}`}
      onKeyDown={seekBar} />
    {probes.length > 0 && <ol className="trend-probe-events" aria-label="30F 事件顺序">
      {probes.map(({ order, time, rowIndex, label }) => {
        const description = `${timeLabel(time, timeframe)} ${label}`
        return <li key={time}>
          <button type="button" aria-label={`定位到 ${description}`} onClick={() => locateBar(rowIndex)}>
            <span>{order} ·</span> {description}
          </button>
        </li>
      })}
    </ol>}
    <div className="trend-chart-help">左右键逐根查看 · Home / End 跳至首尾</div>
  </>
})

export default TrendChart

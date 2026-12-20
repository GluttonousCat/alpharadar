import { useEffect, useId, useRef, useState } from 'react'
import { platformApi } from '../platformApi'
import TrendChart from './TrendChart'
import { probeFilters, probeStates } from './intradayViews'

function ProbeChart({ event, runId }) {
  const [result, setResult] = useState(null)
  useEffect(() => {
    const controller = new AbortController()
    platformApi.halfProbeChart(event.ts_code, runId, event.at, { signal: controller.signal })
      .then(value => { if (!controller.signal.aborted) setResult(value) })
      .catch(error => { if (!controller.signal.aborted) setResult({ issue: error.message }) })
    return () => controller.abort()
  }, [runId, event.ts_code, event.at])
  if (!result || result.issue) return <p>{result?.issue || '读取 30F 走势…'}</p>
  return <div className="trend-chart-viewport"><TrendChart data={result.data} instrumentKey={runId + event.ts_code + event.at}
    config={result.config} timeframe="30F" stop={event.stop} stopLabel="局部防守" focusSignal={1} /></div>
}

const marketLabels = { improving: '普遍上攻', recovery: '回暖延续', stress: '市场普跌', neutral: '常态', insufficient: '覆盖不足' }
const pauseReasons = {
  systemic_selloff: '确认时市场普跌', market_coverage: '当时市场数据覆盖不足',
  unknown_policy: '缺少有效的盘前风险预算', zero_exposure: '组合仓位上限为零',
}

function ProbeCard({ row: r, runId, open, onToggle }) {
  const button = useRef(null)
  const chart = useRef(null)
  const chartId = useId()
  const subject = `${r.name} ${r.ts_code} · ${r.at.slice(11, 16)} 上试`
  const action = open ? '收起走势' : '查看 30F 走势'
  useEffect(() => {
    if (open) {
      chart.current.focus({ preventScroll: true })
      chart.current.scrollIntoView({ block: 'start' })
    }
  }, [open])
  function toggle() {
    onToggle()
    if (open) {
      button.current.focus({ preventScroll: true })
      button.current.scrollIntoView({ block: 'center' })
    }
  }
  return <>
    <article>
      <b>{r.name} <small>{r.ts_code}</small></b>
      <strong>{probeStates[r.state]}</strong>
      <span>{r.at.slice(11, 16)} 上试 · 量比 {r.volume_ratio.toFixed(2)}× · 阻力 {r.resistance}</span>
      {r.price != null && <span>{r.confirmed_at.slice(11, 16)} 收盘突破 {r.price}{r.confirmation_ratio != null && ` · 量比 ${r.confirmation_ratio.toFixed(2)}×`}</span>}
      {r.invalidated_at && <span className="probe-danger">{r.invalidated_at.slice(11, 16)} 跌破防守</span>}
      {r.pause_reason && <span>暂停原因 · {pauseReasons[r.pause_reason] || '风控约束'}</span>}
      {r.price != null && <div className="probe-risk">
        <span>防守 {r.stop}</span><span className={r.state === 'risk' ? 'probe-danger' : ''}>风险 {r.risk_pct}%</span><span>上限 {r.risk_limit_pct}%</span>
      </div>}
      {r.market_state && <span>确认时市况 · {marketLabels[r.market_state]}</span>}
      {r.sizing_basis === 'cautious_probe' && r.trial_at_confirmation_pct > 0 && <span>防守期 · 使用小额试仓预算</span>}
      {r.state === 'trial' ? <span className="probe-estimate">观察估算 · 首笔上限 <span>{r.position_pct}% 净值</span></span>
        : r.trial_at_confirmation_pct > 0 && <span className="probe-estimate">观察估算 · 当时首笔上限 <span>{r.trial_at_confirmation_pct}% 净值</span></span>}
      <button ref={button} className="trend-chart-reset" aria-label={`${action} · ${subject}`}
        aria-expanded={open} aria-controls={open ? chartId : undefined} onClick={toggle}>{action}</button>
    </article>
    {open && <section ref={chart} id={chartId} tabIndex={-1} className="probe-chart" aria-label={`30F 走势 · ${subject}`}>
      <header><b>30F 走势 · {r.name} {r.ts_code} · <time dateTime={r.at}>{r.at.slice(11, 16)} 上试</time></b>
        <button className="trend-chart-reset" aria-label={`返回该股并收起走势 · ${subject}`} onClick={toggle}>返回该股</button>
      </header>
      <ProbeChart key={runId} event={r} runId={runId} />
    </section>}
  </>
}

export default function HalfProbeList({ report, rows, filter, onFilterChange }) {
  const [count, setCount] = useState(12)
  const [selection, setSelection] = useState('')
  const reading = report.market_tape?.[report.as_of]
  // 搜索移除选中事件后，清空搜索不能自动重开图表并抢走输入焦点。
  useEffect(() => {
    if (selection && !rows.slice(0, count).some(r => r.ts_code + r.at === selection)) setSelection('')
  }, [selection, rows, count])
  return <section className="half-probes"><header><h3>30F 提前观察</h3>
    <small>{report.historical_replay && '历史回放 · '}{report.as_of.slice(0, 16)} · 覆盖 {report.covered}/{report.universe} 只</small>
    <select aria-label="30F观察状态" value={filter} onChange={e => { onFilterChange(e.target.value); setCount(12); setSelection('') }}>
      {Object.entries(probeFilters).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
    </select></header>
    <p>{reading ? <>市场参与度 · {marketLabels[reading.state]}{reading.advance_pct != null && ` · 较前收上涨 ${reading.advance_pct}% · 本半小时收阳 ${reading.positive_bar_pct}%`}。</> : '本轮沿用前一交易日市况。'}
      {report.probe_policy_revision === 'stock-led-v2' && '个股放量突破并守住支撑后确认。首笔上限为观察估算，正式订单见盘后筛选。'}</p>
    <div className="half-probe-grid">{rows.slice(0, count).map(r => {
      const key = r.ts_code + r.at
      return <ProbeCard key={key} row={r} runId={report.run_id} open={selection === key}
        onToggle={() => setSelection(selection === key ? '' : key)} />
    })}</div>
    {!rows.length && <small>本轮没有符合条件的记录</small>}
    {count < rows.length && <button onClick={() => setCount(count + 24)}>显示更多 30F 观察（共 {rows.length} 条）</button>}
  </section>
}

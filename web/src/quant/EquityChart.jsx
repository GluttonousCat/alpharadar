import { useEffect, useId, useRef, useState } from 'react'
import { createChart, LineSeries } from 'lightweight-charts'
import { chartChrome, token } from '../lib/theme'

const benchmarks = [
  { code: '000852.SH', label: '中证1000', color: '--ma-slow' },
  { code: '000300.SH', label: '沪深300', color: '--violet' },
]
const columns = ['日期', '策略', ...benchmarks.map(({ label }) => label), '策略减沪深300']
const formatNav = new Intl.NumberFormat('zh-CN', { minimumFractionDigits: 4, maximumFractionDigits: 10, useGrouping: false })

function dailyValues(point, initialCash) {
  const strategy = point.equity / initialCash
  const [smallCap, largeCap] = benchmarks.map(({ code }) => point.benchmarks?.[code])
  return [point.date, strategy, smallCap, largeCap, largeCap == null ? null : strategy - largeCap]
}

function DisplayValue({ value }) {
  if (Number.isFinite(value)) return <data value={value}>{formatNav.format(value)}</data>
  return typeof value === 'string' ? value : '无数据'
}

export default function EquityChart({ data, initialCash }) {
  const host = useRef(null)
  const hintId = useId()
  const [dayIndex, setDayIndex] = useState(0)
  useEffect(() => {
    if (!host.current || !data?.length) return
    const chrome = chartChrome()
    const chart = createChart(host.current, {
      height: 340, width: host.current.clientWidth,
      ...chrome,
      timeScale: { ...chrome.timeScale, timeVisible: false },
    })
    const nav = chart.addSeries(LineSeries, { color: token('--ma-fast'), lineWidth: 2, title: '策略', priceFormat: { type: 'price', precision: 3, minMove: .001 } })
    nav.setData(data.map((p) => ({ time: p.date, value: p.equity / initialCash })))
    for (const { code, label, color } of benchmarks) {
      const line = chart.addSeries(LineSeries, { color: token(color), lineWidth: 1, lineStyle: 2, title: label, priceFormat: { type: 'price', precision: 3, minMove: .001 } })
      line.setData(data.map((p) => p.benchmarks?.[code] == null ? { time: p.date } : { time: p.date, value: p.benchmarks[code] }))
    }
    chart.timeScale().fitContent()
    const observer = new ResizeObserver(([entry]) => chart.applyOptions({ width: entry.contentRect.width }))
    observer.observe(host.current)
    return () => { observer.disconnect(); chart.remove() }
  }, [data, initialCash])
  if (!data?.length) return <p className="quant-caption">暂无逐日净值数据。</p>
  const last = data.length - 1
  const current = Math.min(dayIndex, last)
  const onKeyDown = (event) => {
    if (event.target !== event.currentTarget) return
    const steps = { ArrowLeft: current - 1, ArrowRight: current + 1, Home: 0, End: last }
    if (!Object.hasOwn(steps, event.key)) return
    event.preventDefault()
    setDayIndex(Math.max(0, Math.min(last, steps[event.key])))
  }
  return <>
    <p className="quant-caption" id={hintId}>图表聚焦后，按左右方向键逐日查看，Home 和 End 跳至首日或末日。</p>
    <div ref={host} className="quant-chart" role="group" tabIndex={0} onKeyDown={onKeyDown}
      aria-label="策略净值、中证1000和沪深300基准净值曲线" aria-describedby={hintId} />
    <dl className="quant-equity-readout" aria-live="polite" aria-atomic="true">
      {dailyValues(data[current], initialCash).map((value, i) => <div key={columns[i]}>
        <dt>{columns[i]}</dt><dd><DisplayValue value={value} /></dd>
      </div>)}
    </dl>
    <details className="quant-equity-details">
      <summary>逐日明细</summary>
      <div className="quant-scroll" role="region" tabIndex={0} aria-label="逐日净值表格">
        <table className="quant-table" aria-label="逐日净值">
          <thead><tr>{columns.map((label) => <th key={label} scope="col">{label}</th>)}</tr></thead>
          <tbody>{data.map((point, index) => {
            const [date, ...values] = dailyValues(point, initialCash)
            return <tr key={date} aria-current={index === current ? 'date' : undefined}>
              <th scope="row">{date}</th>{values.map((value, i) => <td key={columns[i + 1]}><DisplayValue value={value} /></td>)}
            </tr>
          })}</tbody>
        </table>
      </div>
    </details>
  </>
}

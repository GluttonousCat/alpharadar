import { useEffect, useRef } from 'react'
import { createChart, ColorType, LineSeries } from 'lightweight-charts'
import { compactNum, parseNum } from './resultData'
import { chartChrome } from '../lib/theme'

export default function LineChart({ spec }) {
  const ref = useRef(null)
  // During streaming the parent rebuilds the spec object on every render; key by content to avoid chart rebuilds
  const key = JSON.stringify([spec.kind, spec.times, spec.metrics.map((m) => m.col)])
  const specRef = useRef(spec)
  specRef.current = spec

  useEffect(() => {
    const el = ref.current
    if (!el) return undefined
    const s = specRef.current
    const chrome = chartChrome()
    const chart = createChart(el, {
      ...chrome,
      layout: {
        ...chrome.layout,
        background: { type: ColorType.Solid, color: 'transparent' },
        fontFamily: "'PingFang SC', 'Segoe UI', system-ui, sans-serif",
        fontSize: 11,
      },
      // Follow the container: a sidebar collapse changes its width without a window resize.
      autoSize: true,
      localization: { priceFormatter: compactNum },
    })
    for (const m of s.metrics) {
      const series = chart.addSeries(LineSeries, {
        color: m.color, lineWidth: 2, pointMarkersVisible: s.times.length <= 16,
      })
      series.setData(
        s.times
          .map((t) => ({ time: t, value: parseNum(s.rowAt(t)?.[m.col]) }))
          .filter((p) => p.value !== null)
      )
    }
    chart.timeScale().fitContent()
    return () => chart.remove()
  }, [key])

  const latest = spec.times[spec.times.length - 1]
  return (
    <>
      <div className="chart-legend">
        {spec.metrics.map((m) => (
          <span key={m.col} className="legend-item">
            <span className="legend-dot" style={{ background: m.color }} />
            {m.label}
            <b className="legend-val">{compactNum(parseNum(spec.rowAt(latest)?.[m.col]))}</b>
          </span>
        ))}
        <span className="legend-time">{latest}</span>
      </div>
      <div ref={ref} className="chart-canvas" />
    </>
  )
}

import { COL_LABELS, fmtDateCol, parseNum } from './resultData.js'
import { numericColumn } from './resultPresentation.js'

// Pure table/summary helpers for chart results: the same data the chart plots,
// rendered as readable and copyable rows.

const DATE_COLS = ['trade_date', 'end_date', 'ann_date']
const NAME_COLS = ['stock_name', 'name']

export function fmtCell(v) {
  if (v === null || v === undefined || v === '') return '—'
  const n = parseNum(v)
  if (n !== null) {
    if (Math.abs(n) >= 1000) return n.toLocaleString('zh-CN', { maximumFractionDigits: 2 })
    return String(parseFloat(n.toFixed(4))) // strip floating-point trailing noise
  }
  return String(v)
}

export function formatCell(col, v) {
  return DATE_COLS.includes(col) ? fmtDateCol(col, v) : fmtCell(v)
}

function chartDateCol(tb, spec) {
  if (spec.dateCol) return spec.dateCol
  const cols = tb.columns || []
  return cols.find((c) => DATE_COLS.includes(c)) || (spec.kind === 'line' ? 'trade_date' : 'end_date')
}

export function dataScopeText(tb) {
  const n = tb.data?.length || 0
  const cols = tb.columns?.length || 0
  if (!n || !cols) return ''
  const suffix = tb.rows > n ? `，接口共 ${tb.rows} 行，此处显示前 ${n} 行` : ''
  return `口径：接口返回的完整数据，${n} 行 × ${cols} 列，按原顺序${suffix}。`
}

export function chartScopeText(tb, spec) {
  if (!spec) return ''
  if (spec.kind === 'line' || spec.kind === 'period') {
    if (!spec.times.length) return ''
    const dateCol = chartDateCol(tb, spec)
    const periods = new Set((tb.data || []).map((r) => String(r[dateCol] ?? '').slice(0, 10))
      .filter((t) => /^\d{4}-\d{2}-\d{2}$/.test(t))).size
    const suffix = spec.annualOnly ? `，仅取年报（原始 ${periods} 个报告期）` : ''
    return `口径：仅含图中展示的 ${spec.times.length} 行，按${COL_LABELS[dateCol] || dateCol}升序${suffix}。`
  }
  if (!spec.rows.length) return ''
  const suffix = spec.omitted > 0 ? `，共 ${spec.rows.length + spec.omitted} 项` : ''
  return `口径：仅含图中展示的 ${spec.rows.length} 行，按${spec.metric.label}降序${suffix}。`
}

export function longTextColumns(columns, rows) {
  return new Set(columns.filter((c) => !numericColumn(c, rows)
    && rows.some((r) => Array.from(formatCell(c, r[c])).length > 24)))
}

// Rows and columns mirror what the chart actually displays (sorted times / top bars).
export function chartTable(tb, spec) {
  if (spec.kind === 'line' || spec.kind === 'period') {
    const dateCol = chartDateCol(tb, spec)
    const columns = [dateCol, ...spec.metrics.map((m) => m.col)]
    const rows = spec.times.map((t) => {
      const row = spec.rowAt(t) || {}
      return { ...row, [dateCol]: t }
    })
    return { columns, rows }
  }
  const cols = (tb.columns || []).filter((c) => c !== 'ts_code')
  const nameCol = NAME_COLS.find((c) => cols.includes(c)) || 'name'
  const metricCol = cols.find((c) => c !== nameCol && (COL_LABELS[c] || c) === spec.metric.label)
    || cols.find((c) => c !== nameCol && parseNum(tb.data?.[0]?.[c]) !== null)
    || 'value'
  return {
    columns: [nameCol, metricCol],
    rows: spec.rows.map((r) => ({ [nameCol]: r.label, [metricCol]: r.value, source: r.source })),
  }
}

export function tableTsv(table) {
  const clean = (v) => String(v ?? '').replace(/[\t\r\n]+/g, ' ')
  const lines = [table.columns.map((c) => clean(COL_LABELS[c] || c)).join('\t')]
  for (const row of table.rows) {
    lines.push(table.columns.map((c) => clean(formatCell(c, row[c]))).join('\t'))
  }
  return lines.join('\n')
}

// Factual summary under the chart: latest / range high / range low, or bar extremes.
// No performance or forecast claims.
export function chartSummary(tb, spec) {
  if (spec.kind === 'line' || spec.kind === 'period') {
    const dateCol = chartDateCol(tb, spec)
    const lines = []
    for (const metric of spec.metrics) {
      let latest = null
      let high = null
      let low = null
      for (const t of spec.times) {
        const v = parseNum(spec.rowAt(t)?.[metric.col])
        if (v === null) continue
        if (!latest || t >= latest.t) latest = { t, v }
        if (!high || v > high.v) high = { t, v }
        if (!low || v < low.v) low = { t, v }
      }
      if (!latest) continue
      const at = (p) => `${fmtCell(p.v)}（${fmtDateCol(dateCol, p.t)}）`
      lines.push(`${metric.label} 最新 ${at(latest)} · 区间最高 ${at(high)} · 区间最低 ${at(low)}`)
    }
    return lines
  }
  if (!spec.rows.length) return []
  let high = spec.rows[0]
  let low = spec.rows[0]
  for (const r of spec.rows) {
    if (r.value > high.value) high = r
    if (r.value < low.value) low = r
  }
  const suffix = spec.omitted > 0 ? `（仅统计图中展示的 ${spec.rows.length} 项）` : ''
  return [`${spec.metric.label} 最高：${high.label} ${fmtCell(high.value)} · 最低：${low.label} ${fmtCell(low.value)}${suffix}`]
}

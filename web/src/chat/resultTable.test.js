import { test } from 'node:test'
import assert from 'node:assert/strict'
import { buildChartSpec } from './resultData.js'
import { chartSummary, chartTable, tableTsv } from './resultTable.js'
import { dataScopeText, chartScopeText, longTextColumns } from './resultTable.js'

test('data scope reports full shape, original order, truncation and empty results', () => {
  const tb = { columns: ['name', 'value'], data: [{ name: '甲', value: 1 }] }
  assert.equal(dataScopeText(tb), '口径：接口返回的完整数据，1 行 × 2 列，按原顺序。')
  assert.equal(dataScopeText({ ...tb, rows: 10 }), '口径：接口返回的完整数据，1 行 × 2 列，按原顺序，接口共 10 行，此处显示前 1 行。')
  assert.equal(dataScopeText({ columns: [], data: tb.data }), '')
  assert.equal(dataScopeText({ columns: tb.columns, data: [] }), '')
})

test('line and period scopes use the selected date column before input column order', () => {
  const tb = { columns: ['trade_date', 'ann_date', 'end_date', 'value'], data: [
    { trade_date: '2026-01-01', ann_date: '2025-04-01', end_date: '2024-12-31', value: 1 },
    { trade_date: '2026-01-02', ann_date: '2026-04-01', end_date: '2025-12-31', value: 2 },
  ] }
  const spec = buildChartSpec(tb.columns, tb.data)
  assert.equal(spec.dateCol, 'end_date')
  assert.equal(chartTable(tb, spec).columns[0], 'end_date')
  assert.match(chartSummary(tb, spec)[0], /2025 年报/)
  assert.equal(chartScopeText(tb, spec), '口径：仅含图中展示的 2 行，按报告期升序。')
  const line = { columns: ['trade_date', 'value'], data: tb.data }
  assert.equal(chartScopeText(line, buildChartSpec(line.columns, line.data)), '口径：仅含图中展示的 2 行，按交易日升序。')
  const announcement = { columns: ['ann_date', 'value'], data: tb.data }
  assert.equal(chartScopeText(announcement, buildChartSpec(announcement.columns, announcement.data)), '口径：仅含图中展示的 2 行，按公告日升序。')
  const { dateCol: _dateCol, ...legacy } = spec
  assert.equal(chartTable(tb, legacy).columns[0], 'trade_date')
  assert.equal(chartScopeText(tb, legacy), '口径：仅含图中展示的 2 行，按交易日升序。')
})

test('annual scope counts unique valid original periods before annual projection', () => {
  const data = Array.from({ length: 24 }, (_, i) => ({ end_date: `${2010 + Math.floor(i / 4)}-${['03-31', '06-30', '09-30', '12-31'][i % 4]}`, value: i }))
  data.push({ ...data[0] }, { end_date: 'invalid', value: 1 })
  const tb = { columns: ['end_date', 'value'], data }
  assert.equal(chartScopeText(tb, buildChartSpec(tb.columns, data)), '口径：仅含图中展示的 6 行，按报告期升序，仅取年报（原始 24 个报告期）。')
})

test('bar scope includes omitted count only when chart projection omits rows', () => {
  const tb = { columns: ['name', 'value'], data: Array.from({ length: 15 }, (_, i) => ({ name: String(i), value: i })) }
  assert.equal(chartScopeText(tb, buildChartSpec(tb.columns, tb.data)), '口径：仅含图中展示的 12 行，按数值降序，共 15 项。')
  tb.data = tb.data.slice(0, 2)
  assert.equal(chartScopeText(tb, buildChartSpec(tb.columns, tb.data)), '口径：仅含图中展示的 2 行，按数值降序。')
  assert.equal(chartScopeText(tb, { kind: 'bar', rows: [] }), '')
  assert.equal(chartScopeText(tb, { kind: 'line', times: [] }), '')
  assert.equal(chartScopeText(tb, null), '')
})

test('long text threshold counts 24 versus 25 Unicode characters including Chinese and non-BMP', () => {
  for (const char of ['a', '文', '😀']) {
    const rows = [{ short: char.repeat(24), long: char.repeat(25) }]
    assert.deepEqual([...longTextColumns(['short', 'long'], rows)], ['long'])
  }
})

test('long numeric columns are excluded and formatted values determine text length', () => {
  const rows = [{ number: '123456789012345678901234567890', code: '123456789012345678901234567890', comment: null }, { comment: '文'.repeat(25) }]
  assert.deepEqual([...longTextColumns(['number', 'code', 'comment'], rows)], ['code', 'comment'])
})

test('TSV always retains complete long text independent of presentation state', () => {
  const text = '完整文本😀'.repeat(30)
  const table = { columns: ['description'], rows: [{ description: text }] }
  assert.equal(tableTsv(table), `description\n${text}`)
})

test('line chart table mirrors the charted times and metrics', () => {
  const rows = [
    { trade_date: '2026-11-17', close: 12.5, vol: 100 },
    { trade_date: '2026-11-15', close: 10, vol: 80 },
    { trade_date: '2026-11-16', close: 11, vol: 90 },
  ]
  const columns = ['trade_date', 'close', 'vol']
  const spec = buildChartSpec(columns, rows)
  const table = chartTable({ columns, data: rows }, spec)
  assert.deepEqual(table.columns, ['trade_date', 'close', 'vol'])
  assert.deepEqual(table.rows.map((r) => r.trade_date), ['2026-11-15', '2026-11-16', '2026-11-17'])
  assert.deepEqual(table.rows.map((r) => r.close), [10, 11, 12.5])
})

test('bar chart table stays sorted like the chart and copies as TSV with headers', () => {
  const rows = [
    { name: 'A', value: 5, ts_code: '600001.SH' },
    { name: 'B', value: 20, ts_code: '000002.SZ' },
    { name: 'C', value: -3, ts_code: '600003.SH' },
  ]
  const columns = ['name', 'value', 'ts_code']
  const spec = buildChartSpec(columns, rows)
  const table = chartTable({ columns, data: rows }, spec)
  assert.deepEqual(table.columns, ['name', 'value'])
  assert.deepEqual(table.rows.map((r) => r.name), ['B', 'A', 'C'])
  assert.strictEqual(table.rows[0].source, rows[1])
  assert.strictEqual(table.rows[1].source, rows[0])
  assert.strictEqual(table.rows[2].source, rows[2])
  const tsv = tableTsv(table)
  assert.deepEqual(tsv.split('\n'), ['股票\t数值', 'B\t20', 'A\t5', 'C\t-3'])
})

test('chart summaries are factual: latest/high/low with dates, or bar extremes', () => {
  const rows = [
    { end_date: '2025-03-31', revenue: 100 },
    { end_date: '2025-06-30', revenue: 250 },
    { end_date: '2025-09-30', revenue: 180 },
  ]
  const columns = ['end_date', 'revenue']
  const spec = buildChartSpec(columns, rows)
  const lines = chartSummary({ columns, data: rows }, spec)
  assert.equal(lines.length, 1)
  assert.match(lines[0], /最新 180（2025 三季报）/)
  assert.match(lines[0], /区间最高 250（2025 中报）/)
  assert.match(lines[0], /区间最低 100（2025 一季报）/)

  const barColumns = ['stock_name', 'pe_ttm']
  const barRows = [{ stock_name: '甲', pe_ttm: 10 }, { stock_name: '乙', pe_ttm: 30 }]
  const barSpec = buildChartSpec(barColumns, barRows)
  const [summary] = chartSummary({ columns: barColumns, data: barRows }, barSpec)
  assert.match(summary, /最高：乙 30/)
  assert.match(summary, /最低：甲 10/)
})

test('period chart with many quarters only tabulates the annual bars the chart shows', () => {
  const rows = []
  for (let year = 2010; year <= 2030; year++) {
    rows.push({ end_date: `${year}-03-31`, revenue: year - 1900 })
    rows.push({ end_date: `${year}-12-31`, revenue: year - 1800 })
  }
  const columns = ['end_date', 'revenue']
  const spec = buildChartSpec(columns, rows)
  assert.equal(spec.annualOnly, true)
  const table = chartTable({ columns, data: rows }, spec)
  assert.equal(table.rows.length, spec.times.length)
  assert.ok(table.rows.every((r) => r.end_date.endsWith('-12-31')))
})

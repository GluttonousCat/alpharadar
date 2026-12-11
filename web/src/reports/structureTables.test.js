import assert from 'node:assert/strict'
import test from 'node:test'
import { forecastKindLabel, hasStructuredForecast, structureGrid, structureTables } from './structureTables.js'

test('ignores missing or empty structured forecasts, including stored v1.0 metadata', () => {
  const legacy = { schema_version: 'v1.0', rating: null, target_price: null, financials: [], revisions: [] }
  const empty = { ...legacy, valuation: { tables: [], findings: [] } }
  assert.equal(hasStructuredForecast(null), false)
  assert.equal(hasStructuredForecast({}), false)
  assert.equal(hasStructuredForecast(legacy), false)
  assert.equal(hasStructuredForecast(empty), false)
  assert.equal(hasStructuredForecast({ ...empty, rating: {}, target_price: { current: null, previous: '', currency: 'HKD' } }), false)
})

test('recognizes each type of structured forecast content on its own', () => {
  const table = { items: [{ series: [{ value_raw: '1.40' }] }] }
  const documents = [
    { rating: { current: 'Buy' } },
    { rating: { previous: 'Hold' } },
    { target_price: { current: 0 } },
    { financials: [table] },
    { revisions: [table] },
    { valuation: { tables: [table] } },
    { valuation: { findings: [{ text: '25x FY27E EPS' }] } },
  ]
  for (const document of documents) {
    assert.equal(hasStructuredForecast(document), true, JSON.stringify(document))
  }
})

test('preserves printed periods and keeps kinds and fiscal periods distinct', () => {
  const actual = { period: 'FY25A', period_key: 'FY2025A', kind: 'actual', value_raw: '(1.00)' }
  const estimate = { period: 'FY26E', period_key: 'FY2026E', kind: 'estimate', value_raw: '1.40' }
  const consensus = { ...estimate, kind: 'consensus', value_raw: '1.35' }
  const previous = { ...estimate, kind: 'previous', value_raw: '1.20' }
  const guidance = { ...estimate, period_source: 'company_guidance', value_raw: '1.30' }
  const quarter = { ...estimate, period_key: 'FY2026Q1E', value_raw: '0.30' }
  const { columns, rows } = structureGrid([
    { metric_raw: 'EPS (HK$)', series: [actual, estimate, consensus, previous, guidance, quarter] },
    { metric_raw: 'Adj. EPS (HK$)', series: [{ ...estimate, value_raw: '1.50' }] },
  ])

  assert.deepEqual(columns.map(col => col.period), ['FY25A', ...Array(5).fill('FY26E')])
  assert.deepEqual(columns.map(col => forecastKindLabel(col.kind)), [
    '实际', '预测', '一致预期', '上次预测', '公司指引', '预测',
  ])
  assert.deepEqual(columns.map(col => rows[0].cells.get(col.key)[0].value_raw), [
    '(1.00)', '1.40', '1.35', '1.20', '1.30', '0.30',
  ])
  assert.equal(rows[1].item.metric_raw, 'Adj. EPS (HK$)')
  assert.equal(rows[1].cells.get(columns[1].key)[0].value_raw, '1.50')
  assert.equal(rows[1].cells.has(columns[0].key), false)
})

test('keeps both sides and their original citations in an adjustment cell', () => {
  const revision = {
    period: '1H26E', period_key: 'FY2026H1E',
    before: { kind: 'previous', value_raw: '1,040' }, after: { kind: 'estimate', value_raw: '1,140' },
    anchors: [{ page: 2, quote: '1,040' }, { page: 2, quote: '1,140' }],
  }
  const { columns, rows } = structureGrid([{ metric_raw: 'Net income', series: [revision] }], true)
  assert.equal(columns.length, 1)
  assert.equal(columns[0].period, '1H26E')
  assert.equal(forecastKindLabel(columns[0].kind), undefined)
  assert.deepEqual(rows[0].cells.get(columns[0].key), [revision])
})

test('keeps multiple cited values for the same row and period', () => {
  const first = { period: 'FY26E', kind: 'estimate', value_raw: '0.00', anchors: [{ page: 1, quote: '0.00' }] }
  const second = { ...first, value_raw: '0.05', anchors: [{ page: 1, quote: '0.05' }] }
  const { columns, rows } = structureGrid([{ series: [first, second] }])
  assert.equal(columns.length, 1)
  assert.deepEqual(rows[0].cells.get(columns[0].key), [first, second])
})

test('keeps each original table separate and supports older documents without valuations', () => {
  const financial = { table: 'p1-b2', role: 'primary' }
  const history = { table: 'p3-b2' }
  const revision = { table: 'p4-b2' }
  const valuation = { table: 'p5-b1' }
  const legacy = { financials: [financial, history], revisions: [revision] }
  const tables = structureTables({ ...legacy, valuation: { tables: [valuation] } })
  assert.deepEqual(tables.map(({ table }) => table), [financial, history, revision, valuation])
  assert.deepEqual(tables.map(({ revision }) => revision), [false, false, true, false])
  assert.deepEqual(structureTables(legacy), tables.slice(0, 3))
  assert.deepEqual(structureTables({}), [])
})

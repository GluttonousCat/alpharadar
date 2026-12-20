import test from 'node:test'
import assert from 'node:assert/strict'
// npm test uses an explicit file list. Include the tracking list cases here.
import './trackingState.test.js'
import { compareStockScores, stockSearchText, meetsDisplayScore, searchStockRows, stockEmptyState, marketJobStage } from './stockList.js'

test('current recommendations include exactly 72 and exclude lower or unavailable scores', () => {
  for (const score of [72, 72.1, 80, '72']) assert.equal(meetsDisplayScore({ score }), true)
  for (const score of [71.999, 60, 0, null, undefined, NaN, Infinity, 'invalid']) assert.equal(meetsDisplayScore({ score }), false)
})

test('intraday ranking follows score, regardless of new-origin status', () => {
  const rows = [
    { ts_code: '600002.SH', score: 65, new_today: true },
    { ts_code: '600003.SH', score: 78, new_today: false },
    { ts_code: '600001.SH', score: 78, new_today: true },
  ]
  assert.deepEqual(rows.filter(() => true).sort(compareStockScores).map((r) => r.ts_code), ['600001.SH', '600003.SH', '600002.SH'])
  assert.equal(rows[0].ts_code, '600002.SH')
})

test('missing or invalid scores stay last; zero is a valid score', () => {
  const rows = [{ ts_code: 'a', score: null }, { ts_code: 'b', score: 0 }, { ts_code: 'c', score: 'bad' }]
  assert.deepEqual(rows.sort(compareStockScores).map((r) => r.ts_code), ['b', 'a', 'c'])
})

test('stock search includes current level-2 industry without using legacy level-1 labels', () => {
  const stock = { ts_code: '000959.SZ', name: '首钢股份', industry: '旧一级行业' }
  const text = stockSearchText(stock, { '000959.SZ': '普钢' })
  assert.ok(text.includes('普钢') && text.includes('000959.SZ') && text.includes('首钢股份'))
  assert.ok(!text.includes('旧一级行业'))
  assert.equal(stockSearchText(stock, {}), '000959.SZ首钢股份')
})

test('intraday search includes every matching hour in report order and preserves missing archives', () => {
  const first = { ts_code: '300001.SZ', name: '甲公司', at: '14:00' }
  const second = { ...first, at: '11:30' }
  const rows = [first, { ts_code: '600001.SH', name: '乙公司' }, second]
  const industries = { '300001.SZ': '通信设备' }
  for (const term of ['甲公司', ' 300001.sz ', '通信设备']) {
    assert.deepEqual(searchStockRows(rows, term, industries), [first, second])
  }
  assert.strictEqual(searchStockRows(rows, ' ', industries), rows)
  assert.equal(searchStockRows(undefined, '查询', industries), undefined)
})

const emptySnapshot = { as_of: '2026-12-17T15:00:00', data: [{ score: 71 }] }
const currentFreshness = { expected_date: '2026-12-17' }
test('empty source during a running job reports recomputation and only the published cutoff', () => {
  const state = stockEmptyState({ snapshot: emptySnapshot, freshness: { expected_date: '2026-12-18', job: { status: 'running', stage: 'snapshot', target: '2026-12-18' } } })
  assert.equal(state.kind, 'recomputing')
  assert.match(state.message, /后台正在重算（重算看板）.*2026-12-17 15:00.*完成后自动刷新/)
  assert.ok(!state.message.includes('2026-12-18'))
})
test('empty source behind the expected date or locally historical reports the previous snapshot', () => {
  for (const options of [{ freshness: { expected_date: '2026-12-18' } }, { freshness: currentFreshness, stale: true }]) {
    assert.equal(stockEmptyState({ snapshot: emptySnapshot, ...options }).kind, 'previous')
  }
})
test('current empty source with no job reports a verified empty snapshot and universe count', () => {
  const state = stockEmptyState({ snapshot: emptySnapshot, freshness: currentFreshness, meta: { universe: 5000 } })
  assert.equal(state.kind, 'empty')
  assert.match(state.message, /最新快照.*扫描股票池 5,000 只/)
})
test('qualifying source filtered to zero keeps filter recovery even while the job runs', () => {
  const state = stockEmptyState({ snapshot: { ...emptySnapshot, data: [{ score: 72 }] }, rows: [], hasFilters: true, freshness: { job: { status: 'running' } } })
  assert.equal(state.kind, 'filtered')
  assert.equal(state.hasFilters, true)
})
test('filters cannot turn an empty source into a filter empty state', () => {
  assert.equal(stockEmptyState({ snapshot: emptySnapshot, hasFilters: true, freshness: currentFreshness }).kind, 'empty')
})
test('no snapshot and nonempty visible rows do not participate in empty messaging', () => {
  assert.equal(stockEmptyState({ snapshot: null, freshness: { job: { status: 'running' } } }).kind, 'none')
  assert.equal(stockEmptyState({ snapshot: emptySnapshot, rows: [{ score: 72 }] }).kind, 'none')
})
test('missing freshness cannot claim that the empty snapshot is latest', () => {
  const state = stockEmptyState({ snapshot: emptySnapshot })
  assert.equal(state.kind, 'previous')
  assert.match(state.message, /是否为最新快照待核实/)
})
test('missing published cutoff never substitutes a target date or crashes', () => {
  const state = stockEmptyState({ snapshot: { data: [] }, freshness: currentFreshness })
  assert.equal(state.kind, 'previous')
  assert.match(state.message, /截止时间接口未返回/)
  assert.ok(!state.message.includes('2026-12-17'))
})
test('market stages share existing progress labels and an unknown-stage fallback', () => {
  assert.equal(marketJobStage('snapshot'), '重算看板')
  assert.equal(marketJobStage('60F'), '补齐60F')
  assert.equal(marketJobStage(undefined), '后台更新中')
})

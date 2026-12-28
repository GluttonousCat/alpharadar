import test from 'node:test'
import assert from 'node:assert/strict'
import { eventSummary, intradayViews, searchSummary } from './intradayViews.js'

const a = { name: '样本甲', ts_code: '600001.SH', new_today: true, score: 80, pattern: 'trend_pullback' }
const b = { name: '样本乙', ts_code: '600002.SH', new_today: true, score: 90, pattern: 'base_rebound' }
const report = {
  data: [a, b, { ...a, new_today: false, ts_code: '600003.SH' }],
  follow_up: [a, b], hourly_watches: [a, a, b], base_confirmations: [b],
  half_probes: { data: [
    { ...a, state: 'watch', at: '10:00', volume_ratio: 2 },
    { ...a, state: 'trial', at: '11:00', volume_ratio: 3 },
    { ...b, state: 'risk', at: '11:00', volume_ratio: 4 },
    { ...a, state: 'expired', at: '09:30' }, { ...b, state: 'missing', at: '09:30' },
  ] },
}

test('盘中跟踪剔除旧版来源后再搜索和计数，同股新版信号仍可查看', () => {
  const mixed = { ...report, follow_up: [
    { ...a, source_version: '60f-resonance-v1.6' }, { ...b, source_version: 'v1.6' },
    { ...a, source_version: '60f-resonance-v2.0' },
  ] }
  assert.deepEqual(intradayViews(mixed).followup.rows, [mixed.follow_up[2]])
  assert.equal(intradayViews(mixed, { query: b.name }).followup.count, '匹配 0 / 本轮 1')
  assert.equal(mixed.follow_up.length, 3)
})

test('空搜索只报当前筛选下的本轮总数，保留原分数、时刻与量比排序', () => {
  const views = intradayViews(report, { query: '  ' })
  for (const { count, rows } of Object.values(views)) assert.equal(count, '本轮 ' + rows.length)
  assert.deepEqual(views.signals.rows, [b, a])
  assert.deepEqual(views.probes.rows.map(r => r.state), ['risk', 'trial', 'watch'])
  assert.equal(report.half_probes.data[0].state, 'watch')
  assert.equal(eventSummary(views.probes.rows), '事件 3 条 · 去重股票 2 只')
})

test('五个标签、搜索摘要与清单同源，按代码匹配并保留本轮分母', () => {
  const views = intradayViews(report, { query: ' 600001.sh ' })
  const summary = searchSummary(views)
  assert.ok(summary.includes('30F 提前观察 匹配 2 / 本轮 3'))
  const totals = { signals: 2, followup: 2, watches: 3, confirmations: 1, probes: 3 }
  for (const [key, { rows, label, count }] of Object.entries(views)) {
    assert.equal(count, `匹配 ${rows.length} / 本轮 ${totals[key]}`)
    assert.ok(summary.includes(label + ' ' + count))
    assert.ok(rows.every(r => r.ts_code === a.ts_code))
  }
  assert.equal(eventSummary(views.probes.rows), '事件 2 条 · 去重股票 1 只')
})

test('状态、行业和机会筛选同步更新，保留全部记录与旧快照语义', () => {
  const options = { query: '电力', industries: { [a.ts_code]: '电力' }, kind: 'base_rebound' }
  for (const [filter, count] of [['all', '3 / 本轮 5'], ['active', '2 / 本轮 2'], ['trial', '1 / 本轮 1'], ['risk', '0 / 本轮 1']]) {
    const views = intradayViews(report, { ...options, filter })
    assert.equal(views.probes.count, '匹配 ' + count)
    assert.equal(views.probes.rows.length, Number(count[0]))
    assert.equal(views.signals.count, '匹配 0 / 本轮 1')
  }
  assert.equal(intradayViews(report, { stage: 'continued' }).signals.rows[0].ts_code, '600003.SH')
  assert.equal(intradayViews({}).watches.rows, undefined)
  assert.equal(intradayViews({}).probes.count, '本轮 0')
})

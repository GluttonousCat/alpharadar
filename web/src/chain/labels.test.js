import test from 'node:test'
import assert from 'node:assert/strict'
import { chainDataScope, evidenceText, memberShareInfo } from './dataDates.js'
import { askLabel, associationLabel, benchmarkLabel, chainMentionLabel, chainMentionValue, marketLabel, metricLabel, reportCountLabel } from './labels.js'

test('metrics keep numeric zero and distinguish all known reasons from legacy missing data', () => {
  const key = 'excess_20d'
  for (const [state, expected] of [
    ['no_constituents', '无成分'], ['insufficient_history', '历史不足'],
    ['not_disclosed', '未披露'], ['benchmark_missing', '基准缺失'],
    ['load_failed', '加载失败，可重试'], ['unknown', '未核实'], [undefined, '未核实'],
    ['ok', '未核实'], ['constructor', '未核实'],
  ]) {
    assert.equal(metricLabel({ metrics_state: state }, key), `—（${expected}）`)
    assert.equal(metricLabel({ metrics: { [key]: null, reasons: { [key]: state } } }, key), `—（${expected}）`)
  }
  assert.equal(metricLabel({ metrics: { [key]: 0 } }, key), '0%')
  assert.equal(metricLabel({ metrics: { [key]: 2 } }, key), '+2%')
  assert.equal(metricLabel({ metrics: { [key]: -2 } }, key), '-2%')
})

test('mention labels and sorting values distinguish failed, unavailable, legacy, and real zero', () => {
  for (const [state, reason] of [['unavailable', '暂不可用'], ['load_failed', '加载失败']]) {
    const node = { chain_mentions: 0, chain_mentions_state: state }
    assert.equal(chainMentionValue(node), null)
    assert.equal(chainMentionLabel(node), reason)
    assert.equal(chainMentionLabel(node, true), `—（${reason}）`)
  }
  assert.equal(chainMentionValue({ chain_mentions: 0, chain_mentions_state: 'ok' }), 0)
  assert.equal(chainMentionLabel({ chain_mentions: 0, chain_mentions_state: 'ok' }), '0 篇')
  assert.equal(chainMentionLabel({ chain_mentions: 0 }), '未核实')
  assert.equal(chainMentionLabel({ chain_mentions: 3 }), '3 篇')
  assert.equal(chainMentionLabel({}), '未核实')
  assert.equal(reportCountLabel(0), '0 篇')
  assert.equal(reportCountLabel(null), '—（未核实）')
})

test('benchmark labels retain known names and unknown codes', () => {
  assert.equal(benchmarkLabel('000300.SH'), '沪深300（000300.SH）')
  assert.equal(benchmarkLabel('399006.SZ'), '399006.SZ')
  assert.equal(benchmarkLabel('constructor'), 'constructor')
  for (const code of [null, undefined, '']) assert.equal(benchmarkLabel(code), '未提供')
})

test('association labels distinguish counts of zero from missing counts', () => {
  assert.equal(associationLabel({ strong_count: 3, medium_count: 6 }), '关联度 强 3 家、中 6 家')
  assert.equal(associationLabel({ strong_count: 0, medium_count: 0 }), '关联度 强 0 家、中 0 家')
  for (const missing of [null, undefined, NaN, Infinity]) {
    assert.equal(associationLabel({ strong_count: missing, medium_count: 6 }), '关联度 待核实')
    assert.equal(associationLabel({ strong_count: 3, medium_count: missing }), '关联度 待核实')
  }
})

const member = { name: '验收公司', ts_code: '600001.SH', mainbz_share: 96.1, mainbz_end_date: '20260630' }

test('member actions keep the recovery locators intact before the segment and share', () => {
  const info = memberShareInfo(member)
  const ask = askLabel(member, '组装', info)
  const market = marketLabel(member, '组装', info)
  assert.ok(ask.startsWith('追问验收公司的位置和最新观点'))
  assert.ok(market.startsWith('在行情中查看验收公司'))
  assert.equal(ask, '追问验收公司的位置和最新观点（600001.SH，组装环节，主营占比 96.1%（报告期 2026-06-30））')
  assert.equal(market, '在行情中查看验收公司（组装环节，主营占比 96.1%（报告期 2026-06-30））')
})

test('missing share remains unverified and a reported zero stays zero', () => {
  for (const label of [askLabel, marketLabel]) {
    for (const mainbz_share of [null, undefined]) {
      const text = label({ ...member, mainbz_share }, '组装')
      assert.match(text, /组装环节，主营占比待核实/)
      assert.doesNotMatch(text, /0%/)
    }
    assert.match(label({ ...member, mainbz_share: 0 }, '组装'), /主营占比 0%/)
  }
})

test('member actions keep company and segment context local to each call', () => {
  const other = { name: '乙公司', ts_code: '600002.SH', mainbz_share: 25 }
  for (const label of [askLabel, marketLabel]) {
    const first = label(member, '组装')
    const second = label(other, '封装')
    assert.match(second, /乙公司.*封装环节，主营占比 25%/)
    assert.doesNotMatch(second, /验收公司|600001\.SH|组装|96\.1%|2026-06-30/)
    assert.equal(label(member, '组装'), first)
  }
})

test('copy without data scope keeps three pending dates, a blank line and the visible TSV', () => {
  const node = { name: '组装', metrics: { as_of: '20261218' } }
  const tsv = '标的\t主营占比\n验收公司\t—'
  assert.equal(evidenceText('算力', node, chainDataScope({}), tsv), [
    '算力 · 组装环节', '行情截止：日期待核实 · 财报期：日期待核实', '研报统计：日期待核实', '', tsv,
  ].join('\n'))
})

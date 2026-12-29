import assert from 'node:assert/strict'
import test from 'node:test'
import { thresholdLabel } from './thresholdLabel.js'
import { thresholdText } from './trackingState.js'

test('盘中与看板保留快照的标签、精度和纳入说明', () => {
  const rule = { operator: '≥', label: '评分 ≥ 76.50 分（含临界分）', relation: '以首见快照为准' }
  assert.equal(thresholdLabel(rule, { number: 72 }), rule.label + ' · ' + rule.relation)
  assert.equal(thresholdLabel({ label: '评分 ＞ 75 分' }), '评分 ＞ 75 分')
  assert.equal(thresholdText({ label: rule.label }), '门限待核实')
})

test('旧快照缺标签时只报数值与来源，不能从比较符拼接规则', () => {
  assert.equal(thresholdLabel(undefined, { number: 77.5 }), '门槛 77.5 分（比较符以发布快照为准）')
  assert.equal(thresholdLabel({ operator: '＞', relation: '旧规则' }, { number: 0 }), '门槛 0 分（比较符以发布快照为准）')
  assert.equal(thresholdLabel(null), '门槛待核实（比较符以发布快照为准）')
})

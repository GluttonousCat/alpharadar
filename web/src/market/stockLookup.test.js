import test from 'node:test'
import assert from 'node:assert/strict'
import { duplicateNames, lookupRelation, normalizeLookupTerm } from './stockLookup.js'

test('全池查询忽略名称内空白、全角空格和代码大小写，保留前导零', () => {
  assert.equal(normalizeLookupTerm(' 五　粮\t液 '), '五粮液')
  assert.equal(normalizeLookupTerm(' 000858 .sz '), '000858.SZ')
  assert.equal(normalizeLookupTerm('　 '), '')
})

test('同名按规范化名称提示消歧，忽略缺失名称', () => {
  assert.equal(duplicateNames([{ name: '五 粮 液' }, { name: '乙' }, { name: '五粮液' }]), true)
  assert.equal(duplicateNames([{ name: '甲' }, { name: '乙' }, {}, { name: ' ' }]), false)
})

test('接口无记录与不在扫描范围分开说明', () => {
  assert.equal(lookupRelation(null), '本轮状态待核实：接口未返回该股的快照记录。')
  assert.equal(lookupRelation({ in_snapshot: false }), '不在本轮扫描范围内，只展示历史走势，不计入当天名单。')
})

test('本轮关系以 eligible 为准，保留零分和旧快照的数字字符串', () => {
  assert.equal(lookupRelation({ in_snapshot: true, eligible: false, state: '未入选', score: 0 }), '本轮未入选：未入选（评分 0）')
  assert.equal(lookupRelation({ in_snapshot: true, eligible: true, state: '候选', score: '86.5' }), '本轮已入选：候选（评分 86.5）')
})

test('缺字段或评分无效时不推断入选关系', () => {
  const screen = { in_snapshot: true, eligible: true, state: '候选', score: 90 }
  for (const partial of [{ state: null }, { state: ' ' }, { score: null }, { score: '' }, { score: '—' }, { eligible: null }]) {
    assert.equal(lookupRelation({ ...screen, ...partial }), '本轮状态待核实')
  }
})

import test from 'node:test'
import assert from 'node:assert/strict'
import { countLimitConcepts, groupLimitStocks, orderConceptTags } from './limitBoardConcepts.js'

const first = { ts_code: '000001.SZ', industry: '行业甲' }
const second = { ts_code: '000002.SZ', industry: '行业乙' }
const third = { ts_code: '000003.SZ', industry: '行业甲' }
const noMatch = { ts_code: '000004.SZ' }
const pending = { ts_code: '000005.SZ' }
const memberships = {
  [first.ts_code]: ['PCB', '机器人概念', 'PCB'],
  [second.ts_code]: ['机器人概念'],
  [third.ts_code]: ['机器人概念', 'PCB'],
  [noMatch.ts_code]: [],
}

test('concept counts overlap while the default detail lists each stock once', () => {
  const rows = [pending, first, second, noMatch, third]
  const counts = countLimitConcepts(rows, memberships)
  assert.deepEqual([...counts], [['机器人概念', 3], ['PCB', 2]])
  const groups = groupLimitStocks(rows, memberships, counts)
  assert.deepEqual(groups[0], ['机器人概念', [first, second, third]])
  assert.deepEqual(new Map(groups.slice(1)), new Map([['暂无概念', [noMatch]], ['概念待补', [pending]]]))
})

test('selecting a secondary concept shows all its matching stocks under that concept', () => {
  const rows = [first, second, third]
  const counts = countLimitConcepts(rows, memberships)
  assert.deepEqual(groupLimitStocks(rows, memberships, counts, 'PCB'), [['PCB', [first, third]]])
  assert.deepEqual(orderConceptTags(memberships[first.ts_code], counts, 'PCB'), ['PCB', '机器人概念'])
})

test('narrowing the visible stocks keeps the default concept based on the full pool', () => {
  const counts = countLimitConcepts([first, second, third], memberships)
  assert.deepEqual(groupLimitStocks([first], memberships, counts), [['机器人概念', [first]]])
  assert.deepEqual(groupLimitStocks([first], {}, new Map()), [['概念待补', [first]]])
})

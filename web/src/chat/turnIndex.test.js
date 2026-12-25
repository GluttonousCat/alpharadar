import assert from 'node:assert/strict'
import { test } from 'node:test'
import { buildTurnIndex, filterTurns } from './turnIndex.js'

test('从用户消息开始分轮，归并同轮回答并保留消息下标', () => {
  const messages = [
    { role: 'assistant', text: '历史开头残留的回答' },
    { role: 'user', text: '  第一家公司  ' },
    { role: 'assistant', text: '第一段' },
    { role: 'assistant', text: '第二段' },
    { role: 'user', text: '第二家公司' },
    { role: 'assistant', pending: true },
    { role: 'user', text: '第三家公司' },
  ]
  assert.deepEqual(buildTurnIndex(messages), [
    { number: 1, messageIndex: 1, title: '第一家公司', question: '第一家公司', answer: '第一段\n第二段' },
    { number: 2, messageIndex: 4, title: '第二家公司', question: '第二家公司', answer: '' },
    { number: 3, messageIndex: 6, title: '第三家公司', question: '第三家公司', answer: '' },
  ])
  assert.deepEqual(buildTurnIndex(messages.slice(0, 1)), [])
})

test('空问题使用序号，标题按字符截断且保留完整问题', () => {
  const limit = `${'研'.repeat(19)}📈`
  const turns = buildTurnIndex([
    { role: 'user', text: ' \n ' },
    { role: 'user' },
    { role: 'user', text: limit },
    { role: 'user', text: `  ${limit}经营情况  ` },
  ])
  assert.deepEqual(turns.map(({ title }) => title), ['第 1 轮', '第 2 轮', limit, `${limit}…`])
  assert.equal(turns[3].question, `${limit}经营情况`)
})

test('筛选忽略大小写，匹配完整问题或回答，清空恢复全部', () => {
  const turns = buildTurnIndex([
    { role: 'user', text: `${'问'.repeat(20)} Alpha 公司` },
    { role: 'assistant', text: '跟踪 BETA' },
    { role: 'user', text: '第二轮' },
    { role: 'assistant', text: 'AlPhA 的经营情况' },
    { role: 'user', text: '第三轮' },
  ])
  assert.deepEqual(filterTurns(turns, '  alpha '), turns.slice(0, 2))
  assert.deepEqual(filterTurns(turns, 'beta'), turns.slice(0, 1))
  assert.deepEqual(filterTurns(turns, '不存在'), [])
  assert.deepEqual(filterTurns(turns, '  '), turns)
})

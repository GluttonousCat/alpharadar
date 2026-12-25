import { test } from 'node:test'
import assert from 'node:assert/strict'
import { rowSubject, rowSubjectMode, reportsTarget } from './rowSubjects.js'

const first = { stock_name: '示例甲', ts_code: '600001.SH' }
const second = { name: '示例乙', ts_code: '000002.SZ' }

test('a missing first subject leaves its cell empty and enables actions for the next row', () => {
  const empty = { stock_name: ' ', ts_code: null, value: 600001 }
  const rows = [empty, second]
  assert.equal(rowSubjectMode(rows), 'inline')
  assert.equal(rowSubject(empty), null)
  assert.equal(reportsTarget(rows, empty), null)
  assert.deepEqual(rowSubject(second), { name: '示例乙', code: '000002.SZ' })
  assert.deepEqual(reportsTarget(rows, second), { keyword: '示例乙', ts_code: '' })
})

test('different subjects use their own fields in inline mode', () => {
  const rows = [first, second]
  assert.equal(rowSubjectMode(rows), 'inline')
  assert.deepEqual(reportsTarget(rows, first), { keyword: '示例甲', ts_code: '' })
  assert.deepEqual(reportsTarget(rows, second), { keyword: '示例乙', ts_code: '' })
})

test('same-name subjects with different codes pass their own normalized codes to reports', () => {
  const otherMarket = { stock_name: ' 示例甲 ', ts_code: ' 00001.hk ' }
  const rows = [first, otherMarket]
  assert.equal(rowSubjectMode(rows), 'inline')
  assert.deepEqual(reportsTarget(rows, first), { keyword: '示例甲', ts_code: '600001.SH' })
  assert.deepEqual(reportsTarget(rows, otherMarket), { keyword: '示例甲', ts_code: '00001.HK' })
})

test('every row with the same subject enables single mode', () => {
  assert.equal(rowSubjectMode([first, { ts_code: '600001.sh' }]), 'single')
  assert.equal(rowSubjectMode([{ stock_name: '示例甲' }, { name: '示例甲' }]), 'single')
  assert.deepEqual(reportsTarget([first], first), { keyword: '示例甲', ts_code: '' })
})

test('tables with no subjects ignore numeric values and unrelated text', () => {
  assert.equal(rowSubjectMode([]), 'none')
  assert.equal(rowSubjectMode([{ value: 600001, description: '示例甲 600001.SH' }, { ts_code: 600001 }]), 'none')
})

test('a code-only target can search reports without borrowing another row name', () => {
  const codeOnly = { ts_code: '000002.SZ' }
  assert.deepEqual(reportsTarget([first, codeOnly], codeOnly), { keyword: '', ts_code: '000002.SZ' })
  const nameOnly = { stock_name: ' ', name: '示例乙', ts_code: 600001 }
  assert.deepEqual(reportsTarget([first, nameOnly], nameOnly), { keyword: '示例乙', ts_code: '' })
})

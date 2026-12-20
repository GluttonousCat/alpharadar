import { test } from 'node:test'
import assert from 'node:assert/strict'
import { columnClass, chatNumericColumns } from './tableData.js'
import { numericColumn } from '../chat/resultPresentation.js'

test('finite numbers, zero, signed decimals and exponents', () => {
  assert.equal(columnClass([0, -1, '+.25', '1.2e-3']), 'numeric')
  assert.equal(columnClass([Infinity, NaN]), undefined)
})
test('percentages including full-width percent', () => {
  assert.equal(columnClass(['0%', '+2.4％', '-7 %']), 'numeric')
})
test('amounts with currency signs and units', () => {
  assert.equal(columnClass(['￥1,000', '¥-10', '$25.50', '人民币 20 万元', '2.5亿元']), 'numeric')
})
test('grouped thousands must have valid groups', () => {
  assert.equal(columnClass(['1,000', '-12,345,678.90']), 'numeric')
  assert.equal(columnClass(['12,34', '1,000']), undefined)
})
test('empty cells do not veto numeric values', () => {
  assert.equal(columnClass([null, undefined, '', ' ', '—', 0]), 'numeric')
})
test('empty columns are text', () => {
  assert.equal(columnClass([]), undefined)
  assert.equal(columnClass([null, undefined, '', '—', '  ']), undefined)
})
test('mixed values and identifiers are text', () => {
  assert.equal(columnClass(['2%', '未披露', 3]), undefined)
  assert.equal(columnClass(['000001'], '股票代码'), undefined)
})
test('chat raw data retains original numericColumn semantics', () => {
  const rows = [{ name: '123', id: 1, date: '20260101', code: '001', a: '1,000', b: '1%', c: 0, d: '1e-3' }]
  const keys = Object.keys(rows[0])
  assert.deepEqual([...chatNumericColumns(keys, rows)], keys.filter(k => numericColumn(k, rows)))
  assert.deepEqual([...chatNumericColumns(keys, rows)], ['c', 'd'])
})

import test from 'node:test'
import assert from 'node:assert/strict'
import { dataDate, nodeDataDates, memberReportDate, memberDataDates } from './dataDates.js'

test('data dates normalize compact dates and timestamps without timezone shifts', () => {
  for (const value of ['20261217', '2026-12-17', '2026-12-17T23:00:00-08:00', '2026-12-17 15:00:00']) assert.equal(dataDate(value), '2026-12-17')
})
test('missing malformed and impossible dates remain unavailable', () => {
  for (const value of [null, undefined, '', 20261217, 'today', '2026-02-30', '20261301', '2026-12-17junk']) assert.equal(dataDate(value), null)
})
test('node metrics cutoff precedes node cutoff and report cutoff remains independent', () => {
  assert.deepEqual(nodeDataDates({ as_of: '20261216', metrics: { as_of: '20261217' }, report_heat_as_of: '20261218' }), { metrics: '2026-12-17', reports: '2026-12-18' })
  assert.deepEqual(nodeDataDates({ as_of: '20261216', metrics: { as_of: 'bad' } }), { metrics: '2026-12-16', reports: '接口未返回' })
})
test('node dates never borrow generated updated or evidence dates', () => {
  assert.deepEqual(nodeDataDates({ generated_at: '20261218', updated_at: '20261218', evidence: '(2026-06-30)' }), { metrics: '接口未返回', reports: '接口未返回' })
})
test('member report periods prefer mainbz_end_date then end_date', () => {
  assert.equal(memberReportDate({ mainbz_end_date: '20260630', end_date: '20251231' }), '2026-06-30')
  assert.equal(memberReportDate({ end_date: '2025-12-31' }), '2025-12-31')
})
test('member period summary preserves member association and partial missing values', () => {
  const result = memberDataDates([{ name: '甲', mainbz_end_date: '20260630' }, { name: '乙', end_date: '20251231' }, { name: '丙', evidence: '(2026-09-30)' }])
  assert.equal(result.text, '甲 2026-06-30；乙 2025-12-31；丙 接口未返回')
  assert.match(result.note, /不代表行情日期/)
})
test('unstructured member evidence retains the existing report-period fallback', () => {
  for (const members of [[], [{ evidence: '主营(2026-06-30)' }]]) assert.deepEqual(memberDataDates(members), { text: '接口未返回', note: '主营报告期见证据括号日期' })
})

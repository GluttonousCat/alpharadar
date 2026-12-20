import { test } from 'node:test'
import assert from 'node:assert/strict'
import { parseToolStage, toolLabel, toolStepView } from './toolLabels.js'

test('stage messages parse the raw tool name and known tools map to business actions', () => {
  const parsed = parseToolStage('调用 query_financials({"stock":"中芯国际","period":"annual"})…')
  assert.equal(parsed.tool, 'query_financials')
  assert.equal(toolLabel('query_financials'), '查询财务数据')
  assert.equal(toolLabel('some_new_tool'), 'some_new_tool')
  assert.equal(parseToolStage('意图识别: query'), null)
})

test('tool step view shows action + rows and keeps raw name and ms in the title', () => {
  const stage = {
    message: '调用 query_financials({"stock":"中芯国际"})…',
    tool: 'query_financials', rows: 35, elapsedMs: 120, failed: false,
  }
  const view = toolStepView(stage)
  assert.equal(view.label, '查询财务数据')
  assert.equal(view.meta, '35 行')
  assert.match(view.title, /query_financials/)
  assert.match(view.title, /120ms/)
})

test('legacy stages with formatted meta still show rows only and expose ms in the title', () => {
  const view = toolStepView({
    message: '调用 search_reports({"query":"中芯国际"})…',
    meta: '860ms · 12行', failed: false,
  })
  assert.equal(view.label, '检索研报')
  assert.equal(view.meta, '12 行')
  assert.match(view.title, /860ms/)
  assert.equal(toolStepView({ message: '正在归纳观点', meta: '3s' }), null)
  assert.equal(toolStepView({ message: '调用 x_tool()…', rows: 0, elapsedMs: 5, failed: false }).meta, '')
  assert.equal(toolStepView({ message: '调用 x_tool()…', rows: 0, elapsedMs: 5, failed: true }).meta, '失败')
})

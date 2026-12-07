import test from 'node:test'
import assert from 'node:assert/strict'
import { applyAnalysisEvent } from './analysisEvents.js'

const start = { id: 7, title: 't', stages: [], text: '', data: null, error: null, done: false }

test('a batch of events folds into the same state as one event at a time', () => {
  const events = [
    { type: 'stage', message: '提取' }, { type: 'delta', text: '营收' }, { type: 'stage', message: '结构化' },
    { type: 'delta', text: '增长' }, { type: 'data', data: { ok: 1 } }, { type: 'done' },
  ]
  const end = events.reduce((state, ev) => applyAnalysisEvent(state, ev, 7), start)
  assert.equal(end.text, '营收增长')
  assert.deepEqual(end.stages, [{ message: '提取', status: 'ok' }, { message: '结构化', status: 'ok' }])
  assert.deepEqual(end.data, { ok: 1 })
  assert.equal(end.done, true)
})

test('events for another report and a closed modal are ignored', () => {
  assert.equal(applyAnalysisEvent(start, { type: 'delta', text: 'x' }, 8), start)
  assert.equal(applyAnalysisEvent(null, { type: 'delta', text: 'x' }, 7), null)
})

test('an error marks the active step failed', () => {
  const running = applyAnalysisEvent(start, { type: 'stage', message: '提取' }, 7)
  const failed = applyAnalysisEvent(running, { type: 'error', message: '模型超时' }, 7)
  assert.equal(failed.error, '模型超时')
  assert.equal(failed.stages[0].status, 'failed')
})

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { applyEvent } from './runEvents.js'
import { applyToRunMessage, canContinue, settleQueue } from './runState.js'

function fixture() {
  let messages = [{ runId: 'A', text: '', pending: true, presentationState: 'live' }, { runId: 'B', text: 'newer' }]
  const newer = messages[1]
  const run = {}
  return {
    run, newer, get messages() { return messages },
    event(ev) { applyEvent(ev, (fn) => { messages = applyToRunMessage(messages, 'A', fn) }, run) },
  }
}

test('delta data terminal late data delta done stay with their run and retain table references', () => {
  const f = fixture()
  f.event({ type: 'delta', text: 'first' })
  f.event({ type: 'data', columns: ['a'], data: [{ a: 1 }] })
  const table = f.messages[0].tables[0]
  f.event({ type: 'run_finished', status: 'completed' })
  f.event({ type: 'data', columns: ['b'], data: [{ b: 2 }] })
  f.event({ type: 'delta', text: ' late' })
  f.event({ type: 'done' })
  assert.equal(f.messages[0].text, 'first late')
  assert.equal(f.messages[0].tables[0], table)
  assert.equal(f.messages[0].tables.length, 2)
  assert.equal(f.messages[0].presentationState, 'settled')
  assert.equal(f.messages[1], f.newer)
  assert.equal(f.run.done, true)
})

test('late stage tool result and error stay settled and prevent queued continuation', () => {
  const f = fixture()
  f.event({ type: 'run_finished', status: 'completed' })
  f.event({ type: 'stage', message: '调用 query_financials({})…', batch: 2 })
  f.event({ type: 'tool_call', tool: 'query_financials', batch: 2, ok: false, rows: 3 })
  f.event({ type: 'error', message: 'late failure' })
  f.event({ type: 'done' })
  const msg = f.messages[0]
  assert.equal(msg.presentationState, 'settled')
  assert.equal(msg.stages[0].done, true)
  assert.equal(msg.stages[0].failed, true)
  assert.equal(msg.error, 'late failure')
  assert.equal(canContinue(f.run), false)
  assert.equal(settleQueue({ queued: { text: 'q' } }, f.run).queued.paused, true)
  assert.equal(f.messages[1], f.newer)
})

test('late replace changes text without restarting first-text clock or settled state', () => {
  const f = fixture()
  f.event({ type: 'delta', text: 'first' })
  const first = f.messages[0].firstTextAt
  f.event({ type: 'run_finished', status: 'completed' })
  f.event({ type: 'delta', text: 'replacement', replace: true })
  f.event({ type: 'delta', text: ' appended' })
  assert.equal(f.messages[0].text, 'replacement appended')
  assert.equal(f.messages[0].firstTextAt, first)
  assert.equal(f.messages[0].presentationState, 'settled')
})

test('unknown events never invoke the updater or mutate run state', () => {
  const run = {}
  applyEvent({ type: 'future_event' }, () => assert.fail('unknown event'), run)
  assert.deepEqual(run, {})
})

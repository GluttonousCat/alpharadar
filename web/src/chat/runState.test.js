import { test } from 'node:test'
import assert from 'node:assert/strict'
import { canContinue, queueQuestion, restoreQueuedDraft, settleQueue, progressCounts, waitSeconds, formatWait, presentationState, updatePresentation, rebuildMessage } from './runState.js'
import { numericColumn } from './resultPresentation.js'
import { applyEvent } from './runEvents.js'
import { applyToRunMessage, questions, cancelQuestion, resumeQueue, appendDraft, reportSource, sourceLabel, questionText, reportNotice } from './runState.js'

test('run lookup updates the last matching run even before newer answers', () => {
  const messages = [{ runId: 'A', text: 'old' }, { runId: 'A', text: 'target' }, { runId: 'B', text: 'new' }]
  const next = applyToRunMessage(messages, 'A', (m) => ({ ...m, text: 'updated' }))
  assert.equal(next[0], messages[0])
  assert.equal(next[2], messages[2])
  assert.equal(next[1].text, 'updated')
})

test('missing run never calls updater or changes messages; unknown run falls back to last', () => {
  const messages = [{ runId: 'B' }]
  assert.equal(applyToRunMessage(messages, 'A', () => assert.fail('missing run')), messages)
  const empty = []
  assert.equal(applyToRunMessage(empty, undefined, () => assert.fail('empty')), empty)
  assert.equal(applyToRunMessage(messages, null, () => ({ text: 'fallback' }))[0].text, 'fallback')
  assert.equal(applyToRunMessage(messages, 'B', (m) => m), messages)
})

test('a second question appends in FIFO order without changing other conversation fields', () => {
  const chat = { id: 'A', draft: 'draft', messages: [] }
  const queued = queueQuestion(queueQuestion(chat, 'first'), 'second')
  assert.deepEqual(questions(queued), ['first', 'second'])
  assert.deepEqual(questions(settleQueue(queued, { status: 'completed' })), ['second'])
  assert.equal(queued.draft, 'draft')
  assert.equal(queued.messages, chat.messages)
})

test('only a confirmed completed run can continue, never done alone', () => {
  assert.equal(canContinue({ done: true }), false)
  assert.equal(canContinue({ status: 'completed' }), true)
  for (const flag of ['failed', 'stopping', 'closed']) {
    assert.equal(canContinue({ status: 'completed', [flag]: true }), false)
  }
  for (const status of ['failed', 'cancelled', undefined]) assert.equal(canContinue({ status }), false)
})

test('success consumes one queue claim; replayed terminal state finds no second question', () => {
  const chat = queueQuestion({ draft: '' }, 'follow up')
  const once = settleQueue(chat, { status: 'completed' })
  assert.equal(once.queued, null)
  assert.equal(settleQueue(once, { status: 'completed' }), once)
})

test('errors, disconnects and unconfirmed done retain and pause the question', () => {
  for (const run of [{ failed: true }, { status: 'failed' }, { done: true }, {}]) {
    const kept = settleQueue(queueQuestion({ draft: '' }, 'question'), run)
    assert.deepEqual(kept.queued, { text: 'question', paused: true })
    assert.deepEqual(settleQueue(kept, { status: 'completed' }).queued, kept.queued)
  }
})

test('stopping restores a queued question and preserves a newly typed draft', () => {
  const chat = queueQuestion({ draft: 'new draft' }, 'queued')
  for (const run of [{ stopping: true }, { status: 'cancelled' }]) {
    const restored = settleQueue(chat, run)
    assert.equal(restored.draft, 'new draft\n\nqueued')
    assert.equal(restored.queued, null)
    assert.match(restored.queueNote, /空行/)
    assert.equal(restoreQueuedDraft(restored), restored)
  }
})

test('restoring the same draft avoids duplication and cancellation leaves no claim', () => {
  assert.equal(restoreQueuedDraft(queueQuestion({ draft: 'q' }, 'q')).draft, 'q')
  const cancelled = { ...queueQuestion({ draft: '' }, 'q'), queued: null }
  assert.equal(settleQueue(cancelled, { status: 'completed' }), cancelled)
})

test('ended count uses done or failure, never the historical ok hint', () => {
  assert.deepEqual(progressCounts([{ ok: true }, { done: true }, { failed: true }]), { ended: 2, known: 3 })
  assert.deepEqual(progressCounts(), { ended: 0, known: 0 })
})

test('first text wait is frozen independently of the total response duration', () => {
  assert.equal(waitSeconds(1000, null, 16000), 15)
  assert.equal(waitSeconds(1000, 39000, 90000), 38)
  assert.equal(waitSeconds(1000, 900), 0)
  assert.equal(formatWait(65), '01:05')
})

function replay(events) {
  let message = { text: '', stages: [] }
  const run = {}
  const update = (fn) => { message = fn(message) }
  for (const event of events) applyEvent(event, update, run)
  return { message, run, update }
}

test('parallel tools finish independently and failed results remain failed after delta/data', () => {
  const { message } = replay([
    { type: 'stage', message: '调用 query_financials({})…', batch: 1 },
    { type: 'stage', message: '调用 search_reports({})…', batch: 1 },
    { type: 'tool_call', tool: 'query_financials', batch: 1, ok: false, rows: 0 },
    { type: 'data', data: [], columns: [] },
    { type: 'delta', text: 'answer' },
  ])
  assert.equal(message.stages[0].failed, true)
  assert.equal(message.stages[0].done, true)
  assert.equal(message.stages[1].done, undefined)
  assert.deepEqual(progressCounts(message.stages), { ended: 1, known: 2 })
})

test('unmatched tool results create their own row instead of overwriting another tool', () => {
  const { message } = replay([
    { type: 'stage', message: '调用 query_financials({})…' },
    { type: 'tool_call', tool: 'search_reports', ok: true, rows: 3 },
  ])
  assert.equal(message.stages.length, 2)
  assert.equal(message.stages[0].tool, 'query_financials')
  assert.equal(message.stages[1].rows, 3)
})

test('empty deltas do not start the first text clock; replace preserves the first timestamp', () => {
  let message = { text: '' }
  const update = (fn) => { message = fn(message) }
  applyEvent({ type: 'delta', text: '' }, update, {})
  assert.equal(message.firstTextAt, undefined)
  applyEvent({ type: 'delta', text: 'first' }, update, {})
  const first = message.firstTextAt
  applyEvent({ type: 'delta', text: 'replacement', replace: true }, update, {})
  assert.equal(message.text, 'replacement')
  assert.equal(message.firstTextAt, first)
})

test('error followed by completed and done still cannot send a queue', () => {
  const { run } = replay([{ type: 'error', message: 'failed' }, { type: 'run_finished', status: 'completed' }, { type: 'done' }])
  assert.equal(run.done, true)
  assert.equal(canContinue(run), false)
})


test('run_finished settles every terminal status without changing queue eligibility', () => {
  for (const status of ['completed', 'cancelled', 'failed']) {
    let message = { text: '', pending: true, presentationState: 'live' }
    const run = {}
    applyEvent({ type: 'run_finished', status }, (fn) => { message = fn(message) }, run)
    assert.equal(message.presentationState, 'settled')
    assert.equal(canContinue(run), status === 'completed')
  }
})

test('done alone stays live until the subscription finally closes', () => {
  const message = { text: '', pending: true, presentationState: 'live' }
  const run = {}
  applyEvent({ type: 'done' }, () => assert.fail('done must not settle presentation'), run)
  assert.equal(presentationState(message), 'live')
  assert.equal(updatePresentation(message, 'subscription_finalized').presentationState, 'settled')
  assert.equal(canContinue(run), false)
})

test('temporary disconnection inside reconnect window remains live', () => {
  const message = { pending: true, presentationState: 'live' }
  assert.equal(updatePresentation(message, 'reconnecting'), message)
})

test('reconnect exhaustion and final exceptions settle the retained answer', () => {
  for (const error of ['reconnect exhausted', '404', 'exception']) {
    const message = { pending: true, text: 'retained', error, presentationState: 'live' }
    const settled = updatePresentation(message, 'subscription_finalized')
    assert.equal(settled.presentationState, 'settled')
    assert.equal(settled.text, message.text)
    assert.equal(canContinue({ failed: true }), false)
  }
})

test('stop request itself stays live until cancellation is confirmed', () => {
  const message = { pending: true, cancelRequested: true, presentationState: 'live' }
  assert.equal(updatePresentation(message, 'stop_requested'), message)
  assert.equal(canContinue({ status: 'completed', stopping: true }), false)
})

test('cancel confirmation and cancel failure local finalization settle once', () => {
  const message = { pending: true, presentationState: 'live', text: 'partial' }
  for (const event of ['run_finished', 'subscription_finalized']) {
    const settled = updatePresentation(message, event)
    assert.equal(settled.presentationState, 'settled')
    assert.equal(updatePresentation(settled, event), settled)
  }
})

test('error frames preserve live presentation until finalization', () => {
  let message = { text: 'partial', pending: true, presentationState: 'live' }
  const run = {}
  applyEvent({ type: 'error', message: 'failure' }, (fn) => { message = fn(message) }, run)
  assert.equal(message.presentationState, 'live')
  assert.equal(message.error, 'failure')
  assert.equal(canContinue(run), false)
})

test('duplicate terminals and done do not reassemble settled content', () => {
  let message = { text: '', pending: true, presentationState: 'live' }
  const run = {}
  const update = (fn) => { message = fn(message) }
  applyEvent({ type: 'run_finished', status: 'completed' }, update, run)
  const once = message
  applyEvent({ type: 'run_finished', status: 'completed' }, update, run)
  applyEvent({ type: 'done' }, update, run)
  assert.equal(message, once)
  assert.equal(updatePresentation(message, 'subscription_finalized'), once)
})

test('refresh explicitly reopens pending presentation and replays tables without duplication', () => {
  const tb = { columns: ['value'], data: [{ value: 0 }] }
  let message = rebuildMessage({ text: 'old', tables: [tb], presentationState: 'settled', startedAt: 100 }, 'run')
  assert.equal(message.presentationState, 'live')
  assert.equal(message.tables, undefined)
  const run = {}
  for (const event of [{ type: 'data', ...tb }, { type: 'delta', text: 'answer' }, { type: 'run_finished', status: 'completed' }]) {
    applyEvent(event, (fn) => { message = fn(message) }, run)
  }
  assert.equal(message.tables.length, 1)
  assert.equal(message.presentationState, 'settled')
  assert.equal(presentationState({ text: 'historical' }), 'settled')
  assert.equal(presentationState({ pending: true }), 'live')
  assert.equal(presentationState(JSON.parse(JSON.stringify(message))), 'settled')
})

test('late data and replacement deltas survive terminal frames in arrival order', () => {
  let message = { text: 'before', pending: true, presentationState: 'live' }
  const run = {}
  const update = (fn) => { message = fn(message) }
  applyEvent({ type: 'data', columns: ['a'], data: [{ a: 1 }] }, update, run)
  const first = message.tables[0]
  applyEvent({ type: 'run_finished', status: 'completed' }, update, run)
  applyEvent({ type: 'data', columns: ['b'], data: [{ b: 2 }] }, update, run)
  applyEvent({ type: 'delta', text: 'replacement', replace: true }, update, run)
  applyEvent({ type: 'delta', text: ' after' }, update, run)
  assert.equal(message.tables[0], first)
  assert.deepEqual(message.tables.map((t) => t.columns[0]), ['a', 'b'])
  assert.equal(message.text, 'replacement after')
  assert.equal(message.presentationState, 'settled')
})

test('numeric alignment keeps dates, names, identifiers and mixed columns textual', () => {
  const rows = [{ value: 0, ratio: '1.25', code: '000001', end_date: '20251231', name: '123', mixed: '1' },
    { value: null, ratio: '-2e2', code: '000002', end_date: '20261231', name: '456', mixed: 'text' }]
  assert.equal(numericColumn('value', rows), true)
  assert.equal(numericColumn('ratio', rows), true)
  for (const col of ['code', 'end_date', 'name', 'mixed', 'missing']) assert.equal(numericColumn(col, rows), false)
})

test('same-title reports keep distinct IDs in preview and after rewriting the whole question', () => {
  const report = { title: '行业周报', publish_date: '2026-12-18', org_name: '甲机构', content_chars: 0, analysis_status: 'none' }
  const sources = [101, 102].map(report_id => reportSource({ ...report, report_id }))
  assert.notEqual(sourceLabel(sources[0]), sourceLabel(sources[1]))
  const texts = sources.map(source => questionText({ source, text: '改写后的问题' }))
  assert.notEqual(...texts)
  assert.match(texts[0], /report_id=101.*2026-12-18.*甲机构】\n改写后的问题/)
  assert.match(reportNotice(sources[0]), /正文未就绪.*分析未就绪/)
  assert.equal(reportNotice({ ...sources[1], content_chars: 320, analysis_status: 'done' }), '')
})

test('draft only appends without sending, cancelling a preview preserves the original queue', () => {
  const chat = queueQuestion({ draft: '原草稿', messages: [] }, '排队中')
  const draft = appendDraft(chat, '新问题')
  assert.equal(draft.draft, '原草稿\n\n新问题')
  assert.deepEqual(draft.messages, [])
  assert.equal(draft.queued, chat.queued)
  assert.equal(queueQuestion(chat, '放弃', false, 'keep'), chat)
})

test('only explicit replacement discards the queue, single cancellation retains neighbors', () => {
  const chat = ['一', '二', '三'].reduce((c, text) => queueQuestion(c, text), {})
  assert.deepEqual(questions(cancelQuestion(chat, 1)), ['一', '三'])
  assert.deepEqual(questions(queueQuestion(chat, '四', false, 'replace')), ['四'])
  assert.deepEqual(questions(cancelQuestion(chat, 0)), ['二', '三'])
  assert.deepEqual(questions(cancelQuestion(chat, 2)), ['一', '二'])
})

test('legacy queue survives reload, failure pauses all, resume claims one, stop restores every draft', () => {
  const legacy = { draft: '草稿', queued: { text: '一', paused: false } }
  const chat = JSON.parse(JSON.stringify(queueQuestion(legacy, '二')))
  const paused = settleQueue(chat, { failed: true })
  const appended = queueQuestion(paused, '三')
  assert.equal(appended.queued.paused, true)
  assert.deepEqual(questions(settleQueue(appended, { status: 'completed' })), ['一', '二', '三'])
  assert.deepEqual(questions(resumeQueue(appended)), ['二', '三'])
  assert.equal(resumeQueue(appended).queued.paused, false)
  assert.equal(settleQueue(appended, { stopping: true }).draft, '草稿\n\n一\n\n二\n\n三')
  assert.deepEqual(questions(queueQuestion(chat, '冲突', true, 'retry')), ['冲突', '一', '二'])
})

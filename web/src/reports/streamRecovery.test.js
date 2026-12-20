import test from 'node:test'
import assert from 'node:assert/strict'
import { acceptEvent, beginAttempt, streamFailure } from './streamRecovery.js'
import { applyAnalysisEvent } from './analysisEvents.js'

test('transport failures distinguish offline, interruption, timeout and early EOF', () => {
  const transport = { transport: true, message: 'Failed to fetch' }
  assert.match(streamFailure(transport, false), /^网络已断开/)
  assert.match(streamFailure(transport), /^连接中断/)
  assert.doesNotMatch(streamFailure(transport), /Failed to fetch/)
  assert.match(streamFailure({ timeout: true }), /连接中断.*超时/)
  assert.match(streamFailure(), /连接中断.*未收到完整结果/)
})

test('a server frame or HTTP error retains the original message even when offline', () => {
  for (const kind of [{ type: 'error' }, { status: 503 }]) {
    assert.equal(streamFailure({ ...kind, message: '模型繁忙' }, false), '服务端返回错误：模型繁忙')
  }
})

test('abort and expiry do not offer a new model call', () => {
  assert.equal(streamFailure({ name: 'AbortError' }), null)
  assert.equal(streamFailure({ expired: true, status: 401 }), null)
})

test('report failure retains text, data and steps, including when followed by done', () => {
  const attempt = beginAttempt(null, 7)
  const prev = { id: 7, attempt, text: '草稿', data: { rating: '评级' }, stages: [{ message: '核对', status: 'active' }] }
  const failed = applyAnalysisEvent(prev, { type: 'error', message: '报错' }, 7, attempt)
  assert.deepEqual(failed, { ...prev, error: '报错', stages: [{ message: '核对', status: 'failed' }] })
  assert.equal(applyAnalysisEvent(failed, { type: 'done' }, 7, attempt), failed)
})

test('a retry failing before its first output restores the draft without mixing attempts', () => {
  const fallback = { stages: [{ message: '原步骤', status: 'failed' }], text: '原文', data: { org_name: '原机构' } }
  const empty = { id: 7, stages: [], text: '', data: null }
  const error = { type: 'error', message: '再次中断', fallback }
  assert.deepEqual(applyAnalysisEvent(empty, error, 7), { ...empty, ...fallback, error: error.message })
  const fresh = applyAnalysisEvent({ ...empty, text: '新内容' }, error, 7)
  assert.equal(fresh.text, '新内容')
  assert.equal(fresh.data, null)
})

test('one manual retry admits exactly one request even before the next render', () => {
  const sent = []
  let current
  function send(request) {
    const attempt = beginAttempt(current, request)
    if (!attempt) return
    current = attempt
    sent.push(attempt.request)
  }
  send('同一链全景解读')
  current = acceptEvent(current, current, { type: 'end' })
  assert.equal(sent.length, 1)
  send(current.request)
  send(current.request)
  assert.deepEqual(sent, ['同一链全景解读', '同一链全景解读'])
})

test('late frames, queued report batches and old promise settlement cannot change a retry', () => {
  const old = beginAttempt(null, 7)
  const failed = acceptEvent(old, old, { type: 'error', message: '旧错误' })
  const retry = beginAttempt(failed, 7)
  const prev = { id: 7, attempt: retry, text: '新内容' }
  for (const type of ['stage', 'delta', 'data', 'error', 'done', 'end']) {
    const event = { type, text: '旧内容', message: '迟到' }
    assert.equal(acceptEvent(failed, old, event), null)
    assert.equal(acceptEvent(retry, old, event), null)
    assert.equal(applyAnalysisEvent(prev, event, 7, old), prev)
  }
  assert.equal(acceptEvent(retry, retry, { type: 'delta' }), retry)
  const done = acceptEvent(retry, retry, { type: 'done' })
  assert.equal(acceptEvent(done, retry, { type: 'end' }), null)
})

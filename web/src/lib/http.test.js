import { afterEach, beforeEach, test } from 'node:test'
import assert from 'node:assert/strict'
import { auth, authorizedFetch, request, sseStream, REQUEST_HEADER_TIMEOUT_MS, SSE_HEADER_TIMEOUT_MS, GET_RETRY_COUNT, GET_RETRY_DELAY_MS } from './http.js'
import { platformApi } from '../platformApi.js'

const saved = { fetch: globalThis.fetch, localStorage: globalThis.localStorage, window: globalThis.window }
let events
beforeEach(() => {
  const storage = new Map()
  globalThis.localStorage = {
    getItem: (key) => storage.get(key) ?? null,
    setItem: (key, value) => storage.set(key, value),
    removeItem: (key) => storage.delete(key),
  }
  events = []
  auth.clear()
  globalThis.window = { dispatchEvent: (event) => events.push(event.type) }
})
afterEach(() => { Object.assign(globalThis, saved) })

test('JSON requests preserve authentication, payload and cancellation', async () => {
  auth.save('test-token', { username: 'tester' })
  const controller = new AbortController()
  globalThis.fetch = async (path, options) => {
    assert.equal(path, '/records')
    assert.equal(options.headers.get('Authorization'), 'Bearer test-token')
    assert.equal(options.body, '{"q":"中文"}')
    assert.equal(options.signal.aborted, false)
    controller.abort()
    assert.equal(options.signal.aborted, true)
    return Response.json({ ok: true })
  }
  assert.deepEqual(await request('POST', '/records', { q: '中文' }, { signal: controller.signal }), { ok: true })
})

test('wrong login password does not clear the session; expired API auth does', async () => {
  auth.save('test-token', { username: 'tester' })
  globalThis.fetch = async () => Response.json({ detail: '密码错误' }, { status: 401 })
  await assert.rejects(request('POST', '/api/auth/login', {}), /密码错误/)
  assert.equal(auth.getToken(), 'test-token')
  assert.deepEqual(events, [])
  await assert.rejects(authorizedFetch('/api/reports/1/download'), /登录已失效/)
  assert.equal(auth.getToken(), '')
  assert.deepEqual(events, ['auth:expired'])
})

test('validation arrays and non-JSON server errors remain readable', async () => {
  globalThis.fetch = async () => Response.json({ detail: [{ msg: '参数无效' }] }, { status: 422 })
  await assert.rejects(request('GET', '/records'), /参数无效/)
  globalThis.fetch = async () => new Response('gateway error', { status: 502 })
  await assert.rejects(request('GET', '/records'), /HTTP 502/)
})

test('restricted browser storage does not prevent session expiry handling', async () => {
  globalThis.localStorage = {
    getItem: () => { throw new Error('storage unavailable') },
    removeItem: () => { throw new Error('storage unavailable') },
  }
  assert.equal(auth.getToken(), '')
  globalThis.fetch = async () => Response.json({}, { status: 401 })
  await assert.rejects(request('GET', '/records'), /登录已失效/)
  assert.deepEqual(events, ['auth:expired'])
})

test('SSE preserves Chinese and final unterminated frames across byte chunks', async () => {
  const received = []
  const bytes = new TextEncoder().encode('event: delta\ndata: {"text":"中文"}\n\nevent: done\ndata: {}')
  globalThis.fetch = async () => new Response(new ReadableStream({
    start(controller) {
      for (const byte of bytes) controller.enqueue(new Uint8Array([byte]))
      controller.close()
    },
  }))
  const stream = sseStream('/stream', {}, (event) => received.push(event))
  await stream.promise
  assert.equal(stream.signal.aborted, false)
  assert.deepEqual(received, [{ type: 'delta', text: '中文' }, { type: 'done' }])
})

test('a user stop remains distinguishable from an early end of the response', async () => {
  globalThis.fetch = async (_path, { signal }) => new Response(new ReadableStream({
    start(controller) {
      signal.addEventListener('abort', () => controller.error(signal.reason), { once: true })
    },
  }))
  const stopped = sseStream('/stream', {}, () => {})
  stopped.abort()
  await stopped.promise
  assert.equal(stopped.signal.aborted, true)

  globalThis.fetch = async () => new Response('')
  const interrupted = sseStream('/stream', {}, () => {})
  await interrupted.promise
  assert.equal(interrupted.signal.aborted, false)
})

test('report list and details forward AbortSignal without changing query contracts', async () => {
  const seen = []
  const controller = new AbortController()
  globalThis.fetch = async (path, options) => {
    seen.push([path, options.signal])
    return Response.json({})
  }
  await platformApi.reports({ keyword: '中文', page: 2, absent: null }, { signal: controller.signal })
  await platformApi.reportDetail(7, { signal: controller.signal })
  assert.deepEqual(seen.map(([path]) => path), ['/api/reports?keyword=%E4%B8%AD%E6%96%87&page=2', '/api/reports/7'])
  controller.abort()
  assert.ok(seen.every(([, signal]) => signal.aborted))
})

test('dashboard callers can request the display floor or the full snapshot', async () => {
  const seen = []
  const { signal } = new AbortController()
  globalThis.fetch = async (path, options) => {
    seen.push([path, options.signal])
    return Response.json({})
  }
  await platformApi.marketDashboard({ minNumericScore: 72, signal })
  await platformApi.marketDashboard()
  assert.deepEqual(seen.map(([path]) => path), ['/api/v1/market/dashboard?min_numeric_score=72', '/api/v1/market/dashboard'])
  assert.ok(seen.every(([, signal]) => signal instanceof AbortSignal && !signal.aborted))
})

test('agent runs: start, follow from a seq with GET, cancel; HTTP status travels on errors', async () => {
  const seen = []
  globalThis.fetch = async (path, options = {}) => {
    seen.push([options.method || 'GET', path, options.body])
    if (path.endsWith('/events?after=3')) return new Response('id: 4\nevent: done\ndata: {"seq":4}\n\n')
    if (path === '/api/v1/agent/runs') return Response.json({ detail: '还有回答在生成' }, { status: 409 })
    return Response.json({ cancelled: true })
  }
  const received = []
  await platformApi.agentRunEvents('r1', 3, (event) => received.push(event)).promise
  assert.deepEqual(received, [{ type: 'done', seq: 4 }])
  assert.deepEqual(await platformApi.agentCancelRun('r1'), { cancelled: true })
  await assert.rejects(platformApi.agentStartRun('问题', 'c1'), (error) => error.status === 409 && /还有回答/.test(error.message))
  assert.deepEqual(seen, [
    ['GET', '/api/v1/agent/runs/r1/events?after=3', undefined],
    ['POST', '/api/v1/agent/runs/r1/cancel', undefined],
    ['POST', '/api/v1/agent/runs', '{"text":"问题","session_id":"c1"}'],
  ])
})

const settle = async () => { for (let n = 0; n < 12; n++) await Promise.resolve() }
function stalledHeaders(_path, { signal }) {
  return new Promise((_, reject) => signal.addEventListener('abort', () => reject(signal.reason), { once: true }))
}

test('auth saves to memory first, cleans partial persistence and never resurrects removed auth', async () => {
  const items = new Map()
  globalThis.localStorage = {
    getItem: (key) => items.get(key) ?? null,
    setItem(key, value) { if (key === 'aiass_user') throw new Error('quota'); items.set(key, value) },
    removeItem: (key) => items.delete(key),
  }
  assert.equal(auth.save('memory-fixture', { user_id: 'a' }), false)
  assert.equal(auth.isPersistent(), false)
  assert.equal(items.size, 0)
  assert.deepEqual(auth.getUser(), { user_id: 'a' })
  globalThis.fetch = async (_path, { headers }) => {
    assert.equal(headers.get('Authorization'), 'Bearer memory-fixture')
    return Response.json({})
  }
  await request('GET', '/records')
  items.set('aiass_token', 'stale-fixture')
  globalThis.localStorage.removeItem = () => { throw new Error('denied') }
  auth.clear()
  assert.equal(auth.getToken(), '')
  assert.equal(auth.getUser(), null)
})

test('JSON 30s and SSE 120s timers expire only before headers; timeout never retries', async (t) => {
  assert.equal(REQUEST_HEADER_TIMEOUT_MS, 30000)
  assert.equal(SSE_HEADER_TIMEOUT_MS, 120000)
  assert.equal(GET_RETRY_COUNT, 1)
  assert.equal(GET_RETRY_DELAY_MS, 1000)
  t.mock.timers.enable({ apis: ['setTimeout'] })
  let calls = 0
  globalThis.fetch = (...args) => { calls++; return stalledHeaders(...args) }
  let failure
  const pending = request('GET', '/api/v1/chains').catch((e) => { failure = e })
  t.mock.timers.tick(29999)
  await settle()
  assert.equal(failure, undefined)
  t.mock.timers.tick(1)
  await pending
  assert.equal(failure.timeout, true)
  assert.equal(failure.message, '请求超时，请检查网络后重试。')
  assert.equal(calls, 1)
  failure = undefined
  const stream = sseStream('/api/v1/chains', undefined, () => {})
  const done = stream.promise.catch((e) => { failure = e })
  t.mock.timers.tick(119999)
  await settle()
  assert.equal(failure, undefined)
  t.mock.timers.tick(1)
  await done
  assert.equal(failure.timeout, true)
  assert.equal(calls, 2)
})

test('header timer is cleared for JSON body; caller abort still reaches that body', async (t) => {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  const controller = new AbortController()
  let responseSignal
  globalThis.fetch = async (_path, { signal }) => {
    responseSignal = signal
    return new Response(new ReadableStream({ start(body) {
      signal.addEventListener('abort', () => body.error(signal.reason), { once: true })
    } }))
  }
  const pending = request('GET', '/api/v1/chains', undefined, { signal: controller.signal, timeoutMs: 10 })
  const checked = assert.rejects(pending, (e) => e.name === 'AbortError' && !e.timeout)
  await settle()
  t.mock.timers.tick(200000)
  assert.equal(responseSignal.aborted, false)
  controller.abort()
  assert.equal(responseSignal.aborted, true)
  await checked
})

test('successful JSON, blob and established SSE bodies survive the header window', async (t) => {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  let body, signal
  globalThis.fetch = async (_path, options) => {
    signal = options.signal
    return new Response(new ReadableStream({ start(c) { body = c } }))
  }
  for (const kind of ['json', 'blob', 'sse']) {
    const stream = kind === 'sse' ? sseStream('/stream', {}, () => {}) : null
    const response = stream ? null : await authorizedFetch('/records', { timeoutMs: 10 })
    const pending = stream ? stream.promise : kind === 'json' ? response.json() : response.blob()
    await settle()
    t.mock.timers.tick(200000)
    assert.equal(signal.aborted, false)
    body.enqueue(new TextEncoder().encode(kind === 'sse' ? 'event: done\ndata: {}\n\n' : '{}'))
    body.close()
    await pending
  }
})

test('pre-abort does not fetch and backoff abort prevents the second request', async () => {
  const controller = new AbortController()
  let calls = 0
  globalThis.fetch = async () => { calls++; return Response.json({}, { status: 503 }) }
  controller.abort()
  await assert.rejects(request('GET', '/api/v1/chains', undefined, { signal: controller.signal }), (e) => e.name === 'AbortError')
  assert.equal(calls, 0)
  const next = new AbortController()
  const pending = request('GET', '/api/v1/chains', undefined, { signal: next.signal })
  const checked = assert.rejects(pending, (e) => e.name === 'AbortError' && !e.timeout)
  await new Promise((r) => setTimeout(r, 20))
  next.abort()
  await checked
  assert.equal(calls, 1)
})

for (const status of [502, 503, 504]) test(`allowlisted GET retries ${status} before reading body and preserves final detail/status`, async () => {
  let calls = 0, cancelled = 0
  globalThis.fetch = async () => {
    calls++
    if (calls === 1) return { status, body: { cancel: async () => { cancelled++ } }, json() { assert.fail('first error body must not be read') } }
    return Response.json({ detail: '稍后重试' }, { status })
  }
  await assert.rejects(request('GET', '/api/v1/chains?view=all'), (e) => e.status === status && e.message === '稍后重试')
  assert.equal(calls, 2)
  assert.equal(cancelled, 1)
})

test('transport retry is bounded to two requests and final status fallback survives', async () => {
  let calls = 0
  globalThis.fetch = async () => { calls++; if (calls === 1) throw new TypeError('Failed to fetch'); return new Response('bad gateway', { status: 502 }) }
  await assert.rejects(request('GET', '/api/v1/chains'), (e) => e.status === 502 && e.message === 'HTTP 502')
  assert.equal(calls, 2)
  calls = 0
  globalThis.fetch = async () => { calls++; throw new TypeError('Failed to fetch') }
  await assert.rejects(request('GET', '/api/v1/chains'), /网络连接失败，请检查网络后重试。/)
  assert.equal(calls, 2)
})

for (const status of [400, 401, 403, 404, 408, 422, 429, 500]) test(`GET ${status} never retries`, async () => {
  let calls = 0
  globalThis.fetch = async () => { calls++; return Response.json({ detail: '服务错误' }, { status }) }
  await assert.rejects(request('GET', '/api/v1/chains'), (e) => e.status === status)
  assert.equal(calls, 1)
})

for (const method of ['POST', 'PUT', 'PATCH', 'DELETE']) test(`${method} never retries`, async () => {
  let calls = 0
  globalThis.fetch = async () => { calls++; throw new TypeError('Failed to fetch') }
  await assert.rejects(request(method, '/api/v1/chains', {}), /网络连接失败/)
  assert.equal(calls, 1)
})

for (const path of ['/records', '/api/v1/agent/runs/r/events', '/api/monitor/state', '/crawl/status', '/stats/g', '/api/v1/schema', '/api/v1/chains/c/analysis', '/api/v1/market/freshness', '/api/v1/chains/']) test(`default-deny GET retry: ${path}`, async () => {
  let calls = 0
  globalThis.fetch = async () => { calls++; throw new TypeError('Failed to fetch') }
  await assert.rejects(request('GET', path), /网络连接失败/)
  assert.equal(calls, 1)
})

test('GET with body, direct fetch, SSE and download do not retry', async () => {
  let calls = 0
  globalThis.fetch = async () => { calls++; throw new TypeError('Failed to fetch') }
  await assert.rejects(request('GET', '/api/v1/chains', {}), /网络连接失败/)
  await assert.rejects(authorizedFetch('/api/v1/chains'), /网络连接失败/)
  await assert.rejects(sseStream('/api/v1/chains', undefined, () => {}).promise, /网络连接失败/)
  await assert.rejects(platformApi.downloadReport(1), /网络连接失败/)
  assert.equal(calls, 4)
})

test('body transport failures use Chinese and never retry; JSON syntax and callback bugs stay intact', async () => {
  let calls = 0
  globalThis.fetch = async () => { calls++; return { ok: true, status: 200, json: async () => { throw new TypeError('Failed to fetch') }, blob: async () => { throw new TypeError('Failed to fetch') } } }
  await assert.rejects(request('GET', '/api/v1/chains'), /网络连接失败/)
  await assert.rejects(platformApi.downloadReport(1), /网络连接失败/)
  assert.equal(calls, 2)
  globalThis.fetch = async () => new Response('invalid JSON')
  await assert.rejects(request('GET', '/api/v1/chains'), SyntaxError)
  globalThis.fetch = async () => new Response('event: done\ndata: {}\n\n')
  await assert.rejects(sseStream('/stream', {}, () => { throw new TypeError('callback bug') }).promise, /callback bug/)
})

test('offline transport message is Chinese and returns to connected message when online', async () => {
  const original = Object.getOwnPropertyDescriptor(globalThis, 'navigator')
  try {
    Object.defineProperty(globalThis, 'navigator', { configurable: true, value: { onLine: false } })
    globalThis.fetch = async () => { throw new TypeError('Failed to fetch') }
    await assert.rejects(request('GET', '/records'), /^Error: 网络已断开，请恢复连接后重试。$/)
    navigator.onLine = true
    await assert.rejects(request('GET', '/records'), /^Error: 网络连接失败，请检查网络后重试。$/)
  } finally { if (original) Object.defineProperty(globalThis, 'navigator', original); else delete globalThis.navigator }
})

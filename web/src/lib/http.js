import { createEventParser } from './sse.js'
import { getStorage, setStorage, removeStorage } from './storage.js'

const TOKEN_KEY = 'aiass_token'
const USER_KEY = 'aiass_user'
let memorySession = null
let cleared = false
let persistent = true

export const auth = {
  getToken() {
    if (memorySession) return memorySession.token
    return cleared ? '' : getStorage(TOKEN_KEY, 'localStorage').value || ''
  },
  getUser() {
    if (memorySession) return memorySession.user
    if (cleared) return null
    try { return JSON.parse(getStorage(USER_KEY, 'localStorage').value || 'null') } catch { return null }
  },
  save(token, user) {
    memorySession = { token, user }
    cleared = false
    persistent = false
    try {
      persistent = setStorage(TOKEN_KEY, token, 'localStorage') && setStorage(USER_KEY, JSON.stringify(user), 'localStorage')
    } catch { /* Serialization must not turn a successful login into failure. */ }
    if (!persistent) for (const key of [TOKEN_KEY, USER_KEY]) removeStorage(key, 'localStorage')
    return persistent
  },
  isPersistent: () => persistent,
  clear() {
    memorySession = null
    cleared = true
    for (const key of [TOKEN_KEY, USER_KEY]) removeStorage(key, 'localStorage')
  },
}

export const REQUEST_HEADER_TIMEOUT_MS = 30000
export const SSE_HEADER_TIMEOUT_MS = 120000
export const GET_RETRY_COUNT = 1
export const GET_RETRY_DELAY_MS = 1000
// api/chains_api.py:list_chains -> chain_analysis.py:load_chains reads YAML only.
const RETRY_PATHS = new Set(['/api/v1/chains'])

export function transportError(error) {
  if (error?.name !== 'TypeError') return error
  const next = new Error(globalThis.navigator?.onLine === false
    ? '网络已断开，请恢复连接后重试。' : '网络连接失败，请检查网络后重试。', { cause: error })
  next.transport = true
  return next
}

function responseMessage(detail, fallback) {
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) return detail.map((item) => item.msg || String(item)).join('；')
  return fallback
}

async function fetchHeaders(path, options = {}) {
  const { timeoutMs = REQUEST_HEADER_TIMEOUT_MS, signal, ...init } = options
  const headers = new Headers(init.headers)
  const token = auth.getToken()
  if (token) headers.set('Authorization', `Bearer ${token}`)
  signal?.throwIfAborted()
  const timeout = new AbortController()
  // Native composition preserves caller cancellation during body reads without
  // retaining our own forwarding listener for the lifetime of every response.
  const combined = signal ? AbortSignal.any([signal, timeout.signal]) : timeout.signal
  const timer = setTimeout(() => timeout.abort(), timeoutMs)
  try {
    return await fetch(path, { ...init, headers, signal: combined })
  } catch (error) {
    if (signal?.aborted) throw signal.reason
    if (timeout.signal.aborted) {
      const next = new Error('请求超时，请检查网络后重试。')
      next.timeout = true
      throw next
    }
    throw transportError(error)
  } finally { clearTimeout(timer) }
}

async function checkResponse(path, res) {
  if (res.status === 401 && !path.startsWith('/api/auth/login')) {
    auth.clear()
    window.dispatchEvent(new CustomEvent('auth:expired'))
    const error = new Error('登录已失效，请重新登录')
    error.status = 401
    error.expired = true
    throw error
  }
  if (!res.ok) {
    const data = await res.json().catch(() => ({}))
    const error = new Error(responseMessage(data?.detail, `HTTP ${res.status}`))
    error.status = res.status
    throw error
  }
  return res
}

export async function authorizedFetch(path, options = {}) {
  return checkResponse(path, await fetchHeaders(path, options))
}

function retryDelay(signal) {
  signal?.throwIfAborted()
  return new Promise((resolve, reject) => {
    const cleanup = () => signal?.removeEventListener('abort', abort)
    const timer = setTimeout(() => { cleanup(); resolve() }, GET_RETRY_DELAY_MS)
    function abort() { clearTimeout(timer); cleanup(); reject(signal.reason) }
    signal?.addEventListener('abort', abort, { once: true })
  })
}

export async function request(method, path, body, options = {}) {
  const retryable = method.toUpperCase() === 'GET' && body === undefined && RETRY_PATHS.has(path.split('?')[0])
  const init = {
    method, headers: { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
    signal: options.signal, timeoutMs: options.timeoutMs,
  }
  for (let attempt = 0; ; attempt++) {
    let res
    try { res = await fetchHeaders(path, init) }
    catch (error) {
      if (!retryable || attempt >= GET_RETRY_COUNT || !error.transport || options.signal?.aborted) throw error
      await retryDelay(options.signal)
      continue
    }
    if (retryable && attempt < GET_RETRY_COUNT && [502, 503, 504].includes(res.status) && !options.signal?.aborted) {
      await res.body?.cancel().catch(() => {})
      await retryDelay(options.signal)
      continue
    }
    await checkResponse(path, res)
    try { return await res.json() } catch (error) { throw transportError(error) }
  }
}

export function sseStream(path, body, onEvent) {
  const ac = new AbortController()
  const promise = (async () => {
    try {
      const res = await authorizedFetch(path, {
        ...(body === undefined ? {} : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }),
        signal: ac.signal, timeoutMs: SSE_HEADER_TIMEOUT_MS,
      })
      if (!res.body) throw new Error('服务未返回可读取的响应')
      const reader = res.body.getReader()
      const decoder = new TextDecoder('utf-8')
      const parse = createEventParser(onEvent)
      try {
        for (;;) {
          let chunk
          try { chunk = await reader.read() } catch (error) { throw transportError(error) }
          const { done, value } = chunk
          if (done) { parse(decoder.decode(), true); break }
          parse(decoder.decode(value, { stream: true }))
        }
      } finally { reader.releaseLock?.() }
    } catch (error) {
      if (error.name !== 'AbortError') throw error
    }
  })()
  return { promise, signal: ac.signal, abort: () => ac.abort() }
}

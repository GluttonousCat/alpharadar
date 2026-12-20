import { afterEach, test } from 'node:test'
import assert from 'node:assert/strict'
import { getStorage, setStorage, removeStorage, takePending } from './storage.js'

const saved = Object.getOwnPropertyDescriptor(globalThis, 'sessionStorage')
afterEach(() => {
  if (saved) Object.defineProperty(globalThis, 'sessionStorage', saved)
  else delete globalThis.sessionStorage
})

test('even a denied Storage getter is guarded for every operation', () => {
  Object.defineProperty(globalThis, 'sessionStorage', { configurable: true, get() { throw new Error('denied') } })
  assert.deepEqual(getStorage('key'), { ok: false, value: null })
  assert.equal(setStorage('key', 'value'), false)
  assert.equal(removeStorage('key'), false)
  assert.deepEqual(takePending('key'), { ok: false, value: null })
})

test('pending is delivered exactly once, only after successful removal', () => {
  const items = new Map()
  globalThis.sessionStorage = { getItem: (k) => items.get(k) ?? null, setItem: (k, v) => items.set(k, v), removeItem: (k) => items.delete(k) }
  assert.equal(setStorage('chat:pending', '问题'), true)
  assert.deepEqual(takePending('chat:pending'), { ok: true, value: '问题' })
  assert.deepEqual(takePending('chat:pending'), { ok: true, value: null })
})

test('denied read or delete leaves pending unconsumed', () => {
  let reads = 0
  globalThis.sessionStorage = { getItem() { reads++; return '问题' }, removeItem() { throw new Error('denied') } }
  assert.deepEqual(takePending('chat:pending'), { ok: false, value: null })
  assert.deepEqual(takePending('chat:pending'), { ok: false, value: null })
  assert.equal(reads, 2)
  globalThis.sessionStorage.getItem = () => { throw new Error('denied') }
  assert.deepEqual(takePending('chat:pending'), { ok: false, value: null })
})

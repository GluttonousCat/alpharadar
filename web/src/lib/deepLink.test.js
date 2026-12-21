import { test } from 'node:test'
import assert from 'node:assert/strict'
import { buildHash, parseHash, readLink, writeLink } from './deepLink.js'

test('module roots accept an optional hash and empty input', () => {
  for (const hash of ['#reports', 'reports', '#reports?']) {
    assert.deepEqual(parseHash(hash), { page: 'reports', params: {} })
  }
  for (const hash of ['', '#', undefined]) assert.deepEqual(parseHash(hash), { page: '', params: {} })
  assert.equal(buildHash('reports'), '#reports')
})

test('report identifiers round trip as strings', () => {
  assert.equal(buildHash('reports', { report: 12 }), '#reports?report=12')
  assert.deepEqual(parseHash('#reports?report=12'), { page: 'reports', params: { report: '12' } })
})

test('query encoding preserves spaces, Chinese and reserved characters', () => {
  const params = { id: '甲 乙', extra: '+&?=' }
  const hash = buildHash('example', params)
  assert.equal(hash, '#example?id=%E7%94%B2+%E4%B9%99&extra=%2B%26%3F%3D')
  assert.deepEqual(parseHash(hash), { page: 'example', params })
})

test('malformed escapes or invalid UTF-8 discard the entire query', () => {
  for (const bad of ['%', '%GG', '%E4%B8']) {
    assert.deepEqual(parseHash(`#reports?report=12&x=${bad}`), { page: 'reports', params: {} })
  }
})

test('empty and missing values are dropped without losing zero', () => {
  const params = { id: '', a: null, b: undefined }
  assert.equal(buildHash('example', params), '#example')
  assert.equal(buildHash('example', { ...params, c: 0 }), '#example?c=0')
})

test('the 64 character limit applies to each value before encoding', () => {
  const id = 'a'.repeat(64)
  assert.equal(buildHash('example', { id, tooLong: id + 'b' }), `#example?id=${id}`)
})

test('reading and rewriting the same link never pushes another entry', (t) => {
  const original = Object.getOwnPropertyDescriptor(globalThis, 'window')
  t.after(() => {
    if (original) Object.defineProperty(globalThis, 'window', original)
    else delete globalThis.window
  })
  const entries = ['#reports']
  globalThis.window = { location: {
    get hash() { return entries.at(-1) },
    set hash(value) { entries.push(value) },
  } }
  writeLink('reports', {})
  writeLink('reports', { report: 12 })
  const { page, params } = readLink()
  assert.deepEqual(params, { report: '12' })
  writeLink(page, params)
  assert.deepEqual(entries, ['#reports', '#reports?report=12'])
})

import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { FALLBACK, alpha, token, chartChrome } from './theme.js'

const css = readFileSync(new URL('../styles/tokens.css', import.meta.url), 'utf8')
const declared = Object.fromEntries([...css.matchAll(/(--[\w-]+)\s*:\s*([^;]+);/g)].map((m) => [m[1], m[2].trim()]))

test('every chart fallback matches the value declared in tokens.css', () => {
  for (const [name, value] of Object.entries(FALLBACK)) {
    assert.equal(declared[name]?.toLowerCase(), value, `${name} drifted from tokens.css`)
  }
})

test('without a document the fallbacks are served', () => {
  assert.equal(token('--up'), FALLBACK['--up'])
  assert.equal(chartChrome().layout.background.color, FALLBACK['--chart-bg'])
})

test('alpha appends a two-digit channel', () => {
  assert.equal(alpha('#ef5350', 0.4), '#ef535066')
  assert.equal(alpha('#ef5350', 1), '#ef5350ff')
  assert.equal(alpha('#ef5350aa', 0), '#ef535000')
})

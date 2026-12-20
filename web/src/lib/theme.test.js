import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { FALLBACK, alpha, token, chartChrome } from './theme.js'

const css = readFileSync(new URL('../styles/tokens.css', import.meta.url), 'utf8')
function declarations(selector) {
  const block = css.split(selector + ' {')[1].split('}')[0]
  return Object.fromEntries([...block.matchAll(/(--[\w-]+)\s*:\s*([^;]+);/g)].map((m) => [m[1], m[2].trim()]))
}
const declared = declarations(':root')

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

function contrast(foreground, background, palette = declared) {
  function luminance(name) {
    const value = palette[name]
    if (value.startsWith('var(')) return luminance(value.slice(4, -1))
    const rgb = value.slice(1).match(/../g).map((hex) => parseInt(hex, 16) / 255)
    const [red, green, blue] = rgb.map((v) => v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4)
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue
  }
  const a = luminance(foreground)
  const b = luminance(background)
  return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05)
}

test('daytime text, chart legends and actions remain readable on their surfaces', () => {
  const check = (foreground, background) => {
    const ratio = contrast(foreground, background)
    assert.ok(ratio >= 4.5, `${foreground} on ${background}: ${ratio.toFixed(2)}:1`)
  }
  for (const color of ['--text', '--text-2', '--text-dim', '--text-faint', '--accent-soft', '--accent-strong']) {
    for (const surface of ['--bg', '--bg-2', '--accent-tint-solid']) check(color, surface)
  }
  for (const color of ['--chart-text', '--ma-fast', '--ma-quick', '--ma-slow', '--violet',
    '--series-blue', '--series-teal', '--up', '--down']) check(color, '--chart-bg')
  for (const surface of ['--action', '--accent-hover']) check('--on-accent', surface)
})

test('navigation text and selection stay legible on the dark rail', () => {
  for (const ink of ['--nav-text', '--nav-muted', '--nav-selected']) {
    for (const surface of ['--bg-sidebar', '--nav-hover', '--nav-line']) {
      assert.ok(contrast(ink, surface) >= 4.5, `${ink} on ${surface}`)
    }
  }
})

test('reports keep dark surfaces, readable statuses and a high-contrast search action', () => {
  const reports = { ...declared, ...declarations('.main[data-page="reports"]:not([data-reports-theme="light"])') }
  assert.ok(contrast('--bg', '--nav-text', reports) >= 10)
  for (const ink of ['--text', '--text-2', '--text-dim', '--text-faint', '--accent-soft',
    '--success', '--gold', '--danger', '--violet']) {
    for (const surface of ['--bg', '--bg-2', '--bg-3']) {
      assert.ok(contrast(ink, surface, reports) >= 4.5, `${ink} on ${surface}`)
    }
  }
  for (const surface of ['--action', '--accent-hover']) {
    assert.ok(contrast('--on-accent', surface, reports) >= 4.5)
  }
})

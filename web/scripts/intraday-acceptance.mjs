// From web/, with the existing local Playwright installation. No live API or app session.
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { mkdir } from 'node:fs/promises'
import { createServer } from 'vite'
import react from '@vitejs/plugin-react'

const { chromium } = createRequire(import.meta.url)(process.env.PLAYWRIGHT_MODULE || 'playwright')
const output = '../output/tmp/intraday-' + Date.now()
const server = await createServer({ configFile: false, plugins: [react()],
  server: { host: '127.0.0.1', port: 0, hmr: false },
  optimizeDeps: { include: ['react', 'react-dom/client', 'lightweight-charts'] } })
const at = clock => '2026-12-18 ' + clock + ':00'
const trial = { name: '样本甲', ts_code: '600001.SH', at: at('11:00'), state: 'trial', volume_ratio: 2.1,
  confirmed_at: at('11:30'), price: 10, confirmation_ratio: 1.8, resistance: 9.9, market_state: 'neutral',
  stop: 9.7, risk_pct: 3, risk_limit_pct: 5, position_pct: 4 }
const broken = { ...trial, name: '样本乙', ts_code: '600002.SH', state: 'broken', at: at('10:00'),
  confirmed_at: at('10:30'), invalidated_at: at('11:00'), market_state: null, trial_at_confirmation_pct: 2 }
const report = { run_id: 'hour', as_of: at('11:30'), daily_as_of: '2026-12-17', created_at: at('11:35'),
  universe: 500, collected: 500, collection_failed: 0, score_scope: '模拟观察', minimum_score: 70, data: [],
  half_probes: { run_id: 'half', as_of: at('13:30'), covered: 500, universe: 500, historical_replay: true,
    probe_policy_revision: 'stock-led-v2', data: [trial, broken,
      { ...trial, at: at('13:30'), state: 'watch', price: null, market_state: null },
      { ...broken, at: at('11:00'), state: 'expired', price: null, trial_at_confirmation_pct: 0 },
      ...Array.from({ length: 410 }, (_, i) => ({ ...trial, name: '其他' + i, ts_code: String(601000 + i) + '.SH', volume_ratio: 1.5 }))] } }
const bars = ['10:00', '10:30', '11:00', '11:30', '13:30'].map(clock =>
  ({ bar_end: at(clock), open: 9.9, high: 10.1, low: 9.8, close: 10, volume: 100 }))
const errors = []
const reads = []
let fail = false
let browser
try {
  await mkdir(output, { recursive: true })
  await server.listen()
  const base = new URL(server.resolvedUrls.local[0])
  browser = await chromium.launch({ channel: 'msedge', headless: true, args: ['--disable-background-networking'] })
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 }, serviceWorkers: 'block' })
  page.setDefaultTimeout(8000)
  await page.clock.setFixedTime(new Date('2026-12-18T05:35:00Z'))
  page.on('pageerror', error => { errors.push(error.message); console.error(error.message) })
  await page.route('**/*', async route => {
    const url = new URL(route.request().url())
    if (url.origin === base.origin) {
      if (route.request().resourceType() === 'document') {
        const res = await route.fetch()
        return route.fulfill({ response: res, body: (await res.text()).replace('<script type="module" src="/src/main.jsx"></script>', '') })
      }
      if (!url.pathname.startsWith('/api')) return route.continue()
      const path = url.pathname.replace('/api/v1/market/', '')
      reads.push(path)
      if (path === 'industries') return route.fulfill({ json: { data: {} } })
      if (path === 'dashboard') return route.fulfill({ json: { run_id: 'close', data: [], as_of: at('15:00'),
        metadata: { universe: 500, config: {}, states: {}, eligible: 0 } } })
      if (path === 'intraday') return fail ? route.fulfill({ status: 503, json: { detail: '模拟读取失败' } }) : route.fulfill({ json: report })
      if (path.startsWith('half-probes/')) {
        const row = path.endsWith(trial.ts_code) ? trial : broken
        assert.equal(url.searchParams.get('run_id'), 'half')
        assert.equal(url.searchParams.get('at'), row.at)
        const data = bars.map(bar => ({
          ...bar, tracking_signal: bar.bar_end === row.at,
          probe_label: bar.bar_end === row.at ? '放量上试' : bar.bar_end === row.confirmed_at ? '收盘确认'
            : bar.bar_end === row.invalidated_at ? '支撑失守' : undefined,
        }))
        return route.fulfill({ json: { data, config: { selection_mode: 'tracking' } } })
      }
    }
    errors.push('Unmocked ' + url.pathname)
    return route.abort()
  })
  await page.goto(base.origin)
  await page.evaluate(async () => {
    await Promise.all(['tokens', 'base', 'components', 'shell'].map(name => import('/src/styles/' + name + '.css')))
    const React = (await import('/node_modules/.vite/deps/react.js')).default
    const { createRoot } = (await import('/node_modules/.vite/deps/react-dom_client.js')).default
    const { default: StockDashboard } = await import('/src/market/StockDashboard.jsx')
    const host = document.getElementById('root')
    host.style.padding = '16px'
    createRoot(host).render(React.createElement(StockDashboard, { user: { is_super_admin: true } }))
  })
  const button = name => page.getByRole('button', { name, exact: true })
  await button('刷新快照').waitFor()
  await button('盘中观察').click()
  const refresh = page.locator('.page-head').getByRole('button', { name: '刷新盘中观察' })
  await refresh.waitFor()
  const times = page.locator('.intraday-actions small')
  assert.match(await times.innerText(), /最后读取 .*\d+:\d+:\d+.*\n60F 观察截止 2026-12-18 11:30\n30F 观察截止 2026-12-18 13:30/)
  reads.length = 0
  await page.clock.setFixedTime(new Date('2026-12-18T05:35:20Z'))
  await refresh.click()
  // The refresh button can still be visible before the polling effect starts.
  await times.filter({ hasText: '13:35:20' }).waitFor()
  assert.match(await times.innerText(), /13:35:20/)
  assert.deepEqual(reads, ['intraday'])
  await button('刷新盘后快照').click()
  await button('刷新盘后快照').waitFor()
  assert.deepEqual(reads, ['intraday', 'dashboard'])
  const previous = await times.innerText()
  await page.clock.setFixedTime(new Date('2026-12-18T05:35:40Z'))
  fail = true
  await refresh.click()
  await page.locator('.intraday-watch [role=alert]').waitFor()
  assert.equal(await times.innerText(), previous)
  fail = false
  await refresh.click()
  await page.locator('.intraday-watch [role=alert]').waitFor({ state: 'hidden' })
  console.log('F14 OK: independent reads, both cutoffs and retention on error')

  await button('30F 提前观察 本轮 413').click()
  const cards = page.locator('.half-probe-grid article')
  assert.equal(await cards.count(), 12)
  assert.match(await page.locator('.half-probes header small').innerText(), /历史回放/)
  const search = page.getByLabel('查找标的')
  await page.getByRole('button', { name: /显示更多 30F/ }).click()
  assert.equal(await cards.count(), 36)
  reads.length = 0
  await cards.nth(1).getByRole('button').click()
  const canvas = page.locator('.probe-chart .trend-chart')
  await canvas.waitFor()
  assert.ok(await canvas.evaluate(el => {
    const rect = el.getBoundingClientRect()
    return rect.top >= 0 && rect.bottom <= innerHeight
  }))
  await search.fill('无匹配')
  await search.clear()
  assert.equal(await page.locator('.probe-chart').count(), 0)
  assert.ok(await search.evaluate(el => el === document.activeElement))
  assert.deepEqual(reads, ['half-probes/600001.SH'])
  console.log('F55 OK: chart in viewport with 36 cards, clearing search keeps input focus')
  await search.fill('样本甲')
  const filter = page.getByLabel('30F观察状态')
  async function checkCounts(count, total, stocks, state) {
    const label = `30F 提前观察 匹配 ${count} / 本轮 ${total}`
    await button(label).waitFor()
    assert.ok((await page.locator('.intraday-search small').innerText()).includes(label))
    assert.equal(await cards.count(), count)
    const text = await page.locator('.intraday-counts').innerText()
    assert.ok(text.includes(state) && text.includes(`事件 ${count} 条 · 去重股票 ${stocks} 只`))
  }
  await checkCounts(2, 413, 1, '观察及突破记录')
  await filter.selectOption('trial')
  await checkCounts(1, 411, 1, '首笔试仓候选')
  await filter.selectOption('risk')
  await checkCounts(0, 0, 0, '超出风险上限')
  await filter.selectOption('all')
  await search.fill('样本')
  await checkCounts(4, 414, 2, '全部记录')
  await filter.selectOption('signals')
  await checkCounts(3, 413, 2, '观察及突破记录')
  console.log('F15 OK: 414 events, search, state filters, duplicate stock and zero results')

  const first = cards.filter({ hasText: '首笔试仓候选' })
  const second = cards.filter({ hasText: '支撑失守' })
  for (const [card, estimate] of [[first, '首笔上限 4% 净值'], [second, '当时首笔上限 2% 净值']]) {
    const value = card.locator('.probe-estimate')
    assert.equal(await value.innerText(), '观察估算 · ' + estimate)
    assert.ok(await value.evaluate(el => getComputedStyle(el).fontWeight === '400' && el.getClientRects().length > 0))
    assert.match(await card.innerText(), /收盘突破[^]*风险 3%[^]*观察估算/)
  }
  assert.match(await second.innerText(), /支撑失守[^]*11:00 跌破防守[^]*观察估算/)
  console.log('F56 OK: visible estimates, normal weight, risk and invalidation first')

  for (const width of [1280, 390, 1366, 1920]) {
    await page.setViewportSize({ width, height: 844 })
    await page.screenshot({ path: output + '/' + width + '.png', fullPage: true })
    reads.length = 0
    const toggle = first.getByRole('button')
    await toggle.click()
    const region = page.getByRole('region', { name: /30F 走势.*样本甲.*11:00/ })
    await region.getByRole('slider').waitFor()
    assert.equal(await toggle.innerText(), '收起走势')
    assert.equal(await toggle.getAttribute('aria-expanded'), 'true')
    assert.ok(await first.evaluate(el => el.nextElementSibling.id === el.querySelector('button').getAttribute('aria-controls')))
    assert.ok(await region.evaluate(el => el.getBoundingClientRect().top < innerHeight && el === document.activeElement))
    assert.ok(await canvas.evaluate(el => el.getBoundingClientRect().top < innerHeight))
    assert.deepEqual(reads, ['half-probes/600001.SH'])
    assert.deepEqual(await page.locator('.intraday-actions,.intraday-views,.half-probes,.half-probe-grid article,.probe-chart')
      .evaluateAll(nodes => nodes.filter(el => el.scrollWidth > el.clientWidth + 1 || el.getBoundingClientRect().right > innerWidth).map(el => el.className)), [])
    await page.screenshot({ path: output + '/' + width + '-chart.png', fullPage: true })
    const events = page.locator('.probe-chart .trend-probe-events li')
    assert.equal(await events.count(), 2)
    assert.deepEqual(await events.allTextContents(), ['1 · 12/18 11:00 放量上试', '2 · 12/18 11:30 收盘确认'])
    const probe = events.first().getByRole('button', { name: '定位到 12/18 11:00 放量上试', exact: true })
    const confirmation = events.nth(1).getByRole('button', { name: '定位到 12/18 11:30 收盘确认', exact: true })
    await confirmation.click()
    assert.equal(await canvas.getAttribute('aria-valuenow'), '4')
    assert.match(await canvas.getAttribute('aria-valuetext'), /^12\/18 11:30，/)
    await probe.press('Enter')
    assert.equal(await canvas.getAttribute('aria-valuenow'), '3')
    await confirmation.press('Space')
    assert.equal(await canvas.getAttribute('aria-valuenow'), '4')
    assert.deepEqual(reads, ['half-probes/600001.SH'])
    console.log('F19 OK:', width, 'ordered 30F events, click and keyboard navigation without new reads')
    await toggle.click()
    assert.equal(await toggle.innerText(), '查看 30F 走势')
    assert.ok(await toggle.evaluate(el => el === document.activeElement))
    assert.deepEqual(reads, ['half-probes/600001.SH'])
    await toggle.click()
    await region.getByRole('slider').waitFor()
    await second.getByRole('button').click()
    await page.getByRole('region', { name: /30F 走势.*样本乙.*10:00/ }).getByRole('slider').waitFor()
    assert.equal(await region.count(), 0)
    await page.getByRole('button', { name: /返回该股.*样本乙/ }).press('Enter')
    assert.ok(await second.getByRole('button').evaluate(el => el === document.activeElement))
    assert.equal(await page.locator('.probe-chart').count(), 0)
    assert.deepEqual(reads, ['half-probes/600001.SH', 'half-probes/600001.SH', 'half-probes/600002.SH'])
    console.log('F55 OK:', width, 'single chart, request identity, collapse, return focus, no overflow')
  }
  assert.deepEqual(errors, [])
  console.log('Screenshots', output)
} finally {
  await browser?.close()
  await server.close()
}

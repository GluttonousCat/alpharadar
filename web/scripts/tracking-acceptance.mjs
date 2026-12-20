// Run from web with the existing Playwright installation. No app bootstrap or live API.
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { mkdir } from 'node:fs/promises'
import { createServer } from 'vite'

const { chromium } = createRequire(import.meta.url)(process.env.PLAYWRIGHT_MODULE || 'playwright')
const server = await createServer({ server: { host: '127.0.0.1', port: 0, hmr: false }, configFile: false,
  plugins: [(await import('@vitejs/plugin-react')).default()], optimizeDeps: { include: ['react', 'react-dom/client', 'lightweight-charts'] } })
const output = '../output/tmp/tracking-' + Date.now()
const errors = []
const threshold = { operator: '＞', label: '评分 ＞ 77.5 分（正式共振模式，严格大于）', relation: '跟踪池纳入达标的观察候选和入场候选。' }
const dates = ['2026-12-18', '2026-12-10', '2026-12-09'].map(date => ({ date, run_id: date }))
const cutoff = { as_of: '2026-12-18 15:00:00', query_date: '2026-12-20', quote_as_of: '2026-12-17 15:00:00' }
const rows = [1, 2].map(n => ({ name: '样本股票' + n, ts_code: '60000' + n + '.SH', first_seen: '2026-12-10',
  score: 77.51, first_run_id: dates[1].date, episode_id: String(n).repeat(24), seen_count: 1, threshold,
  follow_up: { path: [], horizons: {}, latest_return_pct: null }, quote_as_of: cutoff.quote_as_of }))
const bars = Array.from({ length: 1200 }, (_, i) => {
  const day = new Date(Date.UTC(2026, 11, 17 - (1199 - i)))
  const date = day.toISOString().slice(0, 10)
  return { bar_end: date + ' 15:00:00', tracking_signal: date === '2026-12-10', open: 10, close: 10.2,
    high: 10.4 + Math.sin(i / 5) / 10, low: 9.9, volume: 100 + i, weekend: [0, 6].includes(day.getUTCDay()) }
}).filter(bar => !bar.weekend)

const requests = []
let failDetail = true
function fixture(url) {
  requests.push(url.pathname)
  if (url.pathname.includes('/tracking/episodes/')) {
    const id = url.pathname.split('/').at(-1)
    assert.equal(url.searchParams.get('as_of'), '2026-12-18')
    assert.equal(url.searchParams.get('snapshot_id'), 'a'.repeat(24))
    assert.equal(url.searchParams.get('ts_code'), rows.find(r => r.episode_id === id).ts_code)
    return { episode_id: id, reason: '首见解释' + id[0], observations: [{ date: dates[1].date, state: '每日观察' + id[0], score: 77.51 }] }
  }
  if (url.pathname.endsWith('/tracking/episodes')) {
    const view = url.searchParams.get('view')
    const list = [...rows, ...Array.from({ length: 99 }, (_, i) => ({ ...rows[0], name: '候选' + i,
      episode_id: 'extra' + i, ts_code: 'code' + i, score: i === 98 ? 99 : 65, first_seen: i === 98 ? '2026-12-08' : '2026-12-09',
      board: '科创板', ever_eligible: true, pattern: 'base_rebound',
      follow_up: { ...rows[0].follow_up, latest_return_pct: i } }))]
    const columns = ['episode_id', 'ts_code', 'name', 'first_seen', 'first_run_id', 'score', 'seen_count',
      'ever_eligible', 'pattern', 'quote_as_of', 'board', 'threshold', 'follow_up']
    const data = list.map(row => columns.map(key => {
      if (key === 'board') return row.board ? 1 : 0
      if (key === 'threshold') return 0
      if (key === 'follow_up') return [row.follow_up.latest_return_pct, {}, []]
      return row[key]
    }))
    return { ...cutoff, view, data, columns, dictionaries: { board: ['主板', '科创板'] }, thresholds: [threshold],
      follow_columns: ['latest_return_pct', 'horizons', 'path'], snapshot_id: 'a'.repeat(24), signal_dates: [dates[1].date], threshold,
      summary: { stocks: list.length, count: list.length, measured: 99 } }
  }
  if (url.pathname.endsWith('/tracking')) {
    const signal = url.searchParams.get('signal_date') || dates[0].date
    const data = signal === dates[1].date ? rows : []
    return { ...cutoff, signal_date: signal, run_id: signal, dates, threshold, data,
      quote_as_of: data.length ? cutoff.quote_as_of : null, summary: { count: data.length, measured: 0 },
      previous_candidate_date: signal === dates[0].date ? dates[1].date : null }
  }
  if (rows.some(row => url.pathname.endsWith('/tracking/' + row.ts_code))) {
    return { ...cutoff, data: bars, signal_close: 10.2, config: { selection_mode: 'tracking' } }
  }
}

let browser
try {
  await mkdir(output, { recursive: true })
  await server.listen()
  const base = new URL(server.resolvedUrls.local[0])
  browser = await chromium.launch({ channel: 'msedge', headless: true, args: ['--disable-background-networking'] })
  const page = await browser.newPage({ viewport: { width: 390, height: 844 }, serviceWorkers: 'block' })
  page.setDefaultTimeout(8000)
  page.on('pageerror', error => errors.push(error.message))
  await page.route('**/*', async route => {
    const url = new URL(route.request().url())
    if (url.origin === base.origin) {
      if (route.request().resourceType() === 'document') {
        const res = await route.fetch()
        return route.fulfill({ response: res, body: (await res.text()).replace('<script type="module" src="/src/main.jsx"></script>', '') })
      }
      if (!url.pathname.startsWith('/api')) return route.continue()
      const json = fixture(url)
      if (failDetail && url.pathname.endsWith('/' + rows[0].episode_id)) {
        failDetail = false
        return route.fulfill({ status: 503, json: { detail: '稍后再试' } })
      }
      if (json) return route.fulfill({ json })
    }
    errors.push('Unmocked ' + url.pathname)
    return route.abort()
  })
  await page.goto(base.origin)
  await page.evaluate(async () => {
    // Record where the real chart paints the first-seen label, including its canvas transform.
    const draw = CanvasRenderingContext2D.prototype.fillText
    CanvasRenderingContext2D.prototype.fillText = function (label, x, y, ...args) {
      if (label === '首见日') window.marker = this.getTransform().transformPoint({ x, y }).x / this.canvas.width
      return draw.call(this, label, x, y, ...args)
    }
    await Promise.all(['styles/tokens', 'styles/base', 'styles/components', 'market/dashboard'].map(name => import('/src/' + name + '.css')))
    const React = (await import('/node_modules/.vite/deps/react.js')).default
    const { createRoot } = (await import('/node_modules/.vite/deps/react-dom_client.js')).default
    const { default: SignalTracking } = await import('/src/market/SignalTracking.jsx')
    const host = document.getElementById('root')
    host.className = 'trend-board'
    host.style.paddingInline = '16px'
    const root = createRoot(host)
    window.mount = revision => root.render(React.createElement(SignalTracking, { industries: {}, revision }))
    window.mount(0)
  })
  const button = name => page.getByRole('button', { name, exact: true })
  const text = () => page.locator('.signal-tracking').innerText()
  const checkWidth = async () => assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth &&
    [...document.querySelectorAll('.tracking-chart-controls button, .tracking-stats p')].every(el => el.getBoundingClientRect().right <= innerWidth + 1)), true)
  await page.locator('.tracking-stock').first().waitFor()
  assert.equal(await page.locator('.tracking-stock').count(), 100)
  assert.equal(await page.locator('.tracking-stock').getByText('候选98').count(), 0)
  assert.deepEqual(requests, ['/api/v1/market/tracking/episodes'])
  const firstHistory = page.locator('.tracking-history').first()
  await firstHistory.locator('summary').click()
  await firstHistory.getByRole('alert').waitFor()
  await firstHistory.screenshot({ path: output + '/retry.png' })
  assert.equal(await page.locator('.tracking-stock').count(), 100)
  await firstHistory.getByText('重试明细').click()
  await firstHistory.getByText(/每日观察1/).waitFor()
  await firstHistory.locator('summary').click()
  await firstHistory.locator('summary').click()
  await firstHistory.getByText(/每日观察1/).waitFor()
  await page.getByRole('button', { name: /查看图表 · 样本股票1/ }).click()
  await page.getByText(/首见解释1/).waitFor()
  assert.equal(requests.filter(p => p.endsWith(rows[0].episode_id)).length, 2)
  assert.equal(requests.filter(p => p.endsWith('/episodes')).length, 1)
  await page.getByRole('button', { name: /查看图表 · 样本股票2/ }).click()
  await page.getByText(/首见解释2/).waitFor()
  for (const sort of ['score', 'return']) {
    await page.getByLabel('跟踪排序').selectOption(sort)
    assert.match(await page.locator('.tracking-stock').first().innerText(), /候选98/)
  }
  await page.getByLabel('跟踪排序').selectOption('recent')
  await page.getByLabel('搜索跟踪股票').fill('候选98')
  for (const [label, value] of [['跟踪候选状态', 'entry'], ['跟踪机会类型', 'base_rebound'], ['跟踪板块', '科创板']]) {
    await page.getByLabel(label).selectOption(value)
    assert.equal(await page.locator('.tracking-stock').count(), 1)
    await page.getByLabel(label).selectOption('')
  }
  await page.getByLabel('搜索跟踪股票').fill('')
  await checkWidth()
  const sticky = await page.locator('.tracking-table-wrap').evaluate(el => {
    const first = el.querySelector('tbody td')
    const x = first.getBoundingClientRect().left
    el.scrollLeft = 230
    const pinned = el.scrollLeft > 0 && Math.abs(x - first.getBoundingClientRect().left) < 1
    el.scrollLeft = 0
    return pinned
  })
  assert.ok(sticky)
  await button('已归档').click()
  await page.locator('.tracking-stats').getByText(threshold.label, { exact: false }).waitFor()
  await firstHistory.locator('summary').click()
  await firstHistory.getByText(/每日观察1/).waitFor()
  assert.equal(requests.filter(p => p.endsWith(rows[0].episode_id)).length, 3)
  const freshDetail = page.waitForResponse(response => response.url().includes(rows[0].episode_id))
  await page.evaluate(() => window.mount(2))
  await freshDetail
  await firstHistory.getByText(/每日观察1/).waitFor()
  assert.equal(requests.filter(p => p.endsWith(rows[0].episode_id)).length, 4)
  await page.evaluate(() => { window.marker = null })
  await button('按日复盘').click()
  await page.getByText('该交易日快照没有达标标的').waitFor()
  assert.doesNotMatch(await text(), /今日|收盘|调整筛选|点击行|0\s*\/\s*0/)
  assert.match(await text(), /暂无可统计样本/)
  await checkWidth()
  await page.screenshot({ path: output + '/empty.png' })
  await page.getByRole('button', { name: /查看上一个有记录的日期/ }).press('Enter')
  await page.locator('.tracking-stock').first().waitFor()
  assert.equal(await page.getByLabel('入选日期', { exact: true }).inputValue(), dates[1].date)
  assert.equal(await button('按日复盘').getAttribute('aria-pressed'), 'true')
  assert.match(await text(), /最近交易日 12-18 15:00/)
  assert.match(await text(), /首见 77\.51 分/)
  assert.doesNotMatch(await text(), /今日|收盘|0\s*\/\s*0/)
  await page.getByLabel('搜索跟踪股票').fill('没有这只股票')
  await button('清除筛选').press('Space')
  await page.locator('.tracking-stock').first().waitFor()
  await page.getByRole('button', { name: /查看图表 · 样本股票1/ }).press('Enter')
  await page.waitForFunction(() => document.activeElement.classList.contains('tracking-chart-panel') && window.marker > 0 && window.marker < .9)
  assert.match(await page.locator('#tracking-chart-heading').innerText(), /日K · 数据截至 2026-12-17 15:00/)
  assert.equal((await text()).split(threshold.label).length, 3)
  await checkWidth()
  await page.screenshot({ path: output + '/chart.png' })
  await page.setViewportSize({ width: 1366, height: 768 })
  await button('定位入选日').click()
  await button('近5年').click()
  await page.waitForFunction(() => window.marker > .9)
  const refreshed = page.waitForResponse(response => response.url().includes('/tracking/600001.SH'))
  await page.evaluate(() => { window.marker = null; window.mount(1) })
  await refreshed
  await page.waitForFunction(() => window.marker > .9)
  await button('回到列表').press('Enter')
  assert.equal(await page.locator('.tracking-stock').first().evaluate(el => el === document.activeElement), true)
  await page.evaluate(() => { window.marker = null })
  await page.getByRole('button', { name: /查看图表 · 样本股票2/ }).press('Space')
  await page.waitForFunction(() => window.marker > 0 && window.marker < .9)
  assert.match(await page.locator('#tracking-chart-heading').innerText(), /样本股票2/)
  await page.screenshot({ path: output + '/second.png' })
  await page.evaluate(() => { window.marker = null })
  await button('60F').click()
  await page.waitForFunction(() => window.marker > 0 && window.marker < .9)
  assert.match(await page.locator('#tracking-chart-heading').innerText(), /60F · 数据截至 2026-12-17 15:00/)
  await page.getByLabel('入选日期', { exact: true }).selectOption(dates[2].date)
  await page.getByText('已是最早有记录的日期').waitFor()
  assert.deepEqual(errors, [])
  console.log('Tracking keyboard, dates, thresholds, empty states, chart windows and widths passed.', output)
} catch (error) {
  console.error(errors)
  throw error
} finally {
  await browser?.close()
  await server.close()
}

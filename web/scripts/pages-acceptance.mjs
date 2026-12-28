// Run from web. Only a local frontend is used; every API is mocked in a fresh context.
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { mkdir, writeFile } from 'node:fs/promises'

const require = createRequire(import.meta.url)
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright')
const base = new URL(process.env.PAGES_TEST_URL || 'http://127.0.0.1:5174')
assert.ok(['127.0.0.1', 'localhost', '[::1]'].includes(base.hostname) && !base.username && !base.password, 'Only a local frontend URL is allowed')
const output = process.env.PAGES_OUTPUT_DIR || '../output/pages-verification'
await mkdir(output, { recursive: true })
const browser = await chromium.launch({ channel: 'msedge', headless: true, args: ['--disable-features=LocalNetworkAccessChecks'] })
const results = { emptyStates: {}, layouts: [], interactions: {}, dates: {}, errors: [], resizeNotifications: [], unmocked: [] }
const asOf = '2026-12-18 15:00:00'
const stock = { ts_code: '600001.SH', name: '验收公司', board: '主板', indices: ['000300.SH'], score: 80, eligible: true, state: '突破候选', metrics: { close: 10, efficiency: 0.5, adx: 25, daily_amount: 100000000 }, checks: [], reason: '隔离模拟筛选依据', membership_date: '2026-12-18' }
const freshness = { expected_date: '2026-12-18', snapshot_as_of: asOf, snapshot_run_id: 'fixture', job: { status: 'done' } }
const metadata = { config: { selection_mode: 'dual', fast: 8, slow: 21 }, universe: 5000, eligible: 0, states: {}, as_of: asOf, data_latest: asOf, factor_latest: '2026-12-18', market_breadth: { day: { advance: 0.48, median_pct: -0.25 }, hour: { advance: 0.55, median_pct: 0.12 }, sectors: { day: 0.48, hour: 0.55, count: 120 }, observed_returns: 5000 } }
function snapshot(data = [], progress = freshness) { return { run_id: 'fixture', as_of: asOf, version: 'v1.0', metadata, data, freshness: progress } }
function chain(withDates) {
  const market = { as_of: '20261218', window_start: '20260624', benchmark_as_of: '20261218' }
  const periods = [{ end_date: '20260930', ann_date: '20261030', members: 3 }]
  const data_scope = {
    market: { ...market, trading_days_max: 120 },
    financial: { periods, missing: 0 },
    reports: {
      heat: { start: '20260623', end: '20261219' },
      hits: { start: '20251220', end: '20261219' }, data_start: '20251220',
    },
  }
  const dates = { ...market, trading_days: 120, fin_periods: periods, fin_missing: 0 }
  const nodes = [{
    id: 'node', name: '组装', strong_count: 1, medium_count: 1, weak_count: 1, report_heat_6m: 20,
    metrics: { excess_120d: 10.2, excess_20d: 2.1, or_yoy_median: 3.2, ...(withDates ? { ...dates, as_of: '20261217' } : {}) },
    members: ['甲公司', '乙公司', '丙公司'].map((name, index) => ({
      name, ts_code: `60000${index}.SH`, tier: '强', report_hits: 20,
      evidence: '主营业务证据（2025-12-31），原文出处与占比核对。'.repeat(5),
      ...(withDates ? {
        mainbz_items: '主营产品与应用场景'.repeat(8), mainbz_share: 35,
        mainbz_end_date: index === 0 ? '20260630' : '20251231',
        mainbz_sales: 35000000, mainbz_total: 100000000,
      } : {}),
    })),
  }]
  if (withDates) nodes.push({ id: 'same', name: '封装', metrics: dates, members: [] })
  return { chain: { name: '隔离验收产业链' }, benchmark: '沪深300', nodes, ...(withDates ? { data_scope } : {}) }
}

async function open(fixture, hash = 'market', width = 1055) {
  const context = await browser.newContext({ viewport: { width, height: 900 }, serviceWorkers: 'block' })
  // Fail closed for API requests that bypass our fetch mock, and all external requests.
  await context.route('**/*', async (route) => {
    const url = new URL(route.request().url())
    if (url.pathname.startsWith('/api') || url.origin !== base.origin) {
      results.unmocked.push(`${route.request().method()} ${url.pathname}`)
      return route.abort()
    }
    return route.continue()
  })
  await context.addInitScript(({ fixture, user }) => {
    localStorage.setItem('aiass_token', 'isolated-fixture')
    localStorage.setItem('aiass_user', JSON.stringify(user))
    const state = window.__pagesFixture = { fixture, calls: [], unknown: [], writes: [], events: 0, blockStorage: false, windowErrors: [] }
    // Vite handles window errors before Playwright's pageerror fires. Keep these visible too.
    window.addEventListener('error', (event) => { state.windowErrors.push(event.message) })
    window.addEventListener('chat:pending', () => { state.events++ })
    const store = Storage.prototype.setItem
    Storage.prototype.setItem = function (key, value) {
      if (this === sessionStorage && key === 'chat:pending') {
        if (state.blockStorage) throw new DOMException('Mock storage unavailable', 'SecurityError')
        state.writes.push({ key, value })
      }
      return store.call(this, key, value)
    }
    const nativeFetch = window.fetch.bind(window)
    window.fetch = async (input, options = {}) => {
      const url = new URL(typeof input === 'string' ? input : input.url, location.href)
      if (!url.pathname.startsWith('/api')) return nativeFetch(input, options)
      state.calls.push({ path: url.pathname, at: performance.now() })
      const json = (value, status = 200) => new Response(JSON.stringify(value), { status, headers: { 'Content-Type': 'application/json' } })
      if (url.pathname === '/api/auth/me') return json(user)
      if (url.pathname === '/api/v1/market/industries') return json({ data: { '600001.SH': '测试行业' } })
      if (url.pathname === '/api/v1/market/dashboard') return fixture.noSnapshot ? json({ detail: '尚未生成趋势快照，请运行 python -m workflows.market.scan_trend' }, 503) : json(fixture.snapshot)
      if (url.pathname === '/api/v1/market/freshness') return json(fixture.freshness)
      if (url.pathname === '/api/v1/market/stocks/search') return json({ query: url.searchParams.get('q'), run_id: 'fixture', as_of: '2026-12-18 15:00:00', truncated: false, items: [{ ts_code: '600001.SH', symbol: '600001', name: '验收公司', market: '主板', industry_l2: null, listed: true, match: 'code', screen: { in_snapshot: true, name: '验收公司', state: '突破候选', eligible: true, score: 80, pattern_label: null } }] })
      if (url.pathname === '/api/v1/market/dashboard/600001.SH') return json({ data: [], as_of: '2026-12-18 15:00:00' })
      if (url.pathname === '/api/v1/chains') return json({ chains: [{ chain_id: 'fixture', name: '隔离验收产业链', desc: '模拟数据，用于界面验收', drivers: ['测试驱动'] }] })
      if (url.pathname === '/api/v1/chains/fixture/analysis') return json(fixture.chain)
      if (url.pathname === '/api/v1/agent/runs') return json({ run_id: 'mock-run' })
      if (url.pathname === '/api/v1/agent/runs/mock-run/events') return new Response('event: done\ndata: {"seq":1}\n\n', { headers: { 'Content-Type': 'text/event-stream' } })
      state.unknown.push(url.pathname)
      throw new Error(`Unmocked API: ${url.pathname}`)
    }
  }, { fixture, user: { user_id: 'pages-fixture', username: '隔离验收', role: 'admin', is_super_admin: true } })
  const page = await context.newPage()
  page.on('pageerror', (error) => results.errors.push(error.message))
  page.on('console', (message) => { if (message.type() === 'error') results.errors.push(message.text()) })
  await page.clock.setFixedTime(new Date('2026-12-18T08:00:00Z'))
  await page.goto(`${base.origin}/#${hash}`)
  await page.locator(hash === 'chain' ? '.chain-grid' : fixture.noSnapshot ? '.trend-notice.error' : '.trend-overview').waitFor()
  return { context, page }
}
async function close({ context, page }) {
  results.unmocked.push(...await page.evaluate(() => window.__pagesFixture.unknown))
  const windowErrors = await page.evaluate(() => window.__pagesFixture.windowErrors)
  for (const message of windowErrors) {
    if (message === 'ResizeObserver loop completed with undelivered notifications.') results.resizeNotifications.push(message)
    else results.errors.push(message)
  }
  await context.close()
}
async function layout(page, label, width) {
  await page.setViewportSize({ width, height: 900 })
  await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))))
  const dimensions = await page.evaluate(() => {
    const doc = document.documentElement
    const surface = document.querySelector(location.hash === '#chain' ? '.chain-page' : '.trend-board')
    const visible = [...surface.querySelectorAll('*')].filter((el) => el.getClientRects().length && getComputedStyle(el).position !== 'fixed')
    return { scrollWidth: doc.scrollWidth, clientWidth: doc.clientWidth, surfaceScrollWidth: surface.scrollWidth, surfaceClientWidth: surface.clientWidth,
      outside: visible.filter((el) => !el.closest('.chain-evidence, .trend-chart, .trend-tabs') && el.getBoundingClientRect().right > doc.clientWidth + 1).slice(0, 5).map((el) => el.className || el.tagName) }
  })
  results.layouts.push({ page: label, width, ...dimensions })
  await page.screenshot({ path: `${output}/${label}-${width}.png`, fullPage: true })
  // Keep collecting every width before asserting, so an overflow report is reviewable.
}

// B9 uses real source components in an isolated Vite document. No app bootstrap,
// credentials, backend or database; unexpected requests fail closed.
async function accessibility() {
  const checks = results.accessibility = { keyboard: {}, surfaces: [], screenReader: '未执行', physicalTouch: '未执行' }
  const context = await browser.newContext({ viewport: { width: 1055, height: 900 }, serviceWorkers: 'block', reducedMotion: 'reduce' })
  await context.route('**/*', async (route) => {
    const url = new URL(route.request().url())
    if (url.origin !== base.origin || url.pathname.startsWith('/api')) {
      results.unmocked.push(`${route.request().method()} ${url.pathname}`)
      return route.abort()
    }
    if (route.request().resourceType() === 'document') {
      const response = await route.fetch()
      return route.fulfill({ response, body: (await response.text()).replace('<script type="module" src="/src/main.jsx"></script>', '') })
    }
    return route.continue()
  })
  const page = await context.newPage()
  page.on('pageerror', (error) => results.errors.push(error.message))
  page.on('console', (message) => { if (message.type() === 'error') results.errors.push(message.text()) })
  await page.goto(base.origin)
  await page.evaluate(async () => {
    window.__b9unknown = []
    window.addEventListener('error', (event) => window.__b9unknown.push(event.message))
    const nativeFetch = window.fetch.bind(window)
    window.fetch = (input, options) => {
      const url = new URL(typeof input === 'string' ? input : input.url, location.href)
      // SignalTracking now reads episodes through authorizedFetch for its request ID.
      if (url.pathname === '/api/v1/market/tracking/episodes' && url.searchParams.get('view') === 'active') {
        return Promise.resolve(Response.json(window.__b9mocks.marketTrackingEpisodes))
      }
      if (url.pathname.startsWith('/api')) {
        window.__b9unknown.push(url.pathname)
        throw new Error(`Unmocked fetch: ${url.pathname}`)
      }
      return nativeFetch(input, options)
    }
    localStorage.setItem('aiass_user', JSON.stringify({ user_id: 'b9-fixture', username: '隔离验收', role: 'admin' }))
    await Promise.all(['/src/styles/tokens.css', '/src/styles/base.css', '/src/styles/components.css', '/src/styles/shell.css', '/src/quant/quant.css', '/src/market/dashboard.css'].map((path) => import(/* @vite-ignore */ path)))
    const React = (await import('/node_modules/.vite/deps/react.js')).default
    const { createRoot } = (await import('/node_modules/.vite/deps/react-dom_client.js')).default
    const { platformApi } = await import('/src/platformApi.js')
    const calls = window.__b9calls = []
    const report = { report_id: 1, title: '隔离研报', analysis_status: 'done', analysis_json: null, forecasts: [{ metric: 'eps', period: '2027', value: 2, unit: '元' }] }
    const rows = [1, 2].map((n) => ({ ts_code: `60000${n}.SH`, name: `隔离股票${n}`, episode_id: `e${n}`, first_run_id: 'fixture', first_seen: `2026-12-${19 - n}`, observations: [], seen_count: 1, score: 80, follow_up: { path: [], horizons: {}, latest_return_pct: null } }))
    const defaults = { name: '隔离策略', universe: 'mainboard', mode: 'template', entry: { family: 'both', min_body_atr: .2, min_volume_ratio: .8, cooldown_bars: 12, min_risk_pct: .8, max_risk_pct: 4, min_daily_amount: 30000000 }, execution: { initial_cash: 100000, entry_plan: 'single', exit_plan: 'single', max_positions: 10, position_weight: .1, risk_budget_pct: .35, exit_policy: 'protected', take_profit_r: 3, max_holding_bars: 20, profit_first_pct: 5, profit_second_pct: 8 } }
    const fill = { time: '2026-12-18T10:00:00', decision_time: '2026-12-17T15:00:00', side: 'buy', quantity: 100, price: 10, notional: 1000, fee: 5, pnl: 0, reason: 'probe' }
    const trade = { ts_code: '600001.SH', name: '隔离股票', entry_time: fill.time, exit_time: fill.time, last_quote: fill.time, entry_price: 10, exit_price: 10, pnl: 0, return_pct: 0, market_value: 1000, unrealized_pnl: 0, fills: [fill], buy_legs: 1, sell_legs: 0, fees: 5 }
    const legacy = { run_id: 'legacy', strategy_id: 'dual_volume_release', strategy_version: 'v1.6', universe_mode: 'combined', timeframe: '60F', start: '2026-01-01', end: '2026-12-18', config: defaults.execution, diagnostics: { warnings: [] }, metrics: { closed_trades: 1 }, equity: [], trades: [trade], open_positions: [trade] }
    const pool = { ...legacy, run_id: 'pool', strategy_id: 'dual_volume_elastic', strategy_version: 'v2.0', execution_version: 'elastic-2-0-pool', diagnostics: { access_mode: 'pool' }, equity: [{ date: '2026-12-18', equity: 100000, decision_policy: { state: 'full', exposure_cap: .8, risk_multiplier: 1, allow_add: true, entry_weights: [.5, .3, .2], exit_weights: [.2, .3, .5], take_profit_pct: [5, 8] } }] }
    const monitor = { metrics: { sessions: ['running', 'done', 'error'].map((status) => ({ status, path: 'fast', text: `隔离会话 ${status} ${'复核研报预测出处与模型执行轨迹'.repeat(3)}`, start: Date.now() / 1000 })), tools: { fixture: { calls: 1, fails: 0, ms: 10 } }, llm: { agent: { calls: 1, fails: 0, pt: 1, ct: 1 } } }, pg: { ok: true, pipeline: {}, freshness: [{ table_name: '隔离数据', updated_at: '2026-12-18' }] } }
    const mocks = {
      reports: { items: [report], total: 1 }, reportDetail: report,
      analyzeReportStream: (id, receive) => {
        if (id !== report.report_id) throw Error('Unexpected report')
        const controller = new AbortController()
        const promise = Promise.resolve().then(() => {
          receive({ type: 'data', data: { forecasts: report.forecasts } })
          receive({ type: 'done' })
        })
        return { signal: controller.signal, abort: () => controller.abort(), promise }
      },
      marketTrackingEpisodes: { data: rows, summary: { count: 2, stocks: 2, measured: 0 }, as_of: '2026-12-18' },
      marketTrackingChart: { data: [] },
      marketClosingReview: { dates: ['2026-12-18'], day: '2026-12-18', universe: 10, unclassified: 0, sectors: [{ industry: '隔离行业', state: '多数共涨', count: 10, lows: 0, history: 10, advances: 8, weighted: 1, median: 1 }] },
      marketLimitBoard: { dates: ['2026-12-18'], expected_date: '2026-12-18', history: [], snapshot: { trade_date: '2026-12-18', market: { advancing: 1, declining: 1, flat: 0, turnover: 1000 }, pools: Object.fromEntries(['up', 'broken', 'down'].map((pool) => [pool, [{ ts_code: '600001.SH', name: '隔离股票', board: '主板', streak: 1, change_pct: 10, price: 10 }]])) } },
      listUsers: { items: [{ user_id: 'b9-fixture', username: '隔离账号', role: 'admin', is_active: true }] },
      monitorStream: (onEvent) => { queueMicrotask(() => onEvent({ state: monitor })); return { promise: new Promise(() => {}), abort() {} } },
      quantAvailability: { available_end: '2026-12-18' },
      quantWorkspace: { defaults, drafts: [], tasks: [{ id: 'fixture', spec: defaults, request: { start: '2026-01-01', end: '2026-12-18' }, created_at: '2026-12-18', status: 'completed' }] },
      quantStrategies: { data: [{ id: legacy.strategy_id, version: legacy.strategy_version, name: '隔离报告' }] },
      quantBacktests: { data: [legacy] }, quantBacktest: () => mocks.quantBacktests.data[0],
    }
    for (const key of Object.keys(platformApi)) platformApi[key] = (...args) => {
      calls.push(key)
      if (!(key in mocks)) {
        window.__b9unknown.push(key)
        throw new Error(`Unmocked component method: ${key}`)
      }
      const result = typeof mocks[key] === 'function' ? mocks[key](...args) : mocks[key]
      return key === 'monitorStream' || key === 'analyzeReportStream' ? result : Promise.resolve(result)
    }
    const root = createRoot(document.getElementById('root'))
    window.__b9mount = async (path, props = {}) => {
      root.render(null)
      await new Promise(requestAnimationFrame)
      const { default: Component } = await import(/* @vite-ignore */ path)
      root.render(React.createElement(Component, props))
    }
    window.__b9mocks = mocks
    window.__b9pool = pool
    window.__b9fills = [fill]
    const table = { columns: ['stock_name', 'end_date', 'revenue'], data: [2024, 2025, 2026].map((year) => ({ stock_name: '隔离公司', end_date: `${year}-12-31`, revenue: year * 1000 })) }
    localStorage.setItem('radar:chats:b9-fixture', JSON.stringify({ version: 1, active: 'b9', chats: [{ id: 'b9', title: '隔离数据', draft: '', messages: [{ role: 'user', text: '隔离问题' }, { role: 'assistant', text: '| 指标 | 数值 |\n|---|---|\n| 收入 | 1 |', tables: [table] }] }] }))
  })
  // Inspect the rendered elements, including keyboard traversal. No DOM-only pass
  // substitutes for the native Tab/Shift+Tab and button activation below.
  async function inspect(label, expectedTables, regionSelector) {
    // lightweight-charts uses a private layout table around canvas. Only source
    // data tables are in this audit; canvas internals are not data tables.
    const dataTables = 'table.grid:visible, table.quant-table:visible, table.tracking-table:visible, table.mon-table:visible, table.limit-table:visible, .trend-breadth > table:visible'
    const surface = { label, tables: [], regions: [] }
    checks.surfaces.push(surface)
    // Keep comparable computed evidence for the table visuals expressly frozen
    // by B9. Widths are sampled independently of keyboard interaction.
    surface.visuals = []
    await page.mouse.move(0, 0)
    for (const width of [390, 700, 1055]) {
      await page.setViewportSize({ width, height: 900 })
      await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))))
      surface.visuals.push({ width, tables: await page.locator(dataTables).evaluateAll((tables) => {
        const properties = ['textAlign', 'fontSize', 'fontWeight', 'padding', 'position', 'top', 'left', 'backgroundColor', 'borderBottom', 'whiteSpace']
        const style = (el) => Object.fromEntries(properties.map((key) => [key, getComputedStyle(el)[key]]))
        return tables.map((table) => ({ table: style(table), scrollMaxHeight: getComputedStyle(table.closest('.quant-scroll, .tracking-table-wrap, .limit-table-scroll, .forecast-box, .chat-table, .mon-panel, .table-wrap') || table).maxHeight, rows: [...table.rows].map((row) => ({ style: style(row), cells: [...row.cells].map(style) })) }))
      }) })
    }
    const tables = page.locator(dataTables)
    assert.equal(await tables.count(), expectedTables, `${label}: table coverage`)
    for (const table of await tables.all()) {
      const value = await table.evaluate((el) => {
        const name = (el.getAttribute('aria-labelledby') || '').split(/\s+/).map((id) => document.getElementById(id)?.textContent || '').join(' ').trim() || el.getAttribute('aria-label') || el.caption?.textContent?.trim()
        return { name, headers: [...el.querySelectorAll(':scope > thead > tr > th, :scope > tbody > tr > th')].map((th) => ({ text: th.textContent, scope: th.scope })) }
      })
      surface.tables.push(value)
      assert.ok(value.name, `${label}: table name`)
      assert.ok(value.headers.length, `${label}: table headers`)
      assert.ok(value.headers.every((th) => ['col', 'row', 'rowgroup', 'colgroup'].includes(th.scope)), `${label}: scoped headers`)
      assert.equal(await page.getByRole('table', { name: value.name, exact: true }).count() > 0, true)
    }
    assert.equal(await page.locator('tr[tabindex], tr[role="button"]').count(), 0)
    const regions = regionSelector ? await page.locator(`${regionSelector}:visible`).all() : []
    if (regionSelector) assert.ok(regions.length, `${label}: scroll-region coverage`)
    for (const region of regions) {
      await region.focus()
      await page.keyboard.press('Tab')
      await page.keyboard.press('Shift+Tab')
      await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))))
      const value = await region.evaluate((el) => ({
        name: (el.getAttribute('aria-labelledby') || '').split(/\s+/).map((id) => document.getElementById(id)?.textContent || '').join(' ').trim() || el.getAttribute('aria-label'),
        role: el.getAttribute('role'), tabIndex: el.tabIndex, reached: document.activeElement === el,
        visible: el.matches(':focus-visible'), outline: getComputedStyle(el).outlineWidth, outlineStyle: getComputedStyle(el).outlineStyle,
      }))
      surface.regions.push(value)
      assert.ok(value.name, `${label}: region name`)
      assert.equal(value.role, 'region')
      assert.equal(value.tabIndex, 0)
      assert.equal(value.reached, true, `${label}: keyboard returns to region`)
      assert.equal(value.visible, true)
      assert.equal(value.outline, '2px')
      assert.equal(value.outlineStyle, 'solid')
      assert.equal(await page.getByRole('region', { name: value.name, exact: true }).count() > 0, true)
    }
    // Check an overflowing region at the narrow breakpoint using a real arrow
    // key, while preserving the component's production overflow behavior.
    if (regionSelector) {
      await page.setViewportSize({ width: 390, height: 900 })
      for (const [index, region] of regions.entries()) {
        const dimensions = await region.evaluate((el) => { el.scrollLeft = el.scrollWidth; const maxScrollLeft = el.scrollLeft; el.scrollLeft = 0; return { clientWidth: el.clientWidth, scrollWidth: el.scrollWidth, maxScrollLeft } })
        surface.regions[index].narrow = dimensions
        if (dimensions.maxScrollLeft > 0) {
          await region.focus()
          await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))))
          surface.regions[index].narrow.beforeKey = await region.evaluate((el) => ({ focused: el === document.activeElement, scrollLeft: el.scrollLeft, overflowX: getComputedStyle(el).overflowX }))
          await page.keyboard.press('ArrowRight')
          await page.waitForFunction((selectorIndex) => {
            const el = document.querySelectorAll('[data-b9scroll]')[selectorIndex]
            return el?.scrollLeft > 0
          }, await region.evaluate((el) => {
            el.dataset.b9scroll = ''
            return [...document.querySelectorAll('[data-b9scroll]')].indexOf(el)
          }), { timeout: 1500 })
          surface.regions[index].narrow.keyboardScrollLeft = await region.evaluate((el) => el.scrollLeft)
        }
      }
      await page.setViewportSize({ width: 1055, height: 900 })
      await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))))
    }
    const expected = await page.evaluate(() => {
      const visible = (el) => el.checkVisibility({ visibilityProperty: true, contentVisibilityAuto: true }) && !el.closest('[inert]')
      const modal = document.querySelector('dialog[open]')
      const elements = [...(modal || document).querySelectorAll('button, input, select, textarea, a[href], summary, [tabindex]')].filter((el) => visible(el) && !el.matches(':disabled, .chat-jump') && el.tabIndex >= 0)
      elements.forEach((el, i) => { el.dataset.b9tab = String(i) })
      window.__b9tabCandidates = elements.map((el) => ({ id: el.dataset.b9tab, tag: el.tagName, type: el.type, className: el.className, label: el.getAttribute('aria-label') || el.textContent.slice(0, 60) }))
      document.body.tabIndex = -1
      if (modal) elements.at(-1).focus()
      else document.body.focus()
      return elements.map((el) => el.dataset.b9tab)
    })
    surface.tabCandidates = await page.evaluate(() => window.__b9tabCandidates)
    const forward = []
    const nativeDateSegments = []
    const dynamicControls = []
    const readStep = () => page.evaluate(() => ({ id: document.activeElement.dataset.b9tab, type: document.activeElement.type, dynamicJump: document.activeElement.matches('.chat-jump'), label: document.activeElement.textContent }))
    for (let i = 0; forward.length < expected.length && i < expected.length + 20; i++) {
      await page.keyboard.press('Tab')
      const step = await readStep()
      // Chromium's native date input exposes multiple internal date segments.
      // They share one DOM host; record those native stops separately.
      if (step.dynamicJump) {
        assert.ok(!dynamicControls.some((control) => control.direction === 'forward'), `${label}: no repeated dynamic jump stop`)
        dynamicControls.push({ direction: 'forward', label: step.label })
      } else if (step.id === forward.at(-1) && step.type === 'date') nativeDateSegments.push({ direction: 'forward', id: step.id })
      else forward.push(step.id)
    }
    surface.forward = forward
    assert.deepEqual(forward, expected, `${label}: all controls reachable in DOM order, no duplicate stops or trap`)
    const backward = []
    let previous = forward.at(-1)
    for (let i = 0; backward.length < expected.length - 1 && i < expected.length + 20; i++) {
      await page.keyboard.press('Shift+Tab')
      const step = await readStep()
      if (step.dynamicJump) {
        assert.ok(!dynamicControls.some((control) => control.direction === 'backward'), `${label}: no repeated dynamic jump stop`)
        dynamicControls.push({ direction: 'backward', label: step.label })
      } else if (step.id === previous && step.type === 'date') nativeDateSegments.push({ direction: 'backward', id: step.id })
      else { backward.push(step.id); previous = step.id }
    }
    assert.deepEqual(backward, expected.slice(0, -1).reverse(), `${label}: reverse Tab order`)
    if (expected.length) {
      await page.keyboard.press('Shift+Tab')
      const boundary = await page.evaluate(() => ({ modal: !!document.querySelector('dialog[open]'), id: document.activeElement.dataset.b9tab, outside: !document.getElementById('root').contains(document.activeElement) }))
      if (boundary.modal) assert.equal(boundary.id, expected.at(-1), `${label}: dialog keeps its existing focus loop`)
      else assert.equal(boundary.outside, true, `${label}: keyboard can leave the surface`)
    }
    surface.tabOrder = { stops: forward.length, unique: new Set(forward).size, forward, backward, nativeDateSegments, dynamicControls, boundaryPassed: true, passed: true }
    await page.screenshot({ path: `${output}/b9-${label}.png`, fullPage: true })
  }
  try {
    await page.evaluate(() => window.__b9mount('/src/Reports.jsx'))
    const reportButton = page.locator('.report-open')
    await reportButton.waitFor()
    const reportChecks = checks.keyboard.reports = []
    for (const key of ['Enter', 'Space']) {
      await reportButton.focus()
      await page.keyboard.press('Tab')
      await page.keyboard.press('Shift+Tab')
      assert.equal(await reportButton.evaluate((el) => el === document.activeElement), true)
      await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))))
      const focus = await reportButton.evaluate((el) => ({ visible: el.matches(':focus-visible'), outline: getComputedStyle(el).outlineWidth, outlineStyle: getComputedStyle(el).outlineStyle }))
      const before = await page.evaluate(() => window.__b9calls.filter((c) => c === 'reportDetail').length)
      await page.keyboard.press(key)
      await page.locator('dialog[open] .report-text').waitFor()
      const count = await page.evaluate(() => window.__b9calls.filter((c) => c === 'reportDetail').length)
      reportChecks.push({ key, actions: count - before, ...focus })
      assert.equal(count - before, 1)
      assert.equal(focus.visible, true)
      assert.equal(focus.outline, '2px')
      assert.equal(focus.outlineStyle, 'solid')
      await page.keyboard.press('Escape')
      await page.locator('dialog[open]').waitFor({ state: 'hidden' })
      assert.equal(await reportButton.evaluate((el) => el === document.activeElement), true, 'Esc restores report button focus')
    }
    await inspect('reports', 1)
    const reportBefore = await page.evaluate(() => window.__b9calls.filter((c) => c === 'reportDetail').length)
    await page.locator('.report-table tbody td').nth(1).click()
    await page.locator('dialog[open] .report-text').waitFor()
    checks.keyboard.reportPointerActions = await page.evaluate((before) => window.__b9calls.filter((c) => c === 'reportDetail').length - before, reportBefore)
    assert.equal(checks.keyboard.reportPointerActions, 1)
    // The reader now shows the source. Forecasts are displayed in the analysis dialog.
    await page.locator('dialog[open]').getByRole('button', { name: 'AI 分析', exact: true }).click()
    await page.locator('dialog[open] .forecast-box').waitFor()
    await inspect('report-forecast', 2, '.forecast-box')
    await page.keyboard.press('Escape')
    await page.evaluate(() => window.__b9mount('/src/market/SignalTracking.jsx', { industries: {} }))
    await page.locator('.tracking-stock').nth(1).waitFor()
    const trackingChecks = checks.keyboard.tracking = []
    for (const [index, key] of ['Enter', 'Space'].entries()) {
      const button = page.locator('.tracking-stock').nth(index === 0 ? 1 : 0)
      await button.focus()
      await page.keyboard.press('Tab')
      await page.keyboard.press('Shift+Tab')
      assert.equal(await button.evaluate((el) => el === document.activeElement), true)
      await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))))
      const focus = await button.evaluate((el) => ({ visible: el.matches(':focus-visible'), outline: getComputedStyle(el).outlineWidth, outlineStyle: getComputedStyle(el).outlineStyle }))
      // Re-wrap after React updates host props, counting real handler invocations.
      await page.evaluate(() => {
        window.__b9select = 0
        for (const el of document.querySelectorAll('.tracking-table tbody tr, .tracking-stock')) {
          const propKey = Object.keys(el).find((key) => key.startsWith('__reactProps$'))
          const props = el[propKey]
          if (!props.onClick.__b9spy) {
            const original = props.onClick
            const spy = (...args) => { window.__b9select++; return original(...args) }
            spy.__b9spy = true
            el[propKey] = { ...props, onClick: spy }
          }
        }
      })
      await page.keyboard.press(key)
      await page.waitForFunction(() => document.activeElement?.getAttribute('aria-pressed') === 'true')
      const actions = await page.evaluate(() => window.__b9select)
      trackingChecks.push({ key, actions, pressed: await button.getAttribute('aria-pressed'), ...focus })
      assert.equal(actions, 1)
      assert.equal(focus.visible, true)
      assert.equal(focus.outline, '2px')
      assert.equal(focus.outlineStyle, 'solid')
      assert.equal(await button.evaluate((el) => el.closest('tr').classList.contains('selected')), true)
    }
    assert.equal(await page.locator('tr[tabindex], tr[role="button"]').count(), 0)
    await page.locator('.tracking-table tbody tr').nth(1).locator('td').nth(2).click()
    await page.waitForFunction(() => document.querySelectorAll('.tracking-stock')[1].getAttribute('aria-pressed') === 'true')
    checks.keyboard.trackingPointerSelected = true
    const beforeDetails = await page.evaluate(() => window.__b9select)
    await page.locator('.tracking-history summary').first().focus()
    await page.keyboard.press('Enter')
    assert.equal(await page.locator('.tracking-history').first().getAttribute('open'), '')
    assert.equal(await page.evaluate(() => window.__b9select), beforeDetails, 'details must not select the row')
    checks.keyboard.trackingDetailsActions = 0
    await inspect('tracking', 1, '.tracking-table-wrap')

    await page.evaluate(() => window.__b9mount('/src/UserAdmin.jsx', { currentUserId: 'b9-fixture' }))
    await page.locator('.user-grid').waitFor()
    await inspect('users', 1, '.table-wrap')
    await page.evaluate(() => window.__b9mount('/src/market/ClosingReview.jsx'))
    await page.locator('.limit-table').waitFor()
    await inspect('closing', 1, '.limit-table-scroll')
    await page.evaluate(() => window.__b9mount('/src/market/LimitBoard.jsx'))
    await page.locator('.limit-table').waitFor()
    await inspect('limit-up', 1, '.limit-table-scroll')
    for (const [pool, name] of [['broken', '炸板家数'], ['down', '跌停家数']]) {
      await page.getByRole('button', { name: new RegExp(name) }).click()
      await inspect(`limit-${pool}`, 1, '.limit-table-scroll')
    }
    await page.evaluate(() => window.__b9mount('/src/market/MarketBreadth.jsx', { value: { day: { advance: .5, median_pct: 0 }, hour: { advance: .5, median_pct: 0 }, observed_returns: 10 } }))
    await page.locator('.trend-breadth table').waitFor()
    await inspect('breadth', 1)
    await page.evaluate(() => window.__b9mount('/src/components/Markdownish.jsx', { text: '| 指标 | 数值 |\n|---|---|\n| 收入 | 1 |' }))
    await page.locator('.chat-table table').waitFor()
    await inspect('markdown', 1, '.chat-table')
    await page.evaluate(() => window.__b9mount('/src/monitor/Monitor.jsx'))
    await page.getByRole('button', { name: 'Agent监控', exact: true }).click()
    await page.locator('.mon-table').first().waitFor()
    checks.statusDots = await page.locator('.st-dot').evaluateAll((elements) => elements.map((el) => ({ status: el.dataset.status, role: el.getAttribute('role'), name: el.getAttribute('aria-label'), width: getComputedStyle(el).width, height: getComputedStyle(el).height })))
    assert.deepEqual(checks.statusDots.map((dot) => dot.name), ['运行中', '已完成', '失败'])
    assert.ok(checks.statusDots.every((dot) => dot.role === 'img'))
    assert.ok(checks.statusDots.every((dot) => dot.width === '7px' && dot.height === '7px'))
    await inspect('monitor', 4, '.mon-panel[role="region"]')
    await page.evaluate(() => window.__b9mount('/src/quant/StrategyWorkspace.jsx', { active: true }))
    await page.locator('.quant-history table').waitFor()
    await inspect('workspace', 1, '.quant-scroll')
    await page.evaluate(() => window.__b9mount('/src/quant/TrancheFills.jsx', { fills: window.__b9fills }))
    await page.locator('summary').click()
    await inspect('tranches', 1, '.quant-scroll')
    await page.evaluate(() => window.__b9mount('/src/quant/QuantDashboard.jsx'))
    await page.getByRole('button', { name: '回测报告', exact: true }).click()
    await page.locator('#quant-closed-heading').waitFor()
    for (const summary of await page.locator('.quant-tranche-fills > summary').all()) await summary.click()
    await inspect('quant-legacy', 4, '.quant-scroll')
    await page.evaluate(async () => {
      window.__b9mocks.quantBacktests.data = [window.__b9pool]
      await window.__b9mount('/src/quant/QuantDashboard.jsx')
    })
    await page.getByRole('button', { name: '回测报告', exact: true }).click()
    await page.locator('.quant-pool-trades').first().waitFor()
    for (const summary of await page.locator('.quant-pool-terms > summary, .quant-pool-fills > summary').all()) await summary.click()
    await inspect('quant-pool', 5, '.quant-scroll')
    await page.evaluate(() => window.__b9mount('/src/chat/AgentChat.jsx'))
    await page.locator('.chat-chart-frame').waitFor()
    await inspect('chat-chart', 2, '.chat-table, .chat-chart-frame')
    await page.getByRole('button', { name: '表格', exact: true }).click()
    await inspect('chat-chart-table', 3, '.chat-table, .chat-chart-frame')
    assert.deepEqual(await page.evaluate(() => window.__b9unknown), [], 'No missing component mocks or window errors')
  } finally {
    await context.close()
  }
}

try {
  const running = { ...freshness, job: { status: 'running', stage: 'snapshot', target: '2026-12-18', completed: 10, total: 5000 } }
  for (const kind of ['recomputing', 'previous', 'empty', 'filtered']) {
    const progress = kind === 'recomputing' ? running : freshness
    const fixture = { snapshot: snapshot(kind === 'filtered' ? [stock] : [], progress), freshness: progress }
    if (['recomputing', 'previous'].includes(kind)) fixture.snapshot.as_of = '2026-12-17 15:00:00'
    const session = await open(fixture)
    const { page } = session
    if (kind === 'filtered') await page.getByRole('searchbox', { name: '搜索股票' }).fill('不存在的公司')
    await page.locator('.trend-empty').waitFor()
    const left = await page.locator('.trend-empty').innerText()
    const right = await page.locator('.trend-guide').innerText()
    results.emptyStates[kind] = { left, right }
    const expected = { recomputing: '后台正在重算（重算看板）', previous: '最近已发布快照截至 2026-12-17 15:00', empty: '最新快照（截至 2026-12-18 15:00）', filtered: '当前筛选条件下未找到匹配标的' }[kind]
    assert.ok(left.includes(expected), left)
    assert.ok(kind === 'filtered' ? right.includes('当前筛选条件下没有可展示的股票') : !right.includes(expected), right)
    assert.equal(await page.locator('[role="status"]', { hasText: expected }).count(), 1)
    assert.ok(await page.locator('.trend-guide button').count() > 0)
    if (kind === 'recomputing') {
      assert.ok(!left.includes('2026-12-18'))
      for (const width of [390, 700, 1055]) await layout(page, 'market-empty', width)
    }
    await close(session)
  }
  const missing = await open({ noSnapshot: true, freshness: { ...running, snapshot_run_id: null } })
  await missing.page.getByRole('status').filter({ hasText: '后台正在生成看板' }).waitFor()
  results.noSnapshot = { text: await missing.page.getByRole('status').filter({ hasText: '后台正在生成看板' }).innerText(), retry: await missing.page.getByRole('button', { name: '重试', exact: true }).isVisible(), calls: await missing.page.evaluate(() => window.__pagesFixture.calls) }
  assert.equal(results.noSnapshot.calls.filter((call) => call.path.endsWith('/freshness')).length, 1)
  const firstRead = results.noSnapshot.calls.find((call) => call.path.endsWith('/dashboard'))
  const progressRead = results.noSnapshot.calls.find((call) => call.path.endsWith('/freshness'))
  assert.ok(progressRead.at - firstRead.at < 5000, 'Freshness must be immediate, not the 60s poll')
  await close(missing)

  for (const blocked of [false, true]) {
    const session = await open({ snapshot: snapshot([stock]), freshness })
    const { page } = session
    await page.locator('.trend-term-legend').waitFor()
    const legend = await page.locator('.trend-term-legend').innerText()
    assert.match(legend, /ER 效率比 · ADX 趋势强度 · ATR 真实波幅/)
    assert.equal(await page.locator('.trend-term-legend').isVisible(), true)
    const ask = page.getByRole('button', { name: '就 验收公司 向智能对话追问' })
    assert.equal(await ask.isVisible(), true)
    if (!blocked) for (const width of [390, 700, 1055]) {
      await layout(page, 'market-detail', width)
      // The chart rounds both dimensions down to even pixels. Allow the sidebar to finish moving.
      await page.waitForFunction(() => {
        const host = document.querySelector('.trend-chart')
        const chart = host?.firstElementChild
        return chart && chart.clientWidth > 0 && chart.clientHeight > 0 &&
          Math.abs(host.clientWidth - chart.clientWidth) <= 2 && Math.abs(host.clientHeight - chart.clientHeight) <= 2
      })
      await page.locator('.trend-term-legend').scrollIntoViewIfNeeded()
      await page.screenshot({ path: `${output}/market-terms-${width}.png` })
    }
    await page.evaluate((blocked) => { window.__pagesFixture.blockStorage = blocked }, blocked)
    await ask.click()
    if (!blocked) await page.waitForURL('**/#chat')
    const state = await page.evaluate(() => ({ writes: window.__pagesFixture.writes, events: window.__pagesFixture.events }))
    assert.equal(state.events, blocked ? 0 : 1)
    assert.equal(state.writes.length, blocked ? 0 : 1)
    if (!blocked) {
      const [pending] = JSON.parse(state.writes[0].value).questions
      assert.deepEqual(pending.source, { type: 'stock', name: '验收公司', ts_code: '600001.SH' })
      assert.match(pending.text, /验收公司（600001.SH）当前的结构/)
      assert.equal(pending.mode, 'draft')
    }
    else {
      assert.equal(new URL(page.url()).hash, '#market', 'Storage failure must keep the source page')
      assert.deepEqual(await page.evaluate(() => window.__pagesFixture.windowErrors.filter((message) => message !== 'ResizeObserver loop completed with undelivered notifications.')), [], 'Storage failure must not throw (layout notifications are collected separately)')
      const notice = page.locator('.trend-notice.shell-notice[role="alert"]')
      assert.equal(await notice.isVisible(), true, 'Storage failure notice is accessible on the source page')
      assert.match(await notice.innerText(), /无法打开对话，请复制问题后到智能对话中提问。/)
      assert.match(await notice.innerText(), /验收公司（600001.SH）当前的结构/)
      await page.getByRole('button', { name: '关闭提示', exact: true }).click()
      assert.equal(await notice.count(), 0)
    }
    results.interactions[blocked ? 'storageUnavailable' : 'ask'] = { legend, ...state, hash: blocked ? '#market' : '#chat' }
    await close(session)
  }

  for (const withDates of [false, true]) {
    const session = await open({ chain: chain(withDates) }, 'chain')
    const { page } = session
    const card = page.locator('.chain-card').first()
    await card.locator('.chain-card-head').click()
    await page.locator('.chain-member-table').waitFor()
    const scope = await page.locator('.chain-scope > div').allTextContents()
    const differences = await card.locator('.chain-diff-note').allTextContents()
    const evidence = page.locator('.chain-evidence:not([hidden])')
    const shares = await evidence.locator('.chain-member-table tbody td:nth-child(3)').evaluateAll(cells =>
      cells.map(cell => [cell.firstChild.textContent, ...Array.from(cell.querySelectorAll('small'), el => el.textContent)]))
    results.dates[withDates ? 'provided' : 'missing'] = { scope, differences, shares }
    assert.deepEqual(scope, withDates ? [
      '行情截止：2026-12-18（区间 2026-06-24 起，120 个交易日）· 基准 2026-12-18',
      '财报期：2026-09-30（披露至 2026-10-30）· 覆盖 3 家',
      '研报统计：热度 2026-06-23 至 2026-12-19 · 成员命中 2025-12-20 至 2026-12-19',
    ] : ['行情截止：日期待核实', '财报期：日期待核实', '研报统计：日期待核实'])
    assert.deepEqual(differences, withDates ? ['本环节行情截止 2026-12-17'] : [])
    assert.doesNotMatch(await page.locator('.chain-page').innerText(), /接口未返回/)
    assert.deepEqual(shares, withDates
      ? ['2026-06-30', '2025-12-31', '2025-12-31'].map(date =>
        ['35%', '报告期 ' + date, '匹配收入 3500.00 万元 / 主营合计 1.00 亿元'])
      : Array(3).fill(['—', '日期待核实', '日期待核实']))
    if (withDates) {
      assert.equal(await page.locator('.chain-card').count(), 2)
      assert.equal(await page.locator('.chain-card').nth(1).locator('.chain-diff-note').count(), 0)
      for (const width of [390, 700, 1055]) {
        await layout(page, 'chain', width)
        const scroll = await evidence.locator('.chain-evidence-scroll').evaluate((el) => { el.scrollLeft = 100; return { scrollWidth: el.scrollWidth, clientWidth: el.clientWidth, scrollLeft: el.scrollLeft, sticky: getComputedStyle(el.querySelector('tbody td')).position } })
        results.layouts.at(-1).memberTable = scroll
        if (width === 390) assert.ok(scroll.scrollWidth > scroll.clientWidth, 'Narrow member table keeps internal scrolling')
        if (scroll.scrollWidth > scroll.clientWidth) assert.ok(scroll.scrollLeft > 0)
        if (width < 1055) assert.equal(scroll.sticky, 'sticky')
        await evidence.locator('.chain-evidence-scroll').evaluate((el) => { el.scrollLeft = 0 })
      }
    }
    await close(session)
  }
  assert.deepEqual(results.resizeNotifications, [], 'No ResizeObserver loops during page load, resize or navigation')
  assert.deepEqual(results.errors, [], 'No console.error or uncaught browser errors')
  assert.deepEqual(results.unmocked, [], 'Every API must have an explicit mock')
  for (const row of results.layouts) {
    assert.ok(row.scrollWidth <= row.clientWidth, `${row.page} ${row.width}: document ${row.scrollWidth}/${row.clientWidth}`)
    assert.ok(row.surfaceScrollWidth <= row.surfaceClientWidth, `${row.page} ${row.width}: surface ${row.surfaceScrollWidth}/${row.surfaceClientWidth}`)
  }
  await accessibility()
  assert.deepEqual(results.errors, [], 'No browser errors including accessibility fixtures')
  assert.deepEqual(results.unmocked, [], 'No unmocked requests including accessibility fixtures')
  results.passed = true
} catch (error) {
  results.passed = false
  results.failure = error.message
  process.exitCode = 1
} finally {
  await writeFile(`${output}/browser-results.json`, `${JSON.stringify(results, null, 2)}\n`)
  console.log(JSON.stringify(results, null, 2))
  await browser.close()
}

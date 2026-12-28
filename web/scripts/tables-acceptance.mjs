// Run from web against a loopback-only Vite server. Fixtures mirror B9 without
// changing its keyboard, region or table assertions.
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { mkdir, writeFile } from 'node:fs/promises'
import { createHash } from 'node:crypto'

const require = createRequire(import.meta.url)
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright')
const base = new URL('http://127.0.0.1:5176')
const output = '../output/b8-verification/' + new Date().toISOString().replace(/[:.]/g, '-')
await mkdir(output, { recursive: true })
const widths = [390, 700, 1055, 1440]
const results = { errors: [], console: [], unmocked: [], excluded: {}, checks: [] }
const browser = await chromium.launch({ channel: 'msedge', headless: true, args: ['--disable-features=LocalNetworkAccessChecks'] })
try {
  results.browser = browser.version()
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
  const redact = text => text.replace(/\?[^\s'"]+/g, '?[redacted]')
  page.on('pageerror', (error) => results.errors.push(redact(error.message)))
  page.on('console', (message) => {
    results.console.push({ type: message.type(), text: redact(message.text()) })
    if (message.type() === 'error') results.errors.push(redact(message.text()))
  })
  await page.goto(base.origin)
  await page.evaluate(async () => {
    window.__b8unknown = []
    window.addEventListener('error', (event) => window.__b8unknown.push(event.message))
    const nativeFetch = window.fetch.bind(window)
    window.fetch = (input, options) => {
      const url = new URL(typeof input === 'string' ? input : input.url, location.href)
      // SignalTracking reads active episodes through authorizedFetch since F01.
      if (url.origin === location.origin && url.pathname === '/api/v1/market/tracking/episodes'
        && (options?.method ?? input.method ?? 'GET') === 'GET'
        && url.searchParams.size === 1 && url.searchParams.get('view') === 'active') {
        return Promise.resolve(new Response(JSON.stringify(window.__b8mocks.marketTrackingEpisodes), {
          headers: { 'Content-Type': 'application/json' },
        }))
      }
      if (url.pathname.startsWith('/api')) {
        window.__b8unknown.push(url.pathname)
        throw new Error(`Unmocked fetch: ${url.pathname}`)
      }
      return nativeFetch(input, options)
    }
    localStorage.setItem('aiass_token', 'isolated-fixture')
    localStorage.setItem('aiass_user', JSON.stringify({ user_id: 'b8-fixture', username: '隔离验收', role: 'admin' }))
    await Promise.all(['/src/styles/tokens.css', '/src/styles/base.css', '/src/styles/components.css', '/src/styles/shell.css', '/src/quant/quant.css', '/src/market/dashboard.css'].map((path) => import(/* @vite-ignore */ path)))
    const React = (await import('/node_modules/.vite/deps/react.js')).default
    const { createRoot } = (await import('/node_modules/.vite/deps/react-dom_client.js')).default
    const { platformApi } = await import('/src/platformApi.js')
    const calls = window.__b8calls = []
    const report = { report_id: 1, title: '隔离研报', analysis_status: 'done', analysis_json: null, forecasts: [2, 0].map((value) => ({ metric: 'eps', period: '2027E', value, unit: '元', raw_text: '预测依据' })) }
    const rows = [1, 2].map((n) => ({ ts_code: `60000${n}.SH`, name: `隔离股票${n}`, episode_id: `e${n}`, first_run_id: 'fixture', first_seen: `2026-12-${19 - n}`, observations: [], seen_count: 1, score: 80, follow_up: { path: [], horizons: {}, latest_return_pct: null } }))
    const defaults = { name: '隔离策略', universe: 'mainboard', mode: 'template', entry: { family: 'both', min_body_atr: .2, min_volume_ratio: .8, cooldown_bars: 12, min_risk_pct: .8, max_risk_pct: 4, min_daily_amount: 30000000 }, execution: { initial_cash: 100000, entry_plan: 'single', exit_plan: 'single', max_positions: 10, position_weight: .1, risk_budget_pct: .35, exit_policy: 'protected', take_profit_r: 3, max_holding_bars: 20, profit_first_pct: 5, profit_second_pct: 8 } }
    const fill = { time: '2026-12-18T10:00:00', decision_time: '2026-12-17T15:00:00', side: 'buy', quantity: 100, price: 10, notional: 1000, fee: 5, pnl: 0, reason: 'probe' }
    const trade = { ts_code: '600001.SH', name: '隔离股票', entry_time: fill.time, exit_time: fill.time, last_quote: fill.time, entry_price: 10, exit_price: 10, pnl: 0, return_pct: 0, market_value: 1000, unrealized_pnl: 0, fills: [fill], buy_legs: 1, sell_legs: 0, fees: 5 }
    const legacy = { run_id: 'legacy', strategy_id: 'dual_volume_release', strategy_version: 'v1.6', universe_mode: 'combined', timeframe: '60F', start: '2026-01-01', end: '2026-12-18', config: defaults.execution, diagnostics: { warnings: [] }, metrics: { closed_trades: 1 }, equity: [], trades: [trade], open_positions: [trade] }
    const pool = { ...legacy, run_id: 'pool', strategy_id: 'dual_volume_elastic', strategy_version: 'v2.0', execution_version: 'elastic-2-0-pool', diagnostics: { access_mode: 'pool' }, equity: [{ date: '2026-12-18', equity: 100000, decision_policy: { state: 'full', exposure_cap: .8, risk_multiplier: 1, allow_add: true, entry_weights: [.5, .3, .2], exit_weights: [.2, .3, .5], take_profit_pct: [5, 8] } }] }
    const monitor = { metrics: { sessions: ['running', 'done', 'error'].map((status) => ({ status, path: 'fast', text: `隔离会话 ${status} ${'复核研报预测出处与模型执行轨迹'.repeat(3)}`, start: Date.now() / 1000 })), tools: { fixture: { calls: 1, fails: 0, ms: 10 } }, llm: { agent: { calls: 1, fails: 0, pt: 1, ct: 1 } } }, pg: { ok: true, pipeline: {}, freshness: [{ table_name: '隔离数据', updated_at: '2026-12-18' }] } }
    const market = { as_of: '20261218', window_start: '20260624', benchmark_as_of: '20261218' }
    const periods = [{ end_date: '20260930', ann_date: '20261030', members: 24 }]
    const mocks = {
      chains: { chains: [{ chain_id: 'sample', name: '隔离产业链' }] },
      chainAnalysis: { chain: { name: '隔离产业链' }, data_scope: {
        market: { ...market, trading_days_max: 120 },
        financial: { periods, missing: 0 },
        reports: {
          heat: { start: '20260623', end: '20261219' },
          hits: { start: '20251220', end: '20261219' }, data_start: '20251220',
        },
      }, nodes: [{
        id: 'node', name: '组装',
        metrics: { ...market, as_of: '20261217', trading_days: 120, fin_periods: periods, fin_missing: 0 },
        members: Array.from({ length: 24 }, (_, i) => ({
          ts_code: 'sample' + i, name: '标的' + i, tier: '强', mainbz_share: i,
          mainbz_end_date: '20260630', mainbz_sales: i * 1000000, mainbz_total: 100000000,
          mainbz_items: '细分业务', report_hits: i, evidence: '主营业务证据与占比核对',
        })),
      }] },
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
      listUsers: { items: [{ user_id: 'b8-fixture', username: '隔离账号', role: 'admin', is_active: true }, { user_id: '2', username: '测试用户', role: 'user', is_active: false }] },
      monitorStream: (onEvent) => { queueMicrotask(() => onEvent({ state: monitor })); return { promise: new Promise(() => {}), abort() {} } },
      quantAvailability: { available_end: '2026-12-18' },
      quantWorkspace: { defaults, drafts: [], tasks: [{ id: 'fixture', spec: defaults, request: { start: '2026-01-01', end: '2026-12-18' }, created_at: '2026-12-18', status: 'completed' }] },
      quantStrategies: { data: [{ id: legacy.strategy_id, version: legacy.strategy_version, name: '隔离报告' }] },
      quantBacktests: { data: [legacy] }, quantBacktest: () => mocks.quantBacktests.data[0],
    }
    for (const key of Object.keys(platformApi)) platformApi[key] = (...args) => {
      calls.push(key)
      if (!(key in mocks)) {
        window.__b8unknown.push(key)
        throw new Error(`Unmocked component method: ${key}`)
      }
      const result = typeof mocks[key] === 'function' ? mocks[key](...args) : mocks[key]
      return key === 'monitorStream' || key === 'analyzeReportStream' ? result : Promise.resolve(result)
    }
    const root = createRoot(document.getElementById('root'))
    window.__b8mount = async (path, props = {}) => {
      root.render(null)
      await new Promise(requestAnimationFrame)
      const { default: Component } = await import(/* @vite-ignore */ path)
      root.render(React.createElement(Component, props))
    }
    window.__b8mocks = mocks
    window.__b8pool = pool
    window.__b8fills = [fill]
    window.__copy = []
    Object.defineProperty(navigator, 'clipboard', { value: { async writeText(value) {
      if (window.__reject) throw new Error('mock denied')
      window.__copy.push(value)
    } } })
    const table = { columns: ['stock_name', 'end_date', 'revenue'], data: Array.from({ length: 24 }, (_, i) => 2000 + i).map((year) => ({ stock_name: '隔离公司', end_date: `${year}-12-31`, revenue: year * 1000 })) }
    localStorage.setItem('radar:chats:b8-fixture', JSON.stringify({ version: 1, active: 'b8', chats: [{ id: 'b8', title: '隔离数据', draft: '', messages: [{ role: 'user', text: '隔离问题' }, { role: 'assistant', text: '| 指标 | 数值 |\n|---|---|\n| 收入 | 1 |', tables: [table] }] }] }))
  })

  page.setDefaultTimeout(6000)
  const mount = (path, props) => page.evaluate(([path, props]) => window.__b8mount('/src/' + path + '.jsx', props), [path, props])
  async function resize(width, height = 900) {
    await page.setViewportSize({ width, height })
    await page.mouse.move(0, 0)
    await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))))
  }
  async function capture(name, selector, count = 1) {
    const tables = page.locator(selector)
    await tables.first().waitFor({ state: 'attached' })
    assert.equal(await tables.count(), count, name)
    for (const width of widths) {
      await resize(width)
      const styles = await tables.evaluateAll(elements => {
        const keys = ['display', 'textAlign', 'fontVariantNumeric', 'fontSize', 'fontWeight', 'padding', 'position',
          'top', 'left', 'zIndex', 'backgroundColor', 'borderBottom', 'whiteSpace', 'overflow', 'maxHeight']
        const style = el => {
          const computed = getComputedStyle(el)
          return keys.map(key => computed[key])
        }
        return elements.map(table => ({
          table: style(table), parent: style(table.parentElement),
          rows: Array.from(table.rows, row => [style(row), ...Array.from(row.cells, style)]),
        }))
      })
      assert.ok(styles.every(t => t.rows.length > 0))
      results.excluded[width] ??= {}
      results.excluded[width][name] = styles
    }
  }
  // Use two adjacent stocks for F18 without changing the rows hashed by capture().
  async function inspectTrades(group) {
    await resize(390, 844)
    await page.evaluate(() => {
      const mock = window.__b8mocks.quantBacktests
      const run = mock.data[0]
      const trades = [1, 2].map(n => ({
        ...run.trades[0], name: '隔离股票' + n, ts_code: '60000' + n + '.SH',
        entry_evidence: { growth: { end_date: '2026-09-30', net_profit: 1234567890 } },
      }))
      mock.data = [{ ...run, trades, open_positions: trades, metrics: { closed_trades: 2 } }]
    })
    await mount('quant/QuantDashboard')
    await page.getByRole('button', { name: '回测报告', exact: true }).click()
    const tables = page.locator('table.quant-sticky-stock')
    await tables.nth(1).waitFor()
    assert.equal(await tables.count(), 2)
    await page.locator('.quant-scroll-hint').nth(1).waitFor()
    assert.equal(await page.locator('.quant-scroll-hint').count(), 2)
    for (const table of await tables.all()) {
      const region = table.locator('..')
      await region.focus()
      await page.keyboard.press('ArrowRight')
      await page.waitForFunction(r => r.scrollLeft > 0, await region.elementHandle())
      const data = await table.evaluate(t => {
        const r = t.parentElement
        const hint = r.previousElementSibling
        const rows = Array.from(t.tBodies).flatMap(body => Array.from(body.rows)).filter(row => row.cells.length > 1)
        r.scrollLeft = r.scrollWidth
        const first = rows.map(row => {
          const cell = row.cells[0]
          return {
            position: getComputedStyle(cell).position, text: cell.innerText,
            left: cell.getBoundingClientRect().left - r.getBoundingClientRect().left,
          }
        })
        const geometry = () => ({
          width: t.scrollWidth, content: r.scrollWidth, offset: r.scrollLeft,
          columns: Array.from(rows[0].cells, cell => cell.getBoundingClientRect().left),
        })
        const before = geometry()
        const expanded = Array.from(t.querySelectorAll('details'), details => {
          details.querySelector('summary').click()
          return { type: details.className, open: details.open, after: geometry() }
        })
        return {
          label: t.getAttribute('aria-label') || t.getAttribute('aria-labelledby'),
          region: [r.role, r.tabIndex], client: r.clientWidth, first, before, expanded,
          hint: hint.matches('.quant-scroll-hint') && hint.checkVisibility() && hint.innerText,
          detail: Array.from(t.querySelectorAll('td[colspan]'), cell => getComputedStyle(cell).position),
          nested: Array.from(t.querySelectorAll(':scope table tbody td:first-child'), cell => getComputedStyle(cell).position),
        }
      })
      const label = 'F18 ' + group + ' 390 ' + data.label
      assert.deepEqual(data.region, ['region', 0], label)
      assert.ok(data.before.content > data.client + 1 && data.before.offset === data.before.content - data.client, label)
      assert.equal(data.hint, '左右滑动查看其余列', label)
      assert.equal(data.first.length, 2, label)
      for (const [i, cell] of data.first.entries()) {
        assert.equal(cell.position, 'sticky', label)
        assert.ok(Math.abs(cell.left) <= 1, JSON.stringify(cell))
        assert.ok(cell.text.includes('隔离股票' + (i + 1)) && cell.text.includes('60000' + (i + 1) + '.SH'), label)
      }
      const types = group === 'pool' ? ['quant-entry-evidence', 'quant-pool-fills'] : ['quant-tranche-fills']
      for (const type of types) assert.equal(data.expanded.filter(item => item.type === type).length, 2, label)
      for (const item of data.expanded) {
        assert.ok(item.open, label)
        assert.deepEqual(item.after, data.before, label + ' ' + item.type)
      }
      assert.deepEqual(data.detail, group === 'pool' ? ['static', 'static'] : [], label)
      assert.deepEqual(data.nested, ['static', 'static'], label)
      if (group === 'legacy') {
        const heads = await table.locator('.quant-tranche-fills th').evaluateAll(cells =>
          cells.map(cell => [getComputedStyle(cell).position, getComputedStyle(cell).top]))
        assert.deepEqual(heads, Array(8).fill(['sticky', '0px']), label)
      }
      results.f18 ??= []
      results.f18.push({ label, data })
      console.log(label, 'PASS sticky, hint, ArrowRight, stable columns', data.before.width, types)
    }
    await resize(700)
    assert.equal(await page.locator('.quant-scroll-hint').count(), 0)
    await page.evaluate(() => {
      const mock = window.__b8mocks.quantBacktests
      mock.data = [{ ...mock.data[0], trades: [], open_positions: [], metrics: { closed_trades: 0 } }]
    })
    await resize(390, 844)
    await mount('quant/QuantDashboard')
    await page.getByRole('button', { name: '回测报告', exact: true }).click()
    await page.getByText(group === 'pool' ? '本页暂无已平仓交易。' : '暂无已平仓交易。', { exact: true }).waitFor()
    assert.equal(await page.locator('.quant-sticky-stock, .quant-scroll-hint').count(), 0)
  }

  await mount('Reports')
  await capture('reports', '.report-table')
  await mount('market/SignalTracking', { industries: {} })
  await page.locator('.tracking-stock').nth(1).waitFor()
  await capture('tracking', '.tracking-table')
  await mount('market/ClosingReview')
  await capture('closing', '.limit-table')
  await mount('market/LimitBoard')
  await capture('limit', '.limit-table')
  for (const [pool, name] of [['broken', '炸板家数'], ['down', '跌停家数']]) {
    await page.getByRole('button', { name: new RegExp(name) }).click()
    await capture(pool, '.limit-table')
  }
  await mount('market/MarketBreadth', { value: { day: { advance: .5, median_pct: 0 }, hour: { advance: .5, median_pct: 0 }, observed_returns: 10 } })
  await capture('breadth', '.trend-breadth > table')
  await mount('monitor/Monitor')
  await page.getByRole('button', { name: 'Agent监控', exact: true }).click()
  await capture('monitor', '.mon-table', 4)
  await mount('quant/StrategyWorkspace', { active: true })
  await capture('workspace', '.quant-history table')
  await page.evaluate(() => window.__b8mount('/src/quant/TrancheFills.jsx', { fills: window.__b8fills }))
  await page.locator('summary').click()
  await capture('tranches', '.quant-table')
  await mount('quant/QuantDashboard')
  await page.getByRole('button', { name: '回测报告', exact: true }).click()
  await page.locator('#quant-closed-heading').waitFor()
  for (const summary of await page.locator('.quant-tranche-fills > summary').all()) await summary.click()
  await capture('legacy', 'table.quant-table:visible', 4)
  await inspectTrades('legacy')
  await page.evaluate(() => { window.__b8mocks.quantBacktests.data = [window.__b8pool] })
  await mount('quant/QuantDashboard')
  await page.getByRole('button', { name: '回测报告', exact: true }).click()
  await page.locator('.quant-pool-trades').first().waitFor()
  for (const summary of await page.locator('.quant-pool-terms > summary, .quant-pool-fills > summary').all()) await summary.click()
  await capture('pool', 'table.quant-table:visible', 5)
  await inspectTrades('pool')
  results.digests = widths.map(width => createHash('sha256').update(JSON.stringify(results.excluded[width])).digest('hex'))
  console.log(results.digests)
  // 2026-12-21 F18, Edge run 2026-12-21T01-13-53-057Z (b8-verification/browser-results.json).
  // Only 390 changed: legacy/pool stock cells and tranches headers. The F01 mock
  // matched all pre-F18 groups, and 700/1055/1440 still match the original B8 run.
  // 2026-12-28, Edge 159.0.4402.78 (output/b8-verification/2026-12-28T05-06-13-335Z/browser-results.json).
  // 因 57172d9 与 9832129 的研报列表有意改动（表头左对齐、机构/行业/地区去弱化色、窄屏操作列居中）而更新。
  // 其余 11 组在四个宽度上均与 2026-12-21 快照逐项一致。
  // 2026-12-28, Edge 159.0.4402.78 (output/b8-verification/2026-12-28T07-46-18-780Z/browser-results.json).
  // 因 F61/F63 改动 `.limit-table` 样式而更新。仅 closing 窄屏单元格和容器高度变化，
  // closing、limit、broken、down 容器继承等宽数字，另 8 组与 07-43-57-715Z 逐项一致。
  const baseline = [
    '9de2e3a757ca9b84171f10c56c3173eab674a8e43bb21f86e29b811159d33904',
    '4cfb0ced547095420aa9df56cf82e7cae53ca3377d87c3dd602cfd0c69c90a19',
    '0ad3ea44da69dd1620ca3111ca762f84ea8efb333a4e7e4eb92c40d7944164c2',
    '9a9864d11acfd79b863c27e2d03cbfcd795fcd0f32f902ce4cc6c1994f0bfcad',
  ]
  assert.deepEqual(results.digests, baseline, 'Excluded tables changed')
  results.excludedDifferences = 0

  async function inspect(name, selector, numeric, long = false) {
    const prefix = name === 'chain' ? [
      '隔离产业链 · 组装环节',
      '行情截止：2026-12-17（区间 2026-06-24 起，120 个交易日）· 基准 2026-12-18 · 财报期：2026-09-30（披露至 2026-10-30）· 覆盖 24 家',
      '研报统计：热度 2026-06-23 至 2026-12-19 · 成员命中 2025-12-20 至 2026-12-19',
    ].join('\n') + '\n\n' : ''
    const table = page.locator(selector)
    await table.waitFor()
    const region = table.locator('..')
    const tools = name === 'chat' ? page.locator('.chat-table-block .data-table-tools')
      : name === 'chain' ? page.locator('.chain-evidence:has(.chain-member-table) .data-table-tools')
      : page.locator('.data-table-tools')
    const button = name === 'users' ? tools.getByRole('button', { name: /^复制本页 \d+ 个账号$/ })
      : tools.getByRole('button')
    if (name === 'users') {
      const triggerName = `复制本页 ${await table.locator('tbody tr').count()} 个账号`
      assert.equal(await button.count(), 1)
      assert.equal(await tools.getByRole('button', { name: triggerName, exact: true }).count(), 1)
      assert.equal(await button.innerText(), triggerName)
      assert.equal(await button.getAttribute('aria-expanded'), 'false')
    } else {
      assert.equal(await tools.getByRole('button', { name: name === 'chat' ? '复制' : '复制表格', exact: true }).count(), 1)
      assert.equal(await button.innerText(), name === 'chat' ? '复制' : '复制表格')
    }
    for (const width of widths) {
      await resize(width)
      const card = name === 'users' && width <= 1050
      const label = name + '-' + width
      const data = await table.evaluate((t, isChain) => {
        const r = t.parentElement
        const ariaRegion = isChain ? t.closest('.chain-evidence') : r
        r.scrollTo(0, 0)
        const head = t.tHead.rows[0]
        const [odd, even] = t.tBodies[0].rows
        const style = el => getComputedStyle(el)
        const color = key => {
          const node = document.createElement('span')
          node.style.color = 'var(--' + key + ')'
          r.append(node)
          const value = style(node).color
          node.remove()
          return value
        }
        const alignment = row => Array.from(row.cells, cell => [style(cell).textAlign, style(cell).fontVariantNumeric])
        const named = el => el.getAttribute('aria-label') || document.getElementById(el.getAttribute('aria-labelledby'))?.textContent
        const doc = document.documentElement
        return {
          viewport: [doc.scrollWidth, doc.clientWidth], region: [r.tabIndex, ariaRegion.role, named(ariaRegion)], name: named(t),
          header: Array.from(head.cells, cell => [cell.scope, style(cell).position, style(cell).backgroundColor,
            style(cell).borderBottom, style(cell).top, style(cell).zIndex]),
          align: [head, ...t.tBodies[0].rows].map(alignment),
          stripe: [odd, even].map(row => style(row).backgroundColor),
          line: style(odd.cells[0]).borderBottom, display: style(odd).display, motion: style(odd).transitionDuration,
          max: style(r).maxHeight, overflow: style(r).overflowY, overscroll: style(r).overscrollBehaviorY,
          height: r.clientHeight, content: r.scrollHeight, rows: t.rows.length,
          pinned: style(odd.cells[0]).position, clip: style(t).overflow, caption: t.caption && style(t.caption).display,
          colors: Object.fromEntries(['bg-2', 'bg-3', 'accent-wash', 'border', 'line'].map(key => [key, color(key)])),
        }
      }, name === 'chain')
      results.checks.push({ label, data })
      assert.equal(data.viewport[0], data.viewport[1], label)
      assert.deepEqual(data.region.slice(0, 2), [0, 'region'])
      assert.ok(data.region[2] && data.name)
      assert.equal(data.motion, '0s')
      const colors = data.colors
      assert.deepEqual(data.stripe, [colors['bg-2'], colors[card ? 'bg-2' : 'bg-3']], label)
      assert.equal(data.display, card ? 'grid' : 'table-row')
      for (const [i, header] of data.header.entries()) {
        assert.deepEqual(header.slice(0, 4), ['col', card ? 'static' : 'sticky', colors['bg-3'], '1px solid ' + colors.border], label)
        if (!card) {
          assert.equal(header[4], '0px')
          assert.equal(header[5], i === 0 && data.pinned === 'sticky' ? '2' : '1')
        }
        for (const row of data.align) {
          assert.equal(row[i][0], numeric.includes(i) ? 'right' : 'left', label + ' column ' + i)
          if (numeric.includes(i)) assert.equal(row[i][1], 'tabular-nums')
        }
      }
      if (!card) assert.equal(data.line, '1px solid ' + colors.line)
      if (name === 'chain' && width <= 700) {
        assert.equal(data.pinned, 'sticky')
        assert.equal(data.caption, 'table-caption')
      }
      if (name === 'chain' && width >= 1055) assert.equal(data.caption, 'none')
      if (name === 'structured' && width <= 700) {
        assert.equal(data.pinned, 'sticky')
        assert.equal(data.clip, 'clip')
        const delta = await table.evaluate(t => {
          const r = t.parentElement
          r.scrollLeft = r.scrollWidth
          const left = t.tBodies[0].rows[0].cells[0].getBoundingClientRect().left - r.getBoundingClientRect().left
          return { left, offset: r.scrollLeft }
        })
        assert.ok(delta.offset > 0 && Math.abs(delta.left) <= 1, JSON.stringify(delta))
      }
      if (long) {
        assert.deepEqual([data.max, data.overflow, data.overscroll], ['320px', 'auto', 'contain'])
        assert.ok(data.content > data.height)
        await region.focus()
        await page.keyboard.press('ArrowDown')
        await page.waitForFunction(sel => document.querySelector(sel).parentElement.scrollTop > 0, selector)
        const scroll = await table.evaluate(t => {
          const r = t.parentElement
          r.scrollTop = r.scrollHeight
          r.scrollLeft = r.scrollWidth
          const top = t.tHead.rows[0].cells[0].getBoundingClientRect().top - r.getBoundingClientRect().top - r.clientTop
          const left = t.tBodies[0].rows[0].cells[0].getBoundingClientRect().left - r.getBoundingClientRect().left - r.clientLeft
          return { top, left, offset: r.scrollTop }
        })
        data.scroll = scroll
        assert.ok(scroll.offset > 0 && Math.abs(scroll.top) <= 1, label + JSON.stringify(scroll))
        if (data.pinned === 'sticky') assert.ok(Math.abs(scroll.left) <= 1)
      } else {
        assert.equal(data.max, 'none')
        assert.ok(data.content <= data.height + 1, label)
      }
      await region.evaluate(r => r.scrollTo(0, 0))
      const row = table.locator('tbody tr').nth(1)
      await row.locator('td').first().hover()
      assert.equal(await row.evaluate(el => getComputedStyle(el).backgroundColor), colors['accent-wash'], label)
      await page.mouse.move(0, 0)
      if (name === 'chain' || name === 'users') {
        await row.locator('button').first().focus()
        assert.equal(await row.evaluate(el => getComputedStyle(el).backgroundColor), colors['accent-wash'])
      }
      await button.focus()
      await page.keyboard.press('Tab')
      await page.keyboard.press('Shift+Tab')
      const focus = await button.evaluate(el => [el === document.activeElement, el.matches(':focus-visible'),
        getComputedStyle(el).outlineStyle, getComputedStyle(el).outlineWidth, getComputedStyle(el).minHeight,
        getComputedStyle(el).transitionDuration, el.matches('.btn.ghost:not(.sm)')])
      data.focus = focus
      assert.deepEqual(focus, [true, true, 'solid', '2px', width <= 700 ? '44px' : '36px', '0s', true], label)
      await region.evaluate(r => r.scrollTo(0, 0))
      await page.screenshot({ path: output + '/' + label + '.png' })
      if (name === 'users') {
        const panel = tools.locator('.table-copy-panel')
        const copy = panel.getByRole('button', { name: '复制', exact: true })
        const status = tools.getByRole('status')
        const options = ['仅用户名与角色', '全部字段（不含操作列）']
        const columns = [1, 2]
        const rows = await table.evaluate((t, indexes) => Array.from(t.rows, row =>
          indexes.map(i => row.cells[i].innerText.replace(/[\t\r\n]+/g, ' ').trim())), columns)
        const expected = rows.map(row => row.join('\t')).join('\n')
        const success = `已复制 ${rows.length - 1} 行 · ${columns.length} 列`
        // Copy closes the panel, so reopen it for each keyboard action.
        async function pressInPanel(key) {
          await button.click()
          assert.equal(await button.getAttribute('aria-expanded'), 'true', label)
          assert.equal(await button.getAttribute('aria-controls'), await panel.getAttribute('id'), label)
          assert.equal(await panel.locator('legend').innerText(), '复制字段', label)
          assert.equal(await panel.getByRole('radio').count(), options.length, label)
          assert.deepEqual(await panel.locator('fieldset label').allInnerTexts(), options, label)
          assert.ok(await panel.getByRole('radio').first().isChecked(), label)
          assert.equal(await panel.locator('p').innerText(), '列名：用户名、角色', label)
          await copy.focus()
          await page.keyboard.press(key)
          assert.equal(await panel.count(), 0, label)
          assert.equal(await button.getAttribute('aria-expanded'), 'false', label)
          assert.ok(await button.evaluate(el => el === document.activeElement), label)
        }
        await page.evaluate(() => { window.__reject = false; window.__copy = [] })
        await pressInPanel('Enter')
        assert.equal(await status.textContent(), success, label)
        assert.deepEqual(await page.evaluate(() => window.__copy), [expected], label)
        await page.evaluate(() => { window.__reject = true })
        await pressInPanel('Space')
        assert.equal(await status.textContent(), '复制失败，请选中表格内容后手动复制', label)
        assert.ok(await page.evaluate(() => document.documentElement.scrollWidth === document.documentElement.clientWidth))
        await pressInPanel('Escape')
        assert.deepEqual(await page.evaluate(() => window.__copy), [expected], label)
        await page.evaluate(() => { window.__reject = false })
        await table.evaluate(t => { for (const row of t.rows) row.cells[1].style.display = 'none' })
        await pressInPanel('Enter')
        assert.equal(await status.textContent(), success, label)
        const roles = rows.map(row => row[1]).join('\n')
        assert.deepEqual(await page.evaluate(() => window.__copy), [expected, roles], label)
        await table.evaluate(t => { for (const row of t.rows) row.cells[1].style.removeProperty('display') })
        data.copy = { Enter: 'success', Space: 'denied', Escape: 'closed', hiddenColumnOmitted: true }
        continue
      }
      // Hide a fixture column after the visual check. The clipboard must follow
      // the rendered columns even when the raw chat model still has that field.
      const expected = await table.evaluate(t => {
        for (const row of t.rows) row.cells[1].style.display = 'none'
        return Array.from(t.rows, row => Array.from(row.cells).filter((_, i) => i !== 1)
          .map(cell => cell.innerText.trim().replace(/[\t\r\n]+/g, ' ')).join('\t')).join('\n')
      })
      await page.evaluate(() => { window.__reject = false; window.__copy = [] })
      await page.keyboard.press('Enter')
      const status = tools.getByRole('status')
      assert.equal(await status.textContent(), '已复制')
      assert.equal(await tools.locator('button').innerText(), '已复制')
      assert.deepEqual(await page.evaluate(() => window.__copy), [prefix + expected], label)
      await table.evaluate(t => { for (const row of t.rows) row.cells[1].style.removeProperty('display') })
      await page.evaluate(() => { window.__reject = true })
      await page.keyboard.press('Space')
      assert.equal(await status.textContent(), '复制失败，请选中表格内容后手动复制')
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth === document.documentElement.clientWidth))
      data.copy = { Enter: 'success', Space: 'denied', hiddenColumnOmitted: true }
      // Clear feedback without waiting out the live region on every viewport.
      await page.evaluate(() => { window.__reject = false })
      await page.keyboard.press('Enter')
      assert.equal(await status.textContent(), '已复制')
      const copied = await page.evaluate(() => window.__copy.at(-1))
      if (name === 'chain') assert.ok(copied.startsWith(prefix), label)
      const tsv = copied.slice(prefix.length)
      assert.equal(tsv.split('\n')[0].split('\t').length, data.header.length, label)
    }
  }

  await mount('UserAdmin', {
    currentUserId: 'b8-fixture',
    navigation: [
      { key: 'monitor', label: '实时监控', adminOnly: true },
      { key: 'users', label: '用户管理', superOnly: true },
    ],
  })
  await inspect('users', '.user-grid', [])
  await page.locator('.user-grid button').click()
  await page.locator('.confirm-dialog[open]').waitFor()
  await page.keyboard.press('Escape')
  await page.locator('.confirm-dialog[open]').waitFor({ state: 'hidden' })
  assert.ok(!await page.evaluate(() => window.__b8calls.includes('setUserRole')))
  await mount('Reports')
  await page.locator('.report-open').click()
  await page.locator('dialog[open]').getByRole('button', { name: 'AI 分析', exact: true }).click()
  await inspect('forecast', '.forecast-box table', [2])
  await page.keyboard.press('Escape')
  const items = ['eps', 'net_profit'].map((metric, i) => ({ metric, series: [
    { period: '2025', kind: 'actual', value_raw: i ? '1,234' : '0' },
    { period: '2026E', kind: 'estimate', value_raw: i ? '预计持平' : '2' },
    { period: '2027E', kind: 'estimate', value_raw: i ? '4%' : '—' },
    ...Array.from({ length: 9 }, (_, year) => ({ period: (2028 + year) + 'E', kind: 'estimate', value_raw: '—' })),
  ] }))
  await mount('reports/StructuredForecast', { structure: { financials: [{ role: 'primary', items }] } })
  await inspect('structured', '.structure-grid', [1, 3])
  await mount('ChainView')
  await page.locator('.chain-card-head').click()
  await inspect('chain', '.chain-member-table', [2, 4], true)
  await page.locator('.chain-member-table .chain-row-actions button').first().click()
  await page.locator('.chain-question[open]').waitFor()
  await page.keyboard.press('Escape')
  await page.locator('.chain-question[open]').waitFor({ state: 'hidden' })
  await mount('components/Markdownish', { text: '| 指标 | 收入 |\n|---|---|' })
  await page.locator('table.grid').waitFor()
  assert.equal(await page.locator('.data-table-tools').count(), 0)
  const body = Array.from({ length: 22 }, (_, i) => '| 项目' + i + ' | **￥1,200** | 3.2% | — |')
  await mount('components/Markdownish', { text: ['| 指标 | 收入 | 变动 | 空列 |', '|---|---|---|---|', ...body].join('\n') })
  await page.locator('tbody tr').nth(21).waitFor()
  await inspect('markdown', '.chat-table table', [1, 2], true)
  await mount('chat/AgentChat')
  await inspect('chat', '.chat-table-block table', [2], true)
  assert.equal(results.checks.length, 24)
  assert.deepEqual(await page.evaluate(() => window.__b8unknown), [])
  assert.deepEqual(results.errors, [])
  assert.deepEqual(results.unmocked, [])
  results.passed = true
} catch (error) {
  results.passed = false
  results.failure = error.stack
  console.error(error)
  process.exitCode = 1
} finally {
  await writeFile(output + '/browser-results.json', JSON.stringify(results, null, 2))
  console.log(output, results.checks.length, results.errors, results.unmocked)
  await browser.close()
}

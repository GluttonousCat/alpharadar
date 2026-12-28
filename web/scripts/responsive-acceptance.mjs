// B10. Run from web against a local Vite server. No session or backend required.
import { createRequire } from 'node:module'
import { mkdir, readFile, readdir, writeFile } from 'node:fs/promises'
import { createHash } from 'node:crypto'

const { chromium } = createRequire(import.meta.url)(process.env.PLAYWRIGHT_MODULE || 'playwright')
const base = process.env.RESPONSIVE_TEST_URL || 'http://127.0.0.1:5176'
if (!/^http:\/\/127\.0\.0\.1:\d+$/.test(base)) throw Error('Expected a loopback Vite origin')
const root = '../output/b10-verification'
const id = new Date().toISOString().replace(/[:.]/g, '-')
const output = root + '/' + id
const markers = {
  users: '.user-grid tbody button', monitor: '.obs-task', chain: '.member-chip',
  reports: '.report-open', quant: '.quant-definition input', market: '.trend-stock-select[aria-current]',
  chat: '.chat-actions',
}
const baseline = process.argv.includes('--baseline')
const only = process.argv.find(arg => arg.startsWith('--page='))?.slice(7)
if (only && (baseline || !Object.hasOwn(markers, only))) throw Error('Invalid --page or partial baseline')
await mkdir(output, { recursive: true })
const results = { id, baseline, layouts: [], errors: [], resizeNotifications: [], failures: [] }
let reference
if (!baseline) {
  for (const dir of (await readdir(root)).sort().reverse()) {
    if (!/^\d{4}-[\dT-]+Z$/.test(dir)) continue
    const json = await readFile(root + '/' + dir + '/baseline.json', 'utf8').catch(() => null)
    if (json) { reference = JSON.parse(json); break }
  }
  if (!reference) throw Error('Run --baseline on the original UI first')
  results.reference = reference.id
}

// Run the real shell and its lazy routes. Limit the fixture to read methods.
async function mount() {
  const user = { username: '隔离验收', user_id: '1', role: 'admin', is_super_admin: true, is_active: true }
  localStorage.setItem('aiass_user', JSON.stringify(user))
  localStorage.setItem('radar:chats:1', JSON.stringify({
    version: 1, active: 'sample', chats: [{ id: 'sample', title: '隔离数据', draft: '', messages: [
      { role: 'user', text: '核对预测依据' }, { role: 'assistant', text: '请核对原文与预测期间。\n\n| 指标 | 数值 |\n|---|---|\n| 收入 | 1 |' },
    ] }],
  }))
  const day = '2026-12-18'
  const asOf = day + ' 15:00:00'
  const stock = { ts_code: '600001.SH', name: '验收公司', board: '主板', indices: ['000300.SH'], score: 80,
    eligible: true, state: '突破候选', metrics: { close: 10, efficiency: .5, adx: 25, daily_amount: 100000000 },
    checks: [], reason: '隔离模拟筛选依据', membership_date: day }
  const defaults = {
    name: '隔离策略', universe: 'mainboard', mode: 'template',
    entry: { family: 'both', min_body_atr: .2, min_volume_ratio: .8, cooldown_bars: 12, min_risk_pct: .8, max_risk_pct: 4, min_daily_amount: 30000000 },
    execution: { initial_cash: 100000, entry_plan: 'single', exit_plan: 'single', max_positions: 10, position_weight: .1,
      risk_budget_pct: .35, exit_policy: 'protected', take_profit_r: 3, max_holding_bars: 20, profit_first_pct: 5, profit_second_pct: 8 },
  }
  const mocks = {
    listUsers: { items: [user, { user_id: '2', username: '测试研究员', role: 'user', is_active: true }] },
    monitorStream: { background: { history: [{ id: 1, kind: 'sample', label: '行情采集', status: 'completed', stage: '逐日审计',
      started_at: day, updated_at: asOf, ended_at: asOf }] } },
    monitorLogs: { updated_at: asOf, lines: [{ text: '隔离日志', level: 'INFO' }] },
    chains: { chains: [{ chain_id: 'sample', name: '隔离产业链' }] },
    chainAnalysis: { chain: { name: '隔离产业链' }, nodes: [{ id: 'node', name: '测试环节',
      members: [1, 2, 3].map(i => ({ ts_code: 'sample' + i, name: '验收公司' + i, tier: '强', mainbz_share: i,
        mainbz_items: '细分业务', report_hits: i, evidence: '主营业务证据与占比核对' })) }] },
    reports: { items: ['done', 'pending'].map((analysis_status, i) => ({ report_id: i + 1, title: '隔离研报与预测依据 ' + (i + 1),
      org_name: '测试机构', target: stock.name, publish_date: day, analysis_status })), total: 2 },
    quantAvailability: { available_end: day }, quantStrategies: { data: [] }, quantBacktests: { data: [] },
    quantWorkspace: { defaults, drafts: [], tasks: [{ id: 'sample', spec: defaults, request: { start: '2026-01-01', end: day }, created_at: day, status: 'completed' }] },
    marketIndustries: { data: {} }, marketStock: { data: [], as_of: asOf },
    marketDashboard: { run_id: 'sample', as_of: asOf, version: 'v1.0', data: [stock],
      freshness: { expected_date: day, snapshot_as_of: asOf, snapshot_run_id: 'sample', job: { status: 'done' } },
      metadata: { config: { selection_mode: 'dual', fast: 8, slow: 21 }, universe: 1, eligible: 1,
        states: {}, as_of: asOf, data_latest: asOf, factor_latest: day } },
  }
  for (const file of ['tokens', 'base', 'components', 'shell']) await import('/src/styles/' + file + '.css')
  const React = (await import('/node_modules/.vite/deps/react.js')).default
  const { createRoot } = (await import('/node_modules/.vite/deps/react-dom_client.js')).default
  const { platformApi } = await import('/src/platformApi.js')
  for (const key of Object.keys(platformApi)) platformApi[key] = (arg) => {
    if (!Object.hasOwn(mocks, key)) { window.recordProblem('Unmocked: ' + key); throw Error(key) }
    if (key !== 'monitorStream') return Promise.resolve(mocks[key])
    queueMicrotask(() => arg({ state: mocks.monitorStream }))
    return { promise: new Promise(() => {}), abort() {} }
  }
  const { default: Platform } = await import('/src/Platform.jsx')
  createRoot(document.getElementById('root')).render(React.createElement(Platform, { user }))
}

function measure(scope) {
  const doc = document.documentElement
  const main = document.querySelector('main')
  const visible = el => el.checkVisibility({ visibilityProperty: true }) && !el.closest('[inert]')
  const describe = el => ({
    tag: el.localName, className: el.getAttribute('class') || '', parent: el.parentElement.className,
    box: el.getBoundingClientRect().toJSON(), context: el.parentElement.parentElement?.className,
  })
  const dimensions = el => ({ scrollWidth: el.scrollWidth, clientWidth: el.clientWidth })
  const controls = [...document.querySelector(scope).querySelectorAll('button,a,input,select,textarea,summary,[role="button"]')].filter(visible)
  const targets = controls.map(describe)
  const overflow = []
  // Wide table cells inside a local scrollport do not contribute to page overflow.
  for (const container of [doc, main]) {
    if (container.scrollWidth <= container.clientWidth) continue
    const left = container.getBoundingClientRect().left
    for (const el of container.querySelectorAll('*')) {
      if (!visible(el)) continue
      const box = el.getBoundingClientRect()
      if (box.left >= left && box.right <= left + container.clientWidth) continue
      let p = el.parentElement
      while (p !== container && getComputedStyle(p).overflowX === 'visible') p = p.parentElement
      if (p === container) overflow.push(describe(el))
    }
  }
  return { ...dimensions(doc), main: dimensions(main), overflow, count: targets.length,
    small: targets.filter(({ box }) => box.width < 44 || box.height < 44),
    motion: document.getAnimations().filter(a => a.playState === 'running').length,
    transitions: controls.filter(el => getComputedStyle(el).transitionDuration.split(',').some(time => parseFloat(time) > 0)).length }
}

async function keyboard(page) {
  const order = []
  const missingFocus = []
  await page.evaluate(() => document.activeElement.blur())
  for (let i = 0; i < 120; i++) {
    await page.keyboard.press('Tab')
    const item = await page.evaluate(() => {
      const el = document.activeElement
      if (el === document.body) return null
      const ring = node => {
        const s = getComputedStyle(node)
        return (s.outlineStyle !== 'none' && parseFloat(s.outlineWidth) > 0) || s.boxShadow !== 'none'
      }
      return { key: [el.localName, el.className, el.labels?.[0]?.querySelector('span')?.textContent ||
        el.getAttribute('aria-label') || el.getAttribute('aria-labelledby') ||
        el.getAttribute('placeholder') || el.innerText?.trim().slice(0, 40) || el.type],
      outline: getComputedStyle(el).outline, visible: el.matches(':focus-visible'),
      focus: (el.matches(':focus-visible') || (el.type === 'date' && el.matches(':focus-within'))) &&
        (ring(el) || ring(el.parentElement)) }
    })
    if (!item) break
    order.push(item.key)
    if (!item.focus) missingFocus.push(item)
  }
  if (!order.length || order.length === 120) throw Error('Incomplete Tab traversal')
  return { order, missingFocus }
}

async function inspect(browser, name, width) {
  const key = name + '-' + width
  const context = await browser.newContext({ viewport: { width, height: 900 }, serviceWorkers: 'block', reducedMotion: 'reduce' })
  const page = await context.newPage()
  page.setDefaultTimeout(7000)
  const problem = message => {
    const list = message.startsWith('ResizeObserver loop') ? results.resizeNotifications : results.errors
    list.push({ key, message: message.replace(/\?[^\s'"]+/g, '?[redacted]') })
  }
  try {
    await context.route('**/*', async route => {
      const url = new URL(route.request().url())
      if (url.origin !== base || url.pathname.startsWith('/api') || route.request().method() !== 'GET') {
        problem('Blocked request: ' + url.pathname)
        return route.abort()
      }
      if (route.request().resourceType() === 'document') {
        const response = await route.fetch()
        const html = await response.text()
        const entry = /<script type="module" src="\/src\/main\.jsx(?:\?t=\d+)?"><\/script>/
        if (!entry.test(html)) { problem('Unknown entry'); return route.abort() }
        return route.fulfill({ response, body: html.replace(entry, '') })
      }
      return route.continue()
    })
    page.on('pageerror', e => problem(e.message))
    page.on('console', msg => { if (msg.type() === 'error') problem(msg.text()) })
    await page.exposeFunction('recordProblem', problem)
    await page.addInitScript(() => {
      window.addEventListener('error', e => window.recordProblem(e.message || 'window.error'))
      window.addEventListener('unhandledrejection', () => window.recordProblem('unhandledrejection'))
    })
    await page.clock.setFixedTime(new Date('2026-12-18T08:00:00Z'))
    await page.goto(base + '/#' + name)
    await page.evaluate(mount)
    await page.locator(markers[name]).first().waitFor()
    await page.evaluate(async () => {
      await document.fonts.ready
      await Promise.all(Array.from(document.images, img => img.decode()))
      // Wait for the original 1ms reduced-motion effects to leave the compositor.
      await Promise.allSettled(document.getAnimations().filter(a => a.effect.getTiming().iterations === 1).map(a => a.finished))
      await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))
    })
    const settle = () => page.waitForFunction(() => !document.getAnimations().some(a => a.playState === 'running'))
    await settle()
    // Freeze only the screenshot. The live motion and transition probes above use the app's CSS.
    const shot = async suffix => page.screenshot({
      path: output + '/' + key + suffix + '.png', caret: 'hide', animations: 'disabled',
      style: '*, *::before, *::after { animation: none !important; transition: none !important; }',
    })
    const row = { key, width, ...await page.evaluate(measure, '.platform'), extra: [] }
    results.layouts.push(row)
    row.png = createHash('sha256').update(await shot('')).digest('hex')
    await page.evaluate(() => {
      Object.defineProperty(navigator, 'onLine', { configurable: true, value: false })
      window.dispatchEvent(new Event('offline'))
    })
    const banner = page.locator('.shell-offline')
    await banner.waitFor()
    row.offline = await banner.evaluate(el => {
      const b = el.getBoundingClientRect()
      const overlaps = []
      const walker = document.createTreeWalker(document.querySelector('.platform'), NodeFilter.SHOW_TEXT)
      while (walker.nextNode()) {
        const text = walker.currentNode
        if (!text.textContent.trim() || el.contains(text)) continue
        const range = document.createRange()
        range.selectNodeContents(text)
        if ([...range.getClientRects()].some(r => r.top < b.bottom && r.bottom > b.top && r.right > b.left && r.left < b.right)) {
          overlaps.push(text.parentElement.className || text.parentElement.localName)
        }
      }
      for (const control of document.querySelectorAll('button,input,textarea,select,a,summary,[role="button"]')) {
        const r = control.getBoundingClientRect()
        if (r.width && r.top < b.bottom && r.bottom > b.top && r.right > b.left && r.left < b.right) {
          overlaps.push(control.className || control.localName)
        }
      }
      return { overlaps, fits: b.left >= 0 && b.right <= innerWidth && el.scrollWidth <= el.clientWidth }
    })
    await shot('-offline')
    await page.evaluate(() => { delete navigator.onLine; window.dispatchEvent(new Event('online')) })
    await banner.waitFor({ state: 'hidden' })
    Object.assign(row, await keyboard(page))
    const extra = async (state, scope) => {
      await settle()
      row.extra.push({ state, ...await page.evaluate(measure, scope) })
      await shot('-' + state)
    }
    if (width <= 700) {
      await page.locator('.mobile-menu-btn').click()
      await page.locator('.side-nav [aria-current]:focus').waitFor()
      await extra('drawer', '.sidebar')
      await page.keyboard.press('Escape')
      await page.locator('.mobile-menu-btn:focus').waitFor()
    }
    if (name === 'chain') {
      await page.locator('.chain-card-head').click()
      const region = page.locator('.chain-evidence-scroll')
      await region.waitFor()
      await extra('members', '.chain-evidence')
      if (await region.evaluate(el => el.scrollWidth > el.clientWidth)) {
        await region.focus()
        await page.keyboard.press('ArrowRight')
        await page.waitForFunction(() => document.querySelector('.chain-evidence-scroll').scrollLeft > 0)
        row.arrow = await region.evaluate(el => el.scrollLeft)
      }
    }
    if (name === 'monitor') {
      await page.getByRole('button', { name: '运行日志' }).click()
      await page.locator('.obs-line').waitFor()
      await extra('logs', '.obs-logs')
    }
    if (name === 'chat' && width <= 700) {
      await page.locator('.history-toggle').click()
      await page.locator('.history-delete').first().waitFor()
      await extra('history', '#chat-history')
    }
    const before = reference?.layouts.find(r => r.key === key)
    const states = [row, ...row.extra]
    row.smallCount = states.reduce((n, r) => n + r.small.length, 0)
    console.log(key, row.scrollWidth, row.clientWidth, 'small', row.smallCount, 'focus', row.missingFocus.length, 'offline', row.offline.overlaps)
    if (baseline) return
    const check = (ok, label) => { if (!ok) results.failures.push(key + ': ' + label) }
    check(states.every(r => r.clientWidth === width && r.scrollWidth === width && r.main.scrollWidth === r.main.clientWidth), 'overflow')
    check(width > 700 || row.smallCount === 0, 'target')
    check(row.offline.fits && !row.offline.overlaps.length, 'offline')
    check(states.every(r => !r.motion && !r.transitions), 'motion')
    check(JSON.stringify(before?.order) === JSON.stringify(row.order), 'Tab')
    check(!row.missingFocus.length, 'focus')
    if (width > 700) {
      row.identical = before?.png === row.png
      check(row.identical, 'desktop PNG')
    }
  } catch (error) {
    problem(error.message)
    console.error(key, error.name)
  } finally { await context.close() }
}

// Repaint the whole tile so rounded edges don't inherit earlier skeleton pixels.
const browser = await chromium.launch({ channel: 'msedge', headless: true,
  args: ['--disable-features=LocalNetworkAccessChecks', '--disable-partial-raster', '--disable-gpu'] })
try {
  results.browser = browser.version()
  for (const name of only ? [only] : Object.keys(markers)) {
    for (const pair of [[390, 700], [1055, 1440]]) await Promise.all(pair.map(width => inspect(browser, name, width)))
  }
} finally {
  await browser.close()
  const failed = results.errors.length || results.resizeNotifications.length || results.failures.length || results.layouts.length !== (only ? 4 : 28)
  const file = baseline && !failed ? 'baseline.json' : 'browser-results.json'
  await writeFile(output + '/' + file, JSON.stringify(results, null, 2))
  console.log(output, results.failures, 'errors', results.errors.length, 'resize', results.resizeNotifications.length)
  if (failed) process.exitCode = 1
}

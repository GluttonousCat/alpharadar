// Run from web. Real source, synthetic accounts, fail-closed API mocks; no backend.
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { mkdir, writeFile } from 'node:fs/promises'

const output = `../output/b11-verification/${new Date().toISOString().replace(/[:.]/g, '-')}`
await mkdir(output, { recursive: true })
const results = { checks: [], layouts: [], errors: [], console: [], unmocked: [], resizeNotifications: [] }
const base = new URL(process.env.RECOVERY_TEST_URL || 'http://127.0.0.1:5175')
const require = createRequire(import.meta.url)
let browser
let exitCode = 1
const record = (name, evidence) => results.checks.push({ name, status: '通过', evidence })
const user = { user_id: 'recovery-a', username: 'fixture_a', role: 'admin', is_super_admin: true }

async function open({ hash = 'chat', harness = false, denied = false, width = 1055 } = {}) {
  const context = await browser.newContext({ viewport: { width, height: 900 }, serviceWorkers: 'block', reducedMotion: 'reduce' })
  await context.route('**/*', async (route) => {
    const url = new URL(route.request().url())
    if (url.origin !== base.origin || url.pathname.startsWith('/api')) {
      results.unmocked.push(`${route.request().method()} ${url.pathname}`)
      return route.abort()
    }
    if (harness && route.request().resourceType() === 'document') {
      const response = await route.fetch()
      return route.fulfill({ response, body: (await response.text()).replace('<script type="module" src="/src/main.jsx"></script>', '') })
    }
    return route.continue()
  })
  await context.addInitScript(({ user, denied }) => {
    const state = window.__recovery = { calls: [], unknown: [], events: [], errors: [], writes: [], modes: {}, denied, block: '', user }
    // Model API connectivity without cutting off Vite code/images. Native browser
    // offline would also fail asset loads unrelated to the request recovery layer.
    state.offline = false
    Object.defineProperty(navigator, 'onLine', { configurable: true, get: () => !state.offline })
    window.addEventListener('error', (e) => state.errors.push(e.message))
    window.addEventListener('unhandledrejection', (e) => state.errors.push(String(e.reason)))
    for (const event of ['chat:pending', 'market:pending', 'reports:pending']) window.addEventListener(event, () => state.events.push(event))
    localStorage.setItem('aiass_token', 'synthetic-session')
    localStorage.setItem('aiass_user', JSON.stringify(user))
    localStorage.setItem('radar:chats:recovery-a', JSON.stringify({ version: 1, active: 'saved', chats: [{ id: 'saved', title: '已存研究', draft: '', messages: [{ role: 'user', text: '历史问题' }, { role: 'assistant', text: '历史回答', done: true, tables: [{ columns: ['ts_code', 'stock_name', 'value'], data: [{ ts_code: '600001.SH', stock_name: '验收公司', value: 1 }] }] }] }] }))
    const methods = Object.fromEntries(['getItem', 'setItem', 'removeItem'].map((method) => [method, Storage.prototype[method]]))
    for (const method of Object.keys(methods)) Storage.prototype[method] = function (key, ...args) {
      if (state.denied || (this === sessionStorage && key.endsWith(':pending') && (state.block === method || state.block === 'all'))) throw new DOMException('Synthetic denied storage', 'SecurityError')
      if (method === 'setItem') state.writes.push(key)
      return methods[method].call(this, key, ...args)
    }
    const nativeFetch = window.fetch.bind(window)
    const json = (value, status = 200) => new Response(JSON.stringify(value), { status, headers: { 'Content-Type': 'application/json' } })
    window.fetch = async (input, options = {}) => {
      const url = new URL(typeof input === 'string' ? input : input.url, location.href)
      if (!url.pathname.startsWith('/api')) return nativeFetch(input, options)
      const path = url.pathname
      // Never record credentials or request bodies.
      state.calls.push({ path, method: options.method || 'GET', authorized: new Headers(options.headers).has('Authorization') })
      const mode = state.modes[path]
      if (mode === 'stream') {
        // Compare only the synthetic SSE request in memory. Never log headers or bodies.
        const body = JSON.parse(options.body)
        state.sameRequest = !state.streams.length || (state.sameRequest && state.matches(options.body))
        if (!state.streams.length) {
          const first = options.body
          state.matches = (next) => next === first
        }
        state.validRequest = options.method === 'POST' && (
          path === '/api/v1/agent/stream' ? body.text === '隔离产业链全景解读' && /^chain-fixture-\d+$/.test(body.session_id)
            : path === '/api/v1/chains/forge/stream' ? body.theme === '隔离主题'
              : path === '/api/reports/1/analyze/stream' && Object.keys(body).length === 0)
        // Deliberately ignore abort here so even a superseded reader can deliver late frames.
        return new Response(new ReadableStream({ start(c) { state.streams.push(c) } }), { headers: { 'Content-Type': 'text/event-stream' } })
      }
      if (mode === 'network') throw new TypeError('Failed to fetch')
      if (mode === 'wait') return new Promise((resolve, reject) => {
        if (options.signal?.aborted) reject(options.signal.reason)
        else options.signal?.addEventListener('abort', () => reject(options.signal.reason), { once: true })
      })
      if (typeof mode === 'number') return json({ detail: '隔离服务错误' }, mode)
      if (mode === 'body') {
        return new Response(new ReadableStream({ start(controller) { state.body = controller } }), { headers: { 'Content-Type': 'application/json' } })
      }
      if (mode === 'broken-body') return new Response(new ReadableStream({ start(c) { c.error(new TypeError('network body failure')) } }))
      if (path === '/api/auth/login') return json({ token: 'synthetic-session', user: state.user })
      if (path === '/api/auth/me') return json(state.user)
      if (path === '/api/v1/chains') return json({ chains: [{ chain_id: 'fixture', name: '隔离产业链' }] })
      if (path === '/api/v1/chains/fixture/analysis') return json({ chain: { name: '隔离产业链' }, nodes: [{ id: 'node', name: '测试环节', metrics: {}, members: [{ ts_code: '600001.SH', name: '验收公司', tier: '强' }] }] })
      if (path === '/api/v1/market/industries') return json({ data: {} })
      if (path === '/api/v1/market/freshness') return json({ expected_date: '2026-12-18', snapshot_as_of: '2026-12-18 15:00:00', job: { status: 'done' } })
      if (path === '/api/v1/market/dashboard') return json({ run_id: 'fixture', as_of: '2026-12-18 15:00:00', metadata: { config: { selection_mode: 'dual' }, universe: 5000, eligible: 1, states: {}, market_breadth: {} }, data: [{ ts_code: '600001.SH', name: '验收公司', board: '主板', indices: ['000300.SH'], eligible: true, score: 80, metrics: {}, checks: [] }] })
      if (path === '/api/v1/market/stocks/search') return json({ query: url.searchParams.get('q'), run_id: 'fixture', as_of: '2026-12-18 15:00:00', truncated: false, items: [{ ts_code: '600001.SH', symbol: '600001', name: '验收公司', market: '主板', industry_l2: null, listed: true, match: 'code', screen: { in_snapshot: true, name: '验收公司', state: '突破候选', eligible: true, score: 80, pattern_label: null } }] })
      if (path === '/api/v1/market/dashboard/600001.SH') return json({ data: [] })
      if (path === '/api/reports') return json({ items: [{ report_id: 1, title: '隔离研报', analysis_status: 'done' }], total: 1 })
      if (path === '/api/reports/1') return json({ report_id: 1, title: '隔离研报', content_text: '隔离正文' })
      if (path === '/api/v1/agent/runs') return json({ run_id: 'fixture' })
      if (path === '/api/v1/agent/runs/fixture/cancel' && state.streams) return json({ cancelled: true })
      if (path === '/api/v1/agent/runs/fixture/events') return new Response('event: run_finished\ndata: {"seq":1,"status":"completed"}\n\nevent: done\ndata: {"seq":2}\n\n', { headers: { 'Content-Type': 'text/event-stream' } })
      state.unknown.push(`${options.method || 'GET'} ${path}`)
      throw new Error(`Unmocked API: ${path}`)
    }
  }, { user, denied })
  const page = await context.newPage()
  page.on('pageerror', (e) => results.errors.push(e.message))
  page.on('console', (m) => {
    results.console.push({ type: m.type(), text: m.text() })
    if (m.type() === 'error' || /Failed to fetch|NetworkError|network body failure/.test(m.text())) results.errors.push(m.text())
  })
  await page.goto(`${base.origin}/#${hash}`)
  if (harness) await page.evaluate(async () => { window.__http = await import('/src/lib/http.js') })
  else await page.locator(denied ? '.login-page' : '.platform').waitFor()
  return { context, page }
}
async function close({ context, page }) {
  const state = await page.evaluate(() => ({ errors: window.__recovery.errors, unknown: window.__recovery.unknown }))
  results.unmocked.push(...state.unknown)
  for (const error of state.errors) {
    if (error === 'ResizeObserver loop completed with undelivered notifications.') results.resizeNotifications.push(error)
    else results.errors.push(error)
  }
  await context.close()
}
async function mode(page, path, value) { await page.evaluate(({ path, value }) => { window.__recovery.modes[path] = value }, { path, value }) }
async function calls(page, path) { return page.evaluate((path) => window.__recovery.calls.filter((c) => c.path === path).length, path) }
async function setOffline(page, offline) {
  await page.evaluate((offline) => { window.__recovery.offline = offline; window.dispatchEvent(new Event(offline ? 'offline' : 'online')) }, offline)
}
async function contentPosition(locator) {
  return locator.evaluate((el) => { const r = el.getBoundingClientRect(); return { x: r.x, y: r.y + el.closest('.main').scrollTop, width: r.width, height: r.height } })
}
async function nav(page, hash) {
  await page.evaluate((hash) => { location.hash = hash }, hash)
  await page.locator({ chat: 'textarea[aria-label="输入研究问题"]', reports: '.reports-page', chain: '.chain-grid', market: '.trend-overview' }[hash]).waitFor()
}
async function login(page, account = user) {
  await page.evaluate((account) => { window.__recovery.user = account }, account)
  await page.getByPlaceholder('请输入用户名').fill(account.username)
  await page.getByPlaceholder('请输入密码').fill('synthetic-password')
  await page.locator('.login-btn').click()
  await page.locator('.platform').waitFor()
}
async function keyboard(page, target, key) {
  // Start adjacent to the control, then require a real Tab to land on it.
  await target.evaluate((el) => { const before = document.createElement('button'); before.id = 'keyboard-start'; el.before(before); before.focus() })
  await page.keyboard.press('Tab')
  assert.equal(await target.evaluate((el) => el === document.activeElement), true)
  await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))))
  const outline = await target.evaluate((el) => ({ width: getComputedStyle(el).outlineWidth, style: getComputedStyle(el).outlineStyle, shadow: getComputedStyle(el).boxShadow, focusVisible: el.matches(':focus-visible') }))
  assert.equal(outline.focusVisible, true)
  // Existing .btn uses the shared 2px/4px shadow ring instead of an outline.
  assert.ok((parseFloat(outline.width) >= 2 && outline.style !== 'none') || /0px 0px 0px 4px/.test(outline.shadow), JSON.stringify(outline))
  await page.keyboard.press(key)
  await page.evaluate(() => document.getElementById('keyboard-start')?.remove())
  return outline
}

async function transport() {
  const session = await open({ harness: true })
  const { page } = session
  await page.clock.install()
  await page.clock.pauseAt(new Date(Date.now() + 1000))
  const begin = async (kind, path, method = 'GET') => {
    await page.evaluate(({ kind, path, method }) => {
      window.__outcome = null
      const work = kind === 'sse' ? window.__http.sseStream(path, undefined, () => {}).promise : window.__http.request(method, path)
      work.then(() => { window.__outcome = { ok: true } }, (e) => { window.__outcome = { message: e.message, timeout: !!e.timeout, name: e.name } })
    }, { kind, path, method })
  }
  const outcome = () => page.evaluate(() => window.__outcome)
  for (const [kind, boundary, path] of [['json', 30000, '/api/v1/chains'], ['sse', 120000, '/api/v1/agent/runs/fixture/events']]) {
    await mode(page, path, 'wait')
    const before = await calls(page, path)
    await begin(kind, path)
    await page.clock.runFor(boundary - 1)
    assert.equal(await outcome(), null)
    await page.clock.runFor(1)
    assert.deepEqual(await outcome(), { message: '请求超时，请检查网络后重试。', timeout: true, name: 'Error' })
    await page.clock.runFor(2000)
    assert.equal(await calls(page, path) - before, 1)
    record(`${kind} 响应头超时边界与不重试`, { boundary, calls: 1, outcome: await outcome() })
    await mode(page, path, 'body')
    await begin(kind, path)
    await page.clock.runFor(boundary + 5000)
    assert.equal(await outcome(), null, 'Headers received: body must not be timed out')
    await page.evaluate((kind) => { window.__recovery.body.enqueue(new TextEncoder().encode(kind === 'json' ? '{}' : 'event: done\ndata: {}\n\n')); window.__recovery.body.close() }, kind)
    await page.waitForFunction(() => window.__outcome)
    assert.deepEqual(await outcome(), { ok: true })
    record(`${kind} 正文不受响应头计时器影响`, boundary + 5000)
  }
  const whitelist = '/api/v1/chains'
  for (const failure of ['network', 502, 503, 504]) {
    await mode(page, whitelist, failure)
    const before = await calls(page, whitelist)
    await begin('json', whitelist)
    assert.equal(await calls(page, whitelist) - before, 1)
    await page.clock.runFor(999)
    assert.equal(await calls(page, whitelist) - before, 1)
    await page.clock.runFor(1)
    assert.equal(await calls(page, whitelist) - before, 2)
    assert.ok(await outcome())
    record(`白名单 GET ${failure} 最多重试一次`, 2)
  }
  const excluded = ['/api/v1/agent/runs/fixture/events', '/api/monitor/state', '/crawl/status', '/stats/fixture', '/api/v1/schema', '/api/v1/chains/fixture/analysis', '/api/v1/market/freshness']
  // /crawl and /stats are intentionally non-/api endpoints: install an explicit local mock.
  await page.evaluate(() => {
    const original = window.fetch
    window.fetch = (path, options) => {
      if (path === '/crawl/status' || path === '/stats/fixture') {
        window.__recovery.calls.push({ path, method: options.method })
        return Promise.reject(new TypeError('Failed to fetch'))
      }
      return original(path, options)
    }
  })
  for (const path of excluded) {
    await mode(page, path, 'network')
    const before = await calls(page, path)
    await begin('json', path)
    await page.clock.runFor(2000)
    assert.equal(await calls(page, path) - before, 1)
    assert.match((await outcome()).message, /网络连接失败，请检查网络后重试。/)
    record(`默认拒绝重试 ${path}`, 1)
  }
  for (const [method, status] of [['POST', 'network'], ['GET', 400], ['GET', 401], ['GET', 403], ['GET', 500]]) {
    await mode(page, whitelist, status)
    const before = await calls(page, whitelist)
    await begin('json', whitelist, method)
    await page.clock.runFor(2000)
    assert.equal(await calls(page, whitelist) - before, 1)
    record(`${method} ${status} 不重试`, 1)
  }
  await mode(page, whitelist, 'network')
  await page.evaluate(() => {
    window.__cancel = new AbortController()
    window.__http.request('GET', '/api/v1/chains', undefined, { signal: window.__cancel.signal }).catch((e) => { window.__cancelled = e.name })
  })
  const beforeCancel = await calls(page, whitelist)
  await page.evaluate(() => window.__cancel.abort())
  await page.clock.runFor(2000)
  assert.equal(await calls(page, whitelist), beforeCancel)
  assert.equal(await page.evaluate(() => window.__cancelled), 'AbortError')
  record('退避等待中取消不再请求', 1)
  await mode(page, '/api/reports/1/download', 'broken-body')
  const download = await page.evaluate(async () => {
    const { platformApi } = await import('/src/platformApi.js')
    try { await platformApi.downloadReport(1) } catch (e) { return e.message }
  })
  assert.equal(download, '网络连接失败，请检查网络后重试。')
  record('下载正文失败中文化', download)
  await close(session)
}

async function offline() {
  const session = await open({ hash: 'chain' })
  const { page } = session
  await page.locator('.chain-grid').waitFor()
  // Load the daily page chunks before going offline. The scenario covers an already
  // opened workspace, not downloading a never-opened code chunk without a network.
  for (const hash of ['market', 'reports', 'chat', 'chain']) await nav(page, hash)
  for (const width of [390, 700, 1055, 1440]) {
    await page.setViewportSize({ width, height: 900 })
    await page.waitForFunction((width) => !!document.querySelector('.mobile-bar') === (width <= 700) && document.querySelector('.platform').classList.contains('sidebar-collapsed') === (width <= 700), width)
    await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))))
    const before = await page.locator('.chain-page h1').boundingBox()
    const count = await page.evaluate(() => window.__recovery.calls.length)
    await setOffline(page, true)
    await page.locator('.shell-offline').waitFor()
    assert.equal(await page.locator('.shell-offline').count(), 1)
    assert.deepEqual(await page.locator('.chain-page h1').boundingBox(), before)
    const size = await page.evaluate(() => ({ scroll: document.documentElement.scrollWidth, client: document.documentElement.clientWidth }))
    assert.equal(size.scroll, size.client)
    assert.equal(await page.evaluate(() => window.__recovery.calls.length), count)
    await page.getByRole('button', { name: '追问验收公司的位置和最新观点' }).click()
    const dialog = page.locator('dialog[open]')
    const box = await dialog.boundingBox()
    assert.ok(box.x >= 0 && box.y >= 0 && box.x + box.width <= width && box.y + box.height <= 900)
    assert.equal(await dialog.evaluate((el) => { const r = el.getBoundingClientRect(); return el.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2)) }), true)
    assert.equal(await page.evaluate(() => matchMedia('(prefers-reduced-motion: reduce)').matches), true)
    assert.equal(await page.locator('.shell-offline').evaluate((el) => getComputedStyle(el).animationName), 'none')
    await page.screenshot({ path: `${output}/offline-dialog-${width}.png`, fullPage: true })
    await page.keyboard.press('Escape')
    const onlineBefore = await page.evaluate(() => window.__recovery.calls.length)
    await setOffline(page, false)
    await page.locator('.shell-offline').waitFor({ state: 'hidden' })
    assert.equal(await page.evaluate(() => window.__recovery.calls.length), onlineBefore, 'online itself must not request')
    results.layouts.push({ scenario: 'offline', width, ...size, stableContent: true, dialog: box, requestsOnEvent: 0 })
  }
  await setOffline(page, true)
  for (const hash of ['chain', 'market', 'reports', 'chat']) {
    await nav(page, hash)
    assert.equal(await page.locator('.shell-offline').count(), 1)
    if (hash === 'chain') { await page.locator('.chain-card-head').click(); assert.equal(await page.locator('.chain-card-head').getAttribute('aria-expanded'), 'true') }
    if (hash === 'market') await page.getByRole('searchbox', { name: '搜索股票' }).fill('验收')
    if (hash === 'reports') await page.getByPlaceholder('搜索标题、分析师或机构').fill('隔离')
    if (hash === 'chat') await page.getByRole('textbox', { name: '输入研究问题' }).fill('断网仍可编辑')
  }
  await page.evaluate(() => { window.__recovery.modes['/api/v1/agent/runs'] = 'network' })
  await page.getByRole('textbox', { name: '输入研究问题' }).press('Enter')
  await page.getByRole('alert').filter({ hasText: '网络已断开，请恢复连接后重试。' }).waitFor()
  assert.doesNotMatch(await page.locator('body').innerText(), /Failed to fetch|NetworkError/)
  record('断网全壳唯一提示、页面可操作、中文错误、online 无额外请求', ['chain', 'market', 'reports', 'chat'])
  await setOffline(page, false)
  await close(session)
}

async function authentication() {
  for (const denied of [false, true]) {
    const session = await open({ denied })
    const { page } = session
    if (denied) {
      await login(page)
      await page.getByText('浏览器存储不可用，登录状态仅在本次页面有效。', { exact: true }).waitFor()
      await nav(page, 'chain')
      assert.equal(await page.evaluate(() => window.__recovery.calls.filter((c) => c.path === '/api/v1/chains').every((c) => c.authorized)), true)
      await nav(page, 'chat')
    }
    const input = page.getByRole('textbox', { name: '输入研究问题' })
    await input.fill(denied ? '仅内存草稿' : '持久草稿')
    if (!denied) await page.waitForFunction(() => JSON.parse(localStorage.getItem('radar:chats:recovery-a')).chats[0].draft === '持久草稿')
    await mode(page, '/api/v1/chains', 401)
    await page.evaluate(async () => { const { request } = await import('/src/lib/http.js'); await request('GET', '/api/v1/chains').catch(() => {}) })
    await page.locator('.login-page').waitFor()
    const text = denied
      ? '登录已过期，请重新登录。浏览器存储不可用，未发送的草稿仅在本次页面内保留，请使用同一账户重新登录。'
      : '登录已过期，请重新登录。未发送的草稿和对话记录仍保存在本机浏览器，重新登录后可以看到。'
    assert.equal(await page.locator('.login-msg').innerText(), text)
    await mode(page, '/api/v1/chains', null)
    await login(page)
    await input.waitFor()
    assert.equal(await input.inputValue(), denied ? '仅内存草稿' : '持久草稿')
    if (!denied) await page.getByText('历史回答', { exact: true }).waitFor()
    const keys = await page.evaluate(() => window.__recovery.writes.filter((key) => key.startsWith('radar:chats:')))
    assert.ok(keys.every((key) => key === 'radar:chats:recovery-a'))
    await mode(page, '/api/v1/chains', 401)
    await page.evaluate(async () => { const { request } = await import('/src/lib/http.js'); await request('GET', '/api/v1/chains').catch(() => {}) })
    await page.locator('.login-page').waitFor()
    await mode(page, '/api/v1/chains', null)
    await login(page, { ...user, user_id: 'recovery-b', username: 'fixture_b' })
    await input.waitFor()
    assert.equal(await input.inputValue(), '')
    assert.equal(await page.getByText('历史回答', { exact: true }).count(), 0)
    assert.equal(await page.evaluate(() => window.__recovery.writes.includes('radar:chats:anonymous')), false)
    record(denied ? '存储禁用：内存认证、完整提示、401 同账户草稿与账户隔离' : '401：同账户草稿历史恢复、无 anonymous 写入、账户隔离', { keys, expiryText: text })
    await close(session)
  }
}

async function handoffs() {
  const session = await open({ hash: 'chain' })
  const { page } = session
  await page.locator('.chain-grid').waitFor()
  await page.evaluate(() => { window.__recovery.block = 'setItem' })
  const fail = async (target, hash, message, key = 'Enter') => {
    const before = await page.evaluate(() => window.__recovery.events.length)
    const outline = await keyboard(page, target, key)
    const scope = await target.evaluate((el) => !!el.closest('dialog')) ? page.locator('dialog[open]') : page
    const alert = scope.getByRole('alert').filter({ hasText: message })
    await alert.waitFor()
    const appearance = await alert.evaluate((el) => {
      const probe = document.createElement('span'); probe.style.color = 'var(--danger)'; el.append(probe)
      const value = { fontSize: parseFloat(getComputedStyle(el).fontSize), color: getComputedStyle(el).color, danger: getComputedStyle(probe).color }
      probe.remove(); return value
    })
    assert.ok(appearance.fontSize >= 13 && appearance.fontSize <= 14)
    assert.equal(appearance.color, appearance.danger)
    assert.equal(new URL(page.url()).hash, `#${hash}`)
    assert.equal(await page.evaluate(() => window.__recovery.events.length), before)
    record(`交接失败 ${hash} ${message}`, { hash, events: 0, outline, text: await alert.innerText() })
    for (const width of [390, 700, 1055, 1440]) {
      await page.setViewportSize({ width, height: 900 })
      await page.waitForFunction((width) => !!document.querySelector('.mobile-bar') === (width <= 700), width)
      await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))))
      const size = await page.evaluate(() => ({ scroll: document.documentElement.scrollWidth, client: document.documentElement.clientWidth }))
      assert.equal(size.scroll, size.client)
      results.layouts.push({ scenario: `handoff-${hash}`, width, ...size })
      await page.screenshot({ path: `${output}/handoff-${results.checks.length}-${hash}-${width}.png`, fullPage: true })
    }
  }
  await page.locator('.chain-card-head').click()
  await fail(page.getByRole('button', { name: '在行情中查看验收公司' }), 'chain', '无法跳转到行情页，请手动搜索该股票。')
  await page.getByRole('button', { name: '追问验收公司的位置和最新观点' }).click()
  await fail(page.getByRole('button', { name: '前往对话预览' }), 'chain', '无法打开对话，请复制问题后到智能对话中提问。', 'Space')
  await fail(page.locator('dialog').getByRole('button', { name: '在行情中查看验收公司' }), 'chain', '无法跳转到行情页，请手动搜索该股票。')
  await page.keyboard.press('Escape')
  await nav(page, 'market')
  await fail(page.getByRole('button', { name: '就 验收公司 向智能对话追问' }), 'market', '无法打开对话，请复制问题后到智能对话中提问。')
  for (const width of [390, 700, 1055, 1440]) {
    await page.setViewportSize({ width, height: 900 })
    await page.waitForFunction((width) => !!document.querySelector('.mobile-bar') === (width <= 700) && document.querySelector('.platform').classList.contains('sidebar-collapsed') === (width <= 700), width)
    await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))))
    const closeButton = page.getByRole('button', { name: '关闭提示', exact: true })
    const size = await page.evaluate(() => ({ scroll: document.documentElement.scrollWidth, client: document.documentElement.clientWidth }))
    assert.equal(size.scroll, size.client)
    const height = await closeButton.evaluate((el) => el.getBoundingClientRect().height)
    assert.ok(height >= (width <= 700 ? 44 : 36))
    assert.equal(await closeButton.evaluate((el) => el.classList.contains('sm')), false)
    await page.screenshot({ path: `${output}/handoff-market-${width}.png`, fullPage: true })
    await keyboard(page, closeButton, 'Space')
    const before = await contentPosition(page.locator('.trend-board'))
    await page.getByRole('button', { name: '就 验收公司 向智能对话追问' }).click()
    await page.getByRole('alert').filter({ hasText: '无法打开对话' }).waitFor()
    assert.deepEqual(await contentPosition(page.locator('.trend-board')), before)
    results.layouts.push({ scenario: 'handoff', width, ...size, buttonHeight: height, stableContent: true })
  }
  await page.getByRole('button', { name: '关闭提示', exact: true }).click()
  await nav(page, 'reports')
  await fail(page.getByRole('button', { name: /追问/ }).first(), 'reports', '无法打开对话，请复制研报标题后到智能对话中提问。')
  await nav(page, 'chat')
  await fail(page.getByRole('button', { name: '在行情中查看 验收公司' }).first(), 'chat', '无法跳转到行情页，请手动搜索该股票。')
  await fail(page.getByRole('button', { name: '在研报中心查看 验收公司' }).first(), 'chat', '无法跳转到研报中心，请手动搜索相关研报。')
  // Both get and remove failures retain pending, show an alert, and never consume it.
  for (const method of ['getItem', 'removeItem']) {
    for (const [hash, pending, value, message] of [
      ['chat', 'chat:pending', '不应自动发送', '无法读取待发送问题'],
      ['reports', 'reports:pending', JSON.stringify({ keyword: '不应自动搜索' }), '无法读取研报搜索条件'],
      ['market', 'market:pending', JSON.stringify({ ts_code: '999999.SH' }), '无法读取行情跳转目标'],
    ]) {
      const before = await calls(page, '/api/v1/agent/runs')
      await page.evaluate(({ pending, value, method }) => { window.__recovery.block = ''; sessionStorage.setItem(pending, value); window.__recovery.block = method }, { pending, value, method })
      await nav(page, hash)
      await page.evaluate(({ method, pending }) => { window.__recovery.block = method; window.dispatchEvent(new Event(pending)) }, { method, pending })
      await page.getByRole('alert').filter({ hasText: message }).waitFor()
      await page.evaluate(() => new Promise((resolve) => setTimeout(resolve, 50)))
      assert.equal(await calls(page, '/api/v1/agent/runs'), before)
      await page.evaluate(() => { window.__recovery.block = '' })
      assert.equal(await page.evaluate((pending) => sessionStorage.getItem(pending), pending), value)
      if (hash === 'market') assert.notEqual(await page.getByRole('searchbox', { name: '搜索股票' }).inputValue(), '999999.SH')
      if (hash === 'reports') assert.notEqual(await page.getByPlaceholder('搜索标题、分析师或机构').inputValue(), '不应自动搜索')
      await page.evaluate((pending) => sessionStorage.removeItem(pending), pending)
      record(`pending ${method} 失败不消费 ${hash}`, { retained: true, noAutoSend: true })
    }
  }
  await close(session)
}

async function successes() {
  for (const [hash, action, destination, pending] of [
    ['chain', 'member', 'market', 'market:pending'],
    ['chain', 'question', 'chat', 'chat:pending'],
    ['chain', 'dialog-market', 'market', 'market:pending'],
    ['reports', 'report', 'chat', 'chat:pending'],
    ['market', 'stock', 'chat', 'chat:pending'],
    ['chat', 'chat-market', 'market', 'market:pending'],
    ['chat', 'chat-reports', 'reports', 'reports:pending'],
  ]) {
    const session = await open({ hash })
    const { page } = session
    await nav(page, hash)
    if (action === 'member') await page.locator('.chain-card-head').click()
    if (['question', 'dialog-market'].includes(action)) await page.getByRole('button', { name: '追问验收公司的位置和最新观点' }).click()
    const button = {
      member: () => page.getByRole('button', { name: '在行情中查看验收公司' }),
      question: () => page.getByRole('button', { name: '前往对话预览' }),
      'dialog-market': () => page.locator('dialog[open]').getByRole('button', { name: '在行情中查看验收公司' }),
      report: () => page.getByRole('button', { name: /向智能对话追问/ }),
      stock: () => page.getByRole('button', { name: '就 验收公司 向智能对话追问' }),
      'chat-market': () => page.getByRole('button', { name: '在行情中查看 验收公司' }),
      'chat-reports': () => page.getByRole('button', { name: '在研报中心查看 验收公司' }),
    }[action]()
    await button.click()
    await page.waitForURL(`**/#${destination}`)
    const evidence = await page.evaluate(() => ({ events: window.__recovery.events, writes: window.__recovery.writes.filter((key) => key.endsWith(':pending')) }))
    assert.deepEqual(evidence, { events: [pending], writes: [pending] })
    if (destination === 'chat') {
      const dialog = page.getByRole('dialog', { name: '追问预览' })
      await dialog.waitFor()
      assert.match(await dialog.innerText(), action === 'report' ? /隔离研报[\s\S]*报告 ID 1/ : /验收公司.*600001.SH/)
      assert.equal(await calls(page, '/api/v1/agent/runs'), 0)
      await page.keyboard.press('Escape')
      await page.waitForURL(`**/#${hash}`)
      const trigger = action === 'question' ? page.getByRole('button', { name: '追问验收公司的位置和最新观点' }) : button
      await page.waitForFunction(el => document.activeElement === el, await trigger.elementHandle())
      assert.equal(await calls(page, '/api/v1/agent/runs'), 0)
    }
    record(`交接成功契约 ${action}`, { ...evidence, hash: `#${destination}` })
    await close(session)
  }
}

// Exercise the actual fetch reader, SSE parser and page components together.
async function sendStream(page, index, events, end) {
  await page.evaluate(({ index, events, end }) => {
    const stream = window.__recovery.streams[index]
    for (const { type, ...data } of events) {
      stream.enqueue(new TextEncoder().encode(`event: ${type}\ndata: ${JSON.stringify(data)}\n\n`))
    }
    if (end === 'network') stream.error(new TypeError('Failed to fetch'))
    if (end === 'eof') stream.close()
  }, { index, events, end })
}

function outputFrames(kind, label) {
  const stage = { type: 'stage', message: label + '步骤' }
  const delta = { type: 'delta', text: label + '正文' }
  if (kind === 'report') return [stage, delta, { type: 'data', data: { org_name: label + '机构' } }]
  if (kind === 'chain') return [{ ...delta, run_id: 'fixture' }]
  return [stage, { type: 'data', yaml: 'chain_id: fixture\nname: ' + label + '模板',
    report: { nodes: [{ id: 'a', name: label + '节点', total_stocks: 2, keywords: [] }] }, rounds: 2 }]
}

async function checkOutput(scope, kind, label) {
  if (kind === 'report') {
    await scope.getByText(label + '步骤', { exact: true }).waitFor()
    await scope.getByText(label + '机构', { exact: true }).waitFor()
    assert.equal(await scope.locator('.stream-out').textContent(), label + '正文')
  } else if (kind === 'chain') {
    await scope.locator('.chat-bubble.md').filter({ hasText: label + '正文' }).waitFor()
    assert.equal((await scope.locator('.chat-bubble.md').innerText()).trim(), label + '正文')
  } else {
    await scope.locator('.forge-report').filter({ hasText: label + '节点' }).waitFor()
    assert.equal(await scope.locator('#chain-theme').inputValue(), '隔离主题')
    assert.equal(await scope.locator('#chain-yaml').inputValue(), 'chain_id: fixture\nname: ' + label + '模板')
  }
}

async function streamLayout(page, retry, scenario, width) {
  await page.setViewportSize({ width, height: 900 })
  await page.waitForFunction((w) => !!document.querySelector('.mobile-bar') === (w <= 700), width)
  await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))))
  await retry.scrollIntoViewIfNeeded()
  const layout = await retry.evaluate((button) => {
    const alert = button.closest('[role="alert"]')
    const probe = document.createElement('span')
    probe.style.color = 'var(--danger)'
    alert.append(probe)
    const danger = getComputedStyle(probe).color
    probe.remove()
    const style = getComputedStyle(button)
    const rect = button.getBoundingClientRect()
    return {
      scroll: document.documentElement.scrollWidth, client: document.documentElement.clientWidth,
      height: rect.height, visible: rect.left >= 0 && rect.right <= innerWidth && button === document.elementFromPoint(rect.x + rect.width / 2, rect.y + rect.height / 2),
      fontSize: parseFloat(getComputedStyle(alert).fontSize), danger: getComputedStyle(alert).color === danger,
      reduced: matchMedia('(prefers-reduced-motion: reduce)').matches, animation: style.animationName,
      transition: style.transitionProperty, classes: button.className,
    }
  })
  assert.equal(layout.scroll, layout.client)
  assert.ok(layout.visible && layout.height >= (width <= 700 ? 44 : 36), JSON.stringify(layout))
  assert.ok(layout.danger && layout.fontSize >= 13 && layout.fontSize <= 14)
  assert.ok(layout.reduced && layout.animation === 'none' && layout.transition === 'none')
  assert.equal(layout.classes, 'btn ghost')
  results.layouts.push({ scenario, width, ...layout })
  await page.screenshot({ path: `${output}/${scenario}-${width}.png`, fullPage: true })
}

async function streaming() {
  for (const [kind, path, selector, name] of [
    ['report', '/api/reports/1/analyze/stream', '.ai-modal', '重试分析'],
    ['chain', '/api/v1/agent/stream', '.chain-ai', '重试解读'],
    ['forge', '/api/v1/chains/forge/stream', '.forge-panel', '重试锻造'],
  ]) {
    for (const [failure, message, key] of [
      ['network', '连接中断', 'Enter'], ['offline', '网络已断开', 'Space'],
      ['frame', '服务端返回错误：本次模型繁忙', 'Space'], ['eof', '连接中断', 'Enter'],
    ]) {
      const session = await open({ hash: kind === 'report' ? 'reports' : 'chain' })
      const { page } = session
      page.setDefaultTimeout(6000)
      const scope = page.locator(selector)
      await page.evaluate(() => { window.__recovery.streams = [] })
      await mode(page, path, 'stream')
      if (kind === 'report') {
        await page.locator('.report-open').click()
        await page.getByRole('button', { name: 'AI 分析', exact: true }).click()
      } else if (kind === 'chain') {
        await page.locator('.chain-grid').waitFor()
        await page.getByRole('button', { name: 'AI 解读本链' }).click()
      } else {
        await page.getByRole('button', { name: '新建链' }).click()
        await scope.locator('#chain-theme').fill('隔离主题')
        await scope.getByRole('button', { name: '生成草稿' }).click()
      }
      await page.waitForFunction(() => window.__recovery.streams.length === 1)
      await sendStream(page, 0, outputFrames(kind, '首轮'))
      await checkOutput(scope, kind, '首轮')
      if (failure === 'offline') await setOffline(page, true)
      if (failure === 'frame') await sendStream(page, 0, [{ type: 'error', message: '本次模型繁忙' }])
      else await sendStream(page, 0, [], failure === 'eof' ? 'eof' : 'network')
      const alert = scope.getByRole('alert').filter({ hasText: message })
      const retry = alert.getByRole('button', { name, exact: true })
      await retry.waitFor()
      assert.equal(await retry.innerText(), '重试')
      await checkOutput(scope, kind, '首轮')
      if (kind === 'report') assert.ok(await scope.locator('.stream-out').isVisible())
      assert.doesNotMatch(await page.locator('body').innerText(), /Failed to fetch|NetworkError|network body failure/)
      // Use the real preceding tab stop and the shared focus ring, without a pointer click.
      await retry.focus()
      await page.keyboard.press('Shift+Tab')
      assert.equal(await retry.evaluate(el => el === document.activeElement), false)
      await page.keyboard.press('Tab')
      const ring = await retry.evaluate(el => el === document.activeElement && el.matches(':focus-visible') && getComputedStyle(el).boxShadow)
      assert.match(ring, /0px 0px 0px 4px/)
      for (const width of [390, 700, 1055, 1440]) await streamLayout(page, retry, `${kind}-${failure}`, width)
      if (failure === 'offline') await setOffline(page, false)
      assert.equal(await calls(page, path), 1, 'failure or reconnect must not auto-retry')
      assert.ok(await retry.evaluate(el => el === document.activeElement))
      await page.keyboard.press(key)
      if (kind === 'forge') {
        const confirm = scope.getByRole('button', { name: '确认重新生成' })
        await confirm.waitFor()
        assert.equal(await calls(page, path), 1)
        await checkOutput(scope, kind, '首轮')
        await confirm.click()
      }
      await page.waitForFunction(() => window.__recovery.streams.length >= 2)
      assert.equal(await calls(page, path), 2)
      assert.ok(await page.evaluate(() => window.__recovery.sameRequest && window.__recovery.validRequest))
      await alert.waitFor({ state: 'hidden' })
      assert.ok(await scope.evaluate(el => el.contains(document.activeElement)), 'retry lost focus')
      let index = 1
      if (failure === 'eof') {
        // A second failure before any new output must not destroy the first draft.
        await sendStream(page, index, [{ type: 'error', message: '稍后再试' }, { type: 'done' }], 'eof')
        const again = scope.getByRole('alert').filter({ hasText: '服务端返回错误：稍后再试' })
        await again.waitFor()
        await checkOutput(scope, kind, '首轮')
        assert.equal(await calls(page, path), 2)
        await again.getByRole('button', { name }).click()
        if (kind === 'forge') await scope.getByRole('button', { name: '确认重新生成' }).click()
        await page.waitForFunction(() => window.__recovery.streams.length >= 3)
        assert.equal(await calls(page, path), 3)
        assert.ok(await page.evaluate(() => window.__recovery.sameRequest && window.__recovery.validRequest))
        index++
      }
      await sendStream(page, index, outputFrames(kind, '重试后'))
      await checkOutput(scope, kind, '重试后')
      if (failure === 'frame') {
        await sendStream(page, 0, [...outputFrames(kind, '迟到'), { type: 'error', message: '旧错误' }, { type: 'done' }], 'eof')
        await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))))
        await checkOutput(scope, kind, '重试后')
        assert.doesNotMatch(await scope.textContent(), /迟到|旧错误|本次模型繁忙/)
        assert.ok(await scope.locator('.active, .streaming').count() > 0, 'old done ended the retry')
      }
      await sendStream(page, index, [{ type: 'done' }], 'eof')
      await scope.getByRole('button', { name: { report: '查看详情', chain: '重新生成', forge: '生成草稿' }[kind], exact: true }).waitFor()
      assert.equal(await scope.getByRole('alert').count(), 0)
      await checkOutput(scope, kind, '重试后')
      if (kind === 'forge') {
        await scope.getByRole('button', { name: '核对并保存' }).click()
        await scope.getByText(/将替换共享模板/).waitFor()
        assert.ok(await scope.getByRole('button', { name: '确认替换并分析' }).isDisabled())
        assert.equal(await calls(page, '/api/v1/chains/save'), 0)
      }
      assert.equal(await calls(page, path), index + 1)
      if (kind === 'chain') assert.equal(await calls(page, '/api/v1/agent/runs/fixture/cancel'), 1)
      record(`${kind} ${failure} 保留输出并手动重试`, { message, key, ring, requests: index + 1, manualRetries: index, sameRequest: true, lateFrames: failure === 'frame' })
      await close(session)
    }
  }
}

async function backgroundAnalysis() {
  const session = await open({ hash: 'reports' })
  const { page } = session
  const path = '/api/reports/1/analyze/stream'
  await page.evaluate(() => { window.__recovery.streams = [] })
  await mode(page, path, 'stream')
  await page.locator('.report-open').click()
  await page.getByRole('button', { name: 'AI 分析', exact: true }).click()
  await page.getByRole('button', { name: '后台运行并关闭' }).click()
  await page.locator('.report-open').click()
  await page.locator('.report-detail-actions').waitFor()
  const lists = await calls(page, '/api/reports')
  const details = await calls(page, '/api/reports/1')
  await sendStream(page, 0, [...outputFrames('report', '后台'), { type: 'done' }], 'eof')
  await page.waitForFunction(({ lists, details }) => {
    const count = path => window.__recovery.calls.filter(c => c.path === path).length
    return count('/api/reports') > lists && count('/api/reports/1') > details
  }, { lists, details })
  assert.equal(await page.locator('.ai-modal').count(), 0)
  assert.equal(await calls(page, path), 1)
  record('研报后台运行并关闭后刷新列表和同篇详情，不重开分析弹窗', { requests: 1 })
  await close(session)
}

try {
  assert.ok(['127.0.0.1', 'localhost', '[::1]'].includes(base.hostname) && !base.username && !base.password)
  try {
    const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright')
    await fetch(base, { signal: AbortSignal.timeout(5000) })
    browser = await chromium.launch({ channel: 'msedge', headless: true, args: ['--disable-features=LocalNetworkAccessChecks'] })
  } catch (error) {
    exitCode = 2
    results.environment = { status: '未执行', reason: error.message }
    throw error
  }
  await transport()
  await offline()
  await authentication()
  await handoffs()
  await successes()
  await streaming()
  await backgroundAnalysis()
  assert.deepEqual(results.unmocked, [], 'Every API must be mocked')
  assert.deepEqual(results.errors, [], 'No uncaught exceptions, console errors or English network leaks')
  exitCode = 0
} catch (error) {
  results.failure = { message: error.message, stack: error.stack }
} finally {
  if (browser) {
    // Preserve failing contexts too, including Vite-intercepted window errors.
    for (const context of browser.contexts()) for (const page of context.pages()) {
      await page.screenshot({ path: `${output}/failure-${browser.contexts().indexOf(context)}.png`, fullPage: true }).catch(() => {})
      const state = await page.evaluate(() => ({ unknown: window.__recovery?.unknown || [], errors: window.__recovery?.errors || [] })).catch(() => ({ unknown: [], errors: [] }))
      results.unmocked.push(...state.unknown)
      results.errors.push(...state.errors)
    }
    await browser.close()
  }
  results.exitCode = exitCode
  results.notExecuted = ['真实后端与生产数据', '读屏软件', '物理触屏', '跨 401 回答缓存']
  await writeFile(`${output}/browser-results.json`, JSON.stringify(results, null, 2))
  console.log(JSON.stringify({ output, exitCode, checks: results.checks.length, failure: results.failure?.message }))
  process.exitCode = exitCode
}

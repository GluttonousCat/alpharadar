// From web: npm.cmd run dev -- --host 127.0.0.1, then node scripts/chat-acceptance.mjs.
// PLAYWRIGHT_MODULE selects an installed Playwright package; CHAT_TEST_URL overrides the local URL.
// Screenshots and browser-results.json go to ../output/chat-verification/ (created if missing).
// All /api requests are mocked inside an isolated browser context; no backend is contacted.
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { mkdir, writeFile } from 'node:fs/promises'
const outputDir = process.env.CHAT_OUTPUT_DIR || '../output/chat-verification'
await mkdir(outputDir, { recursive: true })
const require = createRequire(import.meta.url)
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright')
const browser = await chromium.launch({ channel: 'msedge', headless: true })
const context = await browser.newContext({ viewport: { width: 1055, height: 842 } })
const page = await context.newPage()
const errors = []
page.on('pageerror', (e) => errors.push(e.message))
page.on('console', (m) => { if (m.type() === 'error' || /unique.*key/i.test(m.text())) errors.push(m.text()) })
const results = []
const base = process.env.CHAT_TEST_URL || 'http://127.0.0.1:5173'
assert.ok(['localhost', '127.0.0.1', '[::1]'].includes(new URL(base).hostname))
await context.route('**/*', route => {
  const url = new URL(route.request().url())
  return url.origin === new URL(base).origin && !url.pathname.startsWith('/api') ? route.continue() : route.abort()
}) // fail closed if a mock is missed
await context.addInitScript(() => {
  localStorage.setItem('aiass_token', 'local-fixture')
  localStorage.setItem('aiass_user', JSON.stringify({ user_id: 'chat-fixture', username: '测试', role: 'user' }))
  const nativeFetch = window.fetch.bind(window)
  const fixture = window.__chatFixture = {
    starts: [], cancels: [], streams: {}, seq: {}, startDelay: 0, nextStatus: 200, historyWrites: 0, canvasContexts: 0,
    cancelFailure: false, cancelDelay: 60, eventsStatus: 200,
    emit(id, type, data = {}, seqOverride) {
      const seq = (this.seq[id] || 0) + 1
      this.seq[id] = seq
      this.streams[id]?.enqueue(new TextEncoder().encode(`event: ${type}\ndata: ${JSON.stringify({ ...data, seq: seqOverride ?? seq })}\n\n`))
    },
    finish(id, status = 'completed') {
      this.emit(id, 'run_finished', { status })
      this.emit(id, 'done')
      this.streams[id]?.close()
      delete this.streams[id]
    },
  }
  const getContext = HTMLCanvasElement.prototype.getContext
  HTMLCanvasElement.prototype.getContext = function (...args) { fixture.canvasContexts++; return getContext.apply(this, args) }
  const store = Storage.prototype.setItem
  Storage.prototype.setItem = function (key, value) {
    if (key.startsWith('radar:chats:')) fixture.historyWrites++
    return store.call(this, key, value)
  }
  window.fetch = async (input, options = {}) => {
    const url = new URL(input, location.href)
    if (!url.pathname.startsWith('/api')) return nativeFetch(input, options)
    const json = (value, status = 200) => new Response(JSON.stringify(value), { status, headers: { 'Content-Type': 'application/json' } })
    if (url.pathname === '/api/auth/me') return json({ user_id: 'chat-fixture', username: '测试', role: 'user' })
    if (url.pathname === '/api/reports') return json({ items: [
      { report_id: 101, title: '同名周报', org_name: '甲机构', publish_date: '2026-12-01', content_chars: 0, analysis_status: 'none' },
      { report_id: 102, title: '同名周报', org_name: '乙机构', publish_date: '2026-12-02', content_chars: 100, analysis_status: 'done' },
    ], total: 2 })
    if (url.pathname === '/api/v1/agent/runs') {
      const id = `mock-${fixture.starts.length + 1}`
      fixture.starts.push({ ...JSON.parse(options.body), id })
      const status = fixture.nextStatus
      fixture.nextStatus = 200
      if (fixture.startDelay) await new Promise((resolve) => setTimeout(resolve, fixture.startDelay))
      return status === 200 ? json({ run_id: id }) : json({ detail: '会话正在生成，请稍后发送' }, status)
    }
    const match = /\/runs\/([^/]+)\/(events|cancel)/.exec(url.pathname)
    if (match?.[2] === 'cancel') {
      fixture.cancels.push(match[1])
      if (fixture.cancelFailure) return json({ detail: '模拟取消失败' }, 500)
      setTimeout(() => fixture.finish(match[1], 'cancelled'), fixture.cancelDelay)
      return json({ status: 'cancelled' })
    }
    if (match?.[2] === 'events') {
      if (fixture.eventsStatus !== 200) return json({ detail: '模拟订阅失败' }, fixture.eventsStatus)
      const id = match[1]
      const body = new ReadableStream({
        start(controller) {
          fixture.streams[id] = controller
          options.signal?.addEventListener('abort', () => { try { controller.close() } catch {} }, { once: true })
        },
      })
      return new Response(body, { headers: { 'Content-Type': 'text/event-stream' } })
    }
    throw new Error(`Unmocked API: ${url.pathname}`)
  }
})

const input = () => page.getByRole('textbox', { name: '输入研究问题' })
const count = () => page.evaluate(() => window.__chatFixture.starts.length)
const emit = (id, type, data) => page.evaluate(({ id, type, data }) => window.__chatFixture.emit(id, type, data), { id, type, data })
const finish = (id, status) => page.evaluate(({ id, status }) => window.__chatFixture.finish(id, status), { id, status })
async function send(text) { await input().fill(text); await input().press('Enter') }
async function streamReady(id) { await page.waitForFunction((id) => !!window.__chatFixture.streams[id], id) }
async function idle() { await page.getByRole('button', { name: '停止生成', exact: true }).waitFor({ state: 'hidden' }) }
async function newChat() { await page.getByRole('button', { name: '新对话', exact: true }).click() }
async function reset() {
  await page.goto(base)
  await page.evaluate(() => localStorage.removeItem('radar:chats:chat-fixture'))
  await page.reload()
  await input().waitFor()
}

const rowsFixture = (length, line = false) => ({
  columns: ['ts_code', 'stock_name', line ? 'trade_date' : 'end_date', 'revenue', 'description'],
  data: Array.from({ length }, (_, i) => ({
    ts_code: '000001.SZ', stock_name: '测试公司',
    [line ? 'trade_date' : 'end_date']: line ? `2025-01-${String(i + 1).padStart(2, '0')}` : `${1980 + i}-12-31`,
    revenue: i === 0 ? 0 : i * 12345,
    description: '完整数据与宽列仅在表格内部滚动'.repeat(8),
  })), rows: length,
})

async function stablePresentation() {
  await reset()
  // Exercise a genuinely delayed line-chart import, including its loading frame.
  await context.route('**/*ResultLineChart*', async (route) => {
    const response = await route.fetch()
    await new Promise((resolve) => setTimeout(resolve, 800))
    await route.fulfill({ response })
  })
  await context.grantPermissions(['clipboard-read', 'clipboard-write'])
  await send('固定时序验收：先数据，后解读，最后图表')
  await streamReady('mock-1')
  await emit('mock-1', 'data', rowsFixture(18, true))
  await page.locator('.chat-data-region tbody tr').last().waitFor()
  assert.equal(await page.locator('.chat-data-region tbody tr').count(), 18)
  assert.equal(await page.locator('.chat-charts-region,.chat-view-toggle').count(), 0)
  assert.equal(await page.locator('.chat-typing').evaluate((el) => el.getBoundingClientRect().height), 24)
  await page.evaluate(() => {
    window.__firstTable = document.querySelector('.chat-data-region .chat-table')
    window.__firstTable.scrollTop = 200
    window.__firstTitle = document.querySelector('.chat-table-caption').textContent
  })
  await emit('mock-1', 'data', rowsFixture(48))
  await page.waitForFunction(() => document.querySelectorAll('.chat-data-region .chat-table').length === 2)
  assert.equal(await page.locator('.chat-data-region tbody tr').count(), 66)
  const retained = await page.evaluate(() => ({
    same: window.__firstTable === document.querySelector('.chat-data-region .chat-table'),
    title: window.__firstTitle === document.querySelector('.chat-table-caption').textContent,
    scroll: window.__firstTable.scrollTop,
  }))
  assert.deepEqual(retained, { same: true, title: true, scroll: 200 })
  await page.locator('.chat-data-region .chat-table').nth(1).evaluate((el) => { el.scrollTop = 200 })
  await page.evaluate(() => {
    window.__tables = [...document.querySelectorAll('.chat-data-region .chat-table')]
    window.__tableSamples = []
    window.__layoutSample = () => {
      const scroller = document.querySelector('.chat-window')
      const origin = scroller.getBoundingClientRect().top + scroller.clientTop - scroller.scrollTop
      return {
        y: window.__tables.map((el) => el.getBoundingClientRect().top - origin),
        innerScroll: window.__tables.map((el) => el.scrollTop),
        charts: document.querySelectorAll('.chat-chart-block').length,
        canvases: document.querySelectorAll('.chat-workspace canvas').length,
        contexts: window.__chatFixture.canvasContexts,
        order: [...document.querySelectorAll('.chat-data-region .chat-table')].every((el, i) => el === window.__tables[i]),
      }
    }
    window.__tableSampler = setInterval(() => window.__tableSamples.push(window.__layoutSample()), 120)
  })
  for (let i = 0; i < 36; i++) {
    await emit('mock-1', 'delta', { text: `解读第 ${i + 1} 段：结合原始数据查证收入变化，保留完整口径。\n\n` })
    await page.waitForTimeout(130)
  }
  const live = await page.evaluate(() => {
    clearInterval(window.__tableSampler)
    return window.__tableSamples
  })
  assert.ok(live.length >= 36)
  const tableStats = [0, 1].map((table) => {
    const diffs = live.slice(1).map((s, i) => Math.abs(s.y[table] - live[i].y[table]))
    return { samples: live.length, over24: diffs.filter((d) => d > 24).length, maxDiff: Math.max(0, ...diffs) }
  })
  for (const stat of tableStats) { assert.equal(stat.over24, 0); assert.ok(stat.maxDiff <= 1) }
  assert.ok(live.every((s) => s.charts === 0 && s.canvases === 0 && s.contexts === 0 && s.order && s.innerScroll.every((v) => v === 200)))
  const pinnedGap = await page.locator('.chat-window').evaluate((el) => el.scrollHeight - el.scrollTop - el.clientHeight)
  assert.ok(pinnedGap <= 16)
  // Measure a reading anchor's viewport position, not just scrollTop.
  await page.locator('.chat-window').evaluate((el) => { el.scrollTop = 100; el.dispatchEvent(new Event('scroll')) })
  const anchorBefore = await page.locator('.chat-data-region').evaluate((el) => el.getBoundingClientRect().top)
  await page.evaluate(() => {
    window.__terminalCommits = []
    window.__terminalObserver = new MutationObserver(() => {
      if (document.querySelector('.chat-msg.assistant')?.dataset.presentationState !== 'settled') return
      window.__terminalCommits.push({
        blocks: document.querySelectorAll('.chat-chart-block').length,
        summaries: document.querySelectorAll('.chat-charts-region .chart-summary').length,
      })
    })
    window.__terminalObserver.observe(document.querySelector('.chat-body'), { childList: true, subtree: true, attributes: true })
  })
  await emit('mock-1', 'run_finished', { status: 'completed' })
  await page.waitForFunction(() => document.querySelector('.chat-msg.assistant')?.dataset.presentationState === 'settled')
  const terminal = await page.evaluate(async () => {
    const structure = () => [...document.querySelectorAll('.chat-chart-block')].map((el) => ({
      y: el.getBoundingClientRect().top, height: el.getBoundingClientRect().height,
      frameHeight: el.querySelector('.chat-chart-frame').getBoundingClientRect().height,
    }))
    const first = structure()
    await new Promise(requestAnimationFrame)
    await new Promise(requestAnimationFrame)
    window.__chartNodes = [...document.querySelectorAll('.chat-chart-block')]
    window.__terminalSamples = []
    window.__terminalSampler = setInterval(() => window.__terminalSamples.push(structure()), 120)
    return { first, twoFrames: structure(), commits: window.__terminalCommits }
  })
  assert.equal(terminal.first.length, 2)
  assert.deepEqual(terminal.first, terminal.twoFrames)
  assert.ok(terminal.first.every((s) => s.frameHeight === 320))
  assert.deepEqual(terminal.commits[0], { blocks: 2, summaries: 2 })
  await emit('mock-1', 'done')
  await page.evaluate(() => window.__chatFixture.streams['mock-1'].close())
  await idle()
  await page.waitForTimeout(2400)
  const post = await page.evaluate(() => {
    clearInterval(window.__terminalSampler)
    window.__terminalObserver.disconnect()
    return {
      samples: window.__terminalSamples,
      same: [...document.querySelectorAll('.chat-chart-block')].every((el, i) => el === window.__chartNodes[i]),
      canvas: document.querySelectorAll('.chat-workspace canvas').length,
      loaded: !document.querySelector('.chat-chart-frame .loading'),
    }
  })
  assert.ok(post.samples.length >= 16)
  assert.ok(post.same && post.loaded && post.canvas > 0)
  const terminalDiff = Math.max(0, ...post.samples.flatMap((s) => s.map((v, i) => Math.abs(v.y - terminal.first[i].y))))
  assert.ok(terminalDiff <= 1, JSON.stringify({ terminalDiff, first: terminal.first, last: post.samples.at(-1) }))
  const anchorAfter = await page.locator('.chat-data-region').evaluate((el) => el.getBoundingClientRect().top)
  assert.ok(Math.abs(anchorAfter - anchorBefore) <= 1)
  const sticky = await page.locator('.chat-data-region .chat-table').first().evaluate((el) =>
    Math.abs(el.querySelector('th').getBoundingClientRect().top - el.getBoundingClientRect().top - el.clientTop))
  assert.ok(sticky <= 1)
  results.push({ check: '固定时序零位移、终态一次追加与异步图表、上翻锚点、sticky', tables: tableStats,
    postSamples: post.samples.length, terminalDiff, terminalCommits: terminal.commits, pinnedGap,
    anchorDiff: Math.abs(anchorAfter - anchorBefore), sticky, canvasAfter: post.canvas })

  // Copy complete data, including rows/columns beyond the chart's own projection.
  await page.locator('.chat-table-block').first().getByRole('button', { name: '复制', exact: true }).click()
  const copied = await page.evaluate(() => navigator.clipboard.readText())
  assert.equal(copied.trim().split('\n').length, 19)
  assert.ok(copied.includes('000001.SZ') && copied.includes('description'))
  assert.match(await page.locator('.chat-table-block tbody tr').first().innerText(), /\b0\b/)
  const focus = await page.evaluate(async () => {
    const table = document.querySelector('.chat-data-region .chat-table')
    const copy = table.previousElementSibling.querySelector('button')
    copy.focus({ preventScroll: true })
    return { copy: document.activeElement === copy, tableName: table.getAttribute('aria-labelledby'), titleId: table.previousElementSibling.querySelector('[id]').id }
  })
  assert.ok(focus.copy && focus.tableName === focus.titleId)
  await page.keyboard.press('Tab')
  assert.equal(await page.locator('.chat-table').first().evaluate((el) => el === document.activeElement), true)
  assert.equal(await page.locator('.chat-table').first().evaluate((el) => getComputedStyle(el).outlineWidth), '2px')
  await page.keyboard.press('Tab')
  assert.equal(await page.evaluate(() => document.activeElement.textContent), '展开长文本')
  assert.equal(await page.evaluate(() => getComputedStyle(document.activeElement).outlineWidth), '2px')
  await page.keyboard.press('Tab')
  assert.match(await page.evaluate(() => document.activeElement.textContent), /在行情中查看/)
  await page.locator('.chat-chart-block button').first().focus()
  await page.keyboard.press('Tab')
  assert.equal(await page.evaluate(() => document.activeElement.textContent), '表格')
  results.push({ check: '完整数据复制、零值、滚动区标题与 Tab 焦点、链接、终态切换键盘可达', passed: true })
  const styling = await page.locator('.chat-data-region .chat-table').first().evaluate((el) => ({
    alignment: [...el.querySelectorAll('thead th')].map((th) => getComputedStyle(th).textAlign),
    scopes: [...el.querySelectorAll('thead th')].map((th) => th.scope),
    numeric: getComputedStyle(el.querySelector('td.numeric')).fontVariantNumeric,
    stripes: [...el.querySelectorAll('tbody tr')].slice(0, 2).map((tr) => getComputedStyle(tr).backgroundColor),
  }))
  assert.deepEqual(styling.alignment, ['left', 'left', 'left', 'right', 'left'])
  assert.ok(styling.scopes.every((scope) => scope === 'col'))
  assert.equal(styling.numeric, 'tabular-nums')
  assert.notEqual(styling.stripes[0], styling.stripes[1])
  results.push({ check: 'F18 现有令牌斑马纹、按内容对齐、tabular-nums 与表头语义', ...styling })

  const widths = []
  for (const width of [1440, 1055, 700, 390, 320]) {
    await page.setViewportSize({ width, height: 842 })
    const metrics = await page.evaluate(() => ({
      page: document.documentElement.scrollWidth, client: document.documentElement.clientWidth,
      table: document.querySelector('.chat-table').scrollWidth > document.querySelector('.chat-table').clientWidth,
      frame: document.querySelectorAll('.chat-chart-frame')[1].scrollWidth, frameClient: document.querySelectorAll('.chat-chart-frame')[1].clientWidth,
      regions: [...document.querySelectorAll('.chat-data-region,.chat-interpretation,.chat-charts-region')].map((el) => el.getBoundingClientRect().width),
      touchHeights: [...document.querySelectorAll('.chat-result-head button,.chat-result-links button,.chat-table-tools button,.chat-expand-text')].map((el) => el.getBoundingClientRect().height),
    }))
    assert.ok(metrics.page <= metrics.client + 1)
    if (width <= 390) assert.ok(metrics.table)
    if (width <= 700) {
      if (metrics.frameClient < 584) assert.ok(metrics.frame > metrics.frameClient)
      assert.ok(metrics.touchHeights.every((h) => h >= 44), JSON.stringify({ width, metrics }))
    }
    widths.push({ width, ...metrics })
    if (width === 1055 || width === 390) {
      await page.locator('.chat-window').evaluate((el) => { el.scrollTop = 0 })
      await page.screenshot({ path: `${outputDir}/stable-data-${width}.png` })
      await page.locator('.chat-chart-block').first().scrollIntoViewIfNeeded()
      await page.screenshot({ path: `${outputDir}/stable-charts-${width}.png` })
    }
  }
  results.push({ check: '1440/1055/700/390/320 宽度矩阵', widths })
  await page.setViewportSize({ width: 1055, height: 842 })
  await context.unroute('**/*ResultLineChart*')
}

async function presentationEdges() {
  await reset()
  await send('纯文字边界')
  await streamReady('mock-1')
  await emit('mock-1', 'delta', { text: '纯文字回答' })
  await finish('mock-1')
  await idle()
  assert.equal(await page.locator('.chat-data-region,.chat-charts-region').count(), 0)

  // One non-chartable result always remains complete, copyable and unfolded.
  await newChat()
  await send('不可图示数据')
  await streamReady('mock-2')
  const plain = { columns: ['comment', 'identifier'], data: [{ comment: null, identifier: 'record' }], rows: 1 }
  await emit('mock-2', 'data', plain)
  await page.locator('.chat-data-region .chat-table').waitFor()
  assert.equal(await page.locator('.chat-table-caption').innerText(), '数据表 1')
  await page.locator('.process-toggle').click()
  await page.locator('.chat-table-block button').first().click()
  assert.match(await page.evaluate(() => navigator.clipboard.readText()), /—/)
  await finish('mock-2')
  await idle()
  assert.equal(await page.locator('.chat-chart-frame,.chat-charts-region').count(), 0)
  assert.equal(await page.locator('.chat-data-region tbody tr').count(), 1)

  // Late frames are an explicit event window, separate from stable delta sampling.
  await newChat()
  await send('晚到帧边界')
  await streamReady('mock-3')
  await emit('mock-3', 'data', rowsFixture(18, true))
  await emit('mock-3', 'delta', { text: '原始解读。' })
  await emit('mock-3', 'run_finished', { status: 'completed' })
  await page.locator('.chat-chart-block').waitFor()
  await page.evaluate(() => { window.__lateChart = document.querySelector('.chat-chart-block'); window.__lateTable = document.querySelector('.chat-data-region .chat-table') })
  const before = await page.locator('.chat-interpretation').evaluate((el) => {
    return el.getBoundingClientRect().top
  })
  await emit('mock-3', 'data', plain)
  await emit('mock-3', 'delta', { text: '终态后的追加解读。' })
  await page.waitForFunction(() => document.querySelectorAll('.chat-data-region .chat-table').length === 2)
  await page.waitForFunction(() => document.querySelector('.chat-interpretation')?.textContent.includes('终态后的追加解读'))
  const late = await page.evaluate(() => {
    const el = document.querySelector('.chat-interpretation')
    return {
      y: el.getBoundingClientRect().top,
      chartRetained: window.__lateChart === document.querySelector('.chat-chart-block'),
      tableRetained: window.__lateTable === document.querySelector('.chat-data-region .chat-table'),
      text: el.textContent,
    }
  })
  assert.ok(late.chartRetained && late.tableRetained)
  assert.match(late.text, /终态后的追加解读/)
  assert.ok(Math.abs(late.y - before) <= 1, JSON.stringify({ before, late }))
  await finish('mock-3')
  await idle()
  assert.equal(await page.locator('.chat-chart-block').count(), 1)
  results.push({ check: '纯文字无空区、不可图示完整复制、晚到帧保留与节点不重挂载', lateFrameEventWindow: { interpretationShift: late.y - before, ...late } })

  for (const mode of ['stop', 'error', 'cancelFailure', '404', 'reconnectExhausted']) {
    await newChat()
    await send(`终态边界 ${mode}`)
    const id = `mock-${await count()}`
    await streamReady(id)
    await emit(id, 'data', rowsFixture(18, true))
    await emit(id, 'delta', { text: `保留部分解读 ${mode}` })
    await send('失败或停止后不得自动续发')
    await page.waitForFunction(() => document.querySelector('.chat-interpretation')?.textContent.includes('保留部分解读'))
    if (mode === 'stop' || mode === 'cancelFailure') {
      if (mode === 'cancelFailure') await page.evaluate(() => { window.__chatFixture.cancelFailure = true })
      else await page.evaluate(() => { window.__chatFixture.cancelDelay = 400 })
      await page.getByRole('button', { name: '停止生成', exact: true }).click()
      if (mode === 'stop') {
        assert.equal(await page.locator('.chat-msg.assistant').getAttribute('data-presentation-state'), 'live')
        assert.equal(await page.locator('.chat-charts-region').count(), 0)
      }
    } else if (mode === 'error') {
      await emit(id, 'error', { message: '模拟回答错误' })
      await page.waitForFunction(() => document.querySelector('.chat-error')?.textContent.includes('模拟回答错误'))
      assert.equal(await page.locator('.chat-charts-region').count(), 0)
      assert.equal(await page.locator('.chat-msg.assistant').getAttribute('data-presentation-state'), 'live')
      await finish(id, 'failed')
    } else {
      if (mode === '404') await page.evaluate(() => { window.__chatFixture.eventsStatus = 404 })
      await page.evaluate((id) => { window.__chatFixture.streams[id].close(); delete window.__chatFixture.streams[id] }, id)
      await page.waitForFunction(() => document.querySelector('.queue-note[data-current=true]')?.textContent.includes('已暂停'))
      assert.equal(await page.locator('.chat-charts-region').count(), 0)
      if (mode === 'reconnectExhausted') {
        // Advance the deadline only; real retry timers and React scheduling are intact.
        await page.evaluate(() => { window.__nativeNow = Date.now; Date.now = () => window.__nativeNow() + 61000 })
        await streamReady(id)
        await page.evaluate((id) => { window.__chatFixture.streams[id].close(); delete window.__chatFixture.streams[id] }, id)
      }
    }
    await idle()
    assert.equal(await page.locator('.chat-msg.assistant').getAttribute('data-presentation-state'), 'settled')
    assert.equal(await page.locator('.chat-data-region tbody tr').count(), 18)
    assert.equal(await page.locator('.chat-chart-block').count(), 1)
    assert.match(await page.locator('.chat-interpretation').innerText(), /保留部分解读/)
    const starts = await count()
    await page.waitForTimeout(200)
    assert.equal(await count(), starts)
    await page.evaluate(() => {
      window.__chatFixture.cancelFailure = false
      window.__chatFixture.cancelDelay = 60
      window.__chatFixture.eventsStatus = 200
      if (window.__nativeNow) { Date.now = window.__nativeNow; delete window.__nativeNow }
    })
    results.push({ check: `展示终态 ${mode}：保留内容、一次图表、零自动续发`, passed: true })
  }

  await newChat()
  await send('上翻时自动追问继承阅读位置')
  const queuedId = `mock-${await count()}`
  await streamReady(queuedId)
  await emit(queuedId, 'data', rowsFixture(18, true))
  await emit(queuedId, 'delta', { text: '足够长的解读保持阅读位置。\n\n'.repeat(40) })
  await page.waitForFunction(() => document.querySelector('.chat-interpretation')?.textContent.includes('足够长的解读'))
  await page.locator('.chat-window').evaluate((el) => { el.scrollTop = 0; el.dispatchEvent(new Event('scroll')) })
  const queuedAnchor = await page.locator('.chat-data-region').evaluate((el) => el.getBoundingClientRect().top)
  await send('只续发一次且不跳到底部')
  await finish(queuedId)
  const nextId = `mock-${Number(queuedId.split('-')[1]) + 1}`
  await streamReady(nextId)
  const afterQueue = await page.locator('.chat-data-region').evaluate((el) => el.getBoundingClientRect().top)
  assert.ok(Math.abs(afterQueue - queuedAnchor) <= 1, JSON.stringify({ queuedAnchor, afterQueue }))
  await emit(nextId, 'delta', { text: '后续回答也不打断阅读。' })
  await finish(nextId)
  await idle()
  assert.ok(Math.abs(await page.locator('.chat-data-region').evaluate((el) => el.getBoundingClientRect().top) - queuedAnchor) <= 1)
  assert.equal(await page.evaluate(() => window.__chatFixture.starts.filter((s) => s.text === '只续发一次且不跳到底部').length), 1)
  results.push({ check: '上翻时终态追加和自动追问继承阅读锚点，恰好续发一次', passed: true })
}
async function lateDataMatrix() {
  const samples = []
  for (const reduced of [false, true]) {
    await reset()
    await page.emulateMedia({ reducedMotion: reduced ? 'reduce' : 'no-preference' })
    await send('流式期间晚到数据锚定')
    await streamReady('mock-1')
    await emit('mock-1', 'delta', { text: '正在阅读的解读段落。\n\n'.repeat(32) })
    await page.locator('.chat-interpretation').waitFor()
    await page.waitForTimeout(100)
    const before = await page.locator('.chat-interpretation').evaluate((el) => el.getBoundingClientRect().top)
    await emit('mock-1', 'data', rowsFixture(18, true))
    await page.locator('.chat-table-block').waitFor()
    const after = await page.locator('.chat-interpretation').evaluate((el) => el.getBoundingClientRect().top)
    assert.ok(Math.abs(after - before) <= 1, JSON.stringify({ before, after, reduced }))
    await page.getByRole('button', { name: '↓ 回到最新' }).waitFor()
    const compensated = await page.locator('.chat-window').evaluate((el) => ({ top: el.scrollTop, gap: el.scrollHeight - el.scrollTop - el.clientHeight }))
    await emit('mock-1', 'delta', { text: '补偿后继续追加，不重新粘底。\n\n' })
    await page.waitForTimeout(100)
    assert.equal(await page.locator('.chat-window').evaluate((el) => el.scrollTop), compensated.top)
    await page.getByRole('button', { name: '↓ 回到最新' }).waitFor()
    // A real keyboard scroll clears the compensation guard and can resume following.
    await page.locator('.chat-window').focus()
    await page.keyboard.press('End')
    await page.waitForTimeout(200)
    await emit('mock-1', 'delta', { text: '用户滚到底部后恢复粘底。\n\n' })
    await page.waitForTimeout(100)
    const resumedGap = await page.locator('.chat-window').evaluate((el) => el.scrollHeight - el.scrollTop - el.clientHeight)
    assert.ok(resumedGap <= 16)
    const style = await page.locator('.chat-window').evaluate((el) => ({ anchor: getComputedStyle(el).overflowAnchor, behavior: getComputedStyle(el).scrollBehavior }))
    assert.deepEqual(style, { anchor: 'none', behavior: 'auto' })
    samples.push({ reduced, viewportShift: Math.abs(after - before), compensated, resumedGap, style })
    await finish('mock-1')
    await idle()
  }
  await page.emulateMedia({ reducedMotion: 'no-preference' })
  results.push({ check: '流式晚到表视口锚定、近底程序滚动保护、真实键盘滚动恢复、reduced-motion', samples })

  const negatives = []
  for (const mode of ['beforeText', 'noInterpretation', 'belowViewport', 'hiddenPage', 'emptyData', 'duplicateAndUnknown', 'background']) {
    await reset()
    if (mode === 'belowViewport') {
      await send('更早的长回答')
      await streamReady('mock-1')
      await emit('mock-1', 'delta', { text: '更早内容。\n\n'.repeat(70) })
      await finish('mock-1')
      await idle()
    }
    await send(`不补偿 ${mode}`)
    const id = `mock-${await count()}`
    await streamReady(id)
    if (!['beforeText', 'noInterpretation'].includes(mode)) {
      await emit(id, 'delta', { text: '已有解读。\n\n'.repeat(32) })
      await page.locator('.chat-interpretation').last().waitFor()
      await page.waitForTimeout(100)
    }
    if (mode === 'noInterpretation') {
      await emit(id, 'delta', { text: '此前确已收到首字' })
      await page.locator('.chat-interpretation').waitFor()
      await emit(id, 'delta', { text: '', replace: true })
      await emit(id, 'run_finished', { status: 'completed' })
      await page.locator('.chat-typing').waitFor({ state: 'hidden' })
      await page.locator('.chat-interpretation').waitFor({ state: 'hidden' })
    }
    if (mode === 'belowViewport') {
      await page.locator('.chat-window').evaluate((el) => { el.scrollTop = 0; el.dispatchEvent(new Event('scroll')) })
      const top = await page.locator('.chat-msg.assistant').last().evaluate((el) => el.getBoundingClientRect().top)
      assert.ok(top > await page.locator('.chat-window').evaluate((el) => el.getBoundingClientRect().bottom))
    }
    if (mode === 'hiddenPage') await page.evaluate(() => Object.defineProperty(document, 'visibilityState', { configurable: true, value: 'hidden' }))
    if (mode === 'background') { await newChat(); await input().fill('当前会话独立草稿') }
    const before = await page.locator('.chat-window').evaluate((el) => el.scrollTop)
    const n = await page.locator('.chat-data-region .chat-table').count()
    if (mode === 'duplicateAndUnknown') {
      await page.evaluate((id) => {
        const f = window.__chatFixture
        const duplicate = f.seq[id]
        f.emit(id, 'data', { columns: ['v'], data: [{ v: 1 }] }, duplicate)
        f.emit(id, 'delta', { text: '重复帧禁止写入' }, duplicate)
        f.emit(id, 'future_event', { data: [1] })
      }, id)
    } else await emit(id, 'data', mode === 'emptyData' ? { columns: ['v'], data: [] } : rowsFixture(18, true))
    await page.waitForTimeout(150)
    const after = await page.locator('.chat-window').evaluate((el) => ({ top: el.scrollTop, gap: el.scrollHeight - el.scrollTop - el.clientHeight }))
    const jump = await page.locator('.chat-jump').count()
    if (['belowViewport', 'emptyData', 'duplicateAndUnknown', 'background'].includes(mode)) assert.equal(after.top, before, mode)
    if (['beforeText', 'noInterpretation', 'hiddenPage'].includes(mode)) { assert.ok(after.gap <= 16); assert.equal(jump, 0) }
    if (['duplicateAndUnknown', 'emptyData'].includes(mode)) assert.equal(await page.locator('.chat-data-region .chat-table').count(), n)
    assert.doesNotMatch(await page.locator('.chat-transcript').innerText(), /重复帧禁止写入/)
    if (mode === 'background') assert.equal(await input().inputValue(), '当前会话独立草稿')
    if (mode === 'hiddenPage') await page.evaluate(() => { delete document.visibilityState })
    negatives.push({ mode, before, after, jump })
    await finish(id)
    if (mode !== 'background') await idle()
  }
  results.push({ check: '不补偿矩阵、重复 seq 与未知事件不应用（hiddenPage 使用 visibilityState 模拟）', negatives })

  await reset()
  await send('终态后继续消费直到 EOF')
  await streamReady('mock-1')
  await emit('mock-1', 'data', rowsFixture(18, true))
  await emit('mock-1', 'delta', { text: '首段解读。' })
  await send('晚到错误不得续发')
  await emit('mock-1', 'run_finished', { status: 'completed' })
  await page.locator('.chat-chart-block').waitFor()
  await page.evaluate(() => { window.__retainedChart = document.querySelector('.chat-chart-block'); window.__retainedTable = document.querySelector('.chat-table') })
  await page.waitForTimeout(100)
  assert.equal(await count(), 1)
  assert.equal(await page.getByRole('button', { name: '停止生成', exact: true }).count(), 1)
  await emit('mock-1', 'stage', { message: '调用 query_financials({})…', batch: 9 })
  await emit('mock-1', 'tool_call', { tool: 'query_financials', batch: 9, ok: false, rows: 7 })
  await emit('mock-1', 'delta', { text: '替换后的解读。', replace: true })
  await emit('mock-1', 'error', { message: '终态后的错误' })
  await page.locator('.chat-error').waitFor()
  await finish('mock-1')
  await idle()
  const terminal = await page.evaluate(() => ({
    chartSame: window.__retainedChart === document.querySelector('.chat-chart-block'),
    tableSame: window.__retainedTable === document.querySelector('.chat-table'),
    state: document.querySelector('.chat-msg.assistant').dataset.presentationState,
    text: document.querySelector('.chat-interpretation').textContent,
    error: document.querySelector('.chat-error').textContent,
    queue: document.querySelector('.queue-note[data-current=true]').textContent,
  }))
  assert.ok(terminal.chartSame && terminal.tableSame)
  assert.equal(terminal.state, 'settled')
  assert.equal(terminal.text, '替换后的解读。')
  assert.match(terminal.error, /终态后的错误/)
  assert.match(terminal.queue, /已暂停/)
  assert.equal(await count(), 1)
  // Exercise the exact shared run updater with a newer answer present; this shape
  // cannot be created by the normal composer while its earlier follow is open.
  const ownership = await page.evaluate(async () => {
    const { applyToRunMessage } = await import('/src/chat/runState.js')
    const { applyEvent } = await import('/src/chat/runEvents.js')
    const newer = { runId: 'newer', text: '保留新回答' }
    let messages = [{ runId: 'older', text: '旧回答', presentationState: 'settled' }, newer]
    const run = {}
    for (const ev of [{ type: 'data', columns: ['v'], data: [{ v: 1 }] }, { type: 'delta', text: '晚到' }, { type: 'error', message: '错误' }]) {
      applyEvent(ev, (fn) => { messages = applyToRunMessage(messages, 'older', fn) }, run)
    }
    return { newerSame: messages[1] === newer, oldText: messages[0].text, oldTables: messages[0].tables.length }
  })
  assert.deepEqual(ownership, { newerSame: true, oldText: '旧回答晚到', oldTables: 1 })
  results.push({ check: '终态后 stage/tool/error/replace 保持节点与 settled、EOF 前不续发、旧 run 归属纯函数', terminal, ownership })
}

async function longTextPresentation() {
  await reset()
  await context.grantPermissions(['clipboard-read', 'clipboard-write'])
  await send('长文本与口径')
  await streamReady('mock-1')
  const tb = rowsFixture(48)
  tb.rows = 100
  await emit('mock-1', 'data', tb)
  await emit('mock-1', 'delta', { text: '长文本原值完整保留。' })
  await finish('mock-1')
  await idle()
  const block = page.locator('.chat-table-block').first()
  assert.equal(await block.locator('.chat-scope').innerText(), '口径：接口返回的完整数据，48 行 × 5 列，按原顺序，接口共 100 行，此处显示前 48 行。')
  const widths = []
  for (const width of [1055, 700, 390]) {
    await page.setViewportSize({ width, height: 842 })
    await page.evaluate(() => {
      window.__longTable = document.querySelector('.chat-data-region .chat-table')
      window.__longSpan = window.__longTable.querySelector('.chat-long-text')
      window.__longTable.scrollTop = 150
      window.__longTable.scrollLeft = 80
    })
    const collapsed = await block.locator('.chat-table').evaluate((el) => ({
      top: el.scrollTop, left: el.scrollLeft,
      clipped: window.__longSpan.scrollWidth > window.__longSpan.clientWidth,
      max: getComputedStyle(window.__longSpan).maxWidth,
      nowrap: getComputedStyle(window.__longSpan).whiteSpace,
      ellipsis: getComputedStyle(window.__longSpan).textOverflow,
      title: window.__longSpan.parentElement.title === window.__longSpan.textContent,
      cellTabIndex: window.__longSpan.parentElement.hasAttribute('tabindex'),
    }))
    assert.ok(collapsed.clipped && collapsed.title && !collapsed.cellTabIndex)
    assert.equal(collapsed.max, width <= 700 ? '220px' : '320px')
    assert.equal(collapsed.nowrap, 'nowrap')
    assert.equal(collapsed.ellipsis, 'ellipsis')
    // From the focusable table, Tab reaches expand then the market link.
    await block.locator('.chat-table').focus()
    await page.keyboard.press('Tab')
    assert.equal(await page.evaluate(() => document.activeElement.textContent), '展开长文本')
    const outline = await page.evaluate(() => getComputedStyle(document.activeElement).outlineWidth)
    assert.equal(outline, '2px')
    await page.keyboard.press('Enter')
    assert.equal(await block.locator('.chat-expand-text').getAttribute('aria-expanded'), 'true')
    const expanded = await block.locator('.chat-table').evaluate((el) => ({
      same: el === window.__longTable && el.querySelector('.chat-long-text') === window.__longSpan,
      top: el.scrollTop, left: el.scrollLeft, maxTop: el.scrollHeight - el.clientHeight, maxLeft: el.scrollWidth - el.clientWidth,
      max: getComputedStyle(window.__longSpan).maxWidth, wrap: getComputedStyle(window.__longSpan).whiteSpace,
      overflow: getComputedStyle(window.__longSpan).overflow,
    }))
    assert.ok(expanded.same)
    assert.equal(expanded.top, Math.min(collapsed.top, expanded.maxTop))
    assert.equal(expanded.left, Math.min(collapsed.left, expanded.maxLeft))
    assert.equal(expanded.max, width <= 700 ? '260px' : '420px')
    assert.equal(expanded.wrap, 'normal')
    assert.equal(expanded.overflow, 'visible')
    await block.getByRole('button', { name: '复制', exact: true }).click()
    const clipboard = await page.evaluate(() => navigator.clipboard.readText())
    assert.ok(clipboard.includes(tb.data[0].description))
    assert.equal(clipboard.trim().split('\n').length, 49)
    // Force an offset beyond the collapsed range, then distinguish legitimate
    // browser clamping from resetting either axis to zero.
    const closingFrom = await block.locator('.chat-table').evaluate((el) => {
      el.scrollTop = el.scrollHeight - el.clientHeight - 20
      el.scrollLeft = el.scrollWidth - el.clientWidth
      return { top: el.scrollTop, left: el.scrollLeft }
    })
    await block.locator('.chat-expand-text').focus()
    await page.keyboard.press('Space')
    assert.equal(await block.locator('.chat-expand-text').getAttribute('aria-expanded'), 'false')
    const closed = await block.locator('.chat-table').evaluate((el) => ({
      same: el === window.__longTable && el.querySelector('.chat-long-text') === window.__longSpan,
      top: el.scrollTop, left: el.scrollLeft, maxTop: el.scrollHeight - el.clientHeight, maxLeft: el.scrollWidth - el.clientWidth,
    }))
    assert.ok(closed.same)
    assert.equal(closed.top, Math.min(closingFrom.top, closed.maxTop))
    assert.equal(closed.left, Math.min(closingFrom.left, closed.maxLeft))
    assert.ok(closed.top > 0)
    await page.keyboard.press('Tab')
    assert.match(await page.evaluate(() => document.activeElement.textContent), /在行情中查看/)
    const layout = await page.evaluate(() => ({
      page: document.documentElement.scrollWidth, client: document.documentElement.clientWidth,
      buttons: [...document.querySelectorAll('.chat-expand-text')].map((el) => el.getBoundingClientRect().height),
    }))
    assert.ok(layout.page <= layout.client + 1)
    if (width <= 700) assert.ok(layout.buttons.every((h) => h >= 44))
    widths.push({ width, collapsed, expanded, closingFrom, closed, outline, copyComplete: true, copiedLines: 49, layout })
    await page.screenshot({ path: `${outputDir}/long-text-${width}.png` })
  }
  // A long bar name is present in the chart projection too. Controls appear only
  // in table mode and remain after Copy, without remounting on expansion.
  await page.setViewportSize({ width: 1055, height: 842 })
  await newChat()
  await send('图表长名称')
  await streamReady('mock-2')
  await emit('mock-2', 'data', { columns: ['name', 'value'], data: [{ name: '图表长名称'.repeat(10), value: 3 }, { name: '另一图表长名称'.repeat(10), value: 2 }] })
  await finish('mock-2')
  await idle()
  const chart = page.locator('.chat-chart-block')
  assert.equal(await chart.locator('.chat-expand-text').count(), 0)
  await chart.getByRole('button', { name: '表格', exact: true }).click()
  assert.equal(await chart.locator('.chat-expand-text').count(), 1)
  assert.equal(await chart.locator('.chat-table-tools > button').last().innerText(), '展开长文本')
  await chart.locator('.chat-table').evaluate((el) => { window.__chartLongTable = el; window.__chartLongSpan = el.querySelector('.chat-long-text') })
  await chart.locator('.chat-expand-text').click()
  assert.equal(await chart.locator('.chat-table').evaluate((el) => el === window.__chartLongTable && el.querySelector('.chat-long-text') === window.__chartLongSpan), true)
  await chart.getByRole('button', { name: '复制', exact: true }).click()
  assert.ok((await page.evaluate(() => navigator.clipboard.readText())).includes('图表长名称'.repeat(10)))
  const scopes = await chart.evaluate((el) => ({
    text: el.querySelector('.chat-scope').textContent,
    position: el.querySelector('.chat-chart-frame').nextElementSibling.className === 'chat-scope' && el.querySelector('.chat-scope').nextElementSibling.className === 'chart-summary',
  }))
  assert.ok(scopes.position)
  assert.equal(scopes.text, '口径：仅含图中展示的 2 行，按数值降序。')
  results.push({ check: '长文本截断/展开/收起节点与表内滚动、完整复制、1055/700/390 无横溢与44px、键盘与图表口径', widths, scopes, chartTableRetained: true, chartCopyComplete: true })
}

async function earlierRunAnchor() {
  // Expose the existing workspace only in the isolated served module. This lets
  // the fixture insert newer history while an older subscription remains open;
  // there is no production hook or application code change for this test.
  const modulePattern = /\/src\/chat\/useChatWorkspace\.js(?:\?.*)?$/
  await context.route(modulePattern, async (route) => {
    const response = await route.fetch()
    const source = await response.text()
    const marker = /return \{\s+chat,/
    assert.ok(marker.test(source), 'workspace fixture hook marker')
    await route.fulfill({ response, body: source.replace(marker, 'window.__workspaceFixture = { chatId: chat.id, updateChat }; return { chat,') })
  })
  await reset()
  await send('旧运行仍被订阅')
  await streamReady('mock-1')
  await emit('mock-1', 'data', rowsFixture(18, true))
  await emit('mock-1', 'delta', { text: '旧回答中正在阅读的段落。\n\n'.repeat(20) })
  await emit('mock-1', 'run_finished', { status: 'completed' })
  await page.locator('.chat-chart-block').waitFor()
  await page.evaluate(() => {
    const w = window.__workspaceFixture
    w.updateChat(w.chatId, 'messages', (messages) => [...messages,
      { role: 'user', text: '较新的历史问题' },
      { role: 'assistant', runId: 'newer-history-run', text: '较新的回答必须保持原样。', presentationState: 'settled' },
    ])
  })
  await page.locator('.chat-msg.assistant').nth(1).waitFor()
  await page.evaluate(() => {
    window.__olderInterpretation = document.querySelector('.chat-interpretation')
    window.__olderChart = document.querySelector('.chat-chart-block')
    window.__newerMessage = document.querySelectorAll('.chat-msg.assistant')[1]
    const scroller = document.querySelector('.chat-window')
    const top = window.__olderInterpretation.getBoundingClientRect().top
    scroller.scrollTop += top - scroller.getBoundingClientRect().top - 80
    scroller.dispatchEvent(new Event('scroll'))
  })
  const before = await page.locator('.chat-interpretation').first().evaluate((el) => el.getBoundingClientRect().top)
  await emit('mock-1', 'data', { columns: ['comment'], data: [{ comment: '旧运行晚到数据' }] })
  await emit('mock-1', 'delta', { text: '旧运行晚到文本。' })
  await page.waitForFunction(() => document.querySelectorAll('.chat-table-block').length === 2)
  const measured = await page.evaluate(() => ({
    top: window.__olderInterpretation.getBoundingClientRect().top,
    chartSame: window.__olderChart === document.querySelector('.chat-chart-block'),
    newerSame: window.__newerMessage === document.querySelectorAll('.chat-msg.assistant')[1],
    newerText: window.__newerMessage.querySelector('.chat-interpretation').textContent,
    oldText: window.__olderInterpretation.textContent,
    states: [...document.querySelectorAll('.chat-msg.assistant')].map((el) => el.dataset.presentationState),
  }))
  assert.ok(Math.abs(measured.top - before) <= 1, JSON.stringify({ before, measured }))
  assert.ok(measured.chartSame && measured.newerSame)
  assert.equal(measured.newerText, '较新的回答必须保持原样。')
  assert.match(measured.oldText, /旧运行晚到文本/)
  assert.deepEqual(measured.states, ['settled', 'settled'])
  await page.evaluate(() => { window.__chatFixture.cancelFailure = true })
  await page.getByRole('button', { name: '停止生成', exact: true }).click()
  await idle()
  const cancelTarget = {
    older: await page.locator('.chat-msg.assistant').first().locator('.chat-notice').innerText(),
    newerNotices: await page.locator('.chat-msg.assistant').nth(1).locator('.chat-notice').count(),
  }
  assert.match(cancelTarget.older, /服务端可能仍在生成/)
  assert.equal(cancelTarget.newerNotices, 0)
  results.push({ check: '非最后一条消息按 runId 锚定与终态后帧归属（隔离 workspace 注入较新历史）', viewportShift: Math.abs(measured.top - before), ...measured, cancelTarget })
  await context.unroute(modulePattern)
}

async function followupPreview() {
  await reset()
  await page.setViewportSize({ width: 390, height: 844 })
  await input().fill('原会话草稿')
  const dialog = page.getByRole('dialog', { name: '追问预览' })
  const ask = page.getByRole('button', { name: /向智能对话追问/ })
  async function report(index) {
    await page.evaluate(() => { location.hash = 'reports' })
    await ask.nth(index).click()
    await dialog.waitFor()
    assert.equal(new URL(page.url()).hash, '#chat')
    assert.equal(await dialog.getByLabel('发送方式').inputValue(), 'draft')
    assert.equal(await dialog.evaluate(el => el.scrollWidth <= el.clientWidth && el.getBoundingClientRect().bottom <= innerHeight), true)
  }
  await report(0)
  assert.match(await dialog.innerText(), /报告 ID 101.*2026-12-01.*甲机构/)
  assert.match(await dialog.innerText(), /正文未就绪.*分析未就绪/)
  await page.screenshot({ path: `${outputDir}/preview-390.png` })
  await dialog.getByLabel('目标会话').selectOption('new')
  await page.keyboard.press('Escape')
  await page.waitForFunction(() => document.activeElement?.getAttribute('aria-label')?.includes('向智能对话追问'))
  assert.equal(await page.locator('.history-item').count(), 1)
  assert.equal(await count(), 0)
  await report(0)
  await dialog.getByRole('textbox').fill('完全改写')
  await dialog.getByRole('button', { name: '放入草稿' }).press('Enter')
  assert.match(await input().inputValue(), /原会话草稿\n\n.*report_id=101.*\n完全改写/)
  assert.equal(await count(), 0)
  await report(1)
  assert.match(await dialog.innerText(), /报告 ID 102.*2026-12-02.*乙机构/)
  await dialog.getByRole('textbox').fill('完全改写')
  await dialog.getByLabel('目标会话').selectOption('new')
  await dialog.getByLabel('发送方式').selectOption('send')
  assert.equal(await count(), 0)
  await dialog.getByRole('button', { name: '确认发送' }).click()
  await streamReady('mock-1')
  assert.equal(await page.locator('.history-item').count(), 2)
  const first = await page.evaluate(() => window.__chatFixture.starts[0])
  assert.match(first.text, /report_id=102.*乙机构】\n完全改写/)
  assert.equal(await input().inputValue(), '')
  await report(0)
  await page.keyboard.press('Escape')
  await page.waitForURL('**/#reports')
  assert.equal(await page.evaluate(() => window.__chatFixture.cancels.length), 0)
  await report(0)
  await dialog.getByLabel('发送方式').selectOption('send')
  await dialog.getByRole('button', { name: '确认排队' }).click()
  assert.equal(await count(), 1)
  await report(1)
  await dialog.getByLabel('发送方式').selectOption('send')
  await dialog.getByLabel('已有队列').selectOption('keep')
  await dialog.getByRole('button', { name: '保留原有' }).click()
  await page.waitForURL('**/#reports')
  await page.evaluate(() => { location.hash = 'chat' })
  await input().waitFor()
  assert.equal(await page.locator('.queue-note').count(), 1)
  assert.match(await page.locator('.queue-note').innerText(), /report_id=101/)
  await send('另一个问题')
  await dialog.getByLabel('已有队列').selectOption('append')
  await dialog.getByRole('button', { name: '确认排队' }).click()
  await page.locator('.queue-note').last().getByRole('button', { name: '取消' }).click()
  assert.equal(await page.locator('.queue-note').count(), 1)
  await finish('mock-1')
  await streamReady('mock-2')
  const second = await page.evaluate(() => window.__chatFixture.starts[1])
  assert.equal(second.session_id, first.session_id)
  assert.match(second.text, /report_id=101/)
  await finish('mock-2')
  await idle()
  assert.equal(await count(), 2)
  await page.evaluate(() => {
    sessionStorage.setItem('chat:pending', '旧版问题')
    window.dispatchEvent(new Event('chat:pending'))
  })
  await dialog.waitFor()
  assert.equal(await dialog.getByRole('textbox').inputValue(), '旧版问题')
  await dialog.getByRole('button', { name: '取消' }).click()
  assert.equal(await count(), 2)
  assert.equal(await page.locator('.queue-note').count(), 0)
  assert.equal(await input().inputValue(), '')
  results.push({ check: '旧字符串预览、取消不入队且不改变草稿', passed: true })
  results.push({ check: 'F06/R02 同名原件、390px、Esc 焦点与零发送、草稿合并、新会话、逐项取消及续发', passed: true })
  await page.setViewportSize({ width: 1055, height: 842 })

  await send('第一轮')
  await streamReady('mock-3')
  await send('待替换')
  await send('替换后的第一条')
  await dialog.getByLabel('已有队列').selectOption('replace')
  await dialog.getByRole('button', { name: '确认排队' }).click()
  assert.doesNotMatch(await page.locator('.queue-note').innerText(), /待替换/)
  await send('后续保留')
  await dialog.getByLabel('已有队列').selectOption('append')
  await dialog.getByRole('button', { name: '确认排队' }).click()
  await page.evaluate(() => { window.__chatFixture.nextStatus = 409 })
  await finish('mock-3')
  await page.waitForFunction(() => document.querySelector('.queue-note')?.textContent.includes('已暂停'))
  const paused = await page.locator('.queue-note').allInnerTexts()
  assert.equal(paused.length, 2)
  assert.match(paused[0], /替换后的第一条/)
  assert.match(paused[1], /后续保留/)
  await page.locator('.queue-note').getByRole('button', { name: '发送' }).click()
  await streamReady('mock-5')
  await finish('mock-5')
  await streamReady('mock-6')
  await finish('mock-6')
  await idle()
  assert.deepEqual(await page.evaluate(() => window.__chatFixture.starts.slice(-2).map(s => s.text)), ['替换后的第一条', '后续保留'])
  results.push({ check: '显式替换、409 保留队首及余项、手动恢复后依序发送', passed: true })

  for (let i = 2; i < 20; i++) await page.locator('.chat-new').click()
  await report(0)
  await dialog.getByRole('textbox').fill('新建未完成仍可编辑')
  await dialog.getByLabel('目标会话').selectOption('new')
  await dialog.getByRole('button', { name: '放入草稿' }).click()
  await page.getByRole('dialog', { name: '新建对话' }).getByRole('button', { name: '取消' }).click()
  await dialog.getByRole('alert').waitFor()
  assert.equal(await dialog.getByRole('textbox').inputValue(), '新建未完成仍可编辑')
  assert.equal(await page.locator('.history-item').count(), 20)
  assert.equal(await count(), 6)
  await dialog.getByRole('button', { name: '取消' }).click()
  results.push({ check: '达到会话上限后取消创建保留预览，零额外请求', passed: true })
}

try {
  await followupPreview()
  await stablePresentation()
  await presentationEdges()
  await lateDataMatrix()
  await longTextPresentation()
  await earlierRunAnchor()
  await reset()
  const question = '中芯国际近五年的营业收入和归母净利润变化趋势如何？主要驱动因素是什么？'
  await send(question)
  await streamReady('mock-1')
  assert.equal(await page.locator('.process-toggle').getAttribute('aria-expanded'), 'true')
  const firstClock = await page.locator('.process-time').innerText()
  await emit('mock-1', 'stage', { message: '意图识别: query' })
  for (let i = 0; i < 6; i++) {
    await emit('mock-1', 'stage', { message: '调用 query_financials({})…', batch: i })
    await emit('mock-1', 'tool_call', { tool: 'query_financials', batch: i, ok: i !== 3, rows: 5 })
  }
  await page.waitForFunction(() => document.querySelector('.process-popover')?.textContent.includes('查询财务数据 · 5 行'))
  await page.waitForTimeout(1200)
  const writes = await page.evaluate(() => window.__chatFixture.historyWrites)
  await page.waitForTimeout(15300)
  assert.equal(await page.evaluate(() => window.__chatFixture.historyWrites), writes)
  assert.notEqual(await page.locator('.process-time').innerText(), firstClock)
  await page.getByText('正在查询多个数据源，通常需要 20–40 秒', { exact: true }).waitFor()
  await page.screenshot({ path: `${outputDir}/verification-waiting.png` })
  await page.evaluate(() => {
    window.__samples = []
    window.__sampler = setInterval(() => {
      const scroller = document.querySelector('.chat-window')
      const bubble = document.querySelector('.chat-bubble.md')
      if (!bubble || !bubble.textContent.trim()) return
      window.__samples.push({ y: bubble.getBoundingClientRect().top - scroller.getBoundingClientRect().top + scroller.scrollTop, scroll: scroller.scrollTop, gap: scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight })
    }, 120)
  })
  await emit('mock-1', 'delta', { text: '营收与利润呈现不同节奏。\n\n' })
  await page.waitForTimeout(180)
  assert.equal(await page.locator('.process-toggle').getAttribute('aria-expanded'), 'false')
  const frozenClock = await page.locator('.process-time').innerText()
  for (let i = 0; i < 36; i++) {
    await emit('mock-1', 'delta', { text: `第 ${i + 1} 年的收入与产能利用率、产品结构相关，需要结合原始数据核对。\n\n` })
    await page.waitForTimeout(130)
  }
  assert.equal(await page.locator('.process-time').innerText(), frozenClock)
  const following = await page.locator('.chat-window').evaluate((el) => el.scrollHeight - el.scrollTop - el.clientHeight <= 16)
  assert.equal(following, true)
  await page.locator('.chat-window').evaluate((el) => { el.scrollTop = 0; el.dispatchEvent(new Event('scroll')) })
  await page.getByRole('button', { name: '↓ 回到最新' }).waitFor()
  await emit('mock-1', 'delta', { text: '追加段落。\n\n' })
  await page.waitForTimeout(250)
  assert.equal(await page.locator('.chat-window').evaluate((el) => el.scrollTop), 0)
  await page.locator('.process-toggle').click()
  await page.keyboard.press('Escape')
  assert.equal(await page.locator('.process-toggle').getAttribute('aria-expanded'), 'false')
  assert.equal(await page.evaluate(() => window.__chatFixture.cancels.length), 0)
  const stats = await page.evaluate(() => {
    clearInterval(window.__sampler)
    const diffs = window.__samples.slice(1).map((s, i) => Math.abs(s.y - window.__samples[i].y))
    return { viewport: [innerWidth, innerHeight], samples: window.__samples.length, over24: diffs.filter((d) => d > 24).length, maxDiff: Math.max(0, ...diffs), initialScroll: window.__samples[0]?.scroll, maxScroll: Math.max(...window.__samples.map((s) => s.scroll)), finalScroll: window.__samples.at(-1)?.scroll }
  })
  assert.equal(stats.over24, 0)
  results.push({ check: '等待、计时、浮层、首字后布局与粘底', question, ...stats, following, scrolledUpStays: true, frozenClock })
  const table = { columns: ['stock_name', 'end_date', 'revenue'], data: [
    { stock_name: '中芯国际', end_date: '2023-12-31', revenue: 30000000000 },
    { stock_name: '中芯国际', end_date: '2024-12-31', revenue: 40000000000 },
    { stock_name: '中芯国际', end_date: '2025-12-31', revenue: 45000000000 },
  ], rows: 3 }
  await emit('mock-1', 'data', table)
  await emit('mock-1', 'data', table)
  await page.waitForFunction(() => document.querySelectorAll('.chat-data-region .chat-table').length === 2)
  assert.equal(await page.locator('.chat-data-region tbody tr').count(), 6)
  assert.equal(await page.locator('.chat-charts-region').count(), 0)
  assert.equal(await page.locator('.chat-tables-more').count(), 0)
  results.push({ check: 'F12 多表生成中全部展开、F16 业务名与失败标识', passed: true })
  await send('旧追问')
  await input().fill('再看看毛利率')
  await page.getByRole('button', { name: '发送问题', exact: true }).click()
  const conflict = page.getByRole('dialog', { name: '追问预览' })
  assert.match(await conflict.innerText(), /旧追问/)
  await conflict.getByLabel('已有队列').selectOption('append')
  await conflict.getByRole('button', { name: '确认排队' }).click()
  const rows = page.locator('.queue-note[data-current=true]')
  assert.equal(await rows.count(), 2)
  assert.match(await rows.first().innerText(), /旧追问/)
  assert.match(await rows.last().innerText(), /再看看毛利率/)
  await finish('mock-1')
  await streamReady('mock-2')
  assert.equal(await count(), 2)
  const newest = page.locator('.chat-chart-block').last()
  await newest.getByRole('button', { name: '表格', exact: true }).click()
  assert.equal(await newest.locator('tbody tr').count(), 3)
  await newest.getByRole('button', { name: '图表', exact: true }).click()
  assert.equal(await newest.locator('svg').count() > 0, true)
  results.push({ check: 'F5 settled 后图表/表格切换', passed: true })
  assert.equal(await page.evaluate(() => window.__chatFixture.starts[1].text), '旧追问')
  await emit('mock-2', 'delta', { text: '首条追问回答。' })
  await finish('mock-2')
  await streamReady('mock-3')
  assert.equal(await page.evaluate(() => window.__chatFixture.starts[2].text), '再看看毛利率')
  await emit('mock-3', 'delta', { text: '毛利率回答。' })
  await finish('mock-3')
  await idle()
  assert.equal(await count(), 3)
  results.push({ check: 'F07/R01 明确追加后按顺序逐条续发，每条只发一次', passed: true })

  await page.locator('.chat-actions').first().getByRole('button', { name: '编辑追问' }).click()
  assert.equal(await input().inputValue(), question)
  assert.equal(await input().evaluate((el) => el === document.activeElement), true)
  assert.equal(await count(), 3)
  await input().fill('保留草稿')
  await page.locator('.chat-actions').first().getByRole('button', { name: '重新生成' }).click()
  await streamReady('mock-4')
  assert.equal(await input().inputValue(), '保留草稿')
  assert.equal(await page.locator('.chat-msg.user').count(), 4)
  const starts = await page.evaluate(() => window.__chatFixture.starts)
  assert.equal(starts[0].session_id, starts[3].session_id)
  await send('取消这条追问')
  await page.locator('.queue-note[data-current=true]').getByRole('button', { name: '取消', exact: true }).click()
  await finish('mock-4')
  await idle()
  assert.equal(await count(), 4)
  results.push({ check: '编辑追问聚焦且不发送、重新生成保留历史草稿、取消零续发', passed: true })

  await newChat()
  await page.evaluate(() => { window.__chatFixture.startDelay = 500 })
  await send('启动中停止')
  await send('排队问题')
  await input().fill('新的草稿')
  await page.keyboard.press('Escape') // closes the default process overlay
  await page.keyboard.press('Escape') // records stop intent before runId arrives
  await idle()
  assert.match(await input().inputValue(), /新的草稿\n\n排队问题/)
  assert.match(await page.locator('.chat-notice').innerText(), /已停止生成/)
  assert.equal(await count(), 5)
  assert.equal(await page.evaluate(() => window.__chatFixture.cancels.includes('mock-5')), true)
  await page.evaluate(() => { window.__chatFixture.startDelay = 0 })
  for (const phase of ['等待首字停止', '流式停止']) {
    await newChat()
    await send(phase)
    const id = `mock-${await count()}`
    await streamReady(id)
    if (phase === '流式停止') { await emit(id, 'delta', { text: '部分内容' }); await page.waitForTimeout(100) }
    await send('保留追问')
    if (phase !== '流式停止') await page.keyboard.press('Escape')
    await page.keyboard.press('Escape')
    await idle()
    assert.equal(await input().inputValue(), '保留追问')
    assert.match(await page.locator('.chat-notice').innerText(), /已停止生成/)
  }
  results.push({ check: '启动、等待、流式三阶段 Esc 停止与双草稿保留', passed: true })

  await newChat()
  await send('会话 A 的问题')
  const aId = `mock-${await count()}`
  await streamReady(aId)
  await send('A 的排队追问')
  await newChat()
  await input().fill('B 的独立草稿')
  const focus = await input().evaluate((el) => el === document.activeElement)
  const scroll = await page.locator('.chat-window').evaluate((el) => el.scrollTop)
  await finish(aId)
  const aNext = `mock-${await count()}`
  await streamReady(aNext)
  assert.equal(await input().inputValue(), 'B 的独立草稿')
  assert.equal(await input().evaluate((el) => el === document.activeElement), focus)
  assert.equal(await page.locator('.chat-window').evaluate((el) => el.scrollTop), scroll)
  assert.equal(await page.locator('.chat-msg').count(), 0)
  const background = await page.evaluate(() => window.__chatFixture.starts.slice(-2))
  assert.equal(background[0].session_id, background[1].session_id)
  assert.equal(background[1].text, 'A 的排队追问')
  await finish(aNext)
  results.push({ check: '后台会话续发不污染当前会话草稿、焦点与滚动', passed: true })

  await send('409 保留')
  const conflictId = `mock-${await count()}`
  await streamReady(conflictId)
  await finish(conflictId)
  await idle()
  await page.evaluate(() => { window.__chatFixture.nextStatus = 409 })
  const before409 = await count()
  await send('冲突问题')
  await page.locator('.queue-note[data-current=true]').getByRole('button', { name: '发送', exact: true }).waitFor()
  assert.match(await page.locator('.queue-note[data-current=true]').innerText(), /冲突问题/)
  await page.waitForTimeout(300)
  assert.equal(await count(), before409 + 1)
  results.push({ check: '409 问题保留、暂停且不循环重试', passed: true })

  await newChat()
  await send('错误后暂停')
  const errorId = `mock-${await count()}`
  await streamReady(errorId)
  await send('错误保留追问')
  await emit(errorId, 'error', { message: '模拟错误' })
  await finish(errorId)
  await idle()
  assert.match(await page.locator('.queue-note[data-current=true]').innerText(), /已暂停/)
  const beforeError = await count()
  await page.waitForTimeout(200)
  assert.equal(await count(), beforeError)
  results.push({ check: 'error 后即使 completed/done 也暂停续发', passed: true })

  await newChat()
  await send('断线问题')
  const disconnectedId = `mock-${await count()}`
  await streamReady(disconnectedId)
  await send('断线保留的追问')
  await page.evaluate((id) => {
    window.__chatFixture.streams[id].close()
    delete window.__chatFixture.streams[id]
  }, disconnectedId)
  await page.waitForFunction(() => document.querySelector('.queue-note[data-current=true]')?.textContent.includes('已暂停'))
  await streamReady(disconnectedId)
  await finish(disconnectedId)
  await idle()
  assert.match(await page.locator('.queue-note[data-current=true]').innerText(), /断线保留的追问/)
  const disconnectCount = await count()
  await page.waitForTimeout(200)
  assert.equal(await count(), disconnectCount)
  results.push({ check: '断线重连成功后仍保留暂停的队列', passed: true })

  await newChat()
  await send('仅 done 不算成功')
  const doneId = `mock-${await count()}`
  await streamReady(doneId)
  await send('done 保留追问')
  await emit(doneId, 'done')
  await page.evaluate((id) => { window.__chatFixture.streams[id].close() }, doneId)
  await idle()
  assert.match(await page.locator('.queue-note[data-current=true]').innerText(), /已暂停/)
  results.push({ check: '单独 done 不续发', passed: true })

  await newChat()
  await send('重复终态只续发一次')
  const duplicateId = `mock-${await count()}`
  await streamReady(duplicateId)
  await send('唯一的续发')
  await emit(duplicateId, 'run_finished', { status: 'completed' })
  await emit(duplicateId, 'done')
  await emit(duplicateId, 'run_finished', { status: 'completed' })
  await finish(duplicateId)
  const duplicateNext = `mock-${Number(duplicateId.split('-')[1]) + 1}`
  await streamReady(duplicateNext)
  await finish(duplicateNext)
  await idle()
  const duplicates = await page.evaluate(() => window.__chatFixture.starts.filter((s) => s.text === '唯一的续发').length)
  assert.equal(duplicates, 1)
  results.push({ check: '重复 completed/done 只续发一次', passed: true })

  await newChat()
  await send('刷新恢复问题')
  const restoredId = `mock-${await count()}`
  await streamReady(restoredId)
  await emit(restoredId, 'data', table)
  await emit(restoredId, 'data', table)
  await emit(restoredId, 'delta', { text: '刷新前的部分回答' })
  await send('刷新恢复后的追问')
  await page.reload()
  await streamReady(restoredId)
  assert.match(await page.locator('.queue-note[data-current=true]').innerText(), /刷新恢复后的追问/)
  await emit(restoredId, 'data', table)
  await emit(restoredId, 'data', table)
  await page.waitForFunction(() => document.querySelectorAll('.chat-data-region .chat-table').length === 2)
  assert.equal(await page.locator('.chat-charts-region').count(), 0)
  await emit(restoredId, 'delta', { text: '重放的完整回答' })
  await finish(restoredId)
  await streamReady('mock-1')
  assert.equal(await count(), 1)
  assert.equal(await page.evaluate(() => window.__chatFixture.starts[0].text), '刷新恢复后的追问')
  await emit('mock-1', 'delta', { text: '恢复后的回答' })
  await finish('mock-1')
  await idle()
  await page.waitForTimeout(450)
  await page.reload()
  await input().waitFor()
  assert.equal(await count(), 0)
  assert.equal(await page.locator('.chat-msg.user').count(), 2)
  assert.equal(await page.locator('.queue-note[data-current=true]').count(), 0)
  assert.equal(await page.locator('.chat-data-region .chat-table').count(), 2)
  assert.equal(await page.locator('.chat-chart-block').count(), 2)
  results.push({ check: 'pending/runId 刷新重放、完成后刷新零重复续发、历史持久化', passed: true })

  await page.locator('.process-toggle').first().click()
  await page.getByRole('button', { name: '切换对话历史' }).click()
  await page.keyboard.press('Escape')
  assert.equal(await page.locator('.process-toggle').first().getAttribute('aria-expanded'), 'false')
  assert.equal(await page.getByRole('button', { name: '切换对话历史' }).getAttribute('aria-expanded'), 'true')
  await page.keyboard.press('Escape')
  assert.equal(await page.getByRole('button', { name: '切换对话历史' }).getAttribute('aria-expanded'), 'false')
  results.push({ check: 'Esc 优先关闭步骤浮层，再关闭历史面板', passed: true })

  await page.setViewportSize({ width: 390, height: 844 })
  assert.equal(await page.locator('.chat-process').last().evaluate((el) => el.getBoundingClientRect().height), 44)
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true)
  await page.screenshot({ path: `${outputDir}/verification-mobile.png` })
  results.push({ check: '390px 窄屏触控容器 44px、无横向溢出', passed: true })
  assert.deepEqual(errors, [])
  results.push({ check: '未捕获异常与 React key 警告', errors })
  await writeFile(`${outputDir}/browser-results.json`, JSON.stringify(results, null, 2) + '\n')
  process.stdout.write(JSON.stringify(results, null, 2) + '\n')
} catch (error) {
  await writeFile(`${outputDir}/failure-results.json`, JSON.stringify({ results, error: error.stack }, null, 2) + '\n')
  await page.screenshot({ path: `${outputDir}/failure.png` })
  throw error
} finally {
  await browser.close()
}

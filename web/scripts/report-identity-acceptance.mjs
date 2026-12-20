// Run after npm run build. Only the local dist files are served. All API responses are fixtures.
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { mkdir } from 'node:fs/promises'
import { preview } from 'vite'

const { chromium } = createRequire(import.meta.url)(process.env.PLAYWRIGHT_MODULE || 'playwright')
const out = '../output/report-identity-checks'
await mkdir(out, { recursive: true })
const browser = await chromium.launch({ channel: 'msedge', headless: true, args: ['--disable-background-networking'] })
const server = await preview({ configFile: false, preview: { host: '127.0.0.1', port: 0 } })
const origin = 'http://127.0.0.1:' + server.httpServer.address().port
try {
  const page = await browser.newPage({ viewport: { width: 390, height: 844 }, reducedMotion: 'reduce' })
  page.setDefaultTimeout(5000)
  const errors = [], verifications = [], searches = []
  page.on('pageerror', error => errors.push(error.message))
  const user = { user_id: 'fixture', username: '测试', role: 'user' }
  await page.addInitScript(user => {
    localStorage.setItem('aiass_token', 'fixture')
    localStorage.setItem('aiass_user', JSON.stringify(user))
  }, user)
  const first = { report_id: 7, title: '同名周报', org_name: '甲机构', publish_date: '2026-12-01',
    source: 'zsxq_file', report_type: '行业周报', page_count: 6, file_size: 123, has_file: true }
  const second = { ...first, report_id: 8, org_name: '', page_count: null, source: 'upload', file_size: 456 }
  let run = 0
  await page.route('**/*', route => {
    const url = new URL(route.request().url())
    if (url.origin !== origin) return route.abort()
    const path = url.pathname
    const json = value => route.fulfill({ json: value })
    if (!path.startsWith('/api')) return route.continue()
    if (path === '/api/auth/me') return json(user)
    if (path === '/api/reports/verify') {
      verifications.push(url.searchParams.getAll('ids'))
      if (run === 2) return route.fulfill({ status: 503, body: '{}' })
      return json({ items: [{ ...first, exists: true }, { ...second, exists: true }, { report_id: 9, exists: false }] })
    }
    if (path === '/api/reports/7') {
      return json({ ...first, page_excerpt: url.searchParams.get('citation_page') === '3' ? '第三页实际正文' : null })
    }
    if (path === '/api/reports/8') return json(second)
    if (path === '/api/reports') {
      searches.push(Object.fromEntries(url.searchParams))
      return json(url.searchParams.has('ts_code') ? { items: [], total: 0 } : { total: 2,
        items: [{ ...first, same_editions: [second] }, { ...second, same_editions: [first] }] })
    }
    if (path === '/api/v1/agent/runs') return json({ run_id: 'fixture-' + ++run })
    if (path.endsWith('/events')) {
      const text = run === 1 ? '研报 #7，PDF 第3页。重复 #7。报告编号 8。未知 [研报 #9](https://invalid.example) 与 2026。' : '保留内容，研报 #10。'
      const body = [['delta', { text }], ['run_finished', { status: 'completed' }], ['done', {}]]
        .map(([type, data], i) => 'event: ' + type + '\ndata: ' + JSON.stringify({ ...data, seq: i + 1 }) + '\n\n').join('')
      return route.fulfill({ contentType: 'text/event-stream', body })
    }
    errors.push(path)
    return route.abort()
  })
  await page.goto(origin)
  const input = page.getByRole('textbox', { name: '输入研究问题' })
  async function ask(question) { await input.fill(question); await input.press('Enter') }
  await ask('模拟引用')
  const link = page.getByRole('link', { name: /甲机构.*2026-12-01.*原件.*第 3 页.*#7/ })
  await link.waitFor()
  assert.deepEqual(verifications, [['7', '8', '9']])
  assert.equal(await page.locator('.chat-bubble a').count(), 3)
  assert.match(await page.locator('.chat-bubble.md').innerText(), /#9（待核实/)
  await page.screenshot({ path: out + '/chat.png', animations: 'disabled' })
  await link.click()
  await page.getByText('第三页实际正文').waitFor()
  await page.screenshot({ path: out + '/detail.png', animations: 'disabled' })
  await page.keyboard.press('Escape')
  await page.locator('dialog[open]').waitFor({ state: 'hidden' })
  assert.ok(await link.evaluate(el => el === document.activeElement))
  await page.getByRole('link', { name: /机构未标注.*未解析.*#8.*同名周报/ }).click()
  await page.getByText(/未定位到摘录/).waitFor()
  await page.keyboard.press('Escape')
  const failure = page.waitForResponse(r => r.url().includes('/api/reports/verify?ids=10') && r.status() === 503)
  await ask('失败时保留内容')
  await failure
  const failedAnswer = page.locator('.chat-bubble.md').last()
  await failedAnswer.getByText(/#10（待核实/).waitFor()
  assert.match(await failedAnswer.innerText(), /保留内容/)
  assert.deepEqual(verifications, [['7', '8', '9'], ['10']])
  assert.equal(await failedAnswer.locator('a').count(), 0)

  await page.goto(origin + '/#reports')
  const rows = page.locator('.report-table tbody tr')
  await rows.first().waitFor()
  assert.equal(await rows.count(), 2)
  assert.match(await rows.first().innerText(), /#7.*zsxq_file.*行业周报.*6 页.*语言未知/)
  assert.match(await rows.last().innerText(), /#8.*upload.*未解析.*语言未知/)
  assert.ok(await page.locator('.report-table').evaluate(el => el.scrollWidth <= el.clientWidth + 1 && el.getBoundingClientRect().right <= innerWidth))
  await page.screenshot({ path: out + '/reports.png', animations: 'disabled' })
  await rows.first().getByRole('button', { name: /对比疑似同版.*#7/ }).click()
  const dialog = page.getByRole('dialog')
  const content = await dialog.innerText()
  for (const value of ['#7', '#8', '2026-12-01', '123 字节', '456 字节', '未解析', '6 页']) assert.ok(content.includes(value))
  await page.screenshot({ path: out + '/compare.png', animations: 'disabled' })
  await page.keyboard.press('Escape')
  const keyword = page.getByRole('textbox', { name: /搜索标题/ })
  await keyword.fill('#7')
  const before = searches.length
  await keyword.dispatchEvent('keydown', { key: 'Enter', isComposing: true })
  await page.getByRole('textbox', { name: '证券代码' }).fill('abc')
  assert.equal(searches.length, before)
  await page.getByRole('button', { name: '搜索', exact: true }).click()
  await page.getByText(/当前筛选条件下没有结果/).waitFor()
  assert.equal(searches.at(-1).ts_code, 'ABC')
  assert.equal(searches.at(-1).keyword, '#7')
  assert.match(await page.locator('.report-summary').innerText(), /编号精确匹配 #7/)
  assert.deepEqual(errors, [])
  console.log('PASS: verified and unverified references, page, focus, failure, identity, comparison, 390px, IME and filters')
} finally {
  await browser.close()
  await server.close()
}

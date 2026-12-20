// Real-backend, read-only, cold-page baseline. See README.md before running.
import { createRequire } from 'node:module'
import { readFile, mkdir, writeFile, chmod, unlink } from 'node:fs/promises'
import { writeFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'

const outputDir = fileURLToPath(new URL('../../output/smoke/', import.meta.url))
const sessionFile = `${outputDir}/session.json`
const names = ['chat', 'reports', 'chain', 'market', 'quant', 'monitor', 'users']
const started = Date.now()
const deadline = started + 300_000
let browser
let rows = []
let run
let token = ''
let failed = false
let sessionInvalid = false
const secrets = [process.env.RADAR_TOKEN, process.env.RADAR_USER, process.env.RADAR_PASS].filter(Boolean)

// Never persist raw console messages, response bodies, headers, query strings or stacks.
function redact(value) {
  let text = String(value)
  for (const secret of secrets) {
    text = text.split(secret).join('[已隐藏]').split(encodeURIComponent(secret)).join('[已隐藏]')
  }
  return text.replace(/Bearer\s+\S+|eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+/gi, '[已隐藏]')
    .replace(/(?:token|password|密码|令牌)\s*[=:：]\s*\S+/gi, '[已隐藏]')
}
function safeUrl(value) {
  try { return redact(new URL(value).pathname) } catch { return '[无效地址]' }
}
async function invalidateSession() {
  sessionInvalid = true
  try { await unlink(sessionFile) } catch (error) { if (error.code !== 'ENOENT') throw new Error('无法删除失效的会话文件，请手动删除后重试。') }
}
function persist() {
  if (!run) return
  run.finishedAt = new Date().toISOString()
  run.durationMs = Date.now() - started
  run.failed = failed
  writeFileSync(`${outputDir}/pages.json`, JSON.stringify(rows, null, 2) + '\n')
  writeFileSync(`${outputDir}/run.json`, JSON.stringify(run, null, 2) + '\n')
}
const watchdog = setTimeout(() => {
  failed = true
  for (const row of rows) if (!row.skipped && !row.loaded) row.reason ||= '整脚本超过五分钟，未完成验收'
  try { persist() } catch { /* Do not print filesystem errors containing untrusted data. */ }
  console.error('冒烟超过五分钟，已终止；请检查状态产物。')
  process.exit(1)
}, Math.max(1, deadline - Date.now()))

async function api(base, path, options = {}) {
  const response = await fetch(`${base}${path}`, {
    ...options, redirect: 'error', signal: AbortSignal.timeout(Math.max(1, Math.min(25_000, deadline - Date.now()))),
  })
  if (response.status === 401) await invalidateSession()
  if (!response.ok) {
    const error = new Error(response.status === 403 ? '鉴权请求返回 403：账号权限不足。' : `鉴权请求失败（HTTP ${response.status}）。`)
    error.exitCode = response.status >= 500 ? 1 : 2
    throw error
  }
  return response.json()
}

// Executed in the page. Successful content or an explicit empty state is required;
// a heading, skeleton, loading message or error boundary alone is not a pass.
function stable(name) {
  const selectors = { chat: '.chat-workspace', reports: '.reports-page', chain: '.chain-page',
    market: '.trend-board', quant: '.quant-page', monitor: '.monitor', users: '.page-frame' }
  const visible = (element) => element && element.getClientRects().length > 0
  const root = [...document.querySelectorAll(selectors[name])].find(visible)
  if (!root) return false
  const has = (selector) => [...root.querySelectorAll(selector)].some(visible)
  if (has('[role="alert"], .error, .chain-error')) return false
  switch (name) {
    case 'chat': return has('textarea[aria-label="输入研究问题"]')
    case 'reports': return !has('.report-skeleton, [aria-busy="true"]') && has('.report-table, .report-message')
    case 'chain': return !has('.chain-loading') && !root.innerText.includes('加载产业链…') &&
      (has('.chain-grid') || root.innerText.includes('暂无可用的产业链模板'))
    case 'market': return !has('.trend-skeleton, [aria-busy="true"]') && has('.trend-overview, .limit-board[aria-busy="false"]')
    case 'quant': return has('.quant-workspace .quant-definition')
    case 'monitor': return has('.mon-lamps')
    case 'users': return has('.user-grid') && !has('.loading')
    default: return false
  }
}

async function main() {
  if (process.argv.slice(2).some((arg) => arg !== '--save-session')) throw new Error('参数无效；仅支持 --save-session。')
  token = process.env.RADAR_TOKEN || ''
  if (!token) {
    try { token = JSON.parse(await readFile(sessionFile, 'utf8')).token || '' }
    catch (error) { if (error.code !== 'ENOENT') throw new Error('会话文件不可读或格式无效，请删除后重新配置凭据。') }
  }
  if (typeof token !== 'string') throw new Error('会话文件格式无效。')
  if (!token && !(process.env.RADAR_USER && process.env.RADAR_PASS)) {
    throw new Error('缺少凭据：请设置 RADAR_TOKEN，或提供 output/smoke/session.json，或同时设置 RADAR_USER 与 RADAR_PASS。')
  }
  if (token) secrets.push(token)
  const url = new URL(process.env.RADAR_BASE_URL || 'http://127.0.0.1:9001')
  if (!['http:', 'https:'].includes(url.protocol) || !['localhost', '127.0.0.1', '[::1]'].includes(url.hostname) ||
      url.username || url.password || url.pathname !== '/' || url.search || url.hash) {
    throw new Error('RADAR_BASE_URL 必须是本地服务根地址，且不能包含凭据、查询参数或 hash。')
  }
  const base = url.origin
  if (!token) {
    const login = await api(base, '/api/auth/login', { method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username: process.env.RADAR_USER, password: process.env.RADAR_PASS }) })
    token = login.token
    if (typeof token !== 'string' || !token) throw new Error('登录未返回有效会话。')
    secrets.push(token)
  }
  const user = await api(base, '/api/auth/me', { headers: { Authorization: `Bearer ${token}` } })
  if (!['admin', 'user'].includes(user.role)) throw new Error('无法核实账号角色。')
  const role = user.role
  const isSuper = role === 'admin' && user.is_super_admin === true
  await mkdir(outputDir, { recursive: true })
  run = { startedAt: new Date(started).toISOString(), base, role, isSuperAdmin: isSuper,
    mode: 'real-backend-read-only-cold-pages', pageTimeoutMs: 30_000, totalTimeoutMs: 300_000 }
  rows = names.map((page) => {
    const reason = page === 'monitor' && role !== 'admin' ? '需要管理员权限（admin）' :
      page === 'users' && !isSuper ? '需要超级管理员权限（admin 且 is_super_admin=true）' : ''
    return { page, role, loaded: false, firstContentMs: null, consoleErrors: [], badRequests: [],
      emptyHint: { detected: false, sample: '' }, skipped: !!reason, ...(reason ? { reason } : {}) }
  })
  if (process.argv.includes('--save-session')) {
    // Explicit opt-in exception: session.json is the only credential-bearing output.
    await writeFile(sessionFile, JSON.stringify({ token }), { mode: 0o600 })
    try { await chmod(sessionFile, 0o600) } catch { run.sessionPermissions = '未能收紧；请检查本地 ACL' }
  }
  const require = createRequire(import.meta.url)
  const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright')
  browser = await chromium.launch({ channel: 'msedge', headless: true })
  const context = await browser.newContext({ viewport: { width: 1055, height: 842 }, serviceWorkers: 'block', acceptDownloads: false })
  await context.addInitScript(({ token, user }) => {
    localStorage.setItem('aiass_token', token)
    localStorage.setItem('aiass_user', JSON.stringify(user))
  }, { token, user })
  for (const row of rows) {
    if (row.skipped) continue
    const began = Date.now()
    const remaining = () => Math.max(1, Math.min(30_000 - (Date.now() - began), deadline - Date.now()))
    let page
    let navigatedAt
    const pending = []
    try {
      page = await context.newPage()
      const record = (requestUrl, status, reason) => row.badRequests.push({ url: safeUrl(requestUrl), status, ...(reason ? { reason } : {}) })
      await page.route('**/*', async (route) => {
        const request = route.request()
        const target = new URL(request.url())
        const method = request.method()
        // Monitor's existing POST is a read-only SSE subscription (api/monitor_api.py).
        const readStream = method === 'POST' && target.pathname === '/api/monitor/stream'
        if (target.origin !== base || (!['GET', 'HEAD'].includes(method) && !readStream) ||
            /\/(?:download|export)(?:\/|$)/i.test(target.pathname)) {
          failed = true
          record(request.url(), 0, '已拦截非只读请求、下载或跨域请求')
          await route.abort('blockedbyclient')
        } else await route.continue()
      })
      page.on('console', (message) => { if (message.type() === 'error') row.consoleErrors.push('console.error（内容不留存）') })
      page.on('pageerror', () => row.consoleErrors.push('pageerror（内容不留存）'))
      page.on('response', (response) => {
        if (response.status() >= 400) record(response.url(), response.status(),
          response.status() === 403 ? '403：鉴权或角色权限不足，需核实当前账号权限' : undefined)
        if (response.status() === 401) pending.push(invalidateSession().catch(() => {
          failed = true
          row.reason = '无法删除失效的会话文件，请手动删除后重试'
        }))
      })
      navigatedAt = Date.now()
      await page.goto(`${base}/#${row.page}`, { waitUntil: 'domcontentloaded', timeout: remaining() })
      await page.waitForFunction(stable, row.page, { timeout: remaining() })
      row.loaded = true
      row.firstContentMs = Date.now() - navigatedAt
      // Observe errors from the initial render without waiting for persistent SSE/networkidle.
      await page.waitForTimeout(Math.min(500, remaining()))
      const sample = await page.locator('body').innerText({ timeout: remaining() })
      const hint = sample.split('\n').find((line) => /暂无|暂时没有|没有匹配|没有可|尚无|还没有|无未平仓|运行回测后/.test(line))
      row.emptyHint = { detected: !!hint, sample: hint ? redact(hint.trim()).slice(0, 120) : '' }
    } catch {
      row.loaded = false
      row.firstContentMs = null
      row.reason = '导航、页面稳定标记或读取失败（单页上限 30 秒）'
    } finally {
      if (page) await page.close().catch(() => {})
      await Promise.all(pending)
    }
    failed ||= !row.loaded || row.consoleErrors.length > 0 || row.badRequests.some((r) => r.status >= 500)
    persist()
    console.log(`${row.page}：${row.loaded ? '已加载' : '未加载'}；控制台错误 ${row.consoleErrors.length}，异常请求 ${row.badRequests.length}`)
  }
  if (sessionInvalid) console.error('会话出现 401，已删除保存的会话；请重新登录。')
  persist()
  process.exitCode = failed ? 1 : 0
}

try { await main() }
catch (error) {
  failed = true
  for (const row of rows) if (!row.skipped && !row.loaded) row.reason ||= '环境或鉴权异常，未执行'
  try { persist() } catch { /* No raw error logging. */ }
  // Only our own fixed errors may be printed; Playwright/fetch errors can contain secrets.
  const safe = ['缺少凭据', '参数无效', '会话文件', 'RADAR_BASE_URL', '鉴权请求', '登录未返回', '无法核实', '无法删除']
    .some((prefix) => error.message?.startsWith(prefix))
  console.error(safe ? redact(error.message) : '冒烟运行失败：请核对本地服务、Playwright 运行时与 Edge；不输出底层错误以保护凭据。')
  process.exitCode = error.exitCode || (run ? 1 : 2)
} finally {
  try { await browser?.close() } catch { /* No raw error logging. */ }
  clearTimeout(watchdog)
}

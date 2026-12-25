import { memo, useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { platformApi } from '../platformApi'
import { setStorage, takeQuestions, returnToSource } from '../lib/storage'
import { CopyStockCode, marketJumpPlan, TrendScreenNote } from '../lib/capabilities'
import QuestionPreview from './QuestionPreview'
import ResultChart from './ResultChart'
import { buildChartSpec, COL_LABELS, fmtDateCol } from './resultData'
import { chartSummary, chartTable, formatCell, tableTsv, dataScopeText, chartScopeText, longTextColumns } from './resultTable'
import { reportsTarget, rowSubject, rowSubjectMode } from './rowSubjects'
import ResearchProgress from './ResearchProgress'
import { chatNumericColumns, visibleColumns } from '../components/tableData'
import TableCopy from '../components/TableCopy'
import { applyEvent } from './runEvents'
import {
  applyToRunMessage, canContinue, questions, appendDraft, cancelQuestion, resumeQueue, queueQuestion,
  settleQueue, restoreQueuedDraft, presentationState, updatePresentation, rebuildMessage,
} from './runState'
import Markdownish from '../components/Markdownish'
import ReportAnswer from './ReportAnswer'
import { splitStable } from '../components/markdownSplit'
import { frameBatcher } from '../lib/frameBatch'
import useChatWorkspace from './useChatWorkspace'
import NavIcon from '../components/NavIcon'
import { CHAT_LIMIT, MESSAGE_LIMIT } from './history'
import { buildTurnIndex, filterTurns } from './turnIndex'
import brandMark from '../assets/favicon.svg?no-inline'
import './chat.css'

const EXAMPLES = [
  { icon: 'market', label: '查财务', text: '中芯国际 2025 年净利润是多少？' },
  { icon: 'chain', label: '看产业链', text: 'AI 算力产业链有哪些环节？' },
  { icon: 'reports', label: '读研报', text: '近期研报如何看待中芯国际的业绩？' },
  { icon: 'quant', label: '做对比', text: '中芯国际和新易盛的毛利率有何差异？' },
]

const AnswerMarkdown = memo(Markdownish)

// Answer type badge: SSE data events carry intent; frontend shows an icon per type
const INTENT_META = {
  agent: { icon: 'chat', label: '智能对话' },
  query: { icon: 'market', label: '财务数据' },
  compare: { icon: 'quant', label: '对比分析' },
  report: { icon: 'reports', label: '研报解读' },
  chain: { icon: 'chain', label: '产业链' },
  alpha: { icon: 'quant', label: '预期差' },
}

const NAME_COLS = ['stock_name', 'name']
const DATE_COLS = ['end_date', 'ann_date']
const FOLDABLE = [...NAME_COLS, ...DATE_COLS]

// Cache descriptors by immutable data-frame object. Deltas never rebuild cells or charts.
const resultViews = new WeakMap()
function resultView(tb) {
  if (resultViews.has(tb)) return resultViews.get(tb)
  if (!tb.data?.length || !tb.columns?.length) return null
  const distinct = (c) => [...new Set(tb.data.map((r) => r[c]).filter((v) => v != null))]
  const caption = FOLDABLE.filter((c) => tb.columns.includes(c) && distinct(c).length === 1)
    .map((c) => NAME_COLS.includes(c) ? String(distinct(c)[0]) : fmtDateCol(c, distinct(c)[0]))
    .join(' · ')
  const view = { caption, chart: buildChartSpec(tb.columns, tb.data) }
  resultViews.set(tb, view)
  return view
}

const DataTable = memo(function DataTable({ columns, rows, titleId, longColumns, expanded, tableRef, rowActions }) {
  const numeric = useMemo(() => chatNumericColumns(columns, rows), [columns, rows])
  return (
    <div className="chat-table data-table-scroll data-table-long" tabIndex={0} role="region" aria-labelledby={titleId}>
      <table ref={tableRef} className="grid data-table" aria-labelledby={titleId}>
        <thead>
          <tr>
            {columns.map((c) => <th scope="col" className={numeric.has(c) ? 'numeric' : undefined} key={c}>{COL_LABELS[c] || c}</th>)}
            {rowActions && <th scope="col" className="chat-row-action-heading">操作</th>}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, j) => <tr key={j}>
            {columns.map((c) => (
              <td key={c} className={numeric.has(c) ? 'numeric' : undefined} title={longColumns?.has(c) ? formatCell(c, row[c]) : undefined}>
                <span className={longColumns?.has(c) ? `chat-long-text${expanded ? ' expanded' : ''}` : undefined}>{formatCell(c, row[c])}</span>
              </td>
            ))}
            {rowActions && <td>{rowActions(row)}</td>}
          </tr>)}
        </tbody>
      </table>
    </div>
  )
})

// Cross-page linkage: the receiving page reads the sessionStorage key and opens the stock or
// the report search. Keys and event names are shared with the market and reports pages.
function openInMarket(tsCode, onError) {
  if (!setStorage('market:pending', JSON.stringify({ ts_code: tsCode }))) { onError('无法跳转到行情页，请手动搜索该股票。'); return }
  onError('')
  window.dispatchEvent(new Event('market:pending'))
  window.location.hash = 'market'
}
function openInReports(keyword, onError, tsCode = '') {
  if (!setStorage('reports:pending', JSON.stringify({ keyword, ts_code: tsCode }))) { onError('无法跳转到研报中心，请手动搜索相关研报。'); return }
  onError('')
  window.dispatchEvent(new Event('reports:pending'))
  window.location.hash = 'reports'
}

// The data block never changes parent or key. Chart controls live in a separate,
// terminal-only block, so appending data preserves table focus and inner scroll.
const ResultBlock = memo(function ResultBlock({ tb, view, index, variant, marketPlan }) {
  const titleId = useId()
  const [mode, setMode] = useState('chart')
  const tableRef = useRef(null)
  const [handoffError, setHandoffError] = useState('')
  const [expanded, setExpanded] = useState(false)
  const table = useMemo(() => variant === 'chart' ? chartTable(tb, view.chart) : { columns: tb.columns, rows: tb.data }, [tb, view, variant])
  const summary = useMemo(() => variant === 'chart' ? chartSummary(tb, view.chart) : [], [tb, view, variant])
  const longColumns = useMemo(() => longTextColumns(table.columns, table.rows), [table])
  const scope = variant === 'chart' ? chartScopeText(tb, view.chart) : dataScopeText(tb)
  const expandButton = longColumns.size > 0 && <button type="button" className="btn ghost sm chat-expand-text" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>{expanded ? '收起长文本' : '展开长文本'}</button>
  const projectedBars = variant === 'chart' && view.chart.kind === 'bar'
  const subjectRows = useMemo(() => projectedBars ? table.rows.map((row) => row.source) : table.rows, [projectedBars, table])
  const subjectMode = useMemo(() => rowSubjectMode(subjectRows), [subjectRows])
  const subject = variant === 'data' && subjectMode === 'single' ? rowSubject(subjectRows[0]) : null
  const inline = subjectMode === 'inline' && (variant === 'data' || mode === 'table')
  const explainMarket = marketPlan.mode === 'explain'
  const locked = explainMarket && (Boolean(subject?.code) || (inline && subjectRows.some((row) => rowSubject(row)?.code)))
  const showRowCode = !table.columns.includes('ts_code')
  const rowActions = inline ? (row) => {
    const source = projectedBars ? row.source : row
    const target = rowSubject(source)
    if (!target) return null
    const { name, code } = target
    const label = [name, code].filter(Boolean).join(' ')
    return <>
      {code && showRowCode && <div className="chat-row-code">{code}</div>}
      <div className="chat-row-actions">
        {code && (explainMarket
          ? <label><span className="chat-row-action-label">{label}</span><CopyStockCode name={name} code={code} /></label>
          : <button type="button" className="btn ghost sm" aria-label={`行情 ${label}`}
            onClick={() => openInMarket(code, setHandoffError)}>行情</button>)}
        <button type="button" className="btn ghost sm" aria-label={`研报 ${label}`} onClick={() => {
          const { keyword, ts_code } = reportsTarget(tb.data, source)
          openInReports(keyword, setHandoffError, ts_code)
        }}>研报</button>
      </div>
    </>
  } : undefined
  const dataTable = <DataTable tableRef={tableRef} columns={table.columns} rows={table.rows} titleId={titleId}
    longColumns={longColumns} expanded={expanded} rowActions={rowActions} />
  const title = view.caption || `数据表 ${index + 1}`
  const copyButton = table.columns.length > 0 && table.rows.length > 0 && (
    <TableCopy label="复制" getText={() => {
      if (!tableRef.current) return tableTsv(table)
      const visible = visibleColumns(tableRef.current)
      return tableTsv({ ...table, columns: table.columns.filter((_, i) => visible[i]) })
    }} />
  )
  return (
    <div className={variant === 'chart' ? 'chat-chart-block' : 'chat-table-block'} data-result-index={index}>
      <div className="chat-result-head">
        <div className="chat-table-caption" id={titleId}>{title}</div>
        {(variant === 'data' || mode === 'table') && copyButton}
      </div>
      {variant === 'data' ? <>
        {dataTable}
        <div className="chat-scope-row"><span className="chat-scope">{scope}</span>{expandButton}</div>
      </> : <>
        <div className="chat-chart-frame" tabIndex={0} role="region" aria-labelledby={titleId}>
          {mode === 'chart' ? <ResultChart spec={view.chart} /> : dataTable}
        </div>
        <div className="chat-scope">{scope}</div>
        <div className="chart-summary">{summary.map((line) => <span key={line}>{line}</span>)}</div>
        <div className="chat-table-tools">
          <div className="seg chat-view-toggle" role="group" aria-label="切换展示方式">
            <button type="button" className={mode === 'chart' ? 'on' : ''} aria-pressed={mode === 'chart'} onClick={() => setMode('chart')}>图表</button>
            <button type="button" className={mode === 'table' ? 'on' : ''} aria-pressed={mode === 'table'} onClick={() => setMode('table')}>表格</button>
          </div>
          {mode === 'chart' && copyButton}
          {mode === 'table' && expandButton}
        </div>
      </>}
      {subject && <div className="chat-result-links" style={locked ? { overflowWrap: 'anywhere' } : undefined}>
        {subject.code && <button type="button" className="btn ghost sm"
          aria-disabled={locked || undefined}
          aria-label={locked ? `在行情中查看${subject.name || subject.code}（当前账号未开放）` : undefined}
          style={locked ? { color: 'var(--text-dim)', cursor: 'default' } : undefined}
          onClick={locked ? undefined : () => openInMarket(subject.code, setHandoffError)}>在行情中查看{subject.name ? ` ${subject.name}` : ''}</button>}
        {locked && <CopyStockCode key={subject.code} name={subject.name} code={subject.code} />}
        {subject.name && <button type="button" className="btn ghost sm" onClick={() => openInReports(subject.name, setHandoffError)}>在研报中心查看 {subject.name}</button>}
      </div>}
      {locked && <TrendScreenNote className="chat-lock-note" hint={marketPlan.hint} />}
      {handoffError && <div className="chat-error" role="alert">{handoffError}</div>}
    </div>
  )
}, (a, b) => a.tb === b.tb && a.view === b.view && a.index === b.index && a.variant === b.variant && a.marketPlan === b.marketPlan)

const ChatResults = memo(function ChatResults({ tables, data, columns, variant, marketPlan }) {
  const blocks = useMemo(() => (tables?.length ? tables : data?.length ? [{ data, columns }] : [])
    .map((tb, index) => ({ tb, index, view: resultView(tb) }))
    .filter(({ view }) => view && (variant === 'data' || view.chart)), [tables, data, columns, variant])
  if (!blocks.length) return null
  return <div className={variant === 'data' ? 'chat-data-region' : 'chat-charts-region'}>
    {blocks.map(({ tb, view, index }) => <ResultBlock key={index} tb={tb} view={view} index={index} variant={variant} marketPlan={marketPlan} />)}
  </div>
})

// Finished paragraphs of a streaming answer stay memoized; only the one being written re-parses.
function AnswerText({ text, streaming }) {
  if (!streaming) return <ReportAnswer text={text} />
  const [stable, tail] = splitStable(text)
  // An empty tail still represents the final blank Markdown line. Omitting it
  // would add 8px when streaming switches to the complete renderer.
  return <>{stable && <AnswerMarkdown text={stable} />}<AnswerMarkdown text={tail} /></>
}

// One transcript entry. While an answer streams only the last entry receives new props,
// so earlier answers, their tables and charts are not rendered again for every token.
const ChatMessage = memo(function ChatMessage({ m, index, streaming, busy, copied, retryText, onCopy, onRetry, onEdit, marketPlan }) {
  const settled = presentationState(m) === 'settled'
  return (
    <div className={`chat-msg ${m.role}`} data-presentation-state={m.role === 'assistant' ? presentationState(m) : undefined}
      data-turn-start={m.role === 'user' ? index : undefined} tabIndex={m.role === 'user' ? -1 : undefined}>
      {m.role === 'assistant' ? (
        <>
          <img className="chat-avatar" src={brandMark} alt="Alpha Radar" width="28" height="28" />
          <div className="chat-body">
            <div className="chat-intent-slot">
              {INTENT_META[m.intent] && <div className={`chat-type-badge ${m.intent}`}>
                <NavIcon name={INTENT_META[m.intent].icon} />{INTENT_META[m.intent].label}
              </div>}
            </div>
            <ResearchProgress message={m} streaming={streaming} />
            <ChatResults tables={m.tables} data={m.data} columns={m.columns} variant="data" marketPlan={marketPlan} />
            {(m.text || (streaming && !settled)) && <div className="chat-interpretation">
              {m.text ? <div className={`chat-bubble md${streaming ? ' streaming' : ''}`}><AnswerText text={m.text} streaming={streaming} /></div>
                : <div className="chat-typing" aria-label="正在生成解读"><span /><span /><span /></div>}
            </div>}
            {settled && <ChatResults tables={m.tables} data={m.data} columns={m.columns} variant="chart" marketPlan={marketPlan} />}
            {m.error && <div className="chat-error" role="alert">{m.error}<button disabled={busy} onClick={() => onRetry(retryText)}>重试</button></div>}
            {m.notice && <div className="chat-notice">{m.notice}</div>}
            {!streaming && m.text && <div className="chat-actions">
              <button onClick={() => onCopy(m.text, index)}>{copied ? '已复制' : '复制回答'}</button>
              <button disabled={busy || !retryText} onClick={() => onRetry(retryText)}>重新生成</button>
              <button disabled={!retryText} onClick={() => onEdit(retryText)}>编辑追问</button>
            </div>}
          </div>
        </>
      ) : (
        <div className="chat-bubble user">{m.text}</div>
      )}
    </div>
  )
})

const RECONNECT_WINDOW_MS = 60000 // keep reconnecting this long after the last frame arrived

// One frame of a run applied to the answer it belongs to (see harness/loop.py for the protocol).
// Frame types this page does not know are ignored, so the server can add new ones.
// Agent chat: natural language -> agent autonomous decision + tool loop (SSE streaming output, multi-turn follow-ups supported)
export default function AgentChat({ user }) {
  const marketPlan = marketJumpPlan(user)
  const workspace = useChatWorkspace()
  const { messages, draft: input } = workspace.chat
  const { setInput } = workspace
  const [copied, setCopied] = useState(null)
  const [copyError, setCopyError] = useState('')
  const [previews, setPreviews] = useState([])
  const previewId = useRef(0)
  const preview = previews[0]
  const [handoffError, setHandoffError] = useState('')
  const [queueStatus, setQueueStatus] = useState('')
  const [historyOpen, setHistoryOpen] = useState(false)
  const [directoryOpen, setDirectoryOpen] = useState(false)
  const [turnQuery, setTurnQuery] = useState('')
  const [visibleTurn, setVisibleTurn] = useState(null)
  const [returnOffset, setReturnOffset] = useState(null)
  const directoryId = useId()
  const directoryToggleRef = useRef(null)
  const turnQueryRef = useRef(null)
  // The answers being written, one per conversation: {runId, seq, close(), ...}. A run lives on
  // the server and goes on when the page closes; close() only stops following it. Keeping them
  // per conversation lets the user read or start another one while an answer is still streaming.
  const runsRef = useRef(new Map())
  const inputRef = useRef(null)
  const [running, setRunning] = useState(() => new Set())
  const markRunning = (chatId, on) => setRunning((current) => {
    if (current.has(chatId) === on) return current
    const next = new Set(current)
    if (on) next.add(chatId)
    else next.delete(chatId)
    return next
  })
  const [atBottom, setAtBottom] = useState(true)
  const scrollRef = useRef(null)
  const transcriptRef = useRef(null)
  const historyToggleRef = useRef(null)
  const historyRef = useRef(null)
  const positions = useRef(new Map())
  const stickRef = useRef(true) // follow new content while user is at bottom; don't disturb while scrolled up
  const anchorRef = useRef(null)
  const programScrollRef = useRef(null)
  // Stable handlers for ChatMessage; they always call the latest copy/send.
  const latest = useRef(null)
  const [actions] = useState(() => ({
    copy: (text, index) => latest.current.copyAnswer(text, index),
    retry: (text) => latest.current.send(text),
    edit: (text) => latest.current.editQuestion(text),
  }))
  const following = (chatId = workspace.chat.id) => runsRef.current.has(chatId)
  const busy = running.has(workspace.chat.id)
  const empty = !messages.length && !busy
  const turns = useMemo(() => buildTurnIndex(messages), [messages])
  const filteredTurns = directoryOpen ? filterTurns(turns, turnQuery) : []

  useEffect(() => () => { for (const run of runsRef.current.values()) run.close() }, [])

  // An answer still being written when the page was left or reloaded: show it again from its start.
  useEffect(() => {
    const timer = setTimeout(() => {
      for (const chat of workspace.chats) {
        const last = workspace.getChat(chat.id)?.messages.at(-1)
        if (following(chat.id) || last?.role !== 'assistant' || !last.pending) continue
        if (last.runId) follow(last.runId, chat.id, 0, true, Boolean(last.cancelRequested))
        else {
          updateLast(chat.id, (msg) => ({ ...updatePresentation(msg, 'subscription_finalized'), pending: false, error: '启动请求已中断，请重试。' }))
          workspace.transformChat(chat.id, (current) => settleQueue(current, { failed: true }))
        }
      }
    }, 0)
    return () => clearTimeout(timer)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [workspace.chat.id])
  useLayoutEffect(() => {
    const el = inputRef.current
    el.style.height = 'auto'
    // A lazy chat can mount under a hidden page while the user is elsewhere.
    // Keep its native row height until it becomes measurable again.
    const height = el.scrollHeight
    if (height) el.style.height = `${height}px`
  }, [input, empty])

  useLayoutEffect(() => {
    const el = scrollRef.current
    anchorRef.current = null
    programScrollRef.current = null
    const offset = positions.current.get(workspace.chat.id)
    el.scrollTop = offset ?? el.scrollHeight
    stickRef.current = el.scrollHeight - el.scrollTop - el.clientHeight <= 16
    setAtBottom(stickRef.current)
    setCopied(null)
    setCopyError('')
    setDirectoryOpen(false)
    setTurnQuery('')
    setReturnOffset(null)
  }, [workspace.chat.id])

  useLayoutEffect(() => {
    const el = scrollRef.current
    const follow = () => { if (stickRef.current) el.scrollTop = el.scrollHeight }
    const observer = new ResizeObserver(follow)
    observer.observe(el)
    observer.observe(transcriptRef.current)
    return () => observer.disconnect()
  }, [])

  // Follow the committed answer before browser scroll events can mistake content
  // growth for an intentional scroll away from the bottom (notably large data frames).
  useLayoutEffect(() => {
    const el = scrollRef.current
    const anchor = anchorRef.current
    anchorRef.current = null
    if (anchor && anchor.chatId === workspace.chat.id && anchor.node.isConnected && document.visibilityState !== 'hidden' && el.getClientRects().length) {
      const shift = anchor.node.getBoundingClientRect().top - anchor.top
      if (shift !== 0) {
        stickRef.current = false
        setAtBottom(false)
        el.scrollTop += shift
        programScrollRef.current = el.scrollTop
        return
      }
    }
    if (stickRef.current) el.scrollTop = el.scrollHeight
  }, [messages, workspace.chat.id])

  useEffect(() => {
    if (historyOpen) historyRef.current?.querySelector('.selected button:enabled')?.focus()
  }, [historyOpen])

  useLayoutEffect(() => {
    if (!directoryOpen) return
    turnQueryRef.current?.focus({ preventScroll: true })
    const el = scrollRef.current
    const transcript = transcriptRef.current
    function updateVisibleTurn() {
      const top = el.getBoundingClientRect().top + el.clientTop + 1
      let current = null
      for (const question of transcript.querySelectorAll('[data-turn-start]')) {
        if (current && question.getBoundingClientRect().top > top) break
        current = question
      }
      setVisibleTurn(current ? Number(current.dataset.turnStart) : null)
    }
    updateVisibleTurn()
    el.addEventListener('scroll', updateVisibleTurn, { passive: true })
    const observer = new ResizeObserver(updateVisibleTurn)
    observer.observe(el)
    observer.observe(transcript)
    return () => {
      el.removeEventListener('scroll', updateVisibleTurn)
      observer.disconnect()
    }
  }, [directoryOpen])

  useEffect(() => {
    if (!directoryOpen && !historyOpen && !busy) return
    function onEscape(e) {
      if (e.key !== 'Escape' || e.isComposing || e.keyCode === 229 || e.defaultPrevented) return
      if (scrollRef.current?.closest('[hidden]:not(.chat-window)')) return
      if (directoryOpen) {
        e.preventDefault()
        closeDirectory()
      } else if (historyOpen) closeHistory()
      else latest.current.stop()
    }
    document.addEventListener('keydown', onEscape)
    return () => document.removeEventListener('keydown', onEscape)
  }, [busy, directoryOpen, historyOpen])

  async function copyAnswer(text, index) {
    try { await navigator.clipboard.writeText(text); setCopied(index); setCopyError('') }
    catch { setCopyError('复制失败，请选中文字后手动复制') }
  }

  // Both lazy mount and cached-page events only open previews. Never send on receipt.
  useEffect(() => {
    let timer
    const take = () => {
      clearTimeout(timer)
      // Defer the destructive read until after StrictMode's effect replay.
      timer = setTimeout(() => {
        const pending = takeQuestions()
        if (!pending.ok) { setHandoffError('无法读取待发送问题，请在输入框中手动提问。'); return }
        if (pending.questions.length) {
          setHandoffError('')
          const incoming = pending.questions.map(question => ({ ...question, id: ++previewId.current }))
          setPreviews(items => [...items, ...incoming])
        }
      }, 0)
    }
    take()
    window.addEventListener('chat:pending', take)
    return () => { clearTimeout(timer); window.removeEventListener('chat:pending', take) }
  }, [])

  function closePreview(cancelled = false) {
    setPreviews(items => items.slice(1))
    if (cancelled && previews.length === 1) returnToSource(preview.origin)
  }

  async function confirmPreview({ text, mode, target, action }) {
    if (action === 'keep') { closePreview(true); return }
    const id = target === 'new' ? await workspace.create() : workspace.chat.id
    if (!id) return '未新建会话。请确认移除最早的会话，或先处理其中的运行和待发问题。'
    const chat = workspace.getChat(id)
    if (!chat) return '目标会话已不存在，请重新选择。'
    const consumeDraft = preview.fromInput && chat.draft === preview.draft
    if (mode === 'draft') {
      workspace.transformChat(id, current => appendDraft(consumeDraft ? { ...current, draft: '' } : current, text))
    } else {
      send(text, id, false, { action, consumeDraft })
    }
    closePreview()
    if (mode === 'draft') requestAnimationFrame(() => inputRef.current?.focus())
  }

  function scrollToBottom() {
    programScrollRef.current = null
    anchorRef.current = null
    stickRef.current = true
    setAtBottom(true)
    scrollRef.current.scrollTop = scrollRef.current.scrollHeight
  }

  function onScroll() {
    const el = scrollRef.current
    if (el.hidden) return
    if (programScrollRef.current === el.scrollTop) return
    programScrollRef.current = null
    const nearBottom = el.scrollHeight - el.scrollTop - el.clientHeight <= 16
    stickRef.current = nearBottom
    setAtBottom(nearBottom)
  }

  function closeDirectory(restoreFocus = true) {
    setDirectoryOpen(false)
    setTurnQuery('')
    if (restoreFocus) directoryToggleRef.current?.focus({ preventScroll: true })
  }

  function jumpToTurn(messageIndex) {
    const el = scrollRef.current
    const question = transcriptRef.current.children[messageIndex]
    if (!question?.hasAttribute('data-turn-start')) return
    setReturnOffset(el.scrollTop)
    programScrollRef.current = null
    anchorRef.current = null
    stickRef.current = false
    setAtBottom(false)
    const top = question.getBoundingClientRect().top - el.getBoundingClientRect().top - el.clientTop
    el.scrollTop = Math.floor(el.scrollTop + top)
    // A short final turn can clamp to the bottom. Its scroll event must keep follow paused.
    if (el.scrollHeight - el.scrollTop - el.clientHeight <= 16) programScrollRef.current = el.scrollTop
    closeDirectory(false)
    question.focus({ preventScroll: true })
  }

  function returnToReadingPosition() {
    const el = scrollRef.current
    programScrollRef.current = null
    anchorRef.current = null
    el.scrollTop = returnOffset
    onScroll()
    setReturnOffset(null)
    el.focus({ preventScroll: true })
  }

  function closeHistory() {
    setHistoryOpen(false)
    historyToggleRef.current?.focus({ preventScroll: true })
  }

  async function openChat(id) {
    const offsets = positions.current
    for (const key of offsets.keys()) {
      if (!workspace.chats.some((chat) => chat.id === key)) offsets.delete(key)
    }
    if (stickRef.current) offsets.delete(workspace.chat.id)
    else offsets.set(workspace.chat.id, scrollRef.current.scrollTop)
    if (id) workspace.select(id)
    else if (!(await workspace.create())) {
      const oldest = workspace.chats.at(-1)
      if (oldest.queued || oldest.messages.at(-1)?.pending) setHandoffError('最早的会话仍有运行或待发问题，请先处理后再新建。')
      return
    }
    setHandoffError('')
    if (historyOpen) closeHistory()
    if (window.matchMedia('(hover: hover) and (pointer: fine)').matches) inputRef.current?.focus({ preventScroll: true })
  }

  // Apply an update to the last answer of one conversation, wherever the user currently is.
  function updateLast(chatId, fn) {
    updateRun(chatId, undefined, fn)
  }

  function updateRun(chatId, runId, fn) {
    workspace.updateChat(chatId, 'messages', (current) => applyToRunMessage(current, runId, (message) => {
      const next = fn(message)
      const visibleTables = (m) => (m.tables?.length ? m.tables : m.data?.length ? [{ data: m.data, columns: m.columns }] : [])
        .filter((tb) => tb.data?.length && tb.columns?.length).length
      if ((next.tables !== message.tables || next.data !== message.data)
        && !anchorRef.current && chatId === latest.current.chatId && (message.firstTextAt != null || message.text)
        && visibleTables(next) > visibleTables(message) && document.visibilityState !== 'hidden') {
        const el = scrollRef.current
        const entry = transcriptRef.current?.children[current.lastIndexOf(message)]
        const node = entry?.querySelector('.chat-interpretation')
        const insertion = entry?.querySelector('.chat-data-region')
        const insertionTop = insertion ? insertion.getBoundingClientRect().bottom : node?.getBoundingClientRect().top
        if (node && el.getClientRects().length && insertionTop < el.getBoundingClientRect().bottom - el.clientTop) {
          anchorRef.current = { chatId, node, top: node.getBoundingClientRect().top }
        }
      }
      return next
    }))
  }

  function editQuestion(text) {
    if (!text) return
    workspace.updateChat(workspace.chat.id, 'draft', (draft) => draft && draft !== text ? `${draft}\n\n${text}` : text)
    inputRef.current?.focus({ preventScroll: true })
  }

  function finishQueue(chatId, run) {
    let question
    workspace.transformChat(chatId, (chat) => {
      if (canContinue(run) && chat.queued && !chat.queued.paused) question = chat.queued.text
      return settleQueue(chat, run)
    })
    if (question) latest.current.send(question, chatId, true)
  }

  async function send(text, targetId = workspace.chat.id, automatic = false, decision) {
    const chatId = targetId
    const chat = workspace.getChat(chatId)
    if (!chat) return
    const q = (text ?? chat.draft).trim()
    if (!q) return
    const waiting = following(chatId) || chat.messages.at(-1)?.pending
    if (!automatic && !decision && chat.queued && (waiting || text == null)) {
      const item = { id: ++previewId.current, local: true, text: q, fromInput: text == null, draft: chat.draft }
      setPreviews(items => [...items, item])
      return
    }
    const clearDraft = text == null || decision?.consumeDraft
    const replace = decision?.action === 'replace'
    if (waiting || (!automatic && decision && chat.queued && !replace)) {
      const run = runsRef.current.get(chatId)
      workspace.transformChat(chatId, (current) => ({
        ...queueQuestion(current, q, Boolean(run?.failed || run?.lostAt), decision?.action),
        draft: clearDraft ? '' : current.draft,
      }))
      return
    }
    if (chatId === workspace.chat.id) {
      setQueueStatus('')
      setCopied(null)
      setCopyError('')
      if (!automatic) scrollToBottom()
    }
    const startedAt = Date.now()
    workspace.transformChat(chatId, (current) => ({
      ...current, title: current.messages.length ? current.title : q.slice(0, 28),
      draft: clearDraft ? '' : current.draft, queueNote: '',
      queued: replace ? null : current.queued,
      messages: [...current.messages, { role: 'user', text: q }, { role: 'assistant', text: '', stage: '', startedAt, pending: true, presentationState: 'live' }].slice(-MESSAGE_LIMIT),
    }))
    const starting = { closed: false, stopping: false, close() { this.closed = true } }
    runsRef.current.set(chatId, starting)
    markRunning(chatId, true)
    let runId
    try {
      ({ run_id: runId } = await platformApi.agentStartRun(q, `web-${chatId}`))
    } catch (err) {
      if (runsRef.current.get(chatId) === starting) { runsRef.current.delete(chatId); markRunning(chatId, false) }
      if (!starting.closed) {
        updateLast(chatId, (msg) => ({ ...updatePresentation(msg, 'subscription_finalized'), pending: false, error: err.message, notice: starting.stopping ? '已停止生成' : msg.notice }))
        workspace.transformChat(chatId, (current) => {
          const conflict = err.status === 409 && (automatic || current.queued?.text !== q)
          const kept = conflict ? queueQuestion(current, q, true, 'retry') : current
          return settleQueue(kept, { ...starting, failed: true })
        })
      }
      return
    }
    if (starting.closed) return
    updateLast(chatId, (msg) => ({ ...msg, runId, pending: true }))
    // stop() may have been invoked while the POST was still in flight.
    await follow(runId, chatId, 0, false, starting.stopping)
  }

  // Show run `runId` from the frame after `fromSeq`; `rebuild` starts the answer over.
  // A dropped connection is retried with ?after=<last seq> for RECONNECT_WINDOW_MS.
  function follow(runId, chatId, fromSeq = 0, rebuild = false, stopping = false) {
    const run = { runId, chatId, seq: fromSeq, done: false, closed: false, stream: null, lostAt: null, attempt: 0, stopping, status: null, failed: false }
    run.close = () => {
      run.closed = true
      run.stream?.abort()
      clearTimeout(run.retryTimer)
      run.wake?.()
      pendingUpdates.flush()
    }
    runsRef.current.set(chatId, run)
    markRunning(chatId, true)

    // Stream events arrive faster than the screen refreshes; apply them once per frame.
    const pendingUpdates = frameBatcher((fns) => {
      if (run.closed) return
      updateRun(chatId, runId, (last) => fns.reduce((msg, fn) => fn(msg), last))
    })
    const push = (fn) => pendingUpdates.push(fn)
    run.updateLast = push
    if (rebuild) push((msg) => rebuildMessage(msg, runId))
    if (stopping) cancelRun(run, chatId)

    const onEvent = (ev) => {
      if (run.closed) return
      if (ev.seq) {
        if (ev.seq <= run.seq) return // already shown before a reconnect
        run.seq = ev.seq
      }
      run.lostAt = null
      run.attempt = 0
      applyEvent(ev, push, run)
    }

    return (async () => {
      try {
        for (;;) {
          run.stream = platformApi.agentRunEvents(runId, run.seq, onEvent)
          try {
            await run.stream.promise
          } catch (err) {
            if (err.status && err.status < 500) {
              run.failed = true
              if (!run.closed) push((msg) => ({ ...msg, error: err.status === 404 ? '这条回答在服务端已不存在，请重试。' : err.message }))
              break
            }
          }
          if (run.done || run.status || run.closed) break
          workspace.transformChat(chatId, (chat) => settleQueue(chat, { failed: true }))
          run.lostAt ??= Date.now()
          if (Date.now() - run.lostAt > RECONNECT_WINDOW_MS) {
            push((msg) => ({ ...msg, error: '连接中断，回答可能不完整。' }))
            break
          }
          push((msg) => ({ ...msg, stage: '连接中断，正在重连…' }))
          await new Promise((resolve) => {
            run.wake = resolve
            run.retryTimer = setTimeout(resolve, Math.min(1000 * 2 ** run.attempt++, 5000))
          })
          if (run.closed) break
        }
      } catch (err) {
        run.failed = true
        if (!run.closed) push((msg) => ({ ...msg, error: err.message || '连接中断，回答可能不完整。' }))
      } finally {
        if (!run.closed) {
          push((msg) => ({
            ...updatePresentation(msg, 'subscription_finalized'), stage: '', pending: false,
            notice: msg.cancelUnconfirmed ? msg.notice : run.stopping || run.status === 'cancelled' ? '已停止生成' : msg.notice,
            error: msg.error || (!run.stopping && run.status !== 'cancelled' && !canContinue(run) ? '回答未确认完成，请重试。' : ''),
            stages: (msg.stages || []).map((s) => !s.tool && canContinue(run) ? { ...s, done: true } : s),
          }))
          pendingUpdates.flush()
        }
        if (runsRef.current.get(chatId) === run) { runsRef.current.delete(chatId); markRunning(chatId, false) }
      }
      // Only the confirmed successful terminal state can claim the queued question.
      // This is outside finally: transport errors and teardown never start new work.
      if (!run.closed) latest.current.finishQueue(chatId, run)
    })()
  }

  // The stop button ends the run on the server; the run's own last frames then close the answer.
  function cancelRun(run, chatId) {
    platformApi.agentCancelRun(run.runId).catch(() => {
      if (run.closed) return
      run.updateLast((msg) => ({ ...msg, notice: '已停止显示（服务端可能仍在生成）', cancelUnconfirmed: true }))
      run.done = true
      run.stream?.abort()
    })
    workspace.transformChat(chatId, restoreQueuedDraft)
  }

  function stop() {
    const chatId = workspace.chat.id
    const run = runsRef.current.get(chatId)
    if (!run || run.stopping) return
    run.stopping = true
    workspace.transformChat(chatId, restoreQueuedDraft)
    updateRun(chatId, run.runId, (msg) => ({ ...msg, cancelRequested: true, stoppedAt: Date.now(), notice: run.runId ? '正在停止生成…' : '正在停止，等待请求返回后取消…' }))
    if (run.runId) cancelRun(run, chatId)
  }
  useLayoutEffect(() => { latest.current = { copyAnswer, editQuestion, send, setInput, stop, following, finishQueue, chatId: workspace.chat.id } })

  const queues = [workspace.chat, ...workspace.chats.filter(c => c.id !== workspace.chat.id)].filter(c => c.queued)
  return (
    <div className="chat-workspace">
      {historyOpen && <button type="button" className="history-backdrop" aria-label="关闭对话历史" tabIndex={-1} onClick={closeHistory} />}
      <aside ref={historyRef} id="chat-history" className={`chat-history ${historyOpen ? 'visible' : ''}`} aria-label="对话历史">
        <div className="history-heading"><span>研究对话</span><button onClick={() => openChat()} title="新建对话" aria-label="新建对话"><NavIcon name="plus" /></button></div>
        <p className="history-caption">最近对话 · 本浏览器</p>
        <div className="history-list">
          {workspace.chats.map((chat) => <div key={chat.id} className={`history-item ${chat.id === workspace.chat.id ? 'selected' : ''}`}>
            <button title={chat.title} aria-current={chat.id === workspace.chat.id ? 'true' : undefined} onClick={() => openChat(chat.id)}>
              <span className="history-title">{chat.title}</span>
              {running.has(chat.id) && <span className="history-running"><span className="spinner-dot" />生成中</span>}
            </button>
            <button className="history-delete" disabled={running.has(chat.id)} title={running.has(chat.id) ? '回答生成中，停止后才能删除' : undefined} aria-label={`删除对话 ${chat.title}`} onClick={() => workspace.remove(chat.id)}><NavIcon name="trash" /></button>
          </div>)}
        </div>
        {workspace.removed && <div role="status" className="history-undo">
          <span>已移除{workspace.removed.item.draft ? '对话和草稿' : '对话'}</span>
          <button onClick={workspace.undo}>撤销</button>
        </div>}
        <p className="history-note">本浏览器保留最近 {CHAT_LIMIT} 个对话，每个最多 {MESSAGE_LIMIT} 条消息。删除本地记录不会清除服务端上下文。</p>
      </aside>
      <div className="chat-page">
      <header className="chat-toolbar">
        <div><button ref={historyToggleRef} className="history-toggle" aria-label="切换对话历史" aria-controls="chat-history" aria-expanded={historyOpen} onClick={() => {
          if (directoryOpen) closeDirectory(false)
          setHistoryOpen(!historyOpen)
        }}><NavIcon name="history" /></button><span className="chat-product">Alpha Radar</span><span className="chat-toolbar-sub">智能对话</span></div>
        <div className="chat-toolbar-actions">
          <button type="button" className="chat-new" onClick={() => openChat()}><NavIcon name="plus" />新对话</button>
          <button type="button" className="chat-directory-toggle" ref={directoryToggleRef} disabled={turns.length < 2}
            aria-expanded={directoryOpen} aria-controls={directoryId} onClick={() => {
              if (directoryOpen) closeDirectory()
              else {
                setHistoryOpen(false)
                setDirectoryOpen(true)
              }
            }}>本轮目录</button>
        </div>
        <section className="chat-turn-panel" id={directoryId} aria-labelledby={`${directoryId}-title`} hidden={!directoryOpen}>
          <div className="chat-turn-heading">
            <h2 id={`${directoryId}-title`}>本轮目录</h2>
            <button type="button" className="chat-turn-close" onClick={() => closeDirectory()} aria-label="关闭本轮目录">关闭</button>
          </div>
          <input type="search" ref={turnQueryRef} value={turnQuery} onChange={(event) => setTurnQuery(event.target.value)}
            aria-label="按公司或关键词筛选本轮问题" placeholder="按公司或关键词筛选" />
          {directoryOpen && (filteredTurns.length ? <ol className="chat-turn-list">
            {filteredTurns.map(({ number, messageIndex, title, question }) => <li key={messageIndex}>
              <button type="button" className="chat-turn-item" aria-current={visibleTurn === messageIndex ? 'location' : undefined}
                title={question || title} onClick={() => jumpToTurn(messageIndex)}>
                <span>{number}.</span><span className="chat-turn-title">{title}</span>
              </button>
            </li>)}
          </ol> : <p className="chat-turn-empty" role="status">没有匹配的轮次</p>)}
        </section>
      </header>
      <div className={`chat-session${empty ? ' is-empty' : ''}`}>
        {empty && <div className="chat-intro">
          <img src={brandMark} alt="" width="44" height="44" />
          <h1>今天想研究什么？</h1>
        </div>}
      <div className="chat-window" ref={scrollRef} hidden={empty} onScroll={onScroll}
        onWheel={() => { programScrollRef.current = null }} onTouchStart={() => { programScrollRef.current = null }}
        onPointerDown={() => { programScrollRef.current = null }}
        onKeyDown={(e) => { if (['ArrowUp', 'ArrowDown', 'PageUp', 'PageDown', 'Home', 'End', ' '].includes(e.key)) programScrollRef.current = null }}
        role="region" aria-label="对话消息" tabIndex={0}>
        <div className="chat-transcript" ref={transcriptRef}>
        {messages.map((m, i) => <ChatMessage key={i} m={m} index={i} marketPlan={marketPlan}
          streaming={busy && i === messages.length - 1 && m.role === 'assistant'}
          busy={busy} copied={copied === i} retryText={messages[i - 1]?.text}
          onCopy={actions.copy} onRetry={actions.retry} onEdit={actions.edit} />)}
        </div>
      </div>

      <div className="chat-inputbar">
        {!empty && (!atBottom || returnOffset !== null) && <div className="chat-jumps">
          {returnOffset !== null && <button type="button" className="chat-jump" onClick={returnToReadingPosition}>回到原位置</button>}
          {!atBottom && <button type="button" className="chat-jump" onClick={() => {
            scrollToBottom()
            scrollRef.current.focus({ preventScroll: true })
          }}>↓ 回到最新</button>}
        </div>}
        {queues.length > 0 && <div role="status" aria-label="待发问题" style={{ maxHeight: '20dvh', overflow: 'auto' }}>
          {queues.map(chat => questions(chat).map((q, index) => (
            <div key={`${chat.id}-${index}`} className="composer-note queue-note" data-current={chat.id === workspace.chat.id}>
              <span style={{ whiteSpace: 'normal', overflowWrap: 'anywhere' }}>
                {chat.id === workspace.chat.id ? '当前会话' : '后台会话'} · {chat.title} · {index + 1}
                {chat.queued.paused ? ' 已暂停' : ' 已排队，回答成功后发送'}：{q}
              </span>
              {index === 0 && chat.queued.paused && !running.has(chat.id) && <button type="button" title="发送首条并恢复后续排队" onClick={() => {
                if (workspace.getChat(chat.id)?.queued !== chat.queued || following(chat.id)) return
                workspace.transformChat(chat.id, resumeQueue)
                send(q, chat.id, true)
              }}>发送</button>}
              <button type="button" onClick={() => {
                if (workspace.getChat(chat.id)?.queued !== chat.queued) return
                workspace.transformChat(chat.id, current => cancelQuestion(current, index))
                setQueueStatus(chat.id !== workspace.chat.id ? `已取消「${chat.title}」第 ${index + 1} 条追问。` : '')
              }}>取消</button>
            </div>
          )))}
        </div>}
        {queueStatus && <div className="composer-note" role="status">{queueStatus}</div>}
        {workspace.chat.queueNote && <div className="composer-note" role="status">{workspace.chat.queueNote}</div>}
        <form className="chat-input-shell" onSubmit={(e) => { e.preventDefault(); send() }}>
          <textarea
            ref={inputRef}
            aria-label="输入研究问题"
            rows={1}
            maxLength={16000}
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing && e.keyCode !== 229) {
                e.preventDefault()
                send()
              }
            }}
            placeholder={empty ? '输入股票名称、代码或研究问题…' : '继续追问…'}
          />
          <div className="composer-tools">
            <span className="composer-shortcut">{busy ? 'Esc 停止' : 'Enter 发送 · Shift + Enter 换行'}</span>
            {busy && <button type="button" className="chat-send stop" onClick={stop} aria-label="停止生成" title="停止生成"><svg viewBox="0 0 24 24" aria-hidden="true"><rect x="6" y="6" width="12" height="12" rx="2" fill="currentColor" /></svg></button>}
            <button type="submit" className="chat-send" disabled={!input.trim()} aria-label="发送问题" title="发送问题"><NavIcon name="send" /></button>
          </div>
        </form>
        {messages.length >= MESSAGE_LIMIT - 1 && !busy && <div className="composer-note">继续提问会移除本浏览器中最早的消息，仅保留最近 {MESSAGE_LIMIT} 条。</div>}
        {handoffError && <div className="chat-error" role="alert">{handoffError}</div>}
        <div className="composer-note" role="status">{copyError || workspace.storageError || (busy ? '正在生成回答…' : '')}</div>
      </div>
      {empty && <div className="chat-examples" role="group" aria-label="示例问题">
        {EXAMPLES.map((ex) => <button key={ex.label} onClick={() => send(ex.text)}>
          <span className="example-label"><NavIcon name={ex.icon} />{ex.label}</span><span>{ex.text}</span>
        </button>)}
      </div>}
      </div>
      </div>
      {preview && <QuestionPreview key={preview.id} item={preview} chat={workspace.chat} busy={busy || !!messages.at(-1)?.pending}
        onCancel={() => closePreview(true)} onConfirm={confirmPreview} />}
      {workspace.dialog}
    </div>
  )
}

// Local queue transitions are shared by send, terminal frames and refresh recovery.
export function applyToRunMessage(messages, runId, fn) {
  let index = messages.length - 1
  if (runId != null) {
    while (index >= 0 && messages[index].runId !== runId) index--
  }
  if (index < 0) return messages
  const message = fn(messages[index])
  if (message === messages[index]) return messages
  const next = messages.slice()
  next[index] = message
  return next
}

// Version 1 histories keep the original head and pause flag. Only multi-item
// queues need the optional tail. Each queue belongs to its containing chat.
export function questions(chat) {
  return chat.queued ? [chat.queued.text, ...(chat.queued.rest || [])] : []
}

function withQueue(chat, items, paused, queueNote = '') {
  const [text, ...rest] = items
  const queued = text ? { text, paused, ...(rest.length ? { rest } : {}) } : null
  return { ...chat, queued, queueNote }
}

export function queueQuestion(chat, text, paused = false, action = 'append') {
  const items = questions(chat)
  if (action === 'keep') return chat
  if (action === 'replace') return withQueue(chat, [text], paused)
  if (action === 'retry') return withQueue(chat, [text, ...items], true)
  return withQueue(chat, [...items, text], paused || Boolean(chat.queued?.paused))
}

export function cancelQuestion(chat, index) {
  const items = questions(chat)
  if (!(index in items)) return chat
  items.splice(index, 1)
  return withQueue(chat, items, chat.queued.paused, items.length
    ? `已取消第 ${index + 1} 条追问，其余 ${items.length} 条已保留。` : '已取消追问。')
}

export function resumeQueue(chat) {
  return withQueue(chat, questions(chat).slice(1), false)
}

export function appendDraft(chat, text) {
  const draft = chat.draft ? `${chat.draft}\n\n${text}` : text
  return { ...chat, draft, queueNote: '已放入草稿，尚未发送。' }
}

export function restoreQueuedDraft(chat) {
  if (!chat.queued) return chat
  const text = questions(chat).join('\n\n')
  const merge = chat.draft && chat.draft !== text
  return {
    ...chat, queued: null,
    draft: merge ? `${chat.draft}\n\n${text}` : text,
    queueNote: merge ? '已停止，原草稿和排队问题均已保留在输入框（以空行分隔）。' : '已停止，排队问题已回到输入框。',
  }
}

export function canContinue(run) {
  return run.status === 'completed' && !run.failed && !run.stopping && !run.closed
}

// Presentation is independent of queue success and transport `done`. Persist it on
// the message; only rebuilding a pending answer may reopen a settled presentation.
export function presentationState(message, event) {
  if (event === 'rebuild') return 'live'
  if (event === 'run_finished' || event === 'subscription_finalized') return 'settled'
  return message.presentationState || (message.pending === true ? 'live' : 'settled')
}

export function updatePresentation(message, event) {
  const state = presentationState(message, event)
  return message.presentationState === state ? message : { ...message, presentationState: state }
}

export function rebuildMessage(message, runId) {
  return {
    role: 'assistant', text: '', stage: '', runId, pending: true,
    presentationState: presentationState(message, 'rebuild'),
    startedAt: message.startedAt, firstTextAt: message.firstTextAt,
    stoppedAt: message.stoppedAt, cancelRequested: message.cancelRequested,
  }
}

export function settleQueue(chat, run) {
  if (run.stopping || run.status === 'cancelled') return restoreQueuedDraft(chat)
  if (!chat.queued) return chat
  if (canContinue(run) && !chat.queued.paused) return resumeQueue(chat)
  return { ...chat, queued: { ...chat.queued, paused: true }, queueNote: '追问已保留，自动发送已暂停，请手动发送。' }
}

export function progressCounts(stages = []) {
  return { ended: stages.filter((s) => s.done || s.failed).length, known: stages.length }
}

export function waitSeconds(startedAt, firstTextAt, now = Date.now()) {
  return Math.max(0, Math.floor(((firstTextAt ?? now) - startedAt) / 1000))
}

export function formatWait(seconds) {
  return `${String(Math.floor(seconds / 60)).padStart(2, '0')}:${String(seconds % 60).padStart(2, '0')}`
}

export function reportSource(report) {
  const { report_id, title, publish_date, org_name, analysis_status, extraction_status, content_chars } = report
  return { type: 'report', report_id, title, publish_date, org_name, analysis_status, extraction_status, content_chars }
}

export function sourceLabel(source) {
  if (source?.type === 'report') {
    return `研报「${source.title || '未命名'}」 · report_id=${source.report_id} · ${source.publish_date || '日期未知'} · ${source.org_name || '机构未知'}`
  }
  if (source?.type === 'stock') return `股票 · ${source.name}（${source.ts_code}）`
  if (source?.type === 'chain') {
    const company = source.name ? `${source.name}（${source.ts_code}）` : source.members
    return ['行业挖掘', source.chain, source.node, company].filter(Boolean).join(' · ')
  }
  return ''
}

export function reportNotice(source) {
  if (source?.type !== 'report') return ''
  const notices = []
  if (source.extraction_status === 'pending_ocr') notices.push('正文等待识别')
  else if (source.extraction_status === 'failed' || Number(source.content_chars) === 0) notices.push('正文未就绪')
  else if (!source.content_chars) notices.push('正文状态未知')
  if (source.analysis_status !== 'done') notices.push(source.analysis_status === 'failed' ? 'AI 分析失败' : 'AI 分析未就绪')
  return notices.length ? `${notices.join('，')}。仍可编辑和提问。` : ''
}

// Keep the identity outside the editable field until the user confirms. The
// existing Agent API accepts only text and session_id.
export function questionText({ source, text }) {
  const label = sourceLabel(source)
  return label ? `【${label}】\n${text.trim()}` : text.trim()
}

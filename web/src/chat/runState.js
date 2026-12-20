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

export function queueQuestion(chat, text, paused = false) {
  return { ...chat, queued: { text, paused }, queueNote: '' }
}

export function restoreQueuedDraft(chat) {
  if (!chat.queued) return chat
  const draft = chat.draft || ''
  const text = chat.queued.text
  return {
    ...chat, queued: null,
    draft: draft && draft !== text ? `${draft}\n\n${text}` : text,
    queueNote: draft && draft !== text ? '已停止，原草稿和排队问题均已保留在输入框（以空行分隔）。' : '已停止，排队问题已回到输入框。',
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
  if (canContinue(run) && !chat.queued.paused) return { ...chat, queued: null, queueNote: '' }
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

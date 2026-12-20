// Resolve Storage inside the guard: its getter can itself be denied.
export function getStorage(key, area = 'sessionStorage') {
  try { return { ok: true, value: globalThis[area].getItem(key) } }
  catch { return { ok: false, value: null } }
}

export function setStorage(key, value, area = 'sessionStorage') {
  try { globalThis[area].setItem(key, value); return true } catch { return false }
}

export function removeStorage(key, area = 'sessionStorage') {
  try { globalThis[area].removeItem(key); return true } catch { return false }
}

// A denied delete must never consume an action that remains in storage.
export function takePending(key) {
  const result = getStorage(key)
  if (!result.ok || result.value === null) return result
  return removeStorage(key) ? result : { ok: false, value: null }
}

// Only unsent drafts survive unmount in memory, never generated answers.
export const draftRecovery = { drafts: new Map(), persisted: false }

// Only transfer data between pages in this tab. A second click before the
// lazy chat page mounts must not replace an unread handoff.
function pendingQuestions(raw) {
  if (!raw) return []
  try {
    const data = JSON.parse(raw)
    if (data?.version === 1 && Array.isArray(data.questions)
      && data.questions.every((q) => typeof q?.text === 'string')) {
      return data.questions.map(({ source, text }) => ({ source, text, mode: 'draft', target: 'current' }))
    }
  } catch { /* Old clients wrote the question directly. */ }
  return [{ text: raw, source: { type: 'legacy' } }]
}

export function storeQuestion(source, text) {
  const current = getStorage('chat:pending')
  if (!current.ok) return false
  const questions = pendingQuestions(current.value)
  questions.push({ source, text, mode: 'draft', target: 'current' })
  return setStorage('chat:pending', JSON.stringify({ version: 1, questions }))
}

// DOM references must never be serialized. The cached source is hidden while
// the dialog is open, so return there before restoring focus on dismissal.
const origins = new Map()
export function previewQuestion(source, text, trigger = document.activeElement) {
  if (!storeQuestion(source, text)) return false
  origins.set(source.type, { hash: window.location.hash, trigger })
  window.location.hash = 'chat'
  window.dispatchEvent(new Event('chat:pending'))
  return true
}

export function takeQuestions() {
  const pending = takePending('chat:pending')
  const questions = pendingQuestions(pending.value)
  for (const question of questions.slice().reverse()) {
    const type = question.source?.type
    if (origins.has(type)) question.origin = origins.get(type)
    origins.delete(type)
  }
  return { ok: pending.ok, questions }
}

export function returnToSource(origin) {
  if (!origin?.trigger?.isConnected) return
  const { trigger, hash } = origin
  const host = trigger.closest('.page-host')
  // Hash changes and React commits are not synchronized with animation frames.
  // Wait for the cached page to become visible before focusing its button.
  if (host?.hidden) {
    const observer = new MutationObserver(() => {
      if (host.hidden) return
      observer.disconnect()
      if (window.location.hash === hash && trigger.isConnected) trigger.focus({ preventScroll: true })
    })
    observer.observe(host, { attributes: true, attributeFilter: ['hidden'] })
  } else {
    requestAnimationFrame(() => trigger.focus({ preventScroll: true }))
  }
  window.location.hash = hash
}

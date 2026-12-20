// Fold one analysis stream event into the modal state (ignored once another report is shown).
export function applyAnalysisEvent(prev, ev, reportId, attempt) {
  if (!prev || prev.id !== reportId || prev.attempt !== attempt || prev.error || prev.done) return prev
  if (ev.type === 'stage') {
    // New stage arrived: mark all previous as done, current one becomes the active step
    return { ...prev, stages: [...prev.stages.map((s) => ({ ...s, status: 'ok' })), { message: ev.message, status: 'active' }] }
  }
  if (ev.type === 'delta') return { ...prev, text: prev.text + ev.text }
  if (ev.type === 'data') return { ...prev, data: ev.data }
  if (ev.type === 'error') {
    const fallback = !prev.text && !prev.data ? ev.fallback : null
    const stages = prev.stages.length ? prev.stages : fallback?.stages || []
    return {
      ...prev, ...fallback, error: ev.message,
      stages: stages.map((s) => s.status === 'active' ? { ...s, status: 'failed' } : s),
    }
  }
  if (ev.type === 'done') return { ...prev, done: true, stages: prev.stages.map((s) => s.status === 'active' ? { ...s, status: 'ok' } : s) }
  return prev
}

// Collect updates and apply them together once per animation frame, so a stream that
// delivers dozens of events per frame causes one render instead of dozens.
export function frameBatcher(apply, {
  schedule = (task) => globalThis.requestAnimationFrame(task),
  cancel = (id) => globalThis.cancelAnimationFrame(id),
} = {}) {
  let queue = []
  let id = null
  const flush = () => {
    if (id !== null) { cancel(id); id = null }
    if (!queue.length) return
    const items = queue
    queue = []
    apply(items)
  }
  return {
    push(item) {
      queue.push(item)
      if (id === null) id = schedule(() => { id = null; flush() })
    },
    // Apply what is queued now; used when the stream ends so nothing waits for a frame.
    flush,
  }
}

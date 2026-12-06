// Run low-priority work once the browser is idle; returns a cancel function.
export function whenIdle(task, { timeout = 3000, scope = globalThis } = {}) {
  if (typeof scope.requestIdleCallback === 'function') {
    const id = scope.requestIdleCallback(task, { timeout })
    return () => scope.cancelIdleCallback?.(id)
  }
  const id = setTimeout(task, 1200)
  return () => clearTimeout(id)
}

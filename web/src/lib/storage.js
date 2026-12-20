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

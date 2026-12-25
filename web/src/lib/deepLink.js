// Callers must pass only stable identifiers, never searches, accounts or drafts.
export function parseHash(hash) {
  const raw = typeof hash === 'string' ? hash.replace(/^#/, '') : ''
  const index = raw.indexOf('?')
  if (index < 0) return { page: raw, params: {} }
  const page = raw.slice(0, index)
  const query = raw.slice(index + 1)
  try {
    // URLSearchParams alone silently replaces malformed UTF-8 and accepts stray %.
    decodeURIComponent(query)
    return { page, params: Object.fromEntries(new URLSearchParams(query)) }
  } catch {
    return { page, params: {} }
  }
}

export function buildHash(page, params = {}) {
  const query = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value == null || value === '') continue
    const text = String(value)
    if (text.length <= 64) query.set(key, text)
  }
  return query.size ? `#${page}?${query}` : `#${page}`
}

export function readLink() {
  return parseHash(window.location.hash)
}

export function writeLink(page, params, { replace = false } = {}) {
  const hash = buildHash(page, params)
  if (window.location.hash === hash) return false
  if (replace) window.history.replaceState(window.history.state, '', hash)
  else window.location.hash = hash
  return true
}

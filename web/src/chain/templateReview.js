// Recognise the simple top-level scalars emitted by the generator. Complex
// hand-written YAML still goes to the server, with an explicit overwrite warning.
function readScalar(text, field) {
  const lines = text.split(/\r?\n/).filter(line => new RegExp(`^["']?${field}["']?\\s*:`).test(line))
  if (lines.length !== 1) return ''
  const value = lines[0].slice(lines[0].indexOf(':') + 1).trim()
  const match = value.match(/^(?:"([^"\\]+)"|'([^']+)'|([^#"'!&*|>{[\]}]+?))(?:\s+#.*)?$/)
  return match ? (match[1] || match[2] || match[3]).trim() : ''
}

export function reviewTemplate(text, catalog) {
  const id = readScalar(text, 'chain_id')
  const name = readScalar(text, 'name')
  if (!/^[a-z][a-z0-9_]{1,40}$/.test(id)) return { kind: 'unknown', name }
  const current = catalog.find(item => item.chain_id === id)
  return current
    ? { kind: 'replace', id, name, previous: current.name, count: current.node_count }
    : { kind: 'add', id, name }
}

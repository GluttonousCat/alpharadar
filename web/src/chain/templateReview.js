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

export function previewTemplateTarget(text, catalog) {
  const target = reviewTemplate(text, catalog ?? [])
  return catalog == null && target.kind !== 'unknown' ? { ...target, kind: 'unchecked' } : target
}

// Read only the seed template shapes emitted by forge and shown in the sample.
// Unsupported YAML falls back to the editor and still goes through server validation.
function readFields(lines, indent) {
  const fields = new Map()
  const prefix = ' '.repeat(indent)
  let field
  for (const line of lines) {
    if (!line.startsWith(prefix)) return null
    const content = line.slice(indent)
    const match = content.match(/^(?:(?<plain>[a-z][a-z0-9_]*)|(?<quote>['"])(?<quoted>[a-z][a-z0-9_]*)\k<quote>):(?:\s+(?<value>.*)|$)/i)
    if (match) {
      const key = match.groups.plain ?? match.groups.quoted
      if (fields.has(key)) return null
      field = [match.groups.value ?? '']
      fields.set(key, field)
    } else if (field && (content.startsWith(' ') || /^-(?:\s|$)/.test(content))) {
      field.push(line)
    } else {
      return null
    }
  }
  return fields
}

function readText(lines = ['']) {
  const value = lines.map(line => line.trim()).join(' ')
  if (value.startsWith('"')) {
    try {
      const decoded = JSON.parse(value)
      return typeof decoded === 'string' ? decoded : null
    } catch {
      return null
    }
  }
  if (value.startsWith("'")) return /^'(?:[^']|'')*'$/.test(value) ? value.slice(1, -1).replace(/''/g, "'") : null
  return /^[!&*|>{[\]}@`%]|^-(?:\s|$)|:\s|:$/.test(value) ? null : value
}

function flowItems(value) {
  const body = value.slice(1, -1)
  const items = []
  let start = 0
  let depth = 0
  // Ignore commas inside quotes, edge pairs, and node mappings.
  for (const { 0: token, index } of body.matchAll(/"(?:\\.|[^"\\])*"|'(?:''|[^'])*'|[[\]{},]/g)) {
    if (token === '[' || token === '{') depth++
    if (token === ']' || token === '}') depth--
    if (depth < 0) return null
    if (token === ',' && depth === 0) {
      items.push([body.slice(start, index).trim()])
      start = index + 1
    }
  }
  if (depth !== 0) return null
  const tail = body.slice(start).trim()
  if (tail) items.push([tail])
  return items
}

function blockItems(lines) {
  const indent = lines[0]?.match(/^ */)[0].length ?? 0
  const prefix = ' '.repeat(indent)
  const items = []
  for (const line of lines) {
    if (!line.startsWith(prefix)) return null
    const content = line.slice(indent)
    const item = content.match(/^-(?:( +)(.*)|$)/)
    if (item) {
      // Preserve the indentation of the first key in `- id: name` or `- - from`.
      items.push([item[2] ? ' '.repeat(indent + 1 + item[1].length) + item[2] : ''])
    } else if (items.length && content.startsWith(' ')) {
      items.at(-1).push(line)
    } else {
      return null
    }
  }
  return items.map(([first, ...rest]) => first ? [first, ...rest] : rest)
}

function readList([first = '', ...rest], readItem) {
  let items
  if (first.trimStart().startsWith('[')) {
    const value = [first, ...rest].map(line => line.trim()).join(' ')
    if (!value.endsWith(']')) return null
    items = flowItems(value)
  } else if (first.trimStart().startsWith('-')) {
    items = blockItems([first, ...rest])
  } else if (!first.trim()) {
    items = blockItems(rest)
  }
  if (!items) return null
  const values = items.map(readItem)
  return values.every(Boolean) ? values : null
}

function readNode(lines) {
  const first = lines[0] ?? ''
  let fields
  if (first.trimStart().startsWith('{')) {
    const value = lines.map(line => line.trim()).join(' ')
    if (!value.endsWith('}')) return null
    const items = flowItems(value)
    fields = items && readFields(items.map(([item]) => item), 0)
  } else {
    fields = readFields(lines, first.match(/^ */)[0].length)
  }
  if (!fields) return null
  const id = readText(fields.get('id'))
  const name = readText(fields.get('name'))
  const keywords = readList(fields.get('keywords') ?? [], readText)
  const sw_l2 = readList(fields.get('sw_l2') ?? [], readText)
  return id && name && keywords && sw_l2 ? { id, name, keywords, sw_l2 } : null
}

function readEdge(lines) {
  const pair = readList(lines, readText)
  return pair?.length === 2 ? pair : null
}

export function parseTemplatePreview(text) {
  const lines = text.replace(/^\uFEFF/, '').split(/\r?\n/)
    .map(line => line.replace(/"(?:\\.|[^"\\])*"|'(?:''|[^'])*'|(^|\s)#.*$/g, (part, comment) => comment == null ? part : '').trimEnd())
    .filter(line => line.trim())
  if (lines[0] === '---') lines.shift()
  if (lines.at(-1) === '...') lines.pop()
  const fields = readFields(lines, 0)
  if (!fields) return { ok: false }
  const id = readText(fields.get('chain_id'))
  const name = readText(fields.get('name'))
  const desc = readText(fields.get('desc'))
  const drivers = readList(fields.get('drivers') ?? [], readText)
  const nodes = readList(fields.get('nodes') ?? [], readNode)
  const edges = readList(fields.get('edges') ?? [], readEdge)
  if (!name || id == null || desc == null || !drivers || !nodes?.length || !edges) return { ok: false }
  return { ok: true, id, name, desc, drivers, nodes, edges }
}

function cleanText(value) {
  return typeof value === 'string' ? value.trim() : ''
}

export function rowSubject(row) {
  const code = cleanText(row?.ts_code).toUpperCase()
  const name = cleanText(row?.stock_name) || cleanText(row?.name)
  return code || name ? { code, name } : null
}

export function rowSubjectMode(rows) {
  const identities = new Set()
  let missing = false
  for (const row of rows) {
    const subject = rowSubject(row)
    if (!subject) missing = true
    else identities.add(subject.code ? `code:${subject.code}` : `name:${subject.name}`)
  }
  if (!identities.size) return 'none'
  return identities.size === 1 && !missing ? 'single' : 'inline'
}

export function reportsTarget(rows, row) {
  const subject = rowSubject(row)
  if (!subject) return null
  const { name, code } = subject
  const sameName = code && name && rows.some((other) => {
    const candidate = rowSubject(other)
    return candidate?.name === name && candidate.code && candidate.code !== code
  })
  return { keyword: name, ts_code: !name || sameName ? code : '' }
}

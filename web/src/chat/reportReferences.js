import { createElement } from 'react'

// Only explicit identifiers qualify. A year, a stock code or a value alone is never a reference.
const marker = /(?:(?:研报|报告)[ \t]*(?:编号|ID|#)[ \t]*[:：=]?[ \t]*#?|(?<!\w)report_id[ \t]*[:：=]?[ \t]*#?|(?<![\w/#])#(?=\d))[ \t]*(\d+)(?![\w%％]|\.[\da-z])/gi
const pageHint = /^[ \t]*[，,·：:]?[ \t]*(?:PDF[ \t]*)?(?:第[ \t]*(\d+)[ \t]*页|p\.?[ \t]*(\d+)\b)/i

export function references(text) {
  return Array.from(text.matchAll(marker), match => {
    const after = text.slice(match.index + match[0].length)
    const hint = after.match(pageHint)
    const page = Number(hint?.[1] || hint?.[2])
    return { raw: match[0], start: match.index, id: Number(match[1]), hintLength: hint?.[0].length || 0,
      page: page > 0 && page <= 2147483647 ? page : null }
  })
}

export function referenceIds(text) {
  let fenced = false
  const prose = text.split('\n').filter(line => {
    if (!line.trimStart().startsWith('```')) return !fenced
    fenced = !fenced
    return false
  }).join('\n').replace(/`[^`]+`|\]\([^)]+\)/g, ' ')
  return [...new Set(references(prose).map(r => r.id).filter(id => id > 0 && id <= 2147483647))]
}

export async function checkReferences(ids, verify) {
  const verified = new Map()
  for (let i = 0; i < ids.length; i += 100) {
    const batch = ids.slice(i, i + 100)
    try {
      const response = await verify(batch)
      for (const item of response.items) {
        if (item?.exists === true && batch.includes(item.report_id)) verified.set(item.report_id, item)
      }
    } catch (error) {
      if (error?.name === 'AbortError') break
      // Unavailable batches stay unverified without hiding text or other batches.
    }
  }
  return verified
}

// The report answer format puts a verbatim blockquote after the source heading
// and optional paraphrase. Never use a quote from an ambiguous repeated ID.
export function citationQuote(text, id) {
  const blocks = text.split(/\r?\n\s*\r?\n/)
  const headings = blocks.flatMap((block, i) => {
    const refs = references(block)
    return refs.length === 1 && refs[0].id === id ? [i] : []
  })
  if (headings.length !== 1) return ''
  const start = headings[0] + 1
  for (const block of blocks.slice(start, start + 2)) {
    if (block.startsWith('> ')) return block.replace(/^> /gm, '').trim()
    if (references(block).length) break
  }
  return ''
}

export function renderReferences(text, verified, open) {
  const parts = []
  let offset = 0
  for (const ref of references(text)) {
    parts.push(text.slice(offset, ref.start))
    offset = ref.start + ref.raw.length
    const row = verified.get(ref.id)
    if (!row) {
      parts.push(createElement('span', { key: ref.start, className: 'dim' },
        ref.raw + '（待核实，可在研报列表按编号检索）'))
      continue
    }
    const org = row.org_name?.trim() || '机构未标注'
    const date = row.publish_date || '日期未知'
    const page = ref.page && row.page_count >= ref.page ? ref.page : null
    if (page) offset += ref.hintLength
    const location = page ? '第 ' + page + ' 页' : row.page_count > 0 ? '页码未知' : '未解析'
    const label = [org, date, row.has_file ? '原件' : '无原件', location].join(' · ')
    parts.push(createElement('a', {
      key: ref.start, href: '#reports', title: row.title || undefined, 'aria-haspopup': 'dialog',
      'aria-label': label + ' · 研报 #' + ref.id + ' ' + (row.title || ''),
      onClick(event) {
        event.preventDefault()
        event.currentTarget.focus({ preventScroll: true })
        open({ row, page })
      },
    }, label + ' · #' + ref.id + (!row.org_name?.trim() && row.title ? ' ' + row.title : '')))
  }
  if (!offset) return text
  parts.push(text.slice(offset))
  return parts
}

const listItem = /^(\d+[.、)]|[-•*])(?:\s+|$)(.*)$/
const rule = /^(?:-{3,}|\*{3,}|_{3,})$/

export function parseMarkdownBlocks(text) {
  return parseLines((text || '').split('\n'))
}

function parseLines(lines) {
  const blocks = []
  let i = 0
  while (i < lines.length) {
    const line = lines[i].trim()
    i++

    if (line.startsWith('```')) {
      const body = []
      while (i < lines.length && !lines[i].trim().startsWith('```')) body.push(lines[i++])
      i++
      blocks.push({ type: 'code', language: line.slice(3).trim(), text: body.join('\n') })
      continue
    }

    if (line.startsWith('|')) {
      const rows = [line]
      while (i < lines.length && lines[i].trim().startsWith('|')) rows.push(lines[i++].trim())
      blocks.push({ type: 'table', rows })
      continue
    }

    if (line.startsWith('>')) {
      const quoted = [lines[i - 1].trimStart().slice(1).replace(/^ /, '')]
      while (i < lines.length && lines[i].trimStart().startsWith('>')) {
        quoted.push(lines[i++].trimStart().slice(1).replace(/^ /, ''))
      }
      const children = parseLines(quoted)
      // A bare > separates quoted content only when more content follows it.
      while (children.at(-1)?.type === 'blank') children.pop()
      if (children.length) blocks.push({ type: 'quote', children })
      continue
    }

    if (isRule(line)) {
      blocks.push({ type: 'rule' })
      continue
    }

    const firstItem = listItem.exec(line)
    if (firstItem) {
      const ordered = isOrdered(firstItem[1])
      const items = []
      addItem(items, firstItem, ordered)
      while (i < lines.length) {
        const next = lines[i].trim()
        const item = listItem.exec(next)
        if (!item || isOrdered(item[1]) !== ordered || isRule(next)) break
        addItem(items, item, ordered)
        i++
      }
      if (items.length) blocks.push({ type: 'list', ordered, items })
      continue
    }

    const heading = /^(#{1,3}) (.*)$/.exec(line)
    if (heading) {
      blocks.push({ type: 'heading', level: heading[1].length === 3 ? 4 : 3, text: heading[2] })
    } else if (line) {
      blocks.push({ type: 'paragraph', text: line })
    } else {
      blocks.push({ type: 'blank' })
    }
  }
  return blocks
}

function isRule(line) {
  return rule.test(line.replace(/\s/g, ''))
}

function isOrdered(marker) {
  return /^\d/.test(marker)
}

function addItem(items, [, marker, text], ordered) {
  if (text) items.push({ marker: ordered ? marker : '·', text })
}

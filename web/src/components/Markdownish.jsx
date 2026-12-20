import { memo, useRef } from 'react'
import TableCopy from './TableCopy'
import { columnClass } from './tableData'
import { references } from '../chat/reportReferences'

// Lightweight markdown renderer (shared by AgentChat / ChainView):
// headings/bold/lists/tables/paragraphs (table rows must be consecutive lines starting with |)
function Markdownish({ text, renderReferences }) {
  const inline = value => inlineParts(value, renderReferences)
  const lines = (text || '').split('\n')
  const out = []
  let i = 0
  let k = 0
  while (i < lines.length) {
    const t = lines[i].trim()
    if (t.startsWith('```')) {
      const language = t.slice(3).trim()
      const code = []
      i++
      while (i < lines.length && !lines[i].trim().startsWith('```')) code.push(lines[i++])
      if (i < lines.length) i++
      out.push(<div key={k++}>{language && <div className="md-code-label">{language}</div>}<pre className="md-code"><code>{code.join('\n')}</code></pre></div>)
      continue
    }
    if (t.startsWith('|')) {
      const block = []
      while (i < lines.length && lines[i].trim().startsWith('|')) {
        block.push(lines[i].trim())
        i++
      }
      out.push(<MdTable key={k++} block={block} inline={inline} />)
      continue
    }
    if (!t) { out.push(<div key={k++} style={{ height: 8 }} />); i++; continue }
    if (t.startsWith('### ')) { out.push(<h4 key={k++}>{inline(t.slice(4))}</h4>); i++; continue }
    if (t.startsWith('## ')) { out.push(<h3 key={k++}>{inline(t.slice(3))}</h3>); i++; continue }
    if (t.startsWith('# ')) { out.push(<h3 key={k++}>{inline(t.slice(2))}</h3>); i++; continue }
    if (/^[-•*]\s+/.test(t)) { out.push(<div key={k++} className="md-li">{inline(t.replace(/^[-•*]\s+/, ''))}</div>); i++; continue }
    if (/^\d+[.、)]\s+/.test(t)) { out.push(<div key={k++} className="md-li">{inline(t)}</div>); i++; continue }
    out.push(<p key={k++}>{inline(t)}</p>)
    i++
  }
  return out
}

// Markdown table: rows like "| a | b |" plus a "|---|---|" separator row
function MdTable({ block, inline }) {
  const tableRef = useRef(null)
  const rows = block
    .filter((l) => !/^\|?[\s:|-]+\|?$/.test(l))
    .map((l) => l.replace(/^\|/, '').replace(/\|$/, '').split('|').map((c) => c.trim()))
  if (!rows.length) return null
  const [head, ...body] = rows.map(row => row.map(cell => inline(cell)))
  const classes = head.map((label, i) => columnClass(body.map(row => inlineText(row[i])), inlineText(label)))
  return <>
    {body.length > 0 && <TableCopy tableRef={tableRef} />}
    <div className="chat-table data-table-scroll data-table-long" tabIndex={0} role="region" aria-label="正文数据表格">
      <table ref={tableRef} className="grid data-table" aria-label="正文数据表格">
        <thead><tr>{head.map((c, j) => <th scope="col" className={classes[j]} key={j}>{c}</th>)}</tr></thead>
        <tbody>
          {body.map((r, j) => (
            <tr key={j}>{head.map((_, cj) => <td className={classes[cj]} key={cj}>{r[cj]}</td>)}</tr>
          ))}
        </tbody>
      </table>
    </div>
  </>
}

function inlineText(parts = []) {
  return parts.map(part => part.props.children).join('')
}

function inlineParts(t, render = value => value) {
  return t.split(/(\*\*[^*]+\*\*|`[^`]+`|\[[^\]]+\]\([^)]+\))/g).map((part, i) => {
    if (part.startsWith('**') && part.endsWith('**')) return <b key={i}>{render(part.slice(2, -2))}</b>
    if (part.startsWith('`') && part.endsWith('`')) return <code key={i}>{part.slice(1, -1)}</code>
    const link = /^\[([^\]]+)\]\(([^)]+)\)$/.exec(part)
    if (link && references(link[1]).length) return <span key={i}>{render(link[1])}</span>
    if (link && /^https?:\/\//i.test(link[2])) return <a key={i} href={link[2]} target="_blank" rel="noopener noreferrer">{link[1]}</a>
    return <span key={i}>{render(part)}</span>
  })
}

export default memo(Markdownish)

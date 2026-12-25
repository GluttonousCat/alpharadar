import { memo, useRef } from 'react'
import TableCopy from './TableCopy'
import { columnClass } from './tableData'
import { references } from '../chat/reportReferences'
import { parseMarkdownBlocks } from './markdownBlocks'

// Lightweight Markdown renderer shared by AgentChat and ChainView.
function Markdownish({ text, renderReferences }) {
  const inline = value => inlineParts(value, renderReferences)
  return parseMarkdownBlocks(text).map((block, key) => renderBlock(block, key, inline))
}

function renderBlock(block, key, inline) {
  switch (block.type) {
    case 'code':
      return <div key={key}>{block.language && <div className="md-code-label">{block.language}</div>}<pre className="md-code"><code>{block.text}</code></pre></div>
    case 'table':
      return <MdTable key={key} block={block.rows} inline={inline} />
    case 'heading': {
      const Heading = block.level === 3 ? 'h3' : 'h4'
      return <Heading key={key}>{inline(block.text)}</Heading>
    }
    case 'list': {
      const List = block.ordered ? 'ol' : 'ul'
      return <List key={key} role="list" className={block.ordered ? 'md-list md-list-ordered' : 'md-list'}>
        {block.items.map(({ marker, text }, index) => (
          <li key={index}><span className="md-list-marker">{marker}{' '}</span><span>{inline(text)}</span></li>
        ))}
      </List>
    }
    case 'quote':
      return <blockquote key={key} className="md-quote">
        {block.children.map((child, index) => renderBlock(child, index, inline))}
      </blockquote>
    case 'rule':
      return <hr key={key} className="md-hr" />
    case 'blank':
      return <div key={key} style={{ height: 8 }} />
    case 'paragraph':
      return <p key={key}>{inline(block.text)}</p>
  }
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

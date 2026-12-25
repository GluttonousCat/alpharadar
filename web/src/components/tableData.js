import { numericColumn } from '../chat/resultPresentation.js'

// Keep raw chat values (including identifiers and dates) on the original path.
// Other renderers already receive formatted amounts, units and missing-value dashes.
const amount = /^([+-]?)(?:[¥￥$€£]|人民币)?\s*([+-]?)((?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d*)?|\.\d+)(e[+-]?\d+)?\s*(?:[%％]|[万亿]?(?:元|美元|港元)|[万亿])?$/i

function numberText(value) {
  if (typeof value !== 'string') return value
  const text = value.trim()
  if (!text || text === '—') return null
  const match = amount.exec(text)
  if (!match || (match[1] && match[2])) return value
  return (match[1] || match[2]) + match[3].replaceAll(',', '') + (match[4] || '')
}

export function columnClass(values, column = 'value') {
  const rows = values.map(value => ({ [column]: numberText(value) }))
  return numericColumn(column, rows) ? 'numeric' : undefined
}

export function chatNumericColumns(columns, rows) {
  return new Set(columns.filter(column => numericColumn(column, rows)))
}

export function visibleColumns(table) {
  return Array.from(table.tHead.rows[0].cells, cell =>
    cell.getClientRects().length > 0 && getComputedStyle(cell).visibility === 'visible')
}

export function visibleTableTsv(table, columns) {
  const included = visibleColumns(table)
  return Array.from(table.rows)
    .filter(row => row.getClientRects().length && getComputedStyle(row).visibility === 'visible')
    .map(row => Array.from(row.cells)
      .filter((cell, i) => (!columns || columns.includes(i)) && included[i] && cell.getClientRects().length && getComputedStyle(cell).visibility === 'visible')
      .map(cell => cell.innerText.replace(/[\t\r\n]+/g, ' ').trim()).join('\t'))
    .join('\n')
}

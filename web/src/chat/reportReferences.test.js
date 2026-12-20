import test from 'node:test'
import assert from 'node:assert/strict'
import { renderToStaticMarkup } from 'react-dom/server'
import { checkReferences, citationQuote, referenceIds, renderReferences } from './reportReferences.js'

const row = { report_id: 7, exists: true, org_name: '甲机构', publish_date: '2026-12-01', has_file: true, page_count: 5 }
const render = (text, rows) => renderToStaticMarkup(renderReferences(text, rows, () => {}))

test('only explicit report references are looked up once per answer', () => {
  const text = [
    '2026 年，报告2025年，000001.SZ，#000002.SZ，3.14%，报告编号：7，研报 #007',
    'report_id=8 和 **#7**，[研报 #9](https://invalid.example/#20)，`#10`',
    '```text', '#11', '```', '# 2026 年',
  ].join('\n')
  assert.deepEqual(referenceIds(text), [7, 8, 9])
})

test('only a verified ID links to its institution, date and in-range page', async () => {
  const rows = await checkReferences([7, 8], async () => ({ items: [row, { report_id: 8, exists: false }, { ...row, report_id: 9 }] }))
  const html = render('研报 #7，PDF 第3页。#8 和 #9。2026。', rows)
  assert.equal(html.match(/<a /g).length, 1)
  assert.match(html, />甲机构 · 2026-12-01 · 原件 · 第 3 页 · #7<\/a>。/)
  assert.match(html, /#8（待核实，可在研报列表按编号检索）/)
  assert.match(html, /#9（待核实/)
  assert.match(render('#7，第6页', rows), /页码未知/)
  assert.doesNotMatch(render('数字 7', rows), /<a /)
})

test('missing metadata keeps the title without inventing a source, language or page', () => {
  const rows = new Map([[7, { ...row, org_name: ' ', title: '同名周报', has_file: false, page_count: null }]])
  assert.match(render('#7', rows), />机构未标注 · 2026-12-01 · 无原件 · 未解析 · #7 同名周报<\/a>/)
})

test('quote lookup skips a paraphrase and never borrows another report’s excerpt', () => {
  const answer = '研报 #7，片段2\n\n中文转述\n\n> 第一句\n> 第二句'
  assert.equal(citationQuote(answer, 7), '第一句\n第二句')
  assert.equal(citationQuote('研报 #8\n\n' + answer, 8), '')
  assert.equal(citationQuote(answer + '\n\n研报 #7', 7), '')
})

test('failed verification leaves ordinary prose and other successful batches usable', async () => {
  const rows = await checkReferences(Array.from({ length: 101 }, (_, i) => i + 1), async batch => {
    if (batch.includes(7)) throw new Error('offline')
    return { items: [{ ...row, report_id: 101 }] }
  })
  const html = render('正文 #7 仍可阅读', rows)
  assert.match(html, /正文 .*待核实.*仍可阅读/)
  assert.doesNotMatch(html, /<a /)
  assert.match(render('#101', rows), /<a /)
})

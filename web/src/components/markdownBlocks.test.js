import assert from 'node:assert/strict'
import test from 'node:test'
import { parseMarkdownBlocks } from './markdownBlocks.js'
import { splitStable } from './markdownSplit.js'

test('groups ordered and bullet lists and preserves the printed numbering', () => {
  assert.deepEqual(parseMarkdownBlocks('1. 第一项\n2、 第二项\n7) 第七项\n- 甲\n• 乙\n* 丙'), [
    { type: 'list', ordered: true, items: [
      { marker: '1.', text: '第一项' },
      { marker: '2、', text: '第二项' },
      { marker: '7)', text: '第七项' },
    ] },
    { type: 'list', ordered: false, items: [
      { marker: '·', text: '甲' },
      { marker: '·', text: '乙' },
      { marker: '·', text: '丙' },
    ] },
  ])
})

test('recognizes full-line rules before list markers and leaves other dashes in text', () => {
  assert.deepEqual(parseMarkdownBlocks('- 列表项\n---\n* * *\n  ____  \n- -\n--\n-*_\n正文---'), [
    { type: 'list', ordered: false, items: [{ marker: '·', text: '列表项' }] },
    { type: 'rule' },
    { type: 'rule' },
    { type: 'rule' },
    { type: 'list', ordered: false, items: [{ marker: '·', text: '-' }] },
    { type: 'paragraph', text: '--' },
    { type: 'paragraph', text: '-*_' },
    { type: 'paragraph', text: '正文---' },
  ])
})

test('groups single and nested quote lines while retaining their original order', () => {
  assert.deepEqual(parseMarkdownBlocks('> 首行\n>正文续行\n>> **内层**\n> > 内层续行\n>\n> 返回外层\n正文'), [
    { type: 'quote', children: [
      { type: 'paragraph', text: '首行' },
      { type: 'paragraph', text: '正文续行' },
      { type: 'quote', children: [
        { type: 'paragraph', text: '**内层**' },
        { type: 'paragraph', text: '内层续行' },
      ] },
      { type: 'blank' },
      { type: 'paragraph', text: '返回外层' },
    ] },
    { type: 'paragraph', text: '正文' },
  ])
})

test('streaming fragments produce the same blocks and keep a later source number', () => {
  const text = '## 结论\n\n1. 第一项\n2. 第二项\n\n3. 第三项\n4)'
  const parts = splitStable(text)
  assert.ok(parts.every(Boolean))
  const blocks = parts.flatMap(parseMarkdownBlocks)
  assert.deepEqual(blocks, parseMarkdownBlocks(text))
  assert.deepEqual(blocks.filter(block => block.type === 'list')
    .map(block => block.items.map(item => item.marker)), [['1.', '2.'], ['3.']])
  assert.deepEqual(splitStable(text + ' 第四项').flatMap(parseMarkdownBlocks).at(-1).items.at(-1),
    { marker: '4)', text: '第四项' })
  const consecutive = '1. 第一项\n2. 第二项'
  assert.deepEqual(splitStable(consecutive).flatMap(part => part ? parseMarkdownBlocks(part) : []),
    parseMarkdownBlocks(consecutive))
})

test('suppresses empty markers while preserving blank lines and non-markers', () => {
  assert.deepEqual(parseMarkdownBlocks('1. \n2、\n3)  \n- \n•\n* \n> \n>> \n> - \n\n1.25\n-8'), [
    { type: 'blank' },
    { type: 'paragraph', text: '1.25' },
    { type: 'paragraph', text: '-8' },
  ])
  assert.deepEqual(parseMarkdownBlocks('> 已到达\n> \n>> \n> '), [
    { type: 'quote', children: [{ type: 'paragraph', text: '已到达' }] },
  ])
})

test('preserves headings, blank lines, fenced code and table rows for the renderer', () => {
  const text = '# 一级\n## 二级\n### 三级\n\n```js\n  > code\n---\n1. literal\n| literal |\n```\n| 列 |\n|---|\n| **值** |\n'
  assert.deepEqual(parseMarkdownBlocks(text), [
    { type: 'heading', level: 3, text: '一级' },
    { type: 'heading', level: 3, text: '二级' },
    { type: 'heading', level: 4, text: '三级' },
    { type: 'blank' },
    { type: 'code', language: 'js', text: '  > code\n---\n1. literal\n| literal |' },
    { type: 'table', rows: ['| 列 |', '|---|', '| **值** |'] },
    { type: 'blank' },
  ])
  assert.deepEqual(parseMarkdownBlocks('```\n  等待结束\n'), [
    { type: 'code', language: '', text: '  等待结束\n' },
  ])
})

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { reviewTemplate } from './templateReview.js'

const catalog = [{ chain_id: 'ai_1', name: '算力', node_count: 4 }]

test('matched templates show the previous name, count and new name', () => {
  const text = '# generated\r\nchain_id: "ai_1" # production\r\nname: 算力与光通信\r\nnodes:\r\n  - name: 示例'
  assert.deepEqual(reviewTemplate(text, catalog), {
    kind: 'replace', id: 'ai_1', previous: '算力', name: '算力与光通信', count: 4,
  })
})

test('new IDs compare by exact identifier, not by the display name', () => {
  assert.deepEqual(reviewTemplate("chain_id: 'ai_10'\nname: 算力", catalog), {
    kind: 'add', id: 'ai_10', name: '算力',
  })
})

test('an ambiguous ID never silently becomes a new template', () => {
  for (const text of ['  chain_id: ai_1', 'chain_id: a\nchain_id: b', 'chain_id: *ref', '{chain_id: ai_1}', '# chain_id: ai_1']) {
    assert.equal(reviewTemplate(text, catalog).kind, 'unknown')
  }
})

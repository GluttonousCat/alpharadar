import { test } from 'node:test'
import assert from 'node:assert/strict'
import { parseTemplatePreview, previewTemplateTarget, reviewTemplate } from './templateReview.js'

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

const manualDraft = `
# 手写模板
chain_id: 'ai_1' # 已有标识
name: 算力与光通信
desc: "需求增长 # 保留引号内的井号"
drivers: [国产替代, '算力, 存储', "数据中心"]
nodes:
  - id: gpu
    name: 'GPU ''加速卡'''
    keywords: [计算加速, GPU]
    sw_l2: [半导体]
  - id: optics
    name: 光模块
    keywords: [高速光模块]
edges:
  - [gpu, optics] # 从上游到下游
`

test('preview reads the hand-written template with flow lists and comments', () => {
  assert.deepEqual(parseTemplatePreview(manualDraft), {
    ok: true,
    id: 'ai_1',
    name: '算力与光通信',
    desc: '需求增长 # 保留引号内的井号',
    drivers: ['国产替代', '算力, 存储', '数据中心'],
    nodes: [
      { id: 'gpu', name: "GPU '加速卡'", keywords: ['计算加速', 'GPU'], sw_l2: ['半导体'] },
      { id: 'optics', name: '光模块', keywords: ['高速光模块'], sw_l2: [] },
    ],
    edges: [['gpu', 'optics']],
  })
})

test('preview reads forge serialization with unindented and nested block lists', () => {
  const draft = `chain_id: ai_1
name: 算力链
desc: 围绕算力建设
  和交付
drivers:
- 国产替代
- '需求: 国产升级'
source: llm
nodes:
- id: gpu
  name: 算力芯片
  keywords:
  - GPU芯片
  - 计算处理器
  sw_l2:
  - 半导体
- name: 光模块
  id: optics
  keywords:
    - 高速光模块
  sw_l2: []
edges:
- - gpu
  - optics
`
  const parsed = parseTemplatePreview(draft.replaceAll('\n', '\r\n'))
  assert.equal(parsed.ok, true)
  assert.equal(parsed.desc, '围绕算力建设 和交付')
  assert.deepEqual(parsed.drivers, ['国产替代', '需求: 国产升级'])
  assert.deepEqual(parsed.nodes.map(node => node.keywords), [['GPU芯片', '计算处理器'], ['高速光模块']])
  assert.deepEqual(parsed.edges, [['gpu', 'optics']])
})

test('preview reads inline node mappings used by existing seed templates', () => {
  const text = `chain_id: ai_1
name: 算力链
nodes:
  - {id: gpu, name: 'GPU, 加速卡', keywords: [计算加速, GPU], sw_l2: [半导体]}
  - {id: optics, name: 光模块, keywords: [高速光模块]}
edges: [[gpu, optics]]
`
  const preview = parseTemplatePreview(text)
  assert.equal(preview.ok, true)
  assert.deepEqual(preview.nodes, [
    { id: 'gpu', name: 'GPU, 加速卡', keywords: ['计算加速', 'GPU'], sw_l2: ['半导体'] },
    { id: 'optics', name: '光模块', keywords: ['高速光模块'], sw_l2: [] },
  ])
  assert.deepEqual(preview.edges, [['gpu', 'optics']])
})

test('preview signals a fallback for unsupported or unfinished drafts', () => {
  for (const text of [
    '',
    'name: 草稿\nnodes: *alias',
    'name: 草稿\nnodes:\n  - id: pending',
    manualDraft.replace('[计算加速, GPU]', '[计算加速, GPU'),
    manualDraft.replace('[gpu, optics]', '[gpu]'),
    `${manualDraft}\nchain_id: ai_2`,
    `${manualDraft}\n---\nname: 第二份`,
  ]) {
    assert.deepEqual(parseTemplatePreview(text), { ok: false })
  }
})

test('preview compares identifiers only after a catalog is available and keeps both counts', () => {
  assert.equal(previewTemplateTarget(manualDraft, null).kind, 'unchecked')
  const target = previewTemplateTarget(manualDraft, catalog)
  assert.equal(target.kind, 'replace')
  assert.equal(target.previous, '算力')
  assert.deepEqual([target.count, parseTemplatePreview(manualDraft).nodes.length], [4, 2])
  assert.equal(previewTemplateTarget(manualDraft.replace('ai_1', 'ai_10'), catalog).kind, 'add')
  assert.equal(previewTemplateTarget(manualDraft, []).kind, 'add')
  assert.equal(previewTemplateTarget(`${manualDraft}\nchain_id: ai_2`, null).kind, 'unknown')
})

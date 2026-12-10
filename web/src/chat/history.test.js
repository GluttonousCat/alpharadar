import { test } from 'node:test'
import assert from 'node:assert/strict'
import { CHAT_LIMIT, restoreChat } from './history.js'

const blank = { id: 'new', draft: '', messages: [] }
const deleted = { id: 'first', draft: '未发的问题', messages: [{ text: '报告' }] }
const undo = { item: deleted, index: 0, placeholderId: blank.id, wasActive: true }

test('undo restores the last conversation, including its draft, in place of an empty placeholder', () => {
  const state = { active: blank.id, chats: [blank] }
  assert.deepEqual(restoreChat(state, undo), { active: deleted.id, chats: [deleted] })
  assert.deepEqual(state.chats, [blank])
})

test('undo keeps intervening edits, active replies and the selected conversation', () => {
  for (const current of [{ ...blank, draft: '草稿' }, { ...blank, messages: [{ pending: true }] }]) {
    const after = restoreChat({ active: current.id, chats: [current] }, undo)
    assert.equal(after.active, current.id)
    assert.deepEqual(after.chats, [deleted, current])
    assert.equal(restoreChat(after, undo), after)
  }
})

test('undo never silently evicts other history when the tab reaches its limit', () => {
  const state = { active: '0', chats: Array.from({ length: CHAT_LIMIT }, (_, i) => ({ id: String(i) })) }
  assert.equal(restoreChat(state, undo), state)
})

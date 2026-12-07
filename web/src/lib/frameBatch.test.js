import test from 'node:test'
import assert from 'node:assert/strict'
import { frameBatcher } from './frameBatch.js'

function fakeFrames() {
  const tasks = new Map(); let next = 1
  return {
    schedule: (task) => { tasks.set(next, task); return next++ },
    cancel: (id) => tasks.delete(id),
    run: () => { const due = [...tasks.values()]; tasks.clear(); due.forEach((t) => t()) },
    pending: () => tasks.size,
  }
}

test('many pushes in one frame apply once, in order', () => {
  const frames = fakeFrames(); const applied = []
  const batch = frameBatcher((items) => applied.push(items), frames)
  batch.push(1); batch.push(2); batch.push(3)
  assert.equal(frames.pending(), 1)
  frames.run()
  assert.deepEqual(applied, [[1, 2, 3]])
  batch.push(4); frames.run()
  assert.deepEqual(applied, [[1, 2, 3], [4]])
})

test('flush applies immediately and cancels the scheduled frame', () => {
  const frames = fakeFrames(); const applied = []
  const batch = frameBatcher((items) => applied.push(items), frames)
  batch.push('a'); batch.flush()
  assert.deepEqual(applied, [['a']])
  assert.equal(frames.pending(), 0)
  batch.flush()
  assert.deepEqual(applied, [['a']])
})

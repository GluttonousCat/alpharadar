import test from 'node:test'
import assert from 'node:assert/strict'
import { splitStable } from './markdownSplit.js'

const lines = (s) => s.split('\n')

test('stable and tail render the same lines as the whole text', () => {
  for (const text of [
    'a', 'a\n\nb', 'a\n\n\nb', '# h\n\n- x\n- y\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\ntail',
    'p1\n\n```py\nx = 1\n\ny = 2\n```\n\nafter', 'p1\n\n```\nopen fence\n\nstill code', '\n\nlead', 'end\n\n',
  ]) {
    const [stable, tail] = splitStable(text)
    const joined = stable ? [...lines(stable), ...lines(tail)] : lines(tail)
    assert.deepEqual(joined, lines(text), JSON.stringify(text))
  }
})

test('never cuts inside an unfinished code block', () => {
  const [stable, tail] = splitStable('intro\n\n```js\nconst a = 1\n\nconst b')
  assert.equal(stable, 'intro\n')
  assert.ok(tail.startsWith('```js'))
})

test('text without a finished paragraph stays in the tail', () => {
  assert.deepEqual(splitStable('only one paragraph so far'), ['', 'only one paragraph so far'])
})

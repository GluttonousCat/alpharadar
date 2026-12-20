import { test } from 'node:test'
import assert from 'node:assert/strict'
import { marketJumpPlan, trendScreenAccess, TREND_SCREEN_HINT } from './capabilities.js'

test('only a strict super-admin flag opens the trend screen', () => {
  const user = { is_super_admin: true }
  assert.equal(trendScreenAccess(user), 'allowed')
  assert.deepEqual(marketJumpPlan(user), { mode: 'jump', hint: '' })
})

test('known accounts without a true flag get an explanation at the source', () => {
  assert.equal(TREND_SCREEN_HINT, '当前账号未开放趋势筛选（仅超级管理员）。')
  for (const user of [{}, { role: 'user' }, { role: 'admin' }, { is_super_admin: false },
    { is_super_admin: 1 }, { is_super_admin: 'true' }]) {
    assert.equal(trendScreenAccess(user), 'locked')
    assert.deepEqual(marketJumpPlan(user), { mode: 'explain', hint: TREND_SCREEN_HINT })
  }
})

test('missing sessions retain the handoff without granting dashboard access', () => {
  for (const user of [undefined, null]) {
    assert.equal(trendScreenAccess(user), 'unknown')
    assert.deepEqual(marketJumpPlan(user), { mode: 'jump', hint: '' })
  }
})

test('memoized results see a different plan only when the source action changes', () => {
  const user = { role: 'admin', is_super_admin: false }
  const locked = marketJumpPlan(user)
  assert.equal(marketJumpPlan({ ...user }), locked)
  user.is_super_admin = true
  assert.notEqual(marketJumpPlan(user), locked)
  assert.equal(marketJumpPlan(user), marketJumpPlan(undefined))
})

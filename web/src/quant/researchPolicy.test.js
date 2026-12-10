import assert from 'node:assert/strict'
import test from 'node:test'
import { accountPair, accountPreference, preferredRun, rememberAccount } from './researchPolicy.js'

const study = { strategy_id: 'dual_volume_elastic', strategy_version: 'v2.0', execution_version: 'elastic-2-0', universe_mode: 'combined' }
const main = { ...study, suite_id: 'current', run_id: 'm', diagnostics: { access_mode: 'main', target_met: false } }
const all = { ...study, suite_id: 'current', run_id: 'a', diagnostics: { access_mode: 'all', target_met: true } }

test('v2.0 defaults to the main board regardless of publication order or account performance', () => {
  const official = { strategy_id: 'dual_volume_release', strategy_version: 'v1.6', universe_mode: 'combined' }
  const old = { ...official, strategy_version: 'v1.5' }
  assert.equal(preferredRun([old, official, all, main], 'v1.6'), main)
  assert.equal(preferredRun([main, all, old, official], 'v1.6', 'all'), all)
  assert.equal(preferredRun([all, official], 'v1.6'), official)
  assert.equal(preferredRun([all], 'v1.6'), undefined)
  assert.equal(preferredRun([study, official], 'v1.6'), official)
  assert.equal(preferredRun([old, official], 'v1.6'), official)
  assert.equal(preferredRun([{ ...main, universe_mode: 'shanghai' }, official], 'v1.6'), official)
  for (const diagnostics of [{ superseded: true }, { research_status: 'rejected' }, { eligible_for_default: false }]) {
    const disabled = { ...main, diagnostics: { ...main.diagnostics, ...diagnostics } }
    assert.equal(preferredRun([disabled, old, official], 'v1.6'), official)
    assert.equal(preferredRun([disabled], 'v1.6'), undefined)
  }
})

test('the two accounts must belong to the same suite and execution version', () => {
  const other = { ...all, run_id: 'old', suite_id: 'older' }
  const invalid = [other, { ...all, execution_version: 'older' }, { ...all, diagnostics: { ...all.diagnostics, superseded: true } }]
  assert.deepEqual(accountPair([...invalid, main, all], all), { main, all })
  assert.deepEqual(accountPair([...invalid, main, all], main), { main, all })
  assert.equal(accountPair(invalid, main).all, undefined)
  assert.equal(accountPair([{ ...all, suite_id: undefined }], { ...main, suite_id: undefined }).all, undefined)
  assert.equal(accountPair([main, all], study), null)
  assert.equal(preferredRun([main, other], 'v1.6', 'all'), main)
})

test('account preferences are local to the signed-in user and tolerate unavailable storage', (t) => {
  const original = Object.getOwnPropertyDescriptor(globalThis, 'localStorage')
  t.after(() => {
    if (original) Object.defineProperty(globalThis, 'localStorage', original)
    else delete globalThis.localStorage
  })
  const values = new Map()
  Object.defineProperty(globalThis, 'localStorage', { configurable: true, value: {
    getItem: (key) => values.get(key), setItem: (key, value) => values.set(key, value),
  } })
  const user = { username: 'first' }
  assert.equal(accountPreference(user), 'main')
  rememberAccount(user, all)
  rememberAccount(user, { strategy_id: 'dual_volume_release' })
  assert.equal(accountPreference(user), 'all')
  assert.equal(accountPreference({ username: 'second' }), 'main')
  rememberAccount(user, main)
  assert.equal(accountPreference(user), 'main')
  Object.defineProperty(globalThis, 'localStorage', { configurable: true, get() { throw new Error('denied') } })
  assert.doesNotThrow(() => rememberAccount(user, all))
  assert.equal(accountPreference(user), 'main')
})

test('an explicitly rejected experiment cannot displace the existing default', () => {
  const rejected = { run_id: 'bad', strategy_id: 'swing_structure_v9', diagnostics: { research_selected: true, eligible_for_default: false, research_status: 'rejected' } }
  const existing = { run_id: 'old', strategy_id: 'mtf_reversal_v6', universe_mode: 'fixed_snapshot', diagnostics: { exit_profile: 'structure_2r' } }
  assert.equal(preferredRun([rejected, existing]), existing)
  assert.equal(preferredRun([rejected]), undefined)
})

test('superseded results are never selected even when marked primary', () => {
  const old = { strategy_id: 'swing_structure_v9', diagnostics: { research_selected: true, superseded: true } }
  const valid = { strategy_id: 'swing_structure_v9', diagnostics: { research_selected: true, eligible_for_default: true } }
  assert.equal(preferredRun([old, valid]), valid)
})

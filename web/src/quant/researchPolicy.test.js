import assert from 'node:assert/strict'
import test from 'node:test'
import { isPoolRun, preferredRun, reportLabel, tradeTrigger, entryLane, tradingPolicies } from './researchPolicy.js'

const pool = {
  strategy_id: 'dual_volume_elastic', strategy_version: 'v2.0', execution_version: 'elastic-2-0-pool',
  universe_mode: 'combined', diagnostics: { access_mode: 'pool', group_label: '非 ST 全池 · 研究' },
}

test('only the new non-ST pool can default to v2.0, even with earlier account reports present', () => {
  const official = { strategy_id: 'dual_volume_release', strategy_version: 'v1.6', universe_mode: 'combined' }
  const old = ['main', 'all'].map((access_mode) => ({ ...pool, execution_version: 'elastic-2-0', diagnostics: { access_mode } }))
  assert.equal(preferredRun([...old, official, pool], 'v1.6'), pool)
  assert.equal(preferredRun([...old, official], 'v1.6'), official)
  assert.equal(preferredRun(old, 'v1.6'), undefined)
  assert.equal(reportLabel(pool), '非 ST 全池 · 研究')
  for (const run of old) assert.match(reportLabel(run), /^历史/)
  for (const change of [{ execution_version: 'elastic-2-0' }, { diagnostics: { access_mode: 'all' } },
    { universe_mode: 'shanghai' }, { strategy_version: 'v1.6' }, { diagnostics: {} }]) {
    assert.equal(isPoolRun({ ...pool, ...change }), false)
  }
  for (const flags of [{ superseded: true }, { research_status: 'rejected' }, { eligible_for_default: false }]) {
    const disabled = { ...pool, diagnostics: { ...pool.diagnostics, ...flags } }
    assert.equal(preferredRun([disabled, ...old, official], 'v1.6'), official)
    assert.equal(preferredRun([disabled], 'v1.6'), undefined)
  }
})

test('trades identify entry, add, reduction and final exit reasons', () => {
  assert.match(entryLane('sector'), /行业领先/)
  assert.match(entryLane('gap'), /守住缺口/)
  assert.match(tradeTrigger('market_exposure_trim'), /仓位上限/)
  assert.match(tradeTrigger('protected_stop'), /保护线/)
  for (const code of ['probe', 'confirmed_add', 'stop_loss', 'tranche_profit_1', 'tranche_profit_2', 'structure_failed']) {
    assert.doesNotMatch(tradeTrigger(code), /未标注|_/)
  }
})

test('policy rows preserve zero risk periods separately and ignore observation dates', () => {
  const active = { state: 'full', risk_multiplier: 1, allow_add: true, entry_weights: [0.7, 0.2, 0.1] }
  const paused = { ...active, risk_multiplier: 0, allow_add: false }
  const decisions = [active, { ...active, observed_date: '2026-11-27' }, paused]
  assert.deepEqual(tradingPolicies(decisions.map((decision_policy) => ({ decision_policy }))), [active, paused])
  assert.deepEqual(tradingPolicies([{}]), [])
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

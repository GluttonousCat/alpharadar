import test from 'node:test'
import assert from 'node:assert/strict'
import { createEpisodeDetails, decodeTracking, thresholdText, trackingDates, trackingKey, trackingDisplay, trackingState, trackingSummary, trackingWindow } from './trackingState.js'
import { opportunityFor } from './opportunities.js'

test('mixed active responses exclude retired rounds from rows, dates and returns only in the active view', () => {
  const wire = {
    view: 'active', snapshot_id: 'original', thresholds: [{ label: 'old' }, { label: 'new' }],
    columns: ['source_version', 'ts_code', 'first_seen', 'quote_as_of', 'threshold', 'follow_up'],
    dictionaries: { source_version: ['60f-resonance-v1.6', 'v2.0'] },
    follow_columns: ['latest_return_pct', 'horizons', 'path'],
    data: [[0, 'A', '12-01', '12-12', 0, [50, {}, []]], [1, 'A', '12-10', '12-11', 1, [0, {}, []]],
      [1, 'B', '12-10', null, 1, [null, {}, []]], [1, 'A', '12-11', '12-11', 1, [4, {}, []]]],
  }
  const active = decodeTracking(wire)
  assert.deepEqual(active.summary, { count: 3, stocks: 2, measured: 2, positive: 1, mean_return_pct: 2 })
  assert.equal(active.snapshot_id, 'original')
  assert.deepEqual(active.signal_dates, ['12-10', '12-11'])
  assert.equal(active.quote_as_of, '12-11')
  assert.equal(active.threshold.label, 'new')
  const archive = decodeTracking({ ...wire, view: 'archive' })
  assert.equal(archive.data.length, 4)
  const old = { ...archive.data[0], source_version: 'v1.6' }
  assert.equal(decodeTracking({ view: 'daily', data: [old] }).data[0], old)
  const empty = decodeTracking({ view: 'active', data: [old] })
  assert.deepEqual(empty.data, [])
  assert.equal(empty.summary.mean_return_pct, null)
  assert.equal(empty.quote_as_of, null)
})

test('decode all rows before filtering and sorting, keeping badges, zero, gaps and horizon states', () => {
  const wire = {
    columns: ['episode_id', 'board', 'startup_phase', 'threshold', 'score', 'follow_up'],
    thresholds: [{ label: '原门限' }], dictionaries: { board: ['主板', '科创板'] },
    follow_columns: ['latest_return_pct', 'horizons', 'path'],
    data: Array.from({ length: 101 }, (_, i) => [String(i), i === 100 ? 1 : 0, 'pullback_resume', 0, i,
      [i, { 1: 0, 3: 'missing', 5: 'pending' }, [0, null, i]]]),
  }
  const { data } = decodeTracking(wire)
  assert.equal(data.length, 101)
  assert.equal(wire.data[0][5][1][1], 0)
  const last = data.find(r => r.board === '科创板')
  assert.equal(data.sort((a, b) => b.follow_up.latest_return_pct - a.follow_up.latest_return_pct)[0], last)
  assert.equal(last.episode_id, '100')
  assert.equal(last.threshold.label, '原门限')
  assert.equal(opportunityFor(last).key, 'trend_pullback')
  assert.deepEqual(last.follow_up.path.map(p => p.return_pct), [0, null, 100])
  assert.deepEqual(last.follow_up.horizons, { 1: { status: 'ready', return_pct: 0 },
    3: { status: 'missing', return_pct: null }, 5: { status: 'pending', return_pct: null } })
})

test('disclosure and chart share a single read, retries are isolated, old responses cannot repopulate cache', async () => {
  const a = { episode_id: 'a' }, b = { episode_id: 'b' }
  const pending = []
  const cache = createEpisodeDetails((row, signal) => new Promise((resolve, reject) => pending.push({ row, signal, resolve, reject })))
  assert.equal(cache.get('a'), undefined)
  const first = cache.load(a)
  await cache.load(a)
  assert.equal(pending.length, 1)
  const second = cache.load(b)
  pending[0].resolve({ ...a, observations: [], reason: '原说明' })
  pending[1].reject(new Error('读取超时'))
  await Promise.all([first, second])
  await cache.load(a)
  await cache.load(b)
  assert.equal(pending.length, 2)
  assert.equal(cache.get('b').error, '读取超时')
  assert.equal(cache.get('a').data.reason, '原说明')
  const retry = cache.load(b, true)
  pending[2].resolve({ ...b, observations: [] })
  await retry
  assert.ok(cache.get('b').data)
  cache.clear()
  assert.equal(cache.get('a'), undefined)
  const stale = cache.load(a)
  cache.clear()
  assert.ok(pending[3].signal.aborted)
  pending[3].resolve({ ...a, observations: [] })
  await stale
  assert.equal(cache.get('a'), undefined)
})

test('tracking renders the server comparison and precision verbatim or flags a missing rule', () => {
  const rule = { operator: '＞', label: '评分 ＞ 77.5 分（正式共振模式，严格大于）', relation: '跟踪池纳入达标的观察候选和入场候选。' }
  assert.equal(thresholdText(rule), rule.label + ' · ' + rule.relation)
  assert.equal(thresholdText({ operator: '≥', label: '评分 ≥ 77.51 分（含临界分）' }), '评分 ≥ 77.51 分（含临界分）')
  assert.equal(thresholdText({ tracking_min_score: 60 }), '门限待核实')
  assert.equal(thresholdText(undefined), '门限待核实')
})

test('weekend query, completed session, delayed quote and signal date stay distinct', () => {
  const dates = trackingDates({ as_of: '2026-12-18 15:00:00', query_date: '2026-12-20',
    signal_date: '2026-12-10', quote_as_of: '2026-12-17T15:00:00' })
  assert.deepEqual(dates, { heading: '最近交易日 12-18 15:00', signal: '2026-12-10', quote: '2026-12-17 15:00', query: '2026-12-20' })
  assert.doesNotMatch(Object.values(dates).join(' '), /今日|收盘/)
  assert.equal(trackingDates({ signal_dates: ['2026-11-13', '2026-11-16'] }).signal, '2026-11-13 至 2026-11-16')
  assert.equal(trackingDates({ as_of: '2026-12-20 15:00:00' }).heading, '交易日待核实')
})

test('empty daily snapshot, filtered list and pending returns have separate actions and samples', () => {
  const report = { data: [], signal_date: '2026-12-18', previous_candidate_date: '2026-12-10', summary: { measured: 0 } }
  const empty = trackingSummary('daily', report, 0)
  assert.equal(empty.message, '该交易日快照没有达标标的')
  assert.equal(empty.action, '查看上一个有记录的日期')
  assert.equal(empty.date, '2026-12-10')
  assert.ok(!empty.showRows && !empty.clear)
  assert.equal(empty.sample, '暂无可统计样本')
  assert.equal(trackingSummary('daily', { ...report, previous_candidate_date: null }, 0).note, '已是最早有记录的日期')
  const pending = { ...report, data: [{}] }
  assert.deepEqual(trackingSummary('daily', pending, 1), { sample: '暂无可统计样本', showRows: true })
  for (const view of ['daily', 'active', 'archive']) {
    const filtered = trackingSummary(view, { ...pending, summary: { measured: 1 } }, 0)
    assert.match(filtered.message, /调整筛选/)
    assert.ok(filtered.clear && !filtered.showRows && !filtered.date && !filtered.sample)
  }
})

test('tracking window includes the signal with right margin at either edge and inside five years', () => {
  for (const signal of [0, 75, 850, 1249]) {
    const rows = Array.from({ length: 1250 }, (_, i) => ({ tracking_signal: i === signal }))
    const { from, to } = trackingWindow(rows, '2026-12-10')
    assert.ok(from >= 0 && from <= signal && to >= signal + 12 && to - from <= 120)
  }
  assert.deepEqual(trackingWindow([], '2026-12-10'), { from: 0, to: 4 })
})

const start = (view, date, requestId = 'one') => ({
  type: 'start', view, key: trackingKey(view, date, date), requestId,
})
const success = (state, request, report = { data: [] }, receivedAt = Date.UTC(2026, 11, 20, 2, 5)) =>
  trackingState(state, { ...request, type: 'success', report, receivedAt })
const fail = (state, request) => trackingState(state, { ...request, type: 'failure', message: '请求超时' })
const display = (state, request) => trackingDisplay(state, request.key, request.view)

test('tracking keeps the same rows while loading and on timeout, with Shanghai read time', () => {
  const first = start('active')
  const report = { data: [{ ts_code: 'example' }], as_of: '2026-12-18', request_id: 'server' }
  const cached = success(trackingState({}, first), first, report)
  const retry = start('active', null, 'two')
  const loading = trackingState(cached, retry)
  assert.equal(display(loading, retry).entry.report, report)
  const failed = display(fail(loading, retry), retry)
  assert.equal(failed.entry.report, report)
  assert.equal(failed.entry.requestId, 'server')
  assert.equal(failed.previous, '当前显示的是上次成功结果，读取时间 2026-12-20 10:05，口径 跟踪中')
  assert.equal(failed.loading, false)
  assert.equal(failed.error, '请求超时')
})

test('tracking never shows another view, cohort, or signal date even before the effect runs', () => {
  for (const view of ['archive', 'daily']) {
    const first = start(view, '2026-12-10')
    const cached = success(trackingState({}, first), first)
    for (const next of [start(view, '2026-12-18'), start('active'), start(view === 'daily' ? 'archive' : 'daily', '2026-12-10')]) {
      assert.equal(display(cached, next).entry, undefined)
      const failed = fail(trackingState(cached, next), next)
      assert.equal(display(failed, next).entry, undefined)
      assert.equal(display(failed, first).error, false)
      assert.ok(display(failed, first).entry)
    }
  }
  assert.equal(trackingKey('daily', 'unused', '12'), trackingKey('daily', null, '12'))
  assert.equal(trackingKey('archive', 'latest', 'unused'), trackingKey('archive', 'latest'))
  assert.notEqual(trackingKey('archive', 'latest'), trackingKey('archive', null))
})

test('tracking failure without cache offers both actions and retry success clears the warning', () => {
  const first = start('active')
  const failed = fail(trackingState({}, first), first)
  assert.deepEqual(display(failed, first).actions, ['重试跟踪', '改看按日复盘'])
  assert.equal(display(failed, first).previous, '')
  const retry = start('active', null, 'two')
  const loading = trackingState(failed, retry)
  assert.equal(success(loading, first), loading)
  const recovered = success(loading, retry, { data: [] }, Date.UTC(2026, 11, 20, 3, 10))
  assert.equal(fail(recovered, first), recovered)
  const result = display(recovered, retry)
  assert.equal(result.entry.readTime, '2026-12-20 11:10')
  assert.equal(result.error, null)
  assert.equal(result.previous, '')
  assert.deepEqual(result.actions, [])
})

test('late episode response cannot replace daily review, including an empty result', () => {
  const first = start('active')
  const daily = start('daily', '', 'two')
  const result = success(trackingState(trackingState({}, first), daily), daily, { dates: [], data: [] })
  assert.equal(success(result, first), result)
  assert.equal(display(result, daily).entry.requestId, 'two')
  assert.equal(display(result, daily).loading, false)
})

test('default queries only seed the explicit date returned by the server', () => {
  for (const view of ['archive', 'daily']) {
    const first = start(view, view === 'archive' ? 'latest' : '')
    const report = view === 'archive' ? { cohort: '2026-12-10' } : { signal_date: '2026-12-10' }
    const cached = success(trackingState({}, first), first, report)
    const same = start(view, '2026-12-10', 'two')
    const failed = fail(trackingState(cached, same), same)
    assert.equal(display(failed, same).entry.report, report)
    assert.equal(display(failed, start(view, '2026-12-11')).entry, undefined)
    const retry = start(view, '2026-12-10', 'three')
    const next = success(trackingState(failed, retry), retry, { ...report, data: [] }, Date.UTC(2026, 11, 20, 4, 30))
    assert.equal(display(next, retry).previous, '')
    assert.equal(display(next, retry).entry.readTime, '2026-12-20 12:30')
    assert.equal(display(next, retry).error, null)
  }
})

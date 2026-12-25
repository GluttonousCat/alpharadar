import test from 'node:test'
import assert from 'node:assert/strict'
import {
  chainDataScope, dataDate, evidenceText, formatAmountCN, memberReportDate, memberShareInfo, nodeCoverageText, nodeDateDiff,
} from './dataDates.js'

test('data dates normalize compact dates and timestamps without timezone shifts', () => {
  for (const value of ['20261217', '2026-12-17', '2026-12-17T23:00:00-08:00', '2026-12-17 15:00:00']) assert.equal(dataDate(value), '2026-12-17')
})
test('missing malformed and impossible dates remain unavailable', () => {
  for (const value of [null, undefined, '', 20261217, 'today', '2026-02-30', '20261301', '2026-12-17junk']) assert.equal(dataDate(value), null)
})
test('member report periods prefer mainbz_end_date then end_date', () => {
  assert.equal(memberReportDate({ mainbz_end_date: '20260630', end_date: '20251231' }), '2026-06-30')
  assert.equal(memberReportDate({ end_date: '2025-12-31' }), '2025-12-31')
})

const market = { as_of: '2026-12-18', window_start: '2026-06-24', benchmark_as_of: '2026-12-18' }
const periods = [{ end_date: '2026-09-30', ann_date: '2026-10-30', members: 5 }]
const metrics = { ...market, trading_days: 120, fin_periods: periods, fin_missing: 0 }
const data_scope = {
  market: { ...market, trading_days_max: 120 },
  financial: { periods, missing: 0 },
  reports: {
    heat: { start: '2026-06-23', end: '2026-12-19' },
    hits: { start: '2025-12-20', end: '2026-12-19' },
    data_start: '2026-08-15', data_end: '2026-12-19',
  },
}
const scope = chainDataScope({ data_scope })

test('mention scope preserves the all-time window and reads the source and deduplication', () => {
  const full = chainDataScope({ data_scope: { chain_mentions: {
    window: null, source_table: 'fin.chain_extract', match_field: 'segment',
    deduplicate_by: 'report_id', account_filtered: false,
  } } })
  assert.equal(full.chainMentions, 'fin.chain_extract（全表，无时间窗口），按环节字段 segment 匹配关键词，按 report_id 去重。')
  assert.match(full.reportsVisibility, /未按账号可见范围过滤/)
  assert.equal(scope.chainMentions, full.chainMentions)
  const dated = chainDataScope({ data_scope: { chain_mentions: {
    window: { start: '20261201', end: 'bad' }, source_table: 'fin.example', deduplicate_by: 'doc_id',
  } } })
  assert.match(dated.chainMentions, /fin\.example（2026-12-01 至 日期待核实）.*按 doc_id 去重/)
})

test('coverage preserves actual zeroes and does not invent missing counts', () => {
  assert.equal(nodeCoverageText({}), '')
  assert.equal(nodeCoverageText({ coverage: {
    members: 3, constituents: 2, trading_days: null, fin_periods: 1, fin_missing: 0,
  } }), '成员 3 家 · 行情成分 2 只 · 有效收益日 未核实 · 成分财报期 1 期 · 缺营收同比 0 家')
})

test('shared dates appear once and inventory is flagged only when heat history is short', () => {
  assert.equal(scope.market, '2026-12-18（区间 2026-06-24 起，120 个交易日）· 基准 2026-12-18')
  assert.equal(scope.financial, '2026-09-30（披露至 2026-10-30）· 覆盖 5 家')
  assert.equal(scope.reports, '热度 2026-06-23 至 2026-12-19 · 成员命中 2025-12-20 至 2026-12-19（库存自 2026-08-15）')
  assert.equal(nodeDateDiff({ metrics }, scope), '')
  const reports = { ...data_scope.reports, data_start: '2026-06-23' }
  assert.doesNotMatch(chainDataScope({ data_scope: { reports } }).reports, /库存自/)
})

test('partial coverage keeps known dates and never borrows a different cutoff', () => {
  const partial = chainDataScope({ data_scope: {
    market: { ...market, benchmark_as_of: null },
    financial: { periods: [{ ...periods[0], ann_date: 'bad' }], missing: 2 },
    reports: { heat: { start: '20260623' }, hits: data_scope.reports.hits },
  } })
  assert.match(partial.market, /基准 日期待核实/)
  assert.equal(partial.financial, '2026-09-30（披露至 日期待核实）· 覆盖 5 家，2 家日期待核实')
  assert.match(partial.reports, /热度 2026-06-23 至 日期待核实/)
  assert.equal(nodeDateDiff({ metrics: null }, scope), '行情与财务：日期待核实')
})

test('only differing market and financial dates are marked on the node', () => {
  const diff = overrides => nodeDateDiff({ metrics: { ...metrics, ...overrides } }, scope)
  assert.equal(diff({ as_of: '20261217', fin_periods: [{ end_date: '20260630', members: 2 }] }),
    '本环节行情截止 2026-12-17 · 本环节财报期 2026-06-30（2 家）')
  assert.equal(diff({ fin_periods: [{ ...periods[0], members: 2 }] }), '')
  assert.equal(diff({ fin_periods: [{ ...periods[0], ann_date: null }] }), '本环节披露至 日期待核实')
  assert.equal(diff({ window_start: '20260625', trading_days: 119, benchmark_as_of: null }),
    '本环节区间起点 2026-06-25 · 本环节基准截止 日期待核实 · 本环节 119 个交易日')
})

test('legacy data without scope never supplies dates from the clock or evidence', () => {
  const legacy = chainDataScope({ generated_at: '20261218', updated_at: '20261218', evidence: '(2026-06-30)' })
  for (const key of ['market', 'financial', 'reports']) assert.equal(legacy[key], '日期待核实')
  assert.equal(nodeDateDiff({ metrics: {} }, legacy), '')
})

test('share information identifies revenue, denominator, units and report period', () => {
  assert.equal(formatAmountCN(1e8), '1.00 亿元')
  assert.equal(formatAmountCN(123456), '12.35 万元')
  assert.equal(formatAmountCN(null), '日期待核实')
  assert.deepEqual(memberShareInfo({
    mainbz_share: 96.1, mainbz_end_date: '20260630', mainbz_sales: 96100000, mainbz_total: 100000000,
  }), {
    share: '96.1%', label: '主营占比 96.1%（报告期 2026-06-30）', period: '报告期 2026-06-30',
    amounts: '匹配收入 9610.00 万元 / 主营合计 1.00 亿元',
  })
})

test('missing member data is not zero and evidence is never parsed', () => {
  assert.deepEqual(memberShareInfo({ mainbz_share: null, evidence: '主营(2026-06-30)' }), {
    share: null, label: '主营占比待核实', amounts: '日期待核实', period: '日期待核实',
  })
  assert.equal(memberShareInfo({ mainbz_share: 25 }).label, '主营占比 25%')
  assert.equal(memberShareInfo({ mainbz_sales: 100, mainbz_total: null }).amounts, '日期待核实')
})

test('copy uses actual segment dates and keeps the visible TSV intact after three lines', () => {
  const node = { name: '服务器', metrics: { ...metrics, as_of: '20261217' } }
  const tsv = '标的\t主营占比\n甲\t96.1%'
  assert.equal(evidenceText('算力', node, scope, tsv), [
    '算力 · 服务器环节', '行情截止：2026-12-17（区间 2026-06-24 起，120 个交易日）· 基准 2026-12-18 · 财报期：' + scope.financial,
    '研报统计：' + scope.reports, '', tsv,
  ].join('\n'))
  assert.match(evidenceText('算力', { name: '服务器' }, scope, tsv), /行情截止：日期待核实 · 财报期：日期待核实/)
})

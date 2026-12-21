import test from 'node:test'
import assert from 'node:assert/strict'
import { benchmarkLabel, isPersonalReport, reportOrigin } from './reportOrigin.js'

const platform = {
  strategy_id: 'dual_volume_release', strategy_version: 'v2.0', execution_version: 'exec-2',
  universe_mode: 'fixed_snapshot', start: '2026-01-05', end: '2026-12-18',
  diagnostics: { group_label: '全池', universe_size: 120, usable_stocks: 110 },
  equity: [{ benchmarks: { '000300.SH': 1 } }],
}
const task = { spec: { name: '个人均线', universe: '000300.SH' }, created_at: '2026-12-18T08:00:00Z' }
const workspace = { ...platform, workspace_spec: task.spec, workspace_version: 'rules-1' }

test('平台冻结报告列出执行版本、研究名单、样本和基准', () => {
  assert.deepEqual(reportOrigin(platform, { personal: false }), {
    source: 'platform',
    sourceLabel: '平台策略研究 · 平台发布的冻结报告，不是你的回测',
    version: 'v2.0 · exec-2',
    range: '2026-01-05 — 2026-12-18',
    pool: '固定名单研究 · 全池 · 样本 120 只 / 可用 110 只',
    benchmark: '沪深300（价格指数，不含分红）',
  })
})

test('个人任务使用冻结股票池、工作台版本和本地提交时间', () => {
  const personal = isPersonalReport('workspace:42', workspace)
  const origin = reportOrigin(workspace, { personal, task })
  assert.equal(origin.source, 'personal')
  assert.equal(origin.sourceLabel, `我的回测 · 工作台任务（个人均线，提交于 ${new Date(task.created_at).toLocaleString('zh-CN')}）`)
  assert.equal(origin.version, 'v2.0 · rules-1')
  assert.equal(origin.pool, '沪深300（排除当前ST及退市简称） · 样本 120 只 / 可用 110 只')
})

test('切回平台或缺少冻结配置时不沿用个人名称、股票池和版本', () => {
  const expected = reportOrigin(platform, { personal: false })
  for (const [id, detail] of [['platform:42', workspace], ['other:workspace:42', workspace], ['workspace:42', platform]]) {
    const personal = isPersonalReport(id, detail)
    assert.equal(personal, false)
    assert.deepEqual(reportOrigin(detail, { personal, task }), expected)
  }
  assert.deepEqual(reportOrigin(platform, { personal: true, task }), expected)
})

test('任务列表缺失时仍显示个人来源，保留未知股票池原值和零样本数', () => {
  const origin = reportOrigin({
    workspace_spec: { universe: 'old_pool' }, strategy_version: 'v1', diagnostics: { usable_stocks: 0 },
  }, { personal: true })
  assert.equal(origin.sourceLabel, '我的回测 · 工作台任务')
  assert.equal(origin.version, 'v1')
  assert.equal(origin.pool, 'old_pool（排除当前ST及退市简称） · 可用 0 只')
})

test('仅已知名单的旧平台报告无额外版本或样本统计时不追加分隔符', () => {
  const origin = reportOrigin({
    ...platform, universe_mode: 'observed_only', execution_version: null, diagnostics: { group_label: '全池' },
  }, { personal: false })
  assert.equal(origin.version, 'v2.0')
  assert.equal(origin.pool, '仅已知名单 · 全池')
})

test('起止日期缺少任一项时样本区间待核实', () => {
  for (const key of ['start', 'end']) {
    assert.equal(reportOrigin({ ...platform, [key]: null }, { personal: false }).range, '待核实')
  }
})

test('两个基准可以出现在不同净值点，按沪深300、中证1000排序', () => {
  assert.equal(benchmarkLabel([{ benchmarks: { '000852.SH': 1 } }, {}, { benchmarks: { '000300.SH': 1 } }]),
    '沪深300、中证1000（价格指数，不含分红）')
})

test('只有一个基准时保留零值，忽略空值', () => {
  assert.equal(benchmarkLabel([{ benchmarks: { '000300.SH': 0, '000852.SH': null } }]), '沪深300（价格指数，不含分红）')
  assert.equal(benchmarkLabel([{ benchmarks: { '000852.SH': 1 } }]), '中证1000（价格指数，不含分红）')
})

test('没有净值、只有空值或其他指数时明确标示未提供基准', () => {
  for (const equity of [undefined, [], [{}], [{ benchmarks: { '000300.SH': null, '000001.SH': 1 } }]]) {
    assert.equal(benchmarkLabel(equity), '未提供基准')
  }
})

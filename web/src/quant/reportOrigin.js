import { reportLabel } from './researchPolicy.js'
import { poolNames } from './workspaceRules.js'

export const mode = (v) => v === 'observed_only' ? '仅已知名单' : '固定名单研究'

export function isPersonalReport(runId, detail) {
  return runId.startsWith('workspace:') && !!detail?.workspace_spec
}

export function benchmarkLabel(equity) {
  const names = []
  if (equity?.some((point) => point.benchmarks?.['000300.SH'] != null)) names.push('沪深300')
  if (equity?.some((point) => point.benchmarks?.['000852.SH'] != null)) names.push('中证1000')
  return names.length ? `${names.join('、')}（价格指数，不含分红）` : '未提供基准'
}

function taskLabel(task) {
  const created = task?.created_at && new Date(task.created_at)
  const time = created && Number.isFinite(created.getTime()) ? created.toLocaleString('zh-CN') : ''
  const parts = [task?.spec?.name, time && `提交于 ${time}`].filter(Boolean)
  return parts.length ? `（${parts.join('，')}）` : ''
}

export function reportOrigin(detail, { personal, task }) {
  const mine = personal && !!detail.workspace_spec
  const universe = detail.workspace_spec?.universe
  const pool = mine
    ? `${poolNames[universe] || universe || '待核实'}（排除当前ST及退市简称）`
    : `${mode(detail.universe_mode)} · ${reportLabel(detail)}`
  const { universe_size: size, usable_stocks: usable } = detail.diagnostics || {}
  const counts = [size != null && `样本 ${size} 只`, usable != null && `可用 ${usable} 只`].filter(Boolean)
  const extraVersion = mine ? detail.workspace_version : detail.execution_version
  return {
    source: mine ? 'personal' : 'platform',
    sourceLabel: mine ? `我的回测 · 工作台任务${taskLabel(task)}` : '平台策略研究 · 平台发布的冻结报告，不是你的回测',
    version: [detail.strategy_version, extraVersion].filter(Boolean).join(' · ') || '待核实',
    range: detail.start && detail.end ? `${detail.start} — ${detail.end}` : '待核实',
    pool: counts.length ? `${pool} · ${counts.join(' / ')}` : pool,
    benchmark: benchmarkLabel(detail.equity),
  }
}

import { memberShareInfo } from './dataDates.js'

const BENCHMARK_NAMES = new Map([['000300.SH', '沪深300']])
const METRIC_REASONS = new Map([
  ['no_constituents', '无成分'],
  ['insufficient_history', '历史不足'],
  ['not_disclosed', '未披露'],
  ['benchmark_missing', '基准缺失'],
  ['load_failed', '加载失败，可重试'],
])

export function metricLabel(node, key) {
  const value = node.metrics?.[key]
  if (Number.isFinite(value)) return `${value > 0 ? '+' : ''}${value}%`
  const reason = node.metrics?.reasons?.[key] ?? node.metrics_state
  return `—（${METRIC_REASONS.get(reason) ?? '未核实'}）`
}

export function reportCountLabel(value) {
  return Number.isFinite(value) ? `${value} 篇` : '—（未核实）'
}

export function chainMentionValue(node) {
  const { chain_mentions: value, chain_mentions_state: state } = node
  if (!Number.isFinite(value)) return null
  // Legacy responses also used zero when the extract query failed.
  return state === 'ok' || (state == null && value > 0) ? value : null
}

export function chainMentionLabel(node, inTable = false) {
  const value = chainMentionValue(node)
  if (value !== null) return reportCountLabel(value)
  const reason = node.chain_mentions_state === 'load_failed' ? '加载失败'
    : node.chain_mentions_state === 'unavailable' ? '暂不可用' : '未核实'
  return inTable ? `—（${reason}）` : reason
}

export function benchmarkLabel(code) {
  const name = BENCHMARK_NAMES.get(code)
  return name ? `${name}（${code}）` : code || '未提供'
}

export function associationLabel({ strong_count, medium_count }) {
  if (!Number.isFinite(strong_count) || !Number.isFinite(medium_count)) return '关联度 待核实'
  return `关联度 强 ${strong_count} 家、中 ${medium_count} 家`
}

export function askLabel(member, nodeName, info = memberShareInfo(member)) {
  return `追问${member.name}的位置和最新观点（${member.ts_code}，${nodeName}环节，${info.label}）`
}

export function marketLabel(member, nodeName, info = memberShareInfo(member)) {
  return `在行情中查看${member.name}（${nodeName}环节，${info.label}）`
}

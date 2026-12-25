import { memberShareInfo } from './dataDates.js'

const BENCHMARK_NAMES = new Map([['000300.SH', '沪深300']])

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

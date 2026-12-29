import { thresholdText } from './trackingState.js'

export function thresholdLabel(rule, options = {}) {
  if (rule?.label) return thresholdText(rule, { requireOperator: false })
  if (options.number == null) return '门槛待核实（比较符以发布快照为准）'
  return `门槛 ${options.number} 分（比较符以发布快照为准）`
}

import { memberShareInfo } from './dataDates.js'

export function askLabel(member, nodeName, info = memberShareInfo(member)) {
  return `追问${member.name}的位置和最新观点（${member.ts_code}，${nodeName}环节，${info.label}）`
}

export function marketLabel(member, nodeName, info = memberShareInfo(member)) {
  return `在行情中查看${member.name}（${nodeName}环节，${info.label}）`
}

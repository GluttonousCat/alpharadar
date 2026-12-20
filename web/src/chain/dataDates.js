// Preserve the supplied calendar date: no timezone conversion, evidence parsing or clock fallback.
export function dataDate(value) {
  if (typeof value !== 'string') return null
  const match = /^(\d{4})-?(\d{2})-?(\d{2})(?=$|[T ])/.exec(value.trim())
  if (!match) return null
  const [, year, month, day] = match
  const date = `${year}-${month}-${day}`
  const parsed = new Date(`${date}T00:00:00Z`)
  return Number.isFinite(parsed.getTime()) && parsed.toISOString().slice(0, 10) === date ? date : null
}

export function nodeDataDates(node) {
  return {
    metrics: dataDate(node.metrics?.as_of) || dataDate(node.as_of) || '接口未返回',
    reports: dataDate(node.report_heat_as_of) || '接口未返回',
  }
}

export const memberReportDate = (member) => dataDate(member.mainbz_end_date) || dataDate(member.end_date)

export function memberDataDates(members = []) {
  const hasPeriods = members.some((member) => memberReportDate(member))
  return {
    // Keep each date attached to its member; do not turn heterogeneous periods into one as_of.
    text: hasPeriods ? members.map((member) => `${member.name || member.ts_code} ${memberReportDate(member) || '接口未返回'}`).join('；') : '接口未返回',
    note: hasPeriods ? '以上为各成员主营报告期，不代表行情日期' : '主营报告期见证据括号日期',
  }
}

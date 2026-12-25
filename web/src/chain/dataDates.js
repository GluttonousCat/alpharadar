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

export const DATE_PENDING = '日期待核实'
const showDate = value => dataDate(value) || DATE_PENDING
export const memberReportDate = (member) => dataDate(member.mainbz_end_date) || dataDate(member.end_date)

function marketText(market) {
  if (!market) return DATE_PENDING
  const days = market.trading_days_max ?? market.trading_days
  return `${showDate(market.as_of)}（区间 ${showDate(market.window_start)} 起，${days == null ? DATE_PENDING : `${days} 个交易日`}）· 基准 ${showDate(market.benchmark_as_of)}`
}

function financialText(periods, missing) {
  const latest = periods?.[0]
  const coverage = latest ? `${showDate(latest.end_date)}（披露至 ${showDate(latest.ann_date)}）· 覆盖 ${latest.members ?? '—'} 家` : DATE_PENDING
  return missing > 0 ? `${coverage}，${missing} 家${DATE_PENDING}` : coverage
}

function reportsText(reports) {
  if (!reports) return DATE_PENDING
  const { heat, hits } = reports
  const start = dataDate(reports.data_start)
  const heatStart = dataDate(heat?.start)
  const inventory = !start || (heatStart && start > heatStart) ? `（库存自 ${start || DATE_PENDING}）` : ''
  return `热度 ${heatStart || DATE_PENDING} 至 ${showDate(heat?.end)} · 成员命中 ${showDate(hits?.start)} 至 ${showDate(hits?.end)}${inventory}`
}

export function chainDataScope(data) {
  const raw = data?.data_scope
  const {
    source_table = 'fin.chain_extract', match_field = 'segment',
    deduplicate_by = 'report_id', window = null, account_filtered = false,
  } = raw?.chain_mentions ?? {}
  const mentionWindow = window === null
    ? '全表，无时间窗口'
    : `${showDate(window.start)} 至 ${showDate(window.end)}`
  return {
    raw,
    market: marketText(raw?.market),
    financial: financialText(raw?.financial?.periods, raw?.financial?.missing),
    reports: reportsText(raw?.reports),
    chainMentions: `${source_table}（${mentionWindow}），按环节字段 ${match_field} 匹配关键词，按 ${deduplicate_by} 去重。`,
    reportsVisibility: account_filtered
      ? '180 天内研报与近一年研报按平台库存统计，环节提及按账号可见范围过滤。'
      : '三个数字均按平台研报库存统计，未按账号可见范围过滤。',
  }
}

export function nodeCoverageText(node) {
  if (!node.coverage) return ''
  const { members, constituents, trading_days, fin_periods, fin_missing } = node.coverage
  const count = (value, unit) => Number.isFinite(value) ? `${value} ${unit}` : '未核实'
  return `成员 ${count(members, '家')} · 行情成分 ${count(constituents, '只')} · 有效收益日 ${count(trading_days, '天')} · 成分财报期 ${count(fin_periods, '期')} · 缺营收同比 ${count(fin_missing, '家')}`
}

export function nodeDateDiff(node, scope) {
  const m = node.metrics
  if (!m) return '行情与财务：日期待核实'
  if (!scope.raw) return ''
  const { market, financial } = scope.raw
  const notes = []
  for (const [key, label] of [['as_of', '行情截止'], ['window_start', '区间起点'], ['benchmark_as_of', '基准截止']]) {
    if (dataDate(m[key]) !== dataDate(market?.[key])) notes.push(`本环节${label} ${showDate(m[key])}`)
  }
  if (m.trading_days !== market?.trading_days_max) {
    notes.push(m.trading_days == null ? `本环节交易日数${DATE_PENDING}` : `本环节 ${m.trading_days} 个交易日`)
  }
  const latest = financial?.periods?.[0]
  if (!m.fin_periods?.length && latest) notes.push(`本环节财报期${DATE_PENDING}`)
  for (const period of m.fin_periods || []) {
    if (dataDate(period.end_date) !== dataDate(latest?.end_date)) {
      notes.push(`本环节财报期 ${showDate(period.end_date)}（${period.members ?? '—'} 家）`)
    } else if (dataDate(period.ann_date) !== dataDate(latest?.ann_date)) {
      notes.push(`本环节披露至 ${showDate(period.ann_date)}`)
    }
  }
  if (m.fin_missing > 0 && m.fin_missing !== financial?.missing) {
    notes.push(`本环节 ${m.fin_missing} 家财报${DATE_PENDING}`)
  }
  return notes.join(' · ')
}

export function formatAmountCN(value) {
  if (!Number.isFinite(value)) return DATE_PENDING
  return value >= 1e8 ? `${(value / 1e8).toFixed(2)} 亿元` : `${(value / 1e4).toFixed(2)} 万元`
}

export function memberShareInfo(member) {
  const date = memberReportDate(member)
  const share = Number.isFinite(member.mainbz_share) ? `${member.mainbz_share}%` : null
  const amounts = Number.isFinite(member.mainbz_sales) && member.mainbz_total > 0 && Number.isFinite(member.mainbz_total)
    ? `匹配收入 ${formatAmountCN(member.mainbz_sales)} / 主营合计 ${formatAmountCN(member.mainbz_total)}`
    : DATE_PENDING
  return {
    share, amounts, period: date ? `报告期 ${date}` : DATE_PENDING,
    label: share ? `主营占比 ${share}${date ? `（报告期 ${date}）` : ''}` : '主营占比待核实',
  }
}

export function evidenceText(chainName, node, scope, tsv) {
  const m = scope.raw && node.metrics
  return [
    `${chainName} · ${node.name}环节`,
    `行情截止：${marketText(m)} · 财报期：${financialText(m?.fin_periods, m?.fin_missing)}`,
    `研报统计：${scope.reports}`,
    '', tsv,
  ].join('\n')
}

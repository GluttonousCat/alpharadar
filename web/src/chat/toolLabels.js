// Friendly business action names for agent tool calls.
// Source: ToolSpec registrations under harness/mcp/tools/*.py (see harness/mcp/README.md).
// Unknown tool names fall back to the raw name so new tools still render readably.
export const TOOL_LABELS = {
  // entity
  resolve_stock: '解析股票实体',
  get_schema: '查询数据字典',
  trading_calendar: '查询交易日历',
  query_top_holders: '查询十大股东',
  query_industry: '查询行业归属',
  query_share_structure: '查询股本结构',
  get_session_history: '读取会话历史',
  make_table: '生成数据表',
  // financial
  query_intraday: '查询分钟行情',
  query_financials: '查询财务数据',
  query_main_business: '查询主营构成',
  valuation_percentile: '查询估值分位',
  query_dividend: '查询分红记录',
  query_audit_opinion: '查询审计意见',
  disclosure_calendar: '查询披露日程',
  analyze_cashflow: '分析现金流',
  dupont_analysis: '杜邦分析',
  // reports
  search_reports: '检索研报',
  read_report: '读取研报',
  get_forecasts: '查询盈利预测',
  fetch_annual_report: '下载定期报告',
  extract_document: '提取文档内容',
  extract_pdf_tables: '提取 PDF 表格',
  summarize_sell_side: '汇总卖方观点',
  // annual
  get_annual_document: '读取年报',
  search_annual_sections: '检索年报小节',
  // chain / alpha
  list_chains: '查看产业链清单',
  analyze_chain: '分析产业链',
  forge_chain: '生成产业链模板',
  analyze_alpha: '分析预期差',
  industry_peers: '查询同业公司',
  // risk
  detect_financial_risk: '财务风险排雷',
  verify_forecasts: '校验券商预测',
  // content
  build_company_profile: '生成公司画像',
  write_article: '撰写公众号文章',
  // harness
  escalate_to_full_agent: '转交主 Agent 处理',
}

export function toolLabel(name) {
  return (name && TOOL_LABELS[name]) || name || ''
}

const TOOL_STAGE = /^调用\s+([A-Za-z0-9_]+)\(([\s\S]*)\)…?$/

// Backend stage frames look like "调用 <tool>(<args>)…" (harness/loop.py); parse the tool name.
export function parseToolStage(message) {
  const m = TOOL_STAGE.exec(message || '')
  return m ? { tool: m[1], args: m[2] } : null
}

// View model for one step row: business action label + row count; raw tool name and
// elapsed milliseconds stay in the tooltip so the primary line stays readable.
export function toolStepView(stage) {
  if (!stage) return null
  const parsed = parseToolStage(stage.message)
  const tool = stage.tool || (parsed && parsed.tool)
  if (!tool) return null
  const legacyMs = /^(\d+)ms/.exec(stage.meta || '')
  const elapsed = stage.elapsedMs ?? (legacyMs ? Number(legacyMs[1]) : null)
  let meta = ''
  if (stage.failed) meta = '失败'
  else if (stage.rows != null) meta = stage.rows ? `${stage.rows} 行` : ''
  else {
    // Legacy stored stages only kept a formatted "120ms · 35行" meta string.
    const rows = /(\d+)\s*行/.exec(stage.meta || '')
    if (rows) meta = `${rows[1]} 行`
  }
  const title = `${stage.message || tool}${elapsed != null ? ` · ${elapsed}ms` : ''}`
  return { label: toolLabel(tool), meta, title }
}

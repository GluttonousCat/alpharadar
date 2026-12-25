import { useEffect, useEffectEvent, useId, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import NavIcon from './components/NavIcon'
import useDialog from './components/useDialog'
import { readLink, writeLink } from './lib/deepLink'
import { frameBatcher } from './lib/frameBatch'
import { applyAnalysisEvent } from './reports/analysisEvents'
import { acceptEvent, beginAttempt } from './reports/streamRecovery'
import { platformApi } from './platformApi'
import { previewQuestion, takePending } from './lib/storage'
import { reportSource } from './chat/runState'
import { claimSections, insightTitles } from './reports/claimSections'
import SourceQuote from './reports/SourceQuote'
import StructuredForecast from './reports/StructuredForecast'
import TableCopy from './components/TableCopy'
import { columnClass } from './components/tableData'
import { hasStructuredForecast } from './reports/structureTables'
import './reports/reports.css'

const REPORTS_THEME = 'alpha:reports-theme'

const ANALYSIS_LABEL = { done: '已分析', failed: '失败', none: '未分析' }
const STATUS_LABEL = { all: '全部状态', done: ANALYSIS_LABEL.done, pending: ANALYSIS_LABEL.none, failed: ANALYSIS_LABEL.failed }
const DATE_LABEL = { publish: '发布日期', created: '入库日' }
const INITIAL_FILTERS = {
  keyword: '', ts_code: '', analysis: 'all', market: 'all',
  org: '', industry: '', date_basis: 'publish', date_from: '', date_to: '',
}

function normalizeFilters(filters) {
  return { ...filters, keyword: filters.keyword.trim(), ts_code: filters.ts_code.trim().toUpperCase(), org: filters.org.trim() }
}

function localDate(date) {
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  return `${date.getFullYear()}-${month}-${day}`
}

function dateFilterLabel(filters) {
  const { date_basis, date_from, date_to } = filters
  const label = DATE_LABEL[date_basis]
  if (date_from && date_to) return `${label} ${date_from} 至 ${date_to}`
  if (date_from) return `${label} 自 ${date_from} 起`
  if (date_to) return `${label} 截至 ${date_to}`
  return date_basis === 'created' ? label : ''
}

function sourceLabel(row) {
  return `${row.source || '来源未知'} · ${row.report_type || '类型未知'}`
}

function pagesLabel(row) {
  return row.page_count > 0 ? `${row.page_count} 页` : '未解析'
}

function reportSubjects(row) {
  const symbols = Array.isArray(row.symbols) ? row.symbols : (row.symbols || '').split(',')
  const industryReport = row.market?.trim() === '行业' || row.report_type?.includes('行业')
  return {
    topic: row.target?.trim() || '未标注主题',
    securities: row.ts_code?.trim() || symbols.map(symbol => symbol?.trim()).filter(Boolean).join('、') ||
      (industryReport ? '行业报告' : '证券待识别'),
  }
}

function reportRowState(row) {
  const done = row.analysis_status === 'done'
  const failed = row.analysis_status === 'failed'
  const noModel = row.analysis_status === 'no_llm'
  const org = row.org_name?.trim()
  let note = done || org ? '' : '待提取机构'
  if (noModel) note = '未配置分析模型，暂不能分析'
  if (failed) note = 'AI 分析失败，可重试'
  if (row.extraction_status === 'failed') note = '提取失败，可重新分析'
  return { done, org, note, analysisAction: done || noModel ? null : failed ? '重试分析' : 'AI 分析' }
}

function ReportRowDownload({ reportId }) {
  const [downloading, setDownloading] = useState(false)
  const [error, setError] = useState('')

  async function download(event) {
    event.stopPropagation()
    setDownloading(true)
    setError('')
    try {
      await platformApi.downloadReport(reportId)
    } catch (e) {
      setError(e.message || '原件暂不可用')
    } finally {
      setDownloading(false)
    }
  }

  return <>
    <button type="button" className="btn ghost sm" disabled={downloading} onClick={download}>
      {downloading ? '下载中…' : '下载原件'}
    </button>
    {error && <div role="alert" className="ai-error">原文下载失败，点击「下载原件」重试。{error}</div>}
  </>
}

function identity(row) {
  return `#${row.report_id} · ${row.org_name?.trim() || '机构未标注'} · ${row.publish_date || '日期未知'}`
}

function EditionComparison({ row, onClose }) {
  const dialog = useDialog(true, onClose)
  return <dialog className="modal report-modal" ref={dialog} aria-label={`对比疑似同版研报 ${identity(row)}`}>
    <div className="modal-head">
      <h2>{row.title}</h2>
      <button className="modal-close" onClick={onClose} aria-label={`关闭对比 ${identity(row)}`}><NavIcon name="close" /></button>
    </div>
    <p className="dim">标题与发布日期相同，文件可能不同。每份原件和分析均单独保留。</p>
    <div style={{ display: 'grid', gridAutoFlow: 'column', gridAutoColumns: 'minmax(45%, 1fr)', gap: 12, overflowX: 'auto' }}
      tabIndex={0} role="region" aria-label="同名研报对比">
      {[row, ...row.same_editions].map(item => <div key={item.report_id} style={{ overflowWrap: 'anywhere' }}>
        <strong>#{item.report_id}</strong>
        <div>{item.org_name?.trim() || '机构未标注'}</div>
        <div>{item.publish_date}</div>
        <div>{sourceLabel(item)}</div>
        <div>{pagesLabel(item)}</div>
        <div>{item.file_size == null ? '大小未知' : `${Number(item.file_size).toLocaleString()} 字节`}</div>
      </div>)}
    </div>
  </dialog>
}

function onEnter(event, submit) {
  if (event.key !== 'Enter' || event.nativeEvent.isComposing || event.keyCode === 229) return
  event.preventDefault()
  submit()
}
const MARKET_LABEL = { A股: 'A股', H股: 'H股', 台股: 'TW股', TW股: 'TW股', 日股: '日股', 韩股: '韩股', 美股: '美股', 欧洲股: '欧洲股', 东南亚股: '东南亚股', 宏观: '宏观', 商品: '商品', 行业: '行业', 其他: '其他' }
const METRIC_LABEL = {
  revenue: '营业收入', net_profit: '净利润', eps: 'EPS',
  roe: 'ROE', target_price: '目标价', gross_margin: '毛利率',
}

const EVIDENCE_LABEL = {
  driver: '逻辑与假设', catalyst: '催化因素', valuation: '估值依据',
  revision: '预期调整', risk: '风险', industry: '行业观察',
}

const MATERIAL_LABEL = { original: '研报原文', commentary: '二手解读', unknown: '材料性质待核实' }
const SPEAKER_LABEL = { broker: '券商', management: '公司管理层', survey: '调查受访者', third_party: '第三方', unknown: '发言主体待核实' }
const STANCE_LABEL = { observation: '观察', expectation: '预期', conditional: '条件判断', risk: '风险提示', unknown: '语气待核实' }

function parseAnalysis(raw) {
  try {
    const parsed = typeof raw === 'string' ? JSON.parse(raw) : raw
    return parsed && typeof parsed === 'object' && !Array.isArray(parsed) ? parsed : null
  } catch {
    return null
  }
}

function ClaimLabels({ entry, commentary }) {
  const speaker = SPEAKER_LABEL[entry.attribution] || SPEAKER_LABEL.unknown
  const stance = STANCE_LABEL[entry.stance] || STANCE_LABEL.unknown
  return <div className="claim-labels">{commentary ? '材料转述 · ' : ''}{speaker} · {stance}</div>
}

function ClaimSection({ title, entries, featured, attributed, commentary }) {
  return (
    <section className="research-insights">
      <h3>{title}</h3>
      <ul>
        {entries.map((entry, i) => {
          const verbatim = attributed && entry.statement === entry.source?.quote
          const attributes = [
            ['涉及对象', entry.subject], ['观察指标', entry.indicator],
            ['条件', entry.condition], ['时间范围', entry.horizon],
          ].filter(([, value]) => typeof value === 'string' && value.trim())
          return (
            <li key={i}>
              {attributed && <ClaimLabels entry={entry} commentary={commentary} />}
              {!verbatim && <p>{attributed && <span className="dim">中文转述 · </span>}{entry.statement}</p>}
              {attributes.length > 0 && (
                <dl>
                  {attributes.map(([label, value]) => (
                    <div key={label}><dt>{label}</dt><dd>{value}</dd></div>
                  ))}
                </dl>
              )}
              <SourceQuote source={entry.source} label={commentary ? '解读材料摘录' : '原文摘录'} expanded={featured || verbatim} />
            </li>
          )
        })}
      </ul>
    </section>
  )
}

function AnalysisOverview({ data }) {
  if (!data) return null
  const { coverage } = data
  const materialLabel = MATERIAL_LABEL[data.material_type]
  const commentary = data.material_type === 'commentary'
  const attributed = Number(data.analysis_version) >= 4
  const sections = attributed ? claimSections(data) : []
  const showRating = typeof data.rating === 'string' && data.rating && data.rating !== '无' &&
    (!attributed || Boolean(data.rating_source?.quote))
  const keyPoints = Array.isArray(data.key_points) ? data.key_points.filter(point => typeof point === 'string') : []
  const risks = Array.isArray(data.risks) ? data.risks.filter(risk => typeof risk === 'string') : []
  return (
    <div className="ai-result">
      {(materialLabel || showRating) && (
        <div className="report-meta">
          {materialLabel && <strong>{materialLabel}</strong>}
          {showRating && (
            <span className="badge accent">{commentary ? '材料转述评级' : '材料所列评级'} · {data.rating}</span>
          )}
        </div>
      )}
      {commentary && <p className="report-attribution">下列判断和预测来自这份解读材料的转述，展开出处可核对材料中的表述。</p>}
      {!attributed && <p className="report-attribution">历史分析尚未逐条标注发言人和语气，可重新分析后对照引文。</p>}
      {materialLabel && data.material_source && <SourceQuote source={data.material_source} label="材料署名依据" />}
      {showRating && data.rating_source && <SourceQuote source={data.rating_source} label={commentary ? '转述评级出处' : '评级出处'} />}
      {coverage && (
        <p className="dim">
          已分析 {coverage.analyzed_segments}/{coverage.segment_count} 个正文片段
          {coverage.page_count ? ` · PDF 共 ${coverage.page_count} 页` : ''}
          {coverage.partial && ' · 正文覆盖不完整'}
          {coverage.missing_pages?.length > 0 && ` · 缺少 ${coverage.missing_pages.length} 页`}
          {coverage.rejected_forecasts > 0 && ` · ${coverage.rejected_forecasts} 条预测未通过出处核对`}
          {coverage.forecast_conflicts > 0 && ` · ${coverage.forecast_conflicts} 组预测口径冲突`}
          {coverage.rejected_evidence > 0 && ` · ${coverage.rejected_evidence} 条研究依据未通过核对`}
          {coverage.rejected_insights > 0 && ` · ${coverage.rejected_insights} 条研究判断的条件或字段未通过核对`}
        </p>
      )}
      {attributed && !sections.length && <p className="dim">本次分析没有可逐条对照原文的观点。</p>}
      {sections.map(section => (
        <ClaimSection key={section.title} {...section} commentary={commentary} attributed />
      ))}
      {attributed && Array.isArray(data.forecast_excerpts) && data.forecast_excerpts.length > 0 && (
        <details className="report-evidence">
          <summary>待核实预测口径的原文 · {data.forecast_excerpts.length} 条</summary>
          {data.forecast_excerpts.map((source, i) => <SourceQuote key={i} source={source} expanded />)}
        </details>
      )}
      {!attributed && typeof data.core_view === 'string' && data.core_view && <p className="ai-coreview">{data.core_view}</p>}
      {!attributed && keyPoints.length > 0 && (
        <ul className="ai-keypoints">
          {keyPoints.map((point, i) => <li key={i}>{point}</li>)}
        </ul>
      )}
      {!attributed && Object.entries(insightTitles).map(([group, title]) => {
        const entries = data.research_insights?.[group]
        return Array.isArray(entries) && entries.length > 0 &&
          <ClaimSection key={group} title={title} entries={entries.filter(entry => typeof entry?.statement === 'string')} commentary={commentary} />
      })}
      {!attributed && risks.length > 0 && (
        <>
          <div className="panel-title">风险提示</div>
          <ul className="ai-keypoints">{risks.map((risk, i) => <li key={i}>{risk}</li>)}</ul>
        </>
      )}
      {!attributed && Array.isArray(data.evidence) && data.evidence.length > 0 && (
        <details className="report-evidence">
          <summary>研究依据 · {data.evidence.length} 条</summary>
          <ul className="ai-keypoints">
            {data.evidence.map((note, i) => (
              <li key={i}>
                <strong>{EVIDENCE_LABEL[note.kind]} · </strong>{note.statement}
                <SourceQuote source={note.source} />
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  )
}

function ForecastTable({ forecasts, materialType, analysisVersion }) {
  const titleId = useId()
  const tableRef = useRef(null)
  if (!forecasts?.length) return null
  const showSymbols = forecasts.some(forecast => forecast.ts_code || forecast.symbol)
  const columns = [
    ...(showSymbols ? [{ label: '标的', value: f => f.ts_code || f.symbol }] : []),
    { label: '指标', value: f => METRIC_LABEL[f.metric] || f.metric },
    { label: '期间', value: f => f.period === 'NA' ? null : f.period || null, dim: true },
    { label: '预测值', value: f => f.value },
    { label: '单位', value: f => f.unit || null, dim: true },
  ].map(col => ({ ...col, align: columnClass(forecasts.map(col.value), col.label === '标的' ? 'code' : col.label) }))
  return (
    <div className="forecast-box data-table-scroll" tabIndex={0} role="region" aria-labelledby={titleId}>
      <div className="panel-title" id={titleId}>
        {materialType === 'commentary' ? '解读材料转述的预测与目标价' : '盈利预测与目标价'}
      </div>
      <TableCopy tableRef={tableRef} />
      <table ref={tableRef} className="grid data-table" aria-labelledby={titleId}>
        <thead><tr>{columns.map(col => <th scope="col" key={col.label} className={col.align}>{col.label}</th>)}<th scope="col">预测依据</th></tr></thead>
        <tbody>
          {forecasts.map((forecast, i) => (
            <tr key={i}>
              {columns.map(col => (
                <td key={col.label} className={[col.dim && 'dim', col.align].filter(Boolean).join(' ')}>
                  {col.value(forecast) ?? '—'}
                </td>
              ))}
              <td className="dim">
                {analysisVersion >= 4 && <ClaimLabels entry={forecast} commentary={materialType === 'commentary'} />}
                {forecast.raw_text || '—'}
                {forecast.header_source && <SourceQuote source={forecast.header_source} label="预测期表头" />}
                <SourceQuote source={forecast.source} label={materialType === 'commentary' ? '解读材料摘录' : '预测出处'} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function detailForecasts(detail) {
  return detail.analysis?.analysis_version >= 2 ? detail.analysis.forecasts : detail.forecasts?.map(f => ({
    ts_code: f.ts_code, symbol: f.symbol,
    metric: f.forecast_type, period: f.forecast_period,
    value: f.forecast_value, unit: f.forecast_unit, raw_text: f.raw_text,
  }))
}

function DetailForecast({ detail, forecasts = detailForecasts(detail), structured = hasStructuredForecast(detail.structure) }) {
  const { analysis, structure } = detail
  const legacy = <ForecastTable forecasts={forecasts} analysisVersion={analysis?.analysis_version} materialType={analysis?.material_type} />
  return structured ? (
    <StructuredForecast structure={structure} legacyCount={forecasts?.length ?? 0}>
      {legacy}
    </StructuredForecast>
  ) : legacy
}

function ReportDetailContent({ detail, dialogRef, busy, onDownload, onAnalyze }) {
  const { topic, securities } = reportSubjects(detail)
  const forecasts = detailForecasts(detail)
  const structured = hasStructuredForecast(detail.structure)
  const showForecast = structured || forecasts?.length > 0
  const firstSectionId = useId()
  const sections = [
    detail.analysis && [`${firstSectionId}-analysis`, '分析概览'],
    showForecast && [`${firstSectionId}-forecast`, '盈利预测'],
    detail.content_text?.trim() && [`${firstSectionId}-text`, '正文节选'],
  ].filter(Boolean)
  const toolbarRef = useRef(null)

  function jumpToSection(id) {
    const dialog = dialogRef.current
    const section = document.getElementById(id)
    const toolbar = toolbarRef.current
    dialog.scrollTop += section.getBoundingClientRect().top - toolbar.getBoundingClientRect().bottom
  }

  return <>
    <div className="report-detail-toolbar" ref={toolbarRef}>
      {sections.length > 0 && <nav className="report-sections" aria-label="研报章节">
        {sections.map(([id, label]) => <button key={id} type="button" className="btn ghost sm"
          aria-controls={id} onClick={() => jumpToSection(id)}>{label}</button>)}
      </nav>}
      <button type="button" className="btn ghost sm report-original" disabled={!detail.file_path || detail.downloading}
        onClick={onDownload}>
        {!detail.file_path ? '原件暂不可用' : detail.downloading ? '下载中…' : '下载原文'}
      </button>
    </div>
    <div className="report-detail-actions">
      <dl className="report-subjects">
        <div><dt>研究主题</dt><dd>{topic}</dd></div>
        <div><dt>覆盖证券</dt><dd>{securities}</dd></div>
      </dl>
      <button type="button" className="btn ghost sm" disabled={busy} onClick={onAnalyze}>
        {detail.analysis_status === 'done' ? '重新分析' : 'AI 分析'}
      </button>
    </div>
    {detail.downloadError && <div role="alert" className="ai-error">原文下载失败，点击「下载原文」重试。{detail.downloadError}</div>}
    <div className="report-meta">
      <span>{identity(detail)}</span>
      <span>{detail.author || '未知作者'}</span>
      <span className="badge accent">{detail.report_type || '研报'}</span>
      {detail.market && <span className="badge">{MARKET_LABEL[detail.market] || detail.market}</span>}
      {detail.analysis_status === 'done' && <span className="badge violet">已 AI 分析</span>}
    </div>
    {detail.file_name && <div className="report-filename">原始文件 · {detail.file_name}</div>}

    {detail.analysis && <div id={`${firstSectionId}-analysis`}><AnalysisOverview data={detail.analysis} /></div>}
    {showForecast && <div id={`${firstSectionId}-forecast`}>
      <DetailForecast detail={detail} forecasts={forecasts} structured={structured} />
    </div>}
    <div className="report-text" id={`${firstSectionId}-text`}>
      <div className="panel-title">研报正文节选</div>
      <pre>{detail.content_text || '(无文本内容)'}</pre>
    </div>
  </>
}

export function CitationDetail({ row, page, quote, onClose }) {
  const dialog = useDialog(true, onClose)
  const [detail, setDetail] = useState(null)
  const [error, setError] = useState('')
  const title = row.title || `研报 #${row.report_id}`
  const excerpt = detail?.page_excerpt || detail?.content_text
  const matchedQuote = quote && excerpt?.includes(quote)
  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    platformApi.reportDetail(row.report_id, { signal, citationPage: page }).then(data => {
      if (signal.aborted) return
      if (data.report_id !== row.report_id) throw new Error('返回的研报编号与引用不符')
      setDetail({ ...data, analysis: parseAnalysis(data.analysis_json) })
    }).catch(e => { if (!signal.aborted) setError(e.message) })
    return () => controller.abort()
  }, [row.report_id, page])

  return createPortal(<dialog className="modal report-modal" ref={dialog} aria-label={`${title} · ${identity(row)}`}>
    <div className="modal-head">
      <h2>{title}</h2>
      <button className="modal-close" onClick={onClose} aria-label={`关闭详情 ${identity(row)}`}><NavIcon name="close" /></button>
    </div>
    <div className="report-meta">{identity(row)} · {sourceLabel(row)} · {pagesLabel(row)}</div>
    {error && <div role="alert" className="ai-error">{error}</div>}
    {!detail && !error && <div role="status">加载研报…</div>}
    {detail && <>
      <div className="report-text">
        {matchedQuote && <><h3>与正文一致的摘录</h3><pre>{quote}</pre></>}
        {!detail.page_excerpt && !matchedQuote && <p>未定位到摘录，请核对研报原文。</p>}
        {excerpt && <>
          <h3>{detail.page_excerpt ? `引用所指的第 ${page} 页` : '研报正文节选'}</h3>
          <pre>{excerpt}</pre>
        </>}
      </div>
      {row.has_file && <button className="btn ghost sm" aria-label={`下载原件 ${identity(row)}`}
        onClick={() => platformApi.downloadReport(row.report_id).catch(e => setError(e.message))}>下载原件</button>}
      <AnalysisOverview data={detail.analysis} />
      <DetailForecast detail={detail} />
    </>}
  </dialog>, document.body)
}

function UnclassifiedReports({ preview, openDetail }) {
  const [expanded, setExpanded] = useState(false)
  const listId = useId()
  if (!preview) return null

  const { count, rows } = preview
  return <div className="report-unclassified">
    <div className="report-unclassified-heading">
      <span>还有 {count} 篇市场待识别，未计入当前筛选结果</span>
      <button type="button" className="report-reset" aria-expanded={expanded} aria-controls={listId}
        onClick={() => setExpanded(value => !value)}>{expanded ? '收起待核实' : '查看待核实'}</button>
    </div>
    <div id={listId} role="region" aria-label="市场待识别记录" hidden={!expanded}>
      <div>这些记录尚未识别市场，不会被归入任何市场</div>
      {rows.map(row => {
        const title = row.title?.trim() || row.file_name || '未命名研报'
        return <button key={row.report_id} type="button" className="report-unclassified-row"
          aria-haspopup="dialog" onClick={event => {
            event.currentTarget.focus({ preventScroll: true })
            openDetail(row.report_id, title)
          }}>
          <span>#{row.report_id} ·</span>
          <span className="report-unclassified-title" title={title}>{title}</span>
          <span>· {row.publish_date || '日期未知'}</span>
        </button>
      })}
      {count > rows.length && <div>仅显示前 20 条，共 {count} 篇</div>}
    </div>
  </div>
}

// Reports center: Zhixingqiu (知识星球) report library + LLM extraction results
export default function Reports({ visible = true }) {
  const [items, setItems] = useState([])
  const [unclassified, setUnclassified] = useState(null)
  const [total, setTotal] = useState(0)
  const [page, setPage] = useState(1)
  const [comparison, setComparison] = useState(null)
  const [matchMode, setMatchMode] = useState(null)
  const [filters, setFilters] = useState(INITIAL_FILTERS)
  const [draft, setDraft] = useState(INITIAL_FILTERS)
  const [statusCounts, setStatusCounts] = useState(null)
  const [loadIndustries, setLoadIndustries] = useState(false)
  const [industryOptions, setIndustryOptions] = useState(null)
  const { analysis, market } = filters
  const normalizedDraft = normalizeFilters(draft)
  const draftCount = Object.keys(INITIAL_FILTERS).filter(key => normalizedDraft[key] !== filters[key]).length
  const invalidRange = Boolean(draft.date_from && draft.date_to && draft.date_from > draft.date_to)
  const dateLabel = dateFilterLabel(filters)
  const applied = [
    filters.keyword && { keys: ['keyword'], label: (matchMode ? matchMode === 'report_id' : /^#?\d+$/.test(filters.keyword))
      ? `编号精确匹配 #${filters.keyword.replace(/^#/, '')}` : `标题、作者或机构模糊匹配“${filters.keyword}”` },
    filters.ts_code && { keys: ['ts_code'], label: `证券代码 ${filters.ts_code}` },
    analysis !== 'all' && { keys: ['analysis'], label: `状态 ${STATUS_LABEL[analysis]}` },
    market !== 'all' && { keys: ['market'], label: `市场 ${MARKET_LABEL[market]}` },
    filters.org && { keys: ['org'], label: `机构 ${filters.org}` },
    filters.industry && { keys: ['industry'], label: `行业 ${filters.industry}` },
    dateLabel && { keys: ['date_basis', 'date_from', 'date_to'], label: dateLabel },
  ].filter(Boolean)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [handoffError, setHandoffError] = useState('')
  const [detail, setDetail] = useState(null)
  const [busyId, setBusyId] = useState(null)
  const [jumpInput, setJumpInput] = useState('')
  const [ai, setAi] = useState(null)
  const analysisRef = useRef(null)
  const closeAnalysis = useRef(null)
  const listRequest = useRef(null)
  const listSequence = useRef(0)
  const reloadList = useRef(null)
  const detailRequest = useRef(null)
  const openDetailId = useRef(null)
  const pushedDetail = useRef(false)
  const streamBoxRef = useRef(null)

  const pageSize = 15
  const detailDialog = useDialog(visible && Boolean(detail), closeDetail)
  const aiDialog = useDialog(visible && Boolean(ai), closeAi, { backdrop: false })

  const load = async (p, next = filters) => {
    reloadList.current = () => load(p, next)
    const sequence = ++listSequence.current
    listRequest.current?.abort()
    const controller = new AbortController()
    listRequest.current = controller
    const isCurrent = () => sequence === listSequence.current && !controller.signal.aborted
    setLoading(true)
    setUnclassified(null)
    setError(null)
    try {
      const params = {
        ...next,
        analysis: next.analysis === 'all' ? undefined : next.analysis,
        market: next.market === 'all' ? undefined : next.market,
        date_basis: dateFilterLabel(next) ? next.date_basis : undefined,
        page: p, page_size: pageSize,
      }
      const res = await platformApi.reports(params, { signal: controller.signal })
      if (!isCurrent()) return
      setItems(res.items || [])
      if (next.market !== 'all' && res.market_unclassified_count > 0) {
        setUnclassified({
          count: res.market_unclassified_count,
          rows: (res.market_unclassified || []).slice(0, 20),
        })
      }
      setMatchMode(res.match_mode)
      setStatusCounts(res.status_counts)
      setTotal(res.total || 0)
      setPage(p)
    } catch (e) {
      if (isCurrent()) setError(e.message)
    } finally {
      if (isCurrent()) setLoading(false)
    }
  }

  useEffect(() => {
    // If effects are replayed, the pending search may already have been consumed.
    if (reloadList.current) reloadList.current()
    else load(1)
  }, []) // eslint-disable-line
  useEffect(() => {
    if (!loadIndustries) return
    const controller = new AbortController()
    platformApi.reportTags({ signal: controller.signal }).then(
      data => { if (!controller.signal.aborted) setIndustryOptions(data.industries || []) },
      () => { if (!controller.signal.aborted) setIndustryOptions(false) },
    )
    return () => controller.abort()
  }, [loadIndustries])
  useEffect(() => () => {
    listRequest.current?.abort()
    detailRequest.current?.abort()
    analysisRef.current?.handle.abort()
    analysisRef.current = null
  }, [])

  const pages = Math.max(1, Math.ceil(total / pageSize))
  const jumpPage = Number(jumpInput)
  const canJump = !loading && Number.isInteger(jumpPage) && jumpPage >= 1 && jumpPage <= pages && jumpPage !== page

  // Chat can pass a keyword and a security code through reports:pending.
  const applyHandoff = useEffectEvent((pending) => {
    const next = normalizeFilters({ ...filters, ...pending })
    setDraft(next)
    applyFilters(next)
  })
  useEffect(() => {
    const take = () => {
      const result = takePending('reports:pending')
      if (!result.ok) { setHandoffError('无法读取研报搜索条件，请手动搜索相关研报。'); return }
      const raw = result.value
      if (!raw) return
      let pending
      try { pending = JSON.parse(raw) } catch { return }
      const keyword = typeof pending?.keyword === 'string' ? pending.keyword : ''
      const tsCode = typeof pending?.ts_code === 'string' ? pending.ts_code.trim().toUpperCase() : ''
      if (!keyword && !tsCode) return
      applyHandoff({ keyword, ts_code: tsCode })
    }
    take()
    window.addEventListener('reports:pending', take)
    return () => window.removeEventListener('reports:pending', take)
  }, [])

  function applyFilters(next) {
    setFilters(next)
    setMatchMode(null)
    setPage(1)
    setJumpInput('')
    setItems([])
    load(1, next)
  }

  function search() {
    if (invalidRange) return
    setDraft(normalizedDraft)
    applyFilters(normalizedDraft)
  }

  function updateDraft(key, value) {
    setDraft(current => ({ ...current, [key]: value }))
  }

  function setDatePreset(days) {
    const today = new Date()
    const start = new Date(today)
    start.setDate(days ? today.getDate() - days + 1 : 1)
    setDraft(current => ({ ...current, date_from: localDate(start), date_to: localDate(today) }))
  }

  function removeFilter(keys) {
    const reset = Object.fromEntries(keys.map(key => [key, INITIAL_FILTERS[key]]))
    setDraft(current => ({ ...current, ...reset }))
    applyFilters({ ...filters, ...reset })
  }

  function clearFilters() {
    setDraft(INITIAL_FILTERS)
    applyFilters(INITIAL_FILTERS)
  }

  function askChat(r, trigger) {
    if (!previewQuestion(reportSource(r), '这篇研报的核心观点、盈利预测和主要风险是什么？', trigger)) {
      setHandoffError('无法打开对话，请复制研报标题后到智能对话中提问。')
      return
    }
    setHandoffError('')
  }

  function doJump() {
    if (canJump) load(jumpPage)
  }

  const syncDetail = useEffectEvent(() => {
    const { page, params } = readLink()
    const id = Number(params.report)
    if (page === 'reports' && /^[1-9]\d*$/.test(params.report) && Number.isSafeInteger(id)) {
      if (openDetailId.current !== id) openDetail(id, undefined, { fromLink: true })
    } else if (openDetailId.current !== null) {
      closeDetail({ fromLink: true })
    }
  })

  useEffect(() => {
    syncDetail()
    window.addEventListener('hashchange', syncDetail)
    return () => {
      window.removeEventListener('hashchange', syncDetail)
      // The request is aborted on cleanup. Strict Mode must be able to restart it.
      openDetailId.current = null
    }
  }, [])

  async function openDetail(id, title, { fromLink = false } = {}) {
    if (!Number.isSafeInteger(id) || id <= 0) return
    // A retry or a refresh after AI analysis keeps the original entry's ownership.
    if (openDetailId.current !== id) {
      pushedDetail.current = !fromLink && writeLink('reports', { report: id })
    }
    openDetailId.current = id
    detailRequest.current?.abort()
    const controller = new AbortController()
    detailRequest.current = controller
    const heading = title || items.find(r => r.report_id === id)?.title
    setDetail({ report_id: id, title: heading, loading: true })
    try {
      const d = await platformApi.reportDetail(id, { signal: controller.signal })
      if (!controller.signal.aborted) setDetail({ ...d, analysis: parseAnalysis(d.analysis_json) })
    } catch (e) {
      if (!controller.signal.aborted) setDetail({ report_id: id, title: heading, error: e.message })
    }
  }

  function closeDetail({ fromLink = false } = {}) {
    if (!fromLink) {
      const { page, params } = readLink()
      if (page === 'reports' && params.report) {
        if (pushedDetail.current) {
          pushedDetail.current = false
          window.history.back()
          return // hashchange owns dismissal and focus restoration.
        }
        writeLink('reports', {})
      }
    }
    pushedDetail.current = false
    openDetailId.current = null
    detailRequest.current?.abort()
    setDetail(null)
  }

  // Download the original report PDF (locally downloaded file, saved via authorized fetch blob)
  async function downloadOriginal(d) {
    setDetail({ ...d, downloading: true, downloadError: '' })
    try {
      await platformApi.downloadReport(d.report_id)
    } catch (e) {
      setDetail(prev => prev?.report_id === d.report_id ? { ...prev, downloadError: e.message } : prev)
    } finally {
      setDetail(prev => prev?.report_id === d.report_id ? { ...prev, downloading: false } : prev)
    }
  }

  // Stick to bottom while streaming
  useEffect(() => {
    const el = streamBoxRef.current
    if (el && ai && !ai.done) el.scrollTop = el.scrollHeight
  }, [ai?.text]) // eslint-disable-line

  function closeAi() {
    // Keep listening while hidden so persisted changes reach the current list and detail.
    setAi(null)
  }

  // AI analysis: open the streaming modal showing the backend agent flow + model output
  function analyze({ report_id: id, title }) {
    const attempt = beginAttempt(analysisRef.current, { report_id: id, title })
    if (!attempt) return
    analysisRef.current?.handle.abort()
    analysisRef.current = attempt
    setBusyId(id)
    // This snapshot is local to the open dialog. A failed reconnect can return
    // before any replacement output, in which case the last draft is still useful.
    const fallback = ai?.id === id && ai.error ? { stages: ai.stages, text: ai.text, data: ai.data } : null
    setAi({ id, title, attempt: attempt.request, stages: [], text: '', data: null, error: null, done: false })
    let saved = false
    // Model output arrives faster than the screen refreshes; apply it once per frame.
    const events = frameBatcher((batch) => setAi((prev) =>
      batch.reduce((state, ev) => applyAnalysisEvent(state, ev, id, attempt.request), prev)))
    function receive(ev) {
      const next = acceptEvent(analysisRef.current, attempt, ev, navigator.onLine)
      if (!next) return
      analysisRef.current = next
      if (ev.type === 'data') saved = true
      if (next.error) events.push({ type: 'error', message: next.error, fallback })
      else if (ev.type !== 'end') events.push(ev)
      if (next.pending) return
      events.flush()
      setBusyId(null)
      reloadList.current?.()
      if (saved && openDetailId.current === id) openDetail(id)
    }
    attempt.handle = platformApi.analyzeReportStream(id, receive)
    const end = (error) => {
      if (!attempt.handle.signal.aborted) receive({ type: 'end', error })
    }
    attempt.handle.promise.then(end, end)
  }

  // Dark is the reading default here; the switch is remembered per browser.
  const [theme, setTheme] = useState(() => {
    try { return localStorage.getItem(REPORTS_THEME) === 'light' ? 'light' : 'dark' } catch { return 'dark' }
  })
  function switchTheme() {
    const next = theme === 'light' ? 'dark' : 'light'
    setTheme(next)
    try { localStorage.setItem(REPORTS_THEME, next) } catch { /* The choice still applies to this visit. */ }
    window.dispatchEvent(new CustomEvent('reports:theme', { detail: next }))
  }

  return (
    <div className="page page-frame reports-page">
      <div className="page-head">
        <div className="page-head-copy">
          <h1 id="reports-heading" className="page-title">研报中心</h1>
          <p className="page-head-mobile-copy">按关键词或证券代码查找研报</p>
        </div>
        <div className="page-actions">
          <button className="btn ghost" onClick={switchTheme} aria-pressed={theme === 'light'}>
            {theme === 'light' ? '切换到深色阅读' : '切换到浅色阅读'}
          </button>
        </div>
        <div className="report-filters">
          <div className="controls page-actions">
            <div className="control report-keyword">
              <input
                className="report-search"
                aria-label="搜索标题、分析师或机构，也可输入编号或 #编号"
                value={draft.keyword}
                onChange={(e) => updateDraft('keyword', e.target.value)}
                onKeyDown={(e) => onEnter(e, search)}
                placeholder="搜索标题、分析师或机构，或 #编号"
              />
            </div>
            <div className="control report-keyword">
              <input aria-label="证券代码" placeholder="证券代码，如 000001.SZ" size={20}
                value={draft.ts_code} onChange={e => updateDraft('ts_code', e.target.value)} onKeyDown={e => onEnter(e, search)} />
            </div>
            <div className="control">
              <select aria-label="分析状态" value={draft.analysis} onChange={(e) => updateDraft('analysis', e.target.value)}>
                {Object.entries(STATUS_LABEL).map(([key, label]) => <option key={key} value={key}>
                  {label}{statusCounts?.[key] != null && `（${statusCounts[key].toLocaleString('zh-CN')}）`}
                </option>)}
              </select>
            </div>
            <div className="control">
              <select aria-label="市场" value={draft.market} onChange={(e) => updateDraft('market', e.target.value)}>
                <option value="all">全部市场</option>
                {Object.entries(MARKET_LABEL).filter(([k]) => k !== '台股')
                  .map(([k, v]) => <option key={k} value={k}>{v}</option>)}
              </select>
            </div>
            <button type="button" className="btn" disabled={invalidRange} onClick={search}>搜索</button>
            {draftCount > 0 && <div className="report-draft">
              <span role="status">有 {draftCount} 项条件待应用</span>
              <button type="button" className="btn" disabled={invalidRange} onClick={search}>应用条件</button>
              <button type="button" className="btn ghost" onClick={() => setDraft(filters)}>还原修改</button>
            </div>}
          </div>
          <details className="report-more-filters" onToggle={event => {
            if (event.currentTarget.open) setLoadIndustries(true)
          }}>
            <summary>更多条件</summary>
            <div className="page-actions report-extra-controls">
              <div className="control report-filter-org">
                <input aria-label="机构" placeholder="机构名称，多个用顿号分隔"
                  value={draft.org} onChange={e => updateDraft('org', e.target.value)} onKeyDown={e => onEnter(e, search)} />
              </div>
              <div className="control">
                <select aria-label="行业" value={draft.industry} disabled={!industryOptions}
                  onChange={e => updateDraft('industry', e.target.value)}>
                  <option value="">{industryOptions === false ? '行业选项暂不可用' : '全部行业'}</option>
                  {(industryOptions || []).map(({ tag, n }) => <option key={tag} value={tag}>
                    {tag}（{n.toLocaleString('zh-CN')}）
                  </option>)}
                </select>
              </div>
              <div className="control">
                <select aria-label="日期基准" value={draft.date_basis} onChange={e => updateDraft('date_basis', e.target.value)}>
                  {Object.entries(DATE_LABEL).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
                </select>
              </div>
              <label className="control report-date">开始日期
                <input type="date" value={draft.date_from} max={draft.date_to || undefined}
                  onChange={e => updateDraft('date_from', e.target.value)} onKeyDown={e => onEnter(e, search)} />
              </label>
              <label className="control report-date">结束日期
                <input type="date" value={draft.date_to} min={draft.date_from || undefined}
                  onChange={e => updateDraft('date_to', e.target.value)} onKeyDown={e => onEnter(e, search)} />
              </label>
              <div className="report-date-presets">
                <button type="button" className="btn ghost" onClick={() => setDatePreset(7)}>近 7 日</button>
                <button type="button" className="btn ghost" onClick={() => setDatePreset(30)}>近 30 日</button>
                <button type="button" className="btn ghost" onClick={() => setDatePreset()}>本月</button>
              </div>
            </div>
          </details>
          {invalidRange && <div role="alert" className="ai-error">开始日期不能晚于结束日期</div>}
        </div>
      </div>

      <div className="report-summary">
        <div className="report-applied" role="status">
          {applied.length ? applied.map(({ keys, label }) => <button key={keys[0]} type="button"
            className="btn ghost report-filter-chip" aria-label={`移除条件 ${label}`} onClick={() => removeFilter(keys)}>
            {label} ×
          </button>) : <span>全部研报</span>}
          <span>{loading ? '正在更新…' : !error && `共 ${total.toLocaleString()} 篇`}</span>
        </div>
        {(applied.length > 0 || draftCount > 0) && <button type="button" className="report-reset" onClick={clearFilters}>清除筛选</button>}
        <UnclassifiedReports preview={unclassified} openDetail={openDetail} />
      </div>
      {handoffError && <div className="ai-error" role="alert">{handoffError}</div>}
      <div className="report-results">
        {loading && !items.length ? (
          <div className="report-skeleton" role="status" aria-label="正在加载研报">
            {Array.from({ length: 8 }, (_, i) => <div key={i} className="skeleton-row"><span /><span /><span /><span /></div>)}
          </div>
        ) : error ? (
          <div className="report-message" role="alert">
            <strong>研报列表加载失败</strong><span>{error}</span>
            <button className="btn ghost" onClick={() => reloadList.current?.()}>重试</button>
          </div>
        ) : items.length === 0 ? (
          <div className="report-message">
            {page > 1 ? <><strong>本页已没有研报</strong><button className="btn ghost" onClick={() => load(1)}>返回首页</button></>
              : applied.length ? <><strong>没有匹配的研报</strong><span>当前筛选条件下没有结果，请调整条件或清除筛选。</span></>
                : <><strong>暂时没有可查看的研报</strong><span>新研报入库并完成正文提取后会在这里显示。</span><button className="btn ghost" onClick={() => load(1)}>刷新列表</button></>}
          </div>
        ) : (
          <>
            <table className={`grid report-table${loading ? ' is-refreshing' : ''}`} aria-busy={loading} aria-labelledby="reports-heading">
              <thead>
                <tr>
                  <th scope="col">标题</th><th scope="col">机构</th><th scope="col">主题 / 证券</th><th scope="col">行业</th><th scope="col">地区</th>
                  <th scope="col">市场</th><th scope="col">发布日期</th><th scope="col">状态</th><th scope="col">操作</th>
                </tr>
              </thead>
              <tbody>
                {items.map((r) => {
                  const { done, org, note, analysisAction } = reportRowState(r)
                  const { topic, securities } = reportSubjects(r)
                  const market = done && r.market?.trim()
                  return <tr key={r.report_id} onClick={(event) => {
                    event.currentTarget.querySelector('.report-open').focus({ preventScroll: true })
                    openDetail(r.report_id, r.title)
                  }}>
                    <td className="report-title">
                      <button type="button" className="report-open" aria-label={`${r.title || '研报'} · ${identity(r)}`} aria-haspopup="dialog" title={r.title || undefined} onClick={(event) => {
                        event.stopPropagation()
                        openDetail(r.report_id, r.title)
                      }}>
                        {r.title || `研报 #${r.report_id}`}
                      </button>
                      <div className="dim" style={{ fontSize: 12 }}>
                        #{r.report_id} · {sourceLabel(r)} · {pagesLabel(r)} · 语言未知
                      </div>
                      {note && <div className="report-row-note">{note}</div>}
                    </td>
                    <td className="dim">{done && (org || '机构未标注')}</td>
                    <td className="report-row-subjects">
                      <div><span className="dim">主题</span> {topic}</div>
                      <div><span className="dim">证券</span> {securities}</div>
                    </td>
                    <td className="dim">{done && (r.industry?.trim() || '无行业')}</td>
                    <td className="dim">{done && (r.region?.trim() || '无地区')}</td>
                    <td>{done && (market
                      ? <span className="badge">{MARKET_LABEL[market] || market}</span>
                      : <span className="dim">无市场</span>)}</td>
                    <td className="dim">{r.publish_date || '日期未知'}</td>
                    <td>
                      <span className={`badge ${done ? 'success' : r.analysis_status === 'failed' ? 'danger' : 'warn'}`}>
                        {ANALYSIS_LABEL[r.analysis_status] || '未分析'}
                      </span>
                    </td>
                    <td>
                      <div className="report-row-actions">
                        <button type="button" className="btn ghost sm" aria-haspopup="dialog" aria-label={`查看详情 ${identity(r)}`}
                          onClick={(event) => { event.stopPropagation(); openDetail(r.report_id, r.title) }}>详情</button>
                        {analysisAction && (
                          <button className="btn ghost sm" disabled={busyId != null}
                            onClick={(e) => { e.stopPropagation(); analyze(r) }}>
                            {busyId === r.report_id ? '分析中…' : analysisAction}
                          </button>
                        )}
                        <button className="btn ghost sm" aria-label={`就「${r.title || `研报 #${r.report_id}`}」向智能对话追问`}
                          onClick={(e) => { e.stopPropagation(); askChat(r, e.currentTarget) }}>追问</button>
                        {!done && <ReportRowDownload reportId={r.report_id} />}
                        {r.same_editions?.length > 0 && <button className="report-reset" aria-haspopup="dialog"
                          aria-label={`对比疑似同版研报 ${identity(r)}`}
                          onClick={event => { event.stopPropagation(); setComparison(r) }}>疑似同版 · 对比</button>}
                      </div>
                    </td>
                  </tr>
                })}
              </tbody>
            </table>
            <div className="pager">
              <button className="btn ghost" disabled={loading || page <= 1} onClick={() => load(page - 1)}>上一页</button>
              <span className="dim">{page} / {pages}</span>
              <button className="btn ghost" disabled={loading || page >= pages} onClick={() => load(page + 1)}>下一页</button>
              <span className="pager-jump">
                跳至
                <input
                  type="number"
                  aria-label="跳转页码"
                  min="1"
                  max={pages}
                  value={jumpInput}
                  onChange={(e) => setJumpInput(e.target.value)}
                  onKeyDown={(e) => onEnter(e, doJump)}
                  placeholder={String(page)}
                />
                页
                <button className="btn ghost" onClick={doJump} disabled={!canJump}>跳转</button>
              </span>
            </div>
          </>
        )}
      </div>

      {visible && comparison && <EditionComparison row={comparison} onClose={() => setComparison(null)} />}
      {detail && (
        <dialog className="modal report-modal report-detail-modal" aria-labelledby="report-detail-heading" ref={detailDialog}>
            <div className="modal-head">
              <div className="report-detail-title">
                <h2 id="report-detail-heading" title={detail.title}>{detail.title || `研报 #${detail.report_id}`}</h2>
                <div className="report-detail-date">{detail.publish_date || '日期未知'}</div>
              </div>
              <button type="button" className="modal-close" onClick={closeDetail} aria-label="关闭详情"><NavIcon name="close" /></button>
            </div>
            {detail.loading ? (
              <div className="loading" role="status"><div className="spinner" />加载研报…</div>
            ) : detail.error ? (
              <div className="report-message" role="alert">
                <strong>研报详情加载失败</strong><span>{detail.error}</span>
                <button className="btn ghost" onClick={() => openDetail(detail.report_id, detail.title)}>重试</button>
                <button className="btn ghost" onClick={closeDetail}>回到列表</button>
              </div>
            ) : (
              <ReportDetailContent detail={detail} dialogRef={detailDialog} busy={busyId != null}
                onDownload={() => downloadOriginal(detail)} onAnalyze={() => { closeDetail(); analyze(detail) }} />
            )}
        </dialog>
      )}

      {ai && (
        <dialog className="modal ai-modal" aria-label="AI 分析" ref={aiDialog}>
            <div className="modal-head">
              <h2>AI 分析</h2>
              <span className="code ai-title">
                {ai.title || `研报 #${ai.id}`}
              </span>
              <button className="modal-close" ref={closeAnalysis} onClick={closeAi} aria-label="关闭 AI 分析"><NavIcon name="close" /></button>
            </div>

            <div className="panel-title">Agent 流程</div>
            <div className="agent-steps">
              {ai.stages.map((s, i) => (
                <div key={i} className={`agent-step ${s.status}`}>
                  <span className="agent-dot">
                    {s.status === 'active' ? <span className="spinner-dot" /> : s.status === 'failed' ? '×' : '✓'}
                  </span>
                  <span>{s.message}</span>
                </div>
              ))}
              {ai.stages.length === 0 && !ai.error && (
                <div className="agent-step active">
                  <span className="agent-dot"><span className="spinner-dot" /></span>
                  <span>启动中…</span>
                </div>
              )}
            </div>

            {ai.text && (
              <details className="report-evidence" open={Boolean(ai.error)}>
                <summary>模型提取草稿</summary>
                <pre ref={streamBoxRef} className={`stream-out${!ai.done && !ai.error ? ' streaming' : ''}`}>
                  {ai.text}
                </pre>
              </details>
            )}

            {ai.data && (
              <div className="ai-result">
                <div className="panel-title">结构化结果</div>
                <div className="report-meta">
                  {ai.data.market && <span className="badge">{MARKET_LABEL[ai.data.market] || ai.data.market}</span>}
                  {ai.data.report_type && <span className="badge violet">{ai.data.report_type}</span>}
                  <span>{ai.data.org_name || '未知机构'}</span>
                  <span className="code">{ai.data.ts_code || (ai.data.symbols || []).join(', ') || '未识别标的'}</span>
                </div>
                <AnalysisOverview data={ai.data} />
                <ForecastTable analysisVersion={ai.data.analysis_version} materialType={ai.data.material_type} forecasts={ai.data.forecasts} />
              </div>
            )}

            {ai.error && <div className="ai-error stream-retry" role="alert">
              <span>{ai.error}</span>
              <button className="btn ghost" aria-label="重试分析" onClick={() => {
                closeAnalysis.current?.focus({ preventScroll: true })
                analyze(ai.attempt)
              }}>重试</button>
            </div>}

            <div className="ai-foot">
              {ai.done && !ai.error && (
                <button className="btn" onClick={() => { closeAi(); openDetail(ai.id) }}>查看详情</button>
              )}
              <button className="btn ghost" onClick={closeAi}>
                {ai.done || ai.error ? '关闭' : '后台运行并关闭'}
              </button>
            </div>
        </dialog>
      )}
    </div>
  )
}

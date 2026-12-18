import { useEffect, useRef, useState } from 'react'
import NavIcon from './components/NavIcon'
import useDialog from './components/useDialog'
import { frameBatcher } from './lib/frameBatch'
import { applyAnalysisEvent } from './reports/analysisEvents'
import { platformApi } from './platformApi'
import { claimSections, insightTitles } from './reports/claimSections'
import SourceQuote from './reports/SourceQuote'
import StructuredForecast from './reports/StructuredForecast'
import { hasStructuredForecast } from './reports/structureTables'
import './reports/reports.css'

const ANALYSIS_LABEL = { done: '已分析', failed: '失败', none: '未分析' }
const INITIAL_FILTERS = { keyword: '', analysis: 'all', market: 'all' }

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
  if (!forecasts?.length) return null
  const showSymbols = forecasts.some(forecast => forecast.ts_code || forecast.symbol)
  return (
    <div className="forecast-box">
      <div className="panel-title">
        {materialType === 'commentary' ? '解读材料转述的预测与目标价' : '盈利预测与目标价'}
      </div>
      <table className="grid">
        <thead><tr>{showSymbols && <th>标的</th>}<th>指标</th><th>期间</th><th>预测值</th><th>单位</th><th>预测依据</th></tr></thead>
        <tbody>
          {forecasts.map((forecast, i) => (
            <tr key={i}>
              {showSymbols && <td>{forecast.ts_code || forecast.symbol || '—'}</td>}
              <td>{METRIC_LABEL[forecast.metric] || forecast.metric}</td>
              <td className="dim">{forecast.period === 'NA' ? '—' : forecast.period || '—'}</td>
              <td>{forecast.value}</td>
              <td className="dim">{forecast.unit || '—'}</td>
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

function DetailForecast({ detail }) {
  const { analysis, structure } = detail
  const forecasts = analysis?.analysis_version >= 2 ? analysis.forecasts : detail.forecasts?.map(f => ({
    ts_code: f.ts_code, symbol: f.symbol,
    metric: f.forecast_type, period: f.forecast_period,
    value: f.forecast_value, unit: f.forecast_unit, raw_text: f.raw_text,
  }))
  const legacy = <ForecastTable forecasts={forecasts} analysisVersion={analysis?.analysis_version} materialType={analysis?.material_type} />
  return hasStructuredForecast(structure) ? (
    <StructuredForecast structure={structure} legacyCount={forecasts?.length ?? 0}>
      {legacy}
    </StructuredForecast>
  ) : legacy
}

// Reports center: Zhixingqiu (知识星球) report library + LLM extraction results
export default function Reports({ visible = true }) {
  const [items, setItems] = useState([])
  const [total, setTotal] = useState(0)
  const [page, setPage] = useState(1)
  const [keyword, setKeyword] = useState('')
  const [filters, setFilters] = useState(INITIAL_FILTERS)
  const { analysis, market } = filters
  const applied = [
    filters.keyword && `“${filters.keyword}”`,
    analysis !== 'all' && (analysis === 'done' ? '已分析' : '未分析'),
    market !== 'all' && MARKET_LABEL[market],
  ].filter(Boolean)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [detail, setDetail] = useState(null)
  const [busyId, setBusyId] = useState(null)
  const [jumpInput, setJumpInput] = useState('')
  // AI analysis streaming modal state: { id, title, stages:[{message,status}], text, data, error, done }
  const [ai, setAi] = useState(null)
  const aiAbortRef = useRef(null)
  const listRequest = useRef(null)
  const reloadList = useRef(null)
  const detailRequest = useRef(null)
  const openDetailId = useRef(null)
  const streamBoxRef = useRef(null)

  const pageSize = 15
  const detailDialog = useDialog(visible && Boolean(detail), closeDetail)
  const aiDialog = useDialog(visible && Boolean(ai), closeAi, { backdrop: false })

  const load = async (p, next = filters) => {
    reloadList.current = () => load(p, next)
    listRequest.current?.abort()
    const controller = new AbortController()
    listRequest.current = controller
    setLoading(true)
    setError(null)
    try {
      const params = {
        keyword: next.keyword || undefined, analysis: next.analysis === 'all' ? undefined : next.analysis,
        market: next.market === 'all' ? undefined : next.market,
        page: p, page_size: pageSize,
      }
      const res = await platformApi.reports(params, { signal: controller.signal })
      if (controller.signal.aborted) return
      setItems(res.items || [])
      setTotal(res.total || 0)
      setPage(p)
    } catch (e) {
      if (!controller.signal.aborted) setError(e.message)
    } finally {
      if (!controller.signal.aborted) setLoading(false)
    }
  }

  useEffect(() => { load(1) }, []) // eslint-disable-line
  useEffect(() => () => {
    listRequest.current?.abort()
    detailRequest.current?.abort()
    aiAbortRef.current?.()
    aiAbortRef.current = null
  }, [])

  const pages = Math.max(1, Math.ceil(total / pageSize))
  const jumpPage = Number(jumpInput)
  const canJump = !loading && Number.isInteger(jumpPage) && jumpPage >= 1 && jumpPage <= pages && jumpPage !== page

  function search(update = {}) {
    const next = { ...filters, keyword: keyword.trim(), ...update }
    setFilters(next)
    setKeyword(next.keyword)
    setJumpInput('')
    setItems([])
    load(1, next)
  }

  function askChat(r) {
    const title = r.title || `研报 #${r.report_id}`
    sessionStorage.setItem('chat:pending', `「${title}」这篇研报的核心观点、盈利预测和主要风险是什么？`)
    window.dispatchEvent(new Event('chat:pending'))
    window.location.hash = 'chat'
  }

  function doJump() {
    if (canJump) load(jumpPage)
  }

  async function openDetail(id, title) {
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

  function closeDetail() {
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
  function analyze(r) {
    setBusyId(r.report_id)
    setAi({ id: r.report_id, title: r.title, stages: [], text: '', data: null, error: null, done: false })
    let saved = false
    let streamFinished = false
    // Model output arrives faster than the screen refreshes; apply it once per frame.
    const events = frameBatcher((batch) => setAi((prev) => batch.reduce((state, ev) => applyAnalysisEvent(state, ev, r.report_id), prev)))
    const handle = platformApi.analyzeReportStream(r.report_id, (ev) => {
      if (ev.type === 'data') saved = true
      if (ev.type === 'done') streamFinished = true
      events.push(ev)
    })
    aiAbortRef.current = handle.abort
    handle.promise
      .finally(() => events.flush())
      .then(() => {
        if (aiAbortRef.current === handle.abort && !streamFinished) throw new Error('分析连接中断，可在详情中查看已保存的结果。')
      })
      .catch((e) => setAi((prev) => (prev && prev.id === r.report_id && !prev.error ? { ...prev, error: e.message } : prev)))
      .finally(() => {
        if (aiAbortRef.current !== handle.abort) return
        setBusyId(null)
        aiAbortRef.current = null
        reloadList.current?.()
        if (saved && openDetailId.current === r.report_id) openDetail(r.report_id)
      })
  }

  return (
    <div className="page page-frame reports-page">
      <div className="page-head">
        <div>
          <h1>研报中心</h1>
        </div>
        <div className="controls page-actions">
          <div className="control report-keyword">
            <input
              className="report-search"
              aria-label="搜索标题、分析师或机构"
              value={keyword}
              onChange={(e) => setKeyword(e.target.value)}
              onKeyDown={(e) => onEnter(e, search)}
              placeholder="搜索标题、分析师或机构"
            />
          </div>
          <div className="control">
            <select aria-label="分析状态" value={analysis} onChange={(e) => search({ analysis: e.target.value })}>
              <option value="all">全部状态</option>
              <option value="done">已分析</option>
              <option value="pending">未分析</option>
            </select>
          </div>
          <div className="control">
            <select aria-label="市场" value={market} onChange={(e) => search({ market: e.target.value })}>
              <option value="all">全部市场</option>
              {Object.entries(MARKET_LABEL).filter(([k]) => k !== '台股')
                .map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          </div>
          <button className="btn" onClick={() => search()}>搜索</button>
        </div>
      </div>

      <div className="report-summary">
        <span role="status">
          {applied.length ? applied.join(' · ') : '全部研报'}
          {loading ? ' · 正在更新…' : !error && ` · 共 ${total.toLocaleString()} 篇`}
          {keyword.trim() !== filters.keyword && <span className="report-draft">关键词待搜索</span>}
        </span>
        {(applied.length > 0 || keyword) && <button className="report-reset" onClick={() => search(INITIAL_FILTERS)}>清除筛选</button>}
      </div>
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
              : applied.length ? <><strong>没有匹配的研报</strong><span>更换关键词，或清除筛选查看全部研报。</span></>
                : <><strong>暂时没有可查看的研报</strong><span>新研报入库并完成正文提取后会在这里显示。</span><button className="btn ghost" onClick={() => load(1)}>刷新列表</button></>}
          </div>
        ) : (
          <>
            <table className={`grid report-table${loading ? ' is-refreshing' : ''}`} aria-busy={loading}>
              <thead>
                <tr>
                  <th>标题</th><th>机构</th><th>标的</th><th>行业</th><th>地区</th>
                  <th>市场</th><th>发布日期</th><th>状态</th><th>操作</th>
                </tr>
              </thead>
              <tbody>
                {items.map((r) => (
                  <tr key={r.report_id} onClick={(event) => {
                    event.currentTarget.querySelector('.report-open').focus({ preventScroll: true })
                    openDetail(r.report_id, r.title)
                  }}>
                    <td className="report-title">
                      <button type="button" className="report-open" aria-haspopup="dialog" title={r.title || undefined}>
                        {r.title || `研报 #${r.report_id}`}
                      </button>
                    </td>
                    <td className="dim">{r.org_name || '—'}</td>
                    <td>
                      {r.target
                        ? <span className="sym">{r.target}</span>
                        : <span className="dim">—</span>}
                    </td>
                    <td className="dim">{r.industry || '—'}</td>
                    <td className="dim">{r.region || '—'}</td>
                    <td>{r.market
                      ? <span className="badge">{MARKET_LABEL[r.market] || r.market}</span>
                      : <span className="dim">—</span>}</td>
                    <td className="dim">{r.publish_date || '—'}</td>
                    <td>
                      <span className={`badge ${r.analysis_status === 'done' ? 'success' : r.analysis_status === 'failed' ? 'danger' : 'warn'}`}>
                        {ANALYSIS_LABEL[r.analysis_status] || '未分析'}
                      </span>
                    </td>
                    <td>
                      <div className="report-row-actions">
                        {r.analysis_status === 'done' ? (
                          <span className="report-done" aria-hidden="true">查看详情</span>
                        ) : (
                          <button className="btn ghost sm" disabled={busyId != null}
                            onClick={(e) => { e.stopPropagation(); analyze(r) }}>
                            {busyId === r.report_id ? '分析中…' : 'AI 分析'}
                          </button>
                        )}
                        <button className="btn ghost sm" aria-label={`就「${r.title || `研报 #${r.report_id}`}」向智能对话追问`}
                          onClick={(e) => { e.stopPropagation(); askChat(r) }}>追问</button>
                      </div>
                    </td>
                  </tr>
                ))}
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

      {detail && (
        <dialog className="modal report-modal" aria-labelledby="report-detail-heading" ref={detailDialog}>
            <div className="modal-head">
              <h2 id="report-detail-heading">{detail.title || `研报 #${detail.report_id}`}</h2>
              <button className="modal-close" onClick={closeDetail} aria-label="关闭详情"><NavIcon name="close" /></button>
            </div>
            {detail.loading ? (
              <div className="loading" role="status"><div className="spinner" />加载研报…</div>
            ) : detail.error ? (
              <div className="report-message" role="alert">
                <strong>研报详情加载失败</strong><span>{detail.error}</span>
                <button className="btn ghost" onClick={() => openDetail(detail.report_id, detail.title)}>重试</button>
              </div>
            ) : (
              <>
                <div className="report-detail-actions">
                  <span className="code">{detail.ts_code || (Array.isArray(detail.symbols) ? detail.symbols.join('、') : detail.symbols) || '未识别标的'}</span>
                  {detail.file_path && (
                    <button className="btn ghost sm" disabled={detail.downloading}
                      onClick={() => downloadOriginal(detail)}>
                      {detail.downloading ? '下载中…' : '下载原文'}
                    </button>
                  )}
                  <button className="btn ghost sm" disabled={busyId != null}
                    onClick={() => { closeDetail(); analyze(detail) }}>
                    {detail.analysis_status === 'done' ? '重新分析' : 'AI 分析'}
                  </button>
                </div>
                {detail.downloadError && <div role="alert" className="ai-error">原文下载失败，点击「下载原文」重试。{detail.downloadError}</div>}
                <div className="report-meta">
                  <span>{detail.org_name || '未知机构'}</span>
                  <span>{detail.author || '未知作者'}</span>
                  <span>{detail.publish_date || '日期未知'}</span>
                  <span className="badge accent">{detail.report_type || '研报'}</span>
                  {detail.market && <span className="badge">{MARKET_LABEL[detail.market] || detail.market}</span>}
                  {detail.analysis_status === 'done' && <span className="badge violet">已 AI 分析</span>}
                </div>
                {detail.file_name && (
                  <div className="report-filename">原始文件 · {detail.file_name}</div>
                )}

                <AnalysisOverview data={detail.analysis} />
                <DetailForecast detail={detail} />

                <div className="report-text">
                  <div className="panel-title">研报正文节选</div>
                  <pre>{detail.content_text || '(无文本内容)'}</pre>
                </div>
              </>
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
              <button className="modal-close" onClick={closeAi} aria-label="关闭 AI 分析"><NavIcon name="close" /></button>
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
              {ai.stages.length === 0 && (
                <div className="agent-step active">
                  <span className="agent-dot"><span className="spinner-dot" /></span>
                  <span>启动中…</span>
                </div>
              )}
            </div>

            {ai.text && (
              <details className="report-evidence">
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

            {ai.error && <div className="ai-error" role="alert">{ai.error}</div>}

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

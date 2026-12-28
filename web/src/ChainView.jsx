import { Fragment, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { platformApi } from './platformApi'
import { previewQuestion, setStorage } from './lib/storage'
import { CopyStockCode, marketJumpPlan, TrendScreenNote } from './lib/capabilities'
import Markdownish from './components/Markdownish'
import TableCopy from './components/TableCopy'
import { columnClass, visibleTableTsv } from './components/tableData'
import useDialog from './components/useDialog'
import ForgeModal from './chain/ForgeModal'
import { acceptEvent, beginAttempt } from './reports/streamRecovery'
import { DATE_PENDING, chainDataScope, evidenceText, memberShareInfo, nodeCoverageText, nodeDateDiff } from './chain/dataDates'
import { askLabel, associationLabel, benchmarkLabel, chainMentionLabel, chainMentionValue, marketLabel, metricLabel, reportCountLabel } from './chain/labels'
import './chain/chain.css'

// Chain page: chain selection -> node card wall (excess/prosperity/members) -> on-demand AI streaming commentary
function cls(v) { return !Number.isFinite(v) || v === 0 ? 'na' : v > 0 ? 'up' : 'down' }
const TIER_CLS = { 强: 'strong', 中: 'mid', 弱: 'weak' }
const HEAT_LABEL = '180 天内研报'
const MENTIONS_LABEL = '环节提及'
const MEMBER_REPORT_LABEL = '近一年研报'
function metricColumn(label, key) {
  return { label, value: node => node.metrics?.[key], format: node => metricLabel(node, key) }
}
const COMPARE_COLUMNS = [
  metricColumn('20 交易日超额', 'excess_20d'),
  metricColumn('120 交易日超额', 'excess_120d'),
  metricColumn('营收同比中位数', 'or_yoy_median'),
  { label: HEAT_LABEL, value: node => node.report_heat_6m, format: node => reportCountLabel(node.report_heat_6m) },
  { label: MENTIONS_LABEL, value: chainMentionValue, format: node => chainMentionLabel(node, true) },
]

function ChainCompare({ nodes, openNode, onToggle }) {
  const [sort, setSort] = useState(null)
  const table = useRef(null)
  if (!nodes.length) return null

  const sorted = sort ? [...nodes].sort((a, b) => {
    const aValue = sort.column.value(a)
    const bValue = sort.column.value(b)
    const aValid = Number.isFinite(aValue)
    const bValid = Number.isFinite(bValue)
    if (!aValid || !bValid) return Number(bValid) - Number(aValid)
    return sort.direction === 'ascending' ? aValue - bValue : bValue - aValue
  }) : nodes
  const columnClasses = COMPARE_COLUMNS.map(column =>
    columnClass(nodes.map(node => {
      const value = column.value(node)
      return Number.isFinite(value) ? value : null
    })) || 'chain-compare-empty')

  function sortBy(column) {
    setSort(current => ({
      column,
      direction: current?.column === column && current.direction === 'ascending' ? 'descending' : 'ascending',
    }))
  }

  return <section className="chain-compare" aria-labelledby="chain-compare-title">
    <div className="chain-compare-toolbar">
      <h2 id="chain-compare-title">环节对照</h2>
      <TableCopy tableRef={table} getText={() => visibleTableTsv(table.current)} />
      <button type="button" className="btn ghost sm" onClick={() => setSort(null)}>恢复产业顺序</button>
    </div>
    <div className="data-table-scroll data-table-long">
      <table ref={table} className="grid data-table chain-compare-table">
        <caption>{sort ? '已按' + sort.column.label + (sort.direction === 'ascending' ? '升序排列' : '降序排列') : '按产业顺序排列，点击列头排序'}</caption>
        <thead>
          <tr>
            <th scope="col">环节</th>
            <th scope="col">关联度</th>
            {COMPARE_COLUMNS.map((column, i) => (
              <th key={column.label} scope="col" className={columnClasses[i]}
                aria-sort={sort?.column === column ? sort.direction : 'none'}>
                <button type="button" className="chain-compare-button" onClick={() => sortBy(column)}>
                  {column.label}<span className="chain-sort-icon" aria-hidden="true" />
                </button>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {sorted.map(node => <tr key={node.id}>
            <td><button type="button" className="chain-compare-button chain-compare-node" title={node.name}
              aria-expanded={openNode === node.id} aria-controls={`chain-evidence-${node.id}`}
              onClick={e => onToggle(node.id, e.currentTarget, true)}>{node.name}</button></td>
            <td>{associationLabel(node)}</td>
            {COMPARE_COLUMNS.map((column, i) => (
              <td key={column.label} className={columnClasses[i]}>{column.format(node)}</td>
            ))}
          </tr>)}
        </tbody>
      </table>
    </div>
  </section>
}

function ChainMethod({ nodes, scope, metricsFailed }) {
  const members = nodes.reduce((total, node) => total + node.members.length, 0)
  const indexed = nodes.filter(node => node.metrics)
  const constituents = !metricsFailed && indexed.every(node => Array.isArray(node.metrics.members_used))
    ? indexed.reduce((total, node) => total + node.metrics.members_used.length, 0)
    : '未核实'
  return <details className="chain-method">
    <summary>关联档位、权重与样本口径</summary>
    <dl>
      <div><dt>关联档位判定</dt><dd>强档主营占比至少 30%；中档占比 10% 至不足 30%，或同时满足申万二级行业与研报条件。</dd></div>
      <div><dt>指数权重</dt><dd>环节指数取强、中档标的，按流通市值加权。</dd></div>
      <div><dt>覆盖样本</dt><dd>本链环节数 {nodes.length} · 成员总数 {members} · 指数成分总数 {constituents}（成员和指数成分按环节累计，成员统计使用接口返回名单）</dd></div>
      <div><dt>数据来源</dt><dd>主营构成、申万二级行业、研报。</dd></div>
    </dl>
    <section className="chain-report-method" aria-labelledby="chain-report-method-title">
      <h3 id="chain-report-method-title">研报统计口径</h3>
      <dl>
        <div><dt>{HEAT_LABEL}</dt><dd>来自 fin.report_meta，按发布日期回看 180 天（含起始日）。行业标签、主题标签或标题命中环节关键词即计入，按记录行计数，不按标题去重。</dd></div>
        <div><dt>{MENTIONS_LABEL}</dt><dd>{scope.chainMentions}</dd></div>
        <div><dt>{MEMBER_REPORT_LABEL}</dt><dd>来自 fin.report_meta，按发布日期回看 365 天（含起始日）。只统计带该成员证券代码的记录。行业标签、主题标签、标的标签或标题命中环节关键词即计入，按记录行计数，不按标题去重。</dd></div>
      </dl>
      <p>{scope.reportsVisibility} 研报中心的关键词只匹配标题、作者或机构，无法用相同条件核对标签命中或环节提取记录。</p>
      <p>为什么环节提及可能大于研报篇数？两者的时间窗口和去重方式不同。</p>
      <p>为什么成员研报数可以是 0？近一年没有带该证券代码且命中环节关键词的研报。</p>
    </section>
  </details>
}

function ChainScope({ scope }) {
  return <dl className="chain-scope" aria-label="数据口径">
    {[['行情截止', scope.market], ['财报期', scope.financial], ['研报统计', scope.reports]].map(([label, text]) => (
      <div key={label}>
        <dt>{label}：</dt>
        <dd>{text.split(DATE_PENDING).map((part, i) => (
          <span key={i}>{i > 0 && <span className="chain-pending">{DATE_PENDING}</span>}{part}</span>
        ))}</dd>
      </div>
    ))}
  </dl>
}

function ChainEvidence({ node, chainName, scope, marketPlan, askMember, onMarket }) {
  const table = useRef(null)
  const locked = marketPlan.mode === 'explain'
  const members = node.members
  const coverage = nodeCoverageText(node)
  const coverageNote = coverage && <p className="chain-diff-note">{coverage}</p>
  if (!members.length) return <>{coverageNote}<p className="text-dim">暂无匹配标的</p></>
  const columns = [
    undefined, columnClass(members.map(m => m.tier)),
    columnClass(members.map(m => m.mainbz_share)),
    columnClass(members.map(m => m.mainbz_items)),
    columnClass(members.map(m => m.report_hits)),
    columnClass(members.map(m => m.evidence)), undefined,
  ]
  return <>
    {coverageNote}
    {locked && <TrendScreenNote className="chain-lock-note" hint={marketPlan.hint} />}
    <TableCopy tableRef={table}
      getText={() => evidenceText(chainName, node, scope, visibleTableTsv(table.current))} />
    <div className="chain-evidence-scroll data-table-scroll data-table-long" tabIndex={0}>
      <table ref={table} className="grid data-table chain-member-table" aria-label={`${node.name}成员证据`}>
        <caption>左右滑动查看完整证据与操作</caption>
        <thead>
          <tr>{['标的', '档位', '主营占比', '主营业务', MEMBER_REPORT_LABEL, '证据', '操作'].map((label, i) =>
            <th key={label} scope="col" className={columns[i]}>{label}</th>)}</tr>
        </thead>
        <tbody>
          {members.map(mem => {
            const info = memberShareInfo(mem)
            return <tr key={mem.ts_code}>
              <td><strong>{mem.name}</strong><small>{mem.ts_code}</small></td>
              <td className={columns[1]}><span className={`tier-dot t-${TIER_CLS[mem.tier] || 'weak'}`}>{mem.tier}</span></td>
              <td className={columns[2]}>
                {info.share ?? '—'}
                <small>{info.period}</small>
                <small>{info.amounts}</small>
              </td>
              <td className={columns[3]}>{mem.mainbz_items || '—'}</td>
              <td className={columns[4]}>{Number.isFinite(mem.report_hits) ? mem.report_hits : '—（未核实）'}</td>
              <td className={`evi ${columns[5] || ''}`}>{mem.evidence || '—'}</td>
              <td>
                <div className="chain-row-actions">
                  <button className="btn ghost sm" aria-label={askLabel(mem, node.name, info)} aria-haspopup="dialog" onClick={e => askMember(mem, node.name, e.currentTarget)}>追问</button>
                  <button className="btn ghost sm"
                    aria-label={marketLabel(mem, node.name, info) + (locked ? '（当前账号未开放）' : '')}
                    aria-disabled={locked || undefined}
                    style={locked ? { color: 'var(--text-dim)', cursor: 'default' } : undefined}
                    onClick={locked ? undefined : () => onMarket(mem.ts_code)}>在行情中查看</button>
                  {locked && <CopyStockCode name={mem.name} code={mem.ts_code} />}
                </div>
              </td>
            </tr>
          })}
        </tbody>
      </table>
    </div>
  </>
}

function memberQuestion(mem, chainName, nodeName) {
  const chain = chainName || '当前产业链'
  const scope = nodeName ? `${chain}「${nodeName}」环节` : chain
  return `${mem.name}（${mem.ts_code}）在${scope}里的位置和最新观点？`
}

function nodeQuestion(node, chainName) {
  const chain = chainName || '当前产业链'
  const top = (node.members || []).slice(0, 3).map((m) => m.name).join('、')
  return top
    ? `${chain}「${node.name}」环节（${top} 等）的位置和最新观点？`
    : `${chain}「${node.name}」环节的位置和最新观点？`
}

function goMarket(tsCode, onError) {
  if (setStorage('market:pending', JSON.stringify({ ts_code: tsCode }))) {
    // Cross-page contract with the market page: write the target, notify, then switch hash.
    window.dispatchEvent(new Event('market:pending'))
    window.location.hash = 'market'
    return true
  }
  onError('无法跳转到行情页，请手动搜索该股票。')
  return false
}

function QuestionDialog({ target, visible, onClose, marketPlan }) {
  const [question, setQuestion] = useState(target.question)
  const [error, setError] = useState('')
  const ref = useDialog(visible, onClose)
  const locked = marketPlan.mode === 'explain'

  function openReports() {
    if (!setStorage('reports:pending', JSON.stringify({ keyword: target.source.name }))) {
      setError('无法跳转到研报中心，请手动搜索相关研报。')
      return
    }
    window.dispatchEvent(new Event('reports:pending'))
    window.location.hash = 'reports'
    onClose()
  }

  function send() {
    if (previewQuestion(target.source, question.trim(), target.trigger)) {
      onClose()
    } else {
      setError('无法打开对话，请复制问题后到智能对话中提问。')
    }
  }

  return <dialog className="modal chain-question" ref={ref} aria-labelledby="question-title">
    <h2 id="question-title">{target.title}</h2>
    <p>{target.subtitle}</p>
    <label htmlFor="chain-question-text">准备发送的问题</label>
    <textarea id="chain-question-text" value={question} rows={3} onChange={e => setQuestion(e.target.value)} />
    <p>下一步在智能对话中核对来源和会话，再选择排队发送或仅放入草稿。</p>
    {target.tsCode && locked && <TrendScreenNote className="chain-lock-note" hint={marketPlan.hint} />}
    {error && <div role="alert" className="chain-error" style={{ color: 'var(--danger)' }}>{error}</div>}
    <div className="page-actions">
      {target.tsCode && (locked ? <>
        <CopyStockCode name={target.source.name} code={target.tsCode} />
        <button className="btn ghost sm" style={{ overflowWrap: 'anywhere' }} onClick={openReports}>在研报中心查看 {target.source.name}</button>
      </> :
        <button className="btn ghost" aria-label={target.marketLabel} onClick={() => { if (goMarket(target.tsCode, setError)) onClose() }}>在行情中查看</button>
      )}
      <button className="btn ghost" onClick={onClose}>取消</button>
      <button className="btn" onClick={send} disabled={!question.trim()}>前往对话预览</button>
    </div>
  </dialog>
}

export default function ChainView({ canEdit = false, visible = true, user }) {
  const marketPlan = marketJumpPlan(user)
  const [chains, setChains] = useState([])
  const [active, setActive] = useState(null)
  const [analysis, setData] = useState(null)
  const data = analysis?.chain?.chain_id && analysis.chain.chain_id !== active ? null : analysis
  const [loading, setLoading] = useState(false)
  const [err, setErr] = useState('')
  const [aiText, setAiText] = useState('')
  const [aiBusy, setAiBusy] = useState(false)
  const [aiError, setAiError] = useState('')
  const aiHeading = useRef(null)
  const [openNode, setOpenNode] = useState(null)
  const evidenceScroll = useRef(null)
  const [refreshKey, setRefreshKey] = useState(0)
  const [forgeOpen, setForgeOpen] = useState(false)
  const [askTarget, setAskTarget] = useState(null)
  const [catalogLoading, setCatalogLoading] = useState(true)
  const [catalogKey, setCatalogKey] = useState(0)
  const aiRef = useRef(null)

  useEffect(() => {
    const controller = new AbortController()
    setCatalogLoading(true)
    setErr('')
    platformApi.chains({ signal: controller.signal })
      .then((r) => {
        if (controller.signal.aborted) return
        setChains(r.chains || [])
        if (r.chains?.length) setActive((a) => a || r.chains[0].chain_id)
      })
      .catch((e) => { if (e.name !== 'AbortError') setErr(e.message) })
      .finally(() => { if (!controller.signal.aborted) setCatalogLoading(false) })
    return () => controller.abort()
  }, [catalogKey])

  function handleCreated(chainId) {
    setCatalogKey(k => k + 1)
    setRefreshKey(k => k + 1)
    setActive(chainId)   // auto-switch to the new chain (triggers the analysis effect)
  }

  useEffect(() => {
    if (!active) return
    stopAI()
    evidenceScroll.current = null
    setLoading(true); setErr(''); setData(null); setAiText(''); setOpenNode(null)
    // A slow analysis of the chain just left must not overwrite the one selected now.
    const controller = new AbortController()
    platformApi.chainAnalysis(active, undefined, { signal: controller.signal })
      .then(result => { if (!controller.signal.aborted) setData(result) })
      .catch((e) => { if (!controller.signal.aborted && e.name !== 'AbortError') setErr(e.message) })
      .finally(() => { if (!controller.signal.aborted) setLoading(false) })
    return () => controller.abort()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [active, refreshKey])

  useEffect(() => () => stopAI(), []) // cached navigation keeps the active chain alive

  useLayoutEffect(() => {
    const saved = evidenceScroll.current
    if (!saved) return
    if (openNode === null) {
      saved.head.focus({ preventScroll: true })
      if (saved.main) saved.main.scrollTop = saved.top
      evidenceScroll.current = null
    } else if (saved.fromTable) {
      saved.head.parentElement.scrollIntoView({ block: 'nearest', inline: 'nearest' })
    }
  }, [openNode])

  function toggleNode(id, trigger, fromTable = false) {
    if (openNode === id) {
      setOpenNode(null)
      return
    }
    const head = fromTable ? document.getElementById(`chain-card-head-${id}`) : trigger
    const main = trigger.closest('main.main')
    evidenceScroll.current = { head, main, top: main?.scrollTop, fromTable }
    setOpenNode(id)
  }

  function stopAI() {
    // Closing the stream no longer stops the answer on the server; cancel the run explicitly.
    const runId = aiRef.current?.runId
    if (runId) platformApi.agentCancelRun(runId).catch(() => {})
    aiRef.current?.handle.abort()
    aiRef.current = null
    setAiBusy(false)
    setAiError('')
  }

  function askAI(retry = false) {
    if (!data) return
    // Regeneration gets a new session. A retry replays the exact failed request.
    const request = retry ? aiRef.current?.request : {
      chain: active, text: `${data.chain.name}全景解读`, session: `chain-${active}-${Date.now()}`,
    }
    if (request?.chain !== active) return
    const attempt = beginAttempt(aiRef.current, request)
    if (!attempt) return
    stopAI()
    aiRef.current = attempt
    if (retry) aiHeading.current?.focus({ preventScroll: true })
    else setAiText('')
    setAiBusy(true)
    let received = false
    function receive(ev) {
      const next = acceptEvent(aiRef.current, attempt, ev, navigator.onLine)
      if (!next) return
      aiRef.current = next
      if (ev.type === 'done') next.runId = null
      else if (ev.run_id) next.runId = ev.run_id
      if (ev.type === 'delta') {
        const replace = !received || ev.replace
        received = true
        setAiText((t) => replace ? ev.text : t + ev.text)
      }
      if (!next.pending) {
        if (next.error) setAiError(next.error)
        else if (!received) setAiText('')
        setAiBusy(false)
      }
    }
    attempt.handle = platformApi.agentStreamRaw(request.text, request.session, receive)
    const end = (error) => {
      if (!attempt.handle.signal.aborted) receive({ type: 'end', error })
    }
    attempt.handle.promise.then(end, end)
  }

  const activeMeta = chains.find((c) => c.chain_id === active)
  const scope = chainDataScope(data)
  const metricsFailed = data?.metrics_status === 'load_failed'
  const mentionsFailed = data?.nodes.some(node => node.chain_mentions_state === 'load_failed')

  function askMember(mem, nodeName, trigger) {
    const chainName = data?.chain?.name || activeMeta?.name || ''
    setAskTarget({
      title: `${mem.name} · 追问`,
      subtitle: [mem.ts_code, mem.evidence].filter(Boolean).join(' · '),
      trigger,
      source: { type: 'chain', chain: chainName, node: nodeName, name: mem.name, ts_code: mem.ts_code },
      question: memberQuestion(mem, chainName, nodeName),
      tsCode: mem.ts_code,
      marketLabel: marketLabel(mem, nodeName),
    })
  }

  function askNode(node, trigger) {
    const chainName = data?.chain?.name || activeMeta?.name || ''
    const indexCount = node.metrics?.members_used?.length
    setAskTarget({
      title: `${node.name} · 追问环节`,
      subtitle: [chainName, associationLabel(node),
        indexCount ? `指数 ${indexCount} 只` : ''].filter(Boolean).join(' · '),
      trigger,
      source: { type: 'chain', chain: chainName, node: node.name, members: (node.members || []).slice(0, 3).map(m => m.name).join('、') },
      question: nodeQuestion(node, chainName),
    })
  }

  return (
    <div className="chain-page page-frame">
      <header className="page-head">
        <div className="page-head-copy">
          <h1 className="page-title">行业挖掘</h1>
          <p>{data ? `基准 ${benchmarkLabel(data.benchmark)}${data.benchmark ? ' · 流通市值加权 · 超额窗口 20 与 120 个交易日' : ''}` : '按产业链环节比较超额收益与研报热度'}</p>
        </div>
        <div className="page-actions">
          {/* Saving replaces a chain every account shares, so only administrators get the entry. */}
          {canEdit && (
            <button className="btn ghost" aria-haspopup="dialog" onClick={() => setForgeOpen(true)}>新建链</button>
          )}
          <button className="btn ghost" onClick={() => active ? setRefreshKey(k => k + 1) : setCatalogKey(k => k + 1)} disabled={loading || catalogLoading}>
            {loading ? '计算中…' : '刷新'}
          </button>
          <button className="btn" onClick={() => askAI()} disabled={!data || aiBusy}>
            {aiBusy ? '解读生成中…' : 'AI 解读本链'}
          </button>
        </div>
      </header>
      {data && !loading && !err && <>
        <ChainMethod nodes={data.nodes} scope={scope} metricsFailed={metricsFailed} />
        <ChainScope scope={scope} />
      </>}
      <div className="chain-head">
        <div className="chain-chips">
          {chains.map((c) => (
            <button
              key={c.chain_id}
              aria-pressed={active === c.chain_id}
              className={`chain-chip ${active === c.chain_id ? 'on' : ''}`}
              onClick={() => setActive(c.chain_id)}
            >
              {c.name}
            </button>
          ))}
          {!chains.length && !err && <span className="text-dim" role="status">{catalogLoading ? '加载产业链…' : '暂无可用的产业链模板'}</span>}
        </div>
        {(activeMeta?.desc || activeMeta?.drivers?.length > 0) && (
          <div className="chain-sub">
            <span className="chain-desc">{activeMeta.desc}</span>
            {activeMeta.drivers?.length > 0 && (
              <span className="chain-drivers">驱动因素 · {activeMeta.drivers.join(' / ')}</span>
            )}
          </div>
        )}
      </div>

      {err && <div role="alert" className="chain-error" style={{ color: 'var(--danger)' }}>{err}　请点击刷新重试。</div>}
      {metricsFailed && !loading && <div role="alert" className="chain-error">
        <strong>指标加载失败，可重试</strong>{data.metrics_error && <div>{data.metrics_error}</div>}
      </div>}
      {mentionsFailed && !loading && <div role="alert" className="chain-error">环节提及加载失败，请点击刷新重试。</div>}
      {loading && (
        <div className="chain-loading" role="status">
          <span className="spinner-dot" /> 三源映射与环节指数计算中 (约数秒)…
        </div>
      )}

      {data && !loading && (
        <>
          <ChainCompare nodes={data.nodes} openNode={openNode} onToggle={toggleNode} />
          <div className="chain-grid">
            {data.nodes.map((n) => {
              const m = n.metrics || {}
              const ex = m.excess_120d
              const open = openNode === n.id
              const diff = nodeDateDiff(n, scope)
              return (
                <Fragment key={n.id}>
                  <div className={`chain-card ${open ? 'open' : ''}`}>
                    <button id={`chain-card-head-${n.id}`} className="chain-card-head" aria-expanded={open}
                      aria-controls={`chain-evidence-${n.id}`}
                      onClick={e => toggleNode(n.id, e.currentTarget)}>
                      <span className="chain-card-title">
                        {n.name}
                        <span className="chain-tier">{associationLabel(n)}</span>
                        <span className="chain-toggle">{open ? '收起证据' : '查看证据'}
                          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true"><path d={open ? 'm6 15 6-6 6 6' : 'm6 9 6 6 6-6'} /></svg>
                        </span>
                      </span>
                      <span className={`chain-excess ${cls(ex)}`}>
                        <b className={Number.isFinite(ex) ? undefined : 'chain-metric-missing'}>{metricLabel(n, 'excess_120d')}</b>
                        <span>120 交易日超额</span>
                      </span>
                    </button>
                    <div className="chain-metrics">
                      <span>20 交易日超额 <b className={cls(m.excess_20d)}>{metricLabel(n, 'excess_20d')}</b></span>
                      <span>营收同比中位数 <b>{metricLabel(n, 'or_yoy_median')}</b></span>
                      <span>{HEAT_LABEL} <b>{reportCountLabel(n.report_heat_6m)}</b></span>
                      <span>{MENTIONS_LABEL} <b>{chainMentionLabel(n)}</b></span>
                    </div>
                    {diff && <div className="chain-diff-note">{diff}</div>}
                    {!open && <div className="chain-members">
                      {n.members.length > 0 && <span className="chain-ask-label">问预期差</span>}
                      {n.members.slice(0, 6).map((mem) => {
                        const info = memberShareInfo(mem)
                        return <button
                          key={mem.ts_code}
                          className={`member-chip t-${TIER_CLS[mem.tier] || 'weak'}`}
                          aria-label={askLabel(mem, n.name, info)}
                          aria-haspopup="dialog"
                          title={mem.evidence}
                          onClick={e => askMember(mem, n.name, e.currentTarget)}
                        >
                          {mem.name}
                          {info.share && <em>主营占比 {info.share}</em>}
                        </button>
                      })}
                      {!n.members.length && <span className="text-dim">暂无匹配标的</span>}
                      {(n.members.length > 0 || n.metrics?.members_used?.length > 0) && (
                        <button className="btn ghost sm chain-node-ask" aria-haspopup="dialog" aria-label={`追问${n.name}环节`} onClick={e => askNode(n, e.currentTarget)}>追问环节</button>
                      )}
                    </div>}
                  </div>

                  <div id={`chain-evidence-${n.id}`} className="chain-evidence" hidden={!open}
                    role="region" aria-label={`${n.name}成员证据`}>
                    {open && <ChainEvidence node={n} chainName={data.chain.name} scope={scope}
                      marketPlan={marketPlan} askMember={askMember} onMarket={code => goMarket(code, setErr)} />}
                  </div>
                </Fragment>
              )
            })}
          </div>

          {(aiText || aiBusy || aiError) && (
            <div className="chain-ai">
              <div className="chain-ai-head" ref={aiHeading} tabIndex={-1}>
                AI 解读
                {aiBusy && <span className="spinner-dot" />}
                {!aiBusy && !aiError && aiText && (
                  <button className="btn ghost sm" onClick={() => askAI()}>重新生成</button>
                )}
              </div>
              {(aiText || aiBusy) && <div className={`chat-bubble md ${aiBusy ? 'streaming' : ''}`}>
                {aiText ? <Markdownish text={aiText} /> : (
                  <div className="chat-bubble typing"><span></span><span></span><span></span></div>
                )}
              </div>}
              {aiError && <div className="chain-error stream-retry" role="alert">
                <span>{aiError}</span>
                <button className="btn ghost" aria-label="重试解读" onClick={() => askAI(true)}>重试</button>
              </div>}
            </div>
          )}

          <div className="chain-foot text-dim">
            强档主营占比至少 30%，中档占比 10% 至不足 30% 或同时满足行业和研报条件。环节指数取强、中档标的，按流通市值加权。数据来自主营构成、申万二级行业和研报。
          </div>
        </>
      )}

      {askTarget && <QuestionDialog target={askTarget} visible={visible} marketPlan={marketPlan} onClose={() => setAskTarget(null)} />}
      {canEdit && forgeOpen && (
        <ForgeModal visible={visible} onClose={() => setForgeOpen(false)} onCreated={handleCreated} />
      )}
    </div>
  )
}

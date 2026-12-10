import { useEffect, useRef, useState } from 'react'
import { platformApi } from './platformApi'
import Markdownish from './components/Markdownish'
import useDialog from './components/useDialog'
import ForgeModal from './chain/ForgeModal'
import './chain/chain.css'

// Chain page: chain selection -> node card wall (excess/prosperity/members) -> on-demand AI streaming commentary
function cls(v) { return v == null || v === 0 ? 'na' : v > 0 ? 'up' : 'down' }
function fmtPct(v) { return v == null ? '—' : `${v > 0 ? '+' : ''}${v}%` }
const TIER_CLS = { 强: 'strong', 中: 'mid', 弱: 'weak' }

function QuestionDialog({ member, visible, onClose }) {
  const [question, setQuestion] = useState(`${member.name}的预期差`)
  const [error, setError] = useState('')
  const ref = useDialog(visible, onClose)

  function send() {
    try {
      sessionStorage.setItem('chat:pending', question.trim())
      window.location.hash = 'chat'
      window.dispatchEvent(new Event('chat:pending'))
      onClose()
    } catch {
      setError('无法打开对话，请复制问题后到智能对话中提问。')
    }
  }

  return <dialog className="modal chain-question" ref={ref} aria-labelledby="question-title">
    <h2 id="question-title">{member.name} · 问预期差</h2>
    <p>{member.ts_code}{member.evidence && ` · ${member.evidence}`}</p>
    <label htmlFor="chain-question-text">准备发送的问题</label>
    <textarea id="chain-question-text" value={question} rows={3} onChange={e => setQuestion(e.target.value)} />
    <p>将在智能对话中自动发送。若有回答正在生成，问题会先填入输入框。</p>
    {error && <div role="alert" className="chain-error">{error}</div>}
    <div className="page-actions"><button className="btn ghost" onClick={onClose}>取消</button>
      <button className="btn" onClick={send} disabled={!question.trim()}>前往对话并提问</button>
    </div>
  </dialog>
}

export default function ChainView({ canEdit = false, visible = true }) {
  const [chains, setChains] = useState([])
  const [active, setActive] = useState(null)
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(false)
  const [err, setErr] = useState('')
  const [aiText, setAiText] = useState('')
  const [aiBusy, setAiBusy] = useState(false)
  const [openNode, setOpenNode] = useState(null)
  const [refreshKey, setRefreshKey] = useState(0)
  const [forgeOpen, setForgeOpen] = useState(false)
  const [member, setMember] = useState(null)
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
    setLoading(true); setErr(''); setData(null); setAiText(''); setOpenNode(null)
    // A slow analysis of the chain just left must not overwrite the one selected now.
    const controller = new AbortController()
    platformApi.chainAnalysis(active, undefined, { signal: controller.signal })
      .then(setData)
      .catch((e) => { if (e.name !== 'AbortError') setErr(e.message) })
      .finally(() => { if (!controller.signal.aborted) setLoading(false) })
    return () => controller.abort()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [active, refreshKey])

  useEffect(() => () => stopAI(), []) // cached navigation keeps the active chain alive

  function stopAI() {
    // Closing the stream no longer stops the answer on the server; cancel the run explicitly.
    const runId = aiRef.current?.runId
    if (runId) platformApi.agentCancelRun(runId).catch(() => {})
    aiRef.current?.abort()
    aiRef.current = null
    setAiBusy(false)
  }

  function askAI() {
    if (!data || aiBusy) return
    stopAI()
    setAiText(''); setAiBusy(true)
    // A new session per request: "regenerate" must not answer on top of the previous turn.
    const handle = platformApi.agentStreamRaw(
      `${data.chain.name}全景解读`, `chain-${active}-${Date.now()}`, (ev) => {
        if (ev.run_id && handle) handle.runId = ev.type === 'done' ? null : ev.run_id
        if (ev.type === 'delta') setAiText((t) => (ev.replace ? ev.text : t + ev.text))
        else if (ev.type === 'error') setAiText((t) => `${t}\n解读失败，${ev.message}`)
      })
    aiRef.current = handle
    handle.promise
      .catch((e) => { if (aiRef.current === handle) setAiText((t) => t + `\n解读失败，${e.message}`) })
      .finally(() => { if (aiRef.current === handle) setAiBusy(false) })
  }

  const activeMeta = chains.find((c) => c.chain_id === active)

  return (
    <div className="chain-page page-frame">
      <header className="page-head">
        <div>
          <h1>行业挖掘</h1>
          <p>{data ? `基准 ${data.benchmark || '未提供'} · 流通市值加权 · 行情截止日未提供` : '按产业链环节比较超额收益与研报热度'}</p>
        </div>
        <div className="page-actions">
          {/* Saving replaces a chain every account shares, so only administrators get the entry. */}
          {canEdit && (
            <button className="btn ghost" aria-haspopup="dialog" onClick={() => setForgeOpen(true)}>新建链</button>
          )}
          <button className="btn ghost" onClick={() => active ? setRefreshKey(k => k + 1) : setCatalogKey(k => k + 1)} disabled={loading || catalogLoading}>
            {loading ? '计算中…' : '刷新'}
          </button>
          <button className="btn" onClick={askAI} disabled={!data || aiBusy}>
            {aiBusy ? '解读生成中…' : 'AI 解读本链'}
          </button>
        </div>
      </header>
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
        {activeMeta && (
          <div className="chain-sub">
            <span className="chain-desc">{activeMeta.desc}</span>
            {activeMeta.drivers?.length > 0 && (
              <span className="chain-drivers">驱动因素 · {activeMeta.drivers.join(' / ')}</span>
            )}
          </div>
        )}
      </div>

      {err && <div role="alert" className="chain-error">{err}　请点击刷新重试。</div>}
      {loading && (
        <div className="chain-loading" role="status">
          <span className="spinner-dot" /> 三源映射与环节指数计算中 (约数秒)…
        </div>
      )}

      {data && !loading && (
        <>
          <div className="chain-grid">
            {data.nodes.map((n) => {
              const m = n.metrics || {}
              const ex = m.excess_120d
              const open = openNode === n.id
              return (
                <div key={n.id} className={`chain-card ${open ? 'open' : ''}`}>
                  <button className="chain-card-head" aria-expanded={open}
                    aria-controls={open ? `chain-evidence-${n.id}` : undefined}
                    onClick={() => setOpenNode(open ? null : n.id)}>
                    <span className="chain-card-title">
                      {n.name}
                      <span className="chain-tier">
                        强 {n.strong_count ?? '—'} · 中 {n.medium_count ?? '—'}
                      </span>
                      <span className="chain-toggle">{open ? '收起证据' : '查看证据'}
                        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true"><path d={open ? 'm6 15 6-6 6 6' : 'm6 9 6 6 6-6'} /></svg>
                      </span>
                    </span>
                    <span className={`chain-excess ${cls(ex)}`}>
                      <b>{fmtPct(ex)}</b>
                      <span>120 交易日超额</span>
                    </span>
                  </button>
                  <div className="chain-metrics">
                    <span>20 交易日超额 <b className={cls(m.excess_20d)}>{fmtPct(m.excess_20d)}</b></span>
                    <span>营收同比中位数 <b>{fmtPct(m.or_yoy_median)}</b></span>
                    <span>近 180 天研报 <b>{n.report_heat_6m == null ? '—' : `${n.report_heat_6m} 篇`}</b></span>
                    {n.chain_mentions > 0 && <span>环节提及 <b>{n.chain_mentions}</b></span>}
                  </div>
                  {!open && <div className="chain-members">
                    {n.members.length > 0 && <span className="chain-ask-label">问预期差</span>}
                    {n.members.slice(0, 6).map((mem) => (
                      <button
                        key={mem.ts_code}
                        className={`member-chip t-${TIER_CLS[mem.tier] || 'weak'}`}
                        aria-label={`问${mem.name}的预期差`}
                        aria-haspopup="dialog"
                        title={mem.evidence}
                        onClick={() => setMember(mem)}
                      >
                        {mem.name}
                        {mem.mainbz_share != null && <em>{mem.mainbz_share}%</em>}
                      </button>
                    ))}
                    {!n.members.length && <span className="text-dim">暂无匹配标的</span>}
                  </div>}
                  {open && (
                    <div id={`chain-evidence-${n.id}`} className="chain-evidence" role="region" aria-label={`${n.name}成员证据`} tabIndex={0}>
                    {n.members.length ? (
                    <table className="grid chain-member-table">
                      <caption>左右滑动查看完整证据和提问入口</caption>
                      <thead>
                        <tr><th>标的</th><th>档位</th><th>主营占比</th><th>主营业务</th><th>近一年研报</th><th>证据</th><th>提问</th></tr>
                      </thead>
                      <tbody>
                        {n.members.map((mem) => (
                          <tr key={mem.ts_code}>
                            <td><strong>{mem.name}</strong><small>{mem.ts_code}</small></td>
                            <td><span className={`tier-dot t-${TIER_CLS[mem.tier] || 'weak'}`}>{mem.tier}</span></td>
                            <td>{mem.mainbz_share != null ? `${mem.mainbz_share}%` : '—'}</td>
                            <td>{mem.mainbz_items || '—'}</td>
                            <td>{mem.report_hits ?? '—'}</td>
                            <td className="evi">{mem.evidence || '—'}</td>
                            <td><button className="btn ghost sm" aria-label={`问${mem.name}的预期差`} aria-haspopup="dialog" onClick={() => setMember(mem)}>问预期差</button></td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                    ) : <p className="text-dim">暂无匹配标的</p>}
                    </div>
                  )}
                </div>
              )
            })}
          </div>

          {(aiText || aiBusy) && (
            <div className="chain-ai">
              <div className="chain-ai-head">
                AI 解读
                {aiBusy && <span className="spinner-dot" />}
                {!aiBusy && aiText && (
                  <button className="btn ghost sm" onClick={askAI}>重新生成</button>
                )}
              </div>
              <div className={`chat-bubble md ${aiBusy ? 'streaming' : ''}`}>
                {aiText ? <Markdownish text={aiText} /> : (
                  <div className="chat-bubble typing"><span></span><span></span><span></span></div>
                )}
              </div>
            </div>
          )}

          <div className="chain-foot text-dim">
            强档主营占比至少 30%，中档占比 10% 至不足 30% 或同时满足行业和研报条件。环节指数取强、中档标的，按流通市值加权。数据来自主营构成、申万二级行业和研报。
          </div>
        </>
      )}

      {member && <QuestionDialog member={member} visible={visible} onClose={() => setMember(null)} />}
      {canEdit && forgeOpen && (
        <ForgeModal visible={visible} onClose={() => setForgeOpen(false)} onCreated={handleCreated} />
      )}
    </div>
  )
}

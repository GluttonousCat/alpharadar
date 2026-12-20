import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { platformApi } from '../platformApi'
import useDialog from '../components/useDialog'
import { reviewTemplate } from './templateReview'
import { acceptEvent, beginAttempt } from '../reports/streamRecovery'

// New-chain modal: dual channels — LLM-generated draft (editable) / hand-written YAML; server validates before saving
export default function ForgeModal({ visible, onClose, onCreated }) {
  const [theme, setTheme] = useState('')
  const [stages, setStages] = useState([])
  const [busy, setBusy] = useState(false)
  const [yamlText, setYamlText] = useState('')
  const [report, setReport] = useState(null)
  const [rounds, setRounds] = useState(0)
  const [err, setErr] = useState('')
  const [generationError, setGenerationError] = useState('')
  const [saving, setSaving] = useState(false)
  const [review, setReview] = useState(null)
  const [confirm, setConfirm] = useState('')
  const [accepted, setAccepted] = useState(false)
  const forgeRef = useRef(null)
  const decision = useRef(null)
  const draft = useRef(null)
  const wasReviewing = useRef(false)
  const dialog = useDialog(visible, requestClose)

  useEffect(() => () => {
    forgeRef.current?.handle.abort()
    forgeRef.current = null
  }, [])
  useLayoutEffect(() => {
    if (!visible) return
    if (confirm || review) decision.current?.focus()
    else if (wasReviewing.current) draft.current?.focus()
    wasReviewing.current = Boolean(confirm || review)
  }, [confirm, review, visible])

  function requestClose() {
    if (saving) return
    if (confirm) setConfirm('')
    else if (review) setReview(null)
    else if (busy || yamlText.trim() || theme.trim()) setConfirm('discard')
    else onClose()
  }

  function generate() {
    const t = theme.trim()
    if (!t || busy || saving || review) return
    if (yamlText.trim() && confirm !== 'generate') {
      setConfirm('generate')
      return
    }
    const attempt = beginAttempt(forgeRef.current, t)
    if (!attempt) return
    forgeRef.current?.handle.abort()
    forgeRef.current = attempt
    if (generationError) draft.current?.focus({ preventScroll: true })
    setConfirm(''); setBusy(true); setErr(''); setGenerationError(''); setStages([])
    // The validation report belongs to the old YAML until replacement data arrives.
    function receive(ev) {
      const next = acceptEvent(forgeRef.current, attempt, ev, navigator.onLine)
      if (!next) return
      forgeRef.current = next
      if (ev.type === 'stage') {
        setStages((s) => [...s.map((x) => ({ ...x, ok: true })), { message: ev.message, ok: false }])
      } else if (ev.type === 'data') {
        setYamlText(ev.yaml || '')
        setReport(ev.report || null)
        setRounds(ev.rounds || 0)
      }
      if (!next.pending) {
        setBusy(false)
        if (next.error) setGenerationError(next.error)
        else setStages((s) => s.map((x) => ({ ...x, ok: true })))
      }
    }
    attempt.handle = platformApi.forgeChainRaw(t, receive)
    const end = (error) => {
      if (!attempt.handle.signal.aborted) receive({ type: 'end', error })
    }
    attempt.handle.promise.then(end, end)
  }

  async function save() {
    if (!yamlText.trim() || busy || saving) return
    setSaving(true); setErr('')
    try {
      // Re-read the shared catalog again on confirmation. A changed target
      // needs a fresh decision, even when the draft itself hasn't changed.
      const { chains } = await platformApi.chains()
      if (!Array.isArray(chains)) throw new Error('无法核对共享模板目录，请重试。')
      const next = reviewTemplate(yamlText, chains)
      if (!review || JSON.stringify(review) !== JSON.stringify(next)) {
        if (review) setErr('目录已更新，请重新核对保存目标。')
        setAccepted(false)
        setReview(next)
        return
      }
      const r = await platformApi.saveChain(yamlText)
      onCreated(r.chain_id)
      onClose()
    } catch (e) {
      setErr(e.message)
    } finally {
      setSaving(false)
    }
  }

  return (
    <dialog className="modal forge-panel" ref={dialog} aria-labelledby="forge-heading">
      <div className="forge-head">
        <h2 id="forge-heading">新建产业链</h2>
        <button className="btn ghost sm" onClick={requestClose} disabled={saving}>{review || confirm ? '返回编辑' : '关闭'}</button>
      </div>
      <div className="forge-content">
        <label htmlFor="chain-theme">产业链主题</label>
        <div className="forge-theme">
          <input
            id="chain-theme"
            value={theme}
            onChange={(e) => { setTheme(e.target.value); setGenerationError('') }}
            onKeyDown={(e) => { if (e.key === 'Enter' && !e.nativeEvent.isComposing && e.keyCode !== 229) generate() }}
            placeholder="例如磷化工、存储或低空经济"
            disabled={busy || saving || Boolean(confirm || review)}
          />
          <button className="btn ghost" onClick={generate} disabled={busy || saving || !theme.trim() || Boolean(confirm || review)}>
            {busy ? '生成中…' : '生成草稿'}
          </button>
        </div>
        {stages.length > 0 && (
          <div className="agent-steps">
            {stages.map((s, i) => (
              <div key={i} className={`agent-step ${s.ok ? 'ok' : busy ? 'active' : 'failed'}`}>
                <span className="agent-dot">{s.ok ? '✓' : busy ? '' : '×'}</span>{s.message}
              </div>
            ))}
          </div>
        )}
        <label htmlFor="chain-yaml">模板草稿 · YAML</label>
        <textarea
          id="chain-yaml"
          ref={draft}
          className="forge-yaml"
          value={yamlText}
          readOnly={busy || saving || Boolean(confirm || review)}
          onChange={(e) => { setYamlText(e.target.value); setReport(null); setErr('') }}
          spellCheck={false}
          placeholder="输入主题生成草稿，或在这里粘贴 YAML 模板。"
        />
        {report && (
          <div className="forge-report">
            <div className="forge-report-head">
              主营构成披露中命中的股票数{rounds > 1 ? ' · 已自动修正一轮' : ''}
            </div>
            {report.nodes.map((n) => (
              <div key={n.id} className="forge-report-node">
                <span className={`forge-node-name ${n.total_stocks === 0 ? 'miss' : ''}`}>
                  {n.name} <em>{n.total_stocks}只</em>
                </span>
                {n.keywords.map((kw) => (
                  <span key={kw.keyword} className={`kw-chip ${kw.stocks === 0 ? 'miss' : 'hit'}`}
                    title={kw.samples?.length ? `样例: ${kw.samples.join(' / ')}` : ''}>
                    {kw.keyword} {kw.stocks}
                  </span>
                ))}
              </div>
            ))}
          </div>
        )}
      </div>
      {generationError && !confirm && !review && <div className="chain-error stream-retry" role="alert">
        <span>{generationError}</span>
        <button className="btn ghost" aria-label="重试锻造" disabled={saving} onClick={generate}>重试</button>
      </div>}
      {err && <div className="chain-error" role="alert">{err}</div>}
      {confirm ? <div className="forge-actions" role="alert">
        <span ref={decision} tabIndex={-1}>{confirm === 'discard' ? '关闭后，未保存的主题和草稿会丢失。' : '重新生成会替换当前草稿。'}</span>
        <button className="btn ghost" onClick={() => setConfirm('')}>继续编辑</button>
        <button className="btn" onClick={confirm === 'discard' ? onClose : generate}>
          {confirm === 'discard' ? '放弃并关闭' : '确认重新生成'}
        </button>
      </div> : review ? <div className="forge-actions">
        <div className="forge-review" role="status" ref={decision} tabIndex={-1}>
          {review.kind === 'replace' ? <strong>将替换共享模板「{review.previous}」{review.count != null && `（原有 ${review.count} 个环节）`}</strong>
            : review.kind === 'add' ? <strong>目录中未找到相同标识，将新增共享模板</strong>
              : <strong>未识别出唯一的 chain_id，保存可能覆盖已有模板</strong>}
          {review.id && <span>草稿标识 <code>{review.id}</code>{review.name && ` · ${review.name}`}</span>}
          <span>所有账号都将使用这份模板。同一标识会整份替换，保存后立即生效。</span>
          {review.kind !== 'add' && <label className="forge-accept">
            <input type="checkbox" checked={accepted} onChange={e => setAccepted(e.target.checked)} disabled={saving} />
            我已核对草稿，允许替换同标识的共享模板
          </label>}
        </div>
        <button className="btn ghost" disabled={saving} onClick={() => setReview(null)}>取消</button>
        <button className="btn" disabled={saving || (review.kind !== 'add' && !accepted)} onClick={save}>
          {saving ? '保存中…' : review.kind === 'replace' ? '确认替换并分析' : review.kind === 'add' ? '确认新增并分析' : '接受覆盖风险并保存'}
        </button>
      </div> : <div className="forge-actions">
        <span>模板由所有账号共享。保存前请核对模板标识。</span>
        <button className="btn" onClick={save} disabled={busy || saving || !yamlText.trim()}>
          {saving ? '核对中…' : '核对并保存'}
        </button>
      </div>}
    </dialog>
  )
}

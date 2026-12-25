import { useCallback, useEffect, useRef, useState } from 'react'
import { platformApi, auth } from '../platformApi'
import useConfirm from '../components/useConfirm'
import { usePageVisible } from '../hooks/usePageVisible'
import { startPolling } from '../lib/polling'
import RuleBuilder from './RuleBuilder'
import { isStaged, newRequestId, opportunityNames, poolNames, statusNames, summarizeDraft } from './workspaceRules'
import './workspace.css'

const firstDate = '2026-01-01'
const coverageNames = { minute: '分钟线', daily: '日K', factors: '复权因子', price_limits: '涨跌停' }

function DataAvailability({ availability, error, onRetry }) {
  const coverage = availability?.coverage ?? Object.entries(availability?.sources ?? {})
    .map(([kind, available_end]) => ({ kind, available_end }))
  const availableEnd = availability?.available_end
  const missing = coverage.filter((row) => !row.available_end)
  const limiting = availableEnd ? coverage.filter((row) => row.available_end === availableEnd) : missing
  const names = limiting.map((row) => coverageNames[row.kind] || row.kind).join('、')
  return <section className="quant-panel quant-availability" aria-label="本地回测数据可用性">
    <strong>{availableEnd ? `本地回测数据可用至 ${availableEnd}` : `本地回测数据${error ? '覆盖读取失败' : availability ? '尚未就绪' : '覆盖读取中…'}`}</strong>
    <details>
      <summary>覆盖明细与受限原因</summary>
      {coverage.length > 0 && <table className="quant-table">
        <thead><tr><th scope="col">数据类别</th><th scope="col">覆盖到</th><th scope="col">说明</th></tr></thead>
        <tbody>{coverage.map(({ kind, available_end, note }) => <tr key={kind}>
          <th scope="row">{coverageNames[kind] || kind}</th><td>{available_end || '无数据'}</td><td>{note || '运行时逐股检查覆盖。'}</td>
        </tr>)}</tbody>
      </table>}
      {!error && <p className="quant-notice">{names && (availableEnd ? `${names}最早截止，决定共同可用上限。` : `${names}缺少本地数据，暂无共同可用上限。`)}回测需要四类数据共同覆盖，运行时还会逐股检查。</p>}
    </details>
    {error && <div className="quant-notice error" role="alert">无法读取数据覆盖区间。{error} <button className="btn ghost sm" type="button" onClick={onRetry}>重试覆盖查询</button></div>}
  </section>
}

function NumberField({ label, value, onChange, min, max, step = 'any', hint }) {
  return <label className="quant-field"><span>{label}</span><input type="number" value={value} min={min} max={max} step={step} required onChange={(e) => onChange(e.target.value === '' ? '' : Number(e.target.value))} />{hint && <small>{hint}</small>}</label>
}

export default function StrategyWorkspace({ active, onView }) {
  const visible = usePageVisible()
  const nameInput = useRef(null)
  const [catalog, setCatalog] = useState({ drafts: [], tasks: [] })
  const [draft, setDraft] = useState(null)
  const [text, setText] = useState('')
  const [generation, setGeneration] = useState(null)
  const [confirmed, setConfirmed] = useState(false)
  const [busy, setBusy] = useState('')
  const [catalogError, setCatalogError] = useState('')
  const [availabilityError, setAvailabilityError] = useState('')
  const [generationError, setGenerationError] = useState('')
  const [actionError, setActionError] = useState('')
  const [notice, setNotice] = useState('')
  const [draftState, setDraftState] = useState('未保存')
  const [dirty, setDirty] = useState(false)
  const [undo, setUndo] = useState(null)
  const [restoreNotice, setRestoreNotice] = useState('')
  const [confirm, confirmDialog] = useConfirm()
  const [source, setSource] = useState('')
  const [start, setStart] = useState('2026-01-01')
  const [end, setEnd] = useState(() => {
    const d = new Date(); d.setDate(d.getDate() - 1)
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
  })
  const [sampleLimit, setSampleLimit] = useState(200)
  const [availability, setAvailability] = useState(null)
  const mounted = useRef(false)
  const restored = useRef(false)
  const pendingRequest = useRef(null)
  const [savedDraftId, setSavedDraftId] = useState('')
  const [availabilityRevision, setAvailabilityRevision] = useState(0)
  const endEdited = useRef(false)
  const workspace = useRef(null)
  const [currentSection, setCurrentSection] = useState('quant-rules')
  // Drafts live per account in this browser only; no token or server state is stored here.
  const draftKey = `radar:quant-draft:${auth.getUser()?.user_id ?? 'anonymous'}`
  const readSavedDraft = useCallback(() => {
    try {
      const saved = JSON.parse(localStorage.getItem(draftKey))
      if (saved?.version === 1 && saved.draft?.name) return saved
    } catch { /* Storage can be unavailable or hold an older format. */ }
    return null
  }, [draftKey])
  const clearSavedDraft = useCallback(() => {
    try { localStorage.removeItem(draftKey) } catch { /* Best effort: the page still works. */ }
  }, [draftKey])
  const dirtyVersion = useRef(0)
  const catalogRequest = useRef(null)

  const refresh = useCallback(async () => {
    if (!mounted.current) return
    catalogRequest.current?.abort()
    const controller = new AbortController()
    catalogRequest.current = controller
    try {
      const data = await platformApi.quantWorkspace({ signal: controller.signal })
      if (!controller.signal.aborted) {
        setCatalogError('')
        setCatalog(data)
        setDraft((current) => current || data.defaults)
      }
    } catch (e) {
      if (!controller.signal.aborted) setCatalogError(e.message)
    }
  }, [])

  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false; catalogRequest.current?.abort() }
  }, [])

  useEffect(() => {
    const availabilityController = new AbortController()
    setAvailabilityError('')
    platformApi.quantAvailability({ signal: availabilityController.signal }).then((data) => {
      if (availabilityController.signal.aborted) return
      setAvailability(data)
      if (!endEdited.current && data.available_end >= firstDate) {
        setEnd((current) => current > data.available_end ? data.available_end : current)
      }
    }).catch((e) => { if (!availabilityController.signal.aborted) setAvailabilityError(e.message) })
    return () => availabilityController.abort()
  }, [availabilityRevision])

  useEffect(() => {
    if (!active || !visible) return
    const stop = startPolling(refresh, { interval: 4000, pauseWhenHidden: true })
    return () => {
      stop()
      catalogRequest.current?.abort()
    }
  }, [active, visible, refresh])

  // A draft that was never saved must survive a reload, so the latest edits stay in this browser.
  useEffect(() => {
    if (!dirty || !draft) return
    const timer = setTimeout(() => {
      try {
        localStorage.setItem(draftKey, JSON.stringify({ version: 1, saved_at: Date.now(), draft, text, start, end, sampleLimit }))
      } catch { /* The in-page draft still works without storage. */ }
    }, 400)
    return () => clearTimeout(timer)
  }, [dirty, draft, draftKey, text, start, end, sampleLimit])

  // Restore once, before the first catalog read replaces the empty draft with the defaults.
  useEffect(() => {
    if (draft || restored.current) return
    restored.current = true
    const saved = readSavedDraft()
    if (!saved) return
    setDraft(saved.draft)
    setText(saved.text || '')
    if (saved.start) setStart(saved.start)
    if (saved.end) { endEdited.current = true; setEnd(saved.end) }
    if (saved.sampleLimit !== undefined) setSampleLimit(saved.sampleLimit)
    setDirty(true)
    setDraftState('未保存')
    setRestoreNotice(`已恢复上次未保存的草稿（${new Date(saved.saved_at).toLocaleString('zh-CN')}）。`)
  }, [draft, readSavedDraft])

  // The overwritten draft stays recoverable for a few seconds; a longer window hides the loss.
  useEffect(() => {
    if (!undo) return
    const timer = setTimeout(() => setUndo(null), 12000)
    return () => clearTimeout(timer)
  }, [undo])

  const snapshot = () => ({ draft, text, generation, confirmed, source, draftState, dirty, savedDraftId, start, end, sampleLimit })

  const changeRange = () => {
    pendingRequest.current = null
    setNotice('')
    setActionError('')
    setDraftState((state) => state === '已提交回测' ? '策略已保存' : state)
  }
  const change = (group, key, value) => {
    dirtyVersion.current += 1
    setDirty(true)
    changeRange()
    setDraftState('未保存')
    setDraft((current) => group ? { ...current, [group]: { ...current[group], [key]: value } } : { ...current, [key]: value })
    setConfirmed(false)
  }
  const loadConfig = async (row) => {
    const { spec, request } = row
    // Loading a version or copying a run replaces everything on screen: ask first when the
    // current draft still holds edits, and keep the previous state for the undo window.
    if (dirty && !(await confirm({
      title: '覆盖当前草稿？',
      message: `当前「${draft.name || '未命名策略'}」有未保存的修改，加载「${spec.name}」后这些修改会被替换。`,
      confirmLabel: '覆盖草稿',
      danger: true,
    }))) return
    const previous = snapshot()
    dirtyVersion.current += 1
    changeRange()
    setDraft(spec)
    setGenerationError('')
    setGeneration(spec.unresolved_requirements?.length || spec.interpretation_notes?.length
      ? { assumptions: spec.interpretation_notes || [], unsupported: spec.unresolved_requirements || [] }
      : null)
    setConfirmed(false)
    setDraftState(request ? '未保存' : '策略已保存')
    setSavedDraftId(request ? '' : row.id)
    setSource(`${request ? '复制自运行记录' : '已加载版本'} · ${spec.name} · ${new Date(row.created_at).toLocaleString('zh-CN')}`)
    setDirty(false)
    setRestoreNotice('')
    clearSavedDraft()
    setUndo(previous)
    if (request) {
      endEdited.current = true
      setStart(request.start)
      setEnd(request.end)
      setSampleLimit(request.sample_limit)
      nameInput.current.focus({ preventScroll: true })
      nameInput.current.closest('section').scrollIntoView({ block: 'start' })
    }
  }
  const undoDraft = () => {
    if (!undo) return
    changeRange()
    setDraft(undo.draft); setText(undo.text); setGeneration(undo.generation); setConfirmed(undo.confirmed)
    setSource(undo.source); setDraftState(undo.draftState); setStart(undo.start); setEnd(undo.end); setSampleLimit(undo.sampleLimit)
    setSavedDraftId(undo.savedDraftId)
    setDirty(undo.dirty)
    if (!undo.dirty) clearSavedDraft()
    setRestoreNotice('')
    setUndo(null)
    setNotice('已恢复被覆盖的草稿。')
  }
  const discardDraft = () => {
    clearSavedDraft()
    setRestoreNotice('')
    if (!catalog.defaults) return
    changeRange()
    setDraft(catalog.defaults); setText(''); setGeneration(null); setConfirmed(false); setSource('')
    setDirty(false); setDraftState('未保存'); setUndo(null)
    setSavedDraftId('')
    setNotice('已放弃本地草稿，恢复默认配置。')
  }
  const generate = async () => {
    setBusy('generate')
    setGenerationError('')
    const version = dirtyVersion.current
    try {
      const result = await platformApi.quantGenerate({ text, base: draft })
      if (!mounted.current) return
      if (version !== dirtyVersion.current) { setGenerationError('生成期间输入已修改，请重新生成草稿。'); return }
      const previous = snapshot()
      changeRange()
      setDraftState('未保存')
      setDirty(true)
      setRestoreNotice('')
      setUndo(previous)
      setSource('根据交易逻辑生成，请核对规则和参数。')
      setDraft(result.draft); setGeneration(result); setConfirmed(false); pendingRequest.current = null
    } catch (e) { if (mounted.current) setGenerationError(e.message) }
    finally { if (mounted.current) setBusy('') }
  }
  const save = async (run = false) => {
    setBusy(run ? 'run' : 'save'); setActionError(''); setNotice('')
    try {
      let draftId = savedDraftId
      if (!run || dirty || !draftId) {
        const saved = await platformApi.quantSaveDraft(draft)
        if (!mounted.current) return
        draftId = saved.id
        pendingRequest.current = null
        setSavedDraftId(draftId); setDraftState('策略已保存'); setDirty(false); setRestoreNotice(''); clearSavedDraft()
      }
      if (run) {
        pendingRequest.current ??= { draft_id: draftId, request_id: newRequestId(), start, end, sample_limit: sampleLimit }
        await platformApi.quantSubmit(pendingRequest.current)
        pendingRequest.current = null
        if (mounted.current) setDraftState('已提交回测')
      }
      if (mounted.current) setNotice(run ? '已提交后台回测，可以离开页面，稍后在运行记录查看结果。' : '策略版本已保存。每次保存生成独立版本，旧回测配置保持冻结。')
      await refresh()
    } catch (e) {
      if (mounted.current) setActionError(run && pendingRequest.current
        ? `策略已保存，回测提交未确认。请查看运行记录或重试。 ${e.message}`
        : `策略保存失败。 ${e.message}`)
    }
    finally { if (mounted.current) setBusy('') }
  }

  if (!draft) return <div className="quant-empty">{catalogError
    ? <p role="alert">无法打开工作台，正在自动重试。{catalogError}</p>
    : '正在打开策略创作工作台…'}</div>
  const e = draft.entry, x = draft.execution, staged = isStaged(draft), custom = draft.mode === 'rules'
  const field = (group, key, label, options = {}) => <NumberField key={key} label={label} value={draft[group][key]} onChange={(value) => change(group, key, value)} {...options} />

  const unsupported = !!draft.unresolved_requirements?.length || !!generation?.unsupported.length
  const needsReview = !!generation && !confirmed
  const cap = availability?.available_end
  const outOfRange = cap && (start > cap || end > cap)
  const dateError = cap && cap < firstDate ? `共同覆盖截至 ${cap}，暂无 ${firstDate} 起的可选日期。`
    : outOfRange ? `日期超出本地数据覆盖上限。可选范围为 ${firstDate} 至 ${cap}，开始日期须早于或等于结束日期。` : ''
  const reuseVersion = !dirty && savedDraftId
  const runLabel = reuseVersion ? `用版本 ${savedDraftId.slice(0, 8)} 回测` : '保存新版本并回测'
  const sections = [
    ['quant-rules', '规则', '已填'], ['quant-risk', '风险', '已填'],
    ['quant-preview', '预览', unsupported ? '有错误' : needsReview ? '待确认' : '已填'],
    ['quant-test', '测试', dateError ? '有错误' : cap ? '已填' : '待确认'],
  ]

  const goTo = (target) => {
    if (!target) return
    const section = target.closest('[data-quant-section]')
    setCurrentSection(section?.id || 'quant-rules')
    for (let parent = target.parentElement; parent && parent !== workspace.current; parent = parent.parentElement) {
      if (parent.tagName === 'DETAILS') parent.open = true
    }
    target.focus({ preventScroll: true })
    target.scrollIntoView({ block: 'start' })
  }
  const review = () => {
    const root = workspace.current
    goTo(root.querySelector('[data-quant-blocker], form :is(input, select, textarea):invalid, #quant-date-error') || root.querySelector('#quant-preview'))
  }

  return <div className="quant-workspace" ref={workspace}>
    <DataAvailability availability={availability} error={availabilityError} onRetry={() => setAvailabilityRevision((v) => v + 1)} />
    <nav className="quant-workspace-nav" aria-label="工作台区块">
      {sections.map(([id, label, status]) => <a key={id} href={`#${id}`} aria-current={currentSection === id ? 'location' : undefined}
        onClick={(event) => { event.preventDefault(); goTo(workspace.current.querySelector(`#${id}`)) }}>
        {label} <small className="quant-nav-status">{status}</small><small className="quant-nav-invalid">有错误</small>
      </a>)}
    </nav>
    <section className="quant-panel quant-description">
      <div className="quant-section-title">
        <h2><label htmlFor="quant-prompt">描述交易逻辑</label></h2>
        <span>可选，也可直接编辑下方规则</span>
      </div>
      <div className="quant-composer">
        <textarea id="quant-prompt" className="quant-prompt" value={text}
          onChange={(event) => { setText(event.target.value); dirtyVersion.current += 1; setDirty(true); changeRange(); setDraftState('未保存') }}
          readOnly={busy === 'save' || busy === 'run'}
          placeholder="例如：60F 收盘价上穿 MA13，且 RSI14 大于 40 时买入。跌破 MA21 离场，按买入价止损 3%、止盈 8%，最多持有 20 个交易日。"
          maxLength={4000} rows={2} />
        <small>至少输入 5 个字符，可组合均线、RSI、MACD、量能和突破条件。</small>
        <button className="btn ghost" type="button" disabled={!!busy || text.trim().length < 5} onClick={generate}>
          {busy === 'generate' ? '正在理解策略…' : '生成规则草稿'}
        </button>
      </div>
      {generationError && <div className="quant-notice error" role="alert">未更新规则草稿。{generationError}</div>}
      {generation && <div className="quant-generation"><strong>模型解释与待确认事项</strong><p>以下为生成时的解释；编辑后以当前规则预览与冻结配置为准。</p><ul>{generation.assumptions.map((item, i) => <li key={i}>{item}</li>)}</ul>{generation.unsupported.length > 0 && <div className="quant-notice error" data-quant-blocker tabIndex={-1}><strong>以下要求尚不能执行</strong><ul>{generation.unsupported.map((item, i) => <li key={i}>{item}</li>)}</ul><p>请修改描述并重新生成，或清除这次生成结果后改用表单定义策略。</p><button className="btn ghost" onClick={() => { setGeneration(null); change(null, 'interpretation_notes', []); change(null, 'unresolved_requirements', []) }}>明确移除未支持要求，改用表单配置</button></div>}</div>}
    </section>
    <form onSubmit={(event) => event.preventDefault()}><fieldset disabled={!!busy}>
      <section className="quant-panel quant-definition" id="quant-rules" data-quant-section tabIndex={-1}>
        <div className="quant-section-title">
          <h2>策略定义</h2>
          <span className="quant-draft-state" role="status">{draftState}</span>
          <select aria-label="加载已保存的策略版本" value="" disabled={!!busy || !catalog.drafts.length}
            onChange={(event) => {
              const row = catalog.drafts.find((d) => d.id === event.target.value)
              if (row) loadConfig(row)
            }}>
            <option value="" disabled>{catalog.drafts.length ? '加载已保存的版本' : '暂无已保存的版本'}</option>
            {catalog.drafts.map((row) => <option key={row.id} value={row.id}>{row.spec.name} · {new Date(row.created_at).toLocaleString('zh-CN')}</option>)}
          </select>
        </div>
        {source && <div className="quant-source" role="status">{source}</div>}
        {restoreNotice && <div className="quant-notice quant-restore" role="status">
          <span>{restoreNotice}</span>
          {catalog.defaults && <button className="btn ghost sm" type="button" onClick={discardDraft}>放弃草稿，恢复默认</button>}
        </div>}
        {undo && <div className="quant-notice quant-undo" role="status">
          <span>已覆盖原来的草稿</span>
          <button className="btn ghost sm" type="button" onClick={undoDraft}>撤销</button>
        </div>}
        <div className="quant-form-grid"><label className="quant-field"><span>策略名称</span><input ref={nameInput} required maxLength={80} value={draft.name} onChange={(event) => change(null, 'name', event.target.value)} /></label><label className="quant-field"><span>股票池</span><select value={draft.universe} onChange={(event) => change(null, 'universe', event.target.value)}>{Object.entries(poolNames).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label><label className="quant-field"><span>创作方式</span><select value={draft.mode || 'template'} onChange={(event) => { const mode = event.target.value; change(null, 'mode', mode); if (mode === 'rules') { change(null, 'rules', draft.rules || catalog.defaults.rules); change('execution', 'entry_plan', 'single'); change('execution', 'exit_plan', 'single') } }}><option value="rules">自由组合规则</option><option value="template">已有60F形态模板</option></select></label></div>
        {custom ? <RuleBuilder value={draft.rules} onChange={(value) => change(null, 'rules', value)} /> : <><label className="quant-field"><span>60F机会类型</span><select value={e.family} onChange={(event) => change('entry', 'family', event.target.value)}>{Object.entries(opportunityNames).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label>        <details className="quant-advanced"><summary>入场细则与形态阈值 · M8 / M13 / M21</summary><div className="quant-form-grid">{field('entry', 'min_body_atr', '最小阳线实体 / ATR', { min: .01, max: 3 })}{field('entry', 'min_volume_ratio', '最小量比', { min: .01, max: 5 })}{field('entry', 'cooldown_bars', '信号冷却 / 60F根数', { min: 1, max: 120, step: 1 })}{field('entry', 'divergence_improvement_atr', '底背离DIF改善 / ATR', { min: .001, max: 1 })}{field('entry', 'pullback_depth_atr', '回调深度上限 / ATR', { min: .01, max: 10 })}{field('entry', 'stop_buffer_atr', '结构止损缓冲 / ATR', { min: .01, max: 3 })}{field('entry', 'min_daily_amount', '20日日均成交额 / 元', { min: 1, max: 10000000000 })}</div></details></>}

      </section>
      <section className="quant-panel" id="quant-risk" data-quant-section tabIndex={-1}><div className="quant-section-title"><h2>资金、风险与离场</h2><span>计划风险受约束 · 跳空仍可能超出</span></div><div className="quant-form-grid">
        {field('execution', 'initial_cash', '初始资金 / 元', { min: 10000, max: 100000000 })}{field('execution', 'max_positions', '最多持仓 / 只', { min: 1, max: 30, step: 1 })}
        <NumberField label="单股计划仓位 / %" value={x.position_weight === '' ? '' : +(x.position_weight * 100).toFixed(4)} min={.1} max={100} onChange={(value) => change('execution', 'position_weight', value === '' ? '' : value / 100)} />
        {field('execution', 'risk_budget_pct', '单股账户初始风险预算 / %', { min: .01, max: 1 })}
        {custom ? <>{field('rules', 'stop_loss_pct', '买入价计划止损 / %', { min: .01, max: 5 })}<label className="quant-field"><span>买入价计划止盈 / %（可不设置）</span><input type="number" min={.01} max={100} step="any" value={draft.rules.take_profit_pct ?? ''} placeholder="留空，仅按离场条件 / 超时退出" onChange={(event) => change('rules', 'take_profit_pct', event.target.value === '' ? null : Number(event.target.value))} /></label>{field('rules', 'min_daily_amount', '20日日均成交额 / 元（0关闭）', { min: 0, max: 10000000000 })}</> : <>
        {field('entry', 'min_risk_pct', '最小结构止损距离 / %', { min: .01, max: 4 })}{field('entry', 'max_risk_pct', '最大结构止损距离 / %', { min: .01, max: 5, hint: '用于筛除离失效位过远的机会，不是固定止损率。' })}
        <label className="quant-field"><span>买入计划</span><select value={x.entry_plan} onChange={(event) => change('execution', 'entry_plan', event.target.value)}><option value="single">单次买入</option><option value="442">40% / 40% / 20%</option><option value="532">50% / 30% / 20%</option></select></label><label className="quant-field"><span>卖出计划</span><select value={x.exit_plan} onChange={(event) => change('execution', 'exit_plan', event.target.value)}><option value="single">单次卖出</option><option value="442">40% / 40% / 20%</option><option value="532">50% / 30% / 20%</option></select></label>
</>}
        {field('execution', 'max_holding_bars', '最长持有 / 交易日', { min: 1, max: 120, step: 1 })}
        {!custom && !staged && <><label className="quant-field"><span>离场模式</span><select value={x.exit_policy} onChange={(event) => change('execution', 'exit_policy', event.target.value)}><option value="legacy">结构止损 + R目标</option><option value="protected">盈利保护 + ATR跟踪 + R目标</option><option value="reversal">反弹失败与ATR跟踪 · 无固定R目标</option></select></label>{x.exit_policy !== 'reversal' && field('execution', 'take_profit_r', '目标止盈 / R', { min: .1, max: 20 })}{x.exit_policy !== 'legacy' && <>{field('execution', 'protect_after_r', '盈利保护启动 / R', { min: .1, max: x.exit_policy === 'reversal' ? 2 : 10 })}{field('execution', 'trail_atr', '跟踪止损 / ATR', { min: .1, max: 10 })}{field('execution', 'failure_bars', '均线失守确认 / 日', { min: 1, max: 10, step: 1 })}</>}</>}
        {!custom && staged && <>{field('execution', 'profit_first_pct', '首档止盈 / 成本保护启动 / %', { min: .1, max: 50 })}{x.exit_plan !== 'single' && field('execution', 'profit_second_pct', '第二档止盈 / %', { min: .1, max: 100 })}</>}
      </div>{!custom && <label className="quant-check"><input type="checkbox" checked={x.trend_exit} onChange={(event) => change('execution', 'trend_exit', event.target.checked)} />启用60F均线失效离场</label>}{custom && <p className="quant-rule-help">组合规则首版采用单次进出，不隐含模板均线离场；442/532可在已有60F模板模式使用。</p>}<details className="quant-advanced"><summary>费用与成交假设</summary><div className="quant-form-grid">{field('execution', 'commission_rate', '双边佣金 / 小数', { min: 0, max: .01 })}{field('execution', 'minimum_commission', '最低佣金 / 元', { min: 0, max: 100 })}{field('execution', 'stamp_tax', '卖方印花税 / 小数', { min: 0, max: .01 })}{field('execution', 'transfer_fee', '双边过户费 / 小数', { min: 0, max: .01 })}{field('execution', 'slippage', '单边滑点 / 小数', { min: 0, max: .02 })}</div><p>使用真实涨跌停价、逐批T+1、整手与共享现金约束；参与率固定为前一根成交量的1%。</p></details></section>
      <section className="quant-panel quant-rule-preview" id="quant-preview" data-quant-section tabIndex={-1}><div className="quant-section-title"><h2>规则预览</h2><span>这份配置将随回测保存</span></div><ol>{summarizeDraft(draft).map((line) => <li key={line}>{line}</li>)}</ol><details><summary>查看完整配置 JSON</summary><pre>{JSON.stringify(draft, null, 2)}</pre></details>{generation && !generation.unsupported.length && <label className="quant-check"><input type="checkbox" checked={confirmed} onChange={(event) => setConfirmed(event.target.checked)} />已检查生成规则及参数，确认按上述配置回测</label>}</section>
      <section className="quant-panel quant-run" id="quant-test" data-quant-section tabIndex={-1}>
        <div className="quant-section-title"><h2>测试区间</h2><span>后台串行运行，可离开页面</span></div>
        <div className="quant-form-grid">
          <label className="quant-field"><span>开始日期</span>
            <input type="date" min={firstDate} max={cap && (!end || cap < end) ? cap : end || undefined} value={start} required aria-describedby={dateError ? 'quant-date-error' : undefined} onChange={(event) => { setStart(event.target.value); changeRange() }} />
          </label>
          <label className="quant-field"><span>结束日期</span>
            <input type="date" min={start || firstDate} max={cap || undefined} value={end} required aria-describedby={dateError ? 'quant-date-error' : undefined} onChange={(event) => { endEdited.current = true; setEnd(event.target.value); changeRange() }} />
          </label>
          <label className="quant-field"><span>运行规模</span>
            <select value={sampleLimit} onChange={(event) => { setSampleLimit(Number(event.target.value)); changeRange() }}>
              <option value={50}>快速检查 · 前50只</option>
              <option value={200}>快速检查 · 前200只</option>
              <option value={0}>所选股票池 · 全量</option>
            </select>
            <small>快速检查按代码取样，不能代表整个股票池。</small>
          </label>
        </div>
        {dateError && <p className="quant-notice error" id="quant-date-error" role="alert" tabIndex={-1}>{dateError}</p>}
        <div className="quant-workspace-actions">
          <span><strong>{draftState}</strong> · 只使用本地已入库行情，不下单。</span>
          <div>
            <button className="btn ghost" type="button" disabled={!!busy} onClick={() => save(false)}>
              {busy === 'save' ? '保存中…' : '保存策略版本'}
            </button>
            <button className="btn" type="button" title={reuseVersion ? `策略版本 ${savedDraftId}` : undefined} disabled={!!busy || unsupported || needsReview || !cap || !!dateError}
              onClick={(event) => { if (event.currentTarget.form.reportValidity()) save(true) }}>
              {busy === 'run' ? '提交中…' : runLabel}
            </button>
          </div>
        </div>
        <p className="quant-caption">保存策略版本：1 个版本、0 个任务。回测：{reuseVersion ? 0 : 1} 个新版本、1 个任务。{pendingRequest.current && '重试沿用原提交编号。'}</p>
        {(unsupported || needsReview) && <p className="quant-caption">{unsupported
          ? '请先处理交易逻辑中尚不能执行的要求，再运行回测。'
          : '请先在规则预览中确认生成的规则和参数。'}</p>}
        {actionError && <div className="quant-notice error" role="alert">{actionError}</div>}
        {notice && <div className="quant-notice" role="status">{notice}</div>}
      </section>
    </fieldset></form>
    {active && <button className="btn ghost quant-review-shortcut" type="button" onClick={review}>去核对</button>}
    <section className="quant-panel quant-history">
      <div className="quant-section-title">
        <h2 id="quant-history-heading">我的运行记录</h2><span>自动刷新 · 规则与结果独立留存</span>
      </div>
      {catalogError && <div className="quant-notice error" role="alert">更新策略版本与运行记录失败，正在自动重试。{catalogError}</div>}
      {!!catalog.tasks.length && <div className="quant-scroll" tabIndex={0} role="region" aria-labelledby="quant-history-heading">
        <table className="quant-table" aria-labelledby="quant-history-heading">
          <thead><tr><th scope="col">策略 / 区间</th><th scope="col">状态与进度</th><th scope="col">收益 / 回撤</th><th scope="col">操作</th></tr></thead>
          <tbody>{catalog.tasks.map((task) => <tr key={task.id}>
            <td>{task.spec.name}
              <small>{task.request.start} — {task.request.end} · {task.request.sample_limit ? `前${task.request.sample_limit}只` : '全量'}</small>
              <small>{new Date(task.created_at).toLocaleString('zh-CN')}</small>
            </td>
            <td>
              <span className={`quant-task-status ${task.status}`}>{statusNames[task.status]}</span>
              <small>{task.progress}{task.status === 'running' && task.total ? ` ${task.completed || 0} / ${task.total}` : ''}</small>
            </td>
            <td><span className="quant-metric-label">收益 / 回撤 </span>{task.metrics ? `${task.metrics.total_return_pct.toFixed(2)}% / ${task.metrics.max_drawdown_pct.toFixed(2)}%` : '—'}</td>
            <td><div className="quant-task-actions">
              <button className="btn ghost" disabled={task.status !== 'completed'} onClick={() => onView(task)}>查看结果</button>
              <button className="btn ghost" disabled={!!busy} onClick={() => loadConfig(task)}>复制配置</button>
            </div></td>
          </tr>)}</tbody>
        </table>
      </div>}
      {!catalog.tasks.length && !catalogError && <p className="quant-empty">运行回测后，可在这里查看任务进度和结果。</p>}
    </section>
    {confirmDialog}
  </div>
}

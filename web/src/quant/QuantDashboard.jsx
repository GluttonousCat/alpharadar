import { useEffect, useMemo, useRef, useState } from 'react'
import { platformApi } from '../platformApi'
import { readLink, writeLink } from '../lib/deepLink'
import EquityChart from './EquityChart'
import TrancheFills from './TrancheFills'
import useOverflow from './useOverflow'
import StrategyWorkspace from './StrategyWorkspace'
import { describeRule } from './ruleVocabulary'
import { statusNames, summarizeDraft } from './workspaceRules'
import { isPersonalReport, mode, reportOrigin } from './reportOrigin'
import OpportunityBadge from '../market/OpportunityBadge'
import { isPoolRun, reportLabel, preferredRun, marketPolicyText, tradeTrigger, entryLane, tradingPolicies } from './researchPolicy'
import './quant.css'

const equityBenchmarks = [
  { code: '000852.SH', label: '中证1000', color: '--ma-slow' },
  { code: '000300.SH', label: '沪深300', color: '--violet' },
]

function getEquityBenchmarks(data) {
  const available = []
  const missing = []
  for (const benchmark of equityBenchmarks) {
    const hasData = data?.some((point) => Number.isFinite(point.benchmarks?.[benchmark.code]))
    const group = hasData ? available : missing
    group.push(benchmark)
  }
  return { available, missing }
}

const number = (v, digits = 2) => v == null ? '—' : Number(v).toFixed(digits)
const percent = (v) => v == null ? '—' : `${number(v)}%`
const amount = (v) => v == null ? '—' : Number(v).toLocaleString('zh-CN', { maximumFractionDigits: 2 })
const isSwing = (r) => r?.strategy_id?.startsWith('swing_')
const period = (v) => v === '1D' ? '日K' : v
const moment = (v) => String(v || '—').replace('T', ' ').slice(0, 16)
const reasons = { rule_exit: '自定义离场条件', tranche_profit_1: '第一笔止盈', tranche_profit_2: '第二笔止盈', structure_failed: '60F结构失效', rebound_failed: '反弹未推进退出', stop_loss: '结构止损', protected_stop: '盈利保护退出', take_profit: '目标止盈', trend_break: '单根均线失守', trend_break_confirmed: '持续失守均线', holding_timeout: '持仓超时', t1_deferred_stop: 'T+1延后止损' }
const profiles = { legacy_single: '原分段退出（对照）', full_entry_full_exit: '同引擎单买单卖', entry_442_only: '442仅分批买', exit_442_only: '442仅分批卖', entry_exit_442: '442分批进出', entry_exit_532: '532分批进出', structural_carry: '确认支撑·结构持有', scheduled_2r_10d: '盘后2R / 10日', scheduled_3r_20d: '盘后3R / 20日', scheduled_protected: '盘后盈利保护', scheduled_reversal: '盘后分段离场', reversal_staged: '分段离场（实验对照）', single_line_2r: '单根均线+2R（对照）', structure_2r: '结构止损+2R', protected_3r: '盈利保护+ATR+3R' }
const trancheText = (config) => {
  const weights = (items) => items.map((x) => `${number(x * 100, 0)}%`).join('/')
  const entry = config.entry_weights.length > 1 ? `按单股计划资金${weights(config.entry_weights)}分批买；盈利${config.add_at_r.join('/')}R且60F确认后才加仓，禁止下跌摊成本（统一复权尺度）。` : '单次买入计划仓位。'
  const exit = config.exit_weights.length > 1 ? `按实际建仓的${weights(config.exit_weights)}分批卖，前两笔在收盘盈利${config.take_profit_pct.join('/')}%后次日执行，尾仓随趋势。` : '不分批止盈，按趋势、止损或超时一次退出。'
  const structure = config.trend_exit ? `先收复M21、持有至少${config.min_trend_holding_bars}个交易日，再出现完成60F持续失守M21且M13转弱时退出全部可卖持仓；` : '按原价格止损及盈利保护管理，不启用M21软结构退出；'
  return `${entry}${exit}资金、整手及风险限制可能使计划无法建满；R按首笔买价至初始止损固定。减仓意图锁定加仓。收盘盈利${config.protect_at_pct}%后保护剩余成本，并按60F M21留0.5ATR缓冲上移保护。${structure}`
}
const PAGE_SIZE = 30

// Report notices: the research disclaimer stays on screen, the rest opens on demand so the
// equity chart is not pushed below the fold by a stack of banners.
function ReportNotices({ items }) {
  if (!items.length) return null
  return <details className="quant-notice-more">
    <summary>另有 {items.length} 条口径与提示</summary>
    {items.map((item) => <div className="quant-notice" key={item.key}>{item.node}</div>)}
  </details>
}

// Before the first report arrives the page must still look like a report, not an empty area.
function ReportSkeleton({ switching }) {
  return <div className="quant-skeleton">
    <p className="quant-caption" role="status">{switching ? '正在读取新版本…' : '正在读取回测报告…'}</p>
    <div className="quant-cards">{[0, 1, 2, 3].map((i) => <div key={i}><span className="skeleton-block" /><strong className="skeleton-block" /><small className="skeleton-block" /></div>)}</div>
    <section className="quant-panel"><div className="quant-section-title"><h2>资金净值</h2></div><div className="quant-skeleton-chart skeleton-block" /></section>
  </div>
}

function EntryDisclosure({ evidence }) {
  const { style, growth } = evidence || {}
  if (!growth) return style ? <small>买入风格 · {style}</small> : null
  return <details className="quant-entry-evidence">
    <summary>买入依据{style && ` · ${style}`}</summary>
    <dl>
      <dt>报告期末</dt><dd>{growth.end_date || '—'}</dd>
      <dt>披露日</dt><dd>{growth.ann_date || '—'}</dd>
      <dt>累计营收同比</dt><dd>{percent(growth.revenue_yoy_pct)}</dd>
      <dt>累计归母净利润</dt><dd>{growth.net_profit == null ? '—' : `${amount(growth.net_profit)} 元`}</dd>
      <dt>归母净利润同比</dt><dd>{growth.profit_yoy_pct == null ? '无可比基数' : percent(growth.profit_yoy_pct)}</dd>
    </dl>
  </details>
}

const marketStates = { full: '强势', balanced: '均衡', defensive: '防守', protect: '保护', halt: '暂停' }
const weights = (values) => values?.length ? values.map((v) => `${number(v * 100, 0)}%`).join(' / ') : '—'

function PoolParameters({ detail }) {
  const base = detail.config.base || detail.config
  const policies = tradingPolicies(detail.equity)
  return <div className="quant-method">
    <p>初始资金 {amount(base.initial_cash)} 元，最多同时持有 {base.max_positions} 只。单股计划仓位上限 {percent(base.position_weight * 100)}，风险预算上限为净值的 {percent(base.risk_budget_pct)}，最长持有 {base.max_holding_bars} 个交易日。</p>
    {detail.config.add_at_r?.length > 0 && <p>加仓门槛为 {detail.config.add_at_r.map((v) => `${v}R`).join('、')}。1R 为首笔买价与初始止损线的距离，须在同一复权口径下计算。</p>}
    <p>双边佣金 {number(base.commission_rate * 10000, 1)}‱，每笔最低 {amount(base.minimum_commission)} 元。卖出印花税 {number(base.stamp_tax * 10000, 1)}‱，双边过户费 {number(base.transfer_fee * 10000, 1)}‱，单边滑点 {number(base.slippage * 10000, 1)} bp。</p>
    {!!policies.length && <details className="quant-pool-terms">
      <summary>查看各市场状态下的仓位、加仓和止盈参数</summary>
      <p>按回测中实际出现的决策参数列出。同一状态可能因风险控制暂停开仓。分批比例为计划值，实际成交见逐笔明细。</p>
      <div className="quant-scroll" tabIndex={0} role="region" aria-label="市场状态执行参数"><table className="quant-table" aria-label="市场状态执行参数">
        <thead><tr><th scope="col">状态</th><th scope="col">总仓上限</th><th scope="col">风险系数</th><th scope="col">开仓 / 加仓</th><th scope="col">入场风险上限</th><th scope="col">分批买入</th><th scope="col">止盈门槛</th><th scope="col">基础卖出比例</th><th scope="col">保护门槛</th></tr></thead>
        <tbody>{policies.map((p, i) => <tr key={i}>
          <td>{marketStates[p.state] || p.state}</td><td>{percent(p.exposure_cap * 100)}</td><td>{number(p.risk_multiplier)}</td>
          <td>{p.risk_multiplier === 0 ? '暂停买入' : p.allow_add ? '可开仓、加仓' : '仅开仓'}</td>
          <td>{percent(p.max_entry_risk_pct)}</td><td>{p.risk_multiplier === 0 ? '—' : weights(p.entry_weights)}</td>
          <td>{p.take_profit_pct?.map((v) => `${v}%`).join(' / ') || '—'}</td><td>{weights(p.exit_weights)}</td><td>{percent(p.protect_at_pct)}</td>
        </tr>)}</tbody>
      </table></div>
    </details>}
  </div>
}

function TradeDetails({ trade }) {
  const fills = trade.fills || []
  const proof = trade.entry_evidence || {}
  return <details className="quant-pool-fills">
    <summary>分笔成交 · {trade.buy_legs} 买 / {trade.sell_legs} 卖　累计费用 {amount(trade.fees)} 元</summary>
    <p>信号时间 {moment(trade.signal_time)}{proof.trigger && <> · 形态触发 {moment(proof.trigger)}</>}
      {proof.screen_score != null && <> · 筛选评分 {number(proof.screen_score)}</>}
      {proof.declared_auction_limit != null && <> · 竞价限价 {number(proof.declared_auction_limit)} 元</>}
      {proof.prior_amount20 != null && <> · 前 20 日均成交额 {amount(proof.prior_amount20)} 元</>}</p>
    <p>计划买入 {weights(trade.entry_weights)}{!!trade.exit_weights?.length && <> · 锁定卖出 {weights(trade.exit_weights)}</>}
      {trade.initial_stop != null && <> · 初始止损线 {number(trade.initial_stop, 4)} · 最后防守线 {number(trade.exit_stop, 4)}（复权口径）</>}</p>
    <div className="quant-scroll" tabIndex={0} role="region" aria-label={`${trade.name || trade.ts_code}分笔成交`}><table className="quant-table" aria-label={`${trade.name || trade.ts_code}分笔成交`}>
      <thead><tr><th scope="col">决策时间</th><th scope="col">成交时间</th><th scope="col">方向 / 原因</th><th scope="col">股数</th><th scope="col">成交价（元）</th><th scope="col">金额（元）</th><th scope="col">费用（元）</th><th scope="col">已兑现盈亏（元）</th></tr></thead>
      <tbody>{fills.map((f, i) => <tr key={i}>
        <td>{moment(f.decision_time)}</td><td>{moment(f.time)}</td><td>{f.side === 'buy' ? '买入' : '卖出'} · {tradeTrigger(f.reason)}</td>
        <td>{amount(f.quantity)}</td><td>{number(f.price, 4)}</td><td>{amount(f.notional)}</td><td>{amount(f.fee)}</td><td>{amount(f.pnl)}</td>
      </tr>)}</tbody>
    </table></div>
  </details>
}

function StockScroll({ children, ...label }) {
  const region = useRef(null)
  const showHint = useOverflow(region, '(max-width: 600px)')
  return <>
    {showHint && <p className="quant-scroll-hint">左右滑动查看其余列</p>}
    <div ref={region} className="quant-scroll" tabIndex={0} role="region" {...label}>{children}</div>
  </>
}

function PoolTrades({ rows, open = false, total = rows.length, children }) {
  return <section className="quant-panel">
    <div className="quant-section-title">
      <h2>{open ? `未平仓 · ${total} 只` : `已平仓 · ${total} 笔`}</h2>
      <span>{open ? '按最后报价估值，未模拟清仓' : '首笔开仓至末笔平仓为一个周期，盈亏已扣各笔费用'}</span>
    </div>
    {!!rows.length && <StockScroll aria-label={open ? '未平仓持仓' : '已平仓成交'}><table className="quant-table quant-pool-trades quant-sticky-stock" aria-label={open ? '未平仓持仓' : '已平仓成交'}>
      <thead><tr><th scope="col">股票 / 形态</th><th scope="col">开仓依据</th><th scope="col">首笔开仓</th>
        {open ? <><th scope="col">最后报价</th><th scope="col">持仓市值</th><th scope="col">浮动盈亏</th><th scope="col">已兑现盈亏</th></>
          : <><th scope="col">末笔平仓</th><th scope="col">平仓原因</th><th scope="col">净盈亏</th><th scope="col">净收益率</th></>}
      </tr></thead>
      {rows.map((t, i) => <tbody key={`${t.ts_code}-${t.entry_time}-${i}`}>
        <tr>
          <td>{t.name}<span className="quant-stock-separator"> · </span><span className="quant-stock-code">{t.ts_code}</span><div><OpportunityBadge value={t} /></div></td>
          <td>{entryLane(t.entry_evidence?.opportunity_lane) || '—'}<EntryDisclosure evidence={t.entry_evidence} /></td>
          <td>{moment(t.entry_time)}<small>{number(t.entry_price, 4)} 元</small></td>
          {open ? <>
            <td>{moment(t.last_quote)}{t.pending_exit && <small>待卖出 · {tradeTrigger(t.pending_exit)}</small>}</td>
            <td>{amount(t.market_value)} 元</td><td>{amount(t.unrealized_pnl)} 元</td><td>{amount(t.partial_realized_pnl)} 元</td>
          </> : <>
            <td>{moment(t.exit_time)}<small>{number(t.exit_price, 4)} 元</small></td><td>{tradeTrigger(t.reason)}</td>
            <td className={t.pnl >= 0 ? 'quant-gain' : 'quant-loss'}>{amount(t.pnl)} 元</td><td>{percent(t.return_pct)}</td>
          </>}
        </tr>
        <tr><td className="quant-detail-cell" colSpan={7}><TradeDetails trade={t} /></td></tr>
      </tbody>)}
    </table></StockScroll>}
    {!rows.length && <p className="quant-caption">{open ? '期末无未平仓持仓。' : '本页暂无已平仓交易。'}</p>}
    {children}
  </section>
}

const shares = (values) => Object.entries(values || {})
  .filter(([, value]) => value != null).map(([name, value]) => `${name} ${percent(value)}`).join('，')

function ElasticMethod({ detail }) {
  const { strategy_notes: notes, elasticity, board_exposure_pct: boards, style_exposure_pct: styles,
    hourly_drawdown_pct: drawdown, double_slippage_net_pct: stress, fresh_july_net_pct: july } = detail.diagnostics
  const boardShares = shares(boards)
  const styleShares = shares(styles)
  return <section className="quant-panel">
    <h2>{detail.strategy_version} {isPoolRun(detail) ? '策略参数与执行规则' : '历史研究口径'}</h2>
    {isPoolRun(detail) && <PoolParameters detail={detail} />}
    <div className="quant-method">
      {Array.isArray(notes) && notes.map((note, i) => <p key={i}>{note}</p>)}
      {boardShares && <p>按累计持仓市值计算，各板块占比为{boardShares}。</p>}
      {styleShares && <p>按累计持仓市值计算，各风格占比为{styleShares}。</p>}
      {(elasticity?.up_capture_pct != null || elasticity?.down_capture_pct != null) && <p>
        {elasticity.up_capture_pct != null && <>上涨捕获率 {percent(elasticity.up_capture_pct)}。 </>}
        {elasticity.down_capture_pct != null && <>下跌捕获率 {percent(elasticity.down_capture_pct)}。 </>}
        分别取沪深300上涨日和下跌日，将策略日收益率之和除以同期指数日收益率之和，包含空仓日。
      </p>}
      {drawdown != null && <p>60F 收盘最大回撤 {percent(drawdown)}。</p>}
      {stress != null && <p>单边滑点加倍后，区间扣费收益为 {percent(stress)}。</p>}
      {july != null && <p>7 月 1 日空仓重启后，区间扣费收益为 {percent(july)}。</p>}
    </div>
  </section>
}

function TaskPicker({ tasks, error, selectedTask, onRetry, onCreate, onView }) {
  if (error) return <div className="quant-notice error" role="alert">
    我的回测任务读取失败：{error} <button className="btn ghost" onClick={onRetry}>重试</button>
  </div>
  if (!tasks) return <span role="status">正在读取我的回测任务…</span>
  if (!tasks.length) return <div className="quant-empty">
    你还没有自己的回测结果。<button className="btn ghost" onClick={onCreate}>回到创作策略</button>
  </div>
  return <label className="quant-source-label">我的回测任务
    <select className="quant-source-select" aria-label="我的回测任务" value={selectedTask?.id ?? ''}
      onChange={(e) => onView(tasks.find((task) => String(task.id) === e.target.value))}>
      <option value="" disabled>请选择已完成的任务</option>
      {tasks.map((task) => <option key={task.id} value={task.id} disabled={task.status !== 'completed'}>
        {task.spec.name} · {task.request.start} — {task.request.end} · {statusNames[task.status] || task.status}
      </option>)}
    </select>
  </label>
}

function ReportOrigin({ origin }) {
  return <section className="quant-report-origin" aria-label="报告来源">
    <dl>
      <div className="quant-origin-row"><dt>报告来源</dt><dd><strong>{origin.sourceLabel}</strong></dd></div>
      <div className="quant-origin-row"><dt>版本</dt><dd>{origin.version}</dd></div>
      <div className="quant-origin-row"><dt>样本区间</dt><dd>{origin.range}</dd></div>
      <div className="quant-origin-row"><dt>股票池</dt><dd>{origin.pool}</dd></div>
      <div className="quant-origin-row"><dt>基准</dt><dd>{origin.benchmark}</dd></div>
    </dl>
  </section>
}

function readQuantLink() {
  const { page, params } = readLink()
  if (page !== 'quant') return null
  return ['workspace', 'results'].includes(params.tab) ? params : {}
}

export default function QuantDashboard() {
  const [tab, setTab] = useState(() => readQuantLink()?.tab || 'workspace')
  const [linkRun, setLinkRun] = useState('')
  const [linkedRunId, setLinkedRunId] = useState('')
  const [invalidLink, setInvalidLink] = useState(false)
  const workspaceTab = useRef(null)
  const [tasks, setTasks] = useState(null)
  const [tasksError, setTasksError] = useState('')
  const [tasksRetry, setTasksRetry] = useState(0)
  const [strategies, setStrategies] = useState([])
  const [runs, setRuns] = useState([])
  const [runsError, setRunsError] = useState('')
  const [platformRevision, setPlatformRevision] = useState(0)
  const [selectedRunId, setSelectedRunId] = useState('')
  const runId = linkedRunId || selectedRunId
  const workspaceSelected = runId.startsWith('workspace:')
  const [loaded, setLoaded] = useState(null)
  const [page, setPage] = useState(0)
  const [revision, setRevision] = useState(0)
  const [busy, setBusy] = useState(true)
  const [error, setError] = useState('')
  const reportKey = `${runId}|${page}|${revision}`
  const detail = !invalidLink && loaded?.key === reportKey ? loaded.report : null
  const headingReport = !invalidLink && (runId || linkRun || busy) && loaded?.report

  function prepareLink(requested) {
    setLinkRun(requested)
    setLinkedRunId('')
    setInvalidLink(false)
    if (!requested) return
    setSelectedRunId('')
    setError('')
  }
  function refreshResults() {
    const requested = readQuantLink()?.run
    if (requested) {
      if (requested.startsWith('workspace:')) {
        setTasks(null)
        setTasksError('')
      }
      prepareLink(requested)
    }
    setRevision((v) => v + 1)
  }
  useEffect(() => {
    function syncLink() {
      const params = readQuantLink()
      if (!params) return
      if (params.tab) setTab(params.tab)
      const requested = params.tab === 'results' ? params.run || '' : ''
      prepareLink(requested)
      if (requested) setPage(0)
    }
    syncLink()
    window.addEventListener('hashchange', syncLink)
    return () => window.removeEventListener('hashchange', syncLink)
  }, [])

  useEffect(() => {
    if (tab !== 'results') { setTasks(null); setTasksError(''); return }
    const controller = new AbortController()
    const { signal } = controller
    setTasksError('')
    platformApi.quantWorkspace({ signal }).then((catalog) => {
      if (!signal.aborted) setTasks(catalog.tasks)
    }).catch((e) => {
      if (!signal.aborted) setTasksError(e.message || '读取失败')
    })
    return () => controller.abort()
  }, [revision, tab, tasksRetry])

  useEffect(() => {
    if (tab !== 'results') { setBusy(true); return }
    const controller = new AbortController()
    const { signal } = controller
    setBusy(true); setRunsError('')
    Promise.all([platformApi.quantStrategies({ signal }), platformApi.quantBacktests({ signal })]).then(([catalog, results]) => {
      if (signal.aborted) return
      setStrategies(catalog.data); setRuns(results.data)
      setSelectedRunId((current) => current.startsWith('workspace:') || results.data.some((r) => r.run_id === current && !r.diagnostics?.superseded)
        ? current : '')
    }).catch((e) => { if (!signal.aborted) setRunsError(e.message) }).finally(() => { if (!signal.aborted) setBusy(false) })
    return () => controller.abort()
  }, [revision, tab, platformRevision])

  useEffect(() => {
    if (tab !== 'results' || invalidLink) return
    if (linkRun) {
      if (linkRun.startsWith('workspace:') && !tasksError) {
        if (!tasks) return
        if (!tasks.some((task) => `workspace:${task.id}` === linkRun && task.status === 'completed')) {
          setInvalidLink(true)
          setLinkRun('')
          return
        }
      }
      setLinkedRunId(linkRun)
      setLinkRun('')
    } else if (!linkedRunId && !selectedRunId && !busy && !runsError) {
      const activeVersion = strategies.find((s) => s.id === 'dual_volume_release')?.version
      setSelectedRunId(preferredRun(runs, activeVersion)?.run_id || '')
    }
  }, [tab, busy, runsError, invalidLink, linkRun, tasks, tasksError, runs, strategies, linkedRunId, selectedRunId])

  useEffect(() => {
    if (!runId || tab !== 'results') return
    const controller = new AbortController()
    const { signal } = controller
    setError('')
    const load = workspaceSelected ? platformApi.quantWorkspaceResult(runId.slice(10), page * PAGE_SIZE, PAGE_SIZE, { signal }) : platformApi.quantBacktest(runId, page * PAGE_SIZE, PAGE_SIZE, { signal })
    load.then((report) => { if (!signal.aborted) setLoaded({ key: reportKey, runId, report }) }).catch((e) => {
      if (signal.aborted) return
      if (e.status === 403 || e.status === 404) {
        setSelectedRunId('')
        setLinkedRunId('')
        setInvalidLink(true)
      } else setError(e.message)
    })
    return () => controller.abort()
  }, [tab, runId, page, reportKey, workspaceSelected])

  const names = Object.fromEntries(strategies.map((s) => [s.id, s.name]))
  function selectTab(next) {
    setTab(next)
    prepareLink('')
    writeLink('quant', { tab: next })
  }
  function selectReport(id) {
    setTab('results')
    prepareLink('')
    setSelectedRunId(id)
    writeLink('quant', { tab: 'results', run: id }, { replace: true })
    if (id === runId && page === 0) return
    setError(''); setPage(0)
  }
  function viewTask(task) {
    if (task?.status !== 'completed') return
    selectReport(`workspace:${task.id}`)
  }
  const selectedTask = tasks?.find((task) => `workspace:${task.id}` === runId)
  const personal = isPersonalReport(runId, detail)
  const headingPersonal = headingReport && isPersonalReport(loaded.runId, headingReport)
  const origin = headingReport && reportOrigin(headingReport, {
    personal: headingPersonal,
    task: tasks?.find((task) => `workspace:${task.id}` === loaded.runId),
  })
  const isElastic = detail?.strategy_id === 'dual_volume_elastic'
  const isPool = isPoolRun(detail)
  const metrics = detail?.metrics
  const config = detail?.config?.base || detail?.config
  const { available: activeBenchmarks, missing: missingBenchmarks } = useMemo(() => getEquityBenchmarks(detail?.equity), [detail?.equity])

  // Notices that only qualify a healthy report fold away; anything that invalidates it stays visible.
  const notices = []
  const alerts = []
  if (detail) {
    if (detail.universe_mode === 'observed_only') notices.push({ key: 'observed', node: <>系统最早取得名单：{moment(detail.diagnostics.first_observed_at)}。名单取得之前的信号已剔除；若没有有效交易样本，零收益不能用来判断策略效果。</> })
    if (detail.diagnostics.input_source) notices.push({ key: 'input', node: detail.diagnostics.input_source })
    if (!personal && isSwing(detail)) {
      const failed = detail.diagnostics.training_qualified === false
      const bucket = failed ? alerts : notices
      bucket.push({ key: 'swing', node: <>主板60F参数研究 · {failed ? '开发段未通过收益或风险门槛，保留失败研究供检查。' : '参数与执行规则按报告冻结；历史收益不代表未来收益。'} 5%是目标，计划止损不是实际损失保证。</> })
    }
    if (detail.diagnostics.superseded) alerts.push({ key: 'superseded', node: <>此批结果已被替代：{detail.diagnostics.superseded_reason}。保留原始结果供核查，不应用于评价当前策略。</> })
    if (detail.diagnostics.excess_pp != null) notices.push({ key: 'excess', node: <>同期沪深300 {percent(detail.diagnostics.benchmark_pct)}　·　策略超额 {number(detail.diagnostics.excess_pp)} 个百分点
      {detail.current_target && <div>{detail.universe_mode === 'combined'
        ? <>
          {isElastic ? '当前账户' : '沪深合并账户'}的区间扣费收益至少为 {detail.current_target.minimum_net_pct}%，
          相对沪深300的超额收益{detail.current_target.excess_strict ? '须超过' : '至少为'} {detail.current_target.minimum_excess_pp} 个百分点。
          {detail.current_target.maximum_drawdown_pct != null && <>日线和 60F 收盘最大回撤均不得超过 {detail.current_target.maximum_drawdown_pct}%。</>}
          按未四舍五入的数值计算，本期{detail.current_target.met ? '已达标' : '未达标'}。
        </>
        : '此报告用于分组对照，策略目标以沪深合并账户的区间净收益和超额收益验收。'}</div>}
      {detail.diagnostics.first_half && <div>上半年截至 {detail.diagnostics.first_half.end}，组合 {percent(detail.diagnostics.first_half.net_pct)}，同期沪深300 {percent(detail.diagnostics.first_half.benchmark_pct)}。</div>}
      {detail.diagnostics.exposure_matched_pct != null && <div>按策略前一日仓位持有沪深300，其余留现金，同期收益 {percent(detail.diagnostics.exposure_matched_pct)}（未扣指数交易费）。</div>}
    </> })
  }

  return <div className="quant-page page-frame">
    <header className="page-head">
      <div className="page-head-copy">
        <h1 className="page-title">量化策略</h1>
        <p className={tab === 'results' ? 'page-head-desktop-copy' : undefined}>策略创作工作台 · 用自然语言描述规则，回测后复核成交与净值</p>
        {tab === 'results' && <p className="page-head-mobile-copy">选择平台报告或个人任务，查看成交与净值</p>}
      </div>
      {tab === 'results' && <div className="page-actions">
        <button className="btn ghost" disabled={busy} onClick={refreshResults}>{busy ? '读取中…' : '刷新结果'}</button>
      </div>}
    </header>
    <nav className="page-tabs" aria-label="量化工作区">
      <button ref={workspaceTab} aria-pressed={tab === 'workspace'} onClick={() => selectTab('workspace')}>创作策略</button>
      <button aria-pressed={tab === 'results'} onClick={() => selectTab('results')}>回测报告</button>
    </nav>

    <div hidden={tab !== 'workspace'}><StrategyWorkspace active={tab === 'workspace'} onView={viewTask} /></div>
    {tab === 'results' && <>
    <div className="quant-report-sources">
      <section className="quant-source-group" aria-labelledby="quant-platform-heading">
        <div className="quant-section-title"><h2 id="quant-platform-heading">平台策略研究</h2><span>平台发布的冻结研究报告，与你的策略无关</span></div>
        <label className="quant-source-label">回测版本与股票池 <select className="quant-source-select" value={workspaceSelected ? '' : runId} onChange={(e) => selectReport(e.target.value)}>
        {workspaceSelected && <option value="" disabled>未选择平台报告</option>}
        {!runId && <option value="" disabled>请选择历史报告</option>}
         {linkedRunId && !workspaceSelected && !runs.some((r) => r.run_id === linkedRunId) && <option value={linkedRunId} disabled>链接指向的报告（不在当前列表中）</option>}
        {runs.map((r) => <option key={r.run_id} value={r.run_id}>{r.strategy_version} · {reportLabel(r)}{r.strategy_version === 'v1.2' && (r.diagnostics?.allocation_revision ? ' · 行业领先与缺口守稳' : ' · 原筛选基线')}{r.end_date && ` · ${r.end_date}`}{r.diagnostics?.superseded && ' · 已替代'}</option>)}
        </select></label>
        {runsError && <div className="quant-notice error" role="alert">{runsError}</div>}
         {!runs.length && !busy && !runsError && (!linkedRunId || workspaceSelected) && <div className="quant-empty">后台回测尚无已完成结果，请稍后刷新。</div>}
      </section>
      <section className="quant-source-group" aria-labelledby="quant-mine-heading">
        <div className="quant-section-title"><h2 id="quant-mine-heading">我的回测</h2><span>你在创作策略页提交的任务 · 结果按提交时的冻结配置</span></div>
        <TaskPicker tasks={tasks} error={tasksError} selectedTask={selectedTask} onView={viewTask}
          onRetry={() => setTasksRetry((v) => v + 1)}
          onCreate={() => { selectTab('workspace'); workspaceTab.current?.focus() }} />
      </section>
    </div>
    <header className="quant-report-heading quant-section-title">
      <h2>{headingReport ? `${(headingPersonal && headingReport.workspace_spec.name) || names[headingReport.strategy_id] || reportLabel(headingReport)} · ${period(headingReport.timeframe)}` : '回测结果'}</h2>
      {origin && <span>{origin.range} · {mode(headingReport.universe_mode)}</span>}
    </header>
    {origin && <ReportOrigin origin={origin} />}
    {workspaceSelected && <button className="btn ghost" onClick={() => { selectReport(''); setPlatformRevision((v) => v + 1) }}>查看平台策略研究</button>}
    {error && <div className="quant-notice error" role="alert">{error}</div>}
    {invalidLink && <div className="quant-notice error" role="alert">
      链接指向的回测报告已失效或无权查看。
      <button className="btn ghost" onClick={() => selectReport('')}>回到列表</button>
    </div>}
    {!detail && !invalidLink && !error && (busy || linkRun || runId) && <ReportSkeleton switching={!!headingReport && loaded.runId !== (linkRun || runId)} />}
      {detail && <>
        {personal
          ? <div className="quant-notice">本次结果来自你在创作策略页提交的任务，按提交时的冻结配置计算，不代表平台策略。</div>
          : <div className="quant-notice">2026年样本内研究：固定名单全年回放存在成分股前视与幸存者偏差，不能直接作为可实现收益。策略已参考过2026年样例，后续还需新的样本验证。</div>}
        {alerts.map((item) => <div className="quant-notice error" key={item.key} role="alert">{item.node}</div>)}
        <ReportNotices items={notices} />
        {personal && <section className="quant-panel quant-rule-preview"><h2>本次运行的策略规则</h2><ol>{summarizeDraft(detail.workspace_spec).map((line) => <li key={line}>{line}</li>)}</ol><details><summary>查看冻结配置</summary><pre>{JSON.stringify(detail.workspace_spec, null, 2)}</pre></details></section>}
        <section className="quant-cards"><div><span>组合总收益</span><strong className={metrics.total_return_pct >= 0 ? 'quant-gain' : 'quant-loss'}>{percent(metrics.total_return_pct)}</strong><small>包含未平仓估值</small></div><div><span>最大回撤</span><strong>{percent(metrics.max_drawdown_pct)}</strong><small>每日收盘净值口径</small></div><div><span>盈利因子 / 胜率</span><strong>{number(metrics.profit_factor)} <small>/ {percent(metrics.win_rate_pct)}</small></strong><small>仅统计完整已平仓周期{metrics.worst_trade_return_pct != null && <> · 最差 {percent(metrics.worst_trade_return_pct)}</>}</small></div><div><span>平均仓位 / 费用</span><strong>{percent(metrics.average_exposure_pct)}</strong><small>累计费用 {amount(metrics.total_fees)} 元</small></div></section>
        <section className="quant-panel">
          <div className="quant-section-title"><h2>资金净值</h2><span>起点归一为1 · 价格指数基准不含分红</span></div>
          <EquityChart data={detail.equity} initialCash={config.initial_cash} activeBenchmarks={activeBenchmarks} />
          {!!detail.equity?.length && <div className="quant-chart-key">
            <div className="quant-chart-legend">
              <span className="quant-chart-legend-item"><span className="quant-chart-swatch" aria-hidden="true" />策略</span>
              {activeBenchmarks.map(({ code, label, color }) => <span className="quant-chart-legend-item" key={code}>
                <span className="quant-chart-swatch dashed" aria-hidden="true" style={{ borderColor: `var(${color})` }} />{label}
              </span>)}
            </div>
            {!!missingBenchmarks.length && <p className="quant-caption">本次未提供{missingBenchmarks.map(({ label }) => label).join('、')}基准</p>}
          </div>}
        </section>
        {isElastic ? <ElasticMethod detail={detail} />
          : detail.strategy_id === 'dual_volume_release' ? <section className="quant-panel"><h2>{detail.strategy_version} 执行口径</h2><div className="quant-method">
          {detail.strategy_version === 'v1.6' && <p>同日多个候选竞争资金时，先给收盘距支撑 4% 以内的标的预留仓位。两组内均沿用行业领先和缺口守稳的排序。单票计划仓位上限 20%，实际仓位随支撑距离和市场状态缩减。</p>}
          {detail.diagnostics.double_slippage_net_pct != null && <p>滑点加倍后的扣费收益为 {percent(detail.diagnostics.double_slippage_net_pct)}。7 月 1 日用空仓账户重新起跑，区间收益为 {percent(detail.diagnostics.fresh_july_net_pct)}。</p>}
          {['v1.4', 'v1.5', 'v1.6'].includes(detail.strategy_version) && <p>强势股分两档卖出首次锁定仓位的 20%、30%，余下 50% 由移动防守管理。次日买入预算不足时，合格加仓和新仓按计划金额同比例缩小。本期 60F 收盘最大回撤 {percent(detail.diagnostics.hourly_drawdown_pct)}，风险目标上限 3.5%。</p>}
          {['v1.3', 'v1.4', 'v1.5', 'v1.6'].includes(detail.strategy_version) && <>
            <p><strong>候选到开仓</strong>　{number(detail.diagnostics.proposals, 0)} 个盘后候选 → {number(detail.diagnostics.reservations, 0)} 次首仓预留 → {metrics.closed_trades + detail.open_positions.length} 笔实际建仓。</p>
            <p>同行当日上涨未过半时，可由最近一根完整 60F 的同行上涨过半确认，同时要求对应市场小时上涨过半、中位数为正。两地指数同时跌破下行的 MA21，且最近十天至少六天个股上涨不足一半时，暂停新仓与加仓。</p>
            <p>行业领先按前收与支撑距离设次日竞价上限，深跌缺口守稳单独排序。开盘须高于支撑位，{['v1.5', 'v1.6'].includes(detail.strategy_version) ? '趋势回调的结构风险距离最多 5%，底部反转最多 8%' : '结构风险距离最多 4%'}，各市场档位可进一步收紧。单股计划风险最高占净值 0.35%，随风险档位缩减。</p>
          </>}
          <p>60F 识别底部反转和趋势回调，原生 30F 核验量价。{detail.diagnostics.allocation_revision ? '量价评分严格超过 77.5 分进入观察。盘后从行业领先和深跌缺口守稳两类信号中预留仓位，次日开盘核价。' : detail.strategy_version === 'v1.2' ? '按个股量价、同行、市场广度和对应指数共振评分，严格超过 77.5 分后，次日开盘核价。' : '盘后按行业、同行、缺口和阶梯回调四条路径排序，次日开盘核价。'}</p>
          <p>沪深300趋势与情绪决定总仓上限。积极档按 50/30/20 建仓，均衡档按 40/40/20 建仓，防守档仅开首笔。分批止盈后由移动防守管理余仓。</p>
          <p>回测按真实涨跌停、整手、T+1 和费用结算。图中成交箭头对应全池组合，各股票池使用独立资金。</p>
        </div></section> : <section className="quant-panel"><h2>执行与数据口径</h2><div className="quant-method"><p>初始资金 {amount(config.initial_cash)} 元，最多 {config.max_positions} 只，单只目标 {percent(config.position_weight * 100)}；信号收盘后，下一根K线开盘尝试买入，同一启动段只买一次。</p>{!detail.workspace_spec && isSwing(detail) && <p>全部形态、均线与MACD条件来自60F；日K仅提供执行价格与流动性，无日K阳线门槛。主板原五指数池研究：{detail.diagnostics.research_kind === 'online_market' ? '本轮固定指数相对强弱模型，比较13组风险上限与分批节奏；仅按1—6月选择，2026全部已参与研究，不是独立样本外。' : detail.diagnostics.research_kind?.startsWith('market_') ? `本轮${detail.diagnostics.candidate_count || '多'}组指数环境与分批节奏对照，参数预先冻结，仅按1—6月选择；各段早已看过，均属样本内。` : detail.diagnostics.research_kind === 'tranche_campaign' ? '本轮固定442/532和单买单卖、仅分批买、仅分批卖对照；不按全年收益挑选赢家，仍为2026样本内研究。' : detail.diagnostics.research_kind === 'ordered_ablation' ? '本轮7组固定对照，分离入场和退出贡献；不按全年收益挑选赢家。2026各分段均已看过，仍属样本内研究。' : `${detail.strategy_config?.regime_guard ? '两轮共60组；本轮24组加入60F市场广度与恢复过滤' : '本轮36组'}，仅在1—6月选参，后续固定检验。`}5%是研究目标。{config.close_only ? '盘后检查止盈止损，下一交易日开盘执行。' : '此行假设提前挂券商条件单，盘中触发；需要券商支持，无法等同于盘后手动处理。'}</p>}{detail.diagnostics.trend_timeframe === '60F' && !isSwing(detail) && detail.workspace_spec?.mode !== 'rules' && <p>完整60F确认趋势，日K转强才触发买入；退出方案：{profiles[detail.diagnostics.exit_profile]}。{detail.strategy_id === "mtf_reversal_v6" ? "退出规则按本行方案冻结，结构止损+2R与分段退出对照，不按各段成绩重选参数；" : "方案只在1—6月选择，再固定检验7—8月与9—11月；"}这些时段仍有已知样例及固定名单偏差。</p>}{detail.diagnostics.research_kind === 'online_market' && <p>参考沪深300与中证1000的相对表现，每月只用此前已结束的历史辅助样本更新候选排序；不足500条时持币，预热期包含在全年收益里。所有个股形态与预测特征来自60F，日K只供执行与流动性。当前通过的是历史研究门槛，跳空和跌停仍可能突破计划风险，新的样本尚待验证。</p>}{config.market_policy && <p>{marketPolicyText(config.market_policy)}</p>}{detail.diagnostics.hold_signal_close && <p>入场前要求最后一根完整60F收盘保持在原60F触发价以上，不另加日K形态条件。</p>}<p>执行T+1、真实涨跌停价和现金约束。双边佣金 {number(config.commission_rate * 10000, 1)}‱（最低 {config.minimum_commission} 元），卖方印花税 {number(config.stamp_tax * 10000, 1)}‱，双边过户费 {number(config.transfer_fee * 10000, 1)}‱，单边滑点 {number(config.slippage * 10000, 1)}bp。</p>{detail.workspace_spec?.mode === 'rules' ? <p>止损按实际买入价下方{config.stop_loss_pct}%设置；{config.take_profit_pct == null ? '不设置固定止盈，依照自定义离场条件或超时退出' : `止盈按实际买入价上方${config.take_profit_pct}%设置`}。所有条件盘后检查、下一交易日开盘执行；最长{config.max_holding_bars}个交易日，不额外叠加模板均线或形态条件。</p> : <p>{config.exit_policy === 'tranches' ? trancheText(config) : config.exit_policy === 'structure' ? `原始止损保持；收盘同时盈利${config.protect_after_r}R及${config.protect_after_pct}%后加入成本保护，仅按入场后形成并已确认的60F低点、留${config.support_buffer_atr}ATR缓冲抬升保护线；60F连续失守M21且M13转弱才判结构退出；不固定2R/3R截断；` : config.exit_policy === 'reversal' ? `原结构止损保持；${config.rebound_patience}日未推进${config.rebound_min_progress_r}R且收回成本下方则次日退出；收盘盈利${config.protect_after_r}R后加入成本缓冲，峰值达到${config.trail_after_r}R后按${config.trail_atr}ATR跟踪，止损只升不降、次根生效；峰值曾达${config.protect_after_r}R，且先收复${isSwing(detail) ? '60F' : '日K'} M21后，再连续${config.failure_bars}日失守才退出，不固定2R截断；` : config.exit_policy === 'protected' ? `初始结构止损；盈利达到${config.protect_after_r}R后按成本缓冲与${config.trail_atr}ATR跟踪保护，止损只上移，下一根生效；至少持有${config.min_trend_holding_bars}根后，连续${config.failure_bars}根失守M21退出；` : config.trend_exit ? '结构止损、单根失守均线退出；' : '保留结构止损，不使用单根均线退出；'}{!['reversal', 'structure', 'tranches'].includes(config.exit_policy) && <>{config.take_profit_r}R目标止盈、</>}{config.max_holding_bars}根超时。{config.close_only ? '仅按收盘价检查阈值，下一交易日开盘处理；盘中触价不假设成交，跳空和跌停可能突破计划风险。' : '同根同时触及止盈止损时按止损处理；买入当日触发止损，延到下一交易日可成交时处理。'}</p>}{config.risk_budget_pct > 0 && <p>单笔初始风险预算≤净值{config.risk_budget_pct}%，同时受单股仓位与现金约束；跳空或跌停可能突破预算。</p>}<p>流动性按前一根成交量的 {percent(config.participation * 100)} 限制入场规模。复权收益为因子份额调整近似，未还原现金分红/送配股台账；无逐笔盘口，未建模退出拆单冲击。</p><p>样本 {detail.diagnostics.universe_size} 只，可用 {detail.diagnostics.usable_stocks} 只，{detail.diagnostics.bar_count?.toLocaleString() || '—'} 根{period(detail.timeframe)}；年初指标需预热，缺失行情和因子不填补。</p></div><details><summary>查看数据限制与执行审计</summary><ul>{detail.diagnostics.warnings.map((w) => <li key={w}>{w}</li>)}</ul><pre>{JSON.stringify(detail.execution_audit, null, 2)}</pre></details></section>}
        {isPool ? <>
          <PoolTrades rows={detail.open_positions} open />
          <PoolTrades rows={detail.trades} total={metrics.closed_trades}>
            <div className="quant-pagination"><button className="btn ghost" disabled={page === 0} onClick={() => setPage((p) => p - 1)}>上一页</button><span>{page + 1} / {Math.max(1, Math.ceil(metrics.closed_trades / PAGE_SIZE))}</span><button className="btn ghost" disabled={(page + 1) * PAGE_SIZE >= metrics.closed_trades} onClick={() => setPage((p) => p + 1)}>下一页</button></div>
          </PoolTrades>
        </> : <>
        <section className="quant-panel"><div className="quant-section-title"><h2 id="quant-closed-heading">已平仓成交 · {metrics.closed_trades} 笔</h2><span>{config.exit_policy === "tranches" ? "按累计投入成本计算完整周期净收益；分笔费用已扣除" : "每笔收益已扣双边费用"}</span></div>{!!detail.trades.length && <StockScroll aria-labelledby="quant-closed-heading"><table className="quant-table quant-sticky-stock" aria-labelledby="quant-closed-heading"><thead><tr><th scope="col">股票 / 类型</th><th scope="col">买入</th><th scope="col">卖出</th><th scope="col">退出原因</th><th scope="col">净盈亏</th><th scope="col">净收益率</th></tr></thead><tbody>{detail.trades.map((t, i) => <tr key={`${t.ts_code}-${t.entry_time}-${i}`}><td>{t.name}<small>{t.ts_code}</small>{t.family === 'custom_rule' ? <small>组合规则触发</small> : <OpportunityBadge value={t} />}{t.entry_evidence && (!isElastic || t.entry_evidence.opportunity_lane) && <details><summary>{t.entry_evidence.source === 'rules-v1' ? '查看触发条件' : '查看60F前置结构'}</summary>{t.entry_evidence.source === 'rules-v1' ? <p>{describeRule(t.entry_evidence.rule)} · 触发于 {moment(t.entry_evidence.triggered_at)}</p> : t.entry_evidence.opportunity_lane ? <p>{({ sector: '行业领先', gap: '深跌缺口承接', peer: '同行相对强度', steps: '阶梯缩量回调' })[t.entry_evidence.opportunity_lane]}</p> : t.entry_evidence.source === 'ordered-60f' ? <p>推进起点 {moment(t.entry_evidence.impulse_start)} → 高点 {moment(t.entry_evidence.impulse_peak)}；第 {t.entry_evidence.pullback_round} 次回调转强。</p> : <p>背离后的低点测试、测试量能收缩及60F收复确认。</p>}</details>}</td><td>{moment(t.entry_time)}<small>{number(t.entry_price)} 元{t.fills ? "（首笔）" : ""}</small>{isElastic && <EntryDisclosure evidence={t.entry_evidence} />}</td><td>{moment(t.exit_time)}<small>{number(t.exit_price)} 元{t.fills ? "（末笔）" : ""}</small><TrancheFills fills={t.fills} /></td><td>{t.reason === 'stop_loss' && detail.workspace_spec?.mode === 'rules' ? '计划止损' : reasons[t.reason] || t.reason}{t.market_grace_used && <small>市场共跌时曾多观察一日</small>}</td><td className={t.pnl >= 0 ? 'quant-gain' : 'quant-loss'}>{amount(t.pnl)}</td><td>{percent(t.return_pct)}</td></tr>)}</tbody></table></StockScroll>}{!detail.trades.length && <p className="quant-empty">暂无已平仓交易。</p>}<div className="quant-pagination"><button className="btn ghost" disabled={page === 0} onClick={() => setPage((p) => p - 1)}>上一页</button><span>{page + 1} / {Math.max(1, Math.ceil(metrics.closed_trades / PAGE_SIZE))}</span><button className="btn ghost" disabled={(page + 1) * PAGE_SIZE >= metrics.closed_trades} onClick={() => setPage((p) => p + 1)}>下一页</button></div></section>
        {!!detail.open_positions.length && <section className="quant-panel"><h2 id="quant-open-heading">未平仓 · {detail.open_positions.length} 只</h2><p className="quant-caption">按末次已知报价估值，期末不强行伪造卖出。</p><StockScroll aria-labelledby="quant-open-heading"><table className="quant-table quant-sticky-stock" aria-labelledby="quant-open-heading"><thead><tr><th scope="col">股票</th><th scope="col">买入时间</th><th scope="col">持仓估值</th><th scope="col">浮动盈亏</th><th scope="col">最后报价</th></tr></thead><tbody>{detail.open_positions.map((p) => <tr key={p.ts_code}><td>{p.name}<small>{p.ts_code}</small>{p.family === 'custom_rule' ? <small>组合规则持仓</small> : <OpportunityBadge value={p} />}</td><td>{moment(p.entry_time)}{isElastic && <EntryDisclosure evidence={p.entry_evidence} />}<TrancheFills fills={p.fills} /></td><td>{amount(p.market_value)}</td><td>{amount(p.unrealized_pnl)}{p.partial_realized_pnl != null && <small>已兑现 {amount(p.partial_realized_pnl)} 元</small>}</td><td>{moment(p.last_quote)}</td></tr>)}</tbody></table></StockScroll></section>}
        </>}
      </>}
    </>}
  </div>
}

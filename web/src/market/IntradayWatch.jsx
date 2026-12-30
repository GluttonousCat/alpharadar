import MarketBreadth from './MarketBreadth'
import { useEffect, useMemo, useState } from 'react'
import { createPortal } from 'react-dom'
import { platformApi } from '../platformApi'
import { startPolling } from '../lib/polling'
import OpportunityBadge from './OpportunityBadge'
import ScreenVersionBadge from './ScreenVersionBadge'
import { isRetiredScreen } from './screenVersion'
import IndustryLabel from './IndustryLabel'
import IntradayFollowUp from './IntradayFollowUp'
import { thresholdLabel } from './thresholdLabel'
import IntradayConfirmations from './IntradayConfirmations'
import IntradayHalfHour from './IntradayHalfHour'
import HalfProbeList from './HalfProbeList'
import HourlyWatches from './HourlyWatches'
import { intradayViews, probeFilters, searchSummary, eventSummary } from './intradayViews'
import TrendChart, { ChartPeriods } from './TrendChart'
import './intraday.css'

const EMPTY = []
const OBSERVATION = { selection_mode: 'tracking' }
const SLOTS = ['10:30', '11:30', '14:00', '15:00']
const shanghaiClock = new Intl.DateTimeFormat('sv-SE', {
  timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit',
})

function sessionTimeline({ as_of, slots, schedule }, now) {
  const day = as_of.slice(0, 10)
  const cutoff = as_of.slice(11, 16)
  const clock = shanghaiClock.format(now)
  const task = schedule?.run_id?.match(/_(\d{2})(\d{2})$/)
  const taskTime = task && `${task[1]}:${task[2]}`
  const taskLabel = { collecting: '采集中', scanning: '计算中', error: '本轮失败 · 保留上次结果' }[schedule?.status]
  return SLOTS.map(time => {
    if (slots ? slots.includes(time) : time <= cutoff) {
      return { time, label: '已发布', published: true, current: time === cutoff }
    }
    if (time === taskTime && taskLabel) return { time, label: taskLabel, active: true }
    const closed = clock.slice(0, 10) !== day || clock.slice(11) >= time
    return { time, label: closed ? '已收盘 · 待采集' : '未收盘' }
  })
}

function ObservationNotes({ report, cutoff }) {
  const sessions = sessionTimeline(report, new Date())
  const published = sessions.filter(s => s.published).map(s => s.time)
  const next = sessions.find(s => s.active) || sessions.find(s => !s.published)
  return <>
    <details className="intraday-note">
      <summary>{published.length ? `已发布 ${published.join('、')}` : '更新进度'}{next && ` · ${next.time} ${next.label}`}</summary>
      <ol className="intraday-sessions" aria-label="60F 自动更新时间线">
        {sessions.map(({ time, label, current, active, published }) =>
          <li key={time} aria-current={current ? 'step' : undefined} className={active ? 'in-progress' : published ? 'published' : ''}>
            <b>{time}</b><span>{label}{current && ' · 本轮截止'}</span>
          </li>)}
      </ol>
      <p>收盘2分钟后开始更新 · 页面每分钟检查新结果</p>
    </details>
    <details className="intraday-note">
      <summary>口径与评分方法</summary>
      <div className="intraday-scope">
        <b>观察截止 {cutoff}</b><span>本轮包含 {published.length} 根已收盘 60F · 日K背景截至 {report.daily_as_of?.slice(0, 10) || '—'}</span>
        <p>60F 即 60 分钟 K 线，30F 即 30 分钟 K 线。交易日四次更新，跟踪 60F 结构与两根原生 30F 的量价表现。</p>
        <p>本轮只看截至该时点已收盘的 60F 与对应 30F。{report.half_hour_version ? '30F 复核对应各自的信号时刻。' : '本轮未记录盘中 30F 复核。'}{report.score_scope}</p>
        <p>30F 上试（盘中提前观察）→ 收盘确认 → 盘后候选（盘后核定次日候选与仓位）</p>
      </div>
    </details>
    <BreadthNote value={report.market_breadth} />
  </>
}

function BreadthNote({ value }) {
  const periods = [['当日', value?.day], ['最近 60F', value?.hour]].map(([label, stats]) => ({
    label,
    advance: Number.isFinite(stats?.advance) ? `${(100 * stats.advance).toFixed(1)}%` : '',
    median: Number.isFinite(stats?.median_pct) ? `${stats.median_pct.toFixed(2)}%` : '',
  })).filter(row => row.advance || row.median)
  if (!periods.length) return null
  const complete = periods.length === 2 && periods.every(row => row.advance && row.median) && Number.isFinite(value.observed_returns)
  const summary = periods.map(({ label, advance, median }) =>
    [label, advance && `上涨占比 ${advance}`, median && `涨跌幅中位数 ${median}`].filter(Boolean).join(' · ')).join('　')
  return <details className="intraday-note">
    <summary aria-label={`市场广度 ${summary}`}>市场广度
      <span className="breadth-full">{summary}</span>
      {periods.map(({ label, advance, median }) => <span className="breadth-short" key={label}>
        {label === '当日' ? label : '60F'}{advance && ` ↑${advance}`}{median && ` 中位${median}`}
      </span>)}
    </summary>
    {complete ? <MarketBreadth value={value} /> : <p>非 ST 市场广度仅显示已提供的上涨占比与涨跌幅中位数。</p>}
  </details>
}

function observationLabel(row, sameDay) {
  if (row.watch_status === 'unknown') return '首次达标时间待核验'
  if (!row.new_today) return '延续观察'
  if (!row.watch_since) return sameDay ? '今日新结构' : '本轮新结构'
  const clock = row.watch_since.slice(11, 16)
  return row.watch_status === 'new_structure' ? `${clock} 新结构达标` : `${clock} 转入观察`
}

export default function IntradayWatch({ industries, query, onQueryChange, actions, snapshotBusy, snapshotError, refreshSnapshot }) {
  const [readAt, setReadAt] = useState('')
  const [filter, setFilter] = useState('signals')
  const [published, setReport] = useState(null)
  const retired = isRetiredScreen(published?.strategy_version) || isRetiredScreen(published?.config?.release_label)
  const report = retired ? null : published
  const today = shanghaiClock.format(new Date()).slice(0, 10)
  const sameDay = !report?.historical_replay && report?.as_of?.slice(0, 10) === today
  const newLabel = sameDay ? '今日新增观察' : '本轮新增观察'
  const [busy, setBusy] = useState(true)
  const [error, setError] = useState('')
  const [revision, setRevision] = useState(0)
  const [code, setCode] = useState('')
  const [kind, setKind] = useState('')
  const [stage, setStage] = useState('new')
  const [chart, setChart] = useState(null)
  const [timeframe, setTimeframe] = useState('60F')
  const [reset, setReset] = useState(0)
  const [focus, setFocus] = useState(0)
  const [view, setView] = useState('signals')
  useEffect(() => {
    setBusy(true)
    return startPolling(async (signal) => {
      try {
        const next = await platformApi.marketIntraday({ signal })
        if (!signal.aborted) {
          setReadAt(new Date().toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai', hour12: false }))
          setReport((previous) => previous?.run_id === next.run_id && previous?.created_at === next.created_at
            && Boolean(previous?.follow_up) === Boolean(next.follow_up)
            && Boolean(previous?.base_confirmations) === Boolean(next.base_confirmations)
            && previous?.half_hour_version === next.half_hour_version
            && previous?.half_probes?.as_of === next.half_probes?.as_of
            && previous?.half_probes?.probe_policy_revision === next.half_probes?.probe_policy_revision
            && JSON.stringify(previous?.schedule) === JSON.stringify(next.schedule) ? previous : next)
          setError('')
        }
      } finally { if (!signal.aborted) setBusy(false) }
    }, { pauseWhenHidden: true, onError: (error) => setError(error.message) })
  }, [revision])
  const candidates = report?.data || EMPTY
  const threshold = report && thresholdLabel(report.threshold, { number: report.minimum_score })
  const scores = useMemo(() => new Map(candidates.map((stock) => [stock.ts_code, stock.score])), [candidates])
  const views = useMemo(() => intradayViews(report, { query, industries, kind, stage, filter }),
    [report, query, industries, kind, stage, filter])
  const rows = views.signals.rows
  useEffect(() => { if (!rows.some((r) => r.ts_code === code)) setCode(rows[0]?.ts_code || '') }, [rows, code])
  const selected = rows.find((r) => r.ts_code === code)
  const identity = selected && report?.run_id ? `${report.run_id}:${report.created_at}:${code}:${timeframe}:${revision}` : ''
  useEffect(() => {
    if (!identity) return
    const controller = new AbortController()
    setChart(null)
    platformApi.marketIntradayChart(code, report.run_id, timeframe, { signal: controller.signal }).then((r) => {
      if (r.run_id && r.run_id !== report.run_id) throw new Error('盘中观察轮次不一致，请重新读取')
      if (!controller.signal.aborted) setChart({ identity, value: r })
    }).catch((e) => { if (!controller.signal.aborted) setChart({ identity, error: e.message }) })
    return () => controller.abort()
  }, [identity, code, report?.run_id, timeframe])
  const detail = chart?.identity === identity ? chart.value : null
  const chartError = chart?.identity === identity ? chart.error : ''
  const cutoff = report?.as_of?.replace('T', ' ').slice(0, 16)
  const closedBars = detail?.row?.today_bars?.map(bar => ({ time: bar.bar_end.slice(11, 16), bar }))
    ?? (report?.slots ?? SLOTS.filter(time => time <= cutoff?.slice(11))).map(time => ({ time }))
  const coverage = `${report?.collected?.toLocaleString('zh-CN') ?? '—'} / ${report?.universe?.toLocaleString('zh-CN') ?? '—'}`
  const job = published?.schedule
  const working = ['collecting', 'scanning'].includes(job?.status)
  const progress = job?.progress

  return <section className="intraday-watch">
    {actions && createPortal(<>
      <small>最后读取 {readAt || '—'}（上海时间）<br />
        60F 观察截止 {report?.as_of?.replace('T', ' ').slice(0, 16) || '—'}
        {report?.half_probes?.as_of && <><br />30F 观察截止 {report.half_probes.as_of.replace('T', ' ').slice(0, 16)}</>}
      </small>
      <button className="btn" disabled={busy} onClick={() => setRevision(v => v + 1)}>{busy ? '读取盘中观察…' : '刷新盘中观察'}</button>
    </>, actions)}
    <header className="intraday-header">
      <div className="intraday-cutoff">
        <h2>盘中 60 分钟（60F）观察</h2>
        {cutoff && <p>观察截止 {cutoff} · 数据齐全 {coverage} 只</p>}
      </div>
      <div className="intraday-snapshot">
        <p>仅更新盘后名单，盘中观察保持不变。</p>
        <button className="btn ghost" disabled={snapshotBusy} onClick={refreshSnapshot}>{snapshotBusy ? '读取盘后快照…' : '刷新盘后快照'}</button>
        {snapshotError && <p role="alert">盘后快照读取失败，{snapshotError}</p>}
      </div>
    </header>
    {working && <div className="intraday-job" role="status">正在{job.status === 'collecting' ? '采集' : '计算'} {job.run_id.replace('_', ' · ')}{progress?.total ? `：${progress.completed} / ${progress.total}只` : '…'}。完成后自动显示新名单。</div>}
    {job?.status === 'error' && <div className="trend-notice" role="status">本轮更新尚未完成，{job.attempts >= 3 ? '已达本轮重试上限，将等待下一时点' : '后台保留断点重试'}。下方仍为最近一次成功结果。</div>}
    {error && <div className="trend-notice error" role="alert">{error}</div>}
    {busy && !report ? <div className="trend-placeholder">正在读取已发布盘中观察…</div> : !report?.as_of ? <div className="trend-placeholder">{retired ? '等待新版盘中观察结果，发布后将自动更新。' : report?.note || '等待离线采集与扫描完成。'}</div> : <>
      {report.historical_replay && <p className="trend-notice" role="status">历史重算 <ScreenVersionBadge version={report.strategy_version || report.config?.release_label} />　本轮按当时已收盘的行情重新评分。{report.half_hour_version ? '30F 量价按各信号发生时刻回溯。' : ''}当时尚未发布本版盘后名单，历史跟踪缺少来源。</p>}
      <div className="intraday-filters intraday-search">
        <label htmlFor="intraday-stock-search">查找标的</label>
        <input id="intraday-stock-search" type="search" placeholder="名称 / 代码 / 二级行业" value={query} onChange={(e) => onQueryChange(e.target.value)} />
        <small aria-live="polite">{query.trim() ? searchSummary(views) : '按名称、代码或二级行业搜索全部五类观察记录'}</small>
      </div>
      <div className="seg intraday-views" role="group" aria-label="盘中观察内容">
        {Object.entries(views).map(([key, { label, count }]) =>
          <button key={key} className={view === key ? 'on' : ''} aria-pressed={view === key} onClick={() => setView(key)}>{label} <small>{count}</small></button>)}
      </div>
      <ObservationNotes report={report} cutoff={cutoff} />
      {(view === 'probes' || query.trim()) && report.half_probes && <p className="intraday-counts" aria-live="polite">
        30F 状态过滤 · {probeFilters[filter]} · {eventSummary(views.probes.rows)}（全部状态 {report.half_probes.data?.length || 0} 条）
      </p>}
      {view === 'followup' && (report.followup_status === 'source_unavailable'
        ? <div className="trend-placeholder">本轮没有可用的历史跟踪来源。</div>
        : <IntradayFollowUp sameDay={sameDay} rows={views.followup.rows} industries={industries} searching={Boolean(query.trim())} />)}
      {view === 'watches' && (views.watches.rows
        ? <HourlyWatches key={`${report.run_id}:${query.trim().toUpperCase()}`} rows={views.watches.rows} runId={report.run_id} version={report.hourly_watch_version} industries={industries} scores={scores} searching={Boolean(query.trim())} replay={report.historical_replay} />
        : <div className="trend-placeholder">本轮没有 60F 量价启动观察记录。</div>)}
      {view === 'confirmations' && (views.confirmations.rows
        ? <IntradayConfirmations key={`${report.run_id}:${report.created_at}`} rows={views.confirmations.rows} runId={report.run_id} industries={industries} searching={Boolean(query.trim())} />
        : <div className="trend-placeholder">本轮没有底部确认记录。</div>)}
      {view === 'probes' && (report.half_probes
        ? <HalfProbeList report={report.half_probes} rows={views.probes.rows} filter={filter} onFilterChange={setFilter} />
        : <div className="trend-placeholder">本轮没有 30F 提前观察记录。</div>)}
      {view === 'signals' && <>
      <h3 className="intraday-section-title">盘中观察信号 <ScreenVersionBadge version={report.strategy_version} /></h3>
      <div className="tracking-stats intraday-stats">
        <div><span>采集范围</span><strong>{report.universe}<small>只</small></strong><p>{report.config?.universe_scope === 'sh_sz_non_st' ? '沪深 A 股 · 排除 ST 与退市' : '当前已保存的非ST股票池'}</p></div>
        <div><span>截至本轮数据齐全</span><strong>{coverage}<small>只</small></strong><p>{report.collection_failed} 只获取不完整，未据此推荐</p></div>
        <div><span>盘中观察候选 · {threshold}</span><strong>{candidates.length}<small>只</small></strong><p>{report.pullback_risk_limit_pct != null && report.pullback_risk_limit_pct !== report.max_entry_risk_pct
          ? `结构风险上限 · 趋势回调 ${report.pullback_risk_limit_pct}% / 底部反转 ${report.max_entry_risk_pct}%`
          : report.max_entry_risk_pct != null ? `结构风险上限 ${report.max_entry_risk_pct}%` : '按本轮 60F 结构风险筛选'}</p></div>
        <div><span>{sameDay ? newLabel : `${newLabel}（${report.as_of.slice(5, 10)}）`}</span><strong>{candidates.filter((r) => r.new_today).length}<small>只</small></strong><p>{sameDay ? '今日新出现或本日转入观察的结构' : '本轮新出现或转入观察的结构'}</p></div>
      </div>
      <div className="intraday-filters"><select aria-label="盘中机会类型" value={kind} onChange={(e) => setKind(e.target.value)}><option value="">全部机会</option><option value="trend_pullback">趋势回调</option><option value="base_rebound">底部反转</option></select><select aria-label="盘中观察阶段" value={stage} onChange={(e) => setStage(e.target.value)}><option value="">全部观察</option><option value="new">{newLabel}</option><option value="continued">其他观察</option></select><span>{rows.length}只 · 免费网页行情快照，非实时推送</span></div>
      <div className="trend-workspace">
        <div className="trend-stock-panel"><div className="trend-list-heading">{threshold} · 从高到低</div><div className="trend-stock-list">
          {rows.map((r) => <div key={r.ts_code} className={`trend-stock-row ${r.ts_code === code ? 'selected' : ''}`}><button className="trend-stock-select" onClick={() => setCode(r.ts_code)}><span><span className="stock-name-line"><b>{r.name}</b><IndustryLabel code={r.ts_code} industries={industries} /></span><small>{r.ts_code} · {r.board}</small><OpportunityBadge value={r} /><small>{observationLabel(r, sameDay)}{r.trend60.age_bars != null && ` · 第${r.trend60.age_bars}根`}</small></span><span><b>{r.score.toFixed(2)}<small>/ {report.score_scale || 80}分</small></b><small>风险 {r.risk_pct.toFixed(2)}%</small><IntradayHalfHour value={r.confirmation_30f} /></span></button></div>)}
          {!rows.length && <div className="intraday-empty">没有符合本次条件的观察候选。</div>}
        </div></div>
        <div className="trend-detail-panel">
          {selected ? <><header className="intraday-selected"><div><h3>{selected.name} <small>{selected.ts_code}</small><IndustryLabel code={selected.ts_code} industries={industries} /></h3><p>{selected.parent_trend_label} · {selected.local_trigger_label}</p></div><OpportunityBadge value={selected} /></header>
            <div className="intraday-two-bars">
              {closedBars.map(({ time, bar }) => <div key={time}>
                <span>{time} · 已收盘</span>
                <strong className={bar && (bar.close >= bar.open ? 'up' : 'down')}>{bar ? bar.close.toFixed(2) : '—'}</strong>
                <small>开 {bar?.open.toFixed(2) ?? '——'} · 高 {bar?.high.toFixed(2) ?? '——'} · 低 {bar?.low.toFixed(2) ?? '——'}</small>
              </div>)}
              <div><span>60F结构参考</span><strong>{selected.stop_price.toFixed(2)}</strong><small>风险距离 {selected.risk_pct.toFixed(2)}% · 非成交指令</small></div>
            </div>
            <p className="intraday-reason" aria-live="polite">{chartError || (detail ? detail.row?.reason ?? '暂无筛选解释' : '正在读取筛选解释…')}</p>
            <IntradayHalfHour value={selected.confirmation_30f} detail />
            <div className="trend-chart-toolbar"><ChartPeriods value={timeframe} onChange={setTimeframe} periods={['30F', '60F', '1D']} label="盘中图表周期" /><button className="trend-chart-reset" onClick={() => setReset((v) => v + 1)}>查看最近</button><button className="trend-chart-reset" onClick={() => setFocus((v) => v + 1)}>定位结构起点</button><span>拖动平移 · 滚轮缩放 · 触屏双指缩放</span></div>
            <p className="intraday-chart-note">{timeframe === '1D' ? '近5年完整日K背景' : `${timeframe} 截至 ${String(report.as_of).replace('T', ' ').slice(0, 16)}`} · 前复权 · {timeframe === '30F' ? '金色标记对应 60F 结构出现时收盘的第二根半小时线。' : '金色标记对应 60F 结构起点。'}</p>
            <div className="intraday-chart-canvas trend-chart-viewport">
              <TrendChart data={detail?.data || EMPTY} instrumentKey={`${report.run_id}:${code}:${timeframe}`} timeframe={timeframe} config={detail?.config || OBSERVATION} stop={detail ? selected.stop_price : null} stopLabel="60F结构参考" referenceLabel="结构起点" resetView={reset} focusSignal={focus} />
              {!detail && !chartError && <div className="trend-chart-overlay"><span className="trend-chart-spinner" />正在读取本次K线快照…</div>}
              {(chartError || detail?.issue) && <div className="trend-chart-overlay" role="alert">{chartError || detail.issue}<button className="btn ghost" onClick={() => setRevision((v) => v + 1)}>重新读取</button></div>}
            </div>
          </> : rows.length ? <div className="trend-placeholder">选择一只股票，核对已收盘K线与结构。</div>
            : <div className="trend-placeholder trend-guide">
              <p>当前筛选条件下没有候选标的，右侧因此为空。</p>
              <div className="trend-guide-actions">
                {(kind || stage) && <button className="btn ghost" onClick={() => { setKind(''); setStage('') }}>清除机会与阶段筛选</button>}
                {query.trim() && <button className="btn ghost" onClick={() => onQueryChange('')}>清空搜索</button>}
                <button className="btn ghost" onClick={() => setView('followup')}>查看历史跟踪</button>
              </div>
            </div>}
        </div>
      </div>
      <p className="intraday-footnote">结果生成于 {String(report.created_at).replace('T', ' ').slice(0, 19)}。此页读取独立离线结果，未替换盘后正式名单；后续实时价格可能已变化，原17点更新与18点邮件仍按完整收盘数据运行。</p>
      </>}
    </>}
  </section>
}

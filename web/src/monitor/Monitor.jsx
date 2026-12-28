// Admin monitor: durable background tasks, redacted logs and Agent metrics.
import { useEffect, useRef, useState } from 'react'
import { platformApi } from '../platformApi'
import BackgroundMonitor from './BackgroundMonitor'
import './monitor.css'

const PATH_LABEL = { fast: '快车道', subagent: '域子Agent', full: '全工具循环' }
const EVENT_LABEL = { session_start: '开始', session_end: '结束', tool: '工具', llm_fail: '模型', error: '错误' }
const CONNECTION_STATUS = { connecting: '连接中', connected: '已连接', retrying: '正在重连', syncing: '正在重新同步…' }

const ago = (ts) => {
  const s = Math.max(0, Date.now() / 1000 - ts)
  return s < 60 ? `${s | 0}s前` : s < 3600 ? `${(s / 60) | 0}m前` : `${(s / 3600) | 0}h前`
}
const fmtMs = (ms) => (ms >= 1000 ? `${(ms / 1000).toFixed(1)}s` : `${ms}ms`)
const fmtTok = (n) => (n >= 10000 ? `${(n / 1000).toFixed(1)}k` : String(n))
const fmtUp = (s) => `${(s / 3600) | 0}h ${((s % 3600) / 60) | 0}m`

function Lamp({ ok, label, sub }) {
  return (
    <div className={`mon-lamp ${ok ? 'ok' : 'bad'}`}>
      <span className="lamp-dot" />
      <div>
        <div className="lamp-label">{label}</div>
        <div className="lamp-sub">{sub}</div>
      </div>
    </div>
  )
}

function Card({ value, label, sub, warn }) {
  return (
    <div className={`mon-card${warn ? ' warn' : ''}`}>
      <div className="card-value">{value}</div>
      <div className="card-label">{label}</div>
      {sub && <div className="card-sub">{sub}</div>}
    </div>
  )
}

export default function Monitor() {
  const [st, setSt] = useState(null)
  const [live, setLive] = useState(true)
  const [connection, setConnection] = useState('connecting')
  const [lastSeen, setLastSeen] = useState('')
  const [retryKey, setRetryKey] = useState(0)
  const [err, setErr] = useState('')
  const [tab, setTab] = useState('jobs')
  const streamRef = useRef(null)

  useEffect(() => {
    if (!live) return undefined
    let stopped = false
    let timer = null
    const start = () => {
      if (stopped) return
      const handle = platformApi.monitorStream((ev) => {
        if (stopped || !ev.state) return
        setSt(ev.state)
        setErr('')
        setConnection('connected')
        setLastSeen(new Date().toLocaleTimeString('zh-CN', { hour12: false }))
      })
      streamRef.current = handle
      // Auto-reconnect (3s) after stream drop/server restart; `stopped` blocks reconnection on unmount or pause
      const retry = (msg) => {
        if (stopped) return
        setConnection('retrying')
        setErr(msg)
        timer = setTimeout(start, 3000)
      }
      handle.promise.then(
        () => retry(''),
        (e) => retry(e && e.name === 'AbortError' ? '' : String(e.message || e)),
      )
    }
    start()
    return () => {
      stopped = true
      clearTimeout(timer)
      streamRef.current?.abort()
    }
  }, [live, retryKey])

  const connected = live && connection === 'connected'
  const status = live ? CONNECTION_STATUS[connection] : '自动刷新已暂停'
  function reconnect(next = 'connecting') {
    setConnection(next)
    setErr('')
    setRetryKey((key) => key + 1)
  }

  if (!st) {
    return <div className="monitor page-frame"><div className="mon-empty" role="status">
      监控服务{status}{err && <p>{err}</p>}
      {connection === 'retrying' && <button className="btn ghost" onClick={() => reconnect()}>立即重试</button>}
    </div></div>
  }

  const m = st.metrics || {}
  const pg = st.pg || {}
  const c = m.counters || {}
  const sessions = m.sessions || []
  const active = sessions.filter((s) => s.status === 'running')
  const funnel = m.funnel || {}
  const funnelTotal = Object.values(funnel).reduce((a, b) => a + b, 0) || 1
  const tools = Object.entries(m.tools || {}).sort((a, b) => b[1].calls - a[1].calls).slice(0, 10)
  const llms = Object.entries(m.llm || {}).sort((a, b) => b[1].calls - a[1].calls)
  const tokenTotal = llms.reduce((a, [, v]) => a + (v.pt || 0) + (v.ct || 0), 0)
  const failRate = c.tool_calls ? ((c.tool_fails || 0) / c.tool_calls * 100).toFixed(1) : '0.0'
  const events = [...(m.events || [])].reverse()
  const pipe = pg.pipeline || {}

  const evText = (e) => {
    if (e.event === 'session_start') return `[${PATH_LABEL[e.path] || e.path}] ${e.text || ''}`
    if (e.event === 'tool') return `${e.ok ? '✓' : '✗'} ${e.tool} · ${fmtMs(e.ms || 0)}`
    if (e.event === 'session_end') return `会话结束 ${e.ok ? '✓' : '✗'} ${e.duration_s ?? ''}s`
    if (e.event === 'llm_fail') return `LLM 失败 (${e.purpose})`
    return e.error || e.reason || e.event
  }

  return (
    <div className="monitor page-frame">
      <header className="page-head">
        <div className="page-head-copy">
          <h1 className="mon-title">
            <span className="page-title-text">实时监控</span>
            <span className={`live-dot ${live ? connection : ''}`} />
            <span className="live-word" role="status">{status}</span>
          </h1>
          {live ? <p>
            最近接收 {lastSeen} · 已运行 {fmtUp(m.uptime_s || 0)}{m.day && <span className="mon-day">统计日 {m.day}</span>}{err && <> · <span className="mon-err">{err}</span></>}
          </p> : <p>最后接收 {lastSeen} · 自动刷新已暂停 · 后台任务继续运行</p>}
        </div>
        <div className="page-actions">
          {live && connection === 'retrying' && <button className="btn ghost" onClick={() => reconnect()}>立即重试</button>}
          <button className="btn ghost" onClick={() => { if (!live) reconnect('syncing'); setLive(!live) }}>{live ? '暂停自动刷新' : '恢复自动刷新'}</button>
        </div>
      </header>

      <nav className="page-tabs" aria-label="监控视图">
        {[['jobs', '后台任务'], ['logs', '运行日志'], ['agent', 'Agent监控']].map(([key, label]) => <button className={tab === key ? 'selected' : ''} aria-pressed={tab === key} onClick={() => setTab(key)} key={key}>{label}</button>)}
      </nav>
      {tab !== 'agent' ? <BackgroundMonitor state={st.background} mode={tab} live={live} connected={connected} /> : <>
      <div className="mon-lamps">
        <Lamp ok={pg.ok && !pg.stale} label="PostgreSQL" sub={pg.pending ? '探测中…' : pg.stale ? '旧探测结果，正在重试…' : pg.ok ? `${pg.latency_ms}ms` : (pg.error || '不可达')} />
        <Lamp ok={pipe.ocr === 0} label="研报管线" sub={pg.ok ? `OCR排队 ${pipe.ocr || 0} · 提取失败 ${pipe.failed || 0}` : '—'} />
        <Lamp ok={!!pg.last_trade_date} label="行情数据" sub={pg.last_trade_date ? `最新交易日 ${pg.last_trade_date}` : '—'} />
        <Lamp ok={(c.llm_fails || 0) < 5} label="LLM 网关" sub={`${c.llm_calls || 0} 调用 · 失败 ${c.llm_fails || 0}`} />
      </div>

      <div className="mon-cards">
        <Card value={c.sessions || 0} label="会话 (今日)" sub={`完成 ${c.session_ends || 0}`} />
        <Card value={active.length} label="进行中" sub={active.length ? active.map((s) => PATH_LABEL[s.path]).join(' / ') : '空闲'} />
        <Card value={c.tool_calls || 0} label="工具调用" sub={`失败率 ${failRate}%`} warn={parseFloat(failRate) > 20} />
        <Card value={fmtTok(tokenTotal)} label="LLM tokens" sub={`${c.llm_calls || 0} 次调用`} />
        <Card value={c.escalates || 0} label="域升级" sub="子Agent→全工具" warn={(c.escalates || 0) > 0} />
        <Card value={fmtTok(pipe.translated || 0)} label="研报中文译文" sub={`共 ${pipe.total || 0} 篇`} />
      </div>

      <div className="mon-grid">
        <section className="mon-panel">
          <h3>三级漏斗分布</h3>
          {Object.entries(PATH_LABEL).map(([k, label]) => {
            const n = funnel[k] || 0
            return (
              <div className="funnel-row" key={k}>
                <span className="funnel-label">{label}</span>
                <div className="funnel-bar"><i style={{ width: `${(n / funnelTotal) * 100}%` }} /></div>
                <span className="funnel-num">{n}</span>
              </div>
            )
          })}
        </section>

        <section className="mon-panel" tabIndex={0} role="region" aria-labelledby="monitor-sessions-heading">
          <h3 id="monitor-sessions-heading">活跃会话</h3>
          {sessions.length === 0 && <p className="mon-dim">暂无 (重启后清零)</p>}
          <table className="mon-table" aria-labelledby="monitor-sessions-heading">
            <tbody>
              {sessions.slice(0, 8).map((s, i) => (
                <tr key={i}>
                  <th scope="row" style={{ textAlign: 'inherit', color: 'inherit', padding: '4px 6px', borderBottom: '1px solid var(--line)' }}><span className={`path-badge ${s.path}`}>{PATH_LABEL[s.path] || s.path}</span></th>
                  <td className="mon-ellipsis" title={s.text}>{s.text || '—'}</td>
                  <td className="num">R{s.rounds || 0}</td>
                  <td className="num">{s.tools || 0} 工具</td>
                  <td className="num">{ago(s.start)}</td>
                  <td><span className="st-dot" data-status={s.status} role="img" aria-label={({ running: '运行中', done: '已完成', completed: '已完成', error: '失败', failed: '失败' })[s.status] || '未知状态'} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>

        <section className="mon-panel" tabIndex={0} role="region" aria-labelledby="monitor-tools-heading">
          <h3 id="monitor-tools-heading">工具排行</h3>
          {tools.length === 0 && <p className="mon-dim">暂无调用</p>}
          <table className="mon-table" aria-labelledby="monitor-tools-heading">
            <thead><tr><th scope="col">工具</th><th scope="col" className="num">调用</th><th scope="col" className="num">失败</th><th scope="col" className="num">均耗时</th></tr></thead>
            <tbody>
              {tools.map(([name, v]) => (
                <tr key={name} className={v.fails > 0 ? 'has-fail' : ''}>
                  <td className="mon-ellipsis">{name}</td>
                  <td className="num">{v.calls}</td>
                  <td className="num">{v.fails}</td>
                  <td className="num">{fmtMs(v.calls ? Math.round(v.ms / v.calls) : 0)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>

        <section className="mon-panel" tabIndex={0} role="region" aria-labelledby="monitor-llm-heading">
          <h3 id="monitor-llm-heading">LLM 用途</h3>
          {llms.length === 0 && <p className="mon-dim">暂无调用</p>}
          <table className="mon-table" aria-labelledby="monitor-llm-heading">
            <thead><tr><th scope="col">用途</th><th scope="col" className="num">调用</th><th scope="col" className="num">失败</th><th scope="col" className="num">tokens</th></tr></thead>
            <tbody>
              {llms.map(([p, v]) => (
                <tr key={p} className={v.fails > 0 ? 'has-fail' : ''}>
                  <td>{p}</td>
                  <td className="num">{v.calls}</td>
                  <td className="num">{v.fails}</td>
                  <td className="num">{fmtTok((v.pt || 0) + (v.ct || 0))}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>

        <section className="mon-panel mon-events">
          <h3>事件流</h3>
          {events.length === 0 && <p className="mon-dim">暂无事件</p>}
          {events.map((e, i) => (
            <div className="ev-row" key={i}>
              <span className="ev-ts">{ago(e.ts)}</span>
              <span className="ev-ic" data-event={e.event}>{EVENT_LABEL[e.event] || '事件'}</span>
              <span className={`ev-text ${e.ok === false ? 'bad' : ''}`}>{evText(e)}</span>
            </div>
          ))}
        </section>

        <section className="mon-panel" tabIndex={0} role="region" aria-labelledby="monitor-freshness-heading">
          <h3 id="monitor-freshness-heading">数据新鲜度</h3>
          <table className="mon-table" aria-labelledby="monitor-freshness-heading">
            <tbody>
              {(pg.freshness || []).map((r) => (
                <tr key={r.table_name}>
                  <th scope="row" style={{ textAlign: 'inherit', color: 'inherit', padding: '4px 6px', borderBottom: '1px solid var(--line)' }}>{r.table_name}</th>
                  <td className="num">{r.updated_at ? ago(new Date(r.updated_at).getTime() / 1000) : '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      </div>
      </>}
    </div>
  )
}

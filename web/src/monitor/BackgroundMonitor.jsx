import { useEffect, useMemo, useRef, useState } from 'react'
import { platformApi } from '../platformApi'
import { startPolling } from '../lib/polling'

const STATUS = { running: '运行中', queued: '排队中', completed: '已完成', complete: '已完成', error: '失败', failed: '失败', partial: '部分完成', interrupted: '已中断', skipped: '已跳过', unknown: '待确认', sent: '已发送', uncertain: '发送待确认', prepared: '已准备', sending: '发送中', retry: '等待重试', collecting: '采集中', scanning: '扫描中' }
const needsAttention = (row) => ['failed', 'partial', 'interrupted', 'unknown'].includes(row.status)
const time = (value) => value ? new Date(value).toLocaleString('zh-CN', { hour12: false }) : '—'
const duration = (row) => {
  const seconds = Math.max(0, ((row.ended_at ? new Date(row.ended_at) : Date.now()) - new Date(row.started_at)) / 1000)
  return seconds < 60 ? `${Math.floor(seconds)}秒` : seconds < 3600 ? `${Math.floor(seconds / 60)}分钟` : `${(seconds / 3600).toFixed(1)}小时`
}

function Task({ row, active = false }) {
  const statusClass = row.status === 'error' ? 'failed' : row.status
  const progress = Number.isFinite(row.completed) && row.total > 0
  return <details className={`obs-task ${statusClass}`} open={active || undefined}>
    <summary>
      <span className={`obs-status ${statusClass}`}>{STATUS[row.status] || row.status}</span>
      <strong>{row.label}</strong><span className="obs-stage">{row.stage}</span>
      <span className="obs-time" title={`开始：${time(row.started_at)}\n更新：${time(row.updated_at)}`}>{time(row.updated_at)} · {duration(row)}</span>
    </summary>
    <div className="obs-task-body">
      {progress && <div className="obs-progress"><progress aria-label={row.label} max={row.total} value={row.completed} /><span>{row.completed} / {row.total} · {Math.min(100, row.completed / row.total * 100).toFixed(0)}%</span></div>}
      {row.warning && <p className="mon-err">{row.warning}</p>}
      <p className="mon-dim">开始 {time(row.started_at)} · 最近更新 {time(row.updated_at)}{row.pid ? ` · PID ${row.pid}` : ''}{row.parent_id ? ' · 流水线子任务' : ''}</p>
      {!!row.events?.length && <ol className="obs-events">{row.events.slice(-12).reverse().map((event, i) => <li key={i}><time>{time(event.at)}</time><span>{event.text}</span></li>)}</ol>}
    </div>
  </details>
}

function LogViewer({ live }) {
  const [source, setSource] = useState('jobs')
  const [level, setLevel] = useState('ALL')
  const [search, setSearch] = useState('')
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  const [follow, setFollow] = useState(true)
  const [reload, setReload] = useState(0)
  const terminal = useRef(null)
  const query = useMemo(() => ({ source, level, search, limit: 500 }), [source, level, search])
  const previous = useRef({ query, reload })
  useEffect(() => {
    const changed = previous.current.query !== query || previous.current.reload !== reload
    previous.current = { query, reload }
    if (!live && !changed) return
    if (changed) setData(null)
    return startPolling(async (signal) => {
      const next = await platformApi.monitorLogs(query, signal)
      if (!signal.aborted) { setData(next); setError('') }
    }, { interval: live ? 2000 : 0, initialDelay: 300, onError: (error) => setError(error.message) })
  }, [query, live, reload])
  useEffect(() => {
    if (follow && terminal.current) terminal.current.scrollTop = terminal.current.scrollHeight
  }, [data, follow])
  const sources = data?.sources || { jobs: '后台任务', tools: '采集与工具', skills: '领域分析', harness: 'Agent 引擎', agent: 'Agent 历史', api: 'API', storage: '存储', core: '基础设施', app: '应用', cli: '命令行' }
  return <section className="obs-logs">
    <div className="obs-toolbar">
      <select aria-label="日志来源" value={source} onChange={(e) => setSource(e.target.value)}>{Object.entries(sources).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select>
      <select aria-label="日志级别" value={level} onChange={(e) => setLevel(e.target.value)}>{['ALL', 'DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL'].map((key) => <option key={key} value={key}>{key === 'ALL' ? '全部级别' : key}</option>)}</select>
      <input aria-label="搜索日志" placeholder="搜索模块、股票代码或错误…" value={search} maxLength={120} onChange={(e) => setSearch(e.target.value)} />
      <label><input type="checkbox" checked={follow} onChange={(e) => setFollow(e.target.checked)} />跟随末尾</label>
      <button className="btn ghost" onClick={() => setReload((n) => n + 1)}>刷新</button>
    </div>
    <div className="obs-log-meta"><span>最新 500 行 · {data?.truncated ? '已截取日志尾部 · ' : ''}敏感字段已脱敏</span><span>{data ? `更新于 ${time(data.updated_at)}` : live ? '读取日志…' : '自动刷新已暂停'}</span></div>
    {error && <p className="mon-err" role="alert">{error}</p>}
    <div className="obs-terminal" ref={terminal} tabIndex={0} aria-label="运行日志">
      {data?.lines.map((line, index) => <div key={index} className={`obs-line ${line.level}`}>{line.text || ' '}</div>)}
      {data && !data.lines.length && <p className="mon-dim">暂无匹配日志，可切换来源或清空筛选条件。</p>}
    </div>
  </section>
}

export default function BackgroundMonitor({ state, mode, live, connected }) {
  const [kind, setKind] = useState('ALL')
  const [onlyErrors, setOnlyErrors] = useState(false)
  const taskList = useRef(null)
  if (mode === 'logs') return <LogViewer live={live} />
  const active = state?.active || []
  const history = state?.history || []
  const all = [...active, ...history]
  const kinds = new Map(all.map((row) => [row.kind, row.label]))
  const matchesKind = (row) => kind === 'ALL' || row.kind === kind
  const failures = history.filter(needsAttention)
  const matchingActive = onlyErrors ? [] : active.filter(matchesKind)
  const matchingHistory = (onlyErrors ? failures : history).filter(matchesKind)

  function showFailures() {
    setOnlyErrors(true)
    if (failures.length) {
      taskList.current.focus({ preventScroll: true })
      taskList.current.scrollIntoView({ block: 'start' })
    }
  }

  return <div className="obs-background">
    <div className="obs-summary">
      <span><b>{active.length}</b> 运行中或排队</span>
      <span><b>{history.filter((row) => row.status === 'completed').length}</b> 最近完成</span>
      <button type="button" className={`obs-attention${failures.length ? ' mon-err' : ''}`} aria-pressed={onlyErrors} onClick={showFailures}><b>{failures.length}</b> 需关注</button>
      <small>{!live ? '自动刷新已暂停' : connected ? '每 2 秒更新' : '等待新数据'}</small>
    </div>
    {!!state?.receipts?.length && <div className="obs-receipts">{state.receipts.map((receipt) => <div key={receipt.label}><strong>{receipt.label}</strong><span>{STATUS[receipt.status] || receipt.status || '暂无回执'}</span><p>{receipt.detail}</p><small>回执更新 {time(receipt.updated_at)}</small></div>)}</div>}
    <div className="obs-toolbar"><select aria-label="任务类型" value={kind} onChange={(e) => setKind(e.target.value)}><option value="ALL">全部任务类型</option>{[...kinds].map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select><label><input type="checkbox" checked={onlyErrors} onChange={(e) => setOnlyErrors(e.target.checked)} />只看异常</label><span className="mon-dim">下载间隔内的等待属正常运行。</span></div>
    {(kind !== 'ALL' || onlyErrors) && <p className="mon-dim" role="status">
      {onlyErrors ? '异常记录' : '任务记录'} · 全局 {onlyErrors ? failures.length : all.length} 条 · 当前筛选 {matchingActive.length + matchingHistory.length} 条
    </p>}
    <section className="obs-task-list" ref={taskList} tabIndex={-1} aria-label="任务列表" aria-describedby="obs-attention-window">
      <p className="mon-dim" id="obs-attention-window">「需关注」仅统计最近 {history.length} 条运行记录，不含运行中和排队任务。</p>
      {!onlyErrors && <>
        <h3>当前任务{!matchingActive.length && <span className="obs-idle">{active.length ? '没有符合筛选条件的任务' : '暂无任务，后台按计划运行'}</span>}</h3>
        {matchingActive.map((row) => <Task key={row.id} row={row} active />)}
      </>}
      <h3>最近运行</h3>
      {matchingHistory.map((row) => <Task key={row.id} row={row} />)}
      {!matchingHistory.length && <div className="obs-idle">{history.length ? '没有符合筛选条件的记录' : '暂无记录。新任务运行后会在这里显示。'}</div>}
    </section>
  </div>
}

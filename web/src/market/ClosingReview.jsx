import { useEffect, useState } from 'react'
import { platformApi } from '../platformApi'
import './limitBoard.css'

const filters = ['全部', '单股撑盘', '权重与多数背离', '多数共涨', '多数共跌', '分化', '样本不足']
const pct = value => value == null ? '—' : (value > 0 ? '+' : '') + value.toFixed(2) + '%'
const sortMarks = { none: '↕', descending: '▼', ascending: '▲' }
const columns = [
  ['行业'], ['参与情况'], ['加权涨幅', 'weighted'], ['个股中位数', 'median'],
  ['上涨 / 有效', 'advances'], ['20 日收盘新低 / 可比', 'lows'], ['最大正贡献股'], ['剔除后涨幅', 'ex_leader'],
]

function compareSectors(a, b, { key, direction }) {
  // 家数列按分子排序。缺失值在两个方向都排在有效值之后。
  const missing = Number(a[key] == null) - Number(b[key] == null)
  if (missing) return missing
  const delta = direction === 'descending' ? b[key] - a[key] : a[key] - b[key]
  return delta || a.industry.localeCompare(b.industry, 'zh-CN')
}

export default function ClosingReview({ revision }) {
  const [date, setDate] = useState('')
  const [filter, setFilter] = useState('全部')
  const [search, setSearch] = useState('')
  const [sort, setSort] = useState(null)
  const [showAll, setShowAll] = useState(false)
  const [report, setReport] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(true)
  const [retry, setRetry] = useState(0)
  useEffect(() => {
    const controller = new AbortController()
    setBusy(true)
    setError('')
    platformApi.marketClosingReview(date, { signal: controller.signal }).then(data => {
      if (!controller.signal.aborted) setReport(data)
    }).catch(e => {
      if (!controller.signal.aborted) setError(e.message)
    }).finally(() => {
      if (!controller.signal.aborted) setBusy(false)
    })
    return () => controller.abort()
  }, [date, revision, retry])
  const rows = report?.sectors || []
  const counts = Object.fromEntries(filters.map(key => [key, rows.filter(r => key === '全部' || r.state === key).length]))
  const lowMajority = rows.filter(r => ['单股撑盘', '权重与多数背离'].includes(r.state) && r.lows > r.count / 2)
  const query = search.trim().toLowerCase()
  const visible = rows.filter(r => (filter === '全部' || r.state === filter) && r.industry.toLowerCase().includes(query))
  if (sort) visible.sort((a, b) => compareSectors(a, b, sort))

  function cycleSort(key) {
    if (sort?.key !== key) setSort({ key, direction: 'descending' })
    else if (sort.direction === 'descending') setSort({ key, direction: 'ascending' })
    else setSort(null)
  }

  return <section className="limit-board limit-closing" aria-busy={busy}>
    <header className="limit-toolbar"><h2>行业收盘复盘</h2><div className="limit-controls">
      <select aria-label="复盘交易日" value={date} onChange={e => { setDate(e.target.value); setSort(null) }}>
        <option value="">最近收盘</option>{report?.dates.map(d => <option key={d}>{d}</option>)}
      </select>
    </div></header>
    {busy ? <p role="status">正在读取收盘行情…</p> : error ? <p role="alert">{error} <button className="btn ghost" onClick={() => setRetry(n => n + 1)}>重试</button></p> : report && <>
      <div className="limit-history"><h2>{counts['多数共涨']} 个行业多数共涨，{counts['多数共跌']} 个多数共跌</h2>
        <div className="limit-source">{report.day} · 行业按当前申万二级分类归类，历史日期同样按此分类</div>
        <p>有 {counts['单股撑盘'] + counts['权重与多数背离']} 个行业加权持平或上涨、个股中位数下跌。其中 {counts['单股撑盘']} 个剔除最大正贡献股后转跌。</p>
        {lowMajority.length > 0 && <p>其中 {lowMajority.map(r => r.industry).join('、')} 有过半有效个股创 20 日收盘新低。</p>}
        <span className="limit-source">沪深非 ST 池 {report.universe} 只 · {rows.length} 个二级行业 · {report.unclassified} 只缺少行业归属</span>
      </div>
      <div className="limit-detail">
        <div className="limit-detail-head">
          <div><h2 id="closing-sectors-heading">行业明细</h2> <span className="limit-source" aria-live="polite">匹配 {visible.length} / 共 {rows.length} 个行业</span></div>
          <div className="limit-controls">
            <input type="search" aria-label="查找行业" placeholder="行业名称" value={search} onChange={e => setSearch(e.target.value)} />
            <button type="button" className="btn ghost" disabled={!sort} onClick={() => setSort(null)}>恢复默认排序</button>
          </div>
        </div>
        <div className="limit-tiers">{filters.filter(k => counts[k] || k === filter).map(k =>
          <button key={k} aria-pressed={filter === k} onClick={() => setFilter(k)}>{k} <span>{counts[k]}</span></button>)}</div>
        <div className="limit-column-tools">
          <details className="limit-col-note">
            <summary>新低列口径</summary>
            <p>当日复权收盘价低于此前 20 个交易日（不含当日）的全部复权收盘价，记为新低。仅计入历史完整的股票，可比为有效样本数。</p>
          </details>
          <button type="button" className="btn ghost limit-column-toggle" aria-pressed={showAll} onClick={() => setShowAll(!showAll)}>
            {showAll ? '只看加权与中位数' : '显示全部列'}
          </button>
        </div>
        <div className="limit-source limit-scroll-hint">{report.day} · {showAll ? '左右滑动查看其余列' : '展开后左右滑动查看其余列'} · 20 日收盘新低 / 可比</div>
        <div className="limit-table-scroll limit-sector-scroll" tabIndex={0} role="region" aria-labelledby="closing-sectors-heading">
          <table className={`limit-table limit-sectors${showAll ? '' : ' limit-compact'}`} aria-labelledby="closing-sectors-heading">
            <thead><tr>
              {columns.map(([label, key]) => {
                if (!key) return <th scope="col" key={label}>{label}</th>
                const direction = sort?.key === key ? sort.direction : 'none'
                return <th scope="col" key={key} aria-sort={direction}>
                  <button type="button" onClick={() => cycleSort(key)}>{label}<span aria-hidden="true">{sortMarks[direction]}</span></button>
                </th>
              })}
            </tr></thead>
            <tbody>{visible.map(r => <tr key={r.industry}>
              <td title={r.industry}>{r.industry}</td><td>{r.state ?? '—'}</td>
              <td>{pct(r.weighted)}</td><td>{pct(r.median)}</td>
              <td>{r.advances ?? '—'} / {r.count ?? '—'}</td><td>{r.lows ?? '—'} / {r.history ?? '—'}</td>
              <td>{r.leader || '—'}</td><td>{pct(r.ex_leader)}</td>
            </tr>)}</tbody>
          </table>
        </div>
        {!visible.length && <p>{query ? '没有匹配的行业' : '该交易日没有这类行业。'}</p>}
      </div>
      <details className="limit-history"><summary>计算口径与覆盖</summary>
        <p>按当前申万二级行业归类，以上一交易日流通市值加权估算行业涨跌。剔除最大正贡献股后，其余股票重新加权。结果与官方行业指数的成分及权重可能不同。</p>
        <p>新低指当日复权收盘价低于此前 20 个交易日的全部收盘价，仅计入历史完整的股票。有效涨跌不足 5 只、覆盖不足行业样本的 90% 或有效股票缺权重时，行业标为样本不足。</p>
      </details>
    </>}
  </section>
}

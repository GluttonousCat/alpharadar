function BreadthShare({ share, digits }) {
  const percent = 100 * share
  return <td>
    <span className="breadth-meter" aria-hidden="true"><span style={{ width: `${percent}%` }} /></span>
    {percent.toFixed(digits)}%
  </td>
}

export default function MarketBreadth({ value }) {
  if (!value?.day || !value.hour) return null
  const boards = { '000001.SH': '上证指数', '399001.SZ': '深证成指', '399006.SZ': '创业板指', '000688.SH': '科创50' }
  const divergence = Object.entries(value.boards || {}).filter(([, stats]) => stats.divergence)
  return <section className="trend-breadth" aria-label="非 ST 市场广度">
    <table aria-label="非 ST 市场广度">
      <thead><tr>
        <th scope="col"><span>非 ST</span> <span>市场广度</span></th>
        <th scope="col"><span>上涨</span><span>占比</span></th>
        <th scope="col"><span>涨跌幅</span><span>中位数</span></th>
        {value.sectors && <th scope="col"><span>上涨</span><span>行业占比</span></th>}
      </tr></thead>
      <tbody>{[['day', '当日'], ['hour', '最近 60F']].map(([key, label]) => <tr key={key}>
        <th scope="row">{label}</th>
        <BreadthShare share={value[key].advance} digits={1} />
        <td>
          <span className={value[key].median_pct > 0 ? 'up' : value[key].median_pct < 0 ? 'down' : undefined}>
            {value[key].median_pct.toFixed(2)}%
          </span>
        </td>
        {value.sectors && <BreadthShare share={value.sectors[key]} digits={0} />}
      </tr>)}</tbody>
    </table>
    <div className="trend-breadth-scope">
      有效 {value.observed_returns.toLocaleString()} 只{value.sectors && <>
        {' · '}{value.sectors.count} 个二级行业，<span>按行业内涨跌幅中位数</span>
      </>}
    </div>
    {value.stress && <strong className="trend-risk">暂停新仓 · {value.stress_reason || '普跌保护'}</strong>}
    {divergence.map(([key, stats]) => <div key={key} className="trend-risk">{boards[key] || key} {stats.index_pct.toFixed(2)}% · 对应市场仅 {(100 * stats.day.advance).toFixed(0)}% 个股上涨，中位数 {stats.day.median_pct.toFixed(2)}%</div>)}
  </section>
}

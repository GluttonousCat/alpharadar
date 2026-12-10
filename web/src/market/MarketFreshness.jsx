const day = (value) => value ? value.slice(0, 10) : '暂无'
const stages = { daily: '更新日K与复权因子', universe: '更新股票池', '60F': '补齐60F', audit: '核对数据完整性', snapshot: '重算看板' }

export default function MarketFreshness({ value, children }) {
  if (!value) return <div className="trend-as-of">{children}</div>
  const { warehouse = {}, job = {} } = value
  const snapshotBehind = !value.snapshot_as_of || day(value.snapshot_as_of) < value.expected_date
  const running = job.status === 'running'
  const incomplete = ['error', 'partial'].includes(job.status)
  const absent = job.coverage?.daily_absent > 0
  return <div className="trend-freshness">
    <details>
      <summary>
        {children}
        <span className="trend-collection">{running ? '采集中' : incomplete || snapshotBehind ? '更新待完成' : absent ? '查看缺口' : '采集详情'}</span>
      </summary>
      <div className="trend-warehouse">
        {!running && !incomplete && !snapshotBehind && <span>已展示最近应有交易日的快照。</span>}
        <span>日K入库 {day(warehouse.daily_end)}</span>
        <span>60F入库 {day(warehouse.bar_end)}</span>
        <span>看板截止 {day(value.snapshot_as_of)}</span>
        <span>应有交易日 {value.expected_date} · {value.schedule_enabled ? `交易日 ${value.schedule_time} 自动更新` : '定时更新已关闭'}（上海时间）</span>
      </div>
    </details>
    <div role="status">
      {running && <p>{stages[job.stage] || '后台更新中'}{['60F', 'snapshot'].includes(job.stage) && ` · ${job.completed || 0} / ${job.total || 0} 只`}，完成后自动刷新。</p>}
      {!running && (incomplete || snapshotBehind) && <p>{incomplete ? '更新尚未完成，保留已发布快照。' : '看板尚未更新到最近应有交易日。'} 应有交易日 {value.expected_date}</p>}
      {absent && <p>目标日 {job.coverage.daily_absent} 只缺少日K记录{job.coverage.suspended != null ? `，其中 ${job.coverage.suspended} 只已核实全天停牌` : '，尚未核实停牌状态'}。库内日期为最新记录日期，完整性以逐股审计为准。</p>}
    </div>
  </div>
}

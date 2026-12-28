import { marketJobStage } from './stockList'
const day = (value) => value ? value.slice(0, 10) : '暂无'

export default function MarketFreshness({ value, children }) {
  if (!value) return <div className="trend-as-of">{children}</div>
  const { warehouse = {}, job = {} } = value
  const snapshotBehind = !value.snapshot_as_of || day(value.snapshot_as_of) < value.expected_date
  const running = job.status === 'running'
  const incomplete = ['error', 'partial'].includes(job.status)
  const absent = job.coverage?.daily_absent ?? 0
  const verified = job.coverage?.suspended
  const pending = verified == null ? absent : Math.max(0, absent - verified)
  const label = running ? '采集中' : incomplete || snapshotBehind ? '更新待完成' : pending > 0 ? `待核查缺口 ${pending}` : absent > 0 ? `已核实停牌 ${absent}` : '采集详情'
  const coverageClass = running || incomplete || snapshotBehind || absent === 0 ? ''
    : pending > 0 ? ' trend-coverage-pending' : ' trend-coverage-verified'
  return <div className="trend-freshness">
    <details>
      <summary>
        {children}
        <span className={`trend-collection${coverageClass}`}>{label}</span>
      </summary>
      <div className="trend-warehouse">
        {!running && !incomplete && !snapshotBehind && <span>已展示最近应有交易日的快照。</span>}
        <span>日K入库 {day(warehouse.daily_end)}</span>
        <span>60F入库 {day(warehouse.bar_end)}</span>
        <span>看板截止 {day(value.snapshot_as_of)}</span>
        <span>应有交易日 {value.expected_date} · {value.schedule_enabled ? `交易日 ${value.schedule_time} 自动更新` : '定时更新已关闭'}（上海时间）</span>
        {absent > 0 && <span className="trend-coverage-breakdown">缺口构成：已核实停牌 {verified ?? '未核实'} · 待核查 {pending}</span>}
      </div>
    </details>
    <div role="status">
      {running && <p>{marketJobStage(job.stage)}{['60F', 'snapshot'].includes(job.stage) && ` · ${job.completed || 0} / ${job.total || 0} 只`}，完成后自动刷新。</p>}
      {!running && (incomplete || snapshotBehind) && <p>{incomplete ? '更新尚未完成，保留已发布快照。' : '看板尚未更新到最近应有交易日。'} 应有交易日 {value.expected_date}</p>}
      {absent > 0 && (verified == null ?
        <p>目标日 {absent} 只缺少日K记录，尚未核实停牌状态。库内日期为最新记录日期，完整性以逐股审计为准。</p>
        : pending > 0 ? <p>目标日 {absent} 只缺少日K记录，其中 {verified} 只已核实全天停牌，{pending} 只待核查。</p>
          : <p className="trend-coverage-verified">目标日 {absent} 只缺少日K记录，已全部核实为全天停牌，不影响本轮发布。</p>)}
    </div>
  </div>
}

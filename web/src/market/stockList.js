export const MIN_DISPLAY_SCORE = 72

export const meetsDisplayScore = (stock) => stock.score != null && Number.isFinite(Number(stock.score)) && Number(stock.score) >= MIN_DISPLAY_SCORE

const stages = { daily: '更新日K与复权因子', universe: '更新股票池', '60F': '补齐60F', audit: '核对数据完整性', snapshot: '重算看板' }
export const marketJobStage = (stage) => stages[stage] || '后台更新中'

// Published source rows take precedence over user filters. Missing freshness cannot
// establish that an empty snapshot is the latest one.
export function stockEmptyState({ snapshot, rows = [], freshness, hasFilters = false, meta = {}, stale = false }) {
  if (!snapshot || rows.length) return { kind: 'none' }
  if (snapshot.data?.some(meetsDisplayScore)) return { kind: 'filtered', hasFilters }
  const asOf = snapshot.as_of
  const cutoff = asOf ? `截至 ${String(asOf).replace('T', ' ').slice(0, 16)}` : '截止时间接口未返回'
  const params = { asOf, universe: meta.universe, stage: marketJobStage(freshness?.job?.stage) }
  if (freshness?.job?.status === 'running') return {
    ...params, kind: 'recomputing',
    message: `后台正在重算（${params.stage}），当前已发布快照${cutoff}，完成后自动刷新。`,
  }
  if (stale || !asOf || !freshness?.expected_date || String(asOf).slice(0, 10) < freshness.expected_date) return {
    ...params, kind: 'previous',
    message: `最近已发布快照${cutoff}，暂无满足展示门槛的标的。${!asOf || !freshness?.expected_date ? '是否为最新快照待核实。' : ''}`,
  }
  return {
    ...params, kind: 'empty',
    message: `最新快照（${cutoff}）中没有通过展示门槛的标的。${Number.isFinite(meta.universe) ? `扫描股票池 ${meta.universe.toLocaleString()} 只。` : ''}`,
  }
}

export const stockSearchText = (stock, industries) => `${stock.ts_code}${stock.name}${industries?.[stock.ts_code] || ''}`.toUpperCase()

export function searchStockRows(rows, query, industries) {
  const term = query.trim().toUpperCase()
  return term ? rows?.filter((row) => stockSearchText(row, industries).includes(term)) : rows
}

export function compareStockScores(a, b) {
  const score = (value) => value != null && Number.isFinite(Number(value)) ? Number(value) : -Infinity
  const left = score(a.score)
  const right = score(b.score)
  return left === right ? a.ts_code.localeCompare(b.ts_code) : left > right ? -1 : 1
}

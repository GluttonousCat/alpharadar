export const normalizeLookupTerm = (value) => (value ?? '').replace(/\s+/gu, '').toUpperCase()

export function duplicateNames(items) {
  const seen = new Set()
  return items.some(({ name }) => {
    const key = normalizeLookupTerm(name)
    if (!key) return false
    if (seen.has(key)) return true
    seen.add(key)
    return false
  })
}

export function lookupRelation(screen) {
  if (!screen) return '本轮状态待核实：接口未返回该股的快照记录。'
  if (screen.in_snapshot === false) return '不在本轮扫描范围内，只展示历史走势，不计入当天名单。'
  const { state, score, eligible } = screen
  if (!screen.in_snapshot || !state?.trim() || score == null || !String(score).trim()
    || !Number.isFinite(Number(score)) || typeof eligible !== 'boolean') return '本轮状态待核实'
  return `本轮${eligible ? '已' : '未'}入选：${state}（评分 ${score}）`
}

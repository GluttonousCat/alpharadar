const compareNames = (a, b) => a.localeCompare(b, 'zh-CN')

export function countLimitConcepts(rows, memberships) {
  const counts = new Map()
  for (const { ts_code } of rows) {
    for (const name of new Set(memberships[ts_code])) {
      counts.set(name, (counts.get(name) ?? 0) + 1)
    }
  }
  return new Map([...counts].sort(([a, countA], [b, countB]) => countB - countA || compareNames(a, b)))
}

export function orderConceptTags(tags, counts, primary) {
  return [...new Set(tags)].sort((a, b) => Number(b === primary) - Number(a === primary)
    || (counts.get(b) ?? 0) - (counts.get(a) ?? 0) || compareNames(a, b))
}

export function groupLimitStocks(rows, memberships, counts, selectedConcept) {
  const groups = new Map()
  for (const row of rows) {
    const tags = memberships[row.ts_code]
    if (selectedConcept && !tags?.includes(selectedConcept)) continue
    const name = tags == null ? '概念待补' : (orderConceptTags(tags, counts, selectedConcept)[0] ?? '暂无概念')
    if (!groups.has(name)) groups.set(name, [])
    groups.get(name).push(row)
  }
  return [...groups].sort(([a, rowsA], [b, rowsB]) => Number(counts.has(b)) - Number(counts.has(a))
    || rowsB.length - rowsA.length || compareNames(a, b))
}

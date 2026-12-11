const KIND_LABELS = {
  actual: '实际', estimate: '预测', consensus: '一致预期', previous: '上次预测', guidance: '公司指引',
}

export function forecastKindLabel(kind) {
  return KIND_LABELS[kind]
}

export function hasReportSignal(signal) {
  return [signal?.current, signal?.previous].some(value => value != null && String(value).trim() !== '')
}

export function hasStructuredForecast(structure) {
  if (!structure) return false
  const { rating, target_price: targetPrice, financials, revisions, valuation } = structure
  return Boolean(
    hasReportSignal(rating) || hasReportSignal(targetPrice) || financials?.length ||
    revisions?.length || valuation?.tables?.length || valuation?.findings?.length
  )
}

function forecastKind(point) {
  return point.period_source === 'company_guidance' ? 'guidance' : point.kind
}

export function structureGrid(items = [], revision = false) {
  const columns = new Map()
  const rows = items.map(item => {
    const cells = new Map()
    for (const point of item.series ?? []) {
      const kind = revision ? undefined : forecastKind(point)
      const period = point.period ?? point.period_key ?? '—'
      const key = JSON.stringify([period, point.period_key, kind])
      columns.set(key, { key, period, kind })
      if (!cells.has(key)) cells.set(key, [])
      cells.get(key).push(point)
    }
    return { item, cells }
  })
  return { columns: [...columns.values()], rows }
}

export function structureTables(structure) {
  const financials = structure.financials ?? []
  const revisions = structure.revisions ?? []
  const valuations = structure.valuation?.tables ?? []
  return [
    [financials, '财务表', false],
    [revisions, '预测调整表', true],
    [valuations, '估值表', false],
  ].flatMap(([tables, label, revision]) => tables.map((table, index) => ({
    table, revision, label: tables.length > 1 ? `${label} ${index + 1}` : label,
  })))
}

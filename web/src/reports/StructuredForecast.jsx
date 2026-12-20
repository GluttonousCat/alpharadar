import { useId, useRef } from 'react'
import TableCopy from '../components/TableCopy'
import { columnClass } from '../components/tableData'
import SourceQuote from './SourceQuote'
import { forecastKindLabel, hasReportSignal, structureGrid, structureTables } from './structureTables'

const METRIC_LABELS = {
  revenue: '营业收入', operating_profit: '营业利润', net_profit: '净利润',
  eps: '每股收益', bps: '每股净资产', roe: '净资产收益率', gross_margin: '毛利率', net_margin: '净利率',
  pe: '市盈率', pb: '市净率', ps: '市销率',
}

const pageLabel = page => page ? `PDF 第 ${page} 页` : ''
const anchorTitle = anchor => [pageLabel(anchor?.page), anchor?.quote].filter(Boolean).join('\n')

function ReportSignal({ label, signal }) {
  const { current, previous, currency, anchors } = signal
  const source = anchors?.[0]
  return (
    <div>
      <dt>{label}{currency && <span className="dim"> · {currency}</span>}</dt>
      <dd>
        <span>本期 <strong>{current ?? '—'}</strong></span>
        <span className="dim">上期 {previous ?? '—'}</span>
        {source?.page && <span className="dim structure-page" title={anchorTitle(source)}>{pageLabel(source.page)}</span>}
      </dd>
    </div>
  )
}

function ForecastValue({ point, revision }) {
  const anchors = point.anchors ?? []
  const title = (revision ? anchors : anchors.slice(0, 1)).map(anchorTitle).filter(Boolean).join('\n')
  return (
    <div title={title || undefined}>
      {revision ? (
        <><span className="dim">{point.before?.value_raw ?? '—'}</span> → {point.after?.value_raw ?? '—'}</>
      ) : point.value_raw ?? '—'}
    </div>
  )
}

function ForecastGrid({ table, label, revision, initiallyOpen }) {
  const headingId = useId()
  const tableRef = useRef(null)
  const { columns, rows } = structureGrid(table.items, revision)
  const align = new Map(columns.map(({ key }) => [key, columnClass(rows.flatMap(({ cells }) =>
    (cells.get(key) ?? []).flatMap(point => revision
      ? [point.before?.value_raw, point.after?.value_raw]
      : [point.value_raw])
  ))]))
  const comparison = forecastKindLabel(table.compares)
  const metadata = [
    table.unit && `原表单位 ${table.unit}`,
    table.currency,
    pageLabel(table.page),
    revision && `${comparison || '调整前'} → 本次预测`,
  ].filter(Boolean)

  return (
    <details className="structure-table" open={initiallyOpen}>
      <summary>
        <span id={headingId} className="structure-table-name">{label}{table.role === 'primary' && '（主表）'}</span>
        {metadata.length > 0 && <span className="structure-table-meta dim">{metadata.join(' · ')}</span>}
      </summary>
      {rows.length > 0 && <TableCopy tableRef={tableRef} />}
      <div className="table-wrap structure-table-scroll data-table-scroll" tabIndex={0} role="region" aria-labelledby={headingId}>
        <table ref={tableRef} className="grid data-table structure-grid" aria-labelledby={headingId}>
          <thead>
            <tr><th scope="col">指标</th>{columns.map(({ key, period, kind }) => (
              <th scope="col" key={key} className={align.get(key)}>
                <span>{period}</span>
                {forecastKindLabel(kind) && <span className={`structure-period structure-${kind}`}>{forecastKindLabel(kind)}</span>}
              </th>
            ))}</tr>
          </thead>
          <tbody>
            {rows.map(({ item, cells }, index) => {
              const label = METRIC_LABELS[item.metric]
              return (
                <tr key={index}>
                  <th scope="row">
                    {item.metric_raw || label || item.metric || '—'}
                    {item.metric_raw && label && label !== item.metric_raw && <span className="dim">{label}</span>}
                  </th>
                  {columns.map(({ key, kind }) => (
                    <td key={key} className={[kind === 'actual' && 'dim', align.get(key)].filter(Boolean).join(' ')}>
                      {cells.get(key)?.map((point, i) => <ForecastValue key={i} point={point} revision={revision} />) ?? '—'}
                    </td>
                  ))}
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </details>
  )
}

export default function StructuredForecast({ structure, legacyCount, children }) {
  const titleId = useId()
  const tables = structureTables(structure)
  const primaryIndex = tables.findIndex(({ table }) => table.role === 'primary')
  const findings = structure.valuation?.findings ?? []
  const { rating, target_price: targetPrice, extractor, schema_version: schemaVersion } = structure
  const signals = [['评级', rating], ['目标价', targetPrice]].filter(([, signal]) => hasReportSignal(signal))

  return (
    <section className="structured-forecast" aria-labelledby={titleId}>
      <h3 id={titleId}>结构化预测</h3>
      <p className="structure-note dim">
        表中逐个数字已与原文单元格核对{extractor && ` · 提取器 ${extractor}`}{schemaVersion && ` · 文档 ${schemaVersion}`}
      </p>
      {signals.length > 0 && (
        <dl className="structure-signals">
          {signals.map(([label, signal]) => <ReportSignal key={label} label={label} signal={signal} />)}
        </dl>
      )}
      {tables.length === 0 && <p className="structure-note dim">没有通过核对的预测或估值表。</p>}
      {tables.map(({ table, label, revision }, index) => (
        <ForecastGrid key={table.table ?? index} table={table} label={label} revision={revision}
          initiallyOpen={index === Math.max(0, primaryIndex)} />
      ))}
      {findings.length > 0 && (
        <section className="research-insights">
          <h4>估值依据</h4>
          <ul>{findings.map(({ text, anchors }, index) => (
            <li key={index}>
              <p>{text}</p>
              {anchors?.map((source, i) => <SourceQuote key={i} source={source} />)}
            </li>
          ))}</ul>
        </section>
      )}
      {legacyCount > 0 && (
        <details className="structure-table structure-legacy">
          <summary className="dim">旧版提取结果（{legacyCount} 条）</summary>
          {children}
        </details>
      )}
    </section>
  )
}

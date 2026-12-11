export default function SourceQuote({ source, label = '原文', expanded = false }) {
  if (typeof source?.quote !== 'string' || !source.quote.trim()) return null
  const location = source.page ? `PDF 第 ${source.page} 页` : source.segment ? `正文片段 ${source.segment}` : ''
  return (
    <details className="report-source" open={expanded}>
      <summary className="dim">{[label, location].filter(Boolean).join(' · ')}</summary>
      <blockquote>{source.quote}</blockquote>
    </details>
  )
}

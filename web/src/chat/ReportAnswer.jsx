import { lazy, memo, Suspense, useEffect, useMemo, useState } from 'react'
import Markdownish from '../components/Markdownish'
import { platformApi } from '../platformApi'
import { checkReferences, citationQuote, referenceIds, renderReferences } from './reportReferences'

const CitationDetail = lazy(() => import('../Reports').then(module => ({ default: module.CitationDetail })))
const empty = new Map()

function ReportAnswer({ text }) {
  const ids = useMemo(() => referenceIds(text), [text])
  const [result, setResult] = useState(null)
  const [selection, setSelection] = useState(null)
  useEffect(() => {
    if (!ids.length) return
    const controller = new AbortController()
    const { signal } = controller
    // React's development mount probe is cleaned up before this microtask runs.
    queueMicrotask(async () => {
      if (signal.aborted) return
      const rows = await checkReferences(ids, batch => platformApi.verifyReports(batch, { signal }))
      if (!signal.aborted) setResult({ ids, rows })
    })
    return () => controller.abort()
  }, [ids])

  const rows = result?.ids === ids ? result.rows : empty
  const open = ref => setSelection({ ...ref, quote: citationQuote(text, ref.row.report_id) })
  return <>
    <Markdownish text={text} renderReferences={value => renderReferences(value, rows, open)} />
    {selection && <Suspense fallback={<span role="status">加载研报…</span>}>
      <CitationDetail {...selection} onClose={() => setSelection(null)} />
    </Suspense>}
  </>
}

export default memo(ReportAnswer)

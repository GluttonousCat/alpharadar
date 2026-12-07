import { useEffect, useState } from 'react'
import { platformApi } from '../platformApi'
import { boundedCache } from './chartData'

// Snapshot-bound chart cache shared by every chart on the page, so a stock prefetched
// while the user reads its neighbour opens without waiting.
const cache = boundedCache(40)
const prefetching = new Map()
const cacheKey = (code, runId, timeframe, revision) => `${runId}:${code}:${timeframe}:${revision}`

// Warm the cache for a stock the user is likely to open next. Prefetches are not
// aborted: their result is kept even if the user has moved on.
export function prefetchStockChart(code, runId, timeframe, revision = 0) {
  if (!code || !runId) return
  const key = cacheKey(code, runId, timeframe, revision)
  if (cache.get(key) || prefetching.has(key)) return
  const request = platformApi.marketStock(code, runId, timeframe)
    .then((detail) => { cache.set(key, detail); return detail })
    .finally(() => prefetching.delete(key))
  request.catch(() => { /* A failed prefetch is retried when the stock is opened. */ })
  prefetching.set(key, request)
}

// Abort obsolete requests when quickly switching.
export default function useStockChart(code, runId, timeframe, revision = 0) {
  const [view, setView] = useState({ key: '', identity: '', detail: null, status: 'idle', error: '' })
  const identity = code && runId ? `${runId}:${code}:${timeframe}` : ''
  const key = identity ? cacheKey(code, runId, timeframe, revision) : ''

  useEffect(() => {
    if (!key) return
    const saved = cache.get(key)
    if (saved) {
      setView({ key, identity, detail: saved, status: 'ready', error: '' })
      return
    }
    const controller = new AbortController()
    setView((old) => ({ key, identity, detail: old.identity === identity ? old.detail : null, status: 'loading', error: '' }))
    const request = prefetching.get(key) || platformApi.marketStock(code, runId, timeframe, { signal: controller.signal })
    request.then((detail) => {
      if (controller.signal.aborted) return
      cache.set(key, detail)
      setView({ key, identity, detail, status: 'ready', error: '' })
    }).catch((e) => {
      if (!controller.signal.aborted) setView((old) => ({ ...old, key, identity, status: 'error', error: e.message }))
    })
    return () => controller.abort()
  }, [key, identity, code, runId, timeframe])

  const matches = Boolean(identity && view.identity === identity)
  return {
    detail: matches ? view.detail : null,
    busy: Boolean(key && (view.key !== key || view.status === 'loading')),
    error: matches && view.key === key ? view.error : '',
  }
}

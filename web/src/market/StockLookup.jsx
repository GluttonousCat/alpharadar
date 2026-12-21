import { useEffect, useId, useState } from 'react'
import { platformApi } from '../platformApi'
import { duplicateNames, normalizeLookupTerm } from './stockLookup.js'

export default function StockLookup({ runId, inputRef, value, onChange, onSelect }) {
  const listId = useId()
  const [open, setOpen] = useState(false)
  const [active, setActive] = useState(-1)
  const [attempt, setAttempt] = useState(0)
  const [result, setResult] = useState(null)
  const term = open ? normalizeLookupTerm(value) : ''
  const current = result?.term === term && result.runId === runId ? result : null
  const items = current?.items || []
  const activeId = items[active] ? `${listId}-${active}` : undefined

  useEffect(() => {
    if (!term) return
    const controller = new AbortController()
    const { signal } = controller
    const timer = setTimeout(async () => {
      try {
        const data = await platformApi.marketStockSearch(term, { runId, signal })
        if (!signal.aborted) setResult({ term, runId, items: data.items.slice(0, 10) })
      } catch (error) {
        if (!signal.aborted) setResult({ term, runId, error: error.message || '请求失败' })
      }
    }, 250)
    return () => { clearTimeout(timer); controller.abort() }
  }, [term, runId, attempt])

  useEffect(() => {
    if (activeId) document.getElementById(activeId)?.scrollIntoView({ block: 'nearest' })
  }, [activeId])

  function close() {
    setOpen(false)
    setActive(-1)
    setResult(null)
  }
  function choose(item) {
    close()
    onSelect(item)
  }
  function handleKey(event) {
    if (event.nativeEvent.isComposing) return
    if (event.key === 'Escape') {
      event.preventDefault()
      close()
    } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault()
      setOpen(true)
      if (items.length) {
        const next = event.key === 'ArrowDown' ? active + 1 : active < 0 ? items.length - 1 : active - 1
        setActive((next + items.length) % items.length)
      }
    } else if (event.key === 'Enter' && (items[active] || items.length === 1)) {
      event.preventDefault()
      choose(items[active] || items[0])
    }
  }

  return <div className="stock-lookup" onBlur={(event) => {
    if (!event.currentTarget.contains(event.relatedTarget)) close()
  }}>
    <label htmlFor={`${listId}-input`}>全池查个股 · 不改变当天名单与筛选</label>
    <div className="trend-search">
      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true"><circle cx="10" cy="10" r="6.5" /><path d="m15 15 6 6" /></svg>
      <input ref={inputRef} id={`${listId}-input`} type="search" role="combobox" aria-label="全池查个股"
        placeholder="名称 / 六位代码 / 600519.SH" autoComplete="off" maxLength={32} value={value}
        aria-autocomplete="list" aria-expanded={!!term} aria-controls={term ? listId : undefined}
        aria-activedescendant={activeId} onKeyDown={handleKey} onFocus={() => setOpen(true)}
        onClick={() => setOpen(true)} onChange={(event) => {
          if (normalizeLookupTerm(event.target.value) !== term) setResult(null)
          setActive(-1)
          setOpen(true)
          onChange(event.target.value)
        }} />
    </div>
    {term && <div className="stock-lookup-popup" onMouseDown={(event) => event.preventDefault()}>
      {!current && <p role="status">正在查找…</p>}
      {current?.error && <div role="alert">查找失败：{current.error}
        <button className="btn ghost sm" onClick={() => {
          inputRef.current?.focus()
          setResult(null)
          setAttempt((n) => n + 1)
        }}>重试</button>
      </div>}
      {current?.items && !items.length && <p role="status">未找到匹配的股票，可换一个名称或六位代码。</p>}
      {duplicateNames(items) && <p role="status">有同名股票，请按代码区分。</p>}
      <div id={listId} role="listbox" aria-label="全池匹配结果" aria-busy={!current}>
        {items.map((item, i) => <div key={item.ts_code} id={`${listId}-${i}`} role="option"
          aria-selected={i === active} onClick={() => choose(item)}>
          <span>{item.name || '—'}</span> · {item.ts_code} · {item.market || '—'}
          {item.industry_l2 && <small>{item.industry_l2}</small>}
        </div>)}
      </div>
    </div>}
  </div>
}

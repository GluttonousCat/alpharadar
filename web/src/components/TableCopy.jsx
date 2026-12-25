import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react'
import { visibleTableTsv } from './tableData'

export default function TableCopy({ tableRef, getText, label = '复制表格', scope }) {
  const [state, setState] = useState('')
  const [open, setOpen] = useState(false)
  const [choice, setChoice] = useState(0)
  const trigger = useRef(null)
  const firstChoice = useRef(null)
  const timer = useRef(null)
  const panelId = useId()
  useEffect(() => () => clearTimeout(timer.current), [])
  useLayoutEffect(() => { if (open) firstChoice.current?.focus() }, [open])

  function closePanel() {
    setOpen(false)
    trigger.current?.focus()
  }

  async function copy(option) {
    try {
      await navigator.clipboard.writeText(getText ? getText() : visibleTableTsv(tableRef.current, option?.columns))
      setState(option ? `已复制 ${scope.rowCount} 行 · ${option.columns.length} 列` : '已复制')
    } catch {
      setState('failed')
    }
    clearTimeout(timer.current)
    timer.current = setTimeout(() => setState(''), 2500)
  }

  const status = <span role="status" className={state === 'failed' ? 'data-table-error' : 'data-table-status'}>
    {state === 'failed' ? '复制失败，请选中表格内容后手动复制' : state}
  </span>

  if (scope) {
    const option = scope.options[choice]
    return <div className="data-table-tools scoped-table-copy">
      <button ref={trigger} type="button" className="btn ghost" aria-expanded={open} aria-controls={open ? panelId : undefined} onClick={() => {
        if (open) closePanel()
        else { setChoice(0); setOpen(true) }
      }}>复制本页 {scope.rowCount} 个账号</button>
      {open && <div className="table-copy-panel" id={panelId} onKeyDown={(event) => {
        if (event.key !== 'Escape') return
        event.preventDefault()
        event.stopPropagation()
        closePanel()
      }}>
        <fieldset aria-describedby={`${panelId}-columns`}>
          <legend>复制字段</legend>
          {scope.options.map(({ label: optionLabel }, index) => <label key={optionLabel}>
            <input ref={index === 0 ? firstChoice : undefined} type="radio" name={panelId} checked={choice === index} onChange={() => setChoice(index)} />
            {optionLabel}
          </label>)}
        </fieldset>
        <p id={`${panelId}-columns`}>列名：{option.columns.map((index) => scope.headers[index]).join('、')}</p>
        <div className="page-actions">
          <button type="button" className="btn" onClick={() => { closePanel(); copy(option) }}>复制</button>
          <button type="button" className="btn ghost" onClick={closePanel}>取消</button>
        </div>
      </div>}
      {status}
    </div>
  }

  return (
    <div className="data-table-tools">
      <button type="button" className="btn ghost" onClick={() => copy()}>
        {state === '已复制' ? state : label}
      </button>
      {status}
    </div>
  )
}

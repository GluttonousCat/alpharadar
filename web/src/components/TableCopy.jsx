import { useEffect, useRef, useState } from 'react'
import { visibleTableTsv } from './tableData'

export default function TableCopy({ tableRef, getText, label = '复制表格' }) {
  const [state, setState] = useState('')
  const timer = useRef(null)
  useEffect(() => () => clearTimeout(timer.current), [])

  async function copy() {
    try {
      await navigator.clipboard.writeText(getText ? getText() : visibleTableTsv(tableRef.current))
      setState('copied')
    } catch {
      setState('failed')
    }
    clearTimeout(timer.current)
    timer.current = setTimeout(() => setState(''), 2500)
  }

  return (
    <div className="data-table-tools">
      <button type="button" className="btn ghost" onClick={copy}>
        {state === 'copied' ? '已复制' : label}
      </button>
      <span role="status" className={state === 'failed' ? 'data-table-error' : 'data-table-status'}>
        {state === 'failed' ? '复制失败，请选中表格内容后手动复制' : state === 'copied' ? '已复制' : ''}
      </span>
    </div>
  )
}

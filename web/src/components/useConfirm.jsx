import { useCallback, useRef, useState } from 'react'
import ConfirmDialog from './ConfirmDialog'

// Promise-based confirmation for actions that must not happen by accident:
//   const [confirm, confirmDialog] = useConfirm()
//   if (!(await confirm({ title, message, confirmLabel, danger }))) return
// Render the returned dialog once in the component that owns the action.
export default function useConfirm() {
  const [options, setOptions] = useState(null)
  const resolver = useRef(null)
  const settle = useCallback((result) => {
    const resolve = resolver.current
    resolver.current = null
    setOptions(null)
    resolve?.(result)
  }, [])
  const confirm = useCallback((next) => new Promise((resolve) => {
    resolver.current?.(false)
    resolver.current = resolve
    setOptions(next)
  }), [])
  const dialog = <ConfirmDialog open={Boolean(options)} {...options} onConfirm={() => settle(true)} onCancel={() => settle(false)} />
  return [confirm, dialog]
}

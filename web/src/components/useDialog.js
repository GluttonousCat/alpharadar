import { useEffect, useRef } from 'react'

// Modal focus handling: move focus into the dialog when it opens and give it back to
// whatever had it when the dialog closes.
export default function useDialog(open) {
  const ref = useRef(null)
  useEffect(() => {
    if (!open) return
    const previous = document.activeElement
    ref.current?.focus({ preventScroll: true })
    return () => { if (previous?.isConnected) previous.focus({ preventScroll: true }) }
  }, [open])
  return ref
}

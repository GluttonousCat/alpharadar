import { useEffectEvent, useLayoutEffect, useRef } from 'react'

// A native modal makes the rest of the platform inert, including the sidebar.
// A cached page can suspend its dialog without discarding the draft it contains.
export default function useDialog(open, onDismiss, { backdrop = true } = {}) {
  const ref = useRef(null)
  const dismiss = useEffectEvent(onDismiss)
  useLayoutEffect(() => {
    const dialog = ref.current
    if (!open || !dialog) return
    const previous = document.activeElement
    function cancel(event) {
      event.preventDefault()
      dismiss()
    }
    function outside(event) {
      if (!backdrop || event.target !== dialog) return
      const { top, right, bottom, left } = dialog.getBoundingClientRect()
      if (event.clientX < left || event.clientX > right || event.clientY < top || event.clientY > bottom) dismiss()
    }
    function containTab(event) {
      if (event.key !== 'Tab' || event.defaultPrevented) return
      const targets = Array.from(dialog.querySelectorAll('button, input, textarea, select, summary, a[href], [tabindex]'))
        .filter(el => el.tabIndex >= 0 && !el.matches(':disabled') && !el.closest('[inert]') && el.getClientRects().length)
      const index = targets.indexOf(document.activeElement)
      if (index < 0 || (event.shiftKey ? index === 0 : index === targets.length - 1)) {
        event.preventDefault()
        targets.at(event.shiftKey ? -1 : 0)?.focus()
      }
    }
    dialog.addEventListener('cancel', cancel)
    dialog.addEventListener('click', outside)
    dialog.addEventListener('keydown', containTab)
    dialog.showModal()
    return () => {
      dialog.removeEventListener('cancel', cancel)
      dialog.removeEventListener('click', outside)
      dialog.removeEventListener('keydown', containTab)
      dialog.close()
      if (previous?.isConnected && !previous.closest('[hidden]')) previous.focus({ preventScroll: true })
    }
  }, [open, backdrop])
  return ref
}

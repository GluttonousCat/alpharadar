import useDialog from './useDialog'

// One confirmation style for the whole platform: a native modal, Esc and backdrop dismiss,
// focus returns to the control that opened it. The cancel button is focused first.
export default function ConfirmDialog({ open, title, message, confirmLabel = '确认', cancelLabel = '取消', danger = false, onConfirm, onCancel }) {
  const ref = useDialog(open, onCancel)
  return (
    <dialog className="modal confirm-dialog" ref={ref} aria-labelledby="confirm-title" aria-describedby="confirm-message">
      <div className="modal-head"><h2 id="confirm-title">{title}</h2></div>
      <p id="confirm-message" className="confirm-message">{message}</p>
      <div className="page-actions confirm-actions">
        <button className="btn ghost" type="button" onClick={onCancel}>{cancelLabel}</button>
        <button className={danger ? 'btn danger' : 'btn'} type="button" onClick={onConfirm}>{confirmLabel}</button>
      </div>
    </dialog>
  )
}

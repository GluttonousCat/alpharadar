import { useLayoutEffect, useState } from 'react'
import useDialog from '../components/useDialog'
import { questions, questionText, reportNotice, sourceLabel } from './runState'

const selectStyle = {
  width: '100%', minHeight: 44, paddingInline: 10, border: '1px solid var(--border-strong)',
  borderRadius: 'var(--r-md)', color: 'var(--text)', background: 'var(--bg)', font: 'inherit',
}

export default function QuestionPreview({ item, chat, busy, onCancel, onConfirm }) {
  const [text, setText] = useState(item.text)
  const [target, setTarget] = useState(item.target || 'current')
  const [mode, setMode] = useState(item.local ? 'send' : item.mode || 'draft')
  const [choice, setChoice] = useState(null)
  // A terminal frame can advance the queue while the user edits the preview.
  // A replacement applies only to the list the user actually reviewed.
  const action = choice?.queue === chat.queued ? choice?.action || '' : ''
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const ref = useDialog(true, () => { if (!saving) onCancel() })
  const current = target === 'current'
  const queued = current ? questions(chat) : []
  const conflict = mode === 'send' && queued.length > 0
  const notice = reportNotice(item.source)
  const question = questionText({ source: item.source, text })
  const tooLong = question.length > 16000
  const paused = conflict && chat.queued.paused && action !== 'replace'
  const waiting = current && busy

  // Keep native dialog cancellation ahead of the progress popover's
  // document capture listener and the chat's Esc-to-stop shortcut.
  useLayoutEffect(() => {
    function escape(event) {
      if (event.key === 'Escape' && !event.isComposing && event.keyCode !== 229) event.stopPropagation()
    }
    window.addEventListener('keydown', escape, true)
    return () => window.removeEventListener('keydown', escape, true)
  }, [])

  async function confirm(event) {
    event.preventDefault()
    if (saving || !text.trim() || tooLong || (conflict && !action)) return
    setSaving(true)
    try {
      const result = await onConfirm({ text: question, mode, target, action: conflict ? action : 'append' })
      if (result) setError(result)
    } catch {
      setError('操作未完成，请检查目标会话后重试。')
    } finally {
      setSaving(false)
    }
  }

  const label = sourceLabel(item.source) || (item.local ? '智能对话' : '来自旧版的待确认问题')
  const button = mode === 'draft' ? '放入草稿' : conflict && !action ? '请选择处理方式' : paused ? '追加到暂停队列' : waiting ? '确认排队' : '确认发送'
  return <dialog ref={ref} className="modal chat-preview" aria-labelledby="chat-preview-title"
    style={{ width: 510, overflowWrap: 'anywhere' }}>
    <form onSubmit={confirm} style={{ display: 'grid', gap: 14, gridTemplateColumns: 'minmax(0, 1fr)', fontSize: 14, lineHeight: 1.6 }}>
      <div className="modal-head"><h2 id="chat-preview-title">追问预览</h2></div>
      <div>
        {item.source?.type === 'report' ? <>
          <strong>研报「{item.source.title || '未命名'}」</strong>
          <div>报告 ID {item.source.report_id} · {item.source.publish_date || '日期未知'} · {item.source.org_name || '机构未知'}</div>
        </> : <strong>{label}</strong>}
        {notice && <div role="status" style={{ color: 'var(--text-2)' }}>{notice}</div>}
      </div>
      <label>目标会话
        <select style={selectStyle} value={target} onChange={e => { setTarget(e.target.value); setChoice(null); setError('') }}>
          <option value="current">当前会话 · {chat.title}</option>
          <option value="new">新建会话</option>
        </select>
      </label>
      <label>问题
        <textarea rows={4} value={text} onChange={e => setText(e.target.value)}
          style={{ display: 'block', width: '100%', resize: 'vertical', padding: 10, borderRadius: 'var(--r-md)', border: '1px solid var(--border-strong)', color: 'var(--text)', background: 'var(--bg)', font: 'inherit' }} />
      </label>
      <label>发送方式
        <select style={selectStyle} value={mode} onChange={e => { setMode(e.target.value); setChoice(null) }}>
          <option value="draft">仅放入草稿</option>
          <option value="send">回答完成后发送（排队）</option>
        </select>
      </label>
      {queued.length > 0 && <div>
        <div role="status">当前会话有 {queued.length} 条待发问题{chat.queued.paused && '，自动发送已暂停'}。</div>
        <ol style={{ marginBlock: 4, paddingLeft: 24, maxHeight: '14dvh', overflow: 'auto' }}>
          {queued.map((q, i) => <li key={i}>{q}</li>)}
        </ol>
        {conflict && <label>已有队列
          <select style={selectStyle} value={action} onChange={e => setChoice({ queue: chat.queued, action: e.target.value })}>
            <option value="" disabled>请选择处理方式</option>
            <option value="keep">保留原有，放弃本次发送</option>
            <option value="append">追加到队尾</option>
            <option value="replace">替换全部待发问题</option>
          </select>
        </label>}
      </div>}
      <div role="status" style={{ color: 'var(--text-2)' }}>
        {mode === 'draft' ? (item.fromInput ? '将编辑后的问题放入输入框，不会发送。' : '保留已有草稿，问题放到输入框末尾，不会发送。')
          : conflict && !action ? '请先选择如何处理已有队列。'
          : conflict && action === 'keep' ? '保留原队列和草稿，不发送本次问题。'
          : paused ? '追加后仍暂停，需要手动发送。'
          : waiting ? '当前回答成功完成后按顺序发送。停止时退回草稿，失败时暂停。'
          : '目标会话空闲，确认后立即发送。'}
      </div>
      {(error || tooLong) && <div role="alert" style={{ color: 'var(--danger)' }}>{tooLong ? '问题和来源合计超过 16000 字，请缩短问题。' : error}</div>}
      <div className="page-actions" style={{ justifyContent: 'end', flexWrap: 'wrap' }}>
        <button className="btn ghost" type="button" disabled={saving} onClick={onCancel}>取消</button>
        <button className="btn" type="submit" disabled={saving || !text.trim() || tooLong || (conflict && !action)}>
          {conflict && action === 'keep' ? '保留原有' : button}
        </button>
      </div>
    </form>
  </dialog>
}

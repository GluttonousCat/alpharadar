import { Fragment, memo, useEffect, useId, useRef, useState } from 'react'
import { toolStepView } from './toolLabels'
import { formatWait, progressCounts, waitSeconds } from './runState'

// Only this component ticks. Neither the transcript nor persisted workspace receives ticks.
export default memo(function ResearchProgress({ message, streaming }) {
  const id = useId()
  const buttonRef = useRef(null)
  const [expanded, setExpanded] = useState(null)
  const [now, setNow] = useState(Date.now)
  const waiting = streaming && !message.stoppedAt && !message.firstTextAt && !message.text
  const open = expanded ?? waiting
  const stages = message.stages || []
  const { ended, known } = progressCounts(stages)
  const elapsed = message.startedAt ? waitSeconds(message.startedAt, message.firstTextAt ?? message.stoppedAt, now) : null
  useEffect(() => {
    if (!waiting) return
    const timer = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(timer)
  }, [waiting])
  useEffect(() => { setExpanded(null) }, [waiting])
  useEffect(() => {
    if (!open) return
    // Capture gives the process overlay priority over history and stopping a run.
    const escape = (event) => {
      if (event.key !== 'Escape' || event.isComposing || event.keyCode === 229) return
      if (buttonRef.current?.closest('[hidden]')) return
      event.preventDefault()
      event.stopPropagation()
      setExpanded(false)
      buttonRef.current?.focus({ preventScroll: true })
    }
    document.addEventListener('keydown', escape, true)
    return () => document.removeEventListener('keydown', escape, true)
  }, [open])
  const current = stages.at(-1)
  const stageLabel = toolStepView({ message: message.stage })?.label || message.stage || toolStepView(current)?.label || current?.message || '正在理解问题'
  return (
    <section className="chat-process" aria-label="回答研究进度">
      <button ref={buttonRef} type="button" className="process-toggle" aria-expanded={open} aria-controls={id} onClick={() => setExpanded(!open)}>
        <span className="process-label">{waiting ? `${stageLabel} · 已结束 ${ended}/${known} 个已知步骤` : `研究过程 · ${known} 个步骤`}</span>
        {elapsed != null && <span className="process-time" aria-live="off" aria-label={`${message.firstTextAt ? '首字等待' : '已等待'}${formatWait(elapsed)}`}>{message.firstTextAt ? '首字 ' : '等待 '}{formatWait(elapsed)}</span>}
        <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true"><path d={open ? 'm6 15 6-6 6 6' : 'm6 9 6 6 6-6'} /></svg>
      </button>
      {open && <div id={id} className={`process-popover${waiting ? ' waiting' : ''}`} role="region" aria-label="研究步骤" tabIndex={0}>
        {waiting && elapsed >= 15 && <p className="process-expectation">正在查询多个数据源，通常需要 20–40 秒</p>}
        <div className="agent-steps">
          {!known && <div className="agent-step active">正在理解问题，随后查询相关数据</div>}
          {stages.map((stage, index) => {
            const step = toolStepView(stage)
            const parallel = stage.batch != null && stage.batchSize > 1
            const first = parallel && stages[index - 1]?.batch !== stage.batch
            const ended = stage.done || stage.failed
            return <Fragment key={index}>
              {first && <div className="agent-batch-label">并行 ×{stage.batchSize}</div>}
              <div className={`agent-step ${parallel ? 'batched' : ''} ${stage.failed ? 'failed' : ended ? 'ok' : 'active'}`} title={step?.title}>
                <span className="agent-dot" aria-label={stage.failed ? '失败' : ended ? '完成' : '进行中'}>{stage.failed ? '!' : ended ? '✓' : ''}</span>
                {step?.label || stage.message}{step?.meta ? ` · ${step.meta}` : ''}
              </div>
            </Fragment>
          })}
        </div>
      </div>}
    </section>
  )
})

import { parseToolStage } from './toolLabels.js'
import { updatePresentation } from './runState.js'

// The caller binds this updater to the subscribed run, including terminal-late frames.
export function applyEvent(ev, updateMessage, run) {
  if (ev.type === 'done') { run.done = true }
  else if (ev.type === 'run_finished') {
    run.status = ev.status
    updateMessage((msg) => {
      const settled = updatePresentation(msg, 'run_finished')
      return ev.status === 'cancelled' ? { ...settled, notice: '已停止生成' } : settled
    })
  } else if (ev.type === 'stage') {
    updateMessage((msg) => {
      // First stage "意图识别: X" determines the answer type early (badge shows immediately)
      const im = /^意图识别:\s*(\w+)/.exec(ev.message || '')
      // Narrative stages end when the next starts. Tools end only on their own result.
      const stages = [
        ...(msg.stages || []).map((s) => s.tool || s.done ? s : { ...s, done: true }),
        { message: ev.message, tool: parseToolStage(ev.message)?.tool, batch: ev.batch, batchSize: ev.batch_size, ok: false },
      ]
      return { ...msg, stage: ev.message, stages, intent: im ? im[1] : msg.intent }
    })
  } else if (ev.type === 'tool_call') {
    // Tool finished: match step by same-batch + same tool (raw stage prefix kept for stored history); mark red on failure
    updateMessage((msg) => {
      const stages = (msg.stages || []).slice()
      const prefix = `调用 ${ev.tool}(`
      const matches = (s) => s.tool === ev.tool || (s.message || '').startsWith(prefix)
      let idx = stages.findIndex((s) => !s.done && s.batch === ev.batch && matches(s))
      if (idx === -1) idx = stages.findIndex((s) => !s.done && matches(s))
      if (idx === -1) {
        idx = stages.length
        stages.push({ message: '', tool: ev.tool, batch: ev.batch })
      }
      if (stages[idx]) {
        stages[idx] = {
          ...stages[idx], done: true,
          tool: stages[idx].tool || ev.tool,
          elapsedMs: ev.elapsed_ms, rows: ev.rows ?? 0,
          failed: !ev.ok,
        }
      }
      return { ...msg, stages }
    })
  } else if (ev.type === 'data') {
    // Tabular results accumulate into a card stream (compound answers may yield multiple tables; keep all)
    updateMessage((msg) => ({
      ...msg,
      intent: msg.intent || ev.intent,
      tables: [...(msg.tables || []),
        { data: ev.data, columns: ev.columns, rows: ev.rows }],
      stage: '',
      stages: (msg.stages || []).map((s) => s.tool ? s : { ...s, done: true }),
    }))
  } else if (ev.type === 'delta') {
    const receivedAt = ev.text ? Date.now() : undefined
    updateMessage((msg) => ({
      ...msg, text: ev.replace ? ev.text : msg.text + ev.text, stage: '',
      firstTextAt: msg.firstTextAt ?? receivedAt,
      stages: (msg.stages || []).map((s) => s.tool ? s : { ...s, done: true }),
    }))
  } else if (ev.type === 'error') {
    run.failed = true
    updateMessage((msg) => ({
      ...msg, error: ev.message, stage: '',
      stages: (msg.stages || []).map((s) => s.tool ? s : { ...s, done: true }),
    }))
  }
}


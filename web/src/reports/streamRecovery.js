// The HTTP layer owns expiry, cancellation and transport detection. A clean EOF
// without the protocol's done frame is also an interruption.
export function streamFailure(error, online = true) {
  if (error?.expired || error?.name === 'AbortError') return null
  if (error?.type === 'error' || error?.status) {
    return `服务端返回错误：${error.message || '生成失败，请稍后重试。'}`
  }
  if (error?.transport && !online) return '网络已断开，请恢复连接后重试。'
  if (error?.timeout) return '连接中断，请求超时，请稍后重试。'
  return '连接中断，未收到完整结果，请重试。'
}

// One local identity per request, including retries of the same report or chain.
// Only a terminal attempt can be replaced. No timer or network side effects.
export function beginAttempt(current, request) {
  if (current?.pending) return null
  return { request, pending: true }
}

export function acceptEvent(current, attempt, event, online = true) {
  if (current !== attempt || !current?.pending) return null
  if (event.type === 'done') return { ...current, pending: false }
  if (event.type === 'error' || event.type === 'end') {
    const error = event.type === 'error' ? event : event.error
    return { ...current, pending: false, error: streamFailure(error, online) }
  }
  return current
}

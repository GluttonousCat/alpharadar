export function buildTurnIndex(messages) {
  const turns = []
  let current
  messages.forEach((message, messageIndex) => {
    if (message?.role === 'user') {
      const number = turns.length + 1
      const question = typeof message.text === 'string' ? message.text.trim() : ''
      const characters = Array.from(question)
      const title = characters.length > 20 ? `${characters.slice(0, 20).join('')}…` : question || `第 ${number} 轮`
      current = { number, messageIndex, title, question, answer: '' }
      turns.push(current)
    } else if (current && message?.role === 'assistant' && typeof message.text === 'string' && message.text) {
      current.answer += current.answer ? `\n${message.text}` : message.text
    }
  })
  return turns
}

export function filterTurns(turns, query) {
  const keyword = query.trim().toLowerCase()
  if (!keyword) return turns
  return turns.filter(({ question, answer }) => question.toLowerCase().includes(keyword) || answer.toLowerCase().includes(keyword))
}

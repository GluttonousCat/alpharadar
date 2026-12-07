const isFence = (line) => line.trim().startsWith('```')

// Split streaming Markdown at the last blank line outside a code block. Rendering
// `stable` and `tail` one after the other gives the same lines as rendering `text`
// (stable keeps the blank line's first newline, tail starts after it), so the finished
// paragraphs can stay memoized while only the paragraph being written re-parses.
export function splitStable(text) {
  let cut = text.lastIndexOf('\n\n')
  while (cut >= 0) {
    const stable = text.slice(0, cut + 1)
    if (stable.split('\n').filter(isFence).length % 2 === 0) return [stable, text.slice(cut + 2)]
    cut = cut > 0 ? text.lastIndexOf('\n\n', cut - 1) : -1
  }
  return ['', text]
}

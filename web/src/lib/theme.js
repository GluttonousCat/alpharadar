// Canvas charts cannot use CSS variables, so they read the theme's custom properties
// at runtime. The fallbacks serve Node tests and any render before styles load;
// theme.test.js keeps them equal to styles/tokens.css.
export const FALLBACK = {
  '--bg-2': '#ffffff',
  '--border-strong': '#b6c2cd',
  '--text-dim': '#4c5b6d',
  '--text-faint': '#5b697b',
  '--accent': '#315f7d',
  '--accent-soft': '#2a5a79',
  '--accent-deep': '#203f56',
  '--up': '#bd283a',
  '--down': '#007454',
  '--danger': '#aa2736',
  '--gold': '#814f08',
  '--violet': '#69409c',
  '--series-blue': '#235e99',
  '--series-teal': '#0b6b70',
  '--chart-bg': '#ffffff',
  '--chart-grid': '#edf0f3',
  '--chart-border': '#d8dfe6',
  '--chart-text': '#4c5b6d',
  '--chart-crosshair': '#70889a',
  '--ma-fast': '#9b5b0a',
  '--ma-quick': '#ad377f',
  '--ma-slow': '#1766a1',
}

let cache = null

/** The current value of a theme token, e.g. token('--up'). */
export function token(name) {
  if (typeof document === 'undefined' || typeof getComputedStyle !== 'function') return FALLBACK[name]
  if (!cache) cache = getComputedStyle(document.documentElement)
  return cache.getPropertyValue(name).trim() || FALLBACK[name]
}

/** #rrggbb with an alpha channel, for series that need a translucent fill. */
export function alpha(hex, opacity) {
  const a = Math.round(Math.min(1, Math.max(0, opacity)) * 255).toString(16).padStart(2, '0')
  return `${hex.slice(0, 7)}${a}`
}

/** The colours every lightweight-charts instance shares. */
export function chartChrome() {
  const border = token('--chart-border')
  const crosshair = { color: token('--chart-crosshair'), labelBackgroundColor: token('--accent-deep') }
  return {
    layout: { background: { color: token('--chart-bg') }, textColor: token('--chart-text') },
    grid: { vertLines: { color: token('--chart-grid') }, horzLines: { color: token('--chart-grid') } },
    rightPriceScale: { borderColor: border },
    timeScale: { borderColor: border },
    crosshair: { vertLine: crosshair, horzLine: crosshair },
  }
}

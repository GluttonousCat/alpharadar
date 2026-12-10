// Canvas charts cannot use CSS variables, so they read the theme's custom properties
// at runtime. The fallbacks serve Node tests and any render before styles load;
// theme.test.js keeps them equal to styles/tokens.css.
export const FALLBACK = {
  '--bg-2': '#ffffff',
  '--border-strong': '#bccac4',
  '--text-dim': '#51605b',
  '--text-faint': '#586862',
  '--accent': '#24624f',
  '--accent-soft': '#215e4b',
  '--accent-deep': '#193e34',
  '--up': '#bd283a',
  '--down': '#007454',
  '--danger': '#aa2736',
  '--gold': '#814f08',
  '--violet': '#69409c',
  '--series-blue': '#235e99',
  '--series-teal': '#0b6b70',
  '--chart-bg': '#ffffff',
  '--chart-grid': '#edf1ef',
  '--chart-border': '#d9e2dd',
  '--chart-text': '#51605b',
  '--chart-crosshair': '#738880',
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

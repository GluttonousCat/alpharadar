// Canvas charts cannot use CSS variables, so they read the theme's custom properties
// at runtime. The fallbacks serve Node tests and any render before styles load;
// theme.test.js keeps them equal to styles/tokens.css.
export const FALLBACK = {
  '--bg-2': '#10151e',
  '--border-strong': '#40506a',
  '--text-dim': '#acbacc',
  '--text-faint': '#97a6bb',
  '--accent': '#3b82f6',
  '--accent-soft': '#79b8ff',
  '--accent-deep': '#1d4ed8',
  '--up': '#ef5350',
  '--down': '#26a69a',
  '--danger': '#f87171',
  '--gold': '#f5b942',
  '--violet': '#a78bfa',
  '--chart-bg': '#10151e',
  '--chart-grid': '#1f2836',
  '--chart-border': '#2b3647',
  '--chart-text': '#acbacc',
  '--chart-crosshair': '#60a5fa',
  '--ma-fast': '#f5b942',
  '--ma-quick': '#e48fc6',
  '--ma-slow': '#7dd3fc',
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

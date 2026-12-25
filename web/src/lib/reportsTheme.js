export const REPORTS_THEME = 'alpha:reports-theme'
export const REPORTS_THEME_EVENT = 'reports:theme'
export const REPORTS_THEME_QUERY = '(prefers-color-scheme: dark)'

export function readReportsThemePreference() {
  try {
    const theme = localStorage.getItem(REPORTS_THEME)
    return theme === 'dark' || theme === 'light' ? theme : null
  } catch { return null }
}

export function readReportsTheme() {
  return readReportsThemePreference() ?? (window.matchMedia(REPORTS_THEME_QUERY).matches ? 'dark' : 'light')
}

export function saveReportsTheme(theme) {
  try { localStorage.setItem(REPORTS_THEME, theme) } catch { /* The choice still applies to this visit. */ }
  window.dispatchEvent(new CustomEvent(REPORTS_THEME_EVENT, { detail: theme }))
}

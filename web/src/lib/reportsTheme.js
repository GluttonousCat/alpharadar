export const REPORTS_THEME = 'alpha:reports-theme'
export const REPORTS_THEME_EVENT = 'reports:theme'

export function readReportsTheme() {
  try {
    if (localStorage.getItem(REPORTS_THEME) === 'dark') return 'dark'
  } catch { /* Use the workbench theme when storage is unavailable. */ }
  return 'light'
}

export function saveReportsTheme(theme) {
  try { localStorage.setItem(REPORTS_THEME, theme) } catch { /* The choice still applies to this visit. */ }
  window.dispatchEvent(new CustomEvent(REPORTS_THEME_EVENT, { detail: theme }))
}

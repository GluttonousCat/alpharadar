import { isRetiredScreen, releaseLabel } from './screenVersion'
import './screenVersion.css'

export default function ScreenVersionBadge({ version }) {
  const label = releaseLabel(version)
  if (!label) return null
  if (isRetiredScreen(version)) return <span className="screen-version">历史 · {label}</span>
  return <span className="screen-version screen-version-release" title={`筛选策略 · ${label}`}>{label}</span>
}

import labels from '../../../skills/trend/screen_versions.json' with { type: 'json' }

export const releaseLabel = (version) => {
  const label = labels[version] || version
  return label === 'v2.0' || label === 'v1.6' ? label : null
}

export const isRetiredScreen = version => releaseLabel(version) === 'v1.6'

export function pendingReleaseNotice(snapshot) {
  if (!snapshot) return null
  const active = labels[snapshot.latest_rules_version] || snapshot.latest_rules_version
  const published = labels[snapshot.version] || snapshot.version
  const retired = [active, published, snapshot.metadata?.config?.release_label].some(isRetiredScreen)
  if (!retired && (!active || !published || active === published)) return null
  const next = active && !isRetiredScreen(active) ? active : '新版'
  return `等待 ${next} 盘后筛选结果，发布后将自动更新。`
}

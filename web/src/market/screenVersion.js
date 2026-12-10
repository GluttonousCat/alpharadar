import labels from '../../../skills/trend/screen_versions.json' with { type: 'json' }

export const releaseLabel = (version) => {
  const label = labels[version] || version
  return label === 'v2.0' || label === 'v1.6' ? label : null
}

export function pendingReleaseNotice(snapshot, asOf) {
  const active = labels[snapshot.latest_rules_version] || snapshot.latest_rules_version
  const published = labels[snapshot.version] || snapshot.version
  if (!active || !published || active === published) return null
  return `运行策略 ${active}。当前显示 ${published} 快照，数据截至 ${asOf}。盘后数据校验通过后将自动更新。`
}

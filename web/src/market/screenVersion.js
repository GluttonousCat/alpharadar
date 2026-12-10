import labels from '../../../skills/trend/screen_versions.json' with { type: 'json' }

export const releaseLabel = (version) => {
  const label = labels[version] || version
  return label === 'v2.0' || label === 'v1.6' ? label : null
}

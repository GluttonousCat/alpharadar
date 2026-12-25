import { Component } from 'react'

/** Keep a failed feature or chunk load from taking down platform navigation. */
export default class FeatureBoundary extends Component {
  state = { failed: false, resource: false }

  static resourceError(error) {
    const message = error?.message || ''
    const css = /^Unable to preload CSS for (\S+)$/.exec(message)
    if (css) return { kind: 'style', url: css[1] }
    const script = /^(?:Failed to fetch dynamically imported module|error loading dynamically imported module):\s*(\S+)$/i.exec(message)
    if (script || /^(?:Importing a module script failed\.?|Loading chunk .+ failed\.)$/i.test(message)) {
      return { kind: 'script', url: script?.[1] }
    }
    return null
  }

  static getDerivedStateFromError(error) {
    return { failed: true, resource: Boolean(FeatureBoundary.resourceError(error)) }
  }

  retry = () => {
    this.props.onRetry()
    this.setState({ failed: false, resource: false })
  }

  render() {
    if (this.state.failed) return <div className="loading" role="alert">
      <p>{this.state.resource ? '页面资源加载失败' : '页面暂时无法加载'}</p>
      {this.props.onRetry && <button type="button" className="btn" onClick={this.retry}>重试加载本模块</button>}
      <p>会丢失未保存的输入，页面地址与已保存草稿保留</p>
      <button type="button" className="btn ghost" onClick={() => window.location.reload()}>刷新整页</button>
    </div>
    return this.props.children
  }
}

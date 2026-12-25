import { describeRule, makeCondition, makeGroup, makeIndicator, metricNames, operatorNames, periodMetrics } from './ruleVocabulary'

const periodLabels = { ma: '均线周期', ema: '均线周期', rsi: 'RSI 周期', atr: 'ATR 周期', volume_ratio: '量比周期', prior_high: '回看根数', prior_low: '回看根数', return_pct: '涨幅根数' }

function Operand({ value, onChange, allowConstant, label }) {
  const metric = value.type === 'constant' ? 'constant' : value.metric
  return <div className="quant-condition-group" role="group" aria-label={`${label}指标`}>
    <strong>{label}指标</strong>
    <div className="quant-operand">
      {value.type === 'indicator' && <select className="quant-timeframe" aria-label={`${label}周期`} value={value.timeframe} onChange={(e) => onChange({ ...value, timeframe: e.target.value })}><option value="60F">60F</option><option value="1D">日K</option></select>}
      <select className="quant-metric" aria-label={`${label}指标`} value={metric} onChange={(e) => onChange(e.target.value === 'constant' ? { type: 'constant', value: 0 } : { ...makeIndicator(e.target.value), timeframe: value.timeframe || '60F', lag: value.lag || 0, multiplier: value.multiplier || 1 })}>
        {allowConstant && <option value="constant">数值</option>}{Object.entries(metricNames).map(([key, name]) => <option key={key} value={key}>{name}</option>)}
      </select>
    </div>
    {value.type === 'constant' ? <label className="quant-parameter">数值 <input aria-label={`${label}数值`} type="number" step="any" required value={value.value} onChange={(e) => onChange({ ...value, value: e.target.value === '' ? '' : Number(e.target.value) })} /></label> : <>
      {periodMetrics.has(metric) && <label className="quant-parameter">{periodLabels[metric]} <input aria-label={`${label}${periodLabels[metric]}`} type="number" min={2} max={250} step={1} required value={value.period} onChange={(e) => onChange({ ...value, period: e.target.value === '' ? '' : Number(e.target.value) })} /></label>}
      <details className="quant-reference"><summary aria-label={`${label}引用，向前 ${value.lag} 根，乘以 ${value.multiplier}`}>向前 {value.lag} 根 ×{value.multiplier}</summary><label>向前引用<input aria-label={`${label}向前引用`} type="number" min={0} max={250} step={1} value={value.lag} onChange={(e) => onChange({ ...value, lag: Number(e.target.value) })} /></label><label>乘以倍数<input aria-label={`${label}倍数`} type="number" min={.001} max={100} step="any" value={value.multiplier} onChange={(e) => onChange({ ...value, multiplier: Number(e.target.value) })} /></label></details>
    </>}
  </div>
}

function GroupEditor({ value, onChange, label, depth = 0 }) {
  const replace = (index, child) => onChange({ ...value, children: value.children.map((current, i) => i === index ? child : current) })
  return <div className="quant-rule-group" role="group" aria-label={label}>
    <div className="quant-group-toolbar"><select aria-label="条件组关系" value={value.logic} onChange={(e) => onChange({ ...value, logic: e.target.value })}><option value="all">全部满足 AND</option><option value="any">任一满足 OR</option></select><span>{value.children.length} 项条件</span></div>
    {value.children.map((node, index) => <div className={node.type === 'group' ? 'quant-nested-rule' : 'quant-condition'} key={index}
      role="group" aria-label={`${label} · 第 ${index + 1} 项`}>
      {node.type === 'group' ? <GroupEditor label={`${label} · 条件组 ${index + 1}`} value={node} onChange={(child) => replace(index, child)} depth={depth + 1} /> : <>
        <Operand label="左侧" value={node.left} onChange={(left) => replace(index, { ...node, left })} />
        <label className="quant-condition-group"><strong>比较关系</strong><select value={node.operator} onChange={(e) => replace(index, { ...node, operator: e.target.value })}>{Object.entries(operatorNames).map(([key, name]) => <option value={key} key={key}>{name}</option>)}</select></label>
        <Operand label="右侧" value={node.right} allowConstant onChange={(right) => replace(index, { ...node, right })} />
        <p className="quant-caption quant-condition-reading">{describeRule(node)}</p>
      </>}
      <button className="quant-remove-rule" type="button" aria-label={node.type === 'group' ? '移除条件组' : '移除条件'} disabled={value.children.length === 1} onClick={() => onChange({ ...value, children: value.children.filter((_, i) => i !== index) })}>
        <svg aria-hidden="true" width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round">
          <path d="M4 4l8 8M12 4l-8 8" />
        </svg>
      </button>
    </div>)}
    <div className="quant-rule-actions"><button className="btn ghost" type="button" disabled={value.children.length >= 12} onClick={() => onChange({ ...value, children: [...value.children, makeCondition()] })}>添加条件</button><button className="btn ghost" type="button" disabled={depth >= 2 || value.children.length >= 12} onClick={() => onChange({ ...value, children: [...value.children, makeGroup()] })}>添加条件组</button></div>
  </div>
}

export default function RuleBuilder({ value, onChange }) {
  const set = (key, next) => onChange({ ...value, [key]: next })
  return <div className="quant-rule-builder">
    <div className="quant-section-title"><h3>入场条件</h3><span>可组合指标、比较、交叉与嵌套条件组</span></div><GroupEditor label="入场条件" value={value.entry} onChange={(entry) => set('entry', entry)} />
    <div className="quant-section-title"><h3>离场条件</h3>{value.exit ? <button className="btn ghost" type="button" onClick={() => set('exit', null)}>仅用止盈止损 / 超时</button> : <button className="btn ghost" type="button" onClick={() => set('exit', { ...makeGroup(), children: [makeCondition('cross_down')] })}>定义指标离场</button>}</div>
    {value.exit && <GroupEditor label="离场条件" value={value.exit} onChange={(exit) => set('exit', exit)} />}
    <div className="quant-form-grid"><label className="quant-field"><span>条件评估时点</span><select value={value.sampling} onChange={(e) => set('sampling', e.target.value)}><option value="at_close">仅15:00收盘</option><option value="any_completed_60f">当天任一完成60F</option></select></label><label className="quant-field"><span>入场触发</span><select value={value.trigger} onChange={(e) => set('trigger', e.target.value)}><option value="edge">条件由假转真</option><option value="level">条件满足即可</option></select></label><label className="quant-field"><span>信号冷却 / 60F根（纯日K按日）</span><input type="number" value={value.cooldown_bars} min={0} max={250} step={1} required onChange={(e) => set('cooldown_bars', Number(e.target.value))} /></label></div>
    <p className="quant-rule-help">前 N 根高低点不含当前 K 线。RSI 使用 Wilder 平滑，MACD 固定为 12/26/9。价格指标按真实因子复权，筛选名义股价请选择“不复权收盘价”。只用已完成的 K 线，下一交易日执行。</p>
  </div>
}

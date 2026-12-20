# 量化前端

更新：2026-12-18。入口 `#quant`；以工作区当前实现为准，包含任务开始前已有的未提交改动。

## 一、系统设计

`web/src/Platform.jsx` 懒加载并保留 `web/src/quant/QuantDashboard.jsx`，提供
“创作策略”和“回测报告”两个标签；默认进入创作策略。
`web/src/quant/StrategyWorkspace.jsx` 从工作台接口读默认规则、版本和任务记录，
另读数据覆盖区间。页面可见且标签激活时每四秒串行刷新，隐藏时暂停并取消请求。
未保存编辑按账号存入本地浏览器草稿，不等同于保存服务端版本。

规则编辑由 `web/src/quant/RuleBuilder.jsx` 及 `web/src/quant/workspaceRules.js` 支持，
包含条件树、模板参数、执行与费用、区间及运行规模。自然语言生成规则、保存草稿、提交任务
分别经 `web/src/platformApi.js` 的 quantGenerate、quantSaveDraft、quantSubmit 发起写请求。
生成含未支持要求或待确认时不能直接提交；后台运行可在离开页面后继续。

回测报告按策略版本、股票池和运行记录读取详情，每页交易 30 条；个人任务结果与正式回测走不同读取接口。
`web/src/quant/EquityChart.jsx` 展示资金净值，另有收益、回撤、费用、逐笔/分批成交与持仓证据。
适用研究说明和偏差提示按结果诊断展示。策略与撮合权威口径见
`docs/agents/quant_backtesting.md` 与 `docs/agents/quant_release.md`，本文不重复策略参数。

## 二、需求优化

规则预览与冻结配置用于核对实际执行口径；已保存版本和历史任务可复制配置，并保留覆盖前草稿以供撤回。
恢复本地草稿、日期修改与生成确认有独立状态；接口失败显示提示，不应把旧结果解释成新请求成功。
报告保留 2026 年样本内研究及固定名单偏差提示，收益展示不构成已验证可实现收益。

## 三、问题

| 历史问题与处理记录 | 根因与现状 |
| --- | --- |
| B9 表格滚动区及表头语义缺失，分笔明细可能横向溢出 | 所有 quant-scroll 补 region/tabIndex 与名称，表格补名称和列头 scope；TradeDetails 仅增加复用 quant-scroll 的容器，保持表格视觉和成交逻辑 |
| 前端缺少独立模块文档 | 本批次补充页面、读取/写入边界与验收标记，不改规则或撮合 |
| 首屏与报告验收容易混淆 | 默认首屏是工作台；本次冒烟不切标签，不证明报告或图表完整正确 |
| 后台结果与本地草稿可能有不同时间口径 | 需按冻结规则、覆盖区间及任务状态核对；真实恢复/竞态未验证 |

## 四、处理方案

`web/scripts/smoke-pages.mjs` 导航 `#quant`，等待 `.quant-page` 中
`.quant-workspace .quant-definition`。只有标题或“正在打开”不算完成，错误提示不算成功。
不填表、不生成规则、不保存、不提交、不复制配置；浏览器写请求由脚本拦截。
后续报告、编辑与回测功能验收应采用独立授权夹具，不能借本次只读脚本触发后台任务。
运行说明见 `web/scripts/README.md`。

## 五、验证记录

2026-12-18：已只读核对工作台首屏、轮询、API 出口和报告读取分支。
真实后端首屏未验证；规则生成、保存/提交、后台撮合、草稿恢复、净值与成交核账未验证。
本批次执行的前端测试只是工作区回归，不等同于真实策略验收；模拟脚本边界证据保存在
`output/smoke/`，不将其标作真实后端结果。
本批次 web 下 `npm.cmd test` 111/111、`npm.cmd run lint` 无诊断、
`npm.cmd run build` 成功，均退出 0；未部署。

### 2026-12-18 B9 可访问性验证

真实 StrategyWorkspace、TrancheFills 以及 QuantDashboard 的历史报告和 v2.0 全池报告均隔离挂载；打开原 details 后检查全部表格及滚动区。TradeDetails 复用 quant-scroll 新增横滚容器；其它滚动区补 region/tabIndex 和名称，表头补 scope。原成交、分页、冻结配置及回测接口不变。

本次在 web 执行 `npm.cmd test`：140 passed、0 failed；`npm.cmd run lint` 无诊断；`npm.cmd run build` 成功。设置已有 `PLAYWRIGHT_MODULE` 后运行 `node scripts/pages-acceptance.mjs`（无 B9_BASELINE）退出 0，原有断言及 B9 严格断言通过；`node scripts/chat-acceptance.mjs`（CHAT_TEST_URL 指向同一本地 Vite）退出 0，共 32 条结果记录。完整证据在 `output/pages-verification/browser-results.json` 与 `output/chat-verification/browser-results.json`。

B9 共 17 场景、31 次表格实例和 30 次滚动区观测；Tab 顺序、边界退出、原 Esc 行为及 2px solid 焦点通过。日期输入原生分段焦点单列；12 个有实际横向溢出的区域通过方向键滚动。以修改前源码在相同夹具和 390/700/1055 宽度下对照，51 组表格计算样式比较覆盖对齐、斑马背景、sticky、限高、字号与内边距，差异 0，结果见 `output/b9-verification/visual-comparison.json`。

读屏软件与物理触屏：**未执行**。静态语义与隔离键盘测试不等同于读屏验收；未访问真实后端或数据库，未运行 smoke-pages，未提交、推送或部署。

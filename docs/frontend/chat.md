# 问答（Agent Chat）设计文档

> Alpha Finance Radar 平台 · 智能问答子系统
> 更新：2026-12-25（F29 结果表逐行跳转）

## 一、系统设计

### 1.1 交互链路（SSE 流式）

```
用户输入 ──> web/src/chat/AgentChat.jsx (send)
              │  POST /api/v1/agent/runs 创建 runId
              │  GET /api/v1/agent/runs/{runId}/events 订阅 SSE（session_id 全程携带）
              ▼
          api/agent_api.py → harness/loop.py run_agent_stream
              │
              ├─ ① 快车道: 高置信简单 query/compare → LLM 直生成 SQL(规则兜底) → 图表+简报
              ├─ ② 域子Agent: L1 规则路由五域(财务/研报/产业链/风控/实体), 域内 2~4 工具
              │     + escalate_to_full_agent 升级伪工具
              └─ ③ 全工具循环: 30 只读工具 LLM 自主决策 (快车道/子Agent 未命中或升级续跑)
```

页面通过 `web/src/platformApi.js` 的 `agentStartRun` / `agentRunEvents` / `agentCancelRun`
创建、订阅和停止运行；已有 runId 可在刷新后重放。`POST /api/v1/agent/stream` 保留兼容入口。
旧链路 `POST /api/v1/query/stream` 与编排层 services/ 已于 2026-09-14 移除，对话统一走 harness 单引擎。

### 1.2 SSE 事件协议

| event | data | 说明 |
|-------|------|------|
| `stage` | `{stage, message}` | 阶段进展（意图识别/工具调用/升级接管…），UI 显示进度气泡 |
| `tool_call` | `{tool, args, ok, elapsed_ms, rows}` | 工具结果元信息（Agent 循环新增） |
| `data`  | `{intent, tool, data, columns, sql, rows}` | 结构化查询结果（表格一次性下发） |
| `delta` | `{text, replace?}` | 回答文本，随模型生成实时下发；`replace:true` 时以本块替换已有文本 |
| `run_finished` | `{status}` | 运行终态；前端仅把 `status=completed` 且无错误、无停止、无断线标记视为成功终态；只有队列也未暂停时才自动续发 |
| `done`  | `{}` | 流结束标记，本身不代表成功 |
| `error` | `{message}` | 失败 |

### 1.3 关键组件

| 文件 | 职责 |
|------|------|
| `web/src/chat/AgentChat.jsx` | 对话 UI：消息流、类型徽章、阶段气泡、结果呈现路由（图表/表格）、示例问题 |
| `web/src/chat/ResultChart.jsx` | 结果可视化：`buildChartSpec` 形态识别 + 折线图(lightweight-charts)/柱状图(SVG)；共享展示工具（COL_LABELS/parseNum/compactNum/fmtDateCol） |
| `web/src/platformApi.js` | `agentStartRun` / `agentRunEvents` / `agentCancelRun` 对接持久运行；SSE 经共用 HTTP 客户端解析；旧 `agentStream()` 保留兼容 |
| `api/agent_api.py` | 创建运行、订阅事件、取消及兼容流式入口（决策轮流式；回答文本约 80 毫秒合并为一帧下发） |
| `harness/loop.py` | Agent 主循环：快车道 → 域子Agent → 全工具循环 + 沙盒（详见 docs/agents/agent_loop.md） |
| `harness/intent.py` | 分层意图识别（核心词规则 + LLM 兜底；快车道/子Agent 路由复用其 L1） |

### 1.4 轻量 Markdown 渲染

回复气泡内用自研 `Markdownish` 组件渲染：`#`/`##`/`###` 标题、`**加粗**`、`-` 列表、段落——不引外部库，覆盖 LLM 输出的主流格式。流式输出期间气泡末尾带闪烁光标（`.chat-bubble.streaming`）。

回答结束后，按单条回答收集 `研报 #7`、`报告编号 7`、`report_id=7`、`#7` 等明确编号，忽略普通数字和代码。去重后每批最多 100 个，通过已鉴权的 `GET /api/reports/verify?ids=7&ids=8` 核实。只读接口按编号返回存在性，命中时附标题、机构、发布日期、来源、类型、原件是否在本机和解析页数，不返回文件路径。未命中、响应遗漏或请求失败时以「待核实」纯文本提示按编号检索，模型附加的同名外链不能绕过校验。

链接显示机构、日期、原件状态、引用页码和编号。机构为空时保留标题并显示「机构未标注」。页数来自 `report_parse.page_count`，总页数不能代替引用页。仅在回答标明页码且落在已知页数内时请求 `GET /api/reports/{id}?citation_page=N`。仓储先按原有附件可见性规则检查，再从译文替换和截断前的原文按 `[[PDF_PAGE:N]]` 精确取该页，最多 8000 字。对单一明确出处后的引用块，只有在返回的页文或正文节选中逐字命中才单独展示摘录。无定位依据时仍可查看详情，提示「未定位到摘录」。关闭弹窗后焦点回到原链接。编号存在只证明有该条记录，观点和引文仍需读者核对。

### 1.5 结果可视化与表格呈现（2026-09-02 四次迭代：同花顺式柱状图）

当前查询结果按**数据 → 解读 → 终态图表**呈现，表格完整且常驻展开；
`resultView()`（`web/src/chat/AgentChat.jsx`）+ `buildChartSpec()`（`web/src/chat/resultData.js`）
判定是否能在终态追加图表。下表是图表投影规则，不能据此裁剪前面的完整数据表。

**图表形态识别（buildChartSpec）**

| 形态 | 条件 | 渲染 |
|------|------|------|
| 分期柱状图 | 报告期列(end_date/ann_date) ≥2 个不同值 + 1~4 个数值列 + 单实体 | 同花顺式 SVG 柱状图：**每个报告期独立一根柱，不连线**（Q1/H1/Q3/年报是累计口径，互相不可比，折线连线有误导性）；X 轴标签 短年份+期别（24Q1/24H1/24年报），全年报时为 14年…25年；Y 轴 0 基线+紧凑刻度(亿/万)；正值用系列色、负值绿色；柱子带原生 tooltip（期别+指标+精确值）；多指标分组柱 |
| 年度聚合 | 报告期 >20 期（季度数据跨 >5 年）时自动只取年报行（≥5 根才聚合） | 12 年数据 → 12 根年度柱，避免 40+ 根拥挤柱 |
| 折线图 | 日线序列(trade_date) + 1~4 数值列（连续交易日连线有意义） | lightweight-charts v5，十字线取值，Y 轴紧凑数值 |
| 横向条形图 | 多实体（对比/行业排名）：名称列 + 恰好 1 个数值列，2~30 行 | 自绘 SVG，A股红涨绿跌（正值 #f43f5e / 负值 #10b981），零轴支持负值，>12 行截断注明 |
| 表格兜底 | 不可图示（如行情宽表 >4 个指标列、非数值列） | 完整数据表常驻，限高 320px、吸顶表头；不追加图表 |

**数据范围**：`sql_builder.build_single_query` LIMIT 48（约 12 年季度），前端按需聚合为年度柱——图表默认呈现 10 年+ 历史（此前 LIMIT 12 仅 3 年）。

**通用展示规则**

- 完整数据表保留接口返回的行列（含 `ts_code`）；图表投影可省略代码、将单值列提取为标题，不影响完整表格或复制
- 表头 `COL_LABELS` 映射中文（40+ 项）；报告期 `2023-12-31` → `2023 年报`
- 数值千分位；PG NUMERIC 到前端是**纯数字字符串**（Decimal→json default=str），需按字符串数值解析（`parseNum`）
- 图表图例显示指标名 + 最新值（紧凑格式 `compactNum`：1688.4亿）+ 最新报告期

**结果表的标的跳转（F29）**

- 表格含多个标的，或同时存在有标的和无标的的行时，最后一列「操作」提供行内「行情」「研报」。标的只取本行 `ts_code` 和 `stock_name` / `name`。去重优先使用代码，缺代码时使用名称。空标的行的操作格留空，全表无标的时省略操作列和底部链接。
- 每行都是同一标的时，完整数据表继续使用底部链接。图表切换为表格后，按投影实际显示的行判定模式。条形图按数值降序排列，表格投影携带原始记录，跳转使用选中行的原始代码。有代码且表格无代码列时，在按钮上方显示代码。复制仍使用原有数据列。
- 行情按代码打开。研报通常用本行名称搜索，原始表里同名异代码时同时传本行证券代码，仅有代码时按代码搜索。研报页去掉交接代码的首尾空格并转大写，列表请求、证券代码输入框和生效条件同步更新。
- 当前账号未开放行情跳转时，有代码的行提供「复制代码」，每个显示复制入口的结果块提示一次权限限制。按钮的可访问名称包含本行已有的名称和代码。窄屏下行内按钮最小高度为 44px。

**关键实现坑**：流式解读期间父组件每次 delta 都重渲消息，`buildChartSpec` 每次返回新对象——lightweight-charts 实例以 `JSON.stringify(spec)` 内容为 effect 依赖，避免被反复销毁重建。

### 1.6 结果解读 Prompt 策略（v2, 2026-09-02）

`skills/fin_query/prompts.py RESULT_INTERPRET_PROMPT` v2——数值已由前端图表呈现，解读不复述数据：

| 原则 | 说明 |
|------|------|
| 禁止数据概览 | 不罗列"最新值为X/各期分别为X"流水账，用户看图即可知数值 |
| 趋势与拐点 | 加速/放缓/突变/背离，给量级感觉（"增速腰斩"）而非精确复述 |
| 深层原因挖掘 | 结合行业、商业模式、量价、周期位置、政策，推测驱动因素 |
| 行业坐标 | 龙头/均值/落后，与可比公司对比 |
| 后续观察点 | 值得跟踪的指标/事件 1-2 条 |
| 格式 | 开头一句话直接回答；3-5 个要点，每点加粗结论+展开；不做投资建议 |

### 1.7 回答类型图标徽章（2026-09-02 二次迭代）

后端 SSE 一直在 `data` 事件携带 `intent`，前端此前未消费——现已接入，每条 AI 回答顶部显示类型徽章（`INTENT_META`）：

| intent | 徽章 | 配色 |
|--------|------|------|
| query | 财务数据 | 品牌蓝 |
| compare | 对比分析 | 金色 |
| report | 研报解读 | 紫色（与研报标签色一致） |

- 意图在**首个 stage 事件**（"意图识别: X"）即解析出，徽章随进度提示即时显示，无需等结果。
- 新对话直接显示输入框，下方按行列出财务、产业链、研报和对比四个示例。点选即发送，输入框里已有的草稿可继续编辑。窄屏省略分类文字，保留完整问题。桌面工具栏在有消息后显示当前对话标题。

### 1.8 滚动体系（2026-09-02 优化）

- 全局自定义滚动条（`::-webkit-scrollbar` + `scrollbar-width: thin`）：深棕细圆角，hover 提亮，全站（研报/区间看板）统一。
- 消息流 `.chat-window` 是唯一纵向滚动容器（`overscroll-behavior: contain`，滚动不穿透主框架）。
- 消息区距底部 16px 以内时，随回复、图表和输入区高度变化跟随最新内容。上翻后，输入框上方出现「回到最新」按钮。生成结束时保留阅读焦点。
- 在对话页内切换会话后，返回时恢复上次阅读位置。刷新页面后从最新消息开始。

### 1.9 呈现顺序与终态（2026-12-18）

`web/src/chat/AgentChat.jsx` 的 ChatMessage 固定顺序为：意图槽 26px →
ResearchProgress 30px → 数据区（variant=data）→ 解读区 → 终态图表区（variant=chart）→
错误/提示 → 完成动作。先保留完整数据，令流式解读向下增长；图表延后挂载，减少异步绘图和多表切换推动已在阅读的数据。
表格不折叠、不因图表出现而移动父节点，追加数据时保留既有表格节点、内部滚动与焦点。

`web/src/chat/runState.js` 的 presentationState 独立于追问队列是否成功：pending 消息默认为 live，
历史非 pending 消息默认为 settled；run_finished（不限 completed）或 subscription_finalized 将呈现设为 settled。
普通后续帧保留已有状态；只有 rebuildMessage 重建待重放消息时回到 live。
单独 done 不等同于成功，也不直接代表呈现终态；订阅清理时可通过 subscription_finalized 收束。
只有 settled 才挂载图表，这不表示运行成功或允许队列续发，后者仍由 canContinue 的成功/错误/停止条件决定。

`web/src/chat/resultPresentation.js` 的 numericColumn 根据列语义及所有非空值判断数值列，
排除日期、代码、名称和标识列。数值右对齐并使用等宽数字；数据表最大高 320px、内部双向滚动、
sticky 表头、可聚焦命名区域与可见焦点边框。图表区使用固定 320px 框架，摘要和图表/表格切换单独放置；
图表切换不折叠前面的完整表格。样式见 `web/src/chat/chat.css`。

### 1.10 晚到数据锚定与表格阅读（B4/B5，2026-12-18）

订阅批处理通过 `runState.applyToRunMessage(messages, runId, fn)` 反向寻找最后一条同 runId 消息；
已知 runId 找不到就原样返回且不调用更新函数，只有 runId 未知才回退最后一条。
follow、取消失败提示、已有 runId 的 stop 均沿这条路径。run_finished 只收束呈现，
继续消费响应体直到 EOF 或 abort，再 flush、完成订阅和处理队列。终态后的 data/delta/stage/tool_call/error
仍属于原回答，保持 settled；晚到 error 阻止自动续发，既有表对象与图表节点继续复用。

晚到表的锚定按本次更新消息定位，覆盖它并非最后一条的情况。更新前需同时满足：当前可见会话与可见页面、
已存在解读区、此前有非空 delta（firstTextAt 非空或 text 非空）、实际可见表数量增加、插入点在视口底部之上。
提交前记录该解读区的视口 top，在现有消息 layout effect 中先计算 top 差、瞬时 `scrollTop += 差值`，
然后退出本轮粘底；stickRef/atBottom 置 false，显示「↓ 回到最新」。无定时器、动画或新增占位元素。
程序滚动偏移标记防止距底 ≤16px 的 scroll 事件立即恢复粘底；真实滚动后沿用原判定，切换会话和回到最新清标记。
首字前 data、无解读区、插入点在视口下方、后台会话、隐藏页面、重复 seq、未知事件与空表均不补偿。
消息滚动区关闭浏览器原生 overflow-anchor 与 smooth，表内也关闭原生锚定，避免长文本换行改变表内偏移。

数据块在表后显示完整行列与接口截断事实；图表块在固定框后、摘要前显示投影行数、排序依据，
年度投影记录去重后的原始有效报告期数，bar 记录省略项合计。line/period spec 新增 dateCol，
chartTable/chartSummary/口径优先使用它，缺省才回退旧日期列选择。resultData 的其余形态逻辑不变。

长文本仅针对 numericColumn=false 且有格式化后超过 24 个 Unicode 字符的列（Array.from 计数）。
同一个 span 在收起/展开间切样式：桌面上限 320/420px，≤700px 为 220/260px，收起单行省略，展开允许换行。
单元格原生 title 保存全文；不增加自定义提示层或单元格 tabIndex，不承诺键盘聚焦显示原生 title。
每块仅一个「展开长文本/收起长文本」按钮，aria-expanded、Tab/Enter/Space、沿用 2px 焦点轮廓，窄屏最小 44px。
数据块按钮在口径同一行，图表块仅表格视图显示，位于复制之后。切换长文本保留表格/span 身份，
不主动写表内 scrollTop/scrollLeft；超出范围时由浏览器夹取。复制 TSV 始终包含可见列的完整格式化原值。

B8 沿用结果表「复制」按钮和原始数字判定。正文表格使用「复制表格」，按行内格式渲染后的文本判断百分比、金额和千分位，空列左对齐。两类表均由原可聚焦区域在 320px 内滚动。复制与固定表头的验证见[共享表格说明](framework_theme.md#b8-六张数据表2026-12-20)。

### 1.11 本轮目录

- 会话历史标题沿用首问。需要在长会话里核对某一轮时，可点「新对话」旁的「本轮目录」。至少有两条用户消息时入口可用。每条用户消息开始一轮，后续助手消息归入这一轮。目录从当前消息推导，会随生成更新，无需迁移历史记录。
- 按原顺序显示序号与问题前 20 个字符，超出补省略号。空问题显示「第 N 轮」。当前阅读位置对应的轮次高亮。筛选匹配完整问题或回答文本，忽略大小写。无结果时显示「没有匹配的轮次」，清空筛选恢复全部轮次。
- 打开目录后焦点进入筛选框，按 Esc 关闭并返回入口。选中一轮即定位并聚焦该轮问题，暂停跟随底部。「回到原位置」恢复本次跳转前的滚动位置。「回到最新」跳到末尾并继续跟随。切换或新建会话时清除目录筛选与返回记录。
- 验证使用 `npm.cmd --prefix web test`，并在本地 Edge 的 1440 和 390 像素宽度用三家公司、至少六轮且含多张表的夹具核对两步跳转、返回误差、筛选、键盘焦点、触控高度和流式滚动。运行 `node output/tmp/f28-dev.mjs` 启动隔离前端，设置 `PLAYWRIGHT_MODULE` 指向本机已有的 Playwright，再运行 `node output/tmp/f28-acceptance.mjs`。结果写入 `output/tmp/f28-results.json`。

## 二、需求优化

### 2.1 对话工作台（2026-11-12）

- 新增会话列表、新建/切换/删除会话、独立草稿；按登录账号隔离 localStorage，最多 20 个会话、每会话 100 条消息。新建对话会在达到上限时提示，接近消息上限时在输入区提示。侧栏撤销保留最后一次删除，最长 12 秒，刷新后失效。
- 多行自适应输入，Enter 发送、Shift+Enter 换行；组合输入期间 Enter 不发送。生成时可写下一条草稿。
- 停止按钮与 Esc 中断请求消费；错误单独展示并可重试，不覆盖已有回答；断流保留部分文本。
- 研究过程等待首字时默认展开，首字到达后自动收起（2026-12-17）；正文保持图表/表格，支持复制回答、围栏代码、行内代码及安全 HTTP(S) 链接。
- 桌面「研究对话」列表宽 336px，会话标题最多显示两行。窗口宽度在 1200px 及以下时，工具栏按钮可打开历史列表浮层，宽度取 288px 和对话区可用宽度中的较小值。切换会话后浮层收起。
- `platformApi.agentStreamRaw` 返回 `{promise, signal, abort}`，页面用 signal 区分主动停止与响应提前结束。旧 `agentStream` Promise 接口保留。
- `sse.js` 处理 LF/CRLF/CR、多行 data、跨字节 UTF-8 与无终止空行尾帧。
- Agent 请求以 Pydantic 校验非空文本、16000 字符上限、session_id 长度与格式；服务端通过 user_id 对 session_id 加命名空间。
- 标签页关闭前补存本地快照；重新进入时，有 pending/runId 的运行可恢复订阅。可见历史和运行事件重放不等于模型上下文永久有效，服务端上下文规则见 `docs/agents/agent_loop.md`。
- 停止不等于强杀同步后台调用；决策轮已支持真流式，研报聚合等环节仍可能等待较久，见后续规划。

### 2.2 意图路由规则（现行）

| 意图 | 触发词示例 | 链路 |
|------|-----------|------|
| query | 营收/净利润/毛利率/查询… | Text-to-SQL |
| compare | 对比/谁更高/两个以上股票实体 | Text-to-SQL（对比 SQL） |
| report | 研报/解读/观点/评级/目标价/盈利预测/黄金/原油/贵金属/大宗商品 | ReportSkill |
| detect / verify | 财务风险/研报校验 | 占位（M3/M4 后续） |

### 2.3 等待进度与追问队列（2026-12-20）

沿用运行 API、frameBatcher、splitStable、Markdownish、工具业务名及按会话持久化。
计时只在进度组件内每秒更新，workspace 仅记录发送、首字和停止时间，避免逐秒写历史。

| 组件或模块（仓库相对路径） | 职责 |
| --- | --- |
| `web/src/chat/ResearchProgress.jsx` | 等待计时、15 秒说明、默认展开与首字收起；步骤在独立滚动浮层展示，Esc 优先关闭浮层 |
| `web/src/chat/runEvents.js` | 应用 SSE 事件并记录首字时间；工具结果匹配对应步骤，保留失败状态 |
| `web/src/chat/runState.js` | 按会话顺序排队、逐条取消、暂停、停止后合并所有草稿；可信终态判断、步骤计数与耗时格式 |
| `web/src/chat/useChatWorkspace.js` | 按会话同步发布更新，避免终态竞争重复消费；pagehide 补存最新快照 |
| `web/src/chat/toolLabels.js` | 工具业务名、结果摘要与失败标识 |
| `web/src/chat/resultTable.js` | 表格字段裁剪、格式化与摘要 |
| `web/src/chat/QuestionPreview.jsx` | 核对来源、编辑问题、选择会话和发送方式、处理已有队列 |
| `web/src/chat/AgentChat.jsx` | 发送与订阅、启动期停止意图、追问队列、完成动作及按会话后台续发 |
| `web/src/chat/chat.css` | 桌面 30px / 窄屏 44px 进度容器、200/260px 步骤浮层、意图徽章预留空间和队列样式；沿用 reduced-motion |
| `web/src/chat/runState.test.js` | 来源身份、队列、终态、草稿与计时纯逻辑测试 |

- 从研报、行业挖掘和行情进入对话时，`sessionStorage` 的 `chat:pending` 按顺序暂存来源、问题、默认方式与目标。首次挂载和已打开的页面均先预览。旧字符串同样需要确认。地址栏只有页面名。
- 默认把问题放到当前会话的草稿末尾。选「回答完成后发送（排队）」并确认，空闲会话立即发送，生成中的会话按顺序等待。选新建时先创建，未建成就保留预览。取消或 Esc 不切换会话，来源按钮仍在时返回并聚焦。
- 输入框上方列出各会话待发问题，可单独取消。已有队列时再次发送须选择保留原有、替换全部或追加到队尾。历史仍用 v1 的 `queued.text` 和 `queued.paused`，多条时才有 `queued.rest`。暂停后手动发送队首可恢复后续排队。
- 仅明确成功终态且队列未暂停时消费一次；error、断线、409 保留问题并暂停，重复终态不重复续发。
- 停止时把排队问题退回输入框，与已有不同草稿以空行合并并提示；启动 POST 未返回 runId 时先记录停止意图，拿到 runId 后立即取消。已有 runId 的刷新恢复也重放停止意图。
- 已完成回答提供「复制回答」「重新生成」「编辑追问」；编辑只回填并聚焦，重新生成保留原历史和草稿。后台会话续发写回原会话，不影响当前会话的草稿、焦点与滚动。

### 2.4 数据与解读阅读稳定性（2026-12-18）

由原先图表优先改为数据先到先展示、解读持续向下追加、图表终态后补充。
本次 B1/B2/B3 仅补录已经存在的实现，不修改源码或既有隔离验收断言。
跨页只读基线另由 `web/scripts/smoke-pages.mjs` 提供，不能替代发送问题后的渲染验收。

### 2.5 B4/B5 本批范围（2026-12-18）

补偿晚到数据对正在阅读的解读区造成的可见位移，同时明确完整数据与图表投影的不同口径。
沿用 ResultBlock/DataTable/ChatResults、memo 比较器、frameBatcher、复制与跨页入口；新增说明和长文本开关，
不改变等待、排队、停止、Esc、完成动作及数据→解读→图表顺序。样式全部限定对话页作用域，供后续 B8 统一表格时抽取。

## 三、历史问题与处理记录

2026-12-18 补录：原图表优先和多表折叠会使数据区随流式文本/绘图状态变化；
已有实现通过固定数据区、独立 presentationState 和终态追加图表处理。B4 进一步对晚到 data 的可见插入做解读区锚定；
不以“表格零跳动”推断整条消息零位移。历史值见 5.6，本批结果见 5.7。

| 问题 | 根因 | 处理方案 | 状态 |
|------|------|---------|------|
| F29 多公司表只为首个标的提供跳转 | 快捷入口从全表取首条记录，条形图表格投影只保留标签和数值，研报接收端清空证券代码 | 逐行解析标的，条形图投影保留原始行引用，同名异代码时将本行代码送入研报筛选。研报页初始化重跑时沿用最新查询，避免筛选栏与请求不一致 | 见文末 F29 验证 |
| F04 回答中的报告编号无法查证 | 通用渲染器只识别外链，未绑定目录身份 | 回答结束后批量核实编号，仅命中项可打开详情，按原文页标记或逐字引文定位 | 见文末 F04 验证 |
| 后台挂载后输入框可能为零高，取消追问后焦点偶尔丢失 | 隐藏页测量得到 0，固定等两帧也不能保证来源页已显示 | 无法测量时保留原生行高，记录真实按钮并在来源页恢复显示后聚焦 | 见本页追问验证 |
| F06 / R02 跨页问题直接进入旧会话，无法区分同名报告 | 交接只传标题，接收即发送 | 保留结构化来源，编辑和选定会话后再确认，研报编号随文本发送 | 见本页追问验证 |
| F07 / R01 连续追问覆盖、提示与实际不符 | 每会话只有一个待发位置，行业页误称写入草稿 | 显式选草稿或排队，逐条消费，覆盖须确认，异常暂停，停止恢复全部 | 见本页追问验证 |
| B11 401 后草稿落入 anonymous 或交接丢失 | 清认证后动态求账户键、未区分存储读写删失败 | 固定账户键，按保存结果提示恢复范围；交接失败保留当前页、显示 alert，失败 pending 不自动发送 | recovery 隔离验收通过；不缓存跨 401 的已生成回答 |
| B9 表格及图表滚动区语义不完整 | Markdown 表格缺名称、scope 与键盘入口，结果表本身未关联标题，图表框无法聚焦 | 复用标题为结果表及图表框命名；Markdown 滚动区补 region、tabIndex，表头补 scope | 隔离源码挂载验证；读屏软件与物理触屏未执行 |
| 晚到表向下推移正在阅读的解读 | 数据区固定在解读之前，但此前只处理粘底，未测量插入造成的视口位移 | 更新前定位原 run 的解读区，提交后在同一 layout effect 补偿；原生锚定关闭、程序滚动保护 | B4 隔离验收见 5.7 |
| 旧 run 后续帧可能写入较新回答 | 订阅批处理只更新最后一条 | 反向匹配 runId，缺失时不触碰其它消息；EOF/abort 后再收尾队列 | B4 隔离验收见 5.7 |
| 图表表格的日期标签与绘图依据可能不同 | chartDateCol 随输入列顺序选择，buildChartSpec 固定 end_date→ann_date→trade_date | spec.dateCol 单一传递给图表表格、摘要与口径，旧 spec 兼容回退 | B5 单测见 5.7 |
| 长文本撑宽表格且投影口径不明确 | 单元格不限制宽度，数据与图表没有事实说明 | 稳定 span 省略/展开、title 全文、完整 TSV；分别展示数据与投影口径 | B5 隔离验收见 5.7 |
| 长文本展开使表内 scrollTop 从 150px 变成 319px | 浏览器原生表内锚定随行高变化调整偏移 | 仅对话页 .chat-table 关闭 overflow-anchor，应用不写入表内滚动值 | B5 隔离验收见 5.7 |
| 等待首字时进展不可感知 | 研究步骤默认折叠，摘要未揭示等待过程 | 默认展开业务步骤、显示已结束/已知步骤与计时，15 秒后显示多数据源等待说明 | 2026-12-17 已验收 |
| 生成中发送追问静默丢弃 | send 在运行中直接 return | 每会话单条队列，支持覆盖、取消、暂停后手动发送；成功后恰好续发一次 | 2026-12-17 已验收 |
| 启动期停止无效 | 启动请求尚未返回 runId，无法调用取消接口 | 记录停止意图，拿到 runId 后立即取消；已有 runId 的刷新恢复重放停止意图 | 2026-12-17 mock 已验收 |
| done 或断线可能被误判为成功而提前续发 | 把流结束等同于运行成功 | 仅信任 run_finished.status=completed，并排除错误、停止、断线和队列暂停；重复终态幂等 | 2026-12-17 mock 已验收 |
| 意图徽章与步骤展开导致正文上方高度变化 | 徽章异步插入、步骤占用普通文档流 | 意图徽章预留高度、固定进度行、步骤绝对定位浮层 | 2026-12-17 真实后端与 mock 已验收 |
| 误删会话后无法找回草稿 | 历史行直接删除本标签页记录 | 未发送草稿先确认，允许撤销最近一次删除，恢复时保留新编辑内容 | 2026-12-10 修复 |
| 点击示例或重试后丢失草稿，读长回答时结束生成会跳回输入框 | 所有发送入口都清空输入，流结束后强制聚焦输入框 | 仅提交输入框时清空草稿，结束生成保留当前焦点 | 2026-11-20 已修复 |
| 折线图把 Q1/H1/Q3/年报放到同一坐标轴上连线，口径误导 | 财报各期是**累计口径**（Q1=Q1累计、H1=上半年累计），连线暗示连续可比 | 报告期序列改为同花顺式**分期柱状图**（每期独立柱不连线）；日线(trade_date)保留折线 | ✅ 2026-09-02 |
| 图表只有约 3 年数据 | `build_single_query` LIMIT 12（12 个季度） | LIMIT 48（12 年）+ 前端长序列(>20 期)自动聚合为年度柱，默认呈现 12 年年报 | ✅ 2026-09-02 |
| 解读文本在罗列数据概览，与图表重复、缺乏增量 | 旧 prompt 要求"总结关键数据" | RESULT_INTERPRET_PROMPT v2：禁止数据概览，聚焦趋势拐点/行业坐标/深层原因/观察点（见 1.6） | ✅ 2026-09-02 |
| 时间序列结果仍以「报告期/营业收入」表格呈现，信息密度低 | 前两轮仅做列裁剪，未改变表格形态 | 结果图表化：时间序列→折线图（营收 12 期趋势一目了然），对比/排名→柱状图；表格仅在不可图示时兜底 | ✅ 2026-09-02 |
| 需要数据可视化能力（折线图/柱状图） | 无结果图表组件 | 新增 `ResultChart.jsx`：折线复用 lightweight-charts v5（与区间看板同栈），柱状为自绘 SVG（红涨绿跌、零轴负值支持、>12 行截断） | ✅ 2026-09-02 |
| 图表实例在流式解读期间被反复重建（潜在闪烁/性能） | 每个 delta 触发父组件重渲，spec 对象每次新建，effect 依赖失效 | LineChart 以 `JSON.stringify(spec)` 内容为依赖键 | ✅ 2026-09-02 |
| 对比结果出现「股票/报告期/数值」表格，与解读文本完全重复 | 规则引擎 `build_compare_query` 固定输出 `s.name, i.end_date, {field} AS value` 三列，前端原样渲染 | 现以柱状图呈现（茅台 vs 五粮液直接可视对比），图表不可用时回退表格 | ✅ 2026-09-02 |
| 表头出现「报告期」整列重复同一日期 | 单股/行业查询各行为同一报告期时 `end_date` 逐行重复 | 单值 报告期/公告日/股票名 列折叠进表格标题（「贵州茅台 · 2026 中报」）；多值时保留（时间序列行标识） | ✅ 2026-09-02 |
| 回答无类型指示，用户分不清走的是数据查询还是研报解读 | SSE `data` 事件的 `intent` 字段前端一直未消费 | 接入意图图标徽章（📊/⚖️/📄），首个 stage「意图识别」即解析提前显示 | ✅ 2026-09-02 |
| 表格出现 `ts_code`/`stock_name` 两栏冗余身份列 | `sql_builder.build_single_query` 固定 SELECT `i.ts_code, s.name`，前端原样渲染 columns | 双端处理：SQL 模板去掉 ts_code（skill.py `_rule_based_sql` 同步）；前端 `tableMeta()` 隐藏 ts_code、单值名称列折叠为标签 | ✅ 2026-09-02 |
| 金额显示 `90703260964.4800` 原始串 | PG NUMERIC → pandas Decimal → `json.dumps(default=str)` 到前端是字符串，绕过 `typeof==='number'` 格式化 | `fmtCell` 用正则识别纯数字字符串转 Number 再千分位格式化 | ✅ 2026-09-02 |
| 流式输出时页面被强制拽到底部，无法上翻看历史 | 旧实现每个 delta 触发 `endRef.scrollIntoView` | 改为 `stickRef` 粘底跟随 + 「回到底部」悬浮按钮 | ✅ 2026-09-02 |
| 长表格把对话页撑得极长 | 表格无高度限制 | `.chat-table` 限高 320px 内滚 + sticky 表头 | ✅ 2026-09-02 |
| 「看看黄金的观点」被路由到 query（返回 A 股黄金板块行情） | `黄金` 命中 A 股股票词典优先于 report 意图 | `agent/intent.py` CORE_KEYWORDS.report 增加 观点/黄金/原油/贵金属/大宗商品 | ✅ 已修复 |
| 长回答需等 15-20s 才一次性出现 | 无流式实现 | 本轮整体实现 SSE（见 1.1），stage 提示进度、delta 打字机输出 | ✅ 本轮 |
| SSE 经公网域名（Cloudflare Tunnel）是否正常 | — | 实测 71 个事件完整下发（3 stage + 1 data + 66 delta + 1 done），cloudflared 原生支持 SSE | ✅ 已验证 |
| 前端逐字节读流导致中文乱码（验证期） | 测试脚本按单字节读把 UTF-8 多字节字符拆坏 | 属测试脚本问题；正式实现用 TextDecoder stream 模式，无此问题 | ✅ 非缺陷 |
| Agent 回答要等整段生成完才出现，之后按 80 字模拟打字机 | 决策轮是非流式模型调用 | 2026-11-26 决策轮改真流式，文本边生成边下发；`delta` 带 `replace:true` 时前端替换已有文本。真实模型 3,072 字回答首个文本由 45.09s 提前到 33.94s（后端直调实测，见 docs/agents/agent_loop.md） | ✅ 2026-11-26 |

### 长回答排版与 Markdown 标记（2026-12-25）

| 问题 | 根因 | 处理 |
| --- | --- | --- |
| 编号前多出圆点，分隔线与引用显示原始标记 | 编号与项目符号共用圆点伪元素，逐行渲染缺少分隔线和引用规则 | 解析为语义列表、分隔线和可嵌套的引用块。每个列表项用可选中的文本显示一个标记。 |
| 桌面长段落行宽过大，小标题比正文小 | 正文与宽栏共用气泡宽度，标题沿用较小字号 | 文字块最大宽度为 `46rem`，16px 正文的桌面阅读目标为每满行 42 至 52 个汉字。h3 为 18px，h4 为 16px，均使用 600 字重。独立代码块、正文表格及结果区使用原有宽栏，表格在窄屏内横向滚动。 |

连续编号行渲染为有序列表，保留源文本中的 `1.`、`2、` 或 `3)`，跨流式片段时也沿用原编号。连续的 `-`、`•` 或 `*` 项统一显示 `·`。三个以上同种分隔字符（`-`、`*`、`_`）渲染为水平线，`>` 和 `>>` 分别开启引用和内层引用。仅收到标记的行等待正文。原文空行保留 8px 间隔，已核实出处和待核实提示沿用 1.4 的核验流程。

在仓库根目录运行 `npm.cmd --prefix web test` 和 `npm.cmd --prefix web run build`。本次隔离验收先运行 `node output/tmp/f26-f27-server.mjs` 启动本地前端，再设置 `PLAYWRIGHT_MODULE` 指向已有的 Playwright，运行 `node output/tmp/f26-f27-browser.mjs`。脚本用本机 Edge 和模拟请求，在 1920、390、360px 下检查行宽、标题字号、表格滚动、选区编号、流式片段与历史重载，记录写入 `output/tmp/f26-f27-results.json`。临时脚本和记录保存在本地 Git 忽略目录。

## 四、处理方案与后续规划

### 4.1 验收归档与重放

对话模块文档统一保存在 `docs/frontend/chat.md`；可重放脚本为 `web/scripts/chat-acceptance.mjs`。
机器结果与截图写入已被 `.gitignore` 忽略的 `output/chat-verification/`，不再存放于源码目录。
归位批次仅补文档；B4/B5 扩充同一隔离脚本，保留进入任务时已有的未提交工作，不增加依赖。

从仓库根目录启动本地前端：

```powershell
cd web
npm.cmd run dev -- --host 127.0.0.1
```

另一个终端从仓库根目录执行：

```powershell
cd web
# 指向本机已有的 playwright 包目录；未设置时按包名解析，不新增依赖。
$env:PLAYWRIGHT_MODULE = '<已有 playwright 包的绝对路径>'
# 可选；默认为本地 Vite 地址。
$env:CHAT_TEST_URL = 'http://127.0.0.1:5173'
node scripts/chat-acceptance.mjs
```

脚本基于 web 工作目录，将三份产物写入 `../output/chat-verification/`，写入前自动创建目录。
独立无头 Edge 上下文先以 1055×842 验收，再以 390×844 检查窄屏。
所有 `/api` 由浏览器内 fetch mock，另设网络拦截兜底，未覆盖请求一律失败（fail closed）；
实际 SSE 解析、帧批处理、组件和 workspace 使用现有实现，不接真实后端、不使用用户浏览器凭据。
断言失败时 Node 非零退出并打印错误；成功退出 0，写出 `output/chat-verification/browser-results.json`、
`output/chat-verification/verification-waiting.png`、`output/chat-verification/verification-mobile.png`。

### 4.2 后续规划

- 研报链路的 delta 也改为逐 token 流（当前 ReportSkill 内部聚合多篇研报后一次性产出）
- WebSocket 通道规划已取消：其骨架于 2026-09-14 随旧工作流引擎移除，流式统一走 SSE。
- 历史问题表保留旧链路（/query/stream 时代）记录，并追加当前运行链路问题；Agent 循环沿用 SSE 事件和前端渲染，图表/滚动相关结论继续有效

### 4.3 本批验收边界与契约建议

隔离脚本验证实际 SSE 解析、批处理及 DOM，新增普通/减少动态效果两种锚定、不补偿矩阵、终态后帧、
重复 seq、长文本与完整剪贴板内容、390/700/1055 宽度、44px 与键盘焦点。hiddenPage 使用 visibilityState
模拟；非最后一条消息场景仅在隔离模块中暴露已有 workspace，插入较新历史后继续向旧订阅发帧，生产不留测试钩子。
服务端可在终态前完成数据发布，或明确事件持久化与 EOF 边界；这是契约建议，本批不改后端。
响应体结束后客户端根本未收到的帧不在保证内。


2026-11-17模块收敛：`web/src/chat/resultData.js`提供纯数据格式与图形判别，`web/src/chat/ResultChart.jsx`只渲染，
`web/src/chat/ResultLineChart.jsx`在真正需要日线走势图时加载绘图库；`web/src/lib/http.js`统一SSE与JSON/下载鉴权。
保留表格、累计季度独立柱与行情连续线的原选择规则，新增纯数据及中文跨字节SSE测试。

## 五、验证记录

### 5.1 真实后端验收（2026-12-17，前端负责人独立执行）

以下是任务书提供的独立验收证据，由前端负责人在内置浏览器、本地真实后端、真实模型与真实 SSE 下取得；
视口 1280×720，登录角色为超级管理员。本次归位执行没有重新调用真实后端，不能把这些记录当作本次 mock 测量。

| 检查项 | 结果与实际证据 |
| --- | --- |
| 原问题等待与首字 | 「中芯国际近五年的营业收入和归母净利润变化趋势如何？主要驱动因素是什么？」首字 **39 秒**。等待期 333 个 120ms 采样中步骤浮层全程展开，最多 12 个步骤。业务标签依次包含「正在理解问题 · 已结束 0/0 个已知步骤」「查询主营构成 · 已结束 1/3 个已知步骤」「查询财务数据 · 已结束 4/4 个已知步骤」「检索研报 · 已结束 5/6 个已知步骤」。计时从「等待 00:00」逐秒递增，约 15 秒出现「正在查询多个数据源，通常需要 20–40 秒」。首字后自动收起为「研究过程 · 12 个步骤」，计时定格「首字 00:39」 |
| 首字后布局 | 相邻采样内容坐标差值超过 24px 为 **0 次**，最大差值 0px |
| 固定元素重测 | 「宁德时代近三年的营业收入和净利润变化趋势如何？」310 个采样；整条助手消息、进度行、回答气泡的内容坐标超过 24px 跳动均为 **0 次**，最大差值 3px；进度行恒为 30px，意图徽章槽恒为 26px |
| 追问队列 | 生成中输入「它的毛利率变化如何？」并回车，出现「已排队，回答结束后自动发送：它的毛利率变化如何？」，输入框清空，用户消息仍为 1 条；首答结束后自动续发一次，用户消息变为 2 条，队列提示消失。无重复续发，全程无 4xx/5xx（含无 409），第二答首字 **21 秒** |
| 完成动作 | 每条回答下方存在「复制回答」「重新生成」「编辑追问」；按钮存在不等于真实剪贴板已验证 |
| Esc 优先级 | 浮层展开时第一次 Esc 只关闭浮层，停止按钮仍在；第二次 Esc 才停止，显示「已停止生成」，无错误提示 |
| 控制台与回归 | 控制台无 error、无失败请求。负责人复跑 npm test 为 100/100、oxlint 无诊断、Vite build 成功 |
| 延迟及异常边界 | 真实首字延迟仍为 39 秒 / 21 秒 / 6 秒，本轮未改善后端延迟；一次真实工具调用失败，界面显示「查询财务数据 · 失败」，属后端结果，区别于 HTTP 请求失败 |

### 5.2 隔离 mock 验收与重放

上一轮源码目录中的验证记录、机器结果与截图现已归位。上一轮只执行 mock，未调用真实 Agent 后端；
其 1055×842 记录为首字 00:17、48 个 120ms 样本、超过 24px 跳动 0 次、最大差值 0px、
最大 scrollTop=1409px，上翻后追加内容仍为 0。计时独自更新的 15.3 秒期间，持久化写入增量为 0。
这些模拟延迟不能用于判断真实模型性能。

`web/scripts/chat-acceptance.mjs` 保留原 mock 夹具、断言与流程，仅修改运行说明、输出路径和提前创建目录：

| 检查项 | mock 覆盖范围 |
| --- | --- |
| 等待、计时、浮层和滚动 | 默认展开、工具业务名与行数、失败标识、逐秒计时、15 秒说明、首字自动收起及计时冻结；首字后按内容坐标采样；粘底、上翻不被追加文本打断、回到最新入口 |
| 图表与多表（历史验收） | F5 图表/表格切换、F12 多表折叠、F16 业务名与失败状态；2026-12-18 起完整数据表常驻不折叠，现行规则见 1.9 |
| 队列与终态 | Enter/按钮入队、新问题覆盖旧问题、成功恰好续发一次、取消后零续发；409 保留且不循环重试；error、断线重连、单独 done 均暂停；重复 completed/done 幂等 |
| 停止与完成动作 | 启动延迟、等待首字、流式三阶段 Esc 停止；拿到 runId 后取消，停止提示、队列不续发、双草稿合并；编辑聚焦但不发送，重新生成向原 session 发一次请求且保留历史草稿 |
| 会话隔离与刷新 | A 的追问发往 A，B 的草稿、焦点、滚动和消息列表不变；pending/runId 刷新重放与续发，完成后再刷新零重复请求、保留历史；Esc 先关步骤浮层再关历史面板 |
| 窄屏与控制台 | 390×844 模拟视口，进度容器 44px、无页面横向溢出；pageerror、console error、React key 警告集合为空；这不等于物理触屏或读屏验收 |

### 5.3 归位后实际命令（2026-12-17）

| 命令（注明运行目录） | 本次结果 |
| --- | --- |
| 仓库根目录 `git status --short` 与 SHA-256 对照 | 归位前记录 56 个现有修改/未跟踪文件；扣除归位的 5 个产物，其余 51 个文件哈希全部未变，含已有 web/package.json、后端与 tests 改动；本次仅新增文档修改和迁移后的脚本 |
| 仓库根目录 `git check-ignore`、旧路径文本搜索、`git diff --check -- docs/frontend/chat.md` | 三份输出均被忽略；脚本与文档旧产物路径匹配数为 0；chat 目录仅 JS/JSX/CSS 与单元测试；diff 空白检查退出 0。逐字比对确认脚本仅有注释、输出路径与 mkdir 位置变化，夹具/断言/流程未改 |
| web 下 `node scripts/chat-acceptance.mjs`（设置已有 PLAYWRIGHT_MODULE 与本地 CHAT_TEST_URL） | 退出 0；15 组记录完成；1055×842 下 50 个采样，超过 24px 跳动 0 次、最大差值 0px，首字定格 00:17、最大 scrollTop=1409px；390×844 无横向溢出、进度容器 44px；异常/console error/React key 警告为空。机器结果和两张截图均重新生成于 `output/chat-verification/` |
| web 下 `npm.cmd test` | 退出 0；100 passed / 0 failed / 0 skipped |
| web 下 `npm.cmd run lint` | 退出 0；oxlint 无诊断，包含移入 scripts 的验收脚本 |
| web 下 `npm.cmd run build` | 退出 0；113 modules，Vite 构建成功；未部署 |

上一轮验证还记录了 `python -m workflows.diagnostics.check_boundaries` 退出 0、No dependency violations，
以及 `python -m pytest tests/test_boundaries.py -p no:cacheprovider --basetemp <output/tmp/本次唯一目录>`
退出 0、6 passed（关闭 cacheprovider 后有 1 条 cache_dir 配置未知警告）。这些是上一轮记录，本次没有重跑；
本次不改后端、不提交，适用验证为上表前端检查。上一轮 Python 验证在进程内将 TMPDIR/TEMP/TMP 指向
`output/tmp` 并由 tempfile.gettempdir() 确认，未改系统环境或权限。

上一轮曾遇 npm.ps1 执行策略及错误工作目录问题，改用 web 下 npm.cmd；lint 的未使用 onEdit 已补接；
pytest 既有临时/缓存目录权限问题通过独立 basetemp 和关闭缓存避开。浏览器脚本曾因日期夹具未带连字符而按现有规则回退为表格、
以及在 RAF 提交前断言而失败；上一轮已校正日期并等待业务名出现，最终通过。本次保留这些夹具和等待方式，未放宽断言。

### 5.4 未验证项与残留风险

- 本轮窄屏只由脚本在 390×844 模拟验证；**真实后端窄屏**、实际读屏软件、物理触屏、跨浏览器兼容、服务端取消接口失败、60 秒重连窗口耗尽均未验证。可访问名称、aria-live=off、role=status 与 reduced-motion 仅有上一轮代码核对记录。
- F5/F12/F16 有明确脚本覆盖；F4/F14 缺少编号定义，F18 未有独立编号验收，不宣称逐项通过；后台续发和历史持久化按上表的具体行为验收。复制按钮存在，但真实剪贴板与其余页面联动未单独重验。
- 真实模型首字延迟没有改善，真实财务结论正确性未由本次 mock 验证。负责人曾观察到的工具失败仅保留记录，本任务不修后端。
- 启动 POST 返回 runId 前刷新无法重放：前端保留历史并提示启动中断、暂停追问，服务端是否已启动仍无法确定，未新增自动重试。
- 等待期 data 帧清空阶段后会出现约 46px 高的空气泡，是既有行为，本轮归位未引入也未修复。
- localStorage 不可用时沿用降级提示；刷新恢复与去重依赖成功保存快照。pagehide 仅尽力补存，不能保证所有退出场景。
- 验收脚本依赖本机已有 Playwright 与 Edge；未新增 npm 依赖，其长期保留方式留待后续决定。

### 5.5 历史验证

2026-11-20 使用 Edge 和模拟 SSE 验证了中文输入法确认、换行发送、停止生成、示例保留草稿、长回复跟随和切换会话时恢复阅读位置。390px、320px 窄屏检查覆盖历史列表开关、输入框和页面宽度。

2026-11-19 在浏览器中核对了 1908px 和 1366px 桌面布局。用 1024px、390px、320px 窗口打开历史列表并切换会话，浮层均位于工具栏下方，输入框宽度稳定，页面无横向溢出。

2026-11-12：SSE 协议 3 项 Node 测试通过；前端生产构建通过，lint 无错误（现有混合导出 Fast Refresh 告警保留）。
新增 API 会话隔离、非法输入和历史预算回归测试通过；本地浏览器用模拟流确认回复展示、新建/切换会话、停止生成、草稿及刷新恢复和折叠过程。
完整审核与测试范围见 `docs/ops/technical_review.md`。

### 5.6 顺序改造补录与验收边界（2026-12-18）

任务书提供的前端负责人隔离验收记录：27 组通过；两张表各 42 次采样，超过 24px 跳动均为 0 次，
最大差值 0px。这是所提供的既有验收数字，本次文档基线任务未重跑该隔离脚本，不将其作为本次实测。
脚本仍为 `web/scripts/chat-acceptance.mjs`，运行环境、Playwright 定位和退出码说明统一见
`web/scripts/README.md`。此前 15 组及其它采样数字保留为历史记录，不混称为同一次运行。

历史已知残留：负责人记录晚到 data 帧会推动解读区 120.5px；当时终态后再到数据帧的行为未确认。
这是 B1/B2/B3 时的记录，B4/B5 隔离补测见 5.7；本批仍不新增真实后端问题发送或实际读屏验收。
5.4 中“等待期 data 后约 46px 空气泡”是归位时历史记录；当前代码有 24px typing 占位，
旧高度不能视作本轮实测结论，晚到帧需另行复验。

B1 只读脚本检查七页默认首屏，B2 固定已有 Playwright 的定位方法，B3 补齐行业挖掘、量化前端及
用户管理文档；模块入口分别为 `docs/frontend/chain.md`、`docs/frontend/quant.md`、`docs/frontend/users.md`。
本批次实际命令与结果存于 `output/smoke/` 的本地验证产物；模拟脚本边界检查与真实后端验收须分开记录。

### 5.7 B4/B5 本次实际验证（2026-12-18）

以下数字来自本批最终运行，全部 API 使用隔离 mock。不是实际模型延迟或真实生产数据结果。

| 命令 / 检查 | 本批结果 |
| --- | --- |
| web 下 `npm.cmd test` | 退出 0；124 passed、0 failed、0 skipped，比任务书 111 基线新增 13 项，名称逐项见下表 |
| web 下 `npm.cmd run lint` | 退出 0，无诊断；首次一条 effect 依赖警告已通过补齐会话 id 依赖消除 |
| web 下 `npm.cmd run build` | 退出 0，114 modules 构建成功；未部署 |
| web 下设置既有 `PLAYWRIGHT_MODULE` 后 `node scripts/chat-acceptance.mjs` | 最终退出 0，32 组结果，未捕获异常、console error 和 React key 警告为空；产物 `output/chat-verification/browser-results.json` 与截图 |
| 流式晚到表 | 普通和 reduced-motion 两场景解读区视口位移均 0px；补偿后 gap 均 13px（仍小于 16px），追加 delta 保持 scrollTop=1605px 且不恢复粘底；真实 End 键后恢复跟随，gap=0px |
| 终态后晚到表 | 解读区视口位移 0.6875px；表格和图表节点身份均保持；终态后 stage/tool_call/error/replace 保持 settled，EOF 前未处理队列，晚到 error 后零自动续发 |
| 非末条消息 | 注入较新历史后继续更新旧 run，解读区位移 0.3125px；旧图表、新消息节点身份均保持，新回答文本原样；stop 与取消失败提示仅写旧消息，新消息 notice 数为 0 |
| 不补偿与去重 | 首字前、已有首字但解读区被 replace 清空、插入点在视口下方、隐藏页面、空数据、重复 seq/未知事件、后台会话均通过；隐藏页面为 visibilityState 模拟。下方插入与后台会话 scrollTop 均保持 0px，重复/未知事件不增加表或文字 |
| 既有稳定呈现 | 两张表各 42 个采样，最大内容位移 0px；终态 20 个后续采样最大位移 0px；一次提交追加 2 个图表与 2 个摘要；上翻锚点差 0px、pinnedGap=0px、sticky 差 0px |
| 长文本与复制 | 三档宽度均断言 ellipsis、全文 title、无单元格 tabindex、稳定 table/span；展开后 scrollTop 均保持 150px，390px 下 scrollLeft 保持 80px；TSV 为 49 行并包含完整长文本，图表投影复制也完整 |
| 范围夹取 | 强制滚到展开态底部后收起：1055px 的 scrollTop 3917→1237px，700/390px 为 5717→1237px；390px 的 scrollLeft 256→216px。都等于新的最大范围，未归零 |
| 响应式与键盘 | 页面 scrollWidth/clientWidth 为 1055/1055、700/700、390/390px；700/390px 新按钮实测 44px（1055px 为 28px）；Tab、Enter、Space 与 2px 焦点轮廓通过；图表长文本开关仅在表格视图出现 |
| 既有交互 | 等待与计时冻结、浮层和历史 Esc 顺序、三阶段停止、排队覆盖/取消/暂停/单次续发、完成动作、刷新重放全通过；等待场景 46 个采样最大内容位移 0px，首字计时 00:16 属 mock 延迟 |
| 工作区保护 | 本轮开始记录 58 个修改/未跟踪文件的 SHA-256；其中范围外 47 个逐一未变，无范围外新增改动。总共修改 12 个授权文件，含原本干净的 resultData.js 与新 runEvents.test.js；resultPresentation.js 复用但未改。上一轮原始哈希不在当前上下文，未声称与不可用记录比对 |
| 样式与空白 | Impeccable detector `detect --json --changed` 返回 `[]`，退出 0；`git diff --check -- <本批文件>` 退出 0，仅有 Git 的既有 LF/CRLF 提示 |

新增测试逐项列出（实际测试名称）：

| 文件 | 新增测试名 |
| --- | --- |
| runState.test.js | `run lookup updates the last matching run even before newer answers` |
| runState.test.js | `missing run never calls updater or changes messages; unknown run falls back to last` |
| runEvents.test.js | `delta data terminal late data delta done stay with their run and retain table references` |
| runEvents.test.js | `late stage tool result and error stay settled and prevent queued continuation` |
| runEvents.test.js | `late replace changes text without restarting first-text clock or settled state` |
| runEvents.test.js | `unknown events never invoke the updater or mutate run state` |
| resultTable.test.js | `data scope reports full shape, original order, truncation and empty results` |
| resultTable.test.js | `line and period scopes use the selected date column before input column order` |
| resultTable.test.js | `annual scope counts unique valid original periods before annual projection` |
| resultTable.test.js | `bar scope includes omitted count only when chart projection omits rows` |
| resultTable.test.js | `long text threshold counts 24 versus 25 Unicode characters including Chinese and non-BMP` |
| resultTable.test.js | `long numeric columns are excluded and formatted values determine text length` |
| resultTable.test.js | `TSV always retains complete long text independent of presentation state` |

既有断言只按需求改变三处，其余均保留：

| 原断言 | 现断言 | 原因 |
| --- | --- | --- |
| `assert.ok(late.y > before)`，y 为内容坐标 | `Math.abs(late.y - before) <= 1`，y 为视口 top | 从承认下推改为验证锚定效果 |
| 表后 Tab 的第一个元素匹配「在行情中查看」 | 先断言「展开长文本」及 2px 焦点，再 Tab 匹配跨页入口 | 新按钮按指定 DOM 顺序插入 |
| 所有宽度 `assert.ok(metrics.table)` | 仅 width≤390 时要求表内横溢；所有宽度继续要求页面不横溢 | 省略后 700/1055/1440px 的夹具表格已可完整容纳，不能继续要求它溢出 |

本批初跑遇到上述宽度断言与表内原生锚定，修正后最终完整脚本退出 0。
本次自启本地 Vite 已停止，不保留验收服务；未安装依赖、未读取 .env、未提交/推送/部署。
未执行真实后端、生产数据操作、smoke-pages.mjs、Python/数据库回归、实际读屏软件、物理触屏和其它浏览器验收。
原生 title 只校验完整属性，不声称键盘聚焦能显示提示。响应体结束后从未收到的帧仍超出保证。

### 2026-12-18 B9 可访问性验证

结果表及图表框复用已有标题命名，Markdown 表格补 region/tabIndex、名称和 scope。挂载真实 AgentChat 并切换图表/表格，另独立挂载 Markdownish；图表两种模式和正文表格均检查实际元素。

本次在 web 执行 `npm.cmd test`：140 passed、0 failed；`npm.cmd run lint` 无诊断；`npm.cmd run build` 成功。设置已有 `PLAYWRIGHT_MODULE` 后运行 `node scripts/pages-acceptance.mjs`（无 B9_BASELINE）退出 0，原有断言及 B9 严格断言通过；`node scripts/chat-acceptance.mjs`（CHAT_TEST_URL 指向同一本地 Vite）退出 0，共 32 条结果记录。完整证据在 `output/pages-verification/browser-results.json` 与 `output/chat-verification/browser-results.json`。

B9 共 17 场景、31 次表格实例和 30 次滚动区观测；Tab 顺序、边界退出、原 Esc 行为及 2px solid 焦点通过。日期输入原生分段焦点单列；12 个有实际横向溢出的区域通过方向键滚动。以修改前源码在相同夹具和 390/700/1055 宽度下对照，51 组表格计算样式比较覆盖对齐、斑马背景、sticky、限高、字号与内边距，差异 0，结果见 `output/b9-verification/visual-comparison.json`。

读屏软件与物理触屏：**未执行**。静态语义与隔离键盘测试不等同于读屏验收；未访问真实后端或数据库，未运行 smoke-pages，未提交、推送或部署。

### 2026-12-18 B11 错误与恢复第一轮

recovery 隔离验收退出 0：401 后固定账户键，持久化可用时同账户草稿/历史恢复，存储拒绝时登录后请求仍带内存认证，过期提示如实区分恢复范围；换账户内容不可见，无 anonymous 写入。chat:pending 读/删失败不自动发送；行情/研报交接写入失败保留 #chat、事件为零、出现可访问中文提示。原 chat 验收退出 0；单元测试 176/176、lint 和 build 通过。四档布局、键盘、控制台及模拟网络限制详见 [框架 B11 记录](framework_theme.md#b11-错误与恢复第一轮2026-12-18)。本轮不缓存跨 401 已生成内容，不实现流式重试按钮。

### 2026-12-20 跨页追问与多条排队验证

在 `web` 执行 `npm.cmd test`（207/207）、`npm.cmd run build` 及 `npm.cmd run lint`，均通过。复用本机 Playwright 和 Edge，所有接口使用模拟数据。独立启动本地 Vite 后依次运行脚本，避免开发服务器热更新引起测试模块地址变化。

- `node scripts/chat-acceptance.mjs` 退出 0，共 36 条结果。覆盖同名研报、旧字符串不自动发送、390px 预览、Esc 与取消、草稿合并、创建失败保留编辑、保留或替换或追加、逐项取消、409 暂停和恢复。启动、等待首字、流式阶段停止及刷新重放继续通过。
- `node scripts/pages-acceptance.mjs` 退出 0。核对行情来源名称与代码、存储拒绝时留在原页。补齐跟踪列表已使用的直接请求模拟。两份结果分别见 `output/followup-checks/verified/chat/browser-results.json` 和 `output/followup-checks/verified/pages/browser-results.json`。
- `node scripts/recovery-acceptance.mjs` 退出 0，58 项检查通过。三类入口在确认前均无运行请求，Esc 关闭后返回来源按钮。证据见 `output/b11-verification/2026-12-20T11-56-31-149Z/browser-results.json`。
- `.venv\Scripts\python.exe -m workflows.diagnostics.check_boundaries` 通过。标准 `pytest tests/test_boundaries.py` 先遇到旧临时目录权限问题，改为独立临时目录后，公共夹具引入 pandas 时 `_ctypes` DLL 初始化失败。使用独立 `--basetemp`、关闭缓存并加 `--noconftest` 后六项分层断言通过。完整公共夹具环境仍未通过。
- 未访问真实后端、模型和生产数据，未做真机触屏或读屏软件验证。

### 2026-12-20 F04 验证

在 web 目录运行 `node --test src/chat/reportReferences.test.js` 通过 5 项，覆盖编号去重、代码与普通数字排除、可信链接、缺失机构与页码、引句归属和请求失败。`npm.cmd test` 通过原有 207 项，`npm.cmd run build` 成功。`node scripts/report-identity-acceptance.mjs` 使用隔离的 Edge 和模拟 API，验证重复编号只请求一次、未知编号与 503 失败不可点击、指定页打开、无定位提示和 Esc 焦点恢复。390px 截图见 `output/report-identity-checks/`。后端离线验证与解释器限制见[研报中心](reports.md)。未连接真实模型或数据库。

### 2026-12-25 F29 验证

| 检查 | 实测结果 |
| --- | --- |
| `npm.cmd test` | 退出 0，279 项通过，含 6 项行标的测试。条形图排序后保留原始记录引用，TSV 列和行数符合原有口径。 |
| `npm.cmd run build` | 退出 0，135 个模块完成构建。 |
| `npm.cmd run lint` 和指定文件 lint | 均退出 0，无诊断。 |
| `node output/tmp/f29-acceptance.mjs` | Edge headless 25 项通过。1440px 与 390px 均无页面异常，验证了同名证券代码的交接、列表请求与生效条件，以及数据表、图表投影、权限复制、键盘顺序和存储失败提示。产物为 `output/tmp/f29-results.json`。 |
| `node --import ../output/tmp/f29-recovery-output.mjs scripts/recovery-acceptance.mjs` | 在 `web` 运行现有恢复脚本，退出 0，58 项通过。产物为 `output/tmp/f29-recovery/2026-12-25T03-47-37-010Z/browser-results.json`。 |

浏览器使用隔离服务和模拟 API。真实后端数据、物理触屏与读屏软件未验证。

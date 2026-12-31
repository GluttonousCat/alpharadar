# Agent 对话入口（MCP 工具循环）设计文档

> Alpha Finance Radar · 对话 Agent 新范式
> 更新：2026-09-07

## 一、系统设计

### 1.1 范式转变

```
旧 (意图路由+固定管道):                新 (LLM 自主决策+工具循环):
  意图分类器 (7 格子)                    LLM 看全部 30 个只读工具
  → 命中即锁死单条管道                   → 自己决定调什么、调几次
  → 复合问题答不了                       → 组合查询/交叉验证/自由问答
  → 每加能力改 3 处路由                  → 加能力=注册一个工具
```

### 1.2 链路

```
AgentChat.jsx (session_id 每页生成一次, 全程携带)
  → POST /api/v1/agent/stream (SSE)
    → harness/loop.run_agent_stream:
        ├─ 快车道: L1 三重门槛命中 → 直连 Text-to-SQL (零 LLM, 0.4~2s)
        ├─ 域子Agent: L1 规则单域命中 (harness/subagent.py, 5 域) →
        │   域内 2~4 工具 + escalate 伪工具 + 域专家提示词 → 共享决策循环
        │   └─ escalate_to_full_agent → 同一 messages 换全工具清单续跑 (上下文不丢)
        └─ 全工具循环: 未命中/复合/定义类/升级续跑 (兜底永在)
            loop (≤8 轮): deepseek function-calling × 30 只读工具
            ├─ 同轮多调用并行执行 (gather)
            └─ 执行层白名单: 只跑本次 manifest 列出的工具
    → harness/session (内存会话历史+股票槽位, 30min TTL)
    → harness.mcp.bridge.openai_tools() (只读 30 工具) / harness.mcp REGISTRY.call
```

**域子Agent 设计要点**（`harness/subagent.py`）：
- 路由 = L1 纯规则（毫秒级零 LLM）：5 域核心词恰命中 1 个 → 该域；
  ≥2 个（复合）或 0 个 → 全工具循环。**路由是缩小菜单的优化，不是能力闸门**
- 定义/解释类问法（什么是…）一律全循环
- escalate 伪工具只注入域清单（不进全局注册表/MCP）；
  子 Agent 发现需要域外能力时主动申请升级
- 执行层白名单：模型幻觉调用清单外工具名会被拦截并引导走 escalate

**快车道三重门槛**（宁漏勿误，误走会把复合/常识问题截胡答一半）：
① L1 命中 query/compare 且置信 ≥0.85；② 文本含股票实体；③ 不含深水区词
（分析/怎么看/分位/预期差/研报/一起…见 `_DEEP_WORDS`）。

**快车道 NL2SQL（v3, 2026-09-08）**：LLM 生成 SQL（主）+ 规则引擎（兜底，30s 超时回落）。
- 动机：规则引擎对「最近三年」这类相对时间**不生成过滤**（recent_years 分支落空，
  实测 WHERE 无 end_date 条件、LIMIT 48 取了 12 年），时序口径失真
- 实体解析仍在规则层完成（毫秒级、零幻觉），LLM 只负责拼 SQL
- 时延关键：`llm.models.nl2sql` 用途**关思考 + max_tokens 2048**（config 层配置，
  遵守「思考开关 config 统一控制」约定）——思考版实测 4~27s，关思考 2~6s
- 口径修正：「最近N年」= 最近 N 个**年报**（子查询取 12-31 期 LIMIT N），
  明说"季度/报告期"才取全部报告期；实测 最近三年=3 行、8 报告期=8 行、双股对比=2 行
- 生成 SQL 必过 sql_guard（只读/schema 白名单/LIMIT）；校验失败同样回落规则引擎

### 1.3 SSE 事件协议（兼容旧链路，前端零改动可用）

| event | data | 说明 |
|-------|------|------|
| `stage` | `{stage:"tool", batch:轮号, batch_size:本轮调用数, message:"调用 query_financials(stocks=中际旭创)…"}` | 工具执行进度（步骤卡片）；batch>1 的步骤前端渲染为「⚡ 并行 ×N」分组 |
| `tool_call` | `{tool, args, batch, ok, elapsed_ms, rows}` | 工具结果元信息（前端按 同轮+同名 匹配步骤补耗时/行数/失败标记） |
| `data` | `{intent:"agent", tool, data, columns, rows}` | 表格型工具结果 → 图表渲染（多个时前端显示最后一个） |
| `delta` | `{text, replace?}` | 回答文本，随模型生成实时下发（约 80 毫秒合并为一帧）；`replace:true` 表示从本块重新开始作答 |
| `done` / `error` | `{}` / `{message}` | 同旧链路 |

`replace` 的由来：一轮决策里模型可能先说一段话再调用工具，这段话会先以 `delta` 下发；该轮确认调用工具后，下一段回答的首个 `delta` 带 `replace:true`，接收方据此丢弃此前文本（AgentChat.jsx、`run_agent`、`get_session_history` 均已处理）。当前配置的模型在工具轮不输出正文，属于兜底路径。不经决策循环产生的回答（研报综述、空回答提示）仍一次性下发一个 `delta`。

### 1.4 关键文件

| 文件 | 职责 |
|------|------|
| `harness/loop.py` | Agent 主循环：系统提示词（口径知识/数据纪律/多轮规则）、沙盒参数、事件流 |
| `harness/session.py` | 会话（对话历史完整轮配对注入，6 轮/6000 字符双限截断 + 股票槽位继承） |
| `core/llm.py` | `stream_with_tools`：流式 function-calling，文本增量实时回调、工具调用增量拼接为完整 message；流式调用在结束时计量延迟与 token |
| `api/agent_api.py` | 新端点 `POST /api/v1/agent/stream`（旧 `/query/stream` 已移除） |
| `web/src/chat/AgentChat.jsx` | 切换到 agentStream + session_id + 🤖 徽章 + 工具步骤元信息 |
| `harness/mcp/server.py` | stdio MCP 服务默认只读模式（`ALPHA_MCP_READ_ONLY=1`） |
| `harness/run_trace.py` | 一次提问的运行记录：根 span、事件日志、结束状态与原因（见第六节）；也是这次运行的作用域，订阅者挂在它的 `ctx` 上 |
| `core/tracing.py` | span 树：父子关系经 contextvar 跨线程与任务传递；运行之外为空操作 |
| `tools/agent_runs` | 运行记录器与后台写入线程；`prepare_run_store` 启动时建表、收尾上次未结束的运行 |
| `harness/runs.py` | RunManager：运行在后台任务里执行，与 HTTP 连接解耦；并发上限、单会话单运行、取消、订阅续播（见第七节） |
| `harness/ctx.py` | 作用域与事件：每次运行一个作用域，监听器随运行释放；事件向上传到根（见 1.5） |
| `harness/observers.py` | 进程级观察者：把引擎事件翻译成监控页的内存指标 |

### 1.5 事件与扩展点（2026-12-21，借鉴 DSH/Cordis 的作用域与事件）

循环不再直接调用观测逻辑，只发出事件；谁想看，就挂在作用域上（`harness/ctx.py`）：

- **作用域**：`ROOT` 是进程级的；每次运行在 `RunTrace` 上开一个子作用域（`trace.ctx`）。事件从发出的作用域向上传到根——挂在 `ROOT` 上的观察者看得到每次运行，挂在某次运行上的订阅者只看得到这一次，兄弟作用域互不可见。同一作用域内按注册顺序，近的先于远的。
- **可逆的注册**：`on` 与 `effect` 登记的东西在作用域 `dispose` 时逆序释放。运行结束（`RunTrace.finish`）即释放，订阅者、轨迹文件不会在一次运行结束后残留。
- **观察者不能拖垮运行**：分发是同步的，监听器抛错只记日志，其余照跑；监听器在发出方的线程上执行（帧在 trace 的锁内），不得阻塞。
- **策略用事件，能力用方法**：发给 HTTP 的帧渲染仍是循环里的直接调用，不走事件。

| 事件 | 触发点 | 参数 | 分发 | 现有监听者 |
|---|---|---|---|---|
| `frame` | `RunTrace.event`（每个帧，含 run_started、排队 stage、run_finished、done） | `seq, kind, data` | emit | RunManager 的活订阅（`runs.py`）、轨迹文件（`loop.py`） |
| `run/start` | `_run_paths` 选定路径 | `session_id, text, path` | emit | metrics → session_start |
| `round` | `_decision_loop` 每轮、研报综述 | `session_id, round_no` | emit | metrics → session_round |
| `tool` | 工具执行完 | `session_id, tool, ok, ms` | emit | metrics → tool |
| `escalate` | 子 Agent 申请升级 | `session_id, reason` | emit | metrics → escalate |
| `run/finish` | `RunTrace.finish` | `session_id, status, outcome, error` | emit | metrics → session_end |

**规矩**：循环里新增行为，先在这张表登记事件（名称、参数、分发方式）；改了触发点就更新这张表。现在只有 `emit`（广播，观察者不能影响运行）；需要改写或拦截时（工具 pre-execute、模型请求重试策略）再加 `bail` / `waterfall`。

## 二、需求与设计决策

| 需求 | 决策 |
|------|------|
| 随意问（BI+延伸+相关问题） | LLM 自主路由；平台数据必须走工具（反幻觉纪律写进 system prompt）；通用金融常识直接答并声明"非平台数据" |
| **通用能力（2026-12-20）** | 写作、翻译、编程、闲谈等与投研无关的请求照常做好。system prompt 先分「投研类/通用类」：通用类直接答、不调工具、不带"非平台数据"说明与投资免责声明、不把话题拉回股票；投研类的数据纪律、财报口径、工具规则原样保留，并逐条写明只管投研类回答。涉及具体公司或数值而拿不准时按投研类处理；港股、美股等库外公司的数字同样不凭记忆报。只改 `harness/prompts.py`，路由、域提示词与工具未动 |
| **语气（2026-12-21）** | 入口提示词新增【语气】一段，两类问题通用：闲聊、寒暄、情绪、玩笑可以俏皮，一条回答至多一两个 emoji；替用户写给别人的文字、代码、表格、译文与投研类回答的正文不用 emoji、不卖萌、不擅自加内容或拉长篇幅，数字、口径、风险照旧严谨；语气跟着用户走，真诚不讨好，安慰先接情绪再说事实，玩笑和闲聊不往股票上扯，不扮猫娘、不加口癖。只改 `harness/prompts.py`；不放示例（原因见第三节） |
| **作用域与事件（2026-12-21）** | 循环里的观测调用（11 处 `metrics.record`、单监听槽 `trace.listener`、手工轨迹 tee）换成事件：新增 `harness/ctx.py`（作用域、可逆注册、同步广播）与 `harness/observers.py`（metrics 观察者），事件表见 1.5。span 体系不动（计时结构留在循环里），`core/llm.py` 的 llm_call 计量不动（core 不能依赖 harness）。借鉴 DSH/Cordis 四条：作用域即可见性加生命周期、注册皆可逆、类型化事件且分发方式是契约的一部分、观察者出错不拖垮运行；不搬插件与热重载（单进程、无热插拔需求）、会话日志即上下文（尚无长上下文压力）、审批式工具留痕（工具只读、白名单已在执行层拦）。随之变化两处：取消或重启中断的运行也记 `session_end`（以前挂着「运行中」到 30 分钟后被清，现显示为「失败」）；轨迹文件打开后与库里的 run_event 完全一致 |
| 追问质疑（"环比竟然下降了，数据对吗"） | ① 会话历史注入（工具摘要含股票/指标）；② system prompt 内置**累计口径知识**：相邻报告期相减才是单季，Q2单季=中报−Q1…；③ 质疑类必须**重新取数核验**，禁止凭上轮记忆辩解 |
| 只读安全（一半以上是查询） | 只暴露 read_only=True 的 30 个工具；SQL 工具内已有 sql_guard；MCP 服务默认只读模式 |
| 沙盒 | 每工具超时（默认 120s，重扫描 900s）；决策轮数 ≤8；同参数重复调用 ≤3 次；工具结果注入 LLM 截断 4000 字符；底座行数上限 |
| MCP server 复用 | 同一份 ToolSpec 双导出：OpenAI function-calling（内部循环）+ MCP stdio（外部宿主），能力永不分叉 |
| **工具选择优化（2026-09-08）** | ① 股票类工具自解析（直接收股票名），`resolve_stock` 降级为身份查询/多实体/歧义场景，系统提示词明令"不要当前置步骤"——省一次 LLM 决策轮；② 重叠工具家族补交叉引用（get_forecasts/verify_forecasts/analyze_alpha、search_reports/read_report/extract_document）。**注意工具数量对选择的影响与 MCP server 拆分无关**（宿主拍平清单）；若真实误路由持续，下一步为域分组 sub-agent（REGISTRY 按 domain 过滤 manifest 即可，无需拆 server） |

## 三、问题（已踩坑）

| 问题 | 根因 | 处理 |
|------|------|------|
| 跨篇综述反复决定下一篇要读什么 | 搜索、选篇、阅读和收尾都由模型逐轮决定。同一大宗商品问题曾将 7 篇拆为 4 批 | 综述走 `harness/report_overview.py`。2026-11-20 重放原问题，贵金属与大宗商品合并检索 1 次，6 篇并行读 1 批，模型调用 2 次。两主题均有可核对的判断，未触发补读。 |
| 并行读 4 篇后，下一轮读第 5 篇被拦 | 研报检索和阅读共用通用的同名工具计数规则，每项请求各占一次。工具结果回传模型时又把同一批拆成多个助手消息 | `search_reports` 和 `read_report` 各按决策批次计数，默认各 4 批，每种工具每批最多 12 项。一次并行决策保留为一条助手消息，各结果按原调用 ID 归位。回归覆盖单项失败、批宽和跨批边界 |
| 指定一季报时，部分写法取到其他报告期或报错 | 季度解析要求末尾带“季”，且数字被当作中文数词查表。双股对比的日期条件引用了错误的表别名，行业查询固定取每只股票的最新报告期 | `2023Q1`、`2023年1季报`、`2023年一季报` 共用 2023-03-31 截止日。单股、对比和行业查询均按指定报告期筛选，行业成员缺该期时跳过该成员 |
| **规则引擎 NL2SQL 丢失时间口径：「最近三年」生成 48 期（12 年）** | `sql_builder` 的 recent_years 时间分支未落到 WHERE（实测无 end_date 条件），纯关键词拼 SQL 对相对时间/复合条件天然不稳 | 快车道改 **LLM 生成 SQL**（nl2sql 用途关思考 2~6s）+ 规则引擎兜底；prompt 内置口径规则（最近N年=最近N个年报）；生成 SQL 仍过 sql_guard |
| **子Agent 幻觉调用清单外工具**（quant 域直接调了 query_financials 等 5 个域外工具且全部执行成功） | 域清单只约束「模型看得到的菜单」，执行层不校验工具名——deepseek 猜中了全局注册表里存在的名字就越权执行了 | 执行层**白名单**：只跑本次 manifest 列出的工具；越权调用返回教学式错误（引导走 escalate_to_full_agent） |
| **chain 域子Agent 按环节逐个刷 analyze_chain（9 连调, 60s）** | 域提示词没说整链一次调用即可，模型把 12 个环节拆成 12 次单环节查询 | ① 域提示词明确「整链问题只调一次（不带 node 即返回全部环节）」；② 同名工具次数护栏 MAX_SAME_TOOL_CALLS=4；实测降到 1 次调用 |
| **快车道 v1（带 LLM 解读）比 Agent 循环还慢**（28~40s vs 12s） | 瓶颈不在路由而在解读生成：RESULT_INTERPRET_PROMPT v2 要求深度分析，deepseek 思考+长输出 30s+，省掉的 1-2 轮决策抵不过 | 快车道改**零 LLM**：SQL+图表+规则简报（`_result_brief`），0.4~2s；深度解读由追问触发 Agent 循环完成 |
| **「什么是市盈率」被快车道劫持去硬跑 SQL**（评测首跑即抓到） | 「市盈率」是 L1 核心词（0.9 置信），纯关键词无法区分常识问答与数据查询 | 门槛②：快车道必须含**股票实体**（无实体的常识/库外标的问题交 Agent 循环） |
| **「最新市盈率和估值分位一起看看」被快车道截胡只答一半** | 复合意图含快车道词（市盈率），直连管道只查了行情宽表，估值分位丢失 | 门槛③：**深水区词防护**（分析/怎么看/分位/一起/研报…命中即走 Agent 循环）；并新增复合意图评测用例防回归 |
| 模型在回答末尾输出「[本轮工具调用] ✓ search_reports(…) …」清单给用户 | 工具摘要原来拼在**注入历史的 assistant 正文**里，deepseek 把它当成回答格式的一部分模仿输出了（还会自行加戏写"只命中1篇无关研报"） | ① 摘要移出正文，改为末尾一条 **system 角色后台记录**（明示"严禁输出/复述/模仿"）；② system prompt 表达规则加"绝不向用户输出工具调用记录/日志"双保险 |
| 追问轮回答"没有上下文"（测试期） | 测试脚本两次 `python -m` 是两个进程，内存态历史丢失；线上长驻 FastAPI 无此问题 | 测试改单进程双轮；如未来多进程部署需把 session 落 DB/Redis |
| 历史注入出现孤儿 assistant 消息（user,user,assistant,user） | `_turn_to_messages` 对 assistant 轮又附了一条 user 消息；倒序逐轮取会拆散 user/assistant 对 | 重写为**完整轮配对**（user+其 assistant），取最近 N 轮，字符双限截断 |
| 底层扫描器 print 排名会污染 SSE/stdio 流 | range_trading 用 print 输出 | api 端点与 mcp server 均以 `redirect_stdout(stderr)` 包裹工具执行 |
| `wait_for(to_thread)` 超时后线程仍在跑 | Python 线程不可杀 | 已知限制：超时即向 LLM 返回错误并继续对话，后台线程自行跑完不阻塞 |
| 回答要等整段生成完才出现，之后 80 字一截模拟打字机；流式调用的 token 计量为 0 | 决策轮是非流式调用，拿到完整回答后才分块推送；用量只在响应对象上读取 | 2026-11-26 决策轮改真流式（含轮数耗尽后的强制收口轮）：文本增量按约 80 毫秒合帧下发，工具调用增量在 `stream_with_tools` 内拼接；请求显式带 `stream_options.include_usage`，流结束时计量 |
| **通用问题带着投研框架作答**（2026-12-20 实测：问「你好」只介绍财务能力；写请假邮件去调 `trading_calendar`、做语言对比去调 `make_table`，界面多出工具卡；讲冷笑话、解释黑洞、问睡眠建议，结尾被拉回股票） | system prompt 只有「投研助手」一个身份，「你通过工具取数后回答」「结尾不做投资建议」「一律简体中文」没有限定范围；数据纪律第 2 条的"非平台数据"声明被套到一切非平台内容上。含域关键词的通用请求（"写一篇审计短文"）被路由进域子Agent 后，域提示词又强化了取数倾向 | prompt 增加身份句与「先分清两类问题」，投研规则逐条写明适用范围；概念讲解不必先查数据字典；库外公司不凭记忆报数、不升级再找；回答不写工具名、表名，不给用户的问题贴"投研类/通用类"标签。域提示词未改：基础提示词改后，误入域子Agent 的通用请求也不再调工具 |
| **助手说话像客服，不像伙伴**（2026-12-21 实测：问「你好」回一句介绍或一张六项能力清单；15 次回答 emoji 全为 0，冷笑话讲完就停） | system prompt 只有身份和规则，没有一句讲语气，模型按默认的汇报口吻作答。第一稿带两条示例、基调写成"热情"：「你好」两次逐字照抄示例，「亏麻了」照示例的骨架说；请假短信里混进 emoji、还多塞一张准备清单，240→485 字；2 次冷笑话里 1 次结尾拉回股票 | 加【语气】一段，并撤掉示例（示例会被逐字照抄，等于固定台词），基调改成"友好、松弛"，emoji 限定在闲聊里，交付物单列一条硬约束，玩笑和闲聊写明不往股票上扯。提示词是模块代码，重启服务才生效 |

## 四、验证记录

| 日期 | 内容 | 结果 |
|------|------|------|
| 2026-12-21 | **作用域与事件落地后的核对**：新增 `test_ctx.py`（可见性、顺序、逆序释放、退订、出错隔离、分发中新增的监听器不当场触发、父释放带走子、卡住的撤销不挡其余、已释放作用域上登记立即撤销、运行作用域）与 `test_observers.py`（事件到计数一一对应且重复 install 不重复计、取消后会话关闭、失败原因截到 120 字、循环驱动整条链、订阅者随运行释放）共 20 过；原有用例未改一字：`tests/harness`、`tests/core/test_tracing.py`、`tests/api`、`tests/test_boundaries.py`、`tests/evals` 399 过；全量离线 2247 过；`check_boundaries` 无违规。真实模型改前改后各 6 次（3 题 × 直接路径与 RunManager 路径；无记录器、无会话号，不入库）：帧的种类序列形状、监控计数增量逐项相同，RunManager 路径 seq 连续。线上进程未重启，旧接线仍在跑 | ✅ |
| 2026-12-21 | **入口提示词加【语气】后的对读**（同一模型；不带会话号、运行记录只留内存，不入库；每题 1–3 次）。第一稿 12 次：「你好」两次逐字照抄示例，请假短信 485 字含 2 个 emoji（改前 240 字），2 次冷笑话里 1 次结尾拉回股票。撤示例并收紧后第二稿 18 次：「你好」三次各不相同（12/58/34 字，改前 76/282 字），冷笑话结尾拉回股票 0/2；请假短信 182/344/202 字，短信正文 0 emoji（一次结尾祝语带 1 个）；两次翻译相同且与改前其中一次逐字一致，代码、知识讲解 0 emoji；通用问题工具调用 0 次（改前同为 0）。茅台营收两次的营业收入与归母净利（1309.71 / 644.67 亿）与改前一致，其中一次的 Q3 单季（402.67 亿）也一致；市盈率讲解 1,465→876 字、工具调用 0→0。闲聊类 8 次里 6 次各带 1 个 emoji，改前 15 次全为 0。pytest 全量离线 2197 过、15 败，失败全在未提交的 `test_overlays.py` 与 `test_clean_files.py`（研报水印清理，另一项在途改动）；`check_boundaries` 无违规。**金标工具回放未跑**：回放进程会往库里写运行记录、启动时把在途运行标成中断，交易时段没有执行 | ✅ 语气与交付物边界达到预期；样本小，投研题是否退步仍以金标回放为准 |
| 2026-12-20 | **入口提示词分「投研类/通用类」后的对读**（同一模型，改前与改后各跑一遍同样的题；一次性脚本把运行记录与股票槽位留在内存，不入库）：通用 18 题——"非平台数据/不属于投研范围"说明 14→0 题，结尾拉回股票 6→1 题，无关工具调用 2→0 次，投资免责声明与"后续观察点"4→0 题；含域关键词的 8 题——工具调用 8→0 次，总耗时 106→56 秒；库外公司与数值 6 题——工具调用 8→3 次，苹果、英伟达不再凭记忆报数；财务对照 10 题 12 轮——工具调用 16→14 次，关键数值全部一致，环比质疑仍重新取数换算单季。金标工具回放 40 条 × 3 次，基线与候选各一批（机器中途睡眠一小时，被断连打掉的 1 条候选用例重跑后计入）：硬断言通过率 99.2%→100%（改前「什么是市盈率」3 次里 1 次去调 `make_table`），token 中位数 15,543→16,852（+8.4%），工具失败率 10.4%→5.1%；数字溯源率 92.0%→89.5%，超出 2 个百分点的门禁线。逐条核对：下降集中在「环比深入分析」一轮（98%→67%，该会话单独复测 99%→83%）——改前调了 `make_table`，模型自己换算的单季数经工具回显后算作有出处；候选不再调制表工具、直接把表写进回答，同样的换算值按设计不计入溯源；「茅台营收」一题多出的 7 个是同比与单季换算。多出的不可溯源数字都是同比、单季换算、净利率这类由工具数据算出的值，没有凭记忆报的数。pytest 全量离线 2154 过 | ⚠️ 门禁三条里溯源率一条未过，原因见左 |
| 2026-11-26 | 决策轮改真流式。真实模型冒烟（全工具循环）：长回答 3,072 字、5 轮模型调用、7 次工具，首个 `delta` 在 33.94s 到达、45.09s 结束，共 86 帧（约 7.7 帧/秒），此前需等到 45.09s 才出现文本；短回答（60 字、1 次工具）首个 `delta` 8.16s、结束 8.31s。两次均未触发 `replace`；用量随末块回传（提示 57,116 / 补全 6,457 token）。单元测试覆盖工具轮叙述后替换、合帧、工具调用增量拼接、流中断计入失败、调试入口对 `replace` 的处理 | ✅ |
| 2026-09-08 | **子Agent 分域路由上线**：E2E ①chain 域 12 环节问题 1 次调用完成（修复前 9 连调）；②quant 域被问"形态×基本面"复合诉求 → 主动 escalate → 全工具接管完整研判（升级链路含 tool_call 事件可观测）；③全量评测回归 24/24 (100%)，路由零破坏 | ✅ |
| 2026-09-08 | **工具选择优化后评测**：21 用例 24 轮全过（新增 identity 身份问句/单维度直达 2 用例）；工具调用对比：resolve_stock 9→1 次（仅剩为身份问句的正确用法），总调用 41→36（用例还多 2 个），覆盖 distinct 工具 12→14，报告 `evals/results/agent_eval_20260908_120747.json` | ✅ 100% |
| 2026-09-08 | **Agent 评测基线（正式）**：19 用例 22 轮全过（query/compare/mainbiz/valuation/forecast/verify/risk/chain/alpha/quant/knowledge/no_data/offscope/compound/multiturn 6/6），报告 `evals/results/agent_eval_20260908_111352.json`。评测过程中抓到并修复：快车道劫持常识问题、复合问题截胡两坑（见问题表） | ✅ 100% |
| 2026-09-08 | 快车道（零 LLM 版）延迟实测：简单查询 0.4~1.9s（Agent 循环 ~12s，带 LLM 解读版 28~40s）；同轮并行执行单测验证（3 调用 0.3s 并行 < 0.8s 断言）；复合问题全栈验证 resolve_stock→(query_financials ∥ valuation_percentile) 双数据完整作答 | ✅ |
| 2026-09-07 | 工具记录泄漏修复后复测：T1「中际旭创的券商盈利预测怎么看」（5 连工具，含 1 次失败）回答无 `[本轮工具调用]` 块；T2「那它的估值现在贵不贵」继承标的、仅 1 次估值工具、无泄漏 | ✅ |
| 2026-09-07 | **E2E 用户原例**（单进程双轮，真实 LLM+PG）：T1「中际旭创2025年报净利润」→ "107.97 亿（累计口径）"；T2「环比竟然下降了，数据对吗？」（零线索）→ 继承标的+指标 → 重新取数拆单季 → "单季逐季抬升，没有环比下降，是累计口径假象；同比 +109%" | ✅ |
| 2026-09-07 | pytest `tests/harness` + `tests/harness/mcp`（提示词知识/历史配对截断/TTL/沙盒参数/只读清单/表格提取） | 31 passed |
| 2026-09-07 | E2E T2 耗时 14s / 工具 1 次（history 生效省掉 resolve_stock） | ✅ |
| 2026-09-07 | `npm run build` 前端构建 | ✅ |

## 五、后续规划

- ~~最终回答改真 token 流~~（2026-11-26 落地，见问题表与验证记录）
- session 落 PG/Redis（多进程/重启持久化）
- 对话内文档上传（extract_document 已就绪，差前端上传通道）
- ~~旧 `/query/stream` 意图管道观察一段后下线~~（已于 2026-09-14 随旧引擎移除）
- 评测集扩容（当前 19 用例 22 轮基线），把失败用例修复纳入常规迭代

### 5.1 Agent 评测（evals/run_agent_eval.py）

- 用例集：`evals/agent_cases.py` — 19 用例 22 轮，覆盖 query/compare/mainbiz/valuation/
  forecast/verify/risk/chain/alpha/knowledge(纯常识)/no_data(未来期间)/
  offscope(库外标的)/compound(复合意图)/multiturn(多轮追问)
- 断言：`tools_any`（工具路由正确）/`tools_none`/`expect_no_tools`（常识不调工具）/
  `contains_any|all`（回答关键词）/全局禁词（`[本轮工具调用]` 泄漏防回归）
- 运行：`.venv\Scripts\python.exe evals\run_agent_eval.py`（默认快车道开=线上路径；
  `--no-fast-lane` 强制全走 Agent 循环；`--only multiturn` 按类型过滤）
- 报告：`evals/results/agent_eval_<ts>.json`（含 by_type 分组通过率）


### 2026-11-12 历史问题与处理记录补充

| 根因 | 处理方案 | 验证 |
|---|---|---|
| 历史字符预算从旧轮次向后截取，遗漏最新问题 | 从最新轮次向前选取，输出恢复时间顺序 | 新增字符预算回归通过 |
| HTTP session_id 无用户命名空间 | api 层用认证 user_id 隔离，不改变引擎协议 | 双用户相同 ID 隔离回归通过 |

停止 HTTP 消费不强杀已进入线程的同步调用；当前最终回答仍为全文生成后分块输出。


### 2026-11-12 分层与60F工具

循环保留在harness/loop.py；专业口径在prompts.py，工具沙盒与并行执行在execution.py。
新增query_intraday：原生60F、默认2026年、不复权，查询PG、单位股/元；分钟问题必须绕开日线快车道。
HTTP入口为api/agent_api.py（app.py 直接挂载 agent/chains/schema 三个路由）。工具总数33（30只读）。
现有存储跨层访问按dependency_baseline登记，新增代码由workflows.diagnostics.check_boundaries及测试阻止增加。

### 2026-11-30 分层棘轮收口

dependency_baseline 清空（最后一项 tools/cninfo/repair.py → harness.llm 已消除）；基线条目不再出现时检查同样失败。
检查器另立一条：SQL 只在 storage 层执行，其它层不得调用 execute/fetch_* 这类方法（tools/market 同步器、
stock_kb、schema_info、zsxq 下载器与 workflows/reports 的 SQL 已下沉到仓储）。


## 六、运行记录（2026-12-09，第一阶段第一步：只写不读）

每次提问生成一条 `agent.run`，同时写下它的事件日志（`agent.run_event`，即发给前端的 SSE 帧，按 seq 排序）、
span 树（`agent.span`）和 span 引用的输入输出（`agent.blob`，按内容哈希去重）。表结构在 `storage/schema/agent.py`，
SQL 在 `storage/repositories/agent_runs.py`。这一步不改变任何用户可见行为，前端、会话、轨迹文件照旧。

| span | 位置 | 记录 |
|---|---|---|
| run | `harness/loop.run_agent_stream` | 问题、最终回答、状态与原因 |
| route | 同上 | 路径（fast / overview / subagent / full）、命中的域 |
| round | `_decision_loop` | 轮次、本轮可用工具数、调用/执行/拦截数；轮数用尽后的收口轮名为 wrap_up |
| llm_call | `core/llm.py` `_tracked` / `_metered` | 发给模型的 messages（每条一份 blob）、返回的文本与工具调用、模型、思考开关、token（含缓存命中）、首字耗时、重试次数 |
| tool_call | `harness/execution.run_tool` | 参数、工具原始返回、失败类型（timeout / bad_arguments / internal / tool_error）与错误文本 |
| pipeline_step | `harness/report_overview.py` | 综述的 plan、search、read、answer 各步 |

**结束状态**：completed（answered / round_limit / empty_answer）、failed（error）、cancelled（client_closed：
前端断开或点停止，生成器被关闭）、interrupted（server_restart：进程退出时仍在运行，下次启动时标记）。

**写入方式**：记录进入内存队列，后台线程每 0.5 秒批量写一次事务；队列满或写库失败只丢记录并告警，回答不受影响。
启动时 `prepare_run_store` 建表、标记 interrupted、按 `agent.runs.blob_retention_days`（默认 90）清理 blob；关闭时把队列写完。
`agent.runs.enabled: false` 关闭记录。tool_call 事件新增 `call_id` 与 `error`（失败时，前 300 字），前端忽略未知字段。

**查看**：`python -m workflows.diagnostics.agent_runs` 列最近运行；`--run <run_id>` 打印 span 树；
`--ask "问题"` 真实跑一个问题并打印它的树。

**验证**：`tests/core/test_tracing.py`（跨线程/任务的父子关系、失败标记、脱敏与截断、记录器故障不影响业务）、
`tests/harness/test_run_trace.py`（完整运行的 span 树、事件顺序、工具错误、token 汇总、client_closed、round_limit、关闭记录时照常回答）。

## 七、运行与连接解耦（2026-12-09，第一阶段第二步）

一个问题就是一次运行，由 `harness/runs.py` 的 RunManager 在进程内的 asyncio 任务里执行，HTTP 只负责订阅。
关闭页面、断网都不会中止运行；只有停止按钮（cancel 接口）和进程退出会。

| 方法 | 路径 | 作用 |
|---|---|---|
| POST | `/api/v1/agent/runs` | `{text, session_id}` 创建运行，立即返回 `{run_id}`；同一会话已有运行在进行时返回 409 |
| GET | `/api/v1/agent/runs/{run_id}/events?after=N` | SSE：先补发 seq > N 的帧，再接实时帧；也认 `Last-Event-ID`；空闲 15 秒发一行 `: ping` |
| POST | `/api/v1/agent/runs/{run_id}/cancel` | 停止；已结束的返回 `{cancelled: false}` |
| GET | `/api/v1/agent/sessions/{session_id}` | 会话的历次运行（先旧后新），页面重建用 |
| POST | `/api/v1/agent/stream` | 兼容入口：创建并在同一响应里订阅；断开不再中止运行 |

**帧**：`RunTrace` 给每帧编号（seq 从 1 起、无空洞），同一编号写进 `agent.run_event` 并交给订阅者。
SSE 的 `id:` 就是 seq，data 里加 `run_id`、`seq`、`ts`，其余字段不变。新增 `run_started`（第一帧）和
`run_finished`（`status`、`outcome`、`total_ms`、`rounds`、`tool_calls`），每次运行都以 `run_finished` + `done` 结束，
包括失败、取消和中断。设计里的 `round_started`、`usage` 两种帧留到后面再加。

**内存与 PG**：运行中及结束后 10 分钟内的帧从内存读，之后从 `agent.run_event` 读。
运行的所有者按 caller scope（`user-<id>-`）校验，别的账号看不到也停不了。

**限制**：同时最多 `agent.runs.max_concurrent`（默认 4）个运行，其余排队，排队时先发一帧
`stage: queue`；同一会话同时只允许一个运行。已经在线程里跑的工具停不下来，取消后结果直接丢弃。

**结束状态补充**：停止按钮记为 cancelled / user_cancelled；没经过 RunManager 的调用方（`run_agent`、评测、
诊断 CLI）关掉生成器仍记 client_closed。正常关闭服务时，进行中的运行先发 error 帧「服务重启，回答中断，可重试」，
再记为 interrupted / server_restart；非正常退出的，由下次启动的 `mark_interrupted` 补写同样的三帧。

**前端**：`AgentChat.jsx` 先创建运行再订阅；每条回答记住自己的 `runId`，断线后带 `after=<最后的 seq>` 重连，
60 秒内连不上才提示中断；页面刷新或切回对话时，未结束的回答从头重放。停止按钮调 cancel。
行业挖掘页的 AI 解读仍用兼容入口，停止或离开页面时调 cancel。

**验证**：`tests/harness/test_runs.py`（无订阅者跑完后从任意 seq 续播、订阅者离开不影响运行、单会话单运行、
并发上限排队、取消与排队中取消、关闭服务记 interrupted、从 PG 续播与归属校验、HTTP 接口与兼容入口）；
`tests/harness/test_run_trace.py` 增加经 RunManager 的完整运行；前端 `src/lib/http.test.js` 增加运行接口。

## 八、会话落库（2026-12-09，第一阶段第三步）

会话不再只活在进程内存里，服务重启后追问照样接得上上下文。

- **历史**：`harness/session.py` 的内存存储改为缓存。缓存里没有时（重启后、空闲 30 分钟被清掉后），从该会话最近 6 次
  已结束的运行重建：`agent.run` 的 input_text、final_text，加上新增的 `tools` 列（工具摘要 `[{name, args, ok, rows}]`，
  运行结束时写入），照旧以 system 消息注入工具记录。没有回答的运行（停止、失败）不进历史。
- **股票槽位**：存 `agent.session.stock_slots`（新表，按 session_id 一行，带 caller_scope），经后台写入线程异步写；
  读时缓存没有就查 PG。30 分钟 TTL 只决定缓存，不再决定上下文是否保留。
- **get_session_history**：改查 `agent.run`（只看本账号的运行，本地 CLI 看全部，可按关键词 ILIKE 过滤）；
  运行记录未就绪时退回扫描轨迹文件。
- **分层**：harness 经 `tools.agent_runs`（`session_turns` / `load_session_stocks` / `save_session_stocks` /
  `recent_runs` / `store_ready`）访问仓储，SQL 都在 `storage/repositories/agent_runs.py`。
- **阻塞**：读 PG 是同步的，循环里用 `asyncio.to_thread` 调 `session.get_messages` / `session.load` / `get_session_stocks`。
- **建表**：`ensure_agent_schema` 建 `agent.session`，并给已存在的 `agent.run` 补 `tools` 列（`AGENT_COLUMNS`）。

**验证**：`tests/harness/test_session_store.py`（从存储重建历史且只读一次、重启后追问保留前文、缓存过期后重读、
存储故障时按无历史处理、槽位带所有者写入并读回、历史工具按账号查询、运行保存工具摘要、写入线程合并同一会话的槽位）。

## 九、回放评测与门禁（2026-12-09，第一阶段第四步）

有了 span 和 blob，生产上的一次真实问答可以冻结成金标用例，原样重放。

**金标用例**（`evals/golden/*.json`，随仓库管理）：问题、当时注入的会话历史、断言（`tools_any` / `contains_any` /
`must_cite` …）、录制的工具结果（工具名 + 参数 + 原始返回）和录制的模型输出（按调用顺序，含 token）。
- `python -m evals.golden export --run <run_id> [--id 名字 --type 类型 --expect '{...}']`：冻结一次已结束的运行
- `python -m evals.golden record --cases`：真实跑一遍 `evals/agent_cases.py`（22 轮，多轮按顺序在同一会话），逐轮冻结，断言沿用
- `python -m evals.golden record --trajectories [--limit 36]`：把 `logs/trajectories/` 里的真实问题按会话重问一遍并冻结（断言需人工补；跳过 golden-/eval-/smoke- 会话）
- `python -m evals.golden record --runs 36`：同上，问题取自 `agent.run` 里最新的网页端提问（轨迹文件关闭后用这个）
- `python -m evals.golden refresh`：按 source_run_id 重新冻结全部用例（保留 id、类型、断言）

**三种模式**（`evals/replay.py`）：

| 模式 | 模型 | 工具 | 用途 |
|---|---|---|---|
| full | 按录制依次返回 | 按录制返回 | 零 token；`tests/evals/test_golden_full_replay.py` 让每条用例回放出录制时的回答 |
| tools | 真实调用 | 按（工具, 规范化参数）查录制 | 比较提示词、路由、模型、思考开关的改动；主力 |
| live | 真实调用 | 真实调用 | 发版前确认 |

工具调用按「工具实际收到的参数」匹配：去掉工具没声明的参数（注册表本来就会丢掉）、补上声明的默认值、
纯值列表不计顺序、字符串去首尾空白。录制只收 Agent 自己的模型调用，工具内部调用模型（如研报摘观点）的那几次随工具结果一起回放；
比较和评分用最后一轮的回答（即存进 agent.run 的 final_text），不含先前轮次被 replace 掉的过程话。
tools 模式下录制里没有的调用默认实时执行，用例标「部分实时」；`--strict` 改为返回「无录制」错误。full 模式下
当前代码要的模型调用比录制多时，用例标「录制不足」（ReplayDrift）。回放不写轨迹文件，运行记进 `agent.run`，
带 `eval_batch_id` 和 `replay_of`（源运行）。

**评分**：
- 硬断言：沿用 `run_agent_eval.check_turn`，加 `must_cite`
- 数字溯源率（`evals/scoring.py`）：回答里的数字（年份、≤12 的整数、日期和计数除外）能否在本次工具输出里找到，
  允许单位换算（元↔万/亿、比例↔%）和回答展示的四舍五入。模型自己算出的增速算不可溯源，所以这个指标用来比较两批，不单看绝对值
- LLM 评审（`evals/judge.py`，`--judge` 才调用）：qwen4-max，忠实度、完整性、引用规范、表达各 1–5 分，细则版本 judge-v1。
  按（细则版本, 用例, 问题, 回答）缓存；每次调用按实际 token 记账到 `evals/results/judge_ledger.json`
  （输入 10、输出 30、缓存 0.5 元/百万 token），本月花费到 `evals.judge.monthly_budget_yuan`（默认 200）后自动停用。
  `python -m evals.judge budget` 看本月花费；`python -m evals.judge calibrate` 与 `evals/golden/judge_labels.json`
  里的人工标注比对，每项相差不超过 1 分算一致，一致率 ≥ 80% 再用
- 效率：轮数、工具调用数、工具失败率、token、时延 p50/p95

**跑与比**：`python -m evals.run_replay run [--mode tools|full|live] [--judge] [--strict] [--only 类型,id]`
写 `evals/results/replay_<批次>.json`；`python -m evals.run_replay compare <基线.json> <候选.json>` 列出变好、变差、
不变的用例，出现以下任一情况退出码为 1（门禁不通过）：硬断言通过率下降；数字溯源率下降超过 2 个百分点；
每条用例 token 中位数上涨超过 15%。改了 harness/、prompts 或 config 的 agent 段，就跑一次 tools 回放再比。

**门禁跑 3 次（2026-12-11）**：同一批代码连跑两次单次回放，就有 5 条变好、5 条变差，波动大于门禁阈值。所以门禁用
`run --mode tools --repeat 3`：每条用例跑 3 次合成一行，硬断言记通过比例（`hard_pass`，过半算通过），数字溯源把 3 次的数字
合在一起算，token 与效率取中位数，评审只评第一次。通过率按 `hard_pass` 平均；单条用例只有 3 次里 2 次以上翻转才算变好或变差。
compare 发现某一批不足 3 次或两批次数不同会打「注意」。`ent_industry_profile` 的期望放宽为调用 resolve_stock 或
query_industry 任一即可（模型两种都会选）。

**验证**：`tests/evals/test_replay_eval.py`（全回放经真实循环复现录制且零 token、录制不足、工具回放的无录制与部分实时、
运行冻结成用例、数字溯源、must_cite、评审缓存与预算、评审输出无法解析、门禁三条规则、多次运行合并与门禁提示）。

**第一份基线（2026-12-10，42 条金标）**：全回放 42/42 复现；工具回放硬断言 100%，数字溯源 88.0%，每条 token 中位数 18899，
时延 p50 16.5 秒、p95 93.8 秒，30 条部分实时（模型这次选了和录制不同的工具参数）。报告在本机 `evals/results/`（不入库）。

## 十、收尾（2026-12-10，第一阶段第五步）

- 轨迹文件关闭：`config.yaml agent.trajectory.enabled: false`。运行的事件、span、输入输出都在 `agent.*` 表里，
  `logs/trajectories/` 不再新增；`get_session_history` 只在运行记录不可用时才退回读旧轨迹文件，录制真实问题改用 `record --runs`。
- 需要恢复时把开关改回 true 即可，两套记录互不依赖。

## 十一、财务结论评测（2026-12-14，`grade()` 待实现）

**系统设计**：`evals/fin_cases.py` 有 9 道报告期固定的题（单值、比较、趋势、亏损、不适用、未披露、更正）。标准答案抄自
巨潮公告原文并注明公告 ID，毛利率、赢家、差值和方向都由原始科目算出，不取自本库，所以库里的错数会表现为答错。
`evals/fin_grader.py` 提供解析函数（子句、数字、报告期、公司、表格事实），只读取、不判断；对错由 `grade()` 决定。
`run_agent` 的返回值新增 `tables`，按顺序给出用户看到的图表数据。

```powershell
python -m evals.run_fin_eval --record-only          # 真实提问，只保存回答
python -m evals.run_fin_eval --from <报告.json>     # 对保存的回答重新判分，不调模型
python -m evals.run_fin_eval [--only cmp] [--repeat 3] [--no-fast-lane]
```

`grade()` 未实现时，除 `--record-only` 外都会在调用模型前退出（退出码 2）。报告写到 `evals/results/fin_eval_*.json`。

**需求优化**（判分规则，`tests/evals/test_fin_grader.py` 每条规则至少一例）：

- 结果分三种：正确、错误、无法判断。能确认有错就是错误；该有的数字或结论没写，又没有错处，是无法判断。
- 数字写在正文或图表里都算；两处矛盾判错。比较题的「谁更高、差多少」必须写在正文里。
- 按显示的小数位允许四舍五入。库里毛利率存四位小数，二次舍入差出的末位也算对。
- 毛利率之差用百分点，写成 % 判错。元、万元、亿元可换算；亏损等价于负数，写成盈利判错。
- 附带其他报告期的正确数字不扣分；只答了其他报告期判错。
- 不适用或未披露的题，说明原因即正确，给出具体数值算编造。

**问题**

| 问题 | 根因 | 处理 | 状态 |
|---|---|---|---|
| 「茅台更高」和「五粮液更高」都能通过 `cmp_maotai_wly` | `check_turn` 只查工具名和关键词 | 新增本节评测 | `grade()` 待实现 |
| 五粮液 2025 年一季报营收答成 369.40 亿元，年报列示为 170.86 亿元 | 公司 2026-04-30 更正了一季报，`fin.income` 仍是更正前的行 | 题目标为已知问题，单独统计 | 数据待修复 |

**处理方案**：`grade()` 写好后先用 `--from` 对保存的回答判分，再人工抽查误判。`fin_maotai_undisclosed` 的标准答案
2026-12-31 到期，之后自动跳过，需更新题目。

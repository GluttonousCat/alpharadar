# 前端框架与主题设计文档

> Alpha Finance Radar 平台 · 整体前端架构 / 品牌 / 视觉主题
> 更新：2026-12-10

## 一、系统设计

### 1.1 技术栈与结构

- **React 19 + Vite 8**，无 TypeScript / 无路由库 / 无 UI 组件库 / 无状态管理库——纯手写 JSX + CSS（轻量可控）
- 折线图：lightweight-charts 5（问答结果日线序列）

```
web/src/
├── main.jsx            # 入口 → Root
├── Root.jsx            # 登录态判定: 有 token → Platform, 无 → Login
├── Login.jsx           # 登录/注册页 (../frontend/login.md)
├── Platform.jsx        # 主框架: 侧边导航 + 用户区 + hash 路由(智能对话/行情/量化/行业/研报/监控/用户)
├── chat/AgentChat.jsx       # Agent 问答 (chat.md)
├── Reports.jsx         # 研报中心 (reports.md)
├── ChainView.jsx       # 产业链页
├── market/             # 股票看板/60F图表/局部样式 (stock_dashboard.md)
├── UserAdmin.jsx       # 用户管理 (仅超级管理员)
├── monitor/Monitor.jsx         # 实时监控 (adminOnly)
├── platformApi.js      # 平台 API 客户端 (JWT + SSE)
├── lib/theme.js        # 画布图表读取主题变量 (token / chartChrome)
└── styles/             # 全局样式，按职责分层，由 main.jsx 依次引入
    ├── tokens.css      #   设计变量：颜色、圆角、阴影、动效 (唯一定义处)
    ├── base.css        #   重置、滚动条、颜色工具类、公共 keyframes
    ├── components.css  #   按钮/表格/徽章/弹层/加载态/对话组件等跨页复用件
    └── shell.css       #   登录页、侧边栏框架、页面头
```

页面专属样式与页面组件放在一起并由页面自己引入（随懒加载分包）：
`chat/chat.css`、`market/*.css`、`quant/*.css`、`reports/reports.css`、`chain/chain.css`、`monitor/monitor.css`、`styles/users.css`。
新样式只引用 `tokens.css` 的变量，不再写颜色字面量（阴影/遮罩的黑色除外）。


### 1.2 页面路由

hash 路由（`window.location.hash`）：`#chat`（默认）→ 智能对话；`#market` → 股票行情；`#quant` → 量化策略；`#chain` → 行业挖掘；`#reports` → 研报中心；实时监控/用户管理各有对应 hash 入口。刷新保持当前页。

对话、行情、研报、量化和行业在首次打开后保留当前页面状态及滚动位置。切回量化可继续编辑草稿，切回行业可继续查看选中的产业链及环节。退出登录时卸载，刷新后未保存的工作台编辑会丢失。

2026-11-12新增 `#market` 股票看板，普通研究员可用。首次nav直接从合法hash初始化，避免挂载effect将看板跳回chat。

### 1.3 请求层约定

- 所有请求自动附带 `Authorization: Bearer <token>`
- 401 分流：登录接口的 401 是「密码错误」正常展示；其他接口 401 清登录态 + `auth:expired` 事件 → Root 踢回登录页
- SSE（`chatStream`）：fetch + ReadableStream 手动解析

### 1.4 导航收起与展开

`Platform.jsx` 统一管理导航状态。展开宽 224px，收起为 64px 图标栏（宽度见 `tokens.css` 的 `--sidebar-w` / `--rail-w`）。
收起时隐藏品牌文字、菜单名称和用户详情，保留导航图标、头像、退出按钮；
图标入口保留中文`aria-label`和悬停提示，当前页带`aria-current`。
收起状态通过浏览器`localStorage`的`alpha:sidebar-collapsed`保存，存储不可用时仍可切换。
宽度不超过 700px 时使用 52px 图标栏，进出窄屏不改写桌面偏好；窄屏展开为浮层，点击遮罩、选择页面或在导航内按Escape即可收起。
折叠仅改变布局，不卸载当前页面，对话与流式输出继续保留；图表沿用ResizeObserver适配可用宽度。
平台布局及窄屏导航规则归`styles/shell.css`，不再由`chat.css`强制缩窄全局导航。

### 1.5 页面框架（2026-12-06 统一）

每个页面用同一套骨架，不再各写各的页头：

- `.page-frame`：统一页边距（`--page-x` 24px / `--page-y` 18px，窄屏 14px）与最大宽度 `--page-max`。
- `.page-head`：左侧 `h1`（24px，与侧边栏名称一致）+ 可选一行说明 `p`，右侧 `.page-actions` 放按钮/筛选。
- `.page-tabs`：页内分区标签（行情五个分区、量化的创作/报告、监控的三个视图）统一为下划线样式。
- 区块标题统一 15px；卡片、提示条、面板之间统一用 `--gap`（12px）。
- 表格统一为扁平带边框样式（`table.grid`），研报、用户、产业链成员、预测表共用；对话里的结果表由外层滚动框承担边框。
- 对话页历史栏 248px，顶栏 60px；页面标题不再带 "ALPHA FINANCE RADAR / …" 眉标。

## 二、品牌命名（本轮需求 2）

| 位置 | 文案 |
|------|------|
| 浏览器标题（index.html） | Alpha Finance Radar |
| 标签页图标、登录页、侧边栏与对话头像 | 共用 `web/src/assets/favicon.svg`，浅青柠底配深石墨色 A；构建时生成带内容哈希的图标 URL |
| 登录页主标题 | Alpha Finance Radar |
| 侧边栏品牌名 / 副名 | Alpha Finance Radar / Insight Engine |
| 问答页标题 | Alpha Radar · 智能对话 |
| 侧边栏研究入口 | 智能对话 / 股票行情 / 量化策略 / 行业挖掘 / 研报中心 |
| 行情页标题 | 股票行情 |
| 行业页标题 | 行业挖掘（当前以产业链分析为核心） |

命名逻辑：**Alpha**（超额收益）+ **Finance**（财务/金融域）+ **Radar**（雷达，呼应 Radar 扫描/发现意象）；副名 Insight Engine 表「洞察引擎」。改文案只需 grep 这几处字符串。

## 三、日间主题（2026-12-10）

全站使用日间主题。深石墨色侧栏用浅青柠底标出当前页面。工作区以浅灰绿衬托白色阅读区和图表，主要操作使用深松绿。行情与回测沿用红涨绿跌，机会类型继续使用蓝色上箭头和紫色方块。

### 3.1 色板

| CSS 变量 | 值 | 用途 |
|----------|-----|------|
| `--bg` → `--bg-5` | `#edf1ef` `#ffffff` `#f3f6f4` `#e5ebe8` `#d8e1dd` | 页面底 / 面板 / 控件与悬停 / 次级底色 / 强调块 |
| `--bg-sidebar` / `--nav-selected` | `#192624` / `#c1ed9e` | 导航底色与选中项底色 |
| `--nav-text` / `--nav-muted` | `#f5faf7` / `#bdcbc5` | 侧栏品牌与导航文字 |
| `--line` / `--border` / `--border-strong` | `#e8edea` / `#d9e2dd` / `#bccac4` | 行分隔线 / 常规边框 / 控件与强调边框 |
| `--text` / `--text-2` / `--text-dim` / `--text-faint` | `#162420` / `#35433f` / `#51605b` / `#586862` | 主文字 / 次级正文 / 说明 / 脚注 |
| `--accent` | `#24624f` | 选中态与焦点 |
| `--action` / `--accent-hover` | `#205a49` / `#174736` | 白字主按钮的常态与悬停底色 |
| `--accent-soft` / `--accent-strong` / `--accent-deep` | `#215e4b` / `#194f3e` / `#193e34` | 强调文字 / 选中文字 / 深色强调块 |
| `--accent-wash` / `--accent-tint` / `--accent-line` | 主色 5% / 10% / 30% 透明叠加 | 浅底 / 选中底 / 强调边框；选中行与吸顶单元格用不透明的 `--accent-tint-solid`（`#e1f0e6`） |
| `--up` / `--down` | `#bd283a` / `#007454` | 全站统一的红涨绿跌（`--mkt-*`、`--limit-*`、`--quant-*` 现为它们的别名） |
| `--danger` / `--success` | `#aa2736` / `#006747` | 系统状态：失败/错误、完成/命中（与行情涨跌语义分开） |
| `--gold` / `--violet` | `#814f08` / `#69409c` | 提醒与信号标记；次要分类（底部反转、研报类型） |
| `--series-blue` / `--series-teal` | `#235e99` / `#0b6b70` | 多序列图表和行情标记 |
| `--chart-*`、`--ma-*` | 见 tokens.css | 图表底色、网格、坐标轴、十字线；M13/M8/M21 均线 |

### 3.2 落地规则

- 配色集中在 `styles/tokens.css`。`lightweight-charts` 画布取不到 CSS 变量，由 `lib/theme.js` 的 `token()` / `chartChrome()` 在运行时读取；
  更新画布和数据系列的变量时，同步修改 `lib/theme.js` 中的 `FALLBACK`。两者的一致性由 `lib/theme.test.js` 校验。
- SVG 图表（`chat/ResultChart.jsx`、`market/SignalTracking.jsx`）用 class 取色，不写字面量。
- 走势图标记（`market/opportunities.js`）和问答折线系列（`chat/resultData.js`）从 `FALLBACK` 取色。
- 趋势筛选的非 ST 市场广度与候选摘要共用白底，按列对齐当日和最近 60F 的百分比。盘中观察在行情内容宽度达到 1000px 时，另用同一尺度的短条辅助比较两项上涨占比。
- 徽章用语义变体：`badge`（中性）、`badge accent`、`badge success`、`badge warn`、`badge danger`、`badge violet`。
- 侧边栏用浅青柠底、加粗文字和图标描边标识当前页，并设置 `aria-current="page"`；`prefers-reduced-motion` 下全站动画降为瞬时。

## 四、历史问题与处理记录

| 问题 | 根因 | 处理方案 | 状态 |
|------|------|---------|------|
| 研报表头与页面背景难以区分 | 研报局部样式移除了共享表格的外框和表头底线 | 恢复浅色表头，用较深的细线标出表格轮廓和表头下沿，行间分隔线保持更浅 | 2026-12-10 修复 |
| 导航、筛选和数据区层次不清 | 大面积白底，控件与数据区使用相近描边 | 侧栏改用深色，降低筛选控件的边框对比，研报状态用圆点和文字表示 | 2026-12-10 调整 |
| 浅色底上提问文字和低柱数值难辨 | 部分文字继承白字或依赖深色背景 | 提问与柱状图标签使用深色文字，新增正文、图例和按钮的对比度测试 | 2026-12-10 修复 |
| 品牌被截断，白字按钮偏淡，切页丢失工作进度 | 导航可用宽度不足，按钮与焦点共色，量化和行业离开即卸载 | 重排品牌区，独立设置按钮底色，按登录页面保留工作区 | 2026-12-10 修复 |
| 品牌与常驻导航挤占对话空间 | 固定216px侧栏且窄屏折叠样式散在对话CSS | 2026-11-13增加可记忆的64px图标侧栏及始终可见的展开按钮，窄屏支持浮层，平台统一管理布局 | ✅ 已修复 |
| 入口名称与用户使用习惯不一致 | Agent偏技术命名，股票看板/产业链限制模块表达范围 | 2026-11-13统一导航及页面标题为智能对话/股票行情/行业挖掘，保留原hash与领域业务名 | ✅ 已修复 |
| 区间看板「加载失败: 未登录」 | 看板用旧 `api.js` 裸 fetch 不带 token，被全局鉴权中间件 401 | `api.js` 重写为带 JWT + 401 跳登录 | ✅ 已修复 |
| 品牌名「智能投研助手/财务 Agent 平台」过时 | 初版命名 | 全站更名 Alpha Finance Radar（本节二） | ✅ 本轮 |
| 蓝灰暗色主题与新品牌调性不符 | 初版默认配色 | 深黑+暗棕主题（2026-12-06 改为深色科技蓝） | ✅ 已替换 |
| 研报中心副标题冗余（功能说明堆砌） | 初版文案 | 移除副标题，仅保留页面标题 | ✅ 本轮 |
| 需要桌面双击启动平台（非打开浏览器） | 初版快捷方式指向 URL | 桌面快捷方式 → `start_platform.bat`：未运行则拉起服务（窗口内实时日志）+6s 后自动开浏览器；已在运行则直接开页面。bat 全 ASCII（中文 GBK 断句坑）；日志同时写 `logs\server.log` | ✅ 本轮 |
| 导航需按角色分级（区间看板/用户管理 admin 专属） | 初版导航无权限概念 | NAV 项加 `adminOnly`：非 admin 置灰 🔒；新增 UserAdmin 页（角色切换）；hash 直达回落 | ✅ 本轮 |
| 颜色散落、图表与样式表需手工同步 | 约 400 个手调颜色字面量分布在 9 个样式表与图表代码 | 2026-12-06 拆分 index.css 为 styles/ 分层，颜色收敛为变量，图表运行时读变量并有测试守护 | ✅ 已修复 |
| 用户管理仅超级管理员可见 | 所有 admin 均可管理用户过宽 | NAV 加 `superOnly`（非超管不渲染该项）+ API `_require_super`；区间看板维持 admin 可见 | ✅ 本轮 |

2026-11-17历史问题与处理：静态导入所有业务导致入口包含未使用的图表；改为会话hook独立、
页面lazy/Suspense与FeatureBoundary隔离，绘图与纯数据模块分开。JSON/SSE/下载共用http鉴权，旧API出口兼容。

## 五、构建与部署

2026-12-10 使用隔离的 Chrome 和合成数据检查 320、390、720、1024、1366、1440px 布局。1366 × 768 下首只候选由约 735px 提前到 478px，390 × 844 下从约 1099px 提前到 684px。调整日间版侧栏与表单后，白字主按钮常态与悬停对比度分别约 8.01∶1、10.55∶1。研报和行业弹窗共用原生模态行为，验证了键盘打开、焦点循环、关闭后回到原控件。

2026-11-13：三个研究入口及对应页面名称已统一；前端构建、lint（保留6项既有告警）、分层检查及边界测试通过。
同日完成侧栏收起/展开与窄屏样式收敛；前端构建、lint和分层检查通过，边界测试1项通过，
主服务首页、最新JS/CSS均200，已核对部署资源包含切换按钮、持久化键和收起布局规则。

```bash
cd web && npm run build     # 产物 → web/dist
# 后端 app.py 自动托管 dist: / → index.html, /assets → 静态资源
# 改前端后必须重新 build（uvicorn 不热载 dist）
```

开发模式：`npm run dev`（Vite 代理 /api → 127.0.0.1:9001）。

2026-11-17：入口JS由498.10KB降至200.53KB，图表库在需要时加载；25项前端测试、构建和lint零告警通过。
浏览器覆盖四个主要入口、hash直达、会话恢复及390px无溢出；687项Python测试通过。

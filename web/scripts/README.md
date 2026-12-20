# 前端验收脚本

更新：2026-12-20。以下命令均在 `web` 目录执行；不新增 npm 依赖，不自动启动、重启或部署服务。

| 脚本 | 用途 | 前置条件 | 产物（仓库相对路径） |
| --- | --- | --- | --- |
| `web/scripts/chat-acceptance.mjs` | 隔离对话验收；浏览器内 mock 全部 API，覆盖流式、队列、布局和异常断言 | 已运行的本地前端；不需要真实账号 | `output/chat-verification/` 内 JSON 与截图 |
| `web/scripts/pages-acceptance.mjs` | M1-B 行情与行业隔离验收；覆盖空态、追问、时点及三档宽度，漏 mock 即失败 | 已运行的本地前端；不需要真实账号 | `output/pages-verification/` 内 browser-results.json 与截图 |
| `web/scripts/recovery-acceptance.mjs` | B11 断网、超时、重试、401 与存储恢复；四档布局、键盘和原交接契约 | 本地前端 5175；已有 Playwright 与 Edge；全部 API 隔离 mock | `output/b11-verification/<run-id>/` 内 JSON、截图和控制台记录 |
| `web/scripts/tables-acceptance.mjs` | B8 六张表和排除表四档对照，含键盘与剪贴板模拟 | 本地前端 5176，已有 Playwright 与 Edge | `output/b8-verification/<run-id>/` 内 JSON、控制台记录和截图 |
| `web/scripts/responsive-acceptance.mjs` | B10 七页四档，比较修补前后尺寸、焦点顺序和桌面截图 | 本地 Vite 5176，已有 Playwright 与 Edge | `output/b10-verification/<run-id>/` 内 JSON 与 PNG |
| `web/scripts/smoke-pages.mjs` | 真实后端七页首屏只读冒烟；逐页建立独立标签页，以冷加载时间建立基线 | 已运行的本地后端托管页面，或已将 API 代理到该后端的本地 Vite；有效会话 | `output/smoke/pages.json`、`output/smoke/run.json` |

## Playwright 定位与启动

五个隔离验收脚本都使用 `createRequire(import.meta.url)`，然后执行
`require(process.env.PLAYWRIGHT_MODULE || 'playwright')`；均通过
`chromium.launch({ channel: 'msedge', headless: true })` 启动本机 Edge。
因此需要已有 Playwright 包和已安装的 Microsoft Edge，无需下载浏览器或修改 `web/package.json`。

先尝试默认解析（在 `web` 目录）：

```powershell
node --input-type=module -e "import {createRequire} from 'node:module'; const r=createRequire(new URL('./scripts/chat-acceptance.mjs', import.meta.url)); console.log(r.resolve('playwright'))"
```

默认解析失败时，定位本机已有的包目录，将其绝对路径设为 `PLAYWRIGHT_MODULE`。
本轮实际解析成功的位置为 Codex 本机运行时目录下
`dependencies/node/node_modules/playwright/index.js`，不是项目依赖。
本机可用以下方式定位并核实；其它机器需改为自己的已有目录，不能假定此运行时永远存在：

```powershell
$env:PLAYWRIGHT_MODULE = Join-Path $env:USERPROFILE '.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright'
node --input-type=module -e "import {createRequire} from 'node:module'; const r=createRequire(new URL('./scripts/chat-acceptance.mjs', import.meta.url)); console.log(r.resolve(process.env.PLAYWRIGHT_MODULE || 'playwright'))"
```

不要运行 npm install 来补 Playwright；找不到已有运行时或 Edge 时应报告环境未就绪。

## 隔离验收

在已有本地前端上执行；若需要自行启动开发前端，可另开终端在 `web` 执行
`npm.cmd run dev -- --host 127.0.0.1`。开发服务不是部署。

```powershell
$env:CHAT_TEST_URL = 'http://127.0.0.1:5173' # 可选，默认此地址
node scripts/chat-acceptance.mjs
```

该脚本必须从 `web` 运行，产物路径依赖当前目录。退出码 0 表示全部断言通过；非 0
表示环境、断言或浏览器异常，通常为 1。此脚本没有“缺凭据退出 2”的约定。
mock 结果不能证明真实接口、模型、权限或数据正确。

## B8 表格隔离验收

在 web 目录单独启动仅监听本机的开发前端，另一个终端按上文定位已有 Playwright，再从 web 执行验收。

```powershell
npm.cmd run dev -- --host 127.0.0.1 --port 5176 --strictPort
# 验收终端
node scripts/tables-acceptance.mjs
```

固定使用 5176，拦截真实 API 与外网请求，直接挂载源组件并模拟剪贴板。未安装 Playwright、浏览器启动失败、漏 mock、控制台错误或断言异常都会返回非零。每次独立保存 `browser-results.json` 和 24 张截图。表格通过 Tab 往返、Enter 复制、Space 模拟拒绝及恢复复制检查。隐藏列由脚本临时设置，核对 TSV 后恢复。另检查空表、展开成员追问、取消角色确认和横滚时首列位置。

排除范围沿用 B9 夹具，四档各采集 12 个场景、22 个表实例，包括涨停各池、四张监控表及量化嵌套明细。逐表、父容器、行和单元格记录 15 项计算样式，按宽度对照 B8 编辑前保存的摘要。原始基线见 `output/b8-verification/2026-12-20T08-13-34-365Z/browser-results.json` 中的 `excluded`，脚本内置四个摘要，可在没有该文件时独立复验。若浏览器版本或主题导致差异，先核对原始样式，不能直接以新结果替换基线。B9 脚本和全部可访问性检查保持原样。

## M1-B 行情与行业隔离验收

仅启动前端，所有 `/api` fetch 在全新浏览器 context 内用固定夹具响应；路由层再次拦截绕过 mock 的 API 和外部网络，未知请求计入失败。脚本只接受本地地址，不读取 .env、真实账号或现存浏览器会话，不运行 smoke-pages。

```powershell
# 单独终端启动前端（或使用已经运行的本地前端）
npm.cmd run dev -- --host 127.0.0.1 --port 5174 --strictPort
# 验收终端，以下变量仅影响当前进程
$env:PLAYWRIGHT_MODULE = Join-Path $env:USERPROFILE '.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright'
$env:PAGES_TEST_URL = 'http://127.0.0.1:5174' # 可选，默认此地址
node scripts/pages-acceptance.mjs
```

退出 0 表示全部断言通过，非 0 为失败；JSON 保留实际文案、请求计数、三档 document 和页面容器尺寸、成员内部滚动尺寸及浏览器错误。截图包含空态、详情首屏、术语行和展开成员表；页面内容在 main 内滚动，术语行另滚到可视区域截图。

脚本同时采集 window.error，避免 Vite 处理事件后 pageerror 未触发而漏记。`ResizeObserver loop completed with undelivered notifications.` 单列在 resizeNotifications，不计作 console.error 失败；其它 window.error 均导致失败。本次最后一轮记录到 3 条该通知，console.error / pageerror 与漏 mock 均为 0，故退出 0 不代表无任何布局通知。通知根因尚未定位，不在本批改动图表实现，作为残留风险记录。

覆盖四种空态、503 后立即一次 freshness、原重试按钮；追问写入和事件/hash 跳转，以及写入抛错后的可见提示与关闭；行业有日期、无日期、不同成员期间及部分缺失；390 / 700 / 1055 下页面无横向溢出，390 成员表内部可滚动且首列固定。700 表格能放下时不要求产生横滚。时点夹具只验证前端契约，当前真实接口没有相关字段。

2026-12-18 B11 裁定：上述存储写入失败场景现在要求保留 #market、不派发 chat:pending、出现 role=alert 且无未捕获异常。其余场景逐字保留，断言调用总数由 69 增为 71；精确差异保存在 `output/b11-verification/pages-acceptance.patch`。ResizeObserver 通知继续按原脚本单列，不把它当作存储异常或删除原记录。

## B11 错误与恢复隔离验收

```powershell
# 独立终端，仅本地开发前端
npm.cmd run dev -- --host 127.0.0.1 --port 5175 --strictPort
# 验收终端
$env:PLAYWRIGHT_MODULE = Join-Path $env:USERPROFILE '.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright'
$env:RECOVERY_TEST_URL = 'http://127.0.0.1:5175' # 默认值，可省略
node scripts/recovery-acceptance.mjs
# 在 PowerShell 包装命令/CI 中需保留原生退出码
exit $LASTEXITCODE
```

退出码：0=全部断言通过；1=断言失败、漏 mock、浏览器异常或英文网络错误泄漏；2=前端未运行、缺少已有 Playwright 或 Edge 等环境未就绪。不能把 2 当作通过。本轮以未启动的 5176 端口实测得到 2；没有卸载依赖或浏览器来模拟缺包。

每次创建全新的浏览器 context，使用合成账户，不读取 .env、凭据或真实浏览器会话。所有 API 在 fetch 层明确 mock，浏览器路由层拦截绕过 mock 的 API 和外部地址。四类故障：断网、响应头超时、401、Storage 拒绝。断网使用 navigator.onLine、online/offline 事件和 API TypeError；静态资源仍可加载，不能据此宣称物理断网或离线首次加载通过。

响应头边界用浏览器虚拟时钟分别推进至 29999/30000、119999/120000ms，断言之前未完成、到点标记 timeout 且不重试；成功响应头后的 JSON/SSE 正文跨越窗口仍可继续。重试记录白名单失败时最多 2 次，排除路由、POST、非指定状态和取消时只有 1 次。下载正文错误也必须为中文。

真实组件覆盖：401 后同账户重登恢复已保存历史/草稿，存储禁用时只恢复内存草稿且请求携带内存认证，换账户看不到原内容，无 anonymous 写入；所有交接写失败均不导航、不改 hash、不派发事件，中文 alert 使用原类和 danger，13–14px；读/删失败 pending 留存且不自动消费。七条成功交接的原键、事件和 hash 单独检查。键盘使用真实 Tab、Enter/Space；.btn 按已有阴影焦点环验证，不要求改成 outline。

390/700/1055/1440 检查 document scrollWidth===clientWidth；断网条与行情浮动提示出现前后内容坐标不变（扣除用户操作的滚动距离），对话框无越界/遮挡。B11 新增关闭按钮四档实测 44px，未改变全局按钮、既有表格或断点。reduced-motion 下断网条无动画。每档截图及 console/window.error/unhandledrejection 记录随 JSON 保存；ResizeObserver 通知独立记录，与旧 pages 的分类一致。

2026-12-18 最终 recovery 运行：退出 0，45 项检查、36 次布局观测、36 张截图，errors/unmocked/resizeNotifications 均为 0。产物：`output/b11-verification/2026-12-18T11-35-24-588Z/`。调试失败轮次保留在相邻时间目录，不与最终通过轮混用。

同轮 `npm.cmd test` 176/176、lint 无诊断、build 成功，旧 chat/pages 退出 0；分层检查通过，边界测试 6/6。pytest 初次因旧 tmp/cache 目录权限出现 setup errors，后用独立项目内 `--basetemp output/b11-verification/pytest-round2 -o cache_dir=output/b11-verification/pytest-cache` 通过；本次进程 TMPDIR/TEMP/TMP 均指向项目内目录且已用 tempfile.gettempdir() 确认。

最终 chat 复跑有一次原 B4 `earlierRunAnchor`「旧运行晚到文本」断言失败（exit 1），随后从 web 单独串行全量复跑 exit 0、32 条记录、errors=[]；没有改脚本或对话源码。失败与串行日志分别为 `output/b11-verification/round2-chat-intermittent-failure.log`、`round2-chat-serial.log`。仍有验收时序波动风险，不能将复跑通过写成已修复。pages 最终 exit 0，errors/unmocked=[]，原分类继续单列 3 条 ResizeObserver 通知。一次从根目录误启动 chat 的命令曾在相对输出目录 mkdir 时 EPERM、未进入验收，之后已纠正执行目录。

第一轮未执行真实后端、生产数据、读屏软件或物理触屏验证。第一轮范围和恢复边界见 `docs/frontend/framework_theme.md`。第二轮流式重试见下文，两轮均不跨 401 缓存生成内容。

### B11 第二轮流式恢复（2026-12-20）

沿用上面的 `node scripts/recovery-acceptance.mjs`。保留原 45 项检查，另测三种操作各四种故障，以及研报后台关闭后的刷新。使用内存 ReadableStream 和真实 SSE 解析器，先收到部分内容，再分别模拟在线读取失败、离线读取失败、服务端错误和缺少 done 的 EOF。服务端错误场景故意让旧流在重试后继续投递，核对旧正文、数据、错误和 done 都被忽略。EOF 场景再让一次重试在输出前失败，检查旧内容仍可读。

脚本在内存比对生成请求的路径、方法与参数，每次手动重试只允许增加一次生成请求。锻造需先确认覆盖，核对共享模板后未授权替换，保存请求为零。四档宽度逐一检查内容保留、页面宽度、按钮可见性和高度、提示字号和颜色及减少动效设置。用 Tab、Enter、空格和指针触发，检查焦点环与重试后的焦点位置。

本次 recovery 退出 0，58 项检查、84 次布局观测、84 张截图。新增流式场景共 48 次布局观测，按钮均为 44px。errors、unmocked、resizeNotifications 均为 0。控制台和结果见 `output/b11-verification/2026-12-20T08-05-22-545Z/browser-results.json`，截图在同目录。未实测物理断网、读屏软件、触屏设备、真实后端与模型。

2026-12-18 本次运行：退出 0，console error 与漏 mock 请求均为 0；三个页面场景的 document scrollWidth/clientWidth 均为 390/390、700/700、1055/1055。成员区域 390px 为 615/336，可滚动到 100；700px 为 646/646。未触发 CSS 修补。全部单测 140 项通过，lint 无诊断，build 成功。完整证据见本地 output/pages-verification/browser-results.json。

同次设置 CHAT_TEST_URL 指向上述本地前端，全量运行原 chat-acceptance.mjs，退出 0；原脚本 pageerror / console 采集与 React key 警告为空，未修改该脚本或对话页源码；这不能排除 Vite 处理的 ResizeObserver 通知。

## B9 表格可访问性隔离验收（2026-12-18）

在上述本地 Vite 服务上设置已有 `PLAYWRIGHT_MODULE`，执行 `node scripts/pages-acceptance.mjs`。
现已移除 `B9_BASELINE` 模式及宽松分支；正常命令同时执行原有 M1-B 断言与 B9 严格断言。

`accessibility()` 在剥离应用入口的 Vite 文档内挂载真实源码组件，mock `platformApi` 方法和浏览器本地历史；
未知方法、绕过 mock 的 API、外部请求、console.error 与 window.error 均导致失败。
Monitor 的流是内存回调，量化仅返回合成任务及报告；不访问真实后端、数据库或用户会话。
全部使用真实组件，无等价 HTML 片段；lightweight-charts 的私有 canvas 布局表不计作源数据表。

JSON 的 `accessibility` 返回两处按钮 Enter/Space 的动作次数、选中态、2px solid 焦点轮廓、
Esc 恢复、指针行点击与 details 隔离；各表名称及 scope、各滚动区 region/名称/tabIndex、
正反向 Tab 序列和边界退出、窄屏方向键滚动值，以及三种会话圆点名称。
Chromium 日期输入内部有分段焦点，另记 `nativeDateSegments`，不将其混作重复自定义入口。对话原有“回到最新”按钮会随 Tab 引起的消息区滚动出现/消失，单列 `dynamicControls` 并检查每个方向不重复。

本次 17 个场景、31 次表格实例观测、30 次滚动区观测通过；Tab 按场景累计 165 个 DOM 焦点入口，
12 个有实际横向溢出的区域通过 ArrowRight 滚动。研报及跟踪按钮 Enter/Space 均各动作 1 次，
details 引发选择 0 次。三档宽度为 390/700/1055；原有断言保持通过。
本次另用修改前源码的内存 Vite 替身采集同夹具视觉参照，仅作视觉比较，不作可访问性验收；
`output/b9-verification/visual-comparison.json` 记录 51 组表格计算样式比对，差异 0，
覆盖对齐、斑马背景、sticky、滚动区限高、字号及内边距。页面截图与完整断言见
`output/pages-verification/`；语义测试不等同于读屏验收。

本次 `npm.cmd test` 140/140、lint 无诊断、build 成功；原 `chat-acceptance.mjs` 退出 0，32 条结果记录。
读屏软件与物理触屏：**未执行**。原 chat 脚本的窄屏与触控目标尺寸断言不代表物理触屏实测。
运行监控失败圆点原有 `.error` 内边距样式冲突保持原样，后续需在视觉任务中处理；
本次原页面验收记录到 3 条 ResizeObserver 通知并另列，不能以 console.error 为 0 宣称完全无布局通知。

附加静态分层验证：`python -m workflows.diagnostics.check_boundaries` 通过。
`python -m pytest --noconftest tests/test_boundaries.py` 首次因既有临时目录权限问题得到 3 passed / 3 errors；
改用本批新建的独立临时目录后，以 `--noconftest -p no:cacheprovider --basetemp <本批独立目录>` 复跑，
6 passed，1 条因禁用缓存插件而产生的 `cache_dir` 配置警告。TMPDIR/TEMP/TMP 仅在该进程指向本批目录，
并用 tempfile.gettempdir() 确认；不修改系统环境或旧临时目录。`--noconftest` 用于隔离会导入后台配置的无关全局夹具，
本文件的 6 项均是 AST/文件级检查，不加载 .env 或业务服务。

## B10 响应式基线（2026-12-20）

### 系统设计

在 web 下启动仅监听本机的 Vite。脚本默认使用 5176，可通过 `RESPONSIVE_TEST_URL` 指定其它本机端口。
每组使用独立 Edge 上下文、固定时间、合成管理员及只读模拟数据。移除入口脚本后挂载真实 Platform 和懒加载页面，
未知方法、外部地址、API 请求、非 GET 请求及浏览器错误均导致失败。ResizeObserver 通知单列。

### 需求优化

四档宽度为 390、700、1055、1440，高度为 900。检查文档和 main 的横向溢出。前两档测控件边界框，
两边均须至少 44 CSS 像素。桌面记录小目标数，比较在线首屏 PNG。各档另测离线提示遮挡、实际 Tab 序列、
焦点环和减少动态效果。窄屏还测抽屉、Esc 回焦及对话历史。监控另开日志，行业展开成员并在横溢时按右键。

### 问题

热更新会给入口附加时间戳。脚本只移除已识别的应用入口，无法识别即停止加载该组。
相同工作区的截图也可能受页面进入效果和浏览器合成影响，比较时固定浏览器、时间、视口和夹具。

### 处理方案

```powershell
# 在 web 下启动独立前端，不读取环境文件，不代理后台。源码变更后重启此服务。
node --input-type=module -e "import {createServer} from 'vite'; import react from '@vitejs/plugin-react'; const s=await createServer({configFile:false,envDir:false,plugins:[react()],server:{host:'127.0.0.1',port:5176,strictPort:true,hmr:false,watch:null}}); await s.listen(); s.printUrls()"
# 另一个 web 终端按上文设置 PLAYWRIGHT_MODULE
node scripts/responsive-acceptance.mjs --baseline
# 修补并重启前端后
node scripts/responsive-acceptance.mjs --page=users
node scripts/responsive-acceptance.mjs
```

仅在修补前运行 `--baseline`。成功采集 28 组才写入 baseline.json，已知尺寸或遮挡问题保留在记录里。
普通模式自动选择最新完整基线，找不到就失败。单页模式使用 users、monitor、chain、reports、quant、market、chat。
browser-results.json 记录参照目录、测量结果、失败和异常。smallCount 为首屏及各附加区域的小目标观测次数之和。
截图期间冻结过渡及动画，动效检查读取页面自身的样式。不要在修补后用当前页面重录基线来消除差异。

### 验证记录

本次连续两轮 28 组均通过，14 张桌面在线首屏 PNG 哈希一致，窄屏 384 个控件观测均达标。
首次 PNG 比对在边缘像素上有差异，统一采用软件光栅化并禁用局部重绘后重新对照。
目录、逐页数量及验证限制见[框架文档的 B10 记录](../../docs/frontend/framework_theme.md#b10-响应式基线2026-12-20)。

## 真实后端只读冒烟

`RADAR_BASE_URL` 默认 `http://127.0.0.1:9001`，只接受本地根地址（localhost、127.0.0.1、[::1]）；
不得含账号密码、路径、查询串或 hash。Vite 地址仅在已代理真实 API 时适用。
脚本不读取项目配置或密钥文件，不借用浏览器已有登录态。

| 环境变量 / 参数 | 含义 |
| --- | --- |
| `PLAYWRIGHT_MODULE` | 已安装 Playwright 包目录；未设置时按包名解析 |
| `RADAR_BASE_URL` | 本地真实服务或代理前端的根地址 |
| `RADAR_TOKEN` | 第一优先级会话来源；从当前进程环境获取，不在命令中粘贴真实值 |
| `RADAR_USER`、`RADAR_PASS` | 前两种来源均无 token 时才用于登录；必须同时提供 |
| `--save-session` | 显式选择保存会话，默认不保存 |
| `CHAT_TEST_URL` | 仅用于隔离验收，不影响真实冒烟 |

会话来源依次为 `RADAR_TOKEN` → `output/smoke/session.json` 的 `token` 字段 →
账号密码登录（`POST /api/auth/login`）。用 `/api/auth/me` 核实实际角色，绝不解码 JWT 来推测权限。
已有 token 失效时不会静默退回密码重登。任意 401 会删除保存的 session 文件，并提示重新登录。

```powershell
# 凭据已由调用者安全注入当前进程环境；不要把真实值写在命令历史或仓库里。
$env:RADAR_BASE_URL = 'http://127.0.0.1:9001'
node scripts/smoke-pages.mjs
# 仅当确实需要在本机保留会话时：
node scripts/smoke-pages.mjs --save-session
```

仅 `--save-session` 会把 token 写入已忽略的 `output/smoke/session.json`，这是凭据文件，
不要分享或提交。写入 mode=0600，并尝试 chmod；Windows 下不能保证这等同于收紧 NTFS ACL，
调用者应自行核实用户级访问权限。其它产物及控制台不保存凭据、响应正文、原始错误文本或调用栈。
不要启用 Playwright 的 DEBUG、trace 或网络日志采集来运行带真实凭据的脚本。

七页依次为 chat、reports、chain、market、quant、monitor、users。monitor 要求 `role=admin`；
users 还要求 `is_super_admin=true`。权限不足项 `skipped=true`，附原因，不计失败；
超级管理员的 `role` 仍记录后端返回的 `admin`，另在 run 中记录 `isSuperAdmin`。

每页全新标签页、空白隔离上下文，仅注入 `aiass_token` / `aiass_user`。
只导航 hash、等待和读取，不点任何操作按钮；禁下载、跨域请求及所有浏览器写请求。
唯一浏览器 POST 例外是现有监控只读订阅 `/api/monitor/stream`（见 `api/monitor_api.py`），
另有 Node 端按需登录。拦截任何不被允许的请求也记失败。

| 页面 | 稳定标记（需可见且无错误提示） |
| --- | --- |
| chat | `.chat-workspace` 内名为“输入研究问题”的 textarea |
| reports | `.reports-page` 内已结束加载的 `.report-table` 或明确空态 `.report-message` |
| chain | `.chain-page` 内计算完成的 `.chain-grid` 或“暂无可用的产业链模板” |
| market | `.trend-board` 内 `.trend-overview` 或非 busy 的 `.limit-board`；适配账号首屏差异 |
| quant | `.quant-page` 内工作台 `.quant-definition`；只检查默认“创作策略”首屏 |
| monitor | `.monitor` 内首帧数据对应的 `.mon-lamps`；连接中不算完成 |
| users | `.page-frame` 内加载完成的 `.user-grid` |

单页上限 30 秒，从导航到稳定标记为 `firstContentMs`；再短暂观察最多 500ms 的首屏错误。
不用 networkidle（监控是长连接）。异常页继续后续页面；总上限五分钟，超时保存已获得状态并退出。
不检查其它子标签、图表完整数据、写操作、真实模型回复或热切页缓存性能。

`pages.json` 是七项数组，每项包含 page、role、loaded、firstContentMs（失败/跳过为 null）、
consoleErrors、badRequests（url 仅保留脱敏路径及 status；403 附权限说明）、
emptyHint（detected 及首条可见空态文本的前 120 字 sample）、skipped 以及必要的 reason。
consoleErrors 只保留错误类别，避免应用异常文本泄密。run 记录运行起止时间、基址、角色、超时及结果。
比较基线时需使用相同账号权限、服务版本、数据快照和机器；loaded 只表示首屏稳定，不表示业务结论正确。

退出码：0=全部有权限页面加载且无失败条件；1=任意页面未加载、console.error/pageerror、5xx、
只读拦截或运行异常；2=缺凭据、鉴权 4xx 或运行前配置无效。页面 4xx 记录但不单独判失败；
若其同时导致页面未加载或 console.error，仍按这些条件退出 1。
无凭据时在载入 Playwright 和创建输出目录之前退出，不新建 pages.json；旧产物不会自动删除，需核对 run 时间。

## 模块文档

行业挖掘见 `docs/frontend/chain.md`，量化前端见 `docs/frontend/quant.md`，用户管理见
`docs/frontend/users.md`，对话渲染与历史验收见 `docs/frontend/chat.md`。本批次限定修改范围，未修改总文档索引。

## 本次自测（2026-12-18）

| 命令 / 检查 | 实际结果 |
| --- | --- |
| web 下 `node scripts/smoke-pages.mjs`（无凭据、无 session） | 退出 2，中文提示缺少凭据；未生成 pages.json |
| 解析已有 Playwright 并无头启动 Edge | 成功，未安装依赖 |
| 根目录 `node output/smoke/selftest.mjs` | 本地 HTTP/DOM 夹具三场景通过：普通用户 5 页加载、2 页跳过；混合超时/503/console error 后继续；拦截写请求与 401 删除会话。结果见 `output/smoke/selftest/results.json` |
| web 下 `npm.cmd test` | 退出 0，111 passed / 0 failed |
| web 下 `npm.cmd run lint` | 退出 0，无诊断 |
| web 下 `npm.cmd run build` | 退出 0，114 modules；未部署 |

自测文件和模拟结果仅保留在已忽略的 `output/smoke/`，模拟 pages/run 已改名归档于 selftest 子目录，
不占用真实基线的 pages.json/run.json。夹具只测试脚本流程与错误处理，不代替真实 React 页面。
本机未注入账号凭据，无保存会话，因此真实后端七页验收未执行；五分钟硬超时、真实 NTFS ACL、
跨浏览器、后端重启后的登录失效也未实测。隔离对话脚本本次未重跑，未修改其断言。

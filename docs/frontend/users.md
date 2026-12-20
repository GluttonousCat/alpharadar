# 用户管理前端

更新：2026-12-18。入口 `#users`；以工作区当前代码为准，保留既有未提交工作。

## 一、系统设计

`web/src/Platform.jsx` 仅在 `role=admin` 且 `is_super_admin=true` 时显示用户管理导航，
不足权限直接访问 hash 会回到对话。`web/src/UserAdmin.jsx` 懒加载且不保活，进入时读取账号列表。
前端通过 `web/src/platformApi.js` 的 listUsers 获取 `/api/auth/users`，
显示 ID、用户名、角色、启用状态、最后登录、注册时间和操作列。

`api/auth_api.py` 的列表与角色修改整组使用超级管理员依赖；`api/deps.py` 通过实时账号角色核验身份，
权限不是仅靠前端导航或 token 内缓存角色。超级管理员是 admin 账号的额外身份标记，不是第三种 role 字符串。
通用 HTTP 行为见 `web/src/lib/http.js`：localStorage 使用 aiass_token / aiass_user，
401 清除会话并广播 auth:expired。认证设计见 `docs/frontend/login.md`。

## 二、需求优化

页面提供只读刷新及管理员/普通用户切换；变更先用 `web/src/components/useConfirm.jsx` 确认。
进行变更时按钮锁定，失败在对应行展示；成功后重新读列表。当前账号显示“当前账号”，不提供自降权按钮，
后端也限制自改角色。更改密码位于平台壳层的 `web/src/components/ChangePasswordDialog.jsx`，不是列表功能。

## 三、问题

| 历史问题与处理记录 | 根因与现状 |
| --- | --- |
| B9 用户表无法通过键盘进入滚动区，表头未声明范围 | 复用“用户管理”标题命名原 table-wrap 并添加 region/tabIndex；保留表格既有名称，列头补 scope；不触发角色写操作 |
| 用户管理缺少独立前端文档 | 本批次补充本文、角色跳过约定与只读标记 |
| 普通管理员与超级管理员容易混淆 | 后端返回 role=admin 仍需 is_super_admin=true；冒烟明确按两者判断 |
| 只看导航不能证明权限安全 | 写操作仍依赖后端校验；真实拒绝/提降权未验证 |

## 四、处理方案

`web/scripts/smoke-pages.mjs` 先读 `/api/auth/me`。普通 user 和非超级管理员的 admin
在 users 项记录 skipped=true 及原因，不尝试越权导航。允许访问时等待 `.user-grid` 且加载完成；
错误框或仅标题不能通过。不读取列表正文到产物，不点击刷新、改角色或改密码。
403 单列权限说明；401 删除保存会话。会话保存、日志脱敏和退出码见 `web/scripts/README.md`。

## 五、验证记录

2026-12-18：已只读核对前端门控、列表状态、确认流程与后端依赖声明。
真实超级管理员列表未验证；角色变更、自降权拒绝、失效会话及修改密码真实接口未验证。
模拟角色跳过与错误继续行为只用于脚本边界检查，不能替代后端权限验收。
本批次 web 下 `npm.cmd test` 111/111、`npm.cmd run lint` 无诊断、
`npm.cmd run build` 成功，均退出 0；未部署。

### 2026-12-18 B9 可访问性验证

真实 UserAdmin 仅由合成 listUsers 返回当前账号；原 table-wrap 通过原页面标题命名，补 region/tabIndex，保留表格名称并补列头 scope。键盘可进入滚动区，正反向 Tab 可离开页面；不执行角色写入。

本次在 web 执行 `npm.cmd test`：140 passed、0 failed；`npm.cmd run lint` 无诊断；`npm.cmd run build` 成功。设置已有 `PLAYWRIGHT_MODULE` 后运行 `node scripts/pages-acceptance.mjs`（无 B9_BASELINE）退出 0，原有断言及 B9 严格断言通过；`node scripts/chat-acceptance.mjs`（CHAT_TEST_URL 指向同一本地 Vite）退出 0，共 32 条结果记录。完整证据在 `output/pages-verification/browser-results.json` 与 `output/chat-verification/browser-results.json`。

B9 共 17 场景、31 次表格实例和 30 次滚动区观测；Tab 顺序、边界退出、原 Esc 行为及 2px solid 焦点通过。日期输入原生分段焦点单列；12 个有实际横向溢出的区域通过方向键滚动。以修改前源码在相同夹具和 390/700/1055 宽度下对照，51 组表格计算样式比较覆盖对齐、斑马背景、sticky、限高、字号与内边距，差异 0，结果见 `output/b9-verification/visual-comparison.json`。

读屏软件与物理触屏：**未执行**。静态语义与隔离键盘测试不等同于读屏验收；未访问真实后端或数据库，未运行 smoke-pages，未提交、推送或部署。

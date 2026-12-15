# Design

## Context

- 后端认证已归档可用：`server/`（FastAPI，:8000）提供 `POST /api/v1/auth/login`、`GET /auth/me`、`POST /auth/logout`、`POST /auth/password`，响应统一 `{code, message, data}`，错误码见 docs/04 §1.2；行为契约见 `openspec/specs/user-auth/spec.md`。
- `web/` 尚不存在。本机 Node 22.23.4 / npm 10.9.9 已装；npm 直连 registry 会网络报错，需带本机代理 `http://127.0.0.1:54970`（或换镜像）。
- 约束来自 docs/01 §3（5173 端口与 `/api`、`/ws` 代理）、§4（`src/` 目录结构）、§7（不用 TypeScript / SSR）、docs/06 §4（15 个页面与路由、侧栏 + 顶栏布局）与 `specs/web-shell`、`specs/web-login`。

## Goals / Non-Goals

**Goals**
- 用一份菜单/路由元数据同时驱动路由表与侧栏渲染，后续加页面只改这一处。
- 登录态、请求拆包、401 处理、路由守卫一次做对，后续切片直接复用 `request` 与 `auth` store。
- 骨架自带可演示的登录、退出、按角色变化的侧栏。

**Non-Goals**
- ECharts 与任何图表、`/password` 页面、选人弹窗、WebSocket 客户端、业务页面真实内容。
- 前端单测框架（vitest 等）、TypeScript、SSR。

## Decisions

### D1 工程与依赖

- 手写 `web/package.json`、`vite.config.js`、`index.html`，不跑交互式脚手架，保证目录完全按 docs/01 §4。Vue 3 SFC 用 `<script setup>` + JavaScript。
- 运行时依赖：`vue`（3.5.x）、`vue-router`（4.x）、`pinia`、`element-plus`（2.x）、`axios`（1.x）；开发依赖：`vite`、`@vitejs/plugin-vue`。具体版本以安装时 npm 解析为准并写入 `package-lock.json` 提交；`node_modules/`、`dist/` 靠根 `.gitignore` 忽略。
- 不装 `echarts`（统计切片再装）、不装 `@element-plus/icons-vue`（骨架菜单纯文字，需要时再加），避免骨架带未用依赖。
- 本机安装命令带代理：`HTTPS_PROXY=http://127.0.0.1:54970 HTTP_PROXY=http://127.0.0.1:54970 npm install`；不把 `.npmrc`/代理写进仓库。若代理不稳改用 `--registry=https://registry.npmmirror.com`。

### D2 请求层 `src/api/request.js`

- `axios.create({ baseURL: '/api/v1', timeout: 10000 })`；请求拦截从 `localStorage` 的 `campusguard_auth` 取 token 挂 `Authorization: Bearer <token>`。
- 响应拦截：`HTTP 2xx` 且 `code === 0` 时直接 `return data`；其余情况（`code !== 0` 的 4xx/5xx 响应体、或非预期错误）统一抛出 `ApiError`（含 `code`、`message`、`data`、`httpStatus`），`message` 优先取后端 `message`，网络错误给"网络异常，请检查后端服务"。
- `code` 为 `40101`/`40102` 时：清空 auth store 与 localStorage，若当前不在 `/login` 则 `router.replace({ path: '/login', query: { redirect: 当前完整路径 } })`。`request.js` 内用延迟 `import`（或在拦截器函数体内引用）获取 `router` 与 `store`，避免模块循环依赖。
- 其他错误（`40001`/`40903`/`42301`/`40301`/`50001` 等）只抛给调用方，由页面决定如何展示；不清登录态、不跳转。
- 各接口按模块放 `src/api/auth.js`（`login`、`getMe`、`logout`、`changePassword`），只做 URL 与参数映射。

### D3 认证状态 `src/store/auth.js`

- state：`token`、`user`（初始值从 `localStorage['campusguard_auth']` 解析，解析失败当未登录）；每次变更同步写回 localStorage（不引 persist 插件）。
- getters：`isLoggedIn`（有 token）、`needSelectStaff`（`user?.needSelectStaff === true`）、`hasPermission(code)`（`user.permissions` 包含该权限点）。
- actions：`login(username, password)` 调 `POST /auth/login` 后写入 token/user；`fetchMe()` 调 `GET /auth/me` 刷新 user；`logout()` `try { await api.logout() } finally { clear() }`；`clear()` 重置并删 localStorage。
- 不在前端保存密码，也不做 token 解码；用户字段直接使用后端 camelCase 响应。

### D4 路由、菜单与守卫

- `src/router/menu.js` 导出单一菜单表，每项 `{ path, name, title, permission }`：概览 `/dashboard`（`permission: null`）、事件列表 `/events`（`event:view`）、任务中心 `/tasks`（`task:view`）、历史事件 `/history`（`event:view`）、统计报表 `/statistics`（`stat:view`）、账号管理 `/accounts`（`account:view`）、责任区域 `/areas`（`camera:view`）、人员档案 `/staff`（`account:view`）、摄像头管理 `/cameras`（`camera:view`）、检测规则 `/rules`（`rule:view`）、系统日志 `/logs`（`log:view`）。
- `src/router/index.js`：`/login`（公开）；`/` 挂 `MainLayout`，`redirect: '/dashboard'`，children 由菜单表生成（除 dashboard 外都指向 `PlaceholderView` 并带 `meta.title`、`meta.permission`）；`/dashboard` 指向 `DashboardView`（展示当前登录信息 + 仿真占位说明，不造假数据）；`/:pathMatch(.*)*` 重定向 `/dashboard`。
- 守卫（`beforeEach`，async）：无 token 且目标非公开 → `/login?redirect=to.fullPath`；有 token 且目标 `/login` → `/dashboard`；有 token 且本次页面加载尚未校验（模块级 `bootstrapped` 标记）→ `await authStore.fetchMe()`，失败则 `clear()` 并去 `/login?redirect=...`；目标有 `meta.permission` 且 `hasPermission` 为假 → `ElMessage.warning('无该页面访问权限')` 并返回 `/dashboard`。
- 登录成功后的跳转由 LoginView 做：`router.replace(route.query.redirect || '/dashboard')`（守卫已保证 `redirect` 不会指向 `/login`）。

### D5 页面与布局

- `src/layouts/MainLayout.vue`：`el-container` 侧栏 + 顶栏 + 内容区。侧栏白底、菜单项按 `authStore.user.permissions` 过滤；顶栏显示当前页标题、用户姓名/账号名、角色名、岗位账号显示"区域名 + 岗位账号 · 操作时需选择值守人"提示（`el-tag`）、退出按钮（`authStore.logout()` 后 `router.replace('/login')`）。内容区浅灰底，蓝色主色沿用 Element Plus 默认主色，不引入额外 UI 库。
- `src/views/LoginView.vue`：居中单栏卡片（品牌标题 + 用户名/密码 `el-form`）。`rules` 必填校验；提交时 `loading` 锁按钮；失败用表单上方 `el-alert` 展示后端 `message`，若错误带 `data.lockedUntil` 追加锁定截止时间（`HH:mm:ss`），修改输入或重试时清空提示；成功后 `router.replace`。
- `src/views/PlaceholderView.vue`：读 `route.meta.title` 渲染 `el-empty` 风格占位（标题 + "该页面将在后续切片实现"），不发任何业务请求。
- `src/views/DashboardView.vue`：欢迎卡片展示 `user` 字段（姓名、账号、账号类型、角色、区域/绑定人员）与岗位账号选人提示；下方一行说明概览图表后续接入，不放任何数字或图表。
- 公共样式 `src/styles/index.css`：少量全局重置（html/body/#app 高度、盒模型），其余用 Element Plus 变量。

### D6 验证方式

- 构建：`npm run build` 成功产出 `dist/`；开发：`npm run dev` 后 `http://localhost:5173` 可访问。
- 代理：`curl -s -X POST http://localhost:5173/api/v1/auth/login -H "Content-Type: application/json" -d '{"username":"admin","password":"Admin@123"}'` 返回与直连 8000 一致的包裹；`/api/v1/no-such` 经 5173 仍为 HTTP 404 + `code=40401`。
- 页面路径按 specs 的 Scenario 逐条人工/浏览器操作验证（登录成功与 redirect、错误码提示、锁定提示、停用提示、刷新保持登录、无权限访问 `/accounts`、admin / post-lab 侧栏项数与退出）。

## Risks / Trade-offs

- [npm 网络不稳 / 代理未继承] 直连 registry 会失败 → 安装前显式导出 `HTTPS_PROXY`/`HTTP_PROXY` 或换 npmmirror；失败时重试，不把代理写进仓库配置。
- [拦截器与 store/router 循环依赖] `request.js` 顶层 import store/router 可能初始化顺序出错 → 在拦截器回调内延迟 import + 调用时取实例。
- [401 跳转循环] 刷新 `/login` 时若还有残留 token 触发 `/auth/me` 401 → 守卫只对非公开路由做校验；拦截器在已处于 `/login` 时不再重复跳转；失败时先 `clear()` 再跳。
- [localStorage 存 token] 明文可被 XSS 读取 → 课程项目内网演示可接受；不保存密码，token 8 小时过期，停用即失效由后端保证。
- [菜单权限映射写死在前端] 后端权限点调整需同步 `menu.js` → 映射集中一处，权限点字符串与 docs/05 §7、schema.sql 中 `role.permissions` 对齐。
- [骨架大量占位页] 演示时点进去是占位 → 占位文案明确写"后续切片实现"，不伪造数据，避免答辩误解为已完成。

## Migration Plan

不影响 `server/` 与数据库，可整目录回滚（删除 `web/`）。

1. `cd web && HTTPS_PROXY=http://127.0.0.1:54970 HTTP_PROXY=http://127.0.0.1:54970 npm install`，提交 `package.json` 与 `package-lock.json`。
2. 后端 8000 运行时 `npm run dev`，按 specs 场景做页面验收与代理 curl。
3. 回填 `docs/07-进度.md`；不改 docs/01、04、06（页面清单与契约均已存在）。

## Open Questions

- 无阻塞问题。`/password` 修改密码页与选人弹窗组件明确留到后续切片，不影响本设计。

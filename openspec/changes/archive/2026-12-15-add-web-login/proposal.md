# Proposal

## Why

后端登录与鉴权（`openspec/specs/user-auth/spec.md`）已归档可用，但项目还没有任何前端代码，现在只能靠 curl 调用接口。后面的每个垂直切片（事件列表与复核、任务中心、统计）都要复用同一套登录态、请求封装、路由守卫和按权限点渲染的侧栏，先把 `web/` 骨架与登录页立起来，后续页面只加路由与视图。

## What Changes

- 新建 `web/`：Vite + Vue 3（JavaScript，不用 TypeScript）+ Element Plus + Pinia + Vue Router 4 + axios；开发端口 5173，`/api` 代理到 `http://localhost:8000`、`/ws` 代理到 `ws://localhost:8000`（docs/01 §3），不配 CORS。
- 目录按 docs/01 §4：`src/api`、`src/components`、`src/layouts`、`src/router`、`src/store`、`src/views`、`src/utils`。
- 请求层 `src/api/request.js`：axios 实例 baseURL `/api/v1`；请求拦截自动挂 `Authorization: Bearer <token>`；响应拦截拆 `{code, message, data}`，`code=0` 返回 `data`，否则抛出带 `code/message` 的错误；`40101`/`40102` 清登录态并跳 `/login?redirect=...`，其余错误交调用方或统一提示。
- 认证状态 `src/store/auth.js`（Pinia）：存 `token` 与 `user`（后端 camelCase 字段原样保留），持久化到 `localStorage`（刷新恢复）；getters `isLoggedIn`、`needSelectStaff`、`hasPermission(code)`；actions `login`、`fetchMe`（`GET /api/v1/auth/me`）、`logout`（`POST /api/v1/auth/logout` 后本地清除）。
- 登录页 `/login`：用户名/密码表单与必填校验、提交中禁用；成功后按 `redirect` 或首页跳转；失败按错误码提示（`40101` 用后端 message、`40903` 停用、`42301` 展示剩余分钟与 `lockedUntil`、`40001` 字段提示）；岗位账号（`needSelectStaff=true`）登录后在顶栏/页面给出"岗位账号，操作时需选择值守人"提示（选人弹窗本身留给事件/任务切片）。
- 应用骨架 `layouts/MainLayout.vue`：侧栏 + 顶栏。侧栏菜单按 docs/06 §4 的页面路由表与权限点映射（`event:view`→事件、`task:view`→任务、`stat:view`→统计、`account:view`→账号、`camera:view`→摄像头、`rule:view`→规则、`log:view`→日志），按 `user.permissions` 过滤渲染；尚未实现的页面统一落到占位视图（显示页面名，不伪造数据）。顶栏显示姓名/账号名与角色、岗位账号显示所属区域，退出按钮调用 `logout` 后回 `/login`。
- 路由守卫：未登录访问受保护路由 → `/login?redirect=<原路径>`；已登录访问 `/login` → 首页；有 token 进入应用时调 `GET /auth/me` 刷新用户与权限点，失败清态回登录，保证刷新页面不掉登录态。
- 交付 `web/package.json`、`web/package-lock.json`（提交入库）、`web/vite.config.js`、`web/index.html` 与 `web/src/**`。

不在本切片：ECharts 与统计图表（统计切片再装）；`/password` 修改密码页面；选人弹窗组件与业务动作；WebSocket 客户端；各业务页面的真实内容。

## Capabilities

### New Capabilities

- `web-shell`: 前端应用骨架的对外可验证行为：开发服务器端口与 `/api` 代理、统一响应拆包与 401 失效处理、登录态持久化与刷新恢复、路由守卫、按权限点渲染的侧栏菜单与占位页。
- `web-login`: 登录页与退出行为：表单校验、调用 `POST /api/v1/auth/login`、成功跳转与岗位账号选人提示、错误码提示、顶栏退出登录。

### Modified Capabilities

（无）

## Impact

- 代码：新增 `web/`；不改 `server/`、`vision/`、`yolov8/`。
- 接口：只调用已归档的 4 个认证端点（login / me / logout / password 中本切片用前三个），不新增后端接口。
- 数据库：**不改表结构**，不涉及 `schema.sql`、docs/03、docs/05。
- 文档：涉及 docs/01（§3 端口与代理、§4 目录结构、§7 不用的技术）、docs/04（§1 响应包裹与错误码、§2 登录响应字段）、docs/06（§4 页面清单、§3.1 前端骨架验收）；现有文档与实现不冲突，无需修改。
- 用例规约：与《用例规约表》UC-01（登录）无冲突，本切片落地其页面；UC-02（修改密码）接口已存在但页面不做，记为差异待后续切片；UC-06 的流程差异仍留待派发切片统一对齐。
- 依赖与环境：本机已有 Node 22.23.4 / npm 10.9.9；npm 直连 registry 会网络报错，安装时需带本机代理（`HTTPS_PROXY=http://127.0.0.1:54970`）或改用镜像，锁文件用 `package-lock.json` 固定；`node_modules/`、`dist/` 已在 `.gitignore`。

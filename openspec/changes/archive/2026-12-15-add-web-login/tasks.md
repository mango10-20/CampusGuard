# Tasks

## 1. 工程骨架与依赖

- [x] 1.1 在 `web/` 写 `package.json`、`vite.config.js`（端口 5173，`/api`→`http://localhost:8000`、`/ws`→`ws://localhost:8000` ws:true）、`index.html`、`src/main.js`、`src/App.vue`、`src/styles/index.css`，按 design D1 安装依赖（带 `HTTPS_PROXY=http://127.0.0.1:54970`）。验证：`cd web && npm run build` 退出码 0 且生成 `dist/`；`npm run dev` 后 `curl -s -o /dev/null -w "%{http_code}" http://localhost:5173/` 为 `200`；`git check-ignore -v web/node_modules` 命中忽略；`web/package-lock.json` 存在且未被忽略。

## 2. 请求层与认证状态

- [x] 2.1 写 `src/api/request.js`（axios 实例 baseURL `/api/v1`、挂 Bearer token、`code=0` 返回 `data`、非 0 抛 `ApiError`、`40101/40102` 清态跳 `/login?redirect=`）与 `src/api/auth.js`（`login`/`getMe`/`logout`/`changePassword`）。验证：`npm run build` 通过；结合 4.1 页面验收确认——错密码时页面显示 40101 的 `message`（非 0 被拒绝）、登录成功调用方能拿到 `data.token`（已拆包）、直接访问 `/events` 且本地为过期 token 时跳 `/login?redirect=/events`（401 处理）。
- [x] 2.2 写 `src/store/auth.js`（Pinia：token/user 持久化到 `localStorage` 键 `campusguard_auth`，getters `isLoggedIn`/`needSelectStaff`/`hasPermission`，actions `login`/`fetchMe`/`logout`/`clear`）。验证：`npm run build` 通过；4.1 登录成功后 DevTools Application → Local Storage 出现 `campusguard_auth` 且含 `token` 与 `user`；`logout` 后该键被删除。

## 3. 路由、布局与占位页

- [x] 3.1 写 `src/router/menu.js`（11 项菜单与权限点映射）、`src/router/index.js`（`/login` 公开、`/` 挂 MainLayout、children 由菜单生成、`/dashboard` 指 DashboardView、其余指 PlaceholderView、catch-all 重定向 `/dashboard`）与守卫（无 token 去 `/login?redirect=`、有 token 访问 `/login` 去 `/dashboard`、首次加载 `await fetchMe()`、无权限回 `/dashboard` 并提示）。验证：未登录访问 `http://localhost:5173/events` 地址变为 `/login?redirect=/events`；以 admin 登录后回到 `/events`；已登录直接访问 `/login` 跳到 `/dashboard`；以 `post-lab` 直接访问 `/accounts` 回到 `/dashboard` 并出现无权限提示。
- [x] 3.2 写 `src/layouts/MainLayout.vue`（侧栏 + 顶栏，菜单按 `permissions` 过滤，顶栏显示标题/姓名/角色/退出按钮）、`src/views/PlaceholderView.vue`（显示 `meta.title` 与"后续切片实现"，不发业务请求）、`src/views/DashboardView.vue`（登录信息卡 + 占位说明，不造假数据）。验证：admin 登录后侧栏显示 11 项（概览、事件列表、任务中心、历史事件、统计报表、账号管理、责任区域、人员档案、摄像头管理、检测规则、系统日志）；`post-lab` 登录后侧栏 7 项且不含账号管理/人员档案/检测规则/系统日志；点击"事件列表"进入 `/events` 显示标题与"后续切片实现"，Network 中除 `GET /api/v1/auth/me` 外无其他 `/api/v1/*` 请求。

## 4. 登录页与退出

- [x] 4.1 写 `src/views/LoginView.vue`：用户名/密码表单与必填校验、提交中禁用按钮、调 `authStore.login` 成功存态并跳 `redirect` 或 `/dashboard`、失败用 `el-alert` 展示后端 `message`（42301 追加 `lockedUntil` 时间）、修改输入或重试时清提示。验证（页面操作，后端 8000 运行中）：空提交出现校验提示且 Network 无 `/auth/login` 请求；`admin`/`Admin@123` 登录跳到 `/dashboard` 顶栏显示"张伟"；`admin`+错密码显示"用户名或密码错误"且 URL 仍为 `/login`、无 `campusguard_auth`；`post-gate` 停用后登录显示"账号已停用"；`post-dorm` 连错 5 次后显示含"锁定"与分钟数的提示（测完执行 SQL 恢复 `status=1` 并清零 `fail_count`/`locked_until`）。
- [x] 4.2 接通顶栏退出与刷新恢复：退出按钮调 `authStore.logout()` 后 `router.replace('/login')`（接口失败也清本地态）；刷新 `/dashboard` 时守卫调 `GET /auth/me` 保持登录；岗位账号 `post-lab` 登录后顶栏显示含"选择值守人"的提示与区域名"实验楼"，`admin` 不显示该提示。验证：已登录点退出后回到 `/login` 且 localStorage 无 `campusguard_auth`；在 DevTools 把 `campusguard_auth` 的 token 改成非法值后刷新 `/dashboard` 跳到 `/login?redirect=/dashboard`；`post-lab` 登录后顶栏看到选人提示与"实验楼"。

## 5. 集成验收与收尾

- [x] 5.1 全量回归与交付核对：`npm run build` 通过；经 5173 代理的 `curl -s -X POST http://localhost:5173/api/v1/auth/login -H "Content-Type: application/json" -d '{"username":"admin","password":"Admin@123"}'` 返回 `code=0` 且与直连 8000 一致，`/api/v1/no-such` 经代理仍为 HTTP 404 + `code=40401`；按 `specs/web-shell` 与 `specs/web-login` 的全部 Scenario 逐条走一遍页面并记录结果；`git status --short` 只新增 `web/` 源码与 `package-lock.json`（不含 `node_modules/`、`dist/`）；测试中改过的账号状态与密码全部恢复。

## Workflow follow-up

- 验收通过并经 review 后归档变更（`/openspec-archive-change`），确认 `openspec/specs/web-shell/spec.md` 与 `openspec/specs/web-login/spec.md` 生成。
- 更新 `docs/07-进度.md` 中「前端骨架 + 登录页」行与「下一步」。

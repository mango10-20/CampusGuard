# Design

## Context

- 后端 `POST /api/v1/auth/password` 已归档可用（openspec/specs/user-auth/spec.md「修改自己的密码」）：需登录，请求 `{oldPassword, newPassword}`，旧密码错/新密码不合规/新旧相同返回 `40001`，成功更新 bcrypt 哈希、`must_change_pwd=0`、写 `system_log`，返回 `{code:0, message:"ok", data:null}`。
- `web/` 已有请求层（`src/api/auth.js` 已封装 `changePassword(oldPassword, newPassword)`）、auth store（`clear()` 清内存与 `localStorage`）、路由守卫、`MainLayout`（侧栏 + 顶栏，顶栏已有"退出登录"按钮）、`Menu.js` 菜单表与 `LoginView` 的错误提示写法可复用。
- 约束来自 `specs/web-password`、`docs/04` §2、`docs/06` §4（页面 `/password`）与修订后的 UC-02。

## Goals / Non-Goals

**Goals**
- 用一个独立小切片补齐 UC-02 的前端闭环：入口、表单、校验、接口调用、成功清态回登录、失败提示。
- 不改动既有登录/退出/菜单行为，侧栏项数不变。

**Non-Goals**
- 管理员重置密码、首次登录强制跳转改密（属账号管理切片）。
- 后端接口、表结构、docs 修改。

## Decisions

### D1 路由与入口

- `src/router/index.js` 在 `MainLayout` 的 children 中显式追加 `{ path: 'password', name: 'password', component: PasswordView, meta: { title: '修改密码', permission: null } }`，**不写入 `MENU_ROUTES`**，因此侧栏不出现该菜单项、既有 11/7/4 项计数不变；访问需登录（守卫默认行为），未登录跳 `/login?redirect=/password`。
- `src/layouts/MainLayout.vue` 顶栏在"退出登录"按钮左侧加一个 `el-button`（文字按钮"修改密码"），点击 `router.push('/password')`；不引入下拉菜单，避免改变既有"退出登录"按钮结构与回归用例。

### D2 PasswordView 结构与校验

- `web/src/views/PasswordView.vue`：白底卡片（复用 `PlaceholderView` 同风格面板），`el-form` 三个 `el-form-item`：
  - `oldPassword`：label 原密码，`type=password show-password`，必填"请输入原密码"；
  - `newPassword`：label 新密码，`type=password show-password`，必填 + 长度 8–32（与后端 `PasswordChangeIn` 一致，不用旧规约的 6 位规则）；
  - `confirmPassword`：label 确认新密码，`type=password show-password`，必填 + 自定义校验等于 `newPassword`。
- 提交前额外校验 `newPassword !== oldPassword`（不相等才发请求；不等时在确认框/新密码框给提示"新密码不能与原密码相同"）。三项校验全部通过后才发请求；请求中 `loading` 锁按钮。
- `clearError` 在输入变更与重新提交时调用，清掉后端错误 `el-alert`。

### D3 请求、成功与失败处理

- 直接调用 `changePassword(form.oldPassword, form.newPassword)`（`src/api/auth.js`，走 axios 实例，自动带 Bearer 与统一拆包）。
- 成功（promise resolve）：`ElMessage.success('密码修改成功，请重新登录')` → `authStore.clear()` → `router.replace('/login')`。顺序保证跳转前本地态已清空，守卫不会把 `/login` 再弹回 `/dashboard`。
- 失败（`ApiError`）：在表单上方用 `el-alert` 展示 `error.message`（后端 `message`，如"参数校验失败：旧密码不正确"），停留 `/password`，不清 token、不清表单（便于用户修改）。
- `40101/40102` 由 `request.js` 拦截器统一清态并跳 `/login`，组件内 catch 后无需再处理（页面已卸载）；`-1`（网络异常）/`50001` 同样走 `error.message` 提示。

### D4 验证方式

- `npm run build` 通过；`npm run dev`（5173）连接 8000 后端。
- 无头 Edge 页面脚本（沿用 add-web-login 的 playwright-core 临时方案，不进仓库）覆盖 `specs/web-password` 全部场景：入口与侧栏计数、未登录跳转、4 类前端校验 0 请求、提交中单次请求、成功清态跳登录并用新密码/旧密码分别登录、旧密码错误提示且保留登录态、网络 500 提示。测试用临时账号或改后改回，结束后恢复演示密码 `Post@123`。

## Risks / Trade-offs

- [改密后残留 token] 若只跳 `/login` 不清态会被守卫弹回首页 → 用 `authStore.clear()` 先清 `token`/`user` 与 `localStorage` 再 `replace('/login')`，并加验收场景。
- [前端校验与后端不一致] 后端规则为 8–32 字符且需与旧密码不同 → 前端规则与之逐条对齐；后端仍会二次校验，前端只是"不误发请求"。
- [顶栏按钮增多] 追加文字按钮不改下拉结构，避免破坏已归档 web-login 的"退出登录"验收路径；若后续要做头像下拉，可另开变更。
- [测试污染演示账号密码] 验收改密用 `post-lib` 或临时账号，结束后改回 `Post@123` 并确认 `must_change_pwd=0`。
- [D2 前端不检查旧密码是否正确] 旧密码正确性只能由后端判定，前端只校验格式与一致性，避免在客户端泄露信息。

## Migration Plan

- 仅前端新增 1 个视图 + 路由/布局 2 处小改，可回滚（删除视图并还原两处修改）。
- 不改后端与数据库；`docs/04`、`docs/06`、课程规约 UC-02 已与实现一致，无需同步文档。
- 收尾更新 `docs/07-进度.md` 新增「修改密码页（/password）」行与最近变更。

## Open Questions

- 无。是否把"首次登录强制改密跳转"并入账号管理切片留待后续决定，不影响本设计。

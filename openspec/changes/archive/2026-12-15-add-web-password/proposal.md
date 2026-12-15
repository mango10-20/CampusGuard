# Proposal

## Why

后端 `POST /api/v1/auth/password` 已完成并验收，但前端没有对应页面：`docs/06` 页面清单第 10 项"修改密码 `/password`"（必需页）仍是占位，登录后的认证链路只差这一环，用户改密码只能靠 curl。把它作为独立小变更补齐，认证功能即可完整交付，再继续主线 `add-event-review`。

## What Changes

- 前端路由新增 `/password`（登录后可访问，`meta.title` 为"修改密码"），不进入侧栏菜单（侧栏仍是 11/7/4 项不变），直接访问未登录时走既有守卫跳 `/login?redirect=/password`。
- 顶栏（`MainLayout`）在"退出登录"旁增加"修改密码"入口，点击进入 `/password`；`head` 标题随路由 meta 显示。
- 新增 `web/src/views/PasswordView.vue`：原密码、新密码、确认新密码三个掩码输入框与提交按钮；前端校验三项必填、新密码 8–32 个字符、两次输入一致、新密码不能与原密码相同，任一不满足只提示字段错误、不发起请求；提交中禁用按钮。
- 提交调用已有的 `changePassword`（`src/api/auth.js`）→ `POST /api/v1/auth/password`，携带 `Authorization: Bearer` 与 `{ oldPassword, newPassword }`。
- 成功：提示"密码修改成功，请重新登录"，清空 Pinia 与 `localStorage` 登录态（`auth.clear()`），跳转 `/login`；之后旧密码登录返回 40101、新密码登录成功。
- 失败：`40001`（旧密码不正确 / 新密码不符合规则）以表单上方 `el-alert` 展示后端 `message`，停留页面、不清登录态；`40101/40102` 由既有请求拦截器处理（清态跳登录）；网络错误展示提示文案。

不在本切片：管理员重置密码与首次登录强制改密跳转（属账号管理切片）、后端接口改动、UC-02 之外的页面调整。

## Capabilities

### New Capabilities

- `web-password`: 修改密码页与入口的前端可验证行为：路由与顶栏入口、表单前端校验与不误发请求、调用改密接口成功后的清态跳转、失败提示与登录态保持。

### Modified Capabilities

（无；侧栏菜单数量、守卫与既有登录/退出行为不变）

## Impact

- 代码：仅 `web/`——新增 `src/views/PasswordView.vue`，修改 `src/router/index.js`（加路由）、`src/layouts/MainLayout.vue`（加顶栏入口）；`src/api/auth.js` 的 `changePassword` 直接复用。
- 接口：只调用现有 `POST /api/v1/auth/password`，无新增接口、不改 `server/`。
- 数据库：不改表结构，不涉及 `schema.sql`、docs/03、docs/05。
- 文档：涉及 `docs/04` §2（已有 `/auth/password` 请求响应示例）、`docs/06` §4（页面清单第 10 项）；两份文档现有内容与实现一致，无需修改。
- 用例规约：与修订后的 UC-02（修改密码，8–32 字符、成功后退出回登录页）完全一致；旧版"6 位字母数字"已在此前文档修订中改掉。
- 环境：无需新依赖；验收复用 `cg-api` 后端（8000）与 Vite（5173），npm 不新增安装。

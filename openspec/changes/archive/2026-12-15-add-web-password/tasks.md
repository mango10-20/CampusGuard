# Tasks

## 1. 路由与顶栏入口

- [x] 1.1 `src/router/index.js` 在 `MainLayout` 的 children 追加 `{ path: 'password', name: 'password', component: PasswordView, meta: { title: '修改密码', permission: null } }`（不写入 `MENU_ROUTES`）；`src/layouts/MainLayout.vue` 顶栏"退出登录"左侧加"修改密码"按钮跳转 `/password`；新建 `src/views/PasswordView.vue` 页面壳（标题 + 表单占位）。验证：`cd web && npm run build` 退出码 0；`admin` 登录后侧栏仍 11 项且不含"修改密码"；点击顶栏"修改密码"地址变 `/password` 且顶栏标题显示"修改密码"；未登录访问 `/password` 跳 `/login?redirect=/password`，登录成功后回到 `/password`。

## 2. 修改密码表单与提交

- [x] 2.1 完成 `src/views/PasswordView.vue`：原密码/新密码/确认新密码三个 `type=password show-password` 输入框与提交按钮；校验三项必填、新密码 8–32 字符、两次一致、新密码不能与原密码相同（任一不满足只提示校验错误、不发请求）；提交中按钮禁用/加载；调用 `changePassword`，成功提示"密码修改成功，请重新登录"后 `authStore.clear()` 并 `router.replace('/login')`；失败用 `el-alert` 展示错误 `message`、停留页面且不清登录态。验证（vite 5173 + 后端 8000 运行）：空提交 / 7 位新密码 / 两次不一致 / 新旧相同均只出现校验提示且无 `POST /api/v1/auth/password` 请求；提交中重复点击只发 1 次请求；用 `post-lib` 正确旧密码 + 新密码 `NewPass@456` 提交 → 跳 `/login`、`localStorage.campusguard_auth` 为空、旧密码登录显示"用户名或密码错误"、新密码登录进入 `/dashboard`；用错误旧密码提交 → 页面显示含"旧密码不正确"的提示、URL 仍 `/password` 且 `campusguard_auth` 仍在；拦截接口返回 500 → 显示错误提示并停留页面；测试结束后在页面把 `post-lib` 密码改回 `Post@123` 并确认 `must_change_pwd=0`。
- [x] 2.2 回归与交付核对：`npm run build` 退出码 0；用无头 Edge 跑 `specs/web-password` 全部场景并回归既有能力（admin 11 / post-lab 7 / viewer 4 项侧栏、退出登录回 `/login`、登录成功与错误密码提示）；`git status --short` 仅 `web/src/views/PasswordView.vue` 新增与 `web/src/router/index.js`、`web/src/layouts/MainLayout.vue` 修改；演示账号（admin、post-*）密码与状态恢复为初始值、无锁定。

## Workflow follow-up

- 验收通过并经 review 后归档变更（`/openspec-archive-change`），确认 `openspec/specs/web-password/spec.md` 生成。
- 更新 `docs/07-进度.md` 中「修改密码页（/password）」行与「下一步」。

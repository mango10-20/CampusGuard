# Spec Delta

## MODIFIED Requirements

### Requirement: 登录态失效统一处理

当任意请求返回 `code` 为 `40101` 或 `40102` 时，前端 MUST 清空发起请求那个标签页的本地登录态（内存与当前标签的 `sessionStorage`，键 `campusguard_auth`）并跳转该标签到 `/login`，同时以 `redirect` 查询参数保留当前路由路径；其他标签页的登录态 MUST NOT 被清理。`40001`、`40903`、`42301` 等其他业务错误 MUST 只提示错误，不清空登录态、不跳转登录页。

#### Scenario: token 过期后自动回登录页

- **WHEN** 当前标签保存的 token 已过期，用户访问受保护路由 `/events` 时接口返回 `40102`
- **THEN** 当前标签的本地登录态被清空，该标签跳转到 `/login?redirect=/events`，且当前标签 `sessionStorage` 中不再有 token，其他标签保持登录

#### Scenario: 业务错误不打断登录态

- **WHEN** 已登录用户在页面上触发一个返回 `40001` 的请求
- **THEN** 页面提示后端返回的 `message`，不跳转 `/login`，当前标签 `sessionStorage` 中的登录态保留

### Requirement: 登录态持久化与刷新恢复

登录成功后 `token` 与 `user` MUST 持久化到当前标签的 `sessionStorage`（键名 `campusguard_auth`）。刷新当前标签时 MUST 从该标签的会话存储恢复登录态，并调用 `GET /api/v1/auth/me` 刷新用户信息与权限点；刷新后已登录用户 MUST 保持登录、不被重定向到登录页。`GET /api/v1/auth/me` 失败（40101/40102）时 MUST 只清空当前标签的登录态并跳转 `/login`。关闭标签后该标签登录态随浏览器清除，其他标签不受影响。

#### Scenario: 刷新页面保持登录

- **WHEN** 已登录用户刷新 `/dashboard`
- **THEN** 页面仍停留在 `/dashboard`，`GET /api/v1/auth/me` 被调用一次，顶栏显示的用户信息与权限点来自该响应

#### Scenario: 本地 token 已失效时刷新

- **WHEN** 当前标签 `sessionStorage` 中的 token 已被后端判定无效（如账号被停用），用户刷新 `/dashboard`
- **THEN** `GET /api/v1/auth/me` 返回 40101 后当前标签本地登录态被清空，该标签跳转到 `/login?redirect=/dashboard`，其他标签登录态不变

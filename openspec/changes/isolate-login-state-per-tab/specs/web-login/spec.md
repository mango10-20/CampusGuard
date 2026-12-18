# Spec Delta

## MODIFIED Requirements

### Requirement: 登录成功保存会话并跳转

凭据正确时前端 MUST 调用 `POST /api/v1/auth/login`，把返回的 `token`（及 `user`）存入 Pinia 与当前标签页的会话存储（`sessionStorage`，键 `campusguard_auth`），然后跳转到 `redirect` 查询参数指定的路径，无 `redirect` 时跳转到 `/dashboard`。登录成功后 MUST NOT 再停留在 `/login`。

#### Scenario: 个人账号登录成功进入首页

- **WHEN** 在 `/login` 输入 `admin` / `Admin@123` 并提交
- **THEN** 请求 `POST /api/v1/auth/login` 返回 200，页面跳转到 `/dashboard`，当前标签页 `sessionStorage` 的 `campusguard_auth` 含非空 `token` 与 `user`，顶栏显示"张伟"与管理员角色

#### Scenario: 带 redirect 登录后回到原路径

- **WHEN** 未登录访问 `/events` 被带到 `/login?redirect=/events`，用户以 `admin` / `Admin@123` 登录成功
- **THEN** 页面跳转到 `/events` 而不是 `/dashboard`

### Requirement: 登录失败按错误码提示

登录失败时页面 MUST 停留在 `/login`，不写入 `token`，并以可见提示展示后端 `message`；其中 `42301` MUST 展示剩余分钟或 `lockedUntil` 锁定时间，`40903` 展示账号已停用，`40001` 展示后端返回的字段校验信息。错误提示 MUST 在用户修改输入或再次提交后清除或更新。

#### Scenario: 密码错误提示

- **WHEN** 在 `/login` 输入 `admin` 与错误密码并提交
- **THEN** 页面显示"用户名或密码错误"，URL 仍为 `/login`，当前标签页 `sessionStorage` 中 `campusguard_auth` 不存在

#### Scenario: 账号停用提示

- **WHEN** 已停用账号以正确密码登录
- **THEN** 页面显示含"账号已停用"的提示，不跳转、不写入 token

#### Scenario: 连续失败锁定提示

- **WHEN** 同一账号连续 5 次密码错误，第 5 次登录返回 `42301`
- **THEN** 页面显示含"锁定"与剩余分钟数（或 `lockedUntil`）的提示，URL 仍为 `/login`

### Requirement: 顶栏退出登录

主布局顶栏 MUST 提供退出按钮。点击后退 MUST 调用 `POST /api/v1/auth/logout`（携带 `Authorization: Bearer <token>`），随后无论请求成功或失败都清空当前标签页的登录态并跳转到 `/login`。

#### Scenario: 退出成功回到登录页

- **WHEN** 已登录用户点击顶栏退出按钮
- **THEN** 发出携带 Bearer token 的 `POST /api/v1/auth/logout`，页面跳转到 `/login`，当前标签页 `sessionStorage` 中不再有登录态

#### Scenario: 退出接口失败仍清理本地态

- **WHEN** 已登录用户点击退出按钮，但 `/auth/logout` 返回 401 或网络失败
- **THEN** 当前标签页本地登录态仍被清空，页面跳转到 `/login`

## ADDED Requirements

### Requirement: 多标签页登录态隔离

同一浏览器 MUST 允许多个标签页各自保存独立登录态，标签页之间的 token 与用户信息 MUST NOT 互相覆盖：在一个标签页登录或退出，只改变该标签页的登录态与后续请求的 Authorization 头，其他标签页的登录态和界面保持不变。当前标签页刷新后 MUST 保持登录态；关闭标签页后该标签页的登录态被浏览器清除，且 MUST NOT 影响仍打开的标签页。401/40102 触发的自动清理 MUST 只作用于发起请求的那个标签页。

#### Scenario: 两个标签分别登录不同账号互不覆盖

- **WHEN** 标签 A 以 `admin` 登录成功，随后在标签 B 以 `post-lab` 登录成功
- **THEN** 标签 A 仍显示管理员身份与菜单且请求携带 `admin` 的 token，标签 B 显示岗位账号与选人提示且请求携带 `post-lab` 的 token，两个标签的会话存储各自保存对应账号

#### Scenario: 一个标签退出不影响另一个标签

- **WHEN** 标签 A 与标签 B 分别登录 `admin` 与 `post-lab`，在标签 A 点击退出
- **THEN** 标签 A 跳转 `/login` 且本标签登录态清空，标签 B 保持登录、界面与后续请求 token 不变

#### Scenario: 刷新保留与关闭清除

- **WHEN** 已登录标签 A 刷新页面；随后关闭标签 A，标签 B 仍打开
- **THEN** 刷新后标签 A 保持登录态，关闭标签 A 后其登录态被清除，标签 B 的登录态与界面不受影响

#### Scenario: 401 只清理发起请求的标签

- **WHEN** 标签 A 的请求返回 40101 而标签 B 的会话仍有效
- **THEN** 标签 A 清理本标签登录态并跳转 `/login`，标签 B 保持登录且后续请求仍携带自己的 token

# user-auth Specification

## Purpose

提供 CampusGuard 业务服务的账号认证能力：账号密码登录、JWT 请求鉴权、退出、查看当前用户与修改自己的密码，并区分个人账号与岗位账号的选人开关。

## Requirements

### Requirement: 账号密码登录

`POST /api/v1/auth/login` 为公开端点，系统 SHALL 接受 `{ "username": string, "password": string }` 作为请求体，不要求请求头带 token。成功响应 MUST 遵循 `{ "code": 0, "message": "ok", "data": { "token", "expiresIn", "user" } }`，`expiresIn` 为 28800（秒），`user` 含 `id`、`username`、`realName`、`accountType`、`areaId`、`staffId`、`needSelectStaff`、`dept`、`roles`、`permissions`、`mustChangePwd` 字段（camelCase）。失败响应同样使用 `{code, message, data}` 包裹且 `data` 为 `null`。

#### Scenario: 个人账号密码正确登录成功

- **WHEN** 已启用的个人账号 `admin` 以正确密码请求 `POST /api/v1/auth/login`
- **THEN** HTTP 200，`code` 为 0，`data.token` 为非空字符串，`data.expiresIn` 为 28800，`data.user.accountType` 为 `personal`，`data.user.needSelectStaff` 为 `false`，`data.user.roles` 含 `admin`，`data.user.permissions` 与角色 `admin` 的权限点一致，`data.user.mustChangePwd` 与 `user.must_change_pwd` 一致

#### Scenario: 密码错误返回 40101

- **WHEN** 任意账号以错误密码请求 `POST /api/v1/auth/login`
- **THEN** HTTP 401，`code` 为 40101，`data` 为 `null`，`message` 不透露账号是密码错误还是不存在

#### Scenario: 用户名不存在返回 40101

- **WHEN** 使用不存在的用户名请求 `POST /api/v1/auth/login`
- **THEN** HTTP 401，`code` 为 40101，`data` 为 `null`

#### Scenario: 用户名或密码为空返回 40001

- **WHEN** 请求体缺少 `username` 或 `password`，或任一为空字符串
- **THEN** HTTP 400，`code` 为 40001，`data` 为 `null`，`message` 指明缺失的字段

### Requirement: 岗位账号登录的选人开关

`accountType` 为 `post` 的岗位账号登录成功后，`user.needSelectStaff` MUST 为 `true`，`user.staffId` MUST 为 `null`（岗位账号在库中不绑定自然人，登录请求也不能写入 `staffId`），`user.areaId` 为账号所属区域 id。`accountType` 为 `personal` 的个人账号 `needSelectStaff` MUST 为 `false`，`staffId` 取自 `user.staff_id`。

#### Scenario: 岗位账号登录返回 needSelectStaff 为 true

- **WHEN** 已启用的岗位账号 `post-lab`（`account_type=post`，`area_id=2`，`staff_id` 为空）以正确密码登录
- **THEN** HTTP 200，`code` 为 0，`data.user.accountType` 为 `post`，`data.user.needSelectStaff` 为 `true`，`data.user.staffId` 为 `null`，`data.user.areaId` 为 2，`data.user.roles` 含 `guard`

#### Scenario: 岗位账号登录请求附带 staffId 不改变返回值

- **WHEN** 岗位账号登录请求体额外带 `"staffId": 2`
- **THEN** HTTP 200，`code` 为 0，`data.user.staffId` 仍为 `null`，`data.user.needSelectStaff` 仍为 `true`

### Requirement: 连续登录失败锁定

连续登录失败达到 5 次时，系统 MUST 将账号锁定 10 分钟（`locked_until = 当前时间 + 10 分钟`）并返回 HTTP 423、`code` 为 42301，`data` 含 `lockedUntil`（ISO 8601 带时区），`message` 带剩余分钟数。锁定期内即使密码正确也 MUST 返回 42301。登录成功 MUST 将 `user.fail_count` 归零并清空 `locked_until`；锁定到期后再次尝试时失败计数从 0 重新累计。

#### Scenario: 连续 5 次密码错误触发锁定

- **WHEN** 同一账号连续 5 次以错误密码请求登录
- **THEN** 第 5 次返回 HTTP 423，`code` 为 42301，`data.lockedUntil` 为不早于当前时间 10 分钟的带时区时间，`message` 含剩余分钟；该账号 `user.fail_count` 为 5 且 `locked_until` 非空

#### Scenario: 锁定期内正确密码仍被拒绝

- **WHEN** 账号已被锁定，在 `locked_until` 之前以正确密码请求登录
- **THEN** HTTP 423，`code` 为 42301，`data.lockedUntil` 与库中锁定时间一致，不签发 token

#### Scenario: 登录成功清零失败计数

- **WHEN** 账号此前已连续失败 4 次，第 5 次以正确密码登录
- **THEN** HTTP 200，`code` 为 0，且库中该账号 `user.fail_count` 为 0、`locked_until` 为 `NULL`

#### Scenario: 锁定到期后可重新登录

- **WHEN** `locked_until` 已早于当前时间，账号以正确密码请求登录
- **THEN** HTTP 200，`code` 为 0，且库中 `user.fail_count` 为 0、`locked_until` 为 `NULL`

### Requirement: 停用或已删除账号拒绝登录

`user.status=0` 的账号 MUST 拒绝登录并返回 HTTP 409、`code` 为 40903，即使密码正确、账号未锁定；`user.deleted_at` 非空的账号 MUST 按用户名不存在处理返回 40101。停用判定优先于密码校验。

#### Scenario: 停用账号登录返回 40903

- **WHEN** 已停用的账号（`status=0`）以正确密码请求登录
- **THEN** HTTP 409，`code` 为 40903，`data` 为 `null`，不签发 token

#### Scenario: 已逻辑删除账号登录返回 40101

- **WHEN** `deleted_at` 非空的账号请求登录
- **THEN** HTTP 401，`code` 为 40101，`data` 为 `null`

### Requirement: JWT 请求鉴权

除 `POST /api/v1/auth/login` 外，认证接口 MUST 要求请求头 `Authorization: Bearer <jwt>`。token 缺失、格式错误、签名无效或用户不存在 MUST 返回 HTTP 401、`code` 为 40101；token 已过期 MUST 返回 HTTP 401、`code` 为 40102。`GET /api/v1/auth/me` 需登录，成功返回 `{ "code": 0, "message": "ok", "data": { "user": {...} } }`，`user` 字段结构与登录响应的 `user` 相同且实时取自当前账号与角色。

#### Scenario: 带有效 token 获取当前用户

- **WHEN** 携带登录得到的 token 请求 `GET /api/v1/auth/me`
- **THEN** HTTP 200，`code` 为 0，`data.user.username` 与登录账号一致，`data.user.permissions` 与角色权限点一致

#### Scenario: 不带 token 返回 40101

- **WHEN** 不带 `Authorization` 请求头请求 `GET /api/v1/auth/me`
- **THEN** HTTP 401，`code` 为 40101，`data` 为 `null`

#### Scenario: token 过期返回 40102

- **WHEN** 携带已过期的 token 请求 `GET /api/v1/auth/me`
- **THEN** HTTP 401，`code` 为 40102，`data` 为 `null`

#### Scenario: 签名被篡改的 token 返回 40101

- **WHEN** 携带签名被篡改的 token 请求 `GET /api/v1/auth/me`
- **THEN** HTTP 401，`code` 为 40101，`data` 为 `null`

### Requirement: 账号状态变化后 token 失效

每次鉴权 MUST 回查账号当前状态：账号 `status=0` 或 `deleted_at` 非空时，此前已签发的未过期 token MUST 视为无效并返回 HTTP 401、`code` 为 40101。

#### Scenario: 停用后旧 token 立即失效

- **WHEN** 账号已登录拿到 token，随后被置为 `status=0`，再用该 token 请求 `GET /api/v1/auth/me`
- **THEN** HTTP 401，`code` 为 40101，`data` 为 `null`

### Requirement: 退出登录

`POST /api/v1/auth/logout` 需登录。成功 MUST 写入一条 `system_log`（`module='auth'`、`action='auth.logout'`、`user_id` 为当前账号、`success=1`）并返回 `{ "code": 0, "message": "ok", "data": null }`。token 为无状态 JWT，服务端不维护黑名单，退出后该 token 在过期前仍可通过鉴权。

#### Scenario: 已登录账号退出成功

- **WHEN** 携带有效 token 请求 `POST /api/v1/auth/logout`
- **THEN** HTTP 200，`code` 为 0，`data` 为 `null`，且 `system_log` 新增一行 `module='auth'`、`action='auth.logout'`、`user_id` 为当前账号、`success=1` 的记录

#### Scenario: 未登录退出返回 40101

- **WHEN** 不带 token 请求 `POST /api/v1/auth/logout`
- **THEN** HTTP 401，`code` 为 40101，`data` 为 `null`，且不写入 `system_log`

### Requirement: 修改自己的密码

`POST /api/v1/auth/password` 需登录，请求体为 `{ "oldPassword": string, "newPassword": string }`。服务端 MUST 校验旧密码正确且新密码长度为 8–32 个字符、不同于旧密码，否则返回 HTTP 400、`code` 为 40001。成功 MUST 以 bcrypt 更新 `user.password_hash`、将 `must_change_pwd` 置 0、写入 `system_log`（`module='auth'`、`action='auth.password_change'`、`success=1`），返回 `{ "code": 0, "message": "ok", "data": null }`。

#### Scenario: 正确旧密码修改成功

- **WHEN** 携带有效 token 以正确 `oldPassword` 与合法的 `newPassword` 请求 `POST /api/v1/auth/password`
- **THEN** HTTP 200，`code` 为 0，`data` 为 `null`；随后用旧密码登录返回 40101，用新密码登录返回 200，库中 `must_change_pwd` 为 0

#### Scenario: 旧密码错误被拒绝

- **WHEN** 携带有效 token 但 `oldPassword` 不正确
- **THEN** HTTP 400，`code` 为 40001，`data` 为 `null`，`user.password_hash` 不变

#### Scenario: 新密码过短被拒绝

- **WHEN** `newPassword` 少于 8 个字符或等于 `oldPassword`
- **THEN** HTTP 400，`code` 为 40001，`data` 为 `null`，`user.password_hash` 不变

#### Scenario: 未登录修改密码返回 40101

- **WHEN** 不带 token 请求 `POST /api/v1/auth/password`
- **THEN** HTTP 401，`code` 为 40101，`data` 为 `null`

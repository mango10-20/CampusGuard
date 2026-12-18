# account-management Specification

## Purpose

提供 CampusGuard 账号与人员管理的后端能力：账号列表扩展字段与详情、个人与岗位账号新增、资料与角色修改、启用/停用、重置密码、逻辑删除、角色字典查询、人员档案维护与在职状态管理，以及测试用 `admin01` 账号初始化。

## Requirements

### Requirement: 账号列表扩展与账号详情

系统 MUST 保持 `GET /api/v1/users` 既有过滤分页行为，并使列表项在既有字段外追加 `staffName`、`phone`、`roleIds`、`lastLoginAt`、`mustChangePwd`；系统 MUST 提供 `GET /api/v1/users/{id}`（`account:view`）返回含 `createdAt`、`updatedAt` 的账号详情，账号不存在或已逻辑删除返回 40401。个人账号可未绑定自然人，此时 `staffId` 为 `null`、`staffName` 为 `null`，列表与详情 MUST 正常返回该账号而非报错。

#### Scenario: 列表项含绑定人员与角色 id 等扩展字段

- **WHEN** `admin` 请求 `GET /api/v1/users?keyword=post-lab`；再请求 `GET /api/v1/users?keyword=admin`
- **THEN** HTTP 200，`code` 为 0，`data.items` 中 `post-lab` 项含 `staffId: null`、`staffName: null`、`phone`、`roleIds`、`lastLoginAt`、`mustChangePwd`；`admin` 项 `accountType` 为 `personal` 且 `staffId` 为 `null`、`staffName` 为 `null`（管理员不绑定自然人）

#### Scenario: 查询账号详情

- **WHEN** `admin` 请求 `GET /api/v1/users/{post-lab 账号 id}`，以及请求 `GET /api/v1/users/{admin 账号 id}`
- **THEN** 两次均 HTTP 200、`code` 为 0；`data` 含 `id`、`username`、`realName`、`accountType`、`areaId`、`areaName`、`staffId`、`staffName`、`dept`、`phone`、`status`、`roles`、`roleIds`、`permissions`、`lastLoginAt`、`mustChangePwd`、`createdAt`、`updatedAt`；未绑人的管理员账号 `staffId`/`staffName` 为 `null`

#### Scenario: 不存在或已删除账号与权限边界

- **WHEN** `admin` 请求 `GET /api/v1/users/999999`；`post-lab` 请求 `GET /api/v1/users` 或 `GET /api/v1/users/{id}`；不带 token 请求 `GET /api/v1/users/{id}`
- **THEN** `admin` 返回 HTTP 404 且 `code` 为 40401；`post-lab` 返回 HTTP 403 且 `code` 为 40301；不带 token 返回 HTTP 401 且 `code` 为 40101

### Requirement: 角色字典查询

系统 MUST 提供 `GET /api/v1/roles`（`account:view`），返回 `{code,message,data}`，`data` 为角色数组（按 `id` 升序），每项含 `id`、`code`、`name`、`permissions`、`description`。

#### Scenario: 管理员获取角色字典

- **WHEN** `admin` 请求 `GET /api/v1/roles`
- **THEN** HTTP 200，`code` 为 0，`data` 含 3 个角色：`admin`（权限点含 `account:manage`、`event:review`）、`guard`（权限点含 `camera:view`、`task:handle`）、`viewer`（权限点含 `event:view`、`stat:view`），按 `id` 升序

#### Scenario: 无权限与未登录

- **WHEN** `post-lab` 请求 `GET /api/v1/roles`；不带 token 请求同一端点
- **THEN** `post-lab` HTTP 403 且 `code` 为 40301；不带 token HTTP 401 且 `code` 为 40101

### Requirement: 个人账号新增

系统 MUST 提供 `POST /api/v1/users`（`account:manage`）新增个人账号（`accountType=personal`）：`staffId` 可选——传入时必须为存在的自然人且不得传 `areaId`，不传或传 `null` 时合法，`user.staff_id` 写 `NULL`；`username` 唯一、`realName` 必填、`password` 8–32 位、`roleIds` 至少 1 个且均存在。成功后建 `user` 与 `user_role`，初始 `status=1`、`must_change_pwd=0`，写 `system_log(user.create)`，返回账号详情。系统 MUST 允许创建不绑定自然人的个人账号（如管理员、领导账号）。

#### Scenario: 新增个人账号成功

- **WHEN** `admin` 请求 `POST /api/v1/users`，请求体 `{"username":"test_personal","realName":"测试人员","accountType":"personal","staffId":2,"dept":"保卫处 · 信息科","phone":"13800000001","roleIds":[1],"password":"Test@1234"}`
- **THEN** HTTP 200，`code` 为 0，`data` 的 `username` 为 `test_personal`、`accountType` 为 `personal`、`staffId` 为 2、`staffName` 为「陈明」、`areaId` 为 `null`、`status` 为 1、`roles` 为 `["admin"]`、`mustChangePwd` 为 `false`；库中新增 `user`（`password_hash` 为 bcrypt 哈希而非明文）与 1 条 `user_role`；`system_log` 新增 `module='account'`、`action='user.create'`；用该用户名与 `Test@1234` 登录返回 HTTP 200

#### Scenario: 新增个人账号成功（不绑定自然人）

- **WHEN** `admin` 请求 `POST /api/v1/users`，请求体含 `accountType:"personal"`、`username:"test_nostaff"`、`realName:"测试管理员"`、`roleIds:[1]`、`password:"Test@1234"` 且不带 `staffId`
- **THEN** HTTP 200，`code` 为 0，`data.staffId` 为 `null`、`data.staffName` 为 `null`、`data.accountType` 为 `personal`；库中新增 `user` 且 `staff_id` 为 `NULL`；该账号登录返回 HTTP 200 且 `user.staffId` 为 `null`、`needSelectStaff` 为 `false`

#### Scenario: 个人账号字段混填或绑定人员不存在

- **WHEN** `admin` 请求 `POST /api/v1/users`，分别传入个人账号同时带 `areaId:2`、`staffId:999999`、`roleIds:[]`、`roleIds:[999]`、`password:"1234567"`
- **THEN** 均 HTTP 400，`code` 为 40001，`message` 指出对应字段（个人账号不能指定区域/绑定人员不存在/角色不能为空/角色不存在/初始密码长度需为 8–32 个字符），未创建账号

#### Scenario: 用户名为空或重复返回 40001/40902

- **WHEN** `admin` 请求 `POST /api/v1/users`，`username` 为空白；再传入 `username:"admin"` 的合法新增
- **THEN** 空白返回 HTTP 400 且 `code` 为 40001；重复返回 HTTP 409 且 `code` 为 40902、`message` 为「该用户名已存在」，账号总数不变

#### Scenario: 无管理权限

- **WHEN** `post-lab` 请求 `POST /api/v1/users`
- **THEN** HTTP 403，`code` 为 40301

### Requirement: 岗位账号新增与区域唯一性

系统 MUST 支持 `POST /api/v1/users` 新增岗位账号（`accountType=post`）：必须指定存在的 `areaId` 且不得传 `staffId`；若该区域已有启用且未删除的其他岗位账号 MUST 返回 40904「该区域已有岗位账号」；已停用的旧岗位账号不阻止新建；成功后写 `user.create` 并返回账号详情。

#### Scenario: 新增岗位账号成功

- **WHEN** `admin` 请求 `POST /api/v1/users`，请求体 `{"username":"post-new","realName":"新点位保安亭","accountType":"post","areaId":2,"dept":"保卫处 · 安保一队","roleIds":[2],"password":"Post@123"}`
- **THEN** HTTP 200，`code` 为 0，`data` 的 `accountType` 为 `post`、`areaId` 为 2、`areaName` 为「实验楼」、`staffId` 为 `null`、`roles` 为 `["guard"]`；该账号登录返回 `needSelectStaff=true`、`staffId=null`

#### Scenario: 同区域已有启用岗位账号返回 40904

- **WHEN** `admin` 请求 `POST /api/v1/users` 新增岗位账号并指定 `areaId=2`（已存在启用的 `post-lab`）
- **THEN** HTTP 409，`code` 为 40904，`message` 为「该区域已有岗位账号」，账号总数不变

#### Scenario: 已有岗位账号停用后可在同区域新建

- **WHEN** 先将 `areaId=2` 的 `post-lab` 置为 `status=0`，再由 `admin` 请求 `POST /api/v1/users` 新增 `areaId=2` 的岗位账号
- **THEN** HTTP 200，`code` 为 0，新岗位账号创建成功；随后尝试重新启用原 `post-lab` 返回 40904

#### Scenario: 岗位账号字段混填或区域不存在

- **WHEN** `admin` 请求 `POST /api/v1/users`，分别传入岗位账号同时带 `staffId:2`、岗位账号缺 `areaId`、岗位账号 `areaId:999999`
- **THEN** 均 HTTP 400，`code` 为 40001，`message` 指出对应字段（岗位账号必须且只能指定区域/所属区域不存在）

### Requirement: 账号资料与角色修改

系统 MUST 提供 `PUT /api/v1/users/{id}`（`account:manage`），请求体 `{realName, dept?, phone?, staffId?, areaId?, roleIds}`；`username` 与 `accountType` 不可修改。个人账号 `staffId` 可选：传存在的自然人则改绑，传 `null` 或不传则解除绑定写 `user.staff_id=NULL`，且不得传 `areaId`；岗位账号必须指定区域、不得传 `staffId`。角色校验、区域唯一性与实体存在性校验同新增；成功替换角色关联、写 `user.update` 并返回详情；账号不存在/已删除 40401。

#### Scenario: 修改个人账号资料与角色

- **WHEN** `admin` 先创建个人账号 `test_personal`（角色 `viewer`、绑定 `staffId=2`），再请求 `PUT /api/v1/users/{id}` 请求体 `{"realName":"测试人员改","dept":"保卫处 · 内勤","phone":"13900000002","staffId":3,"roleIds":[3,2]}`（同时额外传入 `"username":"hacked"` 与 `"accountType":"post"`）
- **THEN** HTTP 200，`code` 为 0，`data` 的 `username` 仍为 `test_personal`、`accountType` 仍为 `personal`、`realName` 为「测试人员改」、`staffId` 为 3、`roles` 为 `["guard","viewer"]`（按角色 id 升序）；`user_role` 仅保留两个新角色；`system_log` 新增 `action='user.update'`

#### Scenario: 编辑个人账号解除自然人绑定

- **WHEN** `admin` 对已绑定 `staffId=2` 的个人账号请求 `PUT /api/v1/users/{id}`，请求体只含 `realName`、`roleIds` 且不含 `staffId`（或 `"staffId":null`）
- **THEN** HTTP 200，`code` 为 0，`data.staffId` 为 `null`、`data.staffName` 为 `null`；库中该账号 `staff_id` 为 `NULL`；账号类型仍为 `personal`

#### Scenario: 修改岗位账号所属区域触发 40904 或成功

- **WHEN** `admin` 先创建第二区域的岗位账号（`areaId=4`），再将其 `PUT` 到 `areaId=2`（已有启用 `post-lab`）；随后将其改到 `areaId=4` 并更新角色
- **THEN** 第一次 HTTP 409、`code` 为 40904；第二次 HTTP 200、`code` 为 0 且 `areaId` 为 4

#### Scenario: 修改校验失败与权限边界

- **WHEN** `admin` 请求 `PUT /api/v1/users/999999`；或请求 `PUT /api/v1/users/{id}` 传 `roleIds:[]`、个人账号传 `areaId:2`、个人账号传不存在的 `staffId:999999`；`post-lab` 请求 `PUT /api/v1/users/1`
- **THEN** 不存在的账号 HTTP 404 且 `code` 为 40401；校验失败 HTTP 400 且 `code` 为 40001；`post-lab` HTTP 403 且 `code` 为 40301

### Requirement: 账号启用与停用

系统 MUST 提供 `PATCH /api/v1/users/{id}/status`（`account:manage`），请求体 `{status: 0|1}`；`status` 非 0/1 返回 40001；不可停用当前登录账号（40901）；重新启用岗位账号时同区域已有其他启用岗位账号返回 40904；成功写 `user.status` 并返回详情，停用后该账号已签发 token 立即失效。

#### Scenario: 停用与重新启用普通账号

- **WHEN** `admin` 对 `test_personal` 请求 `PATCH /api/v1/users/{id}/status` 传 `{"status":0}`，再传 `{"status":1}`
- **THEN** 第一次 HTTP 200、`code` 为 0、`data.status` 为 0，用该账号此前登录得到的 token 请求 `GET /api/v1/auth/me` 返回 HTTP 401 且 `code` 为 40101；第二次 HTTP 200、`data.status` 为 1；`system_log` 新增 2 条 `action='user.status'`

#### Scenario: 不能停用当前登录账号

- **WHEN** `admin` 请求 `PATCH /api/v1/users/{admin 账号 id}/status` 传 `{"status":0}`
- **THEN** HTTP 409，`code` 为 40901，`message` 为「不能停用当前登录账号」，库中 admin 的 `status` 仍为 1

#### Scenario: 重新启用岗位账号冲突与参数非法

- **WHEN** 某区域已存在启用岗位账号 B，`admin` 请求启用该区域另一停用岗位账号 A；或传 `{"status":2}`、`{}`；或请求不存在的用户 id
- **THEN** 冲突 HTTP 409 且 `code` 为 40904；非法请求体 HTTP 400 且 `code` 为 40001；不存在 HTTP 404 且 `code` 为 40401

### Requirement: 重置密码与首次改密标记

系统 MUST 提供 `POST /api/v1/users/{id}/reset-password`（`account:manage`），请求体可选 `{password?}`：省略或为 `null` 时使用默认初始密码 `Campus@123`；传入时须 8–32 位否则 40001；账号不存在/已删除 40401；成功更新 bcrypt 哈希、置 `must_change_pwd=1`、清零 `fail_count` 与 `locked_until`，写 `user.reset_password`（`detail` 不含密码），返回 `data={userId, username, password, mustChangePwd: true}`。

#### Scenario: 使用默认初始密码重置

- **WHEN** `admin` 请求 `POST /api/v1/users/{test_personal id}/reset-password`（不传请求体）
- **THEN** HTTP 200，`code` 为 0，`data.password` 为 `Campus@123`、`data.mustChangePwd` 为 `true`、`data.userId` 为该账号 id；库中该账号 `must_change_pwd=1`、`fail_count=0`、`locked_until` 为 `NULL`；旧密码登录失败，`Campus@123` 登录成功且响应 `user.mustChangePwd` 为 `true`；`system_log` 新增 `action='user.reset_password'` 且 `detail` 中不含 `Campus@123`

#### Scenario: 自定义初始密码与非法长度

- **WHEN** `admin` 请求重置密码，请求体 `{"password":"NewInit@789"}`；随后再请求 `{"password":"short"}`
- **THEN** 第一次 HTTP 200、`code` 为 0、`data.password` 为 `NewInit@789`，新密码可登录；第二次 HTTP 400、`code` 为 40001 且原密码不变

#### Scenario: 重置密码解锁账号与权限边界

- **WHEN** 某测试账号 `fail_count=5`、`locked_until` 为未来时间，`admin` 请求重置该账号密码；`post-lab` 请求重置密码；请求重置不存在的 id
- **THEN** 重置后登录成功且该账号 `fail_count=0`、`locked_until=NULL`；`post-lab` HTTP 403 且 `code` 为 40301；不存在 HTTP 404 且 `code` 为 40401

### Requirement: 账号逻辑删除

系统 MUST 提供 `DELETE /api/v1/users/{id}`（`account:manage`）：删除当前登录账号返回 40901；账号被 `event_review.reviewer_id`、`disposal_task` 的 `assigner_id`/`assignee_id`、`task_progress.operator_id`、`disposal_feedback.submitter_id` 任一引用时返回 40901 并提示改为停用；否则置 `deleted_at` 与 `status=0`，写 `user.delete`；不存在/已删除 40401。

#### Scenario: 删除无关联记录的账号成功

- **WHEN** `admin` 创建无业务记录的新账号 `test_delete`，随后请求 `DELETE /api/v1/users/{id}`
- **THEN** HTTP 200，`code` 为 0，`data` 为 `null`；库中该账号 `deleted_at` 非空且 `status=0`；`GET /users` 列表不再包含该账号，`GET /users/{id}` 返回 404 40401；该用户名登录返回 HTTP 401 且 `code` 为 40101；再次用同一用户名新增返回 40902；`system_log` 新增 `action='user.delete'`

#### Scenario: 不能删除当前登录账号

- **WHEN** `admin` 请求 `DELETE /api/v1/users/{admin 账号 id}`
- **THEN** HTTP 409，`code` 为 40901，`message` 为「不能删除当前登录账号」，admin 账号未被逻辑删除

#### Scenario: 存在关联记录的账号删除被拒

- **WHEN** `admin` 请求 `DELETE /api/v1/users/{存在复核记录或任务记录的账号 id}`（如已被 seed 记录引用的账号或先以某账号完成一次复核）
- **THEN** HTTP 409，`code` 为 40901，`message` 含「关联记录」并提示「可改为停用」；该账号 `deleted_at` 仍为空

#### Scenario: 无权限与不存在

- **WHEN** `post-lab` 请求 `DELETE /api/v1/users/{id}`；`admin` 请求 `DELETE /api/v1/users/999999`
- **THEN** `post-lab` HTTP 403 且 `code` 为 40301；不存在 HTTP 404 且 `code` 为 40401

### Requirement: 人员档案查询扩展

系统 MUST 保持 `GET /api/v1/staff` 默认行为（登录即可、仅返回 `enabled=1` 的 `{id,name}`、支持 `areaId`）；新增可选 `includeDisabled=true`（必须登录且具备 `account:view`，否则 40301），此时返回全部或按 `areaId` 过滤的人员，每项含 `id`、`name`、`phone`、`areaId`、`areaName`、`enabled`，按 `id` 升序。

#### Scenario: 默认查询保持兼容

- **WHEN** `post-lab` 请求 `GET /api/v1/staff?areaId=2`
- **THEN** HTTP 200，`code` 为 0，`data` 为 `[{"id":2,"name":"陈明"}]`（人员 2 被置停用后为 `[]`，恢复后复原）

#### Scenario: 管理员查看含离职人员的完整档案

- **WHEN** `admin` 请求 `GET /api/v1/staff?includeDisabled=true`
- **THEN** HTTP 200，`code` 为 0，`data` 长度不少于 8，每项含 `id`、`name`、`phone`、`areaId`、`areaName`、`enabled`，按 `id` 升序；含 `enabled=0` 的人员时同样返回；带 `areaId=2` 时只返回该区域人员

#### Scenario: 无权限使用扩展参数

- **WHEN** `post-lab` 请求 `GET /api/v1/staff?includeDisabled=true`；不带 token 请求同一端点
- **THEN** `post-lab` HTTP 403，`code` 为 40301；不带 token HTTP 401，`code` 为 40101

### Requirement: 人员新增与修改

系统 MUST 提供 `POST /api/v1/staff` 与 `PUT /api/v1/staff/{id}`（`account:manage`），请求体 `{name, phone?, areaId?}`；`name` 必填 ≤32、`phone` ≤20、`areaId` 可空但非空时必须存在（40001）；新增默认 `enabled=1`；`PUT` 不存在 40401 且不改在职状态；成功写 `staff.create`/`staff.update` 并返回人员项（含 `areaName`、`enabled`）。

#### Scenario: 新增与修改人员

- **WHEN** `admin` 请求 `POST /api/v1/staff`，请求体 `{"name":"测试安保","phone":"13700000009","areaId":2}`；再请求 `PUT /api/v1/staff/{id}`，请求体 `{"name":"测试安保改","phone":"13700000010","areaId":3}`
- **THEN** 第一次 HTTP 200，`code` 为 0，`data` 的 `name` 为「测试安保」、`areaId` 为 2、`areaName` 为「实验楼」、`enabled` 为 1；第二次 HTTP 200，`data.name` 为「测试安保改」、`areaId` 为 3、`areaName` 为「宿舍区」、`enabled` 仍为 1；`system_log` 新增 `staff.create` 与 `staff.update`

#### Scenario: 人员字段非法与区域不存在

- **WHEN** `admin` 请求 `POST /api/v1/staff`，分别传 `name` 为空、`name` 为 33 个字、`phone` 为 21 位、`areaId:999999`
- **THEN** 均 HTTP 400，`code` 为 40001，`message` 指出字段，未创建人员

#### Scenario: 人员不存在与权限边界

- **WHEN** `admin` 请求 `PUT /api/v1/staff/999999`；`post-lab` 请求 `POST /api/v1/staff` 与 `PUT /api/v1/staff/1`
- **THEN** 不存在 HTTP 404 且 `code` 为 40401；`post-lab` HTTP 403 且 `code` 为 40301

### Requirement: 人员在离职状态

系统 MUST 提供 `PATCH /api/v1/staff/{id}/status`（`account:manage`），请求体 `{enabled: 0|1}`；非 0/1 返回 40001，不存在 40401；成功写 `staff.status` 并返回人员项。置为离职后，默认 `GET /staff` 不再返回该人员，`includeDisabled=true` 仍可查询；历史复核/任务记录中的 `staffName` 仍显示其姓名。

#### Scenario: 办理离职与恢复在职

- **WHEN** `admin` 对测试人员请求 `PATCH /api/v1/staff/{id}/status` 传 `{"enabled":0}`，再传 `{"enabled":1}`
- **THEN** 第一次 HTTP 200、`code` 为 0、`data.enabled` 为 0，默认 `GET /api/v1/staff?areaId=2` 的返回中不含该人员，而 `GET /api/v1/staff?includeDisabled=true&areaId=2` 仍包含该人员（`enabled` 为 0）；第二次 HTTP 200、`data.enabled` 为 1，默认 `GET /staff` 重新包含该人员；`system_log` 新增 2 条 `staff.status`

#### Scenario: 离职人员历史姓名保留

- **WHEN** 一名已有复核记录的人员（如 `staff_id=1` 王强）被置 `enabled=0` 后，请求该历史事件的 `GET /api/v1/events/{id}` 详情
- **THEN** 详情 `reviews` 中对应记录的 `staffName` 仍为「王强」；将人员恢复 `enabled=1`

#### Scenario: 非法值、不存在与权限边界

- **WHEN** `admin` 请求 `PATCH /api/v1/staff/{id}/status` 传 `{"enabled":2}` 或 `{}`；请求 `/api/v1/staff/999999/status`；`post-lab` 请求有效人员状态变更
- **THEN** 非法值 HTTP 400 且 `code` 为 40001；不存在 HTTP 404 且 `code` 为 40401；`post-lab` HTTP 403 且 `code` 为 40301

### Requirement: 账号操作日志动作标签

账号与人员管理的成功写操作 MUST 写入 `system_log`（`module='account'`、`success=1`、`user_id` 为操作账号、`target_type` 为 `user`/`staff`、`target_id` 为对象 id 字符串、`detail` 不含密码）；`GET /api/v1/logs?module=account` MUST 返回动作中文名「新增账号」「修改账号」「启用/停用账号」「重置密码」「删除账号」「新增人员」「修改人员」「启用/停用人员」，未知动作回退原码；失败请求 MUST NOT 写成功日志。

#### Scenario: 账号与人员动作中文名

- **WHEN** `admin` 完成新增账号、修改账号、启停账号、重置密码、删除账号、新增人员、修改人员、启停人员各至少一次后，请求 `GET /api/v1/logs?module=account&size=100`
- **THEN** HTTP 200，`data.items` 的 `module` 均为 `account`，`actionLabel` 对应出现上述中文名，`detail` 中不出现任何明文密码；`total` 等于 `system_log` 中 `account` 模块行数

#### Scenario: 失败请求不写成功日志

- **WHEN** `admin` 请求新增重复用户名账号（40902）、`post-lab` 请求新增人员（40301）
- **THEN** `system_log` 中 `module='account'` 的行数不变

### Requirement: admin01 初始化账号

`server/scripts/init_data.py` MUST 在原有 `admin` 与 6 个岗位账号之外再创建第二个个人管理员账号 `admin01`（`real_name='张伟'`、`account_type='personal'`、`staff_id=NULL`、`dept='保卫处 · 信息科'`、角色 `admin`、密码 `Admin@123`）；脚本 MUST 幂等，已存在的用户名不覆盖密码与角色。脚本创建 `admin` 时同样 MUST 令其 `staff_id=NULL`，不绑定任何自然人。

#### Scenario: 运行初始化脚本后 admin01 可登录

- **WHEN** 在全新库运行 `python scripts/init_data.py` 两次
- **THEN** 首次创建 `admin` 与 `admin01` 两个个人账号，二者 `staff_id` 均为 `NULL`；第二次全部跳过；使用 `admin01` / `Admin@123` 登录返回 HTTP 200，`user.accountType` 为 `personal`、`user.staffId` 为 `null`、`user.needSelectStaff` 为 `false`、`user.roles` 含 `admin`

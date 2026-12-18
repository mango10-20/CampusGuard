# Spec Delta

## MODIFIED Requirements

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

### Requirement: admin01 初始化账号

`server/scripts/init_data.py` MUST 在原有 `admin` 与 6 个岗位账号之外再创建第二个个人管理员账号 `admin01`（`real_name='张伟'`、`account_type='personal'`、`staff_id=NULL`、`dept='保卫处 · 信息科'`、角色 `admin`、密码 `Admin@123`）；脚本 MUST 幂等，已存在的用户名不覆盖密码与角色。脚本创建 `admin` 时同样 MUST 令其 `staff_id=NULL`，不绑定任何自然人。

#### Scenario: 运行初始化脚本后 admin01 可登录

- **WHEN** 在全新库运行 `python scripts/init_data.py` 两次
- **THEN** 首次创建 `admin` 与 `admin01` 两个个人账号，二者 `staff_id` 均为 `NULL`；第二次全部跳过；使用 `admin01` / `Admin@123` 登录返回 HTTP 200，`user.accountType` 为 `personal`、`user.staffId` 为 `null`、`user.needSelectStaff` 为 `false`、`user.roles` 含 `admin`

# Spec Delta

## MODIFIED Requirements

### Requirement: 复核请求校验与选人约束

`POST /api/v1/events/{id}/review` MUST 要求登录且具备 `event:review` 权限，请求体 `{ "result": "valid"|"invalid", "staffId"?: int, "note"?: string }`。`result` 缺失或非法、`note` 超过 500 字返回 40001。岗位账号 `staffId` 缺失或不属于本区域在岗人员返回 40001 且不落库；个人账号忽略请求体 `staffId`，取 `user.staff_id`——该值可为 `null`（管理员等未绑定自然人的个人账号），此时 `event_review.staff_id` 写 `NULL`，不视为错误。无 `event:review` 返回 40301，事件不存在返回 40401。

#### Scenario: 个人账号复核不传 staffId

- **WHEN** `admin`（个人账号，`user.staff_id` 为 `null`）请求复核 `{"result":"valid","note":"现场确认"}`，事件为待复核
- **THEN** HTTP 200，`code` 为 0，新增 `event_review` 行 `reviewer_id` 为 admin 的 user id、`staff_id` 为 `null`、`review_type` 为 `initial`、`result` 为 `valid`、`note` 为"现场确认"；事件详情 `reviews` 中该条 `staffName` 为 `null`、`reviewerName` 为账号姓名「张伟」

#### Scenario: 个人账号复核取已绑定的自然人

- **WHEN** 一个 `user.staff_id=2` 的个人账号请求复核 `{"result":"valid","staffId":999}`（请求体 staffId 被忽略）
- **THEN** HTTP 200，`code` 为 0，新增 `event_review.staff_id` 为 2（取登录账号绑定值，非请求体的 999）

#### Scenario: 岗位账号未提交 staffId

- **WHEN** `post-lab` 请求复核 `{"result":"valid"}`（不带 `staffId`）
- **THEN** HTTP 400，`code` 为 40001，`data` 为 `null`；事件仍为 `pending`，不新增 `event_review` 与 `disposal_task` 记录

#### Scenario: staffId 不属于本区域或不存在

- **WHEN** `post-lab`（区域 2）提交 `{"result":"valid","staffId":1}`（staff 1 属区域 1）或 `{"result":"valid","staffId":9999}`
- **THEN** HTTP 400，`code` 为 40001，`data` 为 `null`，事件与复核记录不变

#### Scenario: 非法 result 或超长意见

- **WHEN** 请求体 `{"result":"ok"}` 或 `note` 为 501 个字符
- **THEN** HTTP 400，`code` 为 40001，`data` 为 `null`

#### Scenario: 无复核权限或未登录

- **WHEN** 仅有 `event:view` 权限的普通查看账号请求复核，或不带 token 请求复核
- **THEN** 前者返回 HTTP 403、`code` 为 40301；后者返回 HTTP 401、`code` 为 40101

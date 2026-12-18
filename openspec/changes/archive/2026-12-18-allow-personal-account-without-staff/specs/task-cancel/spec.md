# Spec Delta

## MODIFIED Requirements

### Requirement: 取消任务端点与权限

`POST /api/v1/tasks/{id}/cancel` MUST 要求登录（缺/坏 token `40101`）且具备 `task:dispatch` 权限（否则 `40301`）；任务不存在 MUST 返回 `40401`。请求体为 `{reason, staffId?}`，`reason` 去首尾空白后 MUST 为 1–200 字，缺失、空白或超长 MUST 返回 HTTP 400、`code=40001`；个人账号 MUST 使用 `user.staff_id`（忽略 `staffId`），该值可为 `null`（管理员等未绑定自然人的个人账号），此时写入的 `staff_id` 为 `NULL`，不视为错误；岗位账号（如具备该权限）`staffId` 必填且为本区域在岗人员。失败请求 MUST NOT 写 `disposal_task`、`event`、`task_progress` 或 `system_log`。

#### Scenario: 管理员取消待接收任务成功

- **WHEN** `admin`（`user.staff_id` 为 `null`）取消一个 `pending_accept` 任务，提交 `{"reason": "重复派发，现场已核实无需处置"}`
- **THEN** HTTP 200、`code` 为 0，`data` 为 `{taskId, taskNo, status:"cancelled", eventId, eventStatus:"pending_dispatch", reason}`；`data.reason` 为去空白后的原因；新增 `task_progress.staff_id` 为 `null`

#### Scenario: 个人账号取消取已绑定自然人

- **WHEN** 一个 `user.staff_id=2` 的个人账号取消任务并提交 `{"reason":"现场核实无需处置","staffId":999}`
- **THEN** HTTP 200、`code` 为 0；新增 `task_progress.staff_id` 为 2（取登录账号绑定值，忽略请求体 staffId）

#### Scenario: 无权限账号与未登录被拒

- **WHEN** `post-lab`（岗位账号，无 `task:dispatch`）、`viewer` 或 `post-teach` 调用取消端点，或不带 token 调用
- **THEN** 前者返回 HTTP 403、`code` 为 40301、`data` 为 `null`；不带 token 返回 HTTP 401、`code` 为 40101；均不写库

#### Scenario: 任务不存在

- **WHEN** `admin` 对不存在任务 id 调用取消端点
- **THEN** HTTP 404、`code` 为 40401

#### Scenario: 取消原因为空或超长

- **WHEN** `admin` 对 `pending_accept` 任务分别提交缺 `reason`、`reason` 为全空白、`reason` 超过 200 字
- **THEN** 均返回 HTTP 400、`code` 为 40001；任务状态、进度与日志均不变

### Requirement: 取消状态转移与事件联动

仅 `pending_accept`（K2）与 `processing`（K7）任务可取消。成功时 MUST 在同一事务内把任务条件更新为 `cancelled`、事件条件更新为 `pending_dispatch`，并写入一条 `task_progress(action='cancel')` 与一条 `system_log(module='task', action='task.cancel', success=1)`。进度记录的 `staff_id` 为操作账号的 `user.staff_id`，未绑定自然人时为 `NULL`。取消 MUST NOT 修改既有时间戳、写 `event_review`/`disposal_feedback` 或创建新任务。其余状态、条件更新 0 行或状态不一致 MUST 返回 HTTP 409、`code=40901` 并回滚；状态不允许时 `message` 为「该任务状态已变更」且 `data.status` 为当前状态。

#### Scenario: 待接收任务取消联动待派发

- **WHEN** `admin`（未绑定自然人）取消一个 `pending_accept` 任务
- **THEN** `disposal_task.status='cancelled'`、`event.status='pending_dispatch'`；新增一条 `task_progress`（`action='cancel'`、`from_status='pending_accept'`、`to_status='cancelled'`、`content` 等于原因、`operator_id` 为 admin 的 user id、`staff_id` 为 `null`）；新增一条 `system_log`（`module='task'`、`action='task.cancel'`、`target_type='task'`、`target_id` 为任务 id 字符串、`success=1`，`detail` 含 `fromStatus='pending_accept'`、`toStatus='cancelled'`、`eventFromStatus='pending_accept'`、`eventToStatus='pending_dispatch'`、`reason` 等于原因、`taskNo`、`eventId`）；任务的 `finished_at`/`accepted_at` 保持原值；无新增 `event_review` 或 `disposal_feedback`

#### Scenario: 处理中任务取消

- **WHEN** `admin` 取消一个 `processing` 任务（已接单、已有 `handler_staff_id`）
- **THEN** 任务变为 `cancelled`、事件变为 `pending_dispatch`；`task_progress` 的 `from_status='processing'`、`to_status='cancelled'`；`handler_staff_id` 与 `accepted_at` 保持不变

#### Scenario: 待复查、已完成与已取消任务不可取消

- **WHEN** `admin` 分别对 `pending_recheck`、`done`、`cancelled` 任务调用取消端点
- **THEN** 均返回 HTTP 409、`code` 为 40901、`message` 为「该任务状态已变更」、`data.status` 为对应当前状态；不新增进度/日志，事件状态不变

#### Scenario: 任务与事件状态不一致时回滚

- **WHEN** 任务为 `pending_accept` 而对应事件被直接改为 `processing` 后 `admin` 调用取消端点
- **THEN** HTTP 409、`code` 为 40901、`message` 为「事件状态与任务不一致，请刷新重试」，`data` 含 `status` 与 `eventStatus`；任务仍为 `pending_accept`、事件仍为 `processing`、无新增进度或日志

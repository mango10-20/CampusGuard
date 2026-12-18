# Spec Delta

## MODIFIED Requirements

### Requirement: 人工指派任务

系统 MUST 提供 `POST /api/v1/tasks`（`task:dispatch`），请求体 `{eventId, assigneeId, staffId?}`，仅允许对 `pending_dispatch` 事件人工指派；承接账号 MUST 启用、未删除且具备 `task:handle` 权限。成功时 MUST 同事务按默认规则生成 `disposal_task` 与 `task_progress(create)`、条件更新事件为 `pending_accept`、写 `system_log(task.assign)`；事件状态不符、已有未完成任务或条件更新 0 行 MUST 回滚并返回 40901。岗位账号 `staffId` 必填，个人账号取 `user.staff_id`；该值可为 `null`（未绑定自然人的管理员账号），此时 `task_progress.staff_id` 写 `NULL`。

#### Scenario: 管理员对待派发事件人工指派成功

- **WHEN** `admin`（未绑定自然人）对一条 `pending_dispatch` 事件请求 `POST /api/v1/tasks`，请求体 `{"eventId": <id>, "assigneeId": <校门岗位账号 id>}`
- **THEN** HTTP 200，`code` 为 0，`data.taskNo` 匹配 `TK-` 前缀、`data.eventStatus` 为 `pending_accept`、`data.assigneeName` 为"校门保安亭"；数据库中该事件 `status` 为 `pending_accept`，新增 `disposal_task`（`assignee_id`、`assigner_id=admin id`、`status='pending_accept'`）、`task_progress`（`action='create'`、`staff_id` 为 `null`）、`system_log(task.assign)`

#### Scenario: 非待派发事件返回 40901

- **WHEN** `admin` 对一条 `pending` 或 `archived` 事件请求 `POST /api/v1/tasks` 指派
- **THEN** HTTP 409，`code` 为 40901，`message` 为"该事件不在待派发状态"，`data.status` 为事件当前状态，且不新增任务或进度记录

#### Scenario: 事件已有未完成任务时拒绝指派

- **WHEN** 一条 `pending_dispatch` 事件已被预置一条 `pending_accept` 任务，`admin` 再次请求 `POST /api/v1/tasks`
- **THEN** HTTP 409，`code` 为 40901，`message` 为"该事件已存在未完成任务"，事件保持 `pending_dispatch`，不新增任务

#### Scenario: 承接账号不符合条件返回 40001

- **WHEN** `admin` 将 `assigneeId` 指向已停用账号、逻辑删除账号或不具备 `task:handle` 权限的账号，或将 `eventId` 指向不存在事件
- **THEN** 账号不符合条件时 HTTP 400、`code` 为 40001；事件不存在时 HTTP 404、`code` 为 40401；事件保持 `pending_dispatch`

#### Scenario: 无权限与未登录

- **WHEN** 岗位账号 `post-gate`（无 `task:dispatch`）、普通查看账号请求 `POST /api/v1/tasks`，或不带 token 请求
- **THEN** 前者 HTTP 403、`code` 为 40301；未登录 HTTP 401、`code` 为 40101

#### Scenario: 摄像头未归属区域时标题退化

- **WHEN** 待派发事件所属摄像头的 `area_id` 为空，`admin` 人工指派成功
- **THEN** 生成任务 `title` 为 `{摄像头名} {事件类型中文}核查`（不含区域前缀），其余字段按默认规则生成

### Requirement: 提交处置反馈

系统 MUST 提供 `POST /api/v1/tasks/{id}/feedback`（`task:handle`），请求体 `{staffId?, content, result?, mediaPaths?}`；仅承接账号本人可操作（40301），仅 `processing` 任务允许（否则 40901）。`content` 去空白 MUST 为 1–2000 字、`result`≤64 字、`mediaPaths`≤9 条（否则 40001）；岗位账号 `staffId` 必填本区域在岗（40001）。个人账号 `submitter_id` 取登录账号、`staff_id` 取 `user.staff_id`，可为 `null`（未绑定自然人），不视为错误。成功时 MUST 同事务写入 `disposal_feedback`、条件更新任务与事件为 `pending_recheck`（任务写 `submitted_at`）、写 `task_progress(submit)` 与 `system_log(task.feedback)`；任一步 0 行 MUST 回滚并 40901。

#### Scenario: 岗位账号提交反馈成功

- **WHEN** `post-lab` 对一条自己承接且为 `processing` 的任务请求 `POST /api/v1/tasks/{id}/feedback`，请求体 `{"staffId": 2, "content": "现场为实验仪器蒸汽，非真实烟雾，已提醒操作规范", "result": "已现场处置"}`
- **THEN** HTTP 200，`code` 为 0，`data.status` 为 `pending_recheck`、`data.eventStatus` 为 `pending_recheck`、`data.submittedAt` 非空；数据库新增 `disposal_feedback`（`task_id`、`submitter_id` 为 `post-lab` 账号 id、`staff_id=2`、`content` 与 `result` 为所传值、`media_paths` 为空）、任务 `status='pending_recheck'` 且 `submitted_at` 非空、事件 `status='pending_recheck'`、`task_progress` 新增 `action='submit'` 记录、`system_log` 新增 `action='task.feedback'`；事件时间线出现"提交处置反馈"条目

#### Scenario: 个人账号提交反馈无需 staffId

- **WHEN** 一条任务由 `user.staff_id=null` 的个人账号（如管理员）承接并处于 `processing`，该账号请求提交反馈且请求体不传 `staffId`
- **THEN** HTTP 200，`code` 为 0；`disposal_feedback.staff_id` 为 `null`、`submitter_id` 为该账号 id，任务与事件均变为 `pending_recheck`

#### Scenario: 个人账号提交反馈取已绑定自然人

- **WHEN** 一条任务由 `user.staff_id=2` 的个人账号承接，该账号提交反馈并传入 `{"staffId":999,...}`（请求体 staffId 被忽略）
- **THEN** HTTP 200，`code` 为 0；`disposal_feedback.staff_id` 为 2（取登录账号绑定值）

#### Scenario: 参数校验失败返回 40001

- **WHEN** `content` 为空或超过 2000 字、`result` 超过 64 字、`mediaPaths` 超过 9 条、岗位账号缺 `staffId` 或 `staffId` 不属于本区域
- **THEN** HTTP 400，`code` 为 40001，任务仍为 `processing`，不新增 `disposal_feedback` 或 `task_progress` 记录

#### Scenario: 重复提交或非处理中状态返回 40901

- **WHEN** 对已处于 `pending_recheck` 的任务再次请求提交反馈
- **THEN** HTTP 409，`code` 为 40901，`message` 为"该任务状态已变更"，`data.status` 为 `pending_recheck`，`disposal_feedback` 不新增记录

#### Scenario: 非承接账号与只读账号

- **WHEN** 其他账号（如 `admin` 非承接人）对 `post-lab` 正在处理的任务提交反馈，或 `viewer` 账号提交，或无 token 提交
- **THEN** 非承接账号与 `viewer` HTTP 403、`code` 为 40301；无 token HTTP 401、`code` 为 40101；任务状态不变

### Requirement: 复查

系统 MUST 提供 `POST /api/v1/tasks/{id}/recheck`（`task:recheck`），请求体 `{staffId?, result: pass|return, note?}`；仅 `pending_recheck` 任务允许（否则 40901），`return` 时 `note` 去空白 MUST 非空（否则 40001），`note`≤500 字。`pass` MUST 同事务将任务置 `done`（写 `finished_at`）、事件置 `archived`、写 `event_review(recheck, pass)`、`task_progress(complete)` 与 `system_log(task.recheck)`；`return` MUST 将任务与事件置回 `processing` 并写 `event_review(recheck, return)`、`task_progress(return)`；任一步 0 行 MUST 回滚并 40901。个人账号复查时 `reviewer_id` 取登录账号、`staff_id` 取 `user.staff_id`，可为 `null`（未绑定自然人），事件详情复核人回退显示账号姓名。

#### Scenario: 复查通过

- **WHEN** `admin`（未绑定自然人）对一条 `pending_recheck` 任务请求 `POST /api/v1/tasks/{id}/recheck`，请求体 `{"result": "pass", "note": "现场处置到位，同意归档"}`
- **THEN** HTTP 200，`code` 为 0，`data.status` 为 `done`、`data.eventStatus` 为 `archived`、`data.result` 为 `pass`、`data.reviewId` 非空；数据库任务 `status='done'` 且 `finished_at` 非空，事件 `status='archived'`，`event_review` 新增 `review_type='recheck'`、`result='pass'`、`reviewer_id` 为 admin id、`staff_id` 为 `null`（原为绑定人员时的值 1 不再固定），`task_progress` 新增 `action='complete'` 记录，`system_log` 新增 `action='task.recheck'` 且 `detail` 含 `result`/`fromStatus`/`toStatus`；事件时间线出现"复查通过"，事件详情该条复核 `staffName` 为 `null`、`reviewerName` 为「张伟」

#### Scenario: 复查退回

- **WHEN** `admin` 对一条 `pending_recheck` 任务请求 `{"result": "return", "note": "缺少现场照片，请补充"}`
- **THEN** HTTP 200，`code` 为 0，`data.status` 为 `processing`、`data.eventStatus` 为 `processing`、`data.result` 为 `return`；任务 `finished_at` 仍为空，事件 `status='processing'`，`event_review` 新增 `result='return'` 记录，`task_progress` 新增 `action='return'` 且 `content` 为所传 note；任务详情 `progress` 出现"复查退回"；`system_log` 记录 `action='task.recheck'` 且 `detail.result` 为 `return`

#### Scenario: 退回缺少意见返回 40001

- **WHEN** `result` 为 `return` 且 `note` 缺失、为空或仅空白字符，或 `note` 超过 500 字，或 `result` 不是 `pass`/`return`
- **THEN** HTTP 400，`code` 为 40001，任务仍为 `pending_recheck`，不新增 `event_review` 或 `task_progress` 记录

#### Scenario: 非待复查状态返回 40901

- **WHEN** 对 `processing` 或 `done` 状态的任务请求复查
- **THEN** HTTP 409，`code` 为 40901，`message` 为"该任务状态已变更"，`data.status` 为当前任务状态

#### Scenario: 无权限与未登录

- **WHEN** 使用不具备 `task:recheck` 的账号（如 `post-lab`、`viewer`）请求复查，或不带 token 请求
- **THEN** 无权限账号 HTTP 403、`code` 为 40301；无 token HTTP 401、`code` 为 40101

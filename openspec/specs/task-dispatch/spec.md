# task-dispatch Specification

## Purpose

定义 CampusGuard 后端处置任务相关能力：任务列表与详情查询、人工指派（T4）、接单（K1）、追加进度（K3）、提交处置反馈（K4）、复查（K5/K6）的参数校验、权限与承接账号校验、选人规则、状态联动与并发互斥，以及承接账号候选列表查询（`GET /api/v1/users`）。

## Requirements

### Requirement: 任务列表查询

系统 MUST 提供 `GET /api/v1/tasks`（需登录且 `task:view`），按 `status`/`assigneeId`/`eventId` 筛选并分页（`page` 从 1 起，`size` 默认 20、上限 100），默认按 `createdAt` 倒序返回 `{items,total,page,size}`。列表项 MUST 含 `taskNo`、`title`、`eventNo`、`eventLabel`、`priority`、`deadline`、`status`、`statusLabel`、`overdue`、`assigneeName`、`handlerStaffName` 等摘要字段；`overdue` 仅在 `pending_accept`/`processing` 且 `deadline` 早于当前时间时为 `true`。岗位账号 MUST 只返回本区域任务。

#### Scenario: 按状态与事件筛选任务

- **WHEN** `admin` 携带有效 token 请求 `GET /api/v1/tasks?status=pending_accept`
- **THEN** HTTP 200，`code` 为 0，`data.items` 中每条 `status` 为 `pending_accept` 且 `statusLabel` 为"待接收"，任务项含 `taskNo`、`title`、`eventNo`、`eventLabel`、`priority`、`assigneeName`、`deadline`、`overdue` 等字段；指定 `eventId` 时只返回该事件的任务

#### Scenario: 分页默认值与上限

- **WHEN** 不传分页参数请求 `GET /api/v1/tasks`，以及请求 `GET /api/v1/tasks?size=200`
- **THEN** 前者返回 `data.page=1`、`data.size=20`、`items` 不超过 20 条且按 `createdAt` 倒序；后者返回 `data.size=100` 且 `items` 不超过 100 条

#### Scenario: 非法分页参数返回 40001

- **WHEN** 请求 `GET /api/v1/tasks?page=0`
- **THEN** HTTP 400，`code` 为 40001，`data` 为 `null`

#### Scenario: 岗位账号只看到本区域任务

- **WHEN** 岗位账号 `post-lab`（所属区域 2，仅辖 CAM-02）请求 `GET /api/v1/tasks`
- **THEN** HTTP 200 且返回的 `items` 全部为事件摄像头归属区域 2 的任务，不包含其他区域任务；同一查询用 `admin` 请求可同时看到多个区域的任务

#### Scenario: 逾期任务标记

- **WHEN** 某 `pending_accept` 或 `processing` 任务的 `deadline` 早于当前时间，而某 `done` 任务的 `deadline` 也早于当前时间
- **THEN** 列表中前者 `overdue` 为 `true`，后者 `overdue` 为 `false`；任务详情接口同样返回正确的 `overdue`

#### Scenario: 未登录与无权限

- **WHEN** 不带 token 请求 `GET /api/v1/tasks`，或使用不具备 `task:view` 的账号（如 `viewer` 角色临时账号）请求
- **THEN** 前者 HTTP 401、`code` 为 40101；后者 HTTP 403、`code` 为 40301，`data` 为 `null`

### Requirement: 任务详情与处置记录

系统 MUST 提供 `GET /api/v1/tasks/{id}`（`task:view`），返回任务全字段（含 `content`、`overdue`）及 `event` 事件摘要、`progress` 进度数组、`feedbacks` 反馈数组；`progress` 按时间升序并含 `actionLabel`、操作账号与值守人姓名，`feedbacks` 按时间升序并含提交账号、值守人、`content`、`result`、`mediaPaths`。任务不存在 MUST 返回 40401，岗位账号访问非本区域任务 MUST 返回 40301。

#### Scenario: 查看任务详情与处置记录

- **WHEN** `admin` 请求一条已接单任务的 `GET /api/v1/tasks/{id}`
- **THEN** HTTP 200，`data` 含任务全部字段与 `overdue`，`data.event` 含事件编号与事件状态中文标签、摄像头名与截图 URL，`data.progress` 至少含 `create` 与 `accept` 两条并按时间升序，`actionLabel` 为中文名，操作账号与值守人姓名非空；无反馈时 `data.feedbacks` 为空数组

#### Scenario: 任务不存在

- **WHEN** 请求 `GET /api/v1/tasks/999999`
- **THEN** HTTP 404，`code` 为 40401，`data` 为 `null`

#### Scenario: 岗位账号跨区域访问任务

- **WHEN** `post-lab`（区域 2）请求所属事件摄像头归属区域 1 的任务详情
- **THEN** HTTP 403，`code` 为 40301，`data` 为 `null`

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

### Requirement: 接单

系统 MUST 提供 `POST /api/v1/tasks/{id}/accept`（`task:handle`），请求体 `{staffId?}`；仅承接账号本人可操作（否则 40301），岗位账号 `staffId` MUST 为本区域在岗人员（否则 40001）。仅任务与事件均为 `pending_accept` 时允许，否则返回 40901（`data.status` 为当前任务状态）。成功时 MUST 同事务条件更新任务为 `processing`（写 `accepted_at`、`started_at`、`handler_staff_id`）与事件为 `processing`，并写 `task_progress(accept)` 与 `system_log(task.accept)`；任一条件更新 0 行 MUST 回滚并返回 40901。

#### Scenario: 岗位账号正确接单

- **WHEN** `post-lab` 对本区域一条状态为 `pending_accept`、承接账号为自己的任务请求 `POST /api/v1/tasks/{id}/accept`，请求体 `{"staffId": 2}`
- **THEN** HTTP 200，`code` 为 0，`data.status` 为 `processing`、`data.eventStatus` 为 `processing`、`data.handlerStaffName` 为"陈明"；数据库中任务 `status='processing'`、`accepted_at` 与 `started_at` 非空、`handler_staff_id=2`，关联事件 `status='processing'`，`task_progress` 增加 `action='accept'` 记录（`staff_id=2`），`system_log` 增加 `action='task.accept'` 记录；任务详情 `progress` 出现"接单"且 `handlerStaffName` 为"陈明"

#### Scenario: 岗位账号选人不符合要求返回 40001

- **WHEN** `post-lab` 接单时不传 `staffId`，或传其他区域/不存在/已停用的 `staffId`
- **THEN** HTTP 400，`code` 为 40001，任务仍为 `pending_accept`、事件仍为 `pending_accept`，不产生进度或日志记录

#### Scenario: 非承接账号不能接单

- **WHEN** `admin`（具备 `task:handle` 但非该任务承接账号）对 `post-lab` 的待接收任务请求接单
- **THEN** HTTP 403，`code` 为 40301，任务与事件状态均不变

#### Scenario: 重复接单或状态不符返回 40901

- **WHEN** 对已处于 `processing` 的任务再次请求接单
- **THEN** HTTP 409，`code` 为 40901，`message` 为"该任务状态已变更"，`data.status` 为 `processing`，不新增 `task_progress` 记录

#### Scenario: 并发接单只有一个成功

- **WHEN** 同一时刻对同一 `pending_accept` 任务并发发出两次合法接单请求
- **THEN** 一个请求 HTTP 200、另一个 HTTP 409 且 `code` 为 40901、`data.status` 为 `processing`；数据库 `task_progress` 中 `action='accept'` 只有 1 条，任务只被接单一次

#### Scenario: 事件状态与任务不一致时整体回滚

- **WHEN** 任务为 `pending_accept` 而关联事件被直接改为 `processing`，此时请求接单
- **THEN** HTTP 409，`code` 为 40901，`message` 为"事件状态与任务不一致，请刷新重试"；事务回滚后任务仍为 `pending_accept`，未写入 `task_progress(accept)` 记录

#### Scenario: 未登录与无权限

- **WHEN** 不带 token 请求接单，或使用不具备 `task:handle` 的账号请求接单
- **THEN** 前者 HTTP 401、`code` 为 40101；后者 HTTP 403、`code` 为 40301

### Requirement: 追加进度备注

系统 MUST 提供 `POST /api/v1/tasks/{id}/progress`（`task:handle`），请求体 `{content}`；仅承接账号本人可操作（40301），仅 `processing` 任务允许（否则 40901，`data.status` 为当前状态）。`content` 去空白后 MUST 为 1–500 字（否则 40001）。成功时 MUST 写 `task_progress(note)` 与 `system_log(task.progress)`，`staff_id` 沿用任务的 `handler_staff_id`，且 MUST NOT 改变任务或事件状态。

#### Scenario: 接单后追加进度备注

- **WHEN** `post-lab` 对一条自己承接且为 `processing` 的任务请求 `POST /api/v1/tasks/{id}/progress`，请求体 `{"content": "已到达现场，正在排查"}`（接单时 `handler_staff_id=2`）
- **THEN** HTTP 200，`code` 为 0，`data.status` 为 `processing`；`task_progress` 新增 `action='note'`、`from_status='processing'`、`to_status='processing'`、`operator_id` 为 `post-lab` 账号 id、`staff_id=2`、`content` 为所传内容的记录；任务与事件状态仍为 `processing`；`system_log` 新增 `action='task.progress'`

#### Scenario: 进度内容为空或超长返回 40001

- **WHEN** `content` 为空字符串、仅空白字符或超过 500 字
- **THEN** HTTP 400，`code` 为 40001，不新增 `task_progress` 记录

#### Scenario: 非处理中状态返回 40901

- **WHEN** 对 `pending_accept` 或 `done` 状态的任务请求追加进度
- **THEN** HTTP 409，`code` 为 40901，`message` 为"该任务状态已变更"，`data.status` 为当前任务状态

#### Scenario: 非承接账号与无权限

- **WHEN** 其他账号对本任务请求追加进度，或不带 token 请求
- **THEN** 非承接账号 HTTP 403、`code` 为 40301；未登录 HTTP 401、`code` 为 40101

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

系统 MUST 提供 `POST /api/v1/tasks/{id}/recheck`（`task:recheck`），请求体 `{staffId?, result: pass|return, note?}`；仅 `pending_recheck` 任务允许（否则 40901），`return` 时 `note` 去空白 MUST 非空（否则 40001），`note`≤500 字。`pass` MUST 同事务把任务置 `done`（写 `finished_at`）、事件置 `archived`，并写 `event_review(recheck, pass)`、`task_progress(complete)`、`system_log(task.recheck)`；`return` MUST 把任务与事件置回 `processing` 并写 `event_review(recheck, return)`、`task_progress(return)`；任一步 0 行 MUST 回滚并 40901。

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

### Requirement: 任务状态转移的并发互斥与事务一致性

所有任务状态转移（人工指派、接单、追加进度、提交反馈、复查）MUST 通过把原状态写入 `WHERE` 的条件更新实现互斥；并发对同一任务或同一事件执行转移时 MUST 只有一个请求成功，其余返回 HTTP 409、`code` 为 40901 且 `data.status` 为当前状态；失败请求 MUST NOT 留下 `task_progress`、`disposal_feedback`、`event_review` 或部分状态变更。

#### Scenario: 并发复查通过和退回只有一个成功

- **WHEN** 同一时刻对同一 `pending_recheck` 任务并发发出复查通过和退回两个请求
- **THEN** 一个请求 HTTP 200、另一个 HTTP 409（`code` 为 40901）；`event_review` 中该任务仅新增 1 条 `review_type='recheck'` 记录，`task_progress` 仅新增 1 条 `complete` 或 `return` 记录，任务最终状态与成功请求一致

#### Scenario: 并发提交反馈只有一个成功

- **WHEN** 同一时刻对同一 `processing` 任务并发发出两次合法反馈提交
- **THEN** 一个请求 HTTP 200、另一个 HTTP 409（`code` 为 40901、`data.status` 为 `pending_recheck`）；`disposal_feedback` 仅新增 1 条记录

#### Scenario: 事件与任务状态不一致时整体回滚

- **WHEN** 任务为 `pending_recheck` 而事件被直接改为 `processing`，此时请求复查通过
- **THEN** HTTP 409，`code` 为 40901，`message` 为"事件状态与任务不一致，请刷新重试"；事务回滚后任务仍为 `pending_recheck`、`finished_at` 为空，`event_review` 与 `task_progress` 均不新增记录

### Requirement: 承接账号候选列表查询

系统 MUST 提供 `GET /api/v1/users`（`account:view`），支持 `keyword`（匹配 `username`/`real_name`）、`role`、`status`、`accountType` 过滤与 `page`/`size` 分页（默认 20、上限 100），只返回未逻辑删除账号并按 id 升序，响应 `{items,total,page,size}`；每项 MUST 含 `id`、`username`、`realName`、`accountType`、`areaId`、`areaName`、`staffId`、`dept`、`status`、`roles`、`permissions`。无权限 MUST 返回 40301，未登录 40101，`page=0` 40001。

#### Scenario: 按状态与账号类型筛选

- **WHEN** `admin` 请求 `GET /api/v1/users?status=1&accountType=post`
- **THEN** HTTP 200，`code` 为 0，`data.total` 为 6，`items` 为 6 个岗位账号，每项 `accountType` 为 `post`、`areaId` 非空且 `areaName` 对应中文区域名、`roles` 含 `"guard"`、`permissions` 含 `"task:handle"`

#### Scenario: 关键字与角色筛选

- **WHEN** `admin` 请求 `GET /api/v1/users?keyword=post-lab`
- **THEN** 返回 `items` 仅含 `username=post-lab` 的账号；请求 `GET /api/v1/users?role=viewer` 时只返回拥有 `viewer` 角色的账号

#### Scenario: 逻辑删除账号不出现在列表

- **WHEN** 某账号被写入 `deleted_at` 后请求 `GET /api/v1/users`
- **THEN** 返回的 `items` 不包含该账号

#### Scenario: 分页与参数校验

- **WHEN** 不传分页参数请求，或请求 `size=200`，或请求 `page=0`
- **THEN** 默认 `page=1`、`size=20`；`size=200` 时返回 `size=100`；`page=0` 返回 HTTP 400、`code` 为 40001

#### Scenario: 无权限与未登录

- **WHEN** 岗位账号 `post-lab`（无 `account:view`）、不具备 `account:view` 的账号请求 `GET /api/v1/users`，或不带 token 请求
- **THEN** 无权限账号 HTTP 403、`code` 为 40301；无 token HTTP 401、`code` 为 40101

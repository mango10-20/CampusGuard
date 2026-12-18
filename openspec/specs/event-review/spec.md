# event-review Specification

## Purpose

提供 CampusGuard 后端事件查询与人工复核能力：事件列表、详情、时间线、复核参数与选人校验、复核状态转移与并发互斥、按区域自动派发/待派发、复核选人数据源及静态证据资源访问。

## Requirements

### Requirement: 事件列表查询

系统 MUST 提供 `GET /api/v1/events`（需登录且具备 `event:view`），响应 `{code,message,data}`，`data` 为 `{items,total,page,size}`。支持 `status`/`eventType`/`level`/`cameraId`/`startTime`/`endTime`/`keyword` 过滤；`page` 从 1 起，`size` 默认 20、上限 100，超过 100 按 100 处理；默认按 `start_time` 倒序。岗位账号（`account_type=post`）只返回本区域事件。

#### Scenario: 按状态与类型筛选待复核事件

- **WHEN** `admin` 携带有效 token 请求 `GET /api/v1/events?status=pending&eventType=smoke`
- **THEN** HTTP 200，`code` 为 0，`data.items` 中每条 `status` 为 `pending` 且 `eventType` 为 `smoke`，`data.total` 等于符合条件的总数；列表项含 `id`、`eventNo`、`cameraId`、`cameraName`、`regionId`、`regionName`、`eventType`、`eventLabel`、`eventLevel`、`startTime`、`endTime`、`durationSec`、`confidence`、`status`、`statusLabel`、`snapshotUrl`、`reviewer`、`createdAt`，其中 `eventLabel` 为中文类型名、`statusLabel` 为中文状态名

#### Scenario: 分页默认值与上限

- **WHEN** 不传分页参数请求 `GET /api/v1/events`
- **THEN** 返回 `data.page` 为 1、`data.size` 为 20、`data.items` 不超过 20 条，且按 `startTime` 倒序；当请求 `size=200` 时返回 `data.size` 为 100 且 `items` 不超过 100 条

#### Scenario: 非法分页参数返回 40001

- **WHEN** 请求 `GET /api/v1/events?page=0`
- **THEN** HTTP 400，`code` 为 40001，`data` 为 `null`

#### Scenario: 岗位账号只看到本区域事件

- **WHEN** 岗位账号 `post-lab`（所属区域 2，仅辖 CAM-02）请求 `GET /api/v1/events?status=pending`
- **THEN** HTTP 200 且返回的 `items` 全部 `cameraId` 为 2（不含其他区域事件）；同一查询用 `admin` 请求可同时看到多个区域的事件

#### Scenario: 未登录返回 40101

- **WHEN** 不带 token 请求 `GET /api/v1/events`
- **THEN** HTTP 401，`code` 为 40101，`data` 为 `null`

### Requirement: 事件详情与媒体

系统 MUST 提供 `GET /api/v1/events/{id}`（需登录且 `event:view`），返回单个事件详情（列表字段 + `targetId`、`ruleId`、`modelVersionId`）及 `media`、`reviews` 两个数组；岗位账号访问非本区域事件返回 40301，事件不存在返回 40401。

#### Scenario: 查看事件详情与复核记录

- **WHEN** `admin` 请求 `GET /api/v1/events/{id}`，该事件已有一条复核记录且无媒体文件
- **THEN** HTTP 200，`code` 为 0，`data` 含事件基本字段；`data.media` 为空数组；`data.reviews` 含一条记录，字段含 `id`、`reviewType`、`result`、`note`、`reviewerId`、`reviewerName`、`staffId`、`staffName`、`reviewedAt`

#### Scenario: 事件不存在

- **WHEN** 请求 `GET /api/v1/events/999999`
- **THEN** HTTP 404，`code` 为 40401，`data` 为 `null`

#### Scenario: 岗位账号跨区域查看被拒

- **WHEN** `post-lab`（区域 2）请求属于区域 1 的事件详情
- **THEN** HTTP 403，`code` 为 40301，`data` 为 `null`

### Requirement: 事件时间线

系统 MUST 提供 `GET /api/v1/events/{id}/timeline`（需登录且 `event:view`），返回 `data={items:[...]}`，按 `time` 升序合并该事件的复核记录（`type=review`）、处置任务（`type=task`）与处置反馈（`type=feedback`），每项含 `time`、`type`、`title`、`content`；无记录时 `items` 为空数组。权限与数据范围同详情（40401 / 40301）。

#### Scenario: 合并复核与任务记录

- **WHEN** 已复核有效并自动派发成功的事件请求 `GET /api/v1/events/{id}/timeline`
- **THEN** HTTP 200，`data.items` 同时包含 `type=review` 与 `type=task` 的项，按 `time` 升序；`review` 项 `title` 体现复核结果，`task` 项 `content` 含任务编号 `TK-`

#### Scenario: 无记录时返回空数组

- **WHEN** 尚未复核、无任务的 `pending` 事件请求时间线
- **THEN** HTTP 200，`code` 为 0，`data.items` 为 `[]`

#### Scenario: 事件不存在返回 40401

- **WHEN** 请求不存在事件的时间线
- **THEN** HTTP 404，`code` 为 40401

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

### Requirement: 复核无效与重复复核冲突

系统 MUST 仅允许处于 `pending` 的事件被复核。`invalid` 时事件 MUST 由 `pending` 更新为 `false_alarm`，写 `event_review(initial, invalid)` 与 `system_log`，不创建任务，响应 `data={eventId,status:"false_alarm",dispatch:null}`。事件非 `pending` 时返回 HTTP 409、`code=40901`，`data.status` 为当前状态；并发复核通过 `WHERE status='pending'` 条件更新保证只有一次成功。

#### Scenario: 复核无效直接误报归档

- **WHEN** `admin` 对一条 `pending` 事件提交 `{"result":"invalid","note":"蒸汽误报"}`
- **THEN** HTTP 200，`code` 为 0，`data.status` 为 `false_alarm`、`data.dispatch` 为 `null`；事件状态变为 `false_alarm`；`event_review` 新增 1 行 `result=invalid`；该事件无新增 `disposal_task`；`system_log` 新增 `module=event`、`action=event.review` 一行，`detail` 含 `fromStatus=pending` 与 `toStatus=false_alarm`

#### Scenario: 已被复核的事件再次复核

- **WHEN** 对状态为 `false_alarm` 或 `archived` 的事件再次提交 `{"result":"valid"}`
- **THEN** HTTP 409，`code` 为 40901，`data.status` 为当前状态；不新增 `event_review` 与 `disposal_task`，事件状态不变

#### Scenario: 并发复核只有一个成功

- **WHEN** 两个请求同时对同一条 `pending` 事件提交复核（一个 `valid`、一个 `invalid`）
- **THEN** 恰有一个返回 HTTP 200，另一个返回 HTTP 409 且 `code=40901`；`event_review` 该事件仅新增 1 行，事件按成功请求转移状态

### Requirement: 复核有效自动派发

复核 `valid` 且路由命中时，系统 MUST 将事件由 `pending` 更新为 `pending_accept`，并在同一事务写入 `event_review(valid)`、`disposal_task`、`task_progress(action=create)`、`system_log`。任务承接账号为区域启用岗位账号、复核账号记 `assigner_id`、状态 `pending_accept`，标题/内容/优先级/截止时间按默认规则生成，编号 `TK-yyyymmdd-nnnn`。响应 `data.dispatch={dispatched:true,taskId,taskNo,assigneeId,assigneeName,areaName,deadline}`。事件已有未完成任务时返回 40901 且不转移。

#### Scenario: 命中区域岗位账号自动生成任务

- **WHEN** `admin` 对 CAM-02（实验楼）的 `pending` 烟雾事件（等级 high）提交 `{"result":"valid"}`
- **THEN** HTTP 200，`data.status` 为 `pending_accept`，`data.dispatch.dispatched` 为 `true`，`dispatch.assigneeId` 为 `post-lab` 的 user id、`assigneeName` 为"实验楼保安亭"、`areaName` 为"实验楼"、`taskNo` 形如 `TK-yyyymmdd-nnnn`、`deadline` 为带时区时间且约为派发时刻 +30 分钟；库中事件状态 `pending_accept`，新增 `disposal_task` 一行 `status=pending_accept`、`title` 为"实验楼 B204 化学实验室 烟雾核查"、`priority=high`、`assigner_id` 为 admin 的 user id，新增 `task_progress` 一行 `action=create`

#### Scenario: 中等事件截止时间为 2 小时

- **WHEN** 对 CAM-03（宿舍区）的 `pending` 跌倒事件（等级 mid）提交 `{"result":"valid"}`
- **THEN** 生成的 `disposal_task.priority` 为 `mid`，`deadline` 约为派发时刻 +2 小时，标题为"宿舍区 学生宿舍 7 号楼 2F 楼道 跌倒核查"

#### Scenario: 事件已有未完成任务时拒绝派发

- **WHEN** 一条 `pending` 事件在库中已存在状态为 `pending_accept`/`processing`/`pending_recheck` 的任务，`admin` 提交 `{"result":"valid"}`
- **THEN** HTTP 409，`code` 为 40901，`data` 为 `null`；事件仍为 `pending`，不新增 `event_review`、`disposal_task`、`task_progress` 记录

### Requirement: 待派发分支与路由原因

复核 `valid` 但路由三条件（摄像头归属区域、区域启用、区域存在启用岗位账号）任一不成立时，系统 MUST 将事件由 `pending` 更新为 `pending_dispatch`，不创建任务，仍写 `event_review(valid)` 与 `system_log`，响应 `data={eventId,status:"pending_dispatch",dispatch:{dispatched:false,reason}}`。原因取值与优先级：`no_area`（摄像头未归属区域）→ `area_disabled`（区域停用）→ `no_post_account`（区域无启用岗位账号）。

#### Scenario: 区域无启用岗位账号落待派发

- **WHEN** `post-gate` 被置为停用（`status=0`）后，`admin` 对 CAM-06（区域 6）的 `pending` 事件提交 `{"result":"valid"}`
- **THEN** HTTP 200，`data.status` 为 `pending_dispatch`，`data.dispatch.dispatched` 为 `false`、`reason` 为 `no_post_account`；事件状态 `pending_dispatch`；无新增 `disposal_task`；`event_review` 新增 `result=valid` 一行

#### Scenario: 摄像头未归属区域优先报 no_area

- **WHEN** 将 CAM-05 的 `area_id` 置为 `NULL` 后复核其 `pending` 事件 `{"result":"valid"}`
- **THEN** `data.dispatch.dispatched` 为 `false`、`reason` 为 `no_area`，事件状态 `pending_dispatch`，不创建任务

#### Scenario: 区域停用报 area_disabled

- **WHEN** 将区域 2 的 `enabled` 置为 0（该区域仍有启用岗位账号 `post-lab`）后复核 CAM-02 的 `pending` 事件 `{"result":"valid"}`
- **THEN** `data.dispatch.dispatched` 为 `false`、`reason` 为 `area_disabled`，事件状态 `pending_dispatch`，不创建任务

### Requirement: 复核选人数据源

系统 MUST 提供 `GET /api/v1/staff`（登录即可访问、无需权限点），可选查询参数 `areaId`；只返回 `enabled=1` 的在岗人员，按 `id` 升序，每项含 `id`、`name`；离职（`enabled=0`）不返回。未登录返回 40101。

#### Scenario: 按区域获取在岗人员

- **WHEN** 已登录账号请求 `GET /api/v1/staff?areaId=2`
- **THEN** HTTP 200，`code` 为 0，`data` 为 `[{"id":2,"name":"陈明"}]`

#### Scenario: 停用人员不出现

- **WHEN** 区域 4 的唯一人员被置为 `enabled=0` 后请求 `GET /api/v1/staff?areaId=4`
- **THEN** HTTP 200，`data` 为 `[]`

#### Scenario: 未登录返回 40101

- **WHEN** 不带 token 请求 `GET /api/v1/staff?areaId=2`
- **THEN** HTTP 401，`code` 为 40101

### Requirement: 静态证据资源访问

业务服务 SHALL 把根目录 `static/` 挂载到 `/static`，无需 token；`snapshotUrl` 为 `/static/` 加 `event.snapshot_path`。文件存在返回 HTTP 200 与文件内容，不存在返回 HTTP 404。

#### Scenario: 无 token 访问事件截图

- **WHEN** 不带 token 请求 `GET /static/snapshots/{已存在文件名}`
- **THEN** HTTP 200，返回该文件内容（Content-Type 为图片类型）

#### Scenario: 不存在的静态文件

- **WHEN** 请求 `GET /static/snapshots/not-exists.svg`
- **THEN** HTTP 404

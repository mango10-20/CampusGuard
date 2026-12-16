# realtime-push Specification

## Purpose

为 CampusGuard 业务后端提供 WebSocket 实时推送：按账号鉴权建立连接，在事件与任务业务动作提交后向对应权限/区域/承接账号推送事件与任务消息，并通过后台扫描一次性推送任务超时提醒。

## Requirements

### Requirement: WebSocket 连接鉴权与心跳

业务服务 MUST 提供 WebSocket 端点 `/ws?token=<jwt>`。握手时 MUST 校验 token 有效且账号存在、未逻辑删除、`status=1`；缺失、非法、过期、停用或已删除 MUST 以关闭码 `4401` 结束连接且不注册订阅。连接建立后服务端 MUST 只推送 `{type,data,ts}` 信封（`ts` 为本地时间 ISO 8601 带时区），收到文本 `ping` MUST 回复 `pong`，其他客户端文本 MUST 忽略；断开连接 MUST 从注册表移除，后续不再向该连接发送。

#### Scenario: 合法 token 建立连接并心跳

- **WHEN** 使用有效 `admin` token 连接 `/ws?token=<jwt>`，随后发送文本 `ping`
- **THEN** 连接建立成功且收到文本 `pong`；服务端随后推送的消息为 JSON，含 `type`、`data`、`ts` 且 `ts` 形如 `2026-12-16T18:00:00+08:00`

#### Scenario: 非法/过期/停用 token 被关闭

- **WHEN** 不带 token、携带篡改 token、过期 token，或已停用/已删除账号的 token 连接 `/ws`
- **THEN** 连接被以关闭码 `4401` 结束，不接收任何业务推送

#### Scenario: 客户端非 ping 消息被忽略

- **WHEN** 已连接客户端发送 `hello` 或 `{"type":"event.review"}` 等非 `ping` 文本
- **THEN** 服务端不执行任何业务动作、不改变数据库，连接仍保持，随后发送 `ping` 仍收到 `pong`

### Requirement: 事件消息推送

`POST /api/v1/infer/events` 以 `state=open` 新建事件成功（`created=true`）时 MUST 推送 `event.new`，数据为 `{eventId,eventNo,eventType,eventLevel,cameraName,startTime}`；重复 `open`、`update`、`close` MUST NOT 重复推送 `event.new`。事件状态因复核、人工指派、接单、提交反馈、复查发生转移时 MUST 推送 `event.updated`，数据为 `{eventId,eventNo,status,statusLabel,eventType,eventLabel}`。两类消息 MUST 只推给启用且具备 `event:view` 的账号连接：个人账号可收全部事件，岗位账号仅收事件摄像头所属区域等于其 `area_id` 的事件。

#### Scenario: 新事件入库推送 event.new

- **WHEN** 算法通过内部接口新建一条 CAM-02（实验楼）事件
- **THEN** `admin`、个人 `viewer` 与 `post-lab`（区域 2）的在线连接收到 `event.new` 且 `data.eventNo` 为该事件编号、`cameraName` 为摄像头名；`post-dorm`（区域 3）与无 `event:view` 的账号连接不收到该消息

#### Scenario: 复核触发 event.updated 更新状态

- **WHEN** `admin` 对某 `pending` 事件复核无效
- **THEN** 事件可见账号的在线连接收到 `event.updated`，`data.eventId` 为该事件 id、`data.status` 为 `false_alarm`、`data.statusLabel` 为「误报归档」

#### Scenario: 重复上报不重复推送 event.new

- **WHEN** 对同一 `eventKey` 再次发送 `open`（返回 `created=false`）或发送 `update`/`close`
- **THEN** 在线连接不收到新的 `event.new` 消息

#### Scenario: 岗位账号区域隔离

- **WHEN** 新建一条 CAM-01（教学楼，区域 1）事件
- **THEN** `post-teach`（区域 1）收到 `event.new`，`post-lab`（区域 2）不收到；`admin` 收到

### Requirement: 任务派发消息推送

复核有效自动派发成功、人工指派成功或复查退回时 MUST 推送 `task.assigned`，数据为 `{taskId,taskNo,eventId,eventNo,title,priority,deadline,status,statusLabel,assigneeId}`，且 MUST 只推给该任务 `assignee_id` 对应账号的连接，其他账号 MUST NOT 收到 `task.assigned`。复核有效但自动派发失败（`reason` 为 `no_area`/`area_disabled`/`no_post_account`）时 MUST 推送 `task.unassigned`，数据为 `{eventId,eventNo,eventType,eventLabel,cameraName,reason}`，且 MUST 只推给启用且具备 `task:dispatch` 权限的账号连接，无该权限账号 MUST NOT 收到。

#### Scenario: 自动派发成功只推给承接岗位账号

- **WHEN** `admin` 复核一条区域 2 的 CAM-02 事件为有效，系统自动生成任务派给 `post-lab`
- **THEN** `post-lab` 在线连接收到 `task.assigned`（`data.assigneeId` 为 `post-lab` 账号 id、`data.taskNo` 为新任务编号、`data.statusLabel` 为「待接收」）；`admin`、`post-dorm`、`viewer` 连接不收到 `task.assigned`（`event.updated` 照常）

#### Scenario: 复查退回重新通知承接账号

- **WHEN** 管理员对 `pending_recheck` 任务复查退回为 `return`
- **THEN** 任务承接账号连接收到 `task.assigned`，`data.status` 为 `processing`、`data.statusLabel` 为「处理中」；事件可见账号同时收到 `event.updated`（`status=processing`）

#### Scenario: 无区域/无岗位账号时通知管理员待指派

- **WHEN** 复核有效但事件摄像头未归属区域、区域已停用或区域无启用岗位账号
- **THEN** 具备 `task:dispatch` 的管理员连接收到 `task.unassigned`，`data.reason` 为对应 `no_area`/`area_disabled`/`no_post_account` 且 `data.eventId` 为该事件 id；`post-lab`、`viewer` 等无 `task:dispatch` 账号不收到 `task.unassigned`

### Requirement: 任务超时扫描与推送容错

服务端 MUST 每 `WS_TIMEOUT_SCAN_SEC`（默认 5 秒）扫描 `status IN ('pending_accept','processing')` 且 `deadline < 当前时间` 的任务，向任务承接账号与具备 `task:dispatch` 权限的启用账号推送 `task.timeout`，数据为 `{taskId,taskNo,eventId,eventNo,title,status,statusLabel,deadline,assigneeId}`；同一任务同一 `deadline` 在一次服务进程内 MUST 最多推送一次。`task.timeout` MUST NOT 修改任务或事件状态、`deadline` 或写入 `system_log`。任何推送发送异常 MUST NOT 导致业务 HTTP 请求失败或事务回滚，已断开连接 MUST 被清理。

#### Scenario: 超时任务只推送一次且不改状态

- **WHEN** 存在一条 `processing` 且 `deadline` 早于当前时间的任务，其承接账号与 `admin` 保持在线，等待两个以上扫描周期
- **THEN** 承接账号连接与 `admin` 连接各收到且只收到一条 `task.timeout`（`data.taskId` 对应任务）；任务 `status`、事件 `status` 与 `system_log` 数量均无变化

#### Scenario: 非超时或非进行中任务不推送

- **WHEN** 任务 `deadline` 晚于当前时间，或状态为 `pending_recheck`/`done`/`cancelled`
- **THEN** 即使 `deadline` 已过也不推送 `task.timeout`

#### Scenario: 推送异常不影响 HTTP 业务

- **WHEN** 某个接收连接在推送前已断开或发送抛错，此时调用复核/接单/反馈等 HTTP 接口
- **THEN** HTTP 接口仍返回成功且数据库事务正常提交，其他有效连接仍收到应得消息，失效连接被移除

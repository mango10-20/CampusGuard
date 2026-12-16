# detection-ingest Specification

## Purpose

定义业务后端面向算法服务的内部事件上报与健康检查能力：以共享令牌与本机/私网来源限制代替 JWT，接收 `open`/`update`/`close` 推送并按 `eventKey` 幂等落库事件与媒体，生成事件编号，同时保证不改变人工复核与状态机语义。

## Requirements

### Requirement: 内部接口鉴权与来源限制

`/api/v1/infer/*` 端点 MUST NOT 接受 JWT，MUST 校验请求头 `X-Internal-Token` 与 `INTERNAL_TOKEN` 配置一致（未配置时使用开发默认值），且请求来源 MUST 为本机回环或私网地址。令牌缺失或错误 MUST 返回 HTTP 401 且 `code=40101`；来源为公网地址 MUST 返回 HTTP 403 且 `code=40301`；失败请求 MUST NOT 写入任何事件或媒体记录。

#### Scenario: 携带正确令牌的本机调用通过

- **WHEN** 算法服务从 `127.0.0.1` 携带与 `INTERNAL_TOKEN` 一致的 `X-Internal-Token` 请求 `GET /api/v1/infer/health`
- **THEN** HTTP 200，`code` 为 0

#### Scenario: 令牌缺失或错误被拒绝

- **WHEN** 请求 `POST /api/v1/infer/events` 时不带 `X-Internal-Token`，或携带错误值
- **THEN** HTTP 401，`code` 为 40101，`event` 与 `event_media` 行数不变

#### Scenario: 公网来源被拒绝

- **WHEN** 来自公网 IP（非回环、非私网）的请求携带正确 `X-Internal-Token` 请求任一 `/api/v1/infer/*` 端点
- **THEN** HTTP 403，`code` 为 40301，响应 `message` 说明仅允许本机或内网调用

### Requirement: 健康检查

系统 MUST 提供 `GET /api/v1/infer/health`，成功返回 `{code,message,data}` 包裹，`data` 含 `status:"up"`、`cameras`（`camera` 表记录数，当前为 6）与 `gpu`（配置的环境变量 `APP_GPU_NAME`，未配置时为 `null`）。该端点 MUST NOT 写库或修改任何业务数据。

#### Scenario: 业务服务就绪时返回 up

- **WHEN** 算法服务携带正确令牌请求 `GET /api/v1/infer/health`
- **THEN** HTTP 200，`code` 为 0，`data.status` 为 `"up"`，`data.cameras` 为 6，`data.gpu` 为 `null` 或字符串

#### Scenario: 未授权访问健康检查

- **WHEN** 不带 `X-Internal-Token` 请求 `GET /api/v1/infer/health`
- **THEN** HTTP 401，`code` 为 40101

### Requirement: 上报参数校验

`POST /api/v1/infer/events` MUST 校验请求体：`eventKey`、`cameraCode`、`eventType`、`state`、`startTime` 必填；`state` 仅 `open`/`update`/`close`；`eventLevel` 可空否则仅 `high`/`mid`/`low`；`durationSec` 为非负整数（缺省 0）；`confidence` 0–1；`ruleId` 对应的规则必须存在且属于该摄像头且 `event_type` 一致；`snapshotPath`/`clipPath` 须为相对 `static/` 的路径且不含 `..`、不以 `/` 开头、长度 ≤255。校验失败 MUST 返回 HTTP 400 且 `code=40001`，`message` 指出字段，且不产生任何写入。

#### Scenario: 非法状态或非法等级

- **WHEN** 携带正确令牌上报 `state:"paused"` 或 `eventLevel:"urgent"`
- **THEN** HTTP 400，`code` 为 40001，`event` 行数不变

#### Scenario: 规则与摄像头不匹配或不存在

- **WHEN** 上报 `cameraCode:"CAM-99"`，或上报 `cameraCode:"CAM-01"` 同时 `ruleId` 指向属于 CAM-02 的规则 14，或 `eventType` 与规则类型不一致
- **THEN** HTTP 400，`code` 为 40001，`message` 指出摄像头或规则不匹配

#### Scenario: 非法路径或越界数值

- **WHEN** 上报 `snapshotPath:"../secret.jpg"` 或 `snapshotPath:"/etc/passwd"`，或 `confidence:1.5`、`durationSec:-1`
- **THEN** HTTP 400，`code` 为 40001，无事件创建

### Requirement: 首次上报创建事件与编号

当 `state=open` 且无未结束事件时，系统 MUST 创建 `event` 行：`event_no` 为 `AL-{startTime本地yyyyMMdd}-{序号}`（该日期已有编号最大后缀 +1，无则 `0001`），`status='pending'`、`end_time` 为空，写入摄像头、规则、区域、模型、目标、类型、等级、开始时间、持续秒数、置信度、快照路径与 `event_key`。缺省字段 MUST 回退：等级取规则 `level_rules.default` 再 `mid`，区域取规则 `region_id`，模型取该规则模型类型的启用模型。`snapshotPath` 非空 MUST 插入一条 `media_type='snapshot'` 的 `event_media`；响应 `{eventId,eventNo,created:true}`，不创建复核或任务、不改状态。

#### Scenario: 新建事件并保存快照

- **WHEN** 携带正确令牌以 `CAM-01`、规则 1、`eventType:"fire"`、`state:"open"`、`eventKey:"CAM-01|1|fire|B0-14-6"`、`startTime:"2026-12-16T12:00:00+08:00"`、`eventLevel:"high"`、`confidence:0.813`、`snapshotPath:"snapshots/cam01-test.jpg"` 上报
- **THEN** HTTP 200，`code` 为 0，`data.created` 为 `true`，`data.eventNo` 匹配 `AL-20261216-0001`（或该日期已有最大序号 +1）；库中新增一条 `status='pending'`、`event_key` 为上述值、`snapshot_path` 为上述值的事件及一条 `event_media(media_type='snapshot')`，复核与任务行数不变

#### Scenario: 缺少可选字段使用规则默认值

- **WHEN** 对 `CAM-02` 规则 14 上报 `eventType:"intrusion"`、`state:"open"`，省略 `regionId`、`modelVersionId`、`eventLevel`
- **THEN** HTTP 200，事件 `region_id` 为规则 14 的 `region_id=1`，`model_version_id` 为启用的通用模型 id=1，`event_level` 为 `high`

### Requirement: 同一 eventKey 活跃期幂等

同一 `eventKey` 在存在未结束事件（`end_time IS NULL`）期间再次收到 `state=open` MUST 返回 HTTP 200、`code=0`、`data` 为已有事件的 `{eventId, eventNo, created: false}`，MUST NOT 新建事件、复制媒体或改动已有事件字段。事件结束（`close` 已写入 `end_time`）后再次收到同 `eventKey` 的 `open` MUST 创建一条新事件并返回 `created: true`。

#### Scenario: 重试 open 不重复建事件

- **WHEN** 对同一 `eventKey` 连续两次发送完全相同的 `state:"open"` 请求（第一次返回 `created:true`）
- **THEN** 第二次 HTTP 200 且 `data.created` 为 `false`、`eventId`/`eventNo` 与第一次一致；该 `eventKey` 事件行数仍为 1，`event_media` 行数不增加

#### Scenario: 关闭后同 key 再次 open 生成新事件

- **WHEN** 先 `open`，再以相同 `eventKey` 发送 `state:"close"` 后再次发送 `state:"open"`
- **THEN** 第三次请求 HTTP 200 且 `data.created` 为 `true`，`data.eventId` 不同于第一次；两条事件均有相同 `event_key`，旧事件 `end_time` 非空，新事件 `end_time` 为空且 `status='pending'`

### Requirement: 更新与结束上报

`state=update/close` MUST 按 `eventKey` 定位最近一条事件，无则 HTTP 404 `40401`。`update` 更新 `end_time`（提供时）、`duration_sec`、`confidence`、`event_level`、`snapshot_path` 与唯一快照媒体行；`close` 写 `end_time`（缺省当前时间）、`duration_sec`（缺省或 0 时按 `end_time-start_time` 取整秒且不小于 0）、`confidence`、`event_level` 与快照路径，`clipPath` 非空时写入唯一 `media_type='clip'` 的 `event_media` 行。两者 MUST NOT 修改 `event.status`（含已复核 `archived`/`false_alarm`）；重复 `close` MUST 幂等且不重复媒体行。

#### Scenario: 持续更新与结束写入时长和片段

- **WHEN** 对已 `open` 的 `eventKey` 发送 `state:"update"`、`durationSec:60`，随后发送 `state:"close"`、`durationSec:126`、`endTime:"2026-12-16T12:02:08+08:00"`、`clipPath:"clips/cam05-test.mp4"`
- **THEN** HTTP 200 且两次 `data.created` 为 `false`；`event.duration_sec` 最终为 126、`end_time` 为给定时间、`status` 仍为 `pending`；`event_media` 存在一条 `media_type='clip'`、`path='clips/cam05-test.mp4'` 的记录

#### Scenario: 事件已被人工归档后推送仍不改状态

- **WHEN** 事件已通过 `POST /api/v1/events/{id}/review` 复核无效变为 `false_alarm`，随后对其 `eventKey` 发送 `state:"close"` 与新的 `durationSec`
- **THEN** HTTP 200，`event.status` 仍为 `false_alarm`，`end_time`/`duration_sec` 按上报更新，复核记录不变

#### Scenario: 未知 eventKey 更新或结束

- **WHEN** 对从未 `open` 的 `eventKey:"CAM-01|1|fire|B0-99-99"` 发送 `state:"update"` 或 `state:"close"`
- **THEN** HTTP 404，`code` 为 40401，不新建事件

#### Scenario: 重复 close 幂等

- **WHEN** 对同一已关闭事件再次发送相同 `state:"close"`（含相同 `clipPath`）
- **THEN** HTTP 200，`data.eventId` 不变，`event_media` 中 `media_type='clip'` 行数仍为 1

### Requirement: 上报不越权修改其他数据

推理上报 MUST 只写 `event` 的推理字段与 `event_media`；`cameraOnline` 字段可被接收但 MUST NOT 改变 `camera.status`、`camera.last_heartbeat` 及账号、复核、任务、反馈、统计或 `system_log`。`bbox` 字段可被接收用于校验但 MUST NOT 落库。

#### Scenario: 结束上报后既有数据保持不变

- **WHEN** 对一个完整 `open`→`update`→`close` 流程分别比较前后行数
- **THEN** `event_review`、`disposal_task`、`system_log` 行数不变，`camera` 的 `status` 与 `last_heartbeat` 不变，`cameraOnline:false` 也不改摄像头状态

### Requirement: 上报事件接入现有查询与复核流程

由 `/infer/events` 创建的事件 MUST 立即可被 `GET /api/v1/events`（含 `status=pending` 筛选）查询到，列表项 `snapshotUrl` 为 `/static/<snapshotPath>`；`GET /api/v1/events/{id}` 的 `media` 数组 MUST 包含快照与片段项（`mediaType`、`path`、`url`）。该事件 MUST 能按既有 `POST /api/v1/events/{id}/review` 完成人工复核并进入状态机。

#### Scenario: 列表明细可见快照与片段

- **WHEN** 管理员携带 JWT 请求 `GET /api/v1/events?status=pending&keyword=<eventNo>` 与 `GET /api/v1/events/{id}`
- **THEN** 列表项含该事件且 `snapshotUrl` 等于 `/static/snapshots/...`；详情 `media` 同时含 `mediaType:"snapshot"` 与 `mediaType:"clip"`，`url` 等于 `/static/<path>`

#### Scenario: 新事件可被人工复核

- **WHEN** 管理员对上报生成的待复核事件提交 `{"result":"valid","staffId":null}`（个人账号）
- **THEN** HTTP 200，事件状态按既有规则变为 `pending_accept` 或 `pending_dispatch`，写入 `event_review` 与 `system_log`

# history-query Specification

## Purpose

为业务后端 `GET /api/v1/events` 增加终态历史事件筛选、处置结果摘要与历史查询日志记录，在保持默认事件列表契约和岗位区域边界不变的前提下支撑 UC-08 历史事件查询。

## Requirements

### Requirement: 终态历史事件筛选

`GET /api/v1/events` MUST 新增可选查询参数 `terminal`（布尔，缺省 `false`）；`terminal=true` 时仅返回 `status` 为 `archived` 或 `false_alarm` 的事件，并继续支持 `status`、`eventType`、`level`、`cameraId`、`startTime`、`endTime`、`keyword`、`page`、`size` 过滤、按 `startTime` 倒序与岗位区域过滤。权限 `event:view`、分页 `size` 默认 20 上限 100 与既有列表一致；`terminal=true` 且显式传入非终态 `status` MUST 返回 HTTP 400、`code=40001`。

#### Scenario: 管理员查询全部终态事件

- **WHEN** `admin` 请求 `GET /api/v1/events?terminal=true&page=1&size=20`
- **THEN** HTTP 200、`code` 为 0，`data.items` 非空且每条 `status` 为 `archived` 或 `false_alarm`，不含 `pending`、`pending_dispatch`、`pending_accept`、`processing`、`pending_recheck` 事件，按 `startTime` 倒序返回，`data.size` 为 20

#### Scenario: 终态状态与事件类型组合筛选

- **WHEN** `admin` 请求 `GET /api/v1/events?terminal=true&status=false_alarm&eventType=fall`
- **THEN** HTTP 200，`data.items` 每条的 `status` 均为 `false_alarm` 且 `eventType` 均为 `fall`，不包含 `archived` 或其他类型事件

#### Scenario: 终态查询传入非终态状态返回 40001

- **WHEN** `admin` 请求 `GET /api/v1/events?terminal=true&status=pending`
- **THEN** HTTP 400、`code` 为 40001、`data` 为 `null`，不返回事件，也不写历史查询日志

#### Scenario: 岗位账号终态查询只返回本区域事件

- **WHEN** 岗位账号 `post-lab`（区域 2，仅辖 CAM-02）请求 `GET /api/v1/events?terminal=true`
- **THEN** HTTP 200，返回的 `items` 只含本区域摄像头事件，不含其他区域的终态事件；同查询用 `admin` 可同时看到多个区域的终态事件

#### Scenario: 未登录与缺权限

- **WHEN** 不带 token 请求 `GET /api/v1/events?terminal=true`
- **THEN** HTTP 401、`code` 为 40101、`data` 为 `null`

### Requirement: 历史事件处置结果摘要

`terminal=true` 的列表项 MUST 增加字符串字段 `disposalResult`：取该事件最近一条 `event_review` 记录（按 `reviewed_at` 倒序、同刻 `id` 倒序）的 `note` 去空白；无复核记录或 `note` 为空时回退该事件 `statusLabel`（`archived`→「已归档」、`false_alarm`→「误报归档」）。`terminal` 缺省或为 `false` 的列表响应 MUST NOT 新增 `disposalResult` 字段，保持既有字段集合不变。

#### Scenario: 已归档事件展示复查意见

- **WHEN** 请求 `GET /api/v1/events?terminal=true&status=archived`，某事件最新复核记录为复查通过且 `note` 为「现场处置到位，同意归档」
- **THEN** 该事件项 `status` 为 `archived`、`disposalResult` 为「现场处置到位，同意归档」

#### Scenario: 误报归档事件无备注回退状态名

- **WHEN** 请求 `GET /api/v1/events?terminal=true&status=false_alarm`，某事件复核记录 `note` 为空或缺失
- **THEN** 该事件项 `disposalResult` 为「误报归档」

#### Scenario: 默认事件列表字段不变

- **WHEN** 请求 `GET /api/v1/events?status=pending`（不带 `terminal`）
- **THEN** 返回项字段与既有一致且不包含 `disposalResult` 字段

### Requirement: 历史查询操作日志

每次成功的 `GET /api/v1/events?terminal=true` 查询 MUST 写入一条 `system_log`：`module='event'`、`action='event.history_query'`、`target_type='event_query'`、`target_id=NULL`、`user_id` 为当前登录账号；`detail` 为 JSON，包含非空筛选参数（`status`/`eventType`/`level`/`cameraId`/`startTime`/`endTime`/`keyword` 中实际提供的项）与 `total`、`page`、`size`；`success=1`。失败请求（400/401/403）MUST NOT 写日志。`GET /api/v1/logs?module=event` 返回该动作的 `actionLabel` 为「历史事件查询」。

#### Scenario: 成功查询写入历史查询日志

- **WHEN** `admin` 请求 `GET /api/v1/events?terminal=true&status=archived&keyword=9201`
- **THEN** HTTP 200，`system_log` 新增 1 条 `module=event`、`action=event.history_query`、`user_id` 为 admin 的记录，`detail` 含 `status`、`keyword`、`total`、`page`、`size`；随后 `GET /api/v1/logs?module=event` 中该项 `actionLabel` 为「历史事件查询」

#### Scenario: 非法参数不写日志

- **WHEN** `admin` 请求 `GET /api/v1/events?terminal=true&status=pending`
- **THEN** HTTP 400、`code` 为 40001，且 `system_log` 不新增 `event.history_query` 记录

#### Scenario: 未认证不写日志

- **WHEN** 不带 token 请求 `GET /api/v1/events?terminal=true`
- **THEN** HTTP 401、`code` 为 40101，且 `system_log` 不新增 `event.history_query` 记录

#### Scenario: 岗位账号查询日志归属本人

- **WHEN** `post-lab` 请求 `GET /api/v1/events?terminal=true`
- **THEN** HTTP 200，新增日志的 `user_id` 为 `post-lab` 账号 id，且日志 `detail.total` 等于该账号区域范围下查到的终态事件数

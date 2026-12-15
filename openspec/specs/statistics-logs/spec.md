# statistics-logs Specification

## Purpose

定义 CampusGuard 统计报表与操作日志后端能力：总览四项指标口径、按日趋势、事件类型与责任区域分布、xlsx 报表导出、操作日志分页查询（含中文标签与权限边界）。

## Requirements

### Requirement: 统计总览指标

系统 MUST 提供 `GET /api/v1/statistics/overview`（需登录且 `stat:view`），接受可选 `startDate`/`endDate`（`YYYY-MM-DD`，含首尾日，按事件 `start_time` 过滤；未传统计全部），返回 `{code,message,data}`，`data` MUST 含 `totalEvents`、`reviewedEvents`、`validEvents`、`archivedEvents`、`reviewValidRate`、`closedRate`、`avgDisposalMinutes`、`doneTaskCount`。比率以 0–1 小数保留 4 位，分母为 0 时为 `null`；无已完成任务时均值为 `null`；`startDate` 晚于 `endDate` 返回 40001。

#### Scenario: 默认统计全部数据

- **WHEN** `admin` 请求 `GET /api/v1/statistics/overview`（不传日期）
- **THEN** HTTP 200，`code` 为 0，`data.totalEvents` 为当前事件总数（演示种子数据为 11）、`reviewedEvents` 为 5、`validEvents` 为 5、`archivedEvents` 为 1、`reviewValidRate` 为 `1.0`、`closedRate` 为 `0.2`、`doneTaskCount` 为 1、`avgDisposalMinutes` 为 `60.0`（演示任务 9004 的 `finished_at - created_at` 为 60 分钟）

#### Scenario: 按日期区间过滤与空区间

- **WHEN** 请求 `GET /api/v1/statistics/overview?startDate=2020-01-01&endDate=2020-01-07`
- **THEN** HTTP 200，`data.totalEvents`、`reviewedEvents`、`validEvents`、`archivedEvents`、`doneTaskCount` 均为 0，`reviewValidRate`、`closedRate`、`avgDisposalMinutes` 均为 `null`

#### Scenario: 日期参数校验

- **WHEN** 请求 `GET /api/v1/statistics/overview?startDate=2026-12-16&endDate=2026-12-15`，或 `startDate=abc`
- **THEN** 两者均返回 HTTP 400，`code` 为 40001，`data` 为 `null`

#### Scenario: 未登录与无权限

- **WHEN** 不带 token 请求 `GET /api/v1/statistics/overview`，或使用不具备 `stat:view` 的临时账号请求
- **THEN** 前者 HTTP 401、`code` 为 40101；后者 HTTP 403、`code` 为 40301

### Requirement: 按日趋势

系统 MUST 提供 `GET /api/v1/statistics/trend`（需登录且 `stat:view`），接受 `startDate`/`endDate`（`YYYY-MM-DD`）；均未传时默认最近 7 天（含今天），仅传一端时另一端按此规则补齐。返回 `{startDate,endDate,items}`，`items` MUST 按日期升序逐日列出 `{date,total,valid,archived}`，无事件日期补 0。`startDate` 晚于 `endDate` 或区间超过 366 天 MUST 返回 40001。

#### Scenario: 默认返回最近 7 天

- **WHEN** `admin` 请求 `GET /api/v1/statistics/trend`（不传日期）
- **THEN** HTTP 200，`data.startDate` 为今天减 6 天、`data.endDate` 为今天，`data.items` 长度 7、日期升序且最后一项为今天；每项含 `date`、`total`、`valid`、`archived` 且均为非负整数；各日 `total` 之和等于区间内事件总数（演示种子数据为 11）

#### Scenario: 指定区间缺失日期补零

- **WHEN** 请求 `GET /api/v1/statistics/trend?startDate=<今天-2>&endDate=<今天>`（前两日无事件）
- **THEN** HTTP 200，`data.items` 长度 3，前两项 `total`、`valid`、`archived` 均为 0，最后一项 `total` 为今日事件数（演示种子数据为 11）且 `archived` 为 1

#### Scenario: 区间非法返回 40001

- **WHEN** 请求 `GET /api/v1/statistics/trend?startDate=2026-12-16&endDate=2026-12-15`，或 `startDate=2020-01-01&endDate=2021-01-02`（367 天）
- **THEN** 两者均返回 HTTP 400，`code` 为 40001，`data` 为 `null`

#### Scenario: 未登录与无权限

- **WHEN** 不带 token 请求，或使用不具备 `stat:view` 的临时账号请求 `GET /api/v1/statistics/trend`
- **THEN** 前者 HTTP 401、`code` 为 40101；后者 HTTP 403、`code` 为 40301

### Requirement: 类型与区域分布

系统 MUST 提供 `GET /api/v1/statistics/by-type` 与 `GET /api/v1/statistics/by-area`（需登录且 `stat:view`），接受可选 `startDate`/`endDate`（按事件 `start_time` 过滤，`startDate` 晚于 `endDate` 返回 40001）。分别返回 `{totalEvents,items}`：类型项含 `eventType`/`eventLabel`/`count`/`ratio`，区域项含 `areaId`/`areaName`/`count`/`ratio`；`items` MUST 只含 `count>0` 的项并按 `count` 倒序，同数量时类型按 `eventType` 升序、区域按 `areaId` 升序且未归属区域最后；`ratio` 为 `count/totalEvents` 保留 4 位小数。

#### Scenario: 按事件类型分布

- **WHEN** 请求 `GET /api/v1/statistics/by-type`（不传日期）
- **THEN** HTTP 200，`data.totalEvents` 为 11，`data.items` 首项为 `eventType=smoke`、`eventLabel=烟雾`、`count=3`、`ratio=0.2727`；其后依次为数量 2 的 `fall`（跌倒）、`fire`（明火）、`illegal_park`（违停）及数量 1 的 `fire_lane`（通道占用）、`intrusion`（禁区入侵）；所有 `count` 之和等于 `totalEvents`，不含数量为 0 的类型

#### Scenario: 按区域分布与未归属区域

- **WHEN** 请求 `GET /api/v1/statistics/by-area`（不传日期）
- **THEN** HTTP 200，`data.totalEvents` 为 11，首项 `areaId=2`、`areaName=实验楼`、`count=3`、`ratio=0.2727`，其后为 `areaId` 为 1、3、6（各 `count=2`）与 4、5（各 `count=1`）；将 CAM-05 的 `area_id` 临时置空后再次请求，结果末尾出现 `areaId=null`、`areaName=未归属区域`、`count=1` 的项（测后恢复）

#### Scenario: 空区间与日期校验

- **WHEN** 请求 `by-type?startDate=2020-01-01&endDate=2020-01-07`，或请求 `by-area?startDate=2026-12-16&endDate=2026-12-15`
- **THEN** 空区间返回 HTTP 200、`totalEvents=0`、`items=[]`；反向区间返回 HTTP 400、`code=40001`、`data=null`

#### Scenario: 未登录与无权限

- **WHEN** 不带 token 或使用不具备 `stat:view` 的临时账号请求 `by-type`/`by-area`
- **THEN** 前者 HTTP 401、`code` 为 40101；后者 HTTP 403、`code` 为 40301

### Requirement: 统计报表导出

系统 MUST 提供 `GET /api/v1/statistics/export`（需登录且 `stat:export`），接受 `format`（默认 `xlsx`，仅 `xlsx` 受支持；`pdf` 或其他值返回 40001）与可选 `startDate`/`endDate`（规则同总览）。成功时 MUST 返回 HTTP 200 的 xlsx 文件流（xlsx MIME 类型、`Content-Disposition` 带 `attachment; filename=statistics_<YYYYMMDD>_<YYYYMMDD>.xlsx`，未传日期时为 `statistics_all.xlsx`），工作簿 MUST 含「总览」「按日趋势」「按类型分布」「按区域分布」四张工作表。

#### Scenario: 管理员导出全部数据 xlsx

- **WHEN** `admin` 请求 `GET /api/v1/statistics/export?format=xlsx`（不传日期）
- **THEN** HTTP 200，`Content-Type` 为 `application/vnd.openxmlformats-officedocument.spreadsheetml.sheet`，`Content-Disposition` 含 `attachment` 与 `filename=statistics_all.xlsx`；用 openpyxl 打开响应体，工作表名含「总览」「按日趋势」「按类型分布」「按区域分布」；总览表含事件总数 11、复核有效率 `100.0%`、闭环率 `20.0%`、平均处置时长 `60.0`；按类型分布表含「烟雾」3；按区域分布表含「实验楼」3；按日趋势表有 7 行日期数据

#### Scenario: 指定日期区间导出文件名

- **WHEN** `admin` 请求 `GET /api/v1/statistics/export?format=xlsx&startDate=2026-12-15&endDate=2026-12-15`
- **THEN** HTTP 200，`Content-Disposition` 含 `filename=statistics_20261215_20261215.xlsx`，工作簿可正常打开且四张表齐全

#### Scenario: 不支持的导出格式

- **WHEN** `admin` 请求 `GET /api/v1/statistics/export?format=pdf`
- **THEN** HTTP 400，`code` 为 40001，`message` 含「PDF」与「xlsx」，`data` 为 `null`

#### Scenario: 导出权限与日期校验

- **WHEN** 岗位账号 `post-lab`（有 `stat:view` 无 `stat:export`）请求导出，或不带 token 请求，或将 `startDate` 设为晚于 `endDate`
- **THEN** `post-lab` HTTP 403、`code` 为 40301；无 token HTTP 401、`code` 为 40101；反向日期 HTTP 400、`code` 为 40001

### Requirement: 操作日志查询

系统 MUST 提供 `GET /api/v1/logs`（需登录且 `log:view`），支持 `module`、`userId`、`start`、`end` 过滤（`start`/`end` 为本地时间，闭区间筛选 `created_at`）与 `page`/`size` 分页（`page` 从 1 起，`size` 默认 20、上限 100），按 `created_at` 倒序（同刻 `id` 倒序），返回 `{items,total,page,size}`。每项 MUST 含 `id`、`userId`、`userName`、`module`、`moduleLabel`、`action`、`actionLabel`、`targetType`、`targetId`、`detail`、`ip`、`success`、`createdAt`。

#### Scenario: 默认分页与字段标签

- **WHEN** `admin` 请求 `GET /api/v1/logs`
- **THEN** HTTP 200，`code` 为 0，`data.page` 为 1、`data.size` 为 20，`items` 不超过 20 条且按 `createdAt` 倒序；每条含上述全部字段；`module=auth`、`action=auth.logout` 的日志 `moduleLabel` 为「登录认证」、`actionLabel` 为「退出登录」；`userName` 为操作人姓名（无关联账号时为 `null`）

#### Scenario: 按模块过滤

- **WHEN** `admin` 请求 `GET /api/v1/logs?module=task&size=100`
- **THEN** HTTP 200，返回项 `module` 均为 `task`，动作包含 `task.accept`/`task.progress`/`task.feedback`/`task.recheck` 时其 `actionLabel` 分别为「接单」「追加进度」「提交处置反馈」「复查」；`total` 等于命中的日志总数

#### Scenario: 按操作人过滤

- **WHEN** `admin` 先请求 `GET /api/v1/logs?module=task&userId=<post-lab 账号 id>&size=100`，再请求 `GET /api/v1/logs?module=task&userId=1&size=100`
- **THEN** 第一次返回项均 `module=task` 且 `userId` 为 `post-lab` 账号 id，动作含 `task.accept`/`task.progress`（「接单」「追加进度」）；第二次返回项均 `module=task` 且 `userId=1`，动作含 `task.recheck`（「复查」）

#### Scenario: 按时间区间过滤

- **WHEN** 请求 `GET /api/v1/logs?start=<当天 00:00:00>&end=<当天 23:59:59>`
- **THEN** 返回项的 `createdAt` 均落在该闭区间内；将 `end` 设为早于 `start` 时返回 `items` 为空、`total=0`

#### Scenario: 分页、上限与参数校验

- **WHEN** 请求 `GET /api/v1/logs?page=1&size=2`、`GET /api/v1/logs?size=200`、`GET /api/v1/logs?page=0`
- **THEN** `size=2` 返回 2 条；`size=200` 返回 `data.size` 为 100；`page=0` 返回 HTTP 400、`code` 为 40001

#### Scenario: 无权限与未登录

- **WHEN** 岗位账号 `post-lab` 或普通查看账号请求 `GET /api/v1/logs`，或不带 token 请求
- **THEN** 无 `log:view` 的账号 HTTP 403、`code` 为 40301；无 token HTTP 401、`code` 为 40101

# web-history Specification

## Purpose

定义 CampusGuard 前端 `/history` 历史事件查询页面的可验证行为：终态事件筛选与分页展示、日期合法性校验、空态与失败提示，以及从历史列表进入事件详情并按来源返回历史列表。

## Requirements

### Requirement: 历史事件查询页面

`/history` 路由 MUST 渲染真实历史查询页（不再显示「后续切片实现」占位，需 `event:view` 权限，未登录跳转登录页）。进入页面默认不带筛选请求 `GET /api/v1/events?terminal=true&page=1&size=20`，按分页表格展示缩略图、事件编号、摄像头/地点、事件类型中文名、等级、发生时间、持续秒数、状态、处置结果、复核人与「查看」。筛选区提供起始日期、结束日期、事件类型、状态（仅「全部终态」「已归档」「误报归档」）与关键字，以及查询/重置按钮；侧栏仍为 admin 11 / guard 7 / viewer 4 项。

#### Scenario: 管理员进入历史事件查询

- **WHEN** `admin` 登录后点击侧栏「历史事件查询」
- **THEN** 地址变为 `/history`，发出 `GET /api/v1/events` 且查询参数含 `terminal=true`、`page=1`、`size=20`，页面不出现「后续切片实现」，表格展示终态事件（含「已归档」「误报归档」状态与对应的处置结果文本），侧栏仍为 11 项

#### Scenario: 按状态类型关键字筛选与重置

- **WHEN** 在历史页把状态选为「已归档」、类型选为「明火」、关键字输入 `9201` 并点击查询，随后点击重置
- **THEN** 查询请求参数含 `terminal=true`、`status=archived`、`eventType=fire`、`keyword=9201`、`page=1`，表格只展示匹配终态事件；重置后发起不含 `status`/`eventType`/`keyword` 且 `page=1` 的 `terminal=true` 请求并恢复默认结果

#### Scenario: 普通查看与岗位账号可访问且菜单计数不变

- **WHEN** `viewer` 与 `post-lab` 分别登录并进入 `/history`
- **THEN** 页面正常加载并发出 `terminal=true` 请求，`viewer` 侧栏 4 项、`post-lab` 侧栏 7 项，且状态筛选只提供「全部终态」「已归档」「误报归档」三项

#### Scenario: 未登录访问被重定向

- **WHEN** 未登录状态直接访问 `/history`
- **THEN** 页面重定向到 `/login`（带 `redirect=/history`），不发出 `/api/v1/events` 请求

### Requirement: 日期校验与列表异常提示

起始日期与结束日期 MUST 分别选择并按本地日期闭区间组装参数：仅起始日期时传 `startTime=YYYY-MM-DDT00:00:00`，仅结束日期时传 `endTime=YYYY-MM-DDT23:59:59`，两者都选时同时传；起始日期晚于结束日期时 MUST 提示「起始日期不能晚于结束日期」且不发起请求。接口返回空结果时显示「未找到符合条件的事件记录」；接口失败或超时时显示「查询超时，请缩小查询范围后重试」并保留筛选区可用于重试；加载期间表格显示加载状态。

#### Scenario: 起止日期倒置不发起请求

- **WHEN** 起始日期选择 `2026-12-17`、结束日期选择 `2026-12-15` 后点击查询
- **THEN** 页面提示「起始日期不能晚于结束日期」，且不发出 `GET /api/v1/events` 请求，已有结果不被清空

#### Scenario: 合法日期范围组装闭区间参数

- **WHEN** 设置起始日期 `2026-12-15`、结束日期 `2026-12-16` 并点击查询
- **THEN** 请求参数含 `terminal=true`、`startTime=2026-12-15T00:00:00`、`endTime=2026-12-16T23:59:59`、`page=1`、`size=20`

#### Scenario: 无结果与接口失败提示

- **WHEN** 查询返回 `items=[]`、`total=0`，或接口返回 HTTP 500
- **THEN** 前者表格显示「未找到符合条件的事件记录」；后者显示「查询超时，请缩小查询范围后重试」，筛选区仍可操作，再次点击查询可重新发出请求

### Requirement: 历史列表进入详情与按来源返回

点击历史列表行或「查看」MUST 进入 `/events/:id?from=history`。事件详情页在查询参数 `from=history` 时 MUST 将返回按钮显示为「返回历史查询」，点击后回到 `/history`；不带 `from=history` 时 MUST 保持既有「返回列表」并回到 `/events`。详情页既有字段、截图/媒体证据、复核记录、时间线与 404「资源不存在」/403 提示行为不变。

#### Scenario: 从历史页进入详情并返回历史查询

- **WHEN** 在 `/history` 点击一条已归档事件记录
- **THEN** 地址变为 `/events/{id}?from=history`，页面展示事件详情、截图与含复核/任务/反馈的时间线，工具栏按钮为「返回历史查询」；点击该按钮后回到 `/history`

#### Scenario: 从事件列表进入详情仍返回事件列表

- **WHEN** 从 `/events` 点击一条事件进入 `/events/{id}`
- **THEN** 工具栏按钮仍为「返回列表」，点击后回到 `/events`，行为与改动前一致

#### Scenario: 历史详情访问不存在事件

- **WHEN** 已登录用户访问 `/events/999999?from=history`
- **THEN** 页面显示「资源不存在」空状态，不崩溃，可点击按钮返回历史列表

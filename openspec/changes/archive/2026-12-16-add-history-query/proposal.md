# Proposal

## Why

业务闭环的检测、复核、按区域派发、处置反馈、复查归档与统计日志都已跑通，但 UC-08「历史事件查询」仍不可用：`/history` 只在菜单里占位，路由落到 `PlaceholderView`；`GET /api/v1/events` 没有“仅终态”过滤，无法一次查出 `archived` 与 `false_alarm` 两类终态事件；列表项没有“处置结果”字段；也没有按 UC-08 记录查询日志。演示库里当前只有 1 条 `archived` 事件、没有 `false_alarm` 样例，不足以演示按状态、类型、时间范围检索终态事件。本切片补齐 `/history` 真实页面、后端终态查询扩展与历史演示数据。

## What Changes

- **后端 `GET /api/v1/events` 终态查询扩展**：
  - 新增可选查询参数 `terminal`（布尔，默认 `false`）。`terminal=true` 时只返回 `status IN ('archived','false_alarm')` 的终态事件，仍支持 `status`、`eventType`、`level`、`cameraId`、`startTime`、`endTime`、`keyword`、`page`、`size` 过滤、按 `startTime` 倒序与岗位区域边界；`terminal=true` 且显式传入非终态 `status` 返回 HTTP 400、`code=40001`。
  - `terminal=true` 的列表项新增 `disposalResult`：取该事件最近一条复核/复查记录的 `note`（去空白），无记录或备注为空时回退状态中文名（`archived`→「已归档」、`false_alarm`→「误报归档」）；`terminal` 缺省时响应保持原字段集合不变。
  - 每次成功的 `terminal=true` 查询写一条 `system_log`（`module='event'`、`action='event.history_query'`、`target_type='event_query'`，`detail` 记录非空筛选条件与 `total`/`page`/`size`），参数错误、未认证、无权限等失败请求不写；`logs.py` 补动作中文名「历史事件查询」。
- **前端 `/history` 历史事件查询页**：
  - 新增 `web/src/views/HistoryView.vue` 并在路由 `VIEW_BY_NAME` 中接入 `history`，替换占位页。筛选条件：起始日期、结束日期、事件类型、终态状态（全部终态/已归档/误报归档）、关键字；默认不带任何筛选请求 `terminal=true` 的全部终态事件，每页 20 条。
  - 表格展示缩略图、事件编号、摄像头/地点、类型、等级、发生时间、持续、状态、处置结果、复核人与「查看」；起止日期倒置提示「起始日期不能晚于结束日期」且不发请求；空结果提示「未找到符合条件的事件记录」；失败提示「查询超时，请缩小查询范围后重试」；支持重置与分页。
  - 点击历史列表行进入 `/events/:id?from=history`；事件详情页返回按钮在 `from=history` 时显示「返回历史查询」并回到 `/history`，缺省仍回 `/events`。侧栏菜单与权限点不变（admin 11 / guard 7 / viewer 4）。
- **演示数据**：新增 `server/scripts/seed_demo_history.py`，幂等生成 2 条终态样例：`AL-{当日}-9201`（实验楼 CAM-02 `fire`，`archived`，含有效复核、处置任务、进度、反馈、复查通过）与 `AL-{当日}-9202`（宿舍区 CAM-03 `fall`，`false_alarm`，复核无效备注「学生蹲下系鞋带，非跌倒」）并生成占位 SVG 截图。
- **文档**：`docs/04-接口契约.md` §5 回填 `terminal` 参数、`status` 组合校验、`disposalResult`、`event.history_query` 日志与示例；`docs/07-进度.md` 更新模块状态、下一步与基线（事件 11→13、任务 4→5、快照 11→13 个 SVG）。

## Capabilities

### New Capabilities

- `history-query`: 业务后端终态历史事件查询扩展：`GET /events?terminal=true` 的过滤/校验/区域边界、`disposalResult` 计算与历史查询操作日志。
- `web-history`: 前端 `/history` 历史事件查询页：筛选条件与校验、结果表格与分页、空态/失败提示、从详情页按来源返回。

### Modified Capabilities

- 无：既有 `event-review`（默认 `GET /events` 与复核）、`web-events`（`/events` 与详情默认行为）契约不被破坏，新参数与 `from=history` 都是可选扩展；`statistics-logs` 只新增一个动作中文名，不改变已有日志查询契约。

## Affected Docs & Spec Alignment

- `docs/04-接口契约.md` §5：新增 `terminal` 参数、`status` 组合 40001、`disposalResult`、查询日志与日志动作中文名；不改表结构，不需要同步 `schema.sql` / `docs/03`。
- `docs/07-进度.md`：模块状态、当前阶段、下一步、基线计数与最近变更。
- 与小组《用例规约表》UC-08「历史事件查询」一致，无冲突：实现覆盖终态限定、时间范围/类型/状态/关键字筛选、默认终态全量分页、起止日期校验提示、空结果、失败提示、404、岗位区域边界与查询日志；「处置结果」以最近复核/复查备注呈现。

## Impact

- **后端**：`server/app/services/events.py`（`list_events` 扩展 `terminal`/`disposalResult`/日志）、`server/app/routers/events.py`（Query 参数与请求 IP）、`server/app/services/logs.py`（`event.history_query` 标签）、新增 `server/scripts/seed_demo_history.py`；无新表、无迁移、无新依赖。
- **前端**：新增 `web/src/views/HistoryView.vue`，修改 `web/src/router/index.js`、`web/src/views/EventDetailView.vue`、`web/src/utils/dict.js`（日志动作兜底中文）；`api/events.js` 复用现有 `listEvents`。
- **输出与环境**：`static/snapshots/` 增加 2 个演示 SVG（不进 Git）；既有演示数据计数变化；不触碰检测服务、任务流、配置域代码。

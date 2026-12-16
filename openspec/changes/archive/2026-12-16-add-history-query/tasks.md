# Tasks

## 1. 后端历史查询扩展

- [x] 1.1 `GET /events` 支持 `terminal=true` 与组合校验：`server/app/services/events.py::list_events` 增加 `terminal` 参数，`terminal=True` 时追加 `Event.status.in_(("archived","false_alarm"))` 条件，并在 `terminal and status not in (archived,false_alarm)` 时 `raise AppError(40001,"参数校验失败：历史查询仅支持终态事件",400)`；`server/app/routers/events.py::list_events` 增加 `terminal: bool = Query(default=False)` 与 `request: Request`，透传参数；不改变默认（`terminal` 缺省）查询行为。
  - 验证：重启 8000 后 curl：`admin` token 请求 `GET /api/v1/events?terminal=true` 返回 200 且所有 `status` 为 `archived`/`false_alarm`；`terminal=true&status=archived&eventType=fire` 只返回匹配项；`terminal=true&status=pending` 返回 HTTP 400 `code=40001` 且不产生日志；`terminal=true` 不带 token 返回 401 `40101`；`post-lab` 请求 `terminal=true` 仅见 `cameraId=2` 的终态事件；`GET /events?status=pending` 字段仍不含 `disposalResult`。
- [x] 1.2 处置结果摘要与历史查询日志：`services/events.py` 在 `terminal=True` 时按页批量取最近一条 `event_review` 的 `note`（去空白）生成 `disposalResult`，空则回退 `STATUS_LABELS[status]`（已归档/误报归档）；查询成功后写 `system_log(module='event', action='event.history_query', target_type='event_query', user_id=当前账号, detail={筛选非空项,total,page,size}, ip, success=1)` 并提交；`services/logs.py::ACTION_LABELS` 增 `event.history_query: 历史事件查询`；`web/src/utils/dict.js` 的 `LOG_ACTION_LABELS` 同步补该键。
  - 验证：用临时脚本/curl 请求 `terminal=true&status=archived&keyword=9201`（或现有 archived 事件）断言 `disposalResult` 等于最新复查/复核备注；空备注事件回退「误报归档」；每次成功查询 `system_log` 新增 1 条且 `detail` 含筛选键、`total`/`page`/`size`（SQL 查最近一条）；`GET /logs?module=event` 中该动作 `actionLabel` 为「历史事件查询」；400/401 请求后 `event.history_query` 计数不增。
- [x] 1.3 历史演示数据：新增 `server/scripts/seed_demo_history.py`（幂等，按当日编号跳过），生成 `AL-{当日}-9201`（CAM-02 fire，archived，含初始复核、任务 `TK-{当日}-9005` 及进度/反馈/复查通过、SVG 快照）与 `AL-{当日}-9202`（CAM-03 fall，false_alarm，复核无效备注「学生蹲下系鞋带，非跌倒」、SVG 快照），不写 `system_log`。
  - 验证：在 `server/` 连续运行两次脚本，首次新增 2 事件/1 任务/2 快照、第二次跳过；SQL 统计 `event` 总数 13（archived 2、false_alarm 1）、`disposal_task` 5；`static/snapshots/AL-*-9201.svg` 与 `-9202.svg` 存在；`GET /events/{9201}` 详情 media 含快照、reviews 含 initial+recheck、timeline 含 review/task/feedback。

## 2. 前端历史查询页

- [x] 2.1 `web/src/views/HistoryView.vue` 与路由：新增真实页面（沿用蓝白 panel 风格），默认请求 `terminal=true&page=1&size=20`；筛选项起始日期/结束日期（两个 date picker）、事件类型、状态（全部终态/已归档/误报归档）、关键字；表格列缩略图/事件编号/摄像头/类型/等级/发生时间/持续/状态/处置结果/复核人/查看；起止日期倒置提示「起始日期不能晚于结束日期」且不发请求；空态「未找到符合条件的事件记录」；失败「查询超时，请缩小查询范围后重试」；分页 20；点击行/查看跳 `/events/:id?from=history`；`router/index.js` 注册 `history: HistoryView`。
  - 验证：`cd web && npm run build` exit 0；无头 Edge 检查 `/history` 地址正确、无占位文案、默认请求参数含 `terminal=true`、表格显示 9201（已归档）与 9202（误报归档）及处置结果、筛选/重置请求参数正确、日期倒置提示且 0 请求、空态与 500 提示、分页 mock 请求 `page=2`、admin 侧栏 11 项。
- [x] 2.2 详情按来源返回：`EventDetailView.vue` 读取 `route.query.from === 'history'`，返回按钮文案与目标按来源切换（历史→「返回历史查询」→`/history`，默认→「返回列表」→`/events`），404 空态按钮同步；其余详情/复核/人工指派逻辑不变。
  - 验证：无头 Edge 从 `/history` 点击 9201 行进入 `/events/{id}?from=history`，详情显示截图与复核/时间线，返回按钮为「返回历史查询」，点击后回 `/history`；从 `/events` 点击进入详情按钮仍为「返回列表」并回 `/events`；`/events/999999?from=history` 显示「资源不存在」；回归旧事件页脚本（必要时按新基线更新临时脚本）通过。

## 3. 文档与回归

- [x] 3.1 契约回填：更新 `docs/04-接口契约.md` §5（`terminal` 参数、终态条件、`status` 组合 40001、`disposalResult` 规则与字段表、`event.history_query` 日志及 `/logs` 中文名、响应示例）；更新 `docs/08-运行方式与账号清单.md` 演示数据顺序补 `python scripts/seed_demo_history.py`；`docs/07-进度.md` 更新模块行、基线（13 事件/5 任务/13 个占位 SVG 快照）、当前阶段、下一步、最近变更；不改 `schema.sql`/`docs/03`（无表结构变更）。
  - 验证：grep 核对 §5 新增字段/错误码/日志动作条目；`docs/07` 与 SQL 实测计数一致；`git status` 无 `.env`/`media/`/生成快照入库。
- [x] 3.2 回归与验收：运行后端 curl 场景集（成功/非法状态 400/401/岗位区域边界/默认列表不变/日志写入与不写）、无头 Edge `check_history.cjs` 全部通过；回归 `check_events.cjs`、`check_password.cjs`、`check_statistics.cjs`（按新基线 13 事件/5 任务更新临时脚本中的硬编码总数后跑通）与 `npm run build`；清理验收产生的临时事件/任务/日志/快照，保留 `seed_demo_history.py` 基线数据。
  - 验证：贴出各脚本 PASS/TOTAL 计数；SQL 断言基线：13 事件（archived 2/false_alarm 1/pending 6/pending_dispatch 1/pending_accept 1/processing 1/pending_recheck 1）、5 任务、账号 8/人员 8/区域 6/摄像头 6/规则 13/13 快照 SVG；`8000 /docs` 与 `5173` 返回 200。
- [x] 3.3 用户 review 后归档：勾选本文件全部任务，`/openspec-archive-change add-history-query` 同步 delta 生成 `openspec/specs/history-query/spec.md`、`openspec/specs/web-history/spec.md`，`openspec validate --specs --strict` 通过，变更移入 `openspec/changes/archive/YYYY-MM-DD-add-history-query/`，更新 `docs/07-进度.md`。
  - 验证：`openspec list --specs` 含两份新 spec、`openspec validate --specs --strict` 全部通过、`openspec list` 活跃变更为空、`docs/07` 行更新。

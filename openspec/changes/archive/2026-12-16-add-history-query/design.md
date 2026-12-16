# Design

## Context

- 已有 `GET /api/v1/events`（`event:view`）支持 `status`、`eventType`、`level`、`cameraId`、`startTime`、`endTime`、`keyword`、`page`、`size`；岗位账号按 `Camera.area_id == user.area_id` 过滤；列表项字段见 docs/04 §5，不含处置结果；`GET /events/{id}` 与 `/timeline` 已含 media/reviews/task/feedback 展示能力。
- `web/src/router/menu.js` 已含 `/history` 菜单项（permission `event:view`，位置第 4），但 `web/src/router/index.js` 的 `VIEW_BY_NAME` 未注册 `history`，访问落到 `PlaceholderView`。
- `web/src/views/EventDetailView.vue` 工具栏固定「← 返回列表」并 `router.push('/events')`，空态/404 按钮同样回 `/events`。
- 基线数据（`seed_demo_events.py` + `seed_demo_tasks.py`）：11 条事件中仅 `AL-*-9104` 为 `archived`，无 `false_alarm`；`seed_demo_logs.py` 只生成复核/任务类演示日志。`system_log.module` 取值约定为 `auth/account/event/task/camera/system`。
- 行为契约见 `specs/history-query`、`specs/web-history`；UC-08 要求终态检索、处置结果、异常提示、区域边界与查询日志。

## Goals / Non-Goals

**Goals**
- `GET /events?terminal=true` 仅返回 `archived`/`false_alarm`，可组合 `status`（非终态 40001）；`terminal=true` 的列表项补 `disposalResult`；成功查询写 `event.history_query` 日志。
- `/history` 真实页面：起止日期（分开始/结束）、类型、终态状态、关键字、分页、空态/失败提示、进入详情并由详情按 `from=history` 返回。
- 幂等演示数据：2 条终态事件（1 条 `archived` 实验楼明火含全链路处置记录 + 1 条 `false_alarm` 宿舍区跌倒），提升历史页演示完整度。
- 同步 `docs/04` §5 与 `docs/07` 基线。

**Non-Goals**
- 不新增历史专用端点或路由（复用 `GET /events` 与 `/events/{id}`）；不改数据库表结构、不加列不改 `schema.sql`；不实现导出历史事件、不实现查询日志 UI 新筛选（`/logs` 现有模块筛选即可见）、不做详情页新布局。
- 不改检测服务、任务流、统计口径、账号权限点；不新增依赖。

## Decisions

### D1 后端：`terminal` 过滤与 40001 校验

- `server/app/routers/events.py` 的 `list_events` 增加 `terminal: bool = Query(default=False)` 与 `request: Request`（取 `request.client.host` 作日志 IP），透传 `terminal=terminal` 与 `ip=_client_ip(request)` 到 `event_service.list_events`。
- `services/events.py::list_events` 增加关键字参数 `terminal: bool = False`、`ip: str | None = None`：
  - 在构建 `conditions` 前：`if terminal and status and status not in ("archived", "false_alarm"): raise AppError(40001, "参数校验失败：历史查询仅支持终态事件", 400)`（该分支不查询、不写日志）。
  - `if terminal: conditions.append(Event.status.in_(("archived", "false_alarm")))`；其余 `status`/`eventType`/`level`/`cameraId`/`startTime`/`endTime`/`keyword`/岗位区域条件原样生效。
  - 响应保持 `{items,total,page,size}`；`page`、`size` 上限钳制逻辑不变。

### D2 后端：`disposalResult` 批量计算

- 仅在 `terminal=True` 时计算并写入列表项（默认列表不新增字段，避免破坏既有契约断言）。
- 实现：`rows` 取出后取 `event_ids=[e.id for e, _ in rows]`；按 `EventReview.event_id.in_(event_ids)` 查 `(event_id, note, reviewed_at, id)`，Python 侧按 `event_id` 保留 `reviewed_at desc, id desc` 的第一条非空 `note.strip()`；无则回退 `STATUS_LABELS[event.status]`（`archived`→已归档、`false_alarm`→误报归档）。对每个 item `item["disposalResult"] = ...`。
- 不改 `_event_base_fields`（避免其他调用点变化）。

### D3 后端：历史查询日志

- `terminal=True` 且查询成功后：
  ```python
  detail = {"total": total, "page": page, "size": size}
  for key, val in (("status", status), ("eventType", event_type), ("level", level),
                   ("cameraId", camera_id), ("startTime", iso(start_time)),
                   ("endTime", iso(end_time)), ("keyword", keyword)):
      if val not in (None, ""):
          detail[key] = val
  db.add(SystemLog(user_id=user.id, module="event", action="event.history_query",
                   target_type="event_query", target_id=None, detail=detail,
                   ip=ip, success=1))
  db.commit()
  ```
  `startTime`/`endTime` 可用入参原样字符串或 ISO（实现用 `to_local_naive(...).isoformat(sep=" ")` 或原始入参的 `isoformat()`；测试只断言键存在/非空与 total/page/size）。岗位账号正常查询也写日志（`user_id` 为岗位账号 id），`total` 为其可见范围的结果数。
- 失败请求顺序：校验/查询异常先 `raise`，不进入写日志分支；写日志仅在全部查询完成并构造返回后执行，避免失败落库。
- `services/logs.py` 的 `ACTION_LABELS` 增 `"event.history_query": "历史事件查询"`；前端 `web/src/utils/dict.js` 的 `LOG_ACTION_LABELS` 同步补该键作为兜底。模块标签 `event` 保持「事件复核」，`/logs?module=event` 可同时看到事件复核与历史查询两种动作。

### D4 前端：`HistoryView.vue` 与路由

- 新增 `web/src/views/HistoryView.vue`，结构沿用 `EventsView.vue` 的 panel + filter + table + pager 风格与蓝白视觉；`router/index.js` 引入并 `VIEW_BY_NAME.history = HistoryView`，菜单表不改。
- 状态常量：`HISTORY_STATUS_OPTIONS = [{value:'',label:'全部终态'},{value:'archived',label:'已归档'},{value:'false_alarm',label:'误报归档'}]`；类型复用 `EVENT_TYPE_OPTIONS`、等级标签复用 `EVENT_LEVEL_LABELS`，日期用两个 `el-date-picker type="date" value-format="YYYY-MM-DD"`（`startDate` / `endDate`），确保可独立选择并触发倒置校验。
- `buildParams()`：`{ terminal: true, page, size }`，非空 `status`/`eventType`/`keyword.trim()` 才带；`startDate` → `startTime: ${startDate}T00:00:00`，`endDate` → `endTime: ${endDate}T23:59:59`。`handleSearch()` 先校验 `startDate && endDate && startDate > endDate`：`ElMessage.warning('起始日期不能晚于结束日期')` 直接 return，不发请求、不清空当前 items；通过则 `page=1` 后加载。
- 加载失败 `errorMessage='查询超时，请缩小查询范围后重试'`，`items=[]`、`total=0`，筛选区不清空；空表格 `empty-text` 为「未找到符合条件的事件记录」。表格列：缩略图 92、事件编号 168、摄像头/地点 188、类型 96、等级 76、发生时间 166、持续 72、状态 96、处置结果 min-width 180（`show-overflow-tooltip`，空显示 `-`）、复核人 88、操作 80；行点击/查看调用 `goDetail(row)` → `router.push({ path: `/events/${row.id}`, query: { from: 'history' } })`。
- 重置恢复 `status=''`、`eventType=''`、`keyword=''`、`startDate=''`、`endDate=''`、`page=1` 后重新加载。

### D5 详情页来源返回

- `EventDetailView.vue` 增加 `const fromHistory = computed(() => route.query.from === 'history')`；`goBack()`：`fromHistory.value ? router.push('/history') : router.push('/events')`。
- 工具栏按钮文案 `fromHistory ? '← 返回历史查询' : '← 返回列表'`；`notFound` 空态按钮同理调用 `goBack()`（文案「返回历史查询」/「返回列表」）。其余复核、人工指派、404/403 处理逻辑不变。

### D6 演示数据：`seed_demo_history.py`

- 新增 `server/scripts/seed_demo_history.py`，幂等键用当日编号（与既有种子一致）：`AL-{today}-9201` / `TK-{today}-9005` 与 `AL-{today}-9202`；已存在事件（或任务号）则跳过并计数。
- 9201：CAM-02（实验楼，规则 id=2，`fire`，`high`），`duration=16`、`confidence=0.804`，`status=archived`；初始复核 `valid`（`reviewer=admin`、`staff_id=1`，note「复核有效，系统按区域自动派发」）；任务 9005 承接 `post-lab`、`status=done`，进度 `create/accept/submit/complete`（complete 由 admin 操作，note「现场处置到位，同意归档」），反馈「实验室通风橱附近发现焦糊味，已断电并通知维修」，复查 `recheck/pass` note「现场处置到位，同意归档」；写入占位 SVG 快照 `static/snapshots/AL-{today}-9201.svg`。
- 9202：CAM-03（宿舍区，规则 id=12，`fall`，`mid`），`duration=7`、`confidence=0.483`，`status=false_alarm`；初始复核 `invalid`（`reviewer=admin`、`staff_id=1`，note「学生蹲下系鞋带，非跌倒」）；无任务；写入占位 SVG 快照。
- 脚本只写事件/复核/任务/进度/反馈/复查与截图，不写 `system_log`（历史查询日志由真实访问产生）；输出新增/跳过列表。运行顺序追加在 `seed_demo_cameras.py` 之后（docs/08 / docs/07 备注）。
- 新基线：事件 13（pending 6、pending_dispatch 1、pending_accept 1、processing 1、pending_recheck 1、archived 2、false_alarm 1）、任务 5、快照 SVG 13 个、账号/人员/区域/摄像头/规则/检测区域不变。

### D7 文档同步

- `docs/04-接口契约.md` §5：`GET /events` 查询参数列表补 `terminal`；说明终态过滤、`status` 组合 40001、`disposalResult` 字段与回退、成功查询写 `event.history_query` 日志与 `GET /logs` 中文名；响应示例补 `disposalResult` 行；明确默认（不带 `terminal`）行为不变。
- `docs/07-进度.md`：新增「历史事件查询」模块行（实现后填验收证据）、当前阶段、下一步（遗留待办）、基线描述更新为 13 事件/5 任务/13 快照、最近变更记录 propose/apply/归档；`docs/08` 运行命令无需改脚本顺序说明可在 apply 时补充 `seed_demo_history.py` 一行。
- 临时验收脚本（`check_history.cjs` 等）放 `C:/Users/26389/AppData/Local/Temp/cg-pw/`，不入 Git。

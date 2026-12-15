# Design

## Context

- 后端已有：`app/core`（配置、同步 Session、统一响应/异常、bcrypt/JWT、`get_current_user`/`require_permissions`）、6 张表的 ORM（user/role/user_role/staff/area/system_log）、`scripts/init_data.py`；`app/main.py` 仅挂 `/api/v1/auth`，未挂 `/static`。
- 前端已有：请求层（自动挂 Bearer、拆包、401 处理）、auth store、路由守卫、菜单表（`/events` 当前指向 `PlaceholderView`）、`utils/dict.js`（区域/角色/账号类型字典）。
- 数据库 18 表已建好并灌入初始数据（6 区域、6 摄像头、3 检测区域、13 条规则、2 个模型版本、8 名人员、7 个账号）；`event`/`event_review`/`disposal_task` 等为空。
- 检测服务未实现（阻塞已改走合成序列），本切片不实现 `POST /infer/events`；事件数据由 seed 脚本生成。
- 行为契约见 `specs/event-review`、`specs/web-events`；状态与默认值见 docs/05 §1/§1.8；接口字段见 docs/04 §5/§3/§10。

## Goals / Non-Goals

**Goals**
- 用现有表结构完成「列表 → 详情 → 复核 → 自动派发/待派发」整条后端链路，并把复核的事务一致性与并发互斥一次做对。
- 前端把 `/events` 替换为真实页面，并把选人弹窗做成可复用组件（后续接单/反馈/复查直接复用）。

**Non-Goals**
- 任务中心页面与 `GET /tasks`、接单/进度/反馈/复查接口、`POST /tasks` 人工指派（`add-task-dispatch`）。
- `/infer/events` 算法推送、WebSocket 通知推送、历史事件页、统计与日志页、账号/区域/摄像头/规则管理接口。

## Decisions

### D1 后端模型与模块划分

- 新增 ORM：`Camera`（camera）、`DetectionRegion`（detection_region）、`Event`（event）、`EventMedia`（event_media）、`EventReview`（event_review）、`DisposalTask`（disposal_task）、`TaskProgress`（task_progress）、`DisposalFeedback`（disposal_feedback），列与 `schema.sql` 完整一致；`models/__init__.py` 导出。
- 路由薄、规则厚：`routers/events.py`（4 个端点）、`routers/staff.py`（`GET /staff`）；逻辑在 `services/events.py`（列表/详情/时间线/复核/路由解析/任务生成）与 `services/staff.py`。`schemas/events.py` 放 `ReviewIn`、输出模型（`alias_generator=to_camel`）。

### D2 列表查询 `GET /api/v1/events`

- 依赖 `require_permissions("event:view")` + `get_db`。Query 参数：`status`、`eventType`、`level`、`cameraId`、`startTime`、`endTime`（FastAPI `datetime`，前端传本地 naive ISO 字符串如 `2026-12-15T00:00:00`；带时区的先转本地 naive 再比较）、`keyword`、`page`（`ge=1`，默认 1）、`size`（默认 20，`>100` 时钳制为 100；`page<1` 由 pydantic 返回 40001）。
- `keyword` 模糊匹配 `event.event_no` 或 `camera.name`（`%kw%`）。
- 数据范围：`current_user.account_type == 'post'` 时强制 `camera.area_id == current_user.area_id`（无区域则空结果）；`personal` 不限制。
- 查询：`event` join `camera`（必要时 join `detection_region` 取 regionName）；`count` 后分页，`order_by(Event.start_time.desc(), Event.id.desc())`。
- 装配：一次查本页 `event_review`（按 event_id in，取最近一条）得到 `reviewer`（优先 `staff.name`，空则 `reviewer 账号 real_name`，无复核为 `null`）；标签走常量 `EVENT_LABELS`、`STATUS_LABELS`；`snapshotUrl = f"/static/{snapshot_path}"`（空为 `null`）；时间统一 `astimezone().isoformat(timespec="seconds")` 输出带时区。

### D3 详情与时间线

- `GET /events/{id}`：先取事件（无 → 40401）；`post` 账号校验 `camera.area_id == user.area_id`，否则 40301。返回 `data` = 列表字段 + `targetId`、`ruleId`、`modelVersionId` + `media:[{id, mediaType, path, url, offsetSec, fileSize}]`（按 offset_sec 升序）+ `reviews:[{id, reviewType, result, note, reviewerId, reviewerName, staffId, staffName, reviewedAt}]`（按 reviewed_at 倒序）。
- `GET /events/{id}/timeline`：权限与范围同上。从 `event_review`、`disposal_task`、`disposal_feedback` 汇总为 `{time,type,title,content}`：review（`复核有效`/`复核无效`/`复查通过`/`复查退回`，content=note）、task（标题"生成处置任务"，content=`{task_no} {title}`）、feedback（标题"提交处置反馈"，content=反馈内容），按 `time` 升序（同刻按 review→task→feedback 稳定排序），`data={items:[...]}`。

### D4 复核 `POST /api/v1/events/{id}/review`

- 依赖 `require_permissions("event:review")`；`ReviewIn`：`result: Literal["valid","invalid"]`、`staff_id: int | None = None`（alias staffId）、`note: str | None = Field(max_length=500)`。缺字段/越界由 pydantic → 40001。
- 选人解析：`post` 账号必须有 `staffId`（缺失 → `AppError(40001, "参数校验失败：请选择值守人", 400)`），并校验 `Staff` 存在、`enabled == 1`、`staff.area_id == user.area_id`，否则 40001；`personal` 账号忽略请求体 `staffId`，取 `user.staff_id`。
- 事务步骤（单 Session）：
  1. 取事件（无 → 40401）并做区域范围校验（post 跨区 → 40301）。
  2. `event.status != "pending"` → `AppError(40901, "该事件已被他人复核", 409, {"status": event.status})`。
  3. 计算目标状态与派发信息：`invalid` → `false_alarm`、`dispatch=None`；`valid` → 调 `resolve_route(db, event)` 得 `(reason | None, area, post_account)`，命中则目标 `pending_accept`，否则 `pending_dispatch`（`reason` 优先级：`no_area` → `area_disabled` → `no_post_account`，读 `camera.area_id`、`area.enabled`、`user(account_type='post', area_id=area.id, status=1, deleted_at IS NULL)`）。
  4. 条件更新：`UPDATE event SET status=:target WHERE id=:id AND status='pending'`；`rowcount == 0` → 回滚后重读当前状态并抛 40901（`data={"status": 当前状态}`）。
  5. `valid` 且命中路由时，先检查该事件是否已有 `status IN ('pending_accept','processing','pending_recheck')` 的任务，有则回滚并抛 40901（`该事件已存在未完成任务`）。
  6. 写 `event_review`（`review_type='initial'`、`result`、`reviewer_id=user.id`、`staff_id=resolved`、`note`）；命中路由时生成 `disposal_task`（`task_no`、`title`、`content`、`priority`、`deadline`、`status='pending_accept'`、`event_id`、`assigner_id=user.id`、`assignee_id=post_account.id`）并 flush 取 id，再写 `task_progress`（`action='create'`、`from_status=NULL`、`to_status='pending_accept'`、`operator_id=user.id`、`staff_id=resolved`、`content="复核有效，系统按区域自动派发"`）；写 `system_log`（`module='event'`、`action='event.review'`、`target_type='event'`、`target_id=str(event.id)`、`detail={fromStatus:"pending", toStatus:target, result, dispatch:…}`、`ip`）。
  7. 提交并返回 `{eventId, status: target, dispatch}`：`invalid` → `null`；命中 → `{dispatched:true, taskId, taskNo, assigneeId, assigneeName, areaName, deadline}`；未命中 → `{dispatched:false, reason}`。
- 并发语义：第 4 步的 `UPDATE ... WHERE status='pending'` 持有行锁，第二个并发请求在第一个提交后 `rowcount=0` → 40901；所有副作用与状态更新同一事务，失败整体回滚（事件保持 `pending`）。

### D5 派发默认值（docs/05 §1.8）

- 标题：`{区域名} {摄像头位置} {事件类型中文}核查`；若 `camera.name` 以 `area.name` 开头则省略前缀区域名（`实验楼 B204 化学实验室 烟雾核查`，与 docs/05 示例一致；否则如 `教学楼 第三教学楼 3F 走廊东 明火核查`）。
- 内容：按事件类型常量模板（fire：明火/设备异常确认与通风报警；smoke：查烟源与设备异常；fall：确认人员状况并联系校医；intrusion：核实身份劝离并检查门禁；illegal_park：核实车辆劝离/记录车牌；fire_lane：清理占用保持通道畅通）。
- 优先级：`event_level` 原样映射 `high/mid/low`。
- 截止时间：`now + 30min / +2h / +4h`（高/中/低，naive 本地时间写库，响应带时区）。
- `task_no`：`TK-{yyyymmdd}-{四位序号}`，事务内查当日最大编号 +1；唯一索引兜底，冲突按失败处理。

### D6 选人数据源、静态挂载与演示数据

- `GET /api/v1/staff`：登录即可（`get_current_user`），可选 `areaId`，`enabled==1`，按 id 升序，返回 `[{id,name}]`。
- `app/main.py` 创建 `STATIC_DIR = SERVER_DIR.parent / "static"`（`mkdir(exist_ok=True)`），`app.mount("/static", StaticFiles(directory=...), name="static")`，不鉴权；缺文件走统一异常处理返回 HTTP 404 `{code:40401}`。仓库提交 `static/.gitkeep`，`static/snapshots` 等被 `.gitignore` 忽略。
- `server/scripts/seed_demo_events.py`：定义 6 条待复核事件（CAM-01 明火、CAM-02 烟雾、CAM-03 跌倒、CAM-02 禁区入侵、CAM-06 违停、CAM-05 消防通道占用），每条从 `detection_rule` 按 `(camera, event_type)` 取 `rule_id`/`model_type`/`region_id`/`level_rules`，从 `model_version` 取 `model_version_id`，生成 `AL-{yyyymmdd}-9001..9006`、起止时间（当前时间前 N 分钟）、时长/置信度、`snapshot_path="snapshots/{event_no}.svg"`，并在 `static/snapshots/` 写带摄像头名与事件类型文字的占位 SVG；按 `event_no` 幂等（已存在跳过），末尾打印新增/跳过清单。

### D7 前端结构

- `utils/dict.js` 追加：`EVENT_TYPE_LABELS`（fire 明火 / smoke 烟雾 / fall 跌倒 / intrusion 禁区入侵 / illegal_park 违停 / fire_lane 通道占用）、`EVENT_STATUS_LABELS`（pending 待复核 / pending_dispatch 待派发 / pending_accept 待接收 / processing 处理中 / pending_recheck 待复查 / archived 已归档 / false_alarm 误报归档）、`EVENT_LEVEL_LABELS`（high 高 / mid 中 / low 低）、`DISPATCH_REASON_LABELS`；新增 `utils/format.js` 的 `formatDateTime(iso)`（本地 `YYYY-MM-DD HH:mm:ss`）。
- `api/events.js`：`listEvents(params)`、`getEvent(id)`、`getEventTimeline(id)`、`reviewEvent(id, payload)`；`api/staff.js`：`getStaff(areaId)`。
- `router/index.js`：`menuChildren` 映射改为 dashboard→`DashboardView`、events→`EventsView`、其余→`PlaceholderView`；新增隐藏子路由 `{ path: 'events/:id', name: 'event-detail', component: EventDetailView, meta: { title: '事件详情', permission: 'event:view' } }`。`MENU_ROUTES` 不变。`MainLayout` 的 `default-active` 改为：路由以 `/events/` 开头时高亮 `/events`，避免详情页菜单失焦。
- `components/StaffSelectDialog.vue`：props `modelValue`、`areaId`、`title`；`watch(modelValue)` 打开时调 `getStaff(areaId)`，`el-radio-group` 列表；确认按钮 `disabled = !selectedId || loading || staffs.length === 0`；空态文案"本区域暂无在岗人员，请联系管理员"；`emit('confirm', {id, name})` 并关闭，取消不发请求。
- `views/EventsView.vue`：筛选表单（状态默认 `pending`，下拉含"全部"+七态；类型/等级下拉；关键字；`el-date-picker type="datetimerange" value-format="YYYY-MM-DDTHH:mm:ss"`）；查询按钮重置 `page=1` 后请求；`el-table` 列（事件编号、摄像头、类型、等级 tag、开始时间、持续时长 `Ns`、状态 tag、复核人、缩略图 `el-image` 带 error 占位、操作"查看"）；分页 `el-pagination`（total、page、size=20）；空态文案"暂无符合条件的告警"；错误 `el-alert`；行/查看跳 `/events/{id}`。
- `views/EventDetailView.vue`：`onMounted` 并行取详情与时间线；40401 → 页面显示"资源不存在"+返回按钮；40301 → `ElMessage.error(message)` 并 `router.replace('/events')`；展示 `el-descriptions` 基础信息、截图 `el-image`（失败/为空占位）、媒体列表、复核记录表、`el-timeline` 时间线（空态"暂无记录"）；复核区 `v-if="event.status === 'pending' && auth.hasPermission('event:review')"`，含意见 `el-input textarea maxlength=500` 与"复核有效"/"复核无效"按钮；`needSelectStaff` 为真先开弹窗选人再提交，否则直接提交；提交体 `{result, staffId?, note?}`；成功 `ElMessage.success` 并把结果文案放入页面结果 `el-alert`（命中/待派发/误报），然后重新加载详情与时间线（状态变化后复核区消失）；40901 → 提示并重新加载；其他错误显示 `message`。
- 结果文案：`dispatched=true` → `已派发：任务 {taskNo} · 承接 {assigneeName}（{areaName}）· 截止 {deadline}`；`dispatched=false` → `已转待派发：{reason 中文}`；`invalid` → `已判定为误报归档`。

### D8 验证方式

- 后端：`python scripts/seed_demo_events.py` 后按 specs 用 curl 走列表/详情/时间线/复核（含 401/403/404/400/409、自动派发字段断言与库表行检查）+ 并行双请求验证并发互斥；改过的区域/岗位/摄像头/人员状态全部 SQL 恢复。
- 前端：`npm run build`；临时 playwright-core + 无头 Edge 脚本按 `specs/web-events` 场景验证列表、筛选、详情、复核、弹窗与 403/404 分支，结束后清理测试事件/恢复数据并删除临时脚本依赖（不入库）。

## Risks / Trade-offs

- [task_no 并发碰撞] 当日最大号 +1 在并发复核下可能重复 → 唯一索引 `uk_task_no` 兜底；冲突时整个事务回滚返回错误，重新复核即可；课程演示量级足够。
- [条件更新与副作用顺序] 必须先做 `UPDATE ... WHERE status='pending'` 再插子表，否则并发会写出两份复核记录 → 事务内按 D4 顺序执行，失败统一 `rollback()`。
- [时区混用] DB 存 naive 本地时间、接口输出带时区 → 入参用 `astimezone().replace(tzinfo=None)` 转本地 naive，出参统一 helper 转 `+08:00` iso。
- [岗位账号数据边界遗漏] 列表 join camera 过滤、详情/时间线/复核逐处校验 → 抽 `assert_event_area_scope(event, user)` 统一校验并在 4 个端点调用。
- [静态目录未入库] `static/snapshots` 被忽略，clone 后没有截图 → seed 脚本负责生成占位 SVG；生产素材由检测服务切片写入。
- [前端旧占位回归] 旧验收脚本把 `/events` 当占位页断言 → 本切片替换为真实列表，`web-events` spec 明确该页不再显示"后续切片实现"，其余占位页保持。
- [seed 数据污染演示] 种子事件保留在库中作为演示数据：事件编号固定为 `AL-<当日>-9001..9006`，重复运行跳过不翻倍。

## Migration Plan

1. 后端：模型 → `main.py` 挂静态 → `seed_demo_events.py` → `services/events.py` + `routers/events.py` → `routers/staff.py`，每步 `python -c` / curl 验证。
2. 前端：`dict/format` → `api/events|staff` → `StaffSelectDialog` → `EventsView` → `EventDetailView` → `router` 接入，`npm run build` 后联调。
3. 回填 `docs/04` §3 `GET /staff` 示例与 §5 详情/时间线响应示例；`docs/03`、`schema.sql`、`docs/05` 无改动。
4. 归档前确认验收数据恢复（临时改动的区域/岗位/摄像头/人员/事件/任务状态清理或保留种子事件并说明）。

## Open Questions

- 无阻塞问题。proposal 列出的 5 项假设（`assigner_id` 取复核人、标题去重、岗位账号 staffId 校验、岗位账号区域数据边界、seed 样例事件）在 review 时一并确认；不改变架构与任务拆分。

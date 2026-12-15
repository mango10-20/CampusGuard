# Design

## Context

- 后端已有：`app/core`（配置、同步 Session、统一响应/异常、JWT、`get_current_user`/`require_permissions`/`get_user_permissions`）、18 表全部 ORM 模型、认证 4 端点、事件查询/详情/时间线/复核 4 端点、`GET /staff`、`/static` 挂载、`seed_demo_events.py`（6 条 `pending` 事件 `AL-{当日}-9001..9006`）；`disposal_task`/`task_progress`/`disposal_feedback`/`event_review` 模型已存在但无任务接口。
- 前端已有：请求层（Bearer、拆包、401 处理）、auth store、路由守卫、菜单表（`/tasks` 当前指向 `PlaceholderView`，权限点 `task:view`）、`StaffSelectDialog`（`getStaff(areaId)` 单选，可复用）、`EventsView`/`EventDetailView`、`utils/dict.js`（事件字典）与 `utils/format.js`（`formatDateTime`）。
- 角色权限（`schema.sql`）：`admin` 全部权限；`guard` 含 `task:view`、`task:handle`，**不含** `task:dispatch`、`task:recheck`；`viewer` 不含 `task:*`。账号：`admin`（个人，`staff_id=1`）+ 6 个岗位账号 `post-teach/post-lab/post-dorm/post-lib/post-fire/post-gate`（区域 1–6，`guard` 角色）。
- 行为契约见 `specs/task-dispatch`、`specs/web-tasks`；状态机见 docs/05 §2（K1–K7）、接口见 docs/04 §6、权限矩阵见 docs/05 §7、默认值见 docs/05 §1.8。
- 已知缺口：docs/05 §2 有取消（K2/K7 → `cancelled`），但 docs/04 §6 没有取消端点，docs/05 §1.2 事件状态机也没有 `cancelled` 对应状态与副作用；本切片不实现取消。

## Goals / Non-Goals

**Goals**
- 用已建好的表完成「任务中心 → 接单 → 追加进度 → 提交反馈 → 复查」后端链路与前端页面，落实岗位账号选人（双维度）与区域数据边界。
- 补齐 `POST /api/v1/tasks` 人工指派及事件详情页入口，让 `pending_dispatch` 事件能被兜底处理。
- 状态转移全部条件更新、任务与事件同事务联动，并发只成功一个。

**Non-Goals**
- 任务取消（K2/K7）、WebSocket 推送（docs/04 §9 的 `task.*`）、反馈附件上传、账号增删改（docs/04 §3 其余端点）、统计/日志/管理页、检测服务。

## Decisions

### D1 模块划分与复用

- 新增 `app/schemas/tasks.py`（入参 `CreateTaskIn`/`AcceptIn`/`ProgressIn`/`FeedbackIn`/`RecheckIn`，继承 `schemas.events.CamelModel`，字段 snake_case + `to_camel` 别名）、`app/services/tasks.py`（规则全部在此）、`app/routers/tasks.py`（7 个端点，薄路由，`/api/v1` 前缀挂到 `main.py`）。
- 新增只读账号列表：`app/services/users.py` + `app/routers/users.py`（`GET /users`），同样挂到 `main.py`。
- 复用而非复制 `services/events.py` 的规则与常量：`EVENT_LABELS`、`STATUS_LABELS`、`DEADLINE_MINUTES`、`TASK_CONTENT_TEMPLATES`、`UNFINISHED_TASK_STATUSES`、`to_local_iso`、`to_local_naive`、`_next_task_no`、`_build_task_title`、`_load_event_and_camera`；把 `_resolve_staff_id` 提为公开 `resolve_staff_id(db, user, staff_id: int | None)`（`review_event` 改为调用它，行为不变）。`_build_task_title(area: Area | None, camera, event_type)` 扩展为 `area is None` 时返回 `{camera.name} {事件类型}核查`，原逻辑不变。依赖方向：`services/events.py` 不 import `services/tasks.py`，无循环。
- 不复用 `_create_task`（其进度文案写死"复核有效，系统按区域自动派发"）；人工指派在 `services/tasks.py` 内按同样默认值构造 `DisposalTask`，`content` 写"管理员人工指派"。

### D2 任务列表 `GET /api/v1/tasks`

- 依赖 `require_permissions("task:view")` + `get_db`。Query：`status`、`assigneeId`、`eventId`、`page`（`ge=1`，默认 1）、`size`（默认 20，`>100` 在 service 钳制为 100）。`page=0` 由 FastAPI 校验 → 40001。
- 查询：`disposal_task` join `event` join `camera`；`post` 账号追加 `camera.area_id == user.area_id`（`area_id` 为空返回空列表）。计数后分页，`order_by(DisposalTask.created_at.desc(), DisposalTask.id.desc())`。
- 装配：本页 `assigner_id`/`assignee_id` 批量查 `user.real_name`；`handler_staff_id` 批量查 `staff.name`；`event` 的 `event_no`、`event_type`、`event_label`。字段见 spec，`deadline`/`acceptedAt`/`submittedAt`/`finishedAt`/`createdAt` 用 `to_local_iso`。`overdue = status in ('pending_accept','processing') and deadline is not None and deadline < datetime.now()`（DB 为 naive 本地时间）。`content` 不进列表项。

### D3 任务详情 `GET /api/v1/tasks/{id}`

- 依赖 `task:view`。取任务（无 → 40401）+ 事件 + 摄像头；`post` 账号校验 `camera.area_id == user.area_id`，否则 40301。
- 返回任务全字段（列表字段 + `content`、`updatedAt`、`overdue`）+ `event`（`id/eventNo/eventType/eventLabel/eventLevel/eventStatus/eventStatusLabel/cameraName/regionName/snapshotUrl`，区域名按 `camera.area_id` 查 `area.name`，截图同事件接口）+ `progress` + `feedbacks`。
- `progress`：join `user.real_name`（operatorName）与 `staff.name`（staffName），按 `created_at, id` 升序；`actionLabel` 常量 `PROGRESS_ACTION_LABELS`（create 生成任务 / accept 接单 / start 开始处理 / note 进度备注 / submit 提交反馈 / return 复查退回 / complete 复查通过）；状态码中文复用 `STATUS_LABELS`（`from/to` 为空时标签为 `null`）；`content` 可空。
- `feedbacks`：join 提交账号姓名与 `staff.name`，按 `created_at, id` 升序；`mediaPaths` 取 `fb.media_paths or []`。

### D4 通用转移骨架与错误约定

- `_load_task_scope(db, user, task_id) -> (task, event, camera)`：任务不存在 → 40401；事件按 `task.event_id` 取、摄像头按 `event.camera_id` 取；`post` 账号校验 `camera.area_id == user.area_id` → 否则 40301。
- `_assert_assignee(task, user)`：`task.assignee_id != user.id` → `AppError(40301, "无该操作权限", 403)`（仅接单、追加进度、提交反馈调用；复查不调用）。
- 选人：`resolve_staff_id(db, user, staff_id)`：`post` 账号缺失 → 40001 "参数校验失败：请选择值守人"；staff 不存在/停用/不属于账号区域 → 40001 "参数校验失败：值守人不属于当前区域或已停用"；`personal` 忽略入参返回 `user.staff_id`。
- 409 约定：
  - 任务状态不满足前置或任务条件更新 0 行：先 `rollback()` 再重读任务，抛 `AppError(40901, "该任务状态已变更", 409, {"status": 当前任务状态})`。
  - 任务更新成功但事件条件更新 0 行：`rollback()`（任务改动一并回滚），重读任务与事件，抛 `AppError(40901, "事件状态与任务不一致，请刷新重试", 409, {"status": 任务当前状态, "eventStatus": 事件当前状态})`。
  - 人工指派事件非 `pending_dispatch` / 条件更新 0 行：`AppError(40901, "该事件不在待派发状态", 409, {"status": 事件当前状态})`；已有未完成任务：`AppError(40901, "该事件已存在未完成任务", 409)`。
- 事务顺序统一为「校验 → 条件 UPDATE（先任务/事件，受影响行数 0 即回滚）→ INSERT 流水/反馈/复核/日志 → `flush()` 取 id → `commit()`」，确保行锁串行化并发请求；所有写入用 `datetime.now()` 的 naive 本地时间。
- `system_log` 统一 `target_type='task'`、`target_id=str(task.id)`、`success=1`、`ip` 取自 `request.client.host`；`detail` 含 `fromStatus`/`toStatus` 及各自特有字段（`result`、`feedbackId`、`reviewId`、`taskNo`、`assigneeId`、`handlerStaffId`）。

### D5 各动作的事务步骤

- **人工指派 `POST /tasks`**（`task:dispatch`）：`CreateTaskIn{event_id, assignee_id, staff_id?}` → 解析操作人 staff → `_load_event_and_camera`（40401）→ 事件非 `pending_dispatch` → 40901（带 `data.status`）→ 承接账号校验（存在、`deleted_at IS NULL`、`status=1`、`get_user_permissions` 含 `task:handle`，否则 40001 "参数校验失败：承接账号不可用或无权处理任务"）→ 查未完成任务（`UNFINISHED_TASK_STATUSES`）→ 计算默认值（`area = db.get(Area, camera.area_id)` 可为 `None`；`title=_build_task_title(area, camera, event.event_type)`；`priority=event.event_level if in DEADLINE_MINUTES else 'mid'`；`deadline=now+timedelta(minutes=DEADLINE_MINUTES[priority])`；`task_no=_next_task_no(db, now)`）→ 条件更新事件 `pending_dispatch → pending_accept`（0 行 → rollback + 40901）→ 新增 `DisposalTask` + flush + `TaskProgress(action='create', from=None, to='pending_accept', operator_id=user.id, staff_id=staff, content="管理员人工指派")` + `SystemLog(action='task.assign')` → commit → 返回 `{taskId, taskNo, eventId, eventStatus, assigneeId, assigneeName, deadline}`。
- **接单 `POST /tasks/{id}/accept`**（`task:handle`）：`AcceptIn{staff_id?}` → scope → assignee → resolve staff → 任务状态非 `pending_accept` → 40901（任务状态）→ 条件更新任务 `pending_accept → processing`，写 `accepted_at=now`、`started_at=task.started_at or now`、`handler_staff_id=staff`（0 行 → rollback + 40901）→ 条件更新事件 `pending_accept → processing`（0 行 → rollback + "事件状态与任务不一致，请刷新重试"）→ `TaskProgress(action='accept', from='pending_accept', to='processing', operator_id=user.id, staff_id=staff, content=None)` + `SystemLog(action='task.accept')` → commit → 返回 `{taskId, status, eventStatus, handlerStaffId, handlerStaffName, acceptedAt}`。
- **追加进度 `POST /tasks/{id}/progress`**（`task:handle`）：`ProgressIn{content}`（`field_validator` 去首尾空白后 1–500 字，空/超长 → 40001）→ scope → assignee → 任务状态非 `processing` → 40901 → 插入 `TaskProgress(action='note', from='processing', to='processing', operator_id=user.id, staff_id=task.handler_staff_id, content=content)` + `SystemLog(action='task.progress')` → commit → 返回 `{progressId, taskId, status}`（不更新任务/事件行）。
- **提交反馈 `POST /tasks/{id}/feedback`**（`task:handle`）：`FeedbackIn{staff_id?, content(1–2000), result?(≤64), media_paths(≤9 条，每条≤255)}` → scope → assignee → resolve staff → 任务状态非 `processing` → 40901 → 条件更新任务 `processing → pending_recheck`、`submitted_at=now`（0 行 → rollback + 40901）→ 条件更新事件 `processing → pending_recheck`（0 行 → rollback + 事件不一致）→ 新增 `DisposalFeedback(task_id, submitter_id=user.id, staff_id=staff, content, result, media_paths=media_paths or None)` + flush + `TaskProgress(action='submit', from='processing', to='pending_recheck', operator_id=user.id, staff_id=staff, content='提交处置反馈')` + `SystemLog(action='task.feedback', detail 含 feedbackId)` → commit → 返回 `{feedbackId, taskId, status, eventStatus, submittedAt}`。
- **复查 `POST /tasks/{id}/recheck`**（`task:recheck`）：`RecheckIn{staff_id?, result: Literal['pass','return'], note?(≤500)}`；service 中 `result=='return'` 且 `note` 去空白为空 → 40001 "参数校验失败：退回时必须填写复查意见" → scope → resolve staff → 任务状态非 `pending_recheck` → 40901 → 条件更新任务（`pass`：`status='done', finished_at=now`；`return`：`status='processing'`，不动 `finished_at`/`submitted_at`；`WHERE status='pending_recheck'`）→ 条件更新事件（`archived` / `processing`；`WHERE status='pending_recheck'`；0 行 → rollback + 事件不一致）→ 新增 `EventReview(event_id, reviewer_id=user.id, staff_id=staff, review_type='recheck', result=result, note=note or None)` + flush + `TaskProgress(action='complete'|'return', from='pending_recheck', to='done'|'processing', operator_id=user.id, staff_id=staff, content=note or None)` + `SystemLog(action='task.recheck', detail 含 result/reviewId)` → commit → 返回 `{taskId, status, eventStatus, result, reviewId}`。

### D6 只读账号列表 `GET /api/v1/users`

- 依赖 `require_permissions("account:view")`。Query：`keyword`、`role`、`status`（0/1）、`accountType`（`personal`/`post`）、`page`（ge=1）、`size`（默认 20，钳制 100）。
- 查询：`user.deleted_at IS NULL`；`keyword` 模糊匹配 `username` 或 `real_name`；`status`/`account_type` 等值；`role` 用 `EXISTS (user_role JOIN role WHERE role.code=:role AND user_role.user_id=user.id)` 避免重复；`order_by(User.id)`；count 后分页。
- 装配：批量取 `user_role JOIN role` 得每账号 `roles`（按 role.id 升序 code 数组）；`permissions` 复用 `get_user_permissions`；`areaName` 按 `area_id` 查 `area.name`（`NULL` 时为 `null`）。响应 `{items,total,page,size}`，项字段见 spec。

### D7 演示数据 `seed_demo_tasks.py`

- 在 `seed_demo_events.py` 之后运行（在 server/ 目录 `python scripts/seed_demo_tasks.py`）；幂等：按 `event_no`/`task_no` 已存在则跳过；所有日期用当日 `yyyymmdd`。
- 新增事件（从 `camera`/`detection_rule`/`model_version` 取关联字段，快照沿用占位 SVG 约定并写入 `static/snapshots/`）：
  - `AL-{d}-9007`：CAM-06 违停、`pending_dispatch`（配 1 条 `event_review(initial, valid)`、reviewer=admin、staff=1、note="复核有效，待管理员人工指派"），供人工指派演示；
  - `AL-{d}-9101..9104`：分别为 CAM-01 明火（high，`pending_accept`）、CAM-02 烟雾（high，`processing`）、CAM-03 跌倒（mid，`pending_recheck`）、CAM-04 烟雾（low，`archived`）。
- 新增任务（`task_no` 固定 `TK-{d}-9001..9004`，避开自动编号 `0001` 起的序列）：
  - `9001`：事件 9101、承接 `post-teach`、`pending_accept`，仅 `progress(create)`；
  - `9002`：事件 9102、承接 `post-lab`，`accepted_at/started_at` 非空、`handler_staff_id=2`（陈明），`status='processing'`，`progress(create, accept)` + 1 条 `note` 进度备注；
  - `9003`：事件 9103、承接 `post-dorm`、`handler_staff_id=3`（刘洋），`submitted_at`，`status='pending_recheck'`，`progress(create, accept, submit)` + 1 条 `disposal_feedback`；
  - `9004`：事件 9104、承接 `post-lib`、`handler_staff_id=4`（赵敏），`finished_at`，`status='done'`，`progress(create, accept, submit, complete)` + 1 条 `disposal_feedback` + 1 条 `event_review(recheck, pass)`。
- 任务截止时间：已完成/待复查用较近的过去或将来时间，`9001`/`9002` 保留至少一条 `deadline` 已过期以演示逾期标红（`9001` 设过去时间 → 待接收 + 逾期）。
- 不改 `AL-{d}-9001..9006` 六条待复核种子的事件/状态/无任务约束（复核演示仍从 6 条 `pending` 开始）。
- 说明：不生成 `cancelled` 任务样例（无取消接口、事件无对应状态）。

### D8 前端结构

- `utils/dict.js` 追加：`TASK_STATUS_LABELS`（`pending_accept` 待接收 / `processing` 处理中 / `pending_recheck` 待复查 / `done` 已完成 / `cancelled` 已取消）、`TASK_STATUS_OPTIONS`、`PRIORITY_LABELS`（`high` 高 / `mid` 中 / `low` 低）、`PROGRESS_ACTION_LABELS`（与后端一致）。`api/tasks.js`：`listTasks(params)`、`getTask(id)`、`assignTask(payload)`、`acceptTask(id, payload)`、`addTaskProgress(id, payload)`、`submitTaskFeedback(id, payload)`、`recheckTask(id, payload)`；`api/users.js`：`listUsers(params)`。
- `router/index.js`：`VIEW_BY_NAME` 增 `tasks: TasksView`；新增隐藏子路由 `{ path: 'tasks/:id', name: 'task-detail', component: TaskDetailView, meta: { title: '任务详情', permission: 'task:view' } }`。`MENU_ROUTES` 不变。`MainLayout` 的侧栏高亮：路由路径以某菜单路径为前缀（如 `/events/` → `/events`、`/tasks/` → `/tasks`）时高亮该菜单项，其余取当前路径。
- `views/TasksView.vue`：`filters.status` 默认 `''`（全部），查询 `listTasks({status 非空才带, page, size:20})`；表格列：任务编号、标题（`show-overflow-tooltip`）、事件编号、优先级 tag（high danger / mid warning / low info）、承接账号、处理人、截止时间（`row.overdue` 时加 `.overdue-text` 红色样式与 `<el-tag type="danger" size="small">已超时</el-tag>`）、状态 tag、操作"查看"；行点击与"查看"跳 `/tasks/{id}`；`el-table` 空数据插槽"暂无任务"；错误 `el-alert` 文案"任务列表加载失败，请稍后重试"；分页 `el-pagination`（current-page/page-size=20，total，仅切页）。
- `views/TaskDetailView.vue`：`onMounted` 调 `getTask(id)`；40401 → `notFound` 显示空态"资源不存在"；40301 → `ElMessage.error(e.message)` 并 `router.replace('/tasks')`；其他错误 `el-alert`。计算属性：`canAccept = status==='pending_accept' && task.assigneeId === auth.user?.id && hasPermission('task:handle')`、`canProgress`/`canFeedback` 同理（`processing`）、`canRecheck = status==='pending_recheck' && hasPermission('task:recheck')`；`noticeText` 按状态：`pending_accept`→"等待负责人接单"、`processing`→"等待负责人处理"、`pending_recheck`→"等待管理员复查"、`done`→"复查通过，任务已完成"、`cancelled`→"任务已取消"；无操作区可显示时用 `el-alert type=info` 显示 `noticeText`。详情区（`el-descriptions`）含任务字段、承接/派发账号、实际处理人、各时间、优先级/状态/逾期 tag；内容区；事件摘要卡（`el-image` 截图 或"暂无截图"，按钮"查看事件详情"跳 `/events/{event.id}`）；反馈表（时间/提交账号/值守人/处置结果/现场情况说明/附件链接）；进度表（时间/动作中文/操作账号/值守人/状态变化 `from → to`/内容）；无记录显示"暂无处置反馈"/"暂无进度记录"。
- 操作交互：统一 `submitting` 布尔与 `pendingAction` 标记复用一个 `StaffSelectDialog`（`areaId = auth.user?.areaId`、`title="选择当班值守人"`）；`needSelectStaff` 时先弹窗，`@confirm` 按 `pendingAction` 调对应提交函数（accept/feedback/recheck），取消不请求。接单/反馈/复查成功后 `ElMessage.success(对应文案)` 并 `await loadTask()`；40901 时 `ElMessage.warning(e.message)` 并 `await loadTask()`；其他错误 `ElMessage.error(e.message)`。进度/反馈提交前在页面做 trim 非空校验（空则 `ElMessage.warning`，不发请求）。
- `views/EventDetailView.vue`：新增"人工指派"区块（`v-if="canManualAssign"`，`canManualAssign = event.status==='pending_dispatch' && auth.hasPermission('task:dispatch')`）；`loadDetail` 成功后若 `canManualAssign` 且候选未加载则调 `listUsers({status:1,size:100})` 并过滤 `permissions.includes('task:handle')`，失败置 `assignError='承接账号加载失败，请稍后重试'`；`el-select` 选项文案 `${realName}（${username} · ${ACCOUNT_TYPE_LABELS[accountType] || accountType}${areaId ? ' / ' + (areaName || areaName(areaId)) : ''}）`；无候选显示"暂无可指派的账号"；"指派"按钮 `:disabled="!selectedAssignee || assigning"`（有 `assignError` 或候选为空时保持禁用）；点击调 `assignTask({eventId, assigneeId})`，成功 `ElMessage.success(`已指派：任务 ${data.taskNo} · 承接 ${data.assigneeName}`)` 并 `loadDetail()`，40901 `ElMessage.warning(message)` 并 `loadDetail()`，其他 `ElMessage.error(message)`；提交中按钮 loading/disabled。其余复核区逻辑不动。
- 不改：`api/events.js`、`api/auth.js`、`api/staff.js`、`StaffSelectDialog.vue`、`MainLayout` 菜单表、`web-shell` 守卫逻辑。

### D9 验证方式

- 后端：先 `python scripts/seed_demo_events.py` 再 `python scripts/seed_demo_tasks.py`；按 `specs/task-dispatch` 全 Scenario 用 curl + SQL 断言（7 任务端点 + `GET /users`，含 40001/40101/40301/40401/40901、逾期、区域边界、并发成对 curl、事件/任务不一致回滚）；每项测试后 SQL 恢复被改数据（账号状态、事件/任务状态、进度/反馈/复核行按需清理），最后重置并重跑两份 seed。
- 前端：`npm run build` 退出码 0；临时 playwright-core + 无头 Edge 按 `specs/web-tasks` 全 Scenario 验证任务列表/详情/接单/进度/反馈/复查/人工指派及 404/403/409 分支；回归登录/退出/改密/事件列表与复核、侧栏 11/7/4；结束后清理临时账号与测试改动并恢复 seed 数据，临时脚本不入库。

## Risks / Trade-offs

- [取消缺口] docs/05 §2 的 `cancelled` 与事件状态机无对应、docs/04 无端点 → 本切片只保留状态枚举展示与筛选，不实现取消；后续如要 K2/K7 需先补 docs/04 §6 与 docs/05 §1.2/§1.3 的对齐。
- [并发与事务顺序] 条件 UPDATE 之后才插子表，失败必须 `rollback()` 并重读当前状态再抛 40901，否则会留下孤儿进度/反馈/复核或错误 `data.status` → 统一走 D4 骨架，所有动作同一模式。
- [事件/任务状态漂移] 早期测试或手工 SQL 可能让事件与任务状态不一致 → 每次转移都同时条件更新两者，不一致即回滚并返回"事件状态与任务不一致，请刷新重试"。
- [人工指派派给不能接单的账号] 账号无 `task:handle` 或已停用会让任务卡死 → `POST /tasks` 校验承接账号权限与状态，前端候选也按 `permissions` 过滤。
- [岗位账号边界] 任务列表/详情漏加区域过滤会泄露其他区域任务 → 列表在查询层 join camera 过滤，详情/各动作统一 `_load_task_scope` 校验。
- [改动 `services/events.py` 共享函数] 抽 `resolve_staff_id` 与 `_build_task_title(area=None)` 可能影响复核 → 不改变复核分支结果，验收时回归事件复核全部既有场景（valid/invalid/自动派发/三原因/并发）。
- [演示数据扩张] seed_demo_tasks 新增 5 条事件会改变事件列表"全部"视图条数与总任务数；验收/演示口径需写明先跑两个 seed；`seed_demo_events.py` 单独可重复运行仍只保证 6 条待复核。
- [时间口径] DB naive 本地时间 vs 接口带时区 ISO → 统一 `to_local_iso` 输出、`datetime.now()` 写库、`overdue` 用同一本地时钟比较。

## Migration Plan

1. 后端：`services/events.py` 小重构（`resolve_staff_id`、`_build_task_title`）→ `schemas/tasks.py`、`services/tasks.py`、`routers/tasks.py`、`services/users.py`、`routers/users.py`、`main.py` → 重启 uvicorn，逐端点 curl 验证（每步验证并勾 tasks）。
2. 演示数据：`scripts/seed_demo_tasks.py` 编写并跑两次验证幂等与库表行。
3. 前端：`dict.js` → `api/tasks.js`/`api/users.js` → `router/index.js`/`MainLayout.vue` → `TasksView.vue` → `TaskDetailView.vue` → `EventDetailView.vue` 人工指派 → `npm run build` 与无头 Edge 验收。
4. 回填 `docs/04-接口契约.md`：§3 补 `GET /users` 列表示例，§6 补各任务端点请求/响应示例与 409/400 说明；`docs/03`、`schema.sql`、`docs/05` 不改（取消缺口只记录在交接说明）。
5. 清理测试数据、恢复账号/事件/任务至 seed 状态（2 份 seed 跑完：6 条待复核 + 4 条任务样例 + 1 条待派发样例）。

## Open Questions

- 无阻塞问题。proposal 列出的 5 项假设（承接账号本人限制、追加进度沿用 handler_staff_id、人工指派候选需 `task:handle`、任务/事件联动回滚、`pending_dispatch` 样例与标题退化规则）在 review 时一并确认；不改变架构与任务拆分。

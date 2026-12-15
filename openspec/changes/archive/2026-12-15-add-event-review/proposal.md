# Proposal

## Why

认证四端点与前端登录/退出/改密已闭环，但主链路仍停在骨架：`/events` 只是占位页，后端没有事件读写与复核接口。复核（docs/05 §1 的 T1–T3）是整个处置闭环的入口——「疑似事件 → 人工复核 → 自动派发 → 处置反馈 → 复查归档」第一刀就落在这里，没有它后面的接单、反馈、复查都没有数据来源。

## What Changes

**后端 `server/`**

- 补 ORM 模型（与 `schema.sql` 对齐，不改表结构）：`camera`、`detection_region`、`event`、`event_media`、`event_review`、`disposal_task`、`task_progress`、`disposal_feedback`（后四个为事件域与派发落库所需）。
- 事件接口（docs/04 §5）：
  - `GET /api/v1/events`：多条件筛选（`status` `eventType` `level` `cameraId` `startTime` `endTime` `keyword`）+ 分页（`page`/`size`，默认 20、上限 100），默认按开始时间倒序；返回字段按 docs/04 §5 列表项（含 `cameraName`、`regionName`、`eventLabel`、`statusLabel`、`snapshotUrl`、`reviewer` 等）；岗位账号只返回本区域事件。
  - `GET /api/v1/events/{id}`：详情，含 `media[]` 与 `reviews[]`；岗位账号禁止跨区域访问（40301），不存在返回 40401。
  - `GET /api/v1/events/{id}/timeline`：复核、任务、反馈按时间升序合并。
  - `POST /api/v1/events/{id}/review`：人工复核（`result: valid|invalid`、`note`、`staffId`）；岗位账号 `staffId` 必填且为本区域在岗人员（否则 40001），个人账号取 `user.staff_id`。
- 复核状态机与副作用（docs/05 §1.2、§1.3）：用条件更新 `WHERE status='pending'` 实现并发互斥（0 行 → 40901 并带当前状态）；写 `event_review`、`system_log`；无效 → `false_alarm`；有效 → 按 `event.camera_id → camera.area_id → 启用状态岗位账号` 自动路由，命中时创建 `disposal_task`（标题/内容/优先级/截止时间按 §1.8 默认规则生成，`assignee_id` 为区域岗位账号）与 `task_progress(create)`、事件变 `pending_accept`，响应带 `dispatch` 结果；三条件任一不成立 → `pending_dispatch`，`dispatch.reason` 为 `no_area` / `area_disabled` / `no_post_account`。
- 选人数据源：`GET /api/v1/staff?areaId=`（登录即可，返回该区域在岗 `staff` 的 `{id,name}` 列表）。
- 静态资源：业务服务把根目录 `static/` 挂到 `/static`（docs/04 §10，展示事件截图，不鉴权）。
- 演示数据脚本 `server/scripts/seed_demo_events.py`：幂等生成 6 条待复核样例事件（6 类事件各一，覆盖 CAM-01/02/03/02/06/05）并按事件编号写入占位 SVG 截图到 `static/snapshots/`（该目录已被 gitignore）；本切片不实现算法推送 `POST /api/v1/infer/events`，留给检测服务切片。

**前端 `web/`**

- `/events` 由占位视图替换为真实事件列表页：状态（默认待复核）、事件类型、等级、关键字、日期范围筛选 + 分页表格（编号、摄像头、类型、等级、时间、状态、复核人、缩略图、操作），点击行/按钮进详情。
- 新增隐藏详情路由 `/events/:id`（不进侧栏，`meta.permission='event:view'`）与事件详情页：基础信息、截图与媒体、复核记录、时间线、返回列表；状态为 `pending` 且具备 `event:review` 时显示复核区（复核意见 + 复核有效/复核无效）。
- 通用选人弹窗 `components/StaffSelectDialog.vue`：按当前岗位账号的 `areaId` 调 `GET /api/v1/staff` 加载在岗人员，未选不可确认；岗位账号（`needSelectStaff=true`）点复核时先弹窗选人再提交，个人账号直接提交；提交成功展示派发结果（任务编号/承接账号/区域/截止时间，或待派发原因），失败展示 `40001`/`40901` 的 `message` 并刷新。
- `api/events.js`、`api/staff.js`、`utils/dict.js`（事件类型/状态/等级字典）、`utils/format.js`（时间格式化）；`router/index.js` 仅把 `/events` 指向真实视图并挂 `/events/:id`，菜单表与侧栏计数不变。

**不在本切片**：任务中心与接单/进度/反馈/复查（`add-task-dispatch`，消费本切片生成的 `disposal_task`）、管理员人工指派 `POST /api/v1/tasks`、算法推送 `/infer/events` 与 WebSocket 通知、历史事件页、统计与日志页。

## Capabilities

### New Capabilities

- `event-review`: 事件列表/详情/时间线查询、人工复核参数与选人校验、复核状态转移（含并发互斥）、自动派发与待派发路由、复核选人数据源、静态资源访问的后端可验证行为。
- `web-events`: 前端事件列表页、事件详情页、复核操作与选人弹窗的可验证行为。

### Modified Capabilities

（无。`web-shell` 的菜单/守卫、`user-auth`、`web-login`、`web-password` 行为不变；`/events` 不再渲染占位视图，其余占位页面保持。）

## Impact

- 代码：`server/app/models/`（新增 8 个模型导出）、`app/services/events.py`、`app/services/staff.py`、`app/routers/events.py`、`app/routers/staff.py`、`app/schemas/events.py`、`app/main.py`（挂 `/static`）、`scripts/seed_demo_events.py`；`web/src/api/{events,staff}.js`、`web/src/components/StaffSelectDialog.vue`、`web/src/views/{EventsView,EventDetailView}.vue`、`web/src/router/index.js`、`web/src/utils/{dict,format}.js`。首次在仓库创建 `static/` 与 `static/.gitkeep`（截图/片段目录已被 gitignore）。
- 接口：新增 docs/04 §5 的 4 个事件端点、docs/04 §3 的 `GET /staff`、挂载 `/static`；未实现 `POST /tasks` 与 `/infer/events`。`GET /events/{id}`、`/timeline`、`GET /staff` 的响应字段在 docs/04 无示例，由 design 定义，apply 收尾回填 docs/04 §3/§5。
- 数据库：**不改表结构**，`schema.sql`、docs/03 无需同步；写入 `event`、`event_review`、`disposal_task`、`task_progress`、`system_log`，读 `camera`、`detection_region`、`detection_rule`、`model_version`、`staff`、`area`、`role`。
- 文档：涉及 docs/04（§3、§5、§10）、docs/05（§1 状态机、§1.8 默认值，实现遵循、不改）、docs/06（§3.3、§4 页面清单）；apply 收尾补 docs/04 响应示例，其余不动。
- 用例规约：与修订后的 UC-03、UC-04、UC-06 一致（UC-11/12 属 `add-task-dispatch`，本切片只落 `disposal_task` 初始行）；UC-08 历史查询可复用列表接口，页面留后续。
- **待 review 确认的假设**：
  1. 自动派发任务的 `assigner_id` 记复核触发人的账号 id（表结构无"系统"账号）。
  2. 任务标题按 `{区域名} {摄像头位置} {事件类型}核查` 生成；若摄像头名称已以区域名开头则不重复拼接（`实验楼 B204 化学实验室 烟雾核查`，与 docs/05 示例一致）。
  3. 岗位账号复核时 `staffId` 必须是本区域且 `enabled=1` 的 `staff`，否则 40001；个人账号忽略请求体 `staffId`，一律取 `user.staff_id`。
  4. 岗位账号（`account_type=post`）的事件列表/详情/时间线只返回本区域（`camera.area_id = user.area_id`）数据，跨区域详情返回 40301（落实 docs/05 §1.6"区域即权限边界"）。
  5. 样例事件由 seed 脚本生成，不实现算法推送端点；`assigner_id`/`task_no` 规则见 design。

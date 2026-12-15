# Proposal

## Why

复核与自动派发已打通，`disposal_task` 里已有待接收任务，但闭环停在了第一步：后端没有 `/tasks` 系列接口，前端没有任务中心页面，任务只能看不能动。安保人员接不了单、写不了进度、交不了反馈，管理员复查不了，事件状态永远停在 `pending_accept`。另外 `pending_dispatch` 事件目前没有人工指派入口，区域没配岗位账号时事件只能干等。

本切片按 docs/05 §2 的任务状态机（K1–K7）与 docs/04 §6 的接口契约，补齐「任务中心 → 接单 → 进度 → 反馈 → 复查」的处置闭环，并把 `POST /tasks` 人工指派接到界面，让事件能从 `pending_dispatch` 人工兜底进入 `pending_accept`。

## What Changes

**后端 `server/`**

- 任务接口（docs/04 §6，均不改表结构，复用已有 `disposal_task`/`task_progress`/`disposal_feedback`/`event_review`/`system_log` 模型）：
  - `GET /api/v1/tasks`：权限 `task:view`；筛选 `status`/`assigneeId`/`eventId` + 分页（`page`/`size`，默认 20、上限 100），默认按创建时间倒序；列表项含任务编号、标题、事件编号/类型、优先级、承接账号、实际处理人、截止时间、状态及中文标签、`overdue`；岗位账号只返回本区域（按事件摄像头所属区域）任务。
  - `GET /api/v1/tasks/{id}`：详情，含事件摘要（事件编号/类型/等级/摄像头/截图/状态，可跳转事件详情）、进度流水 `progress[]`、处置反馈 `feedbacks[]` 与 `overdue`；不存在 40401，岗位账号跨区域 40301。
  - `POST /api/v1/tasks`：人工指派（T4，权限 `task:dispatch`），请求体 `{eventId, assigneeId, staffId?}`；仅允许事件处于 `pending_dispatch`，否则 40901（带当前事件状态）；承接账号必须启用、未删除且具备 `task:handle` 权限（否则 40001）；任务标题/内容/优先级/截止时间沿用 docs/05 §1.8 默认规则；同事务条件更新事件 `pending_dispatch → pending_accept`、写 `disposal_task`、`task_progress(create)`、`system_log`。
  - `POST /api/v1/tasks/{id}/accept`：接单（K1，`task:handle`），仅承接账号本人可操作（否则 40301）；岗位账号必须传本区域在岗 `staffId`（40001）；条件更新任务 `pending_accept → processing`（写 `accepted_at`、`handler_staff_id`、`started_at`）与事件 `pending_accept → processing`，写 `task_progress(accept)`、`system_log`。
  - `POST /api/v1/tasks/{id}/progress`：追加进度备注（K3，`task:handle`），仅承接账号本人、任务处于 `processing`；`content` 必填 1–500 字；不追问选人，`staff_id` 沿用任务已登记的 `handler_staff_id`；写 `task_progress(note)`、`system_log`，状态不变。
  - `POST /api/v1/tasks/{id}/feedback`：提交处置反馈（K4，`task:handle`），仅承接账号本人、任务处于 `processing`；`content` 必填（1–2000 字）、`result` 最多 64 字、`mediaPaths` 为字符串数组（最多 9 条）；岗位账号必须传 `staffId`；写 `disposal_feedback`（`submitter_id`+`staff_id` 双维度），条件更新任务 `processing → pending_recheck`（写 `submitted_at`）与事件 `processing → pending_recheck`，写 `task_progress(submit)`、`system_log`。
  - `POST /api/v1/tasks/{id}/recheck`：复查（K5/K6，`task:recheck`）；`result` 取 `pass`/`return`，`return` 时 `note` 必填（40001）；`pass` → 任务 `done` + `finished_at`、事件 `archived`；`return` → 任务与事件都回到 `processing`；写 `event_review(recheck, pass|return)`、`task_progress(complete|return)`、`system_log`。
- 状态转移与并发：任务与事件的状态更新全部用条件更新（`WHERE status=原状态`），受影响行数为 0 即回滚并返回 40901（带当前状态）；任务状态与事件状态在同一事务内联动，失败整体回滚。每个动作都先校验权限点、操作人（承接账号本人）与选人（岗位账号 `staffId` 本区域在岗），再做条件更新。
- 逾期标记：`overdue = status IN ('pending_accept','processing') AND deadline < NOW()`，仅在列表/详情响应中计算，不改库、不自动推进状态（docs/05 §2.2）。
- 只读账号列表 `GET /api/v1/users`（权限 `account:view`，按 docs/04 §3 的列表端点先落最小只读版）：支持 `keyword`/`role`/`status`/`accountType`/`page`/`size`，排除逻辑删除账号，返回账号基础信息、角色码与权限点，供人工指派弹窗选择承接账号；账号增删改（docs/04 §3 其余端点）仍留后续账号管理切片。
- 测试数据：新增独立脚本 `server/scripts/seed_demo_tasks.py`（在 `seed_demo_events.py` 之后运行），幂等生成 4 条演示任务样例（待接收/处理中/待复查/已完成各 1 条，覆盖不同区域、优先级与处理人，附对应事件、进度流水、反馈与复查记录）与 1 条 `pending_dispatch` 事件样例（`AL-{当日}-9007`，供人工指派演示）；不改已有 6 条待复核事件，不生成 `cancelled` 样例（见下方说明）。

**前端 `web/`**

- `/tasks` 由占位视图替换为真实任务中心 `TasksView.vue`：状态筛选（全部 + 五态）、分页表格（任务编号、标题、事件编号、优先级、承接账号、处理人、截止时间、状态、操作），逾期任务截止时间标红并显示"已超时"标签；空态"暂无任务"、错误提示、点击行/查看进入 `/tasks/:id`；侧栏菜单计数不变。
- 新增隐藏路由 `/tasks/:id`（需 `task:view`，不进侧栏，`/tasks/*` 时侧栏高亮"任务中心"）与 `TaskDetailView.vue`：任务基本信息、事件摘要与跳转事件详情、内容、进度流水、处置反馈；404 显示"资源不存在"，岗位账号跨区域提示无权限并回 `/tasks`。
- 任务详情操作区按状态与权限展示：`pending_accept` 且是承接账号本人且有 `task:handle` → "接单"（岗位账号先弹 `StaffSelectDialog` 选值守人，个人账号直接提交）；`processing` 且是承接账号本人且有 `task:handle` → "追加进度"（必填校验）与"提交反馈"（现场情况说明必填、处置结果选填；岗位账号先弹窗选人）；`pending_recheck` 且有 `task:recheck` → "复查通过"/"退回"（退回必须填写意见）；其他情况显示状态提示，不显示无权操作的按钮。40901 提示后端 `message` 并刷新详情。
- 事件详情页人工指派入口：`EventDetailView.vue` 在事件状态为 `pending_dispatch` 且当前账号有 `task:dispatch` 时显示"人工指派"面板：通过 `GET /api/v1/users?status=1&size=100` 加载账号并筛选具备 `task:handle` 权限者作为候选，下拉展示 `realName（username · 账号类型/区域）`，未选择时"指派"按钮禁用；确认后调 `POST /api/v1/tasks`（`{eventId, assigneeId}`），成功提示"已指派：任务 {taskNo} · 承接 {assigneeName}"并刷新详情与时间线；无 `task:dispatch` 或无候选账号时给出提示。
- 新增 `api/tasks.js`、`api/users.js`；`utils/dict.js` 补任务状态、优先级、进度动作、任务类型字典；`router/index.js` 与 `MainLayout.vue` 接线路由与高亮；`api/events.js` 不改。

**不在本切片**

- 任务取消（K2/K7）：docs/04 §6 未定义取消端点，docs/05 §1.2/§1.3 也没有为 `cancelled` 定义事件状态映射与副作用，本切片不做取消动作、不生成 `cancelled` 样例；`cancelled` 仅作为状态枚举支持列表筛选与标签展示（记为待 docs 对齐的缺口）。
- WebSocket 推送（docs/04 §9 的 `task.assigned`/`task.updated`/`task.timeout`/`task.unassigned`）：本切片页面靠请求刷新状态，实时推送留后续通知切片统一实现。
- 反馈附件上传：没有上传端点，`mediaPaths` 只在接口层接收与回显，前端不提供上传控件。
- 账号管理完整 CRUD、区域/摄像头/规则管理、统计与日志、检测服务、`/infer/events`。

## Capabilities

### New Capabilities

- `task-dispatch`: 任务列表/详情查询、人工指派、接单、追加进度、提交反馈、复查的后端可验证行为（含权限/选人/并发/状态联动）以及承接账号候选列表查询。
- `web-tasks`: 前端任务中心列表页、任务详情页、接单/进度/反馈/复查操作与事件详情页人工指派入口的可验证行为。

### Modified Capabilities

（无。`event-review` 的复核与自动派发行为不变；`web-events` 的事件列表/详情/复核区与选人弹窗行为不变，人工指派面板是 `pending_dispatch` 状态下的新增入口，作为新增行为归入 `web-tasks`；`web-shell` 的菜单/守卫与侧栏计数不变。）

## Impact

- 代码：`server/app/services/tasks.py`（新增，任务查询与转移规则）、`app/routers/tasks.py`（新增）、`app/schemas/tasks.py`（新增）、`app/services/users.py` 与 `app/routers/users.py`（新增，只读列表）、`app/services/events.py`（抽出/复用任务默认值与选人、时间辅助函数，复核行为不变）、`app/main.py`（挂新路由）、`scripts/seed_demo_tasks.py`（新增）；`web/src/api/{tasks,users}.js`（新增）、`web/src/views/{TasksView,TaskDetailView}.vue`（新增）、`web/src/views/EventDetailView.vue`（人工指派面板）、`web/src/router/index.js`、`web/src/layouts/MainLayout.vue`、`web/src/utils/dict.js`。
- 接口：新增 docs/04 §6 的 7 个任务端点、docs/04 §3 的只读 `GET /users`；请求/响应字段在 docs/04 §3/§6 无完整示例，由 design 定义，apply 收尾回填。
- 数据库：**不改表结构**，`schema.sql`、docs/03、docs/05 无需同步；写入 `disposal_task`、`task_progress`、`disposal_feedback`、`event_review`、`system_log`、`event` 状态列，读 `camera`、`area`、`staff`、`user`、`role`、`user_role`。
- 文档：docs/04 §3（`/users` 列表示例）与 §6（任务接口请求/响应示例、错误码说明）收尾回填；docs/05 §2 状态机实现遵循、不改；docs/01/06 无需改。
- 用例规约：覆盖 `docs/course/用例规约表.md` 的 UC-06（人工指派例外分支）、UC-11（任务执行与反馈）、UC-12（复查归档）；与 UC-03/04/08 无冲突。
- **待 review 确认的假设**：
  1. 接单/追加进度/提交反馈只允许任务承接账号本人（`task.assignee_id == 当前账号 id`），其他人即使有 `task:handle` 也返回 40301；复查不做此限制（管理员权限点控制）。
  2. 追加进度不要求 `staffId`，`task_progress.staff_id` 记任务在接单时确定的 `handler_staff_id`；接单、提交反馈、复查的岗位账号 `staffId` 必须为本区域在岗人员，个人账号忽略请求体取 `user.staff_id`。
  3. `POST /tasks` 人工指派的候选账号限定为启用、未删除且具备 `task:handle` 权限的账号（避免派给无法接单的账号）；请求体允许可选的 `staffId` 以沿用岗位账号双维度规则（当前仅 admin 有 `task:dispatch`）。
  4. 任务状态与事件状态严格联动：任一侧条件更新失败即整体回滚并返回 40901；`return` 后任务/事件都回到 `processing`，`submitted_at` 保留上一次提交时间记录不清理。
  5. 人工指派任务的标题在摄像头未归属区域时退化为 `{摄像头名} {事件类型}核查`，其余沿用 docs/05 §1.8 规则；`seed_demo_tasks.py` 生成的演示任务与事件不改变 6 条待复核种子事件的 `pending` 状态（`pending_dispatch` 样例单独一条）。

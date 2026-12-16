# Design — 任务取消（K2/K7）

## 1. 取消权限与「派发人」口径

`docs/05` §2.2 把 K2/K7 的执行角色写作「派发人」。任务表虽有 `assigner_id`，但自动派发时该字段是复核操作人（岗位账号，只有 `task:handle`/`event:review`，没有 `task:dispatch`）；若严格按 `assigner_id` 匹配，管理员无法撤销自动派发的任务，岗位账号又无取消权限，取消将无法落地。参照 K5/K6 把「派发人」落实为 `task:recheck` 权限的做法，本切片把 K2/K7 的口径定为：**执行者 = 具备 `task:dispatch` 权限的启用账号**（当前即 `admin` 角色），不要求 `user.id == task.assigner_id`。`docs/05` §2.2 会补一句说明，避免后来者误解。

## 2. 取消后事件去向

事件状态机没有「已取消」状态。取消的语义是撤销这次任务，但事件仍需处置，因此取消后事件由 `pending_accept`/`processing` 退回 `pending_dispatch`（新增事件转移 T9），回到管理员人工指派队列：`POST /tasks` 可再次为该事件创建任务。

- `UNFINISHED_TASK_STATUSES = ('pending_accept','processing','pending_recheck')` 不含 `cancelled`，重新指派不会被「已有未完成任务」拦截。
- 取消不删除任何历史记录：原任务保留、`cancelled` 为任务终态，`task_progress` 与 `system_log` 留痕。
- 取消不写 `event_review`：复核只记录「有效/无效/复查」，取消是任务动作，原因落在 `task_progress.content` 与日志 `detail.reason`。

## 3. 事务与并发

沿用既有条件更新写法：

```sql
UPDATE disposal_task SET status='cancelled' WHERE id=? AND status IN ('pending_accept','processing');
UPDATE event SET status='pending_dispatch' WHERE id=? AND status=:原任务状态;
```

先读任务与事件校验状态与区域范围（`_load_task_scope`），再执行两条条件更新；任务 0 行调用 `_task_state_error`（40901 带 `task.status`），事件 0 行调用 `_event_mismatch_error`（40901 带 `task.status`/`event.status`）并 `rollback`。事件条件的状态取取消前的任务状态（`pending_accept`/`processing` 与事件一一对应）。随后插入 `task_progress`（`action='cancel'`、`from_status` 原状态、`to_status='cancelled'`、`content=reason`）与 `system_log`（`module='task'`、`action='task.cancel'`、`target_type='task'`、`target_id=str(task_id)`、`detail` 含 `fromStatus/toStatus/eventFromStatus/eventToStatus/reason/taskNo/eventId`）。不修改任何 `*_at` 时间戳，`finished_at` 留给 `done`。

操作人两个维度：`operator_id=user.id`；`staff_id=resolve_staff_id(db, user, payload.staff_id)`（个人账号取 `user.staff_id`，岗位账号若将来被授予 `task:dispatch` 则必填本区域在岗人员）。`CancelIn` 与 `RecheckIn` 同风格：`reason` 去空白后 1–200 字、`staff_id` 可选。

## 4. 响应、实时推送与超时扫描

成功响应 `{taskId, taskNo, status:"cancelled", eventId, eventStatus:"pending_dispatch", reason}`。commit 后只调用 `realtime.publish_event_updated(db, event)`：受众、`data` 形状完全复用既有 `event.updated`，不新增 `task.cancelled` 消息类型；前端 `realtime` store 收到 `event.updated` 已经同时递增 `eventsRevision` 与 `tasksRevision`，任务列表/详情与事件详情会自动刷新。`scan_timeouts_once` 只扫描 `pending_accept`/`processing`，`cancelled` 天然不再过期。`event.status` 在提交后需要为最新值：参考既有 `accept_task`/`recheck_task` 写法，提交后若 ORM 对象仍缓存旧状态，推送前 `db.refresh(event)` 兜底（实现时验证）。

## 5. 前端交互

- `api/tasks.js`：`cancelTask(id, payload)` → `POST /tasks/{id}/cancel`。
- `TaskDetailView.vue`：`canCancel = task.status ∈ {pending_accept, processing} && auth.hasPermission('task:dispatch')`。操作区放在既有动作面板之后（`v-if="canCancel"`），标题「取消任务」、说明「取消后任务标记为已取消，事件回到待派发，可由管理员重新指派」、按钮「取消任务」。点击打开 `el-dialog`（宽 460px），textarea `maxlength=200` `show-word-limit` placeholder「取消原因（必填，最多 200 字）」，footer「返回」「确认取消」。`confirmCancel`：原因 trim 为空则 `ElMessage.warning('请填写取消原因')` 不发请求；否则 `submitting=true` 调接口，成功提示「任务已取消，事件已回到待派发」、关闭弹窗、清空原因、`loadTask()`；异常走 `handleActionError`（409 → warning + 刷新 + 关闭弹窗；其他 → error 保留弹窗便于重试）。
- 页面已存在 `cancelled` 提示文案「任务已取消」与状态标签；`PROGRESS_ACTION_LABELS` 补 `cancel: '取消任务'`，`LOG_ACTION_LABELS` 补 `'task.cancel': '取消任务'`（后端 `services/tasks.py`、`services/logs.py` 同步，保证接口 `actionLabel` 与 `/logs` 一致）。

## 6. 文档与验收

- `docs/04` §6 增端点表行、请求/响应与错误、副作用说明；§9 的 `event.updated` 触发补「取消任务」。`docs/05` §1.2 增 T9、§1.3 增取消行、§1.5 说明 `cancelled` 不算未完成、§2.2 补取消口径。`docs/03` §4.2 与 `docs/schema.sql` 的 `action` 注释补 `cancel`（无 DDL）。`docs/07-进度.md` 补模块行/当前阶段/下一步/最近变更。
- 验收：后端临时脚本覆盖 K2/K7、409/400/401/403/404、一致性回滚、重新指派、日志与 `event.updated`、超时扫描排除；无头 Edge 覆盖按钮可见性（admin/post-lab/viewer、4 种状态）、空原因/返回 0 请求、取消成功刷新、409/500；回归 `npm run build`、既有任务/事件验收脚本；清理临时数据后恢复基线 13 事件 / 5 任务 / 3 反馈。

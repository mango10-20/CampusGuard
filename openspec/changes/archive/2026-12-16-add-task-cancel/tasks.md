# Tasks

## 1. 后端取消端点与状态联动

- [x] 1.1 `server/app/schemas/tasks.py` 新增 `CancelIn`（`reason` 去空白 1–200 字、`staff_id` 可选）；`server/app/services/tasks.py` 的 `PROGRESS_ACTION_LABELS` 补 `"cancel": "取消任务"`，新增 `cancel_task(db, user, task_id, payload, ip)`：`_load_task_scope`→`resolve_staff_id`，任务须 `pending_accept`/`processing` 否则 40901（「该任务状态已变更」+ `data.status`）；条件更新任务 `cancelled`（0 行 `_task_state_error`）、条件更新事件为 `pending_dispatch`（0 行 `_event_mismatch_error` 回滚）；插 `task_progress(action='cancel', from_status=原状态, to_status='cancelled', operator_id, staff_id, content=reason)` 与 `system_log(module='task', action='task.cancel', target_type='task', target_id=str(task_id), detail={fromStatus,toStatus,eventFromStatus,eventToStatus,reason,taskNo,eventId}, ip, success=1)`；不改任何时间戳、不写 review/feedback；commit 后 `realtime_service.publish_event_updated(db, event)` 并返回 `{taskId,taskNo,status:'cancelled',eventId,eventStatus:'pending_dispatch',reason}`；`server/app/routers/tasks.py` 增 `POST /tasks/{task_id}/cancel`（权限 `task:dispatch`）；`server/app/services/logs.py` 的 `ACTION_LABELS` 补 `"task.cancel": "取消任务"`。
  - 验证：重启 8000 后跑临时 Python 脚本：admin 取消 `pending_accept` 任务 200 且响应字段/DB 状态/事件 `pending_dispatch`/`task_progress` 内容/`system_log` detail 正确、时间戳不变；取消 `processing` 任务成功；`pending_recheck`/`done`/`cancelled` 取消 409 `40901` 带 `data.status` 且无新增进度日志；空/空白/201 字原因 400 `40001`；无 token 401 `40101`；`post-lab`、`viewer`、`post-teach` 403 `40301`；不存在任务 404 `40401`；临时制造任务与事件状态不一致取消返回 409 `40901`「事件状态与任务不一致，请刷新重试」并回滚；取消后 `GET /tasks?status=cancelled` 与详情 progress `action=cancel`/`actionLabel=取消任务`/`overdue=false` 正确；取消后 `POST /tasks` 重新指派成功生成新任务；`/logs?module=task` 动作中文「取消任务」；WebSocket 客户端验证 `admin`/`post-lab` 收到 `event.updated`（`status=pending_dispatch`/`statusLabel=待派发`），`post-dorm` 不收；过期任务取消后不推 `task.timeout`；清理临时事件/任务/进度/日志。
- [x] 1.2 文档回填：`docs/04-接口契约.md` §6 端点表补 `/tasks/{id}/cancel`、取消请求/响应/错误与副作用说明、任务动作错误约定补 cancel，§9 的 `event.updated` 触发补「取消任务」；`docs/05-状态机与业务规则.md` §1.2 增 T9（事件 `pending_accept`/`processing` 取消任务→`pending_dispatch`）、§1.3 增取消副作用行、§1.5 说明 `cancelled` 不算未完成、§2.2 补取消口径（`task:dispatch` 派发人口径、原因必填、事件退回待派发、待复查/已完成不可取消、`finished_at` 不变）；`docs/03-数据库设计.md` §4.2 与 `docs/schema.sql` 的 `task_progress.action` 注释补 `cancel`（无 DDL）。
  - 验证：`grep` 核对 docs/04 §6/§9、docs/05 各处与 schema 注释；确认无表结构语句变更、无新增依赖。

## 2. 前端取消入口与弹窗

- [x] 2.1 前端实现：`web/src/api/tasks.js` 新增 `cancelTask(id, payload)`；`web/src/utils/dict.js` 的 `PROGRESS_ACTION_LABELS` 补 `cancel: '取消任务'`、`LOG_ACTION_LABELS` 补 `'task.cancel': '取消任务'`；`web/src/views/TaskDetailView.vue` 增 `canCancel` 计算属性（`pending_accept`/`processing` 且 `task:dispatch`）、取消操作区（标题「取消任务」、说明与按钮）、`el-dialog` 原因弹窗（textarea maxlength 200、按钮「返回」「确认取消」）、`clickCancel`/`confirmCancel`：空原因提示「请填写取消原因」不发请求；确认调用 `cancelTask`，成功提示「任务已取消，事件已回到待派发」、关闭弹窗、清空原因、刷新详情；409 走 `handleActionError` 并关弹窗；其他失败提示并保留弹窗。
  - 验证：`cd web && npm run build` exit 0；检查无 `task:dispatch` 账号、非 `pending_accept`/`processing` 状态不渲染取消操作区与弹窗。
- [x] 2.2 无头 Edge 验收（`Temp/cg-pw/check_task_cancel.cjs`，不入库）：准备临时 `pending_accept` 任务 A、`processing` 任务 B、`pending_recheck` 任务 C（挂临时事件，供 `admin`/`post-lab`/`viewer` 使用）；`admin` 打开 A/B 详情可见「取消任务」按钮，打开 C 不可见；`post-lab` 打开 A 不可见，`viewer` 打开 A 不可见；`admin` 打开 A 点「取消任务」→ 弹窗出现，空原因点「确认取消」提示「请填写取消原因」且 0 请求，填写原因后点「返回」弹窗关闭且 0 请求；重新打开填原因点「确认取消」→ 捕获 `POST /tasks/{A}/cancel` 请求体为 `{reason}`，成功提示后状态标签「已取消」、提示「任务已取消」、进度流水出现「取消任务」与原因、按钮消失、关联事件显示「待派发」；mock 409 返回后提示并刷新详情、mock 500 显示错误提示且 `pageerror=0`；返回任务中心筛选「已取消」出现任务 A；清理临时任务/事件/进度/日志。
  - 验证：脚本输出 PASS/TOTAL 全部通过；`npm run build` exit 0。

## 3. 回归、清理与归档

- [x] 3.1 回归与清理：跑后端场景脚本（1.1 全部断言）与无头 Edge `check_task_cancel.cjs`；按当前基线跑既有 `check_tasks.cjs`（或任务相关旧脚本）与 `check_events.cjs`、`npm run build`；清理临时事件/任务/进度/日志，确认基线 13 事件（archived 2/false_alarm 1/pending 6/pending_dispatch 1/pending_accept 1/processing 1/pending_recheck 1）/5 任务/3 反馈/13 SVG/2 条快照 media/8 账号/8 人员/6 区/6 摄像头/13 规则，8000 `/docs` 与 5173 均 200。
  - 验证：贴出各脚本 PASS/TOTAL；SQL 计数与基线一致；`git status` 无临时文件；`docs/07-进度.md` 更新（模块行=完成待归档、当前阶段、下一步、最近变更、任务计数）。
- [ ] 3.2 用户 review 后归档：勾选本文件全部任务，`/openspec-archive-change add-task-cancel` 同步 delta 生成 `openspec/specs/task-cancel/spec.md` 与 `openspec/specs/web-task-cancel/spec.md`，`openspec validate --specs --strict` 通过，变更移入 `openspec/changes/archive/YYYY-MM-DD-add-task-cancel/`，更新 `docs/07-进度.md` 主 spec/归档计数与下一步。
  - 验证：`openspec list --specs` 含两份新 spec、`validate --specs --strict` 全过、活跃变更为空、`docs/07` 更新。

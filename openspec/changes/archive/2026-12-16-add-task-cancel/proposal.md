# Proposal

## Why

`docs/05` 的任务状态机定义了 K2（`pending_accept` 取消）与 K7（`processing` 取消）两条转移，`disposal_task` 与前端字典也已有 `cancelled` 枚举与「已取消」标签，但 `docs/04` §6 没有取消端点、`docs/05` §1.2/§1.3 没有定义取消后事件去向与副作用，后端与前端也没有取消入口。派发后发现重复、误派或现场已自行处置时，当前只能让任务一直挂着，无法撤销。本切片把取消动作补齐：管理员可对未提交反馈的任务填原因取消，任务进入 `cancelled`，事件退回 `pending_dispatch` 等待重新指派。

## What Changes

- **后端取消端点**：新增 `POST /api/v1/tasks/{id}/cancel`（权限点 `task:dispatch`），请求体 `{reason, staffId?}`；`reason` 去首尾空白后 1–200 字，缺失/空白/超长返回 `40001`；任务不存在 `40401`；未登录 `40101`；无权限 `40301`。
- **取消状态转移（K2/K7）**：仅 `pending_accept` 与 `processing` 可取消，条件更新任务为 `cancelled`、事件同步退回 `pending_dispatch`（新增事件转移 T9）；写 `task_progress(action='cancel', content=reason)` 与 `system_log(module='task', action='task.cancel')`，不改已有时间戳、不写 `event_review`、不创建新任务；`pending_recheck`/`done`/`cancelled` 返回 `40901` 带当前状态；任务与事件不一致整体回滚 `40901`。
- **取消后的查询、重新指派与推送**：成功响应 `{taskId,taskNo,status,eventId,eventStatus,reason}`；提交后向事件可见账号推送既有 `event.updated`（`status=pending_dispatch`、`statusLabel=待派发`），不新增消息类型；`GET /tasks?status=cancelled` 可查；任务详情 `progress` 出现 `cancel`/「取消任务」与原因；取消后事件可经 `POST /tasks` 重新指派，已取消任务不计入未完成任务；`/logs?module=task` 动作中文名「取消任务」。
- **前端任务详情**：`TaskDetailView.vue` 在 `pending_accept`/`processing` 且具备 `task:dispatch` 时显示「取消任务」操作区；点击弹出取消原因弹窗（原因必填 ≤200 字，「返回」与「确认取消」）；空原因提示「请填写取消原因」不发请求；确认后调用 `POST /tasks/{id}/cancel`，成功提示、关闭弹窗并刷新详情（状态「已取消」、提示「任务已取消」、进度流水显示取消原因、入口消失、关联事件显示「待派发」）；`40901` 提示并刷新；`web/src/api/tasks.js` 新增 `cancelTask`；`dict.js` 补 `cancel` 进度动作与 `task.cancel` 日志动作中文。
- **文档**：回填 `docs/04` §6（端点契约、请求/响应、错误约定）与 §9（`event.updated` 触发含取消）；`docs/05` §1.2 新增 T9、§1.3 副作用行、§1.5/§2.2 取消口径；`docs/03` §4.2 与 `docs/schema.sql` 的 `task_progress.action` 注释补 `cancel`（不改表结构）；`docs/07-进度.md` 更新。

## Capabilities

### New Capabilities

- `task-cancel`: 后端任务取消端点、K2/K7 状态转移与事件退回 `pending_dispatch`、取消后重新指派、日志与 `event.updated` 推送。
- `web-task-cancel`: 前端任务详情取消入口的展示条件、取消原因弹窗与校验、提交成功/冲突/失败反馈与页面刷新。

### Modified Capabilities

- 无：既有复核、派发、接单、反馈、复查、历史查询接口的输入输出与权限不变；取消仅新增端点并沿用既有 `event.updated` 消息和 `task_progress`/`system_log` 表。

## Affected Docs & Spec Alignment

- `docs/04-接口契约.md` §6 新增取消端点与错误约定，§9 的 `event.updated` 触发补「取消任务」；`docs/05-状态机与业务规则.md` 事件转移表补 T9、副作用表补取消行，任务状态机补取消口径；`docs/03-数据库设计.md` §4.2 与 `docs/schema.sql` 的 `task_progress.action` 注释补 `cancel`；`docs/07-进度.md` 模块与进度。
- 与《用例规约表》无冲突：取消是管理员对未提交反馈任务的撤销动作，不改变 UC-06 自动派发与 UC-11 反馈主路径；无须修改用例规约。
- 无表结构变更（不加列、不改索引）、不新增依赖、不改检测服务与 `vision/config.yaml`。

## Impact

- **后端**：`server/app/schemas/tasks.py` 新增 `CancelIn`；`server/app/services/tasks.py` 增 `cancel` 进度动作标签与 `cancel_task`（条件更新任务/事件、写进度与日志、提交后推送）；`server/app/services/logs.py` 增 `task.cancel` 中文；`server/app/routers/tasks.py` 增 `POST /tasks/{id}/cancel`；无模型/迁移改动。
- **前端**：`web/src/api/tasks.js` 增 `cancelTask`；`web/src/views/TaskDetailView.vue` 增取消操作区、弹窗与提交逻辑；`web/src/utils/dict.js` 补 `cancel` 与 `task.cancel` 中文。
- **验收与清理**：临时 HTTP/WebSocket 脚本验证取消、409、重新指派与 `event.updated`；无头 Edge 脚本验证按钮可见性、弹窗校验、提交刷新与 409；测试临时事件/任务/进度/日志清理后恢复基线 13 事件/5 任务/3 反馈。

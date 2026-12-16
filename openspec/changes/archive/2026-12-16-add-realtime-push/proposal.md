# Proposal

## Why

`docs/04` §9 已约定 `ws://localhost:8000/ws?token=<jwt>` 与 `event.new`、`event.updated`、`task.assigned`、`task.unassigned`、`task.timeout` 五类消息，`docs/05` 各业务动作也标注了推送目标，但当前后端没有 `/ws` 端点与连接管理，前端也没有 WebSocket 客户端：复核派发、接单、反馈、复查、超时、新事件入库后，另一端浏览器只能手动刷新才能看到变化。本切片把“业务动作 → 定向推送 → 前端实时提醒/角标/列表刷新”接通，补齐这一演示闭环。

## What Changes

- **后端 WebSocket 端点与连接管理**：
  - `WS /ws?token=<jwt>`：校验 JWT 且账号存在、未删除、启用；无效/过期/停用/删除/缺 token 以关闭码 `4401` 结束连接，不注册；连接后服务端只推消息，收到文本 `ping` 回复 `pong`，其他客户端消息忽略；断开自动清理连接。
  - 推送信封 `{ "type", "data", "ts" }`（`ts` 为本地时间 ISO 8601，如 `+08:00`）。
- **推送触发与目标范围**：
  - `event.new`：内部 `/infer/events` 的 `open` 新建事件成功（重复 `open`/`update`/`close` 不重推）→ 推给拥有 `event:view` 且按区域可见的启用账号（岗位账号仅本区域，个人账号全部）。
  - `event.updated`：事件状态变化（复核有效/无效、人工指派、接单、提交反馈、复查通过/退回）→ 推给同上事件可见账号。
  - `task.assigned`：复核有效自动派发成功、人工指派、复查退回 → 仅推给任务承接账号本人。
  - `task.unassigned`：复核有效但自动派发失败（`no_area`/`area_disabled`/`no_post_account`）→ 仅推给拥有 `task:dispatch` 权限的启用账号。
  - `task.timeout`：后台每 `WS_TIMEOUT_SCAN_SEC`（默认 5 秒）扫描 `pending_accept`/`processing` 且 `deadline < now` 的任务；同一任务同一 `deadline` 在进程内只推一次，推给任务承接账号与 `task:dispatch` 账号；不改任务/事件状态、不写日志。
  - 推送在业务事务提交后发送，发送失败只记日志、不影响 HTTP 结果；离线客户端不缓存补发（断线后由前端补取）；`camera.status` 因无心跳来源本切片不发射（协议保留）。
- **前端实时提醒**：
  - 新增 Pinia `realtime` store：登录进入主布局后建立唯一 WebSocket 连接（同源 `/ws`，开发期走 Vite 代理）；30 秒发 `ping`、60 秒无 `pong` 重连，异常断开 3 秒后重连，收到 `4401` 停止重连；退出登录关闭连接与定时器；连接/重连成功后若具备 `event:view` 主动请求 `GET /events?status=pending&page=1&size=1` 更新待处理数量。
  - 收到 `event.new`：待处理数量 +1、提示音（Web Audio 尽力播放，失败忽略）、弹通知（点击进 `/events/:id`）；事件列表/详情自动刷新出新事件。
  - 收到 `event.updated`：事件列表/详情自动刷新为新状态，并刷新待处理数量。
  - 收到 `task.assigned`：任务中心角标 +1、弹通知（点击进 `/tasks/:id`）；任务列表/详情自动刷新；进入 `/tasks` 清空任务角标。
  - 收到 `task.unassigned`：弹「有事件待指派」通知（含事件编号，点击进 `/events/:id`）；收到 `task.timeout`：弹通知并刷新任务列表/详情，对应行显示超时标红。
  - 侧栏「事件列表」「任务中心」以不改变菜单文案/数量的角标样式显示数值；畸形 JSON、未知 `type`、WS 不可用均不产生页面错误，普通 REST 操作不受影响。
- **文档**：回填 `docs/04` §9（各消息 `data` 字段、推送受众、关闭码 4401、`ping/pong`、超时扫描间隔、`camera.status` 不发）；`docs/07-进度.md` 更新模块、下一步、最近变更；`server/.env.example` 增 `WS_TIMEOUT_SCAN_SEC`。不改表结构，不改 `schema.sql`/`docs/03`。

## Capabilities

### New Capabilities

- `realtime-push`: 后端 WebSocket 连接鉴权/心跳/清理、五类业务消息的触发条件与受众过滤、超时扫描一次性推送及推送容错。
- `web-realtime`: 前端实时连接生命周期与重连补取、实时通知/声音/侧栏角标、事件与任务页面自动刷新、异常消息容错。

### Modified Capabilities

- 无：`event-review`、`task-dispatch`、`detection-ingest`、`web-events`、`web-tasks` 等既有接口的输入/输出/权限契约不变，推送是事务提交后的附加通知；不改业务状态机。

## Affected Docs & Spec Alignment

- `docs/04-接口契约.md` §9：补充消息 `data` 字段、受众规则、关闭码 `4401`、`ping/pong` 语义、`task.timeout` 扫描与 `camera.status` 暂不发射；`docs/07-进度.md` 模块与进度；`server/.env.example` 超时扫描配置。
- 与小组《用例规约表》UC-03/UC-06/UC-11 的“告警提醒、反馈提醒”一致，不新增业务动作、无冲突；各操作仍以人工复核与页面接口为准。
- 无需同步 `docs/schema.sql`、`docs/03`（无表结构变更）；不新增依赖（后端复用已安装的 `websockets`/Starlette WebSocket，前端用浏览器原生 WebSocket）。

## Impact

- **后端**：新增 `server/app/routers/ws.py`（`/ws`）、`server/app/services/realtime.py`（连接管理、线程安全发布队列、受众解析、超时扫描）；`server/app/main.py` 注册 `/ws` 与 lifespan 启停；`server/app/core/config.py` 增 `ws_timeout_scan_sec`；`services/infer.py`、`services/events.py`、`services/tasks.py` 提交后调用推送助手；`server/.env.example` 增变量。
- **前端**：新增 `web/src/store/realtime.js`（连接/心跳/重连/消息分发/角标状态/提示与声音）；`MainLayout.vue` 启停连接与菜单角标；`EventsView.vue`、`EventDetailView.vue`、`TasksView.vue`、`TaskDetailView.vue` 响应 revision 自动刷新；不改菜单数量/路由/既有接口调用。
- **文档与验收**：`docs/04` §9、`docs/07`；临时验收脚本放 `C:/Users/26389/AppData/Local/Temp/`（Python WebSocket 客户端测试 + 无头 Edge `check_realtime_ui.cjs`），测试临时事件/任务/账号与日志清理后恢复基线。

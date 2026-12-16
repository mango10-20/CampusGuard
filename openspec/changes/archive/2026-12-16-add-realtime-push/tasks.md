# Tasks

## 1. 后端 WebSocket 底座与业务推送

- [x] 1.1 连接管理、鉴权与心跳：新增 `server/app/services/realtime.py`（`RealtimeHub` 连接表 `dict[user_id,set[WebSocket]]`、每连接 `asyncio.Lock`、线程安全 `asyncio.Queue` + 后台 worker、`register/unregister/send_text/send_envelope/publish/start/stop`、`authenticate_ws_token(token)` 校验 JWT+账号启用未删除、`scan_timeouts_once` 超时扫描、`publish_*` 受众解析 helper）；新增 `server/app/routers/ws.py` 提供 `WS /ws?token=<jwt>`（accept 后无效 token 关闭码 `4401`，`ping`→`pong`，其他消息忽略，断开清理）；`core/config.py` 增 `ws_timeout_scan_sec`（`WS_TIMEOUT_SCAN_SEC` 默认 5，≤0 回退 5）；`main.py` 用 `lifespan` 启停 hub 并注册 `/ws` 路由；`server/.env.example` 增 `WS_TIMEOUT_SCAN_SEC=5`。
  - 验证：重启 8000；临时 Python `websockets` 脚本：有效 admin token 连接成功并 `ping` 收 `pong`；无 token/坏 token/过期 token/停用或删除账号 token 连接被关闭且 `close_code=4401`；发送 `hello`/任意 JSON 业务指令忽略且连接保持、后续 `ping` 仍 `pong`；两个不同用户连接分别注册；断开后再 `publish` 不抛错且连接表清理；`authenticate_ws_token` 对无效输入返回 None。
- [x] 1.2 事件推送挂钩：`services/infer.py::ingest_event` 在 `state=open` 且新建事件（`created=true`）commit 后调用 `publish_event_new`（重复 open/update/close 不推）；`services/events.py::review_event` 在 commit 后按结果调用 `publish_event_updated`（所有状态变化）并在有效时按派发结果追加 `publish_task_assigned`（成功）或 `publish_task_unassigned`（失败带 `reason`）；各 publish 异常不得影响 HTTP 返回。
  - 验证：用临时 WebSocket 客户端（admin / post-lab / post-dorm / viewer 等 token 各连一条）+ 临时事件/任务：内部 `POST /infer/events` open 新建 CAM-02 事件 → admin、viewer、post-lab 收到 `event.new`（字段齐全、`ts` 带 +08:00），post-dorm 不收到；同 key 重复 open 及 update/close 无新增 `event.new`；CAM-01 新事件只 admin/viewer/post-teach 收到、post-lab 不收；admin 复核无效 → 可见账号收到 `event.updated`（`status=false_alarm`、`statusLabel=误报归档`）；复核有效派 `post-lab` → 仅 post-lab 收到 `task.assigned`（`assigneeId` 正确、`status=pending_accept`），admin/post-dorm/viewer 不收到 `task.assigned` 但收到 `event.updated`；关闭/停用区域岗位账号或临时无区域摄像头后复核有效 → admin 收到 `task.unassigned`（reason 对应），post-lab/viewer 不收。
- [x] 1.3 任务流转与超时推送：`services/tasks.py::assign_task`（成功→`event.updated` + `task.assigned`）、`accept_task`（→`event.updated` processing）、`submit_feedback`（→`event.updated` pending_recheck）、`recheck_task`（pass→`event.updated` archived；return→`event.updated` processing + `task.assigned` 给承接账号）在 commit 后推送；`main.py` lifespan 启动超时扫描任务（每 `WS_TIMEOUT_SCAN_SEC` 调 `asyncio.to_thread(scan_timeouts_once)`），同任务同 deadline 只推一次且不改任务/事件状态、不写 `system_log`；断开的死连接在发送失败时清理且不影响 HTTP。
  - 验证：临时处理中任务 deadline 设为过去时间，post-lab 与 admin 在线，等待 ≥2 个扫描周期：两者各仅收到 1 条 `task.timeout`（字段齐全），任务与事件 `status` 不变、`system_log` 数量不变；deadline 未来及 `pending_recheck/done/cancelled` 任务不推；用临时待派发事件 + 临时任务验证人工指派→承接账号收 `task.assigned`、接单→`event.updated`、提交反馈→`event.updated`、复查退回→`task.assigned`（processing）、复查通过→`event.updated`（archived）；强制关闭一个客户端连接后调用复核 HTTP 仍 200 且其他在线连接收到消息；测试后清理临时事件/任务/进度/反馈/复核/日志。

## 2. 前端实时客户端与界面

- [x] 2.1 `web/src/store/realtime.js`：实现 `connect/disconnect`、单连接守卫、`ws(s)://<location.host>/ws?token=`（开发走 Vite `/ws` 代理）、30s `ping`/60s 无 `pong` 关闭重连、非 4401 异常 3s 重连、4401 停止重连、退出断开清理；`onopen` 调用 `listEvents({status:'pending',page:1,size:1})` 更新 `pendingEventCount`；处理 `event.new/event.updated/task.assigned/task.unassigned/task.timeout` 分发（revision、角标、Element Plus 通知与点击路由跳转、WebAudio 提示音 try/catch）；`clearTaskUnread`；异常 JSON/未知 type/缺 data 忽略。
  - 验证：`cd web && npm run build` exit 0；代码审阅消息类型与 store 状态；单测式检查（可在无头脚本中用页面 evaluate 验证 store/连接数）。
- [x] 2.2 布局与页面联动：`MainLayout.vue` 登录后 `connect`、卸载 `disconnect`、按路由进入 `/tasks` 清零任务未读；侧栏「事件列表」「任务中心」菜单项加不改文本节点的 `.menu-badge[data-count]` CSS 角标（文本仍精确等于原菜单标题、侧栏计数 11/7/4 不变）；`EventsView.vue`/`EventDetailView.vue` watch `eventsRevision` 重新加载；`TasksView.vue` watch `tasksRevision` 重新加载、确保 `overdue` 行标红；`TaskDetailView.vue` watch 两个 revision 重新加载。
  - 验证：`npm run build` exit 0；无头 Edge 检查菜单文本数组仍为原 11/7/4 项标题（不含数字），`.menu-badge` 在无消息时不渲染，有消息时 `data-count` 正确且不改变菜单 `textContent`。
- [x] 2.3 无头 Edge 端到端验收（`Temp/cg-pw/check_realtime_ui.cjs`，不入库）：
  - 连接：admin/post-lab 登录后 `page.on('websocket')` 捕获 URL 路径 `/ws` 且带 token，每页仅 1 条；刷新/断开重连后再次触发 `GET /api/v1/events?status=pending&page=1&size=1`；退出登录后连接关闭且等待 4s 无新连接。
  - `event.new`：admin 停在 `/events`，用内部接口新建临时 CAM-02 事件 → 出现含编号/摄像头通知、待复核角标 +1（`data-count` 变化）、事件列表无需刷新出现新事件。
  - `event.updated`：admin 打开临时事件详情，通过接口复核无效 → 详情自动变为「误报归档」。
  - `task.assigned`：post-lab 停在 `/tasks`，admin 复核另一条临时事件有效派给 post-lab → post-lab 出现新任务通知、任务中心未读角标 +1、任务列表自动出现新任务；进入 `/tasks` 后角标清零；admin 页面不出现该 `task.assigned` 通知。
  - `task.unassigned`：临时区域停用/无岗位账号场景复核有效 → admin 出现含「有事件待指派」通知，post-lab 不出现。
  - `task.timeout`：创建 deadline 过去的临时处理中任务并等待扫描 → 承接账号与 admin 收到超时通知，任务列表该行显示逾期/标红，状态未变。
  - 异常：服务端不可达时普通 REST 页面仍可打开（或 mock WS 失败/发送非法 JSON、未知 type、缺 data 后页面无未捕获错误且后续合法消息仍处理）；菜单数量与文本不变。测试后清理临时事件/任务/账号/日志。
  - 验证：脚本输出 PASS/TOTAL 全部通过。

## 3. 文档、回归与归档

- [x] 3.1 契约与文档回填：`docs/04-接口契约.md` §9 补充五类消息 `data` 字段、受众规则、关闭码 4401、`ping/pong`、`task.timeout` 扫描与一次推送语义、`camera.status` 暂不发射、重连补取；`server/.env.example` 增 `WS_TIMEOUT_SCAN_SEC=5`；`docs/07-进度.md` 新增「实时推送（WebSocket）」模块行、当前阶段、下一步、最近变更（实现后填验证证据，基线 13 事件/5 任务/3 反馈/13 SVG/2 条快照 media 不变）；不改 `schema.sql`/`docs/03`/`docs/05`。
  - 验证：grep 核对 §9 新字段/受众/关闭码/扫描口径；`git diff --stat` 不含 schema.sql/docs/03；`docs/07` 行与实测一致。
- [x] 3.2 回归与清理：运行后端 WebSocket 场景脚本（连接/鉴权/心跳/事件/任务/超时/容错全部 PASS）、无头 Edge `check_realtime_ui.cjs` PASS、`npm run build` exit 0；清理测试临时事件/任务/反馈/进度/日志/账号与连接；确认基线 13 事件（pending 6 等）/5 任务/3 条反馈/13 SVG/2 条快照 media/8 账号/8 人员/6 区/6 摄像头/13 规则、`static/feedback` 为空、8000 `/docs` 与 5173 均 200。
  - 验证：贴出脚本 PASS/TOTAL 与 SQL 基线计数；`git status` 无 `.env`、`media/`、测试文件入库。
- [x] 3.3 用户 review 后归档：勾选本文件全部任务，`/openspec-archive-change add-realtime-push` 同步 delta 生成 `openspec/specs/realtime-push/spec.md` 与 `openspec/specs/web-realtime/spec.md`，`openspec validate --specs --strict` 通过，变更移入 `openspec/changes/archive/YYYY-MM-DD-add-realtime-push/`，更新 `docs/07-进度.md` 主 spec/归档计数与下一步。
  - 验证：`openspec list --specs` 含两份新 spec、`validate --specs --strict` 全过、活跃变更为空、`docs/07` 更新。

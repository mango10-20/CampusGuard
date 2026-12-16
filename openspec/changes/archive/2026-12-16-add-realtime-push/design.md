# Design

## Context

- 后端 FastAPI `server/app/main.py` 当前只有 `create_app()` 无 lifespan，未注册 WebSocket 路由；`requirements.txt` 已含 `websockets==17.4`（uvicorn WS 传输），Starlette 自带 WebSocket。
- JWT 校验逻辑在 `core/security.py::decode_token` 与 `core/deps.py::get_current_user`（校验账号存在、未逻辑删除、`status=1`）；`User`/`Role`/`UserRole` 可解析权限点；`services/events.py` 有 `EVENT_LABELS`/`STATUS_LABELS`，`services/tasks.py` 有 `TASK_STATUS_LABELS`。
- 业务写操作分布：`services/infer.py::ingest_event`（新事件创建）、`services/events.py::review_event`（复核）、`services/tasks.py::assign_task`/`accept_task`/`submit_feedback`/`recheck_task`；这些同步函数各自 `db.commit()`。
- 前端 `web/src/store/auth.js` 持有 token；`MainLayout.vue` 包裹登录后所有页面；`web/vite.config.js` 已配 `/ws` WebSocket 代理到 `ws://localhost:8000`；`web/src/api/request.js` 统一 `Authorization` 与错误处理；页面：`EventsView`/`EventDetailView`/`TasksView`/`TaskDetailView`。
- 契约见 `docs/04` §9（`ws://localhost:8000/ws?token=<jwt>`、消息信封与六种 type、`task.assigned` 只推被派人、`task.unassigned` 只推 `task:dispatch`、`task.timeout` 一次、重连主动 `GET /events?status=pending`）；`docs/05` 动作表列出各动作推送类型。

## Goals / Non-Goals

**Goals**
- 后端 `/ws?token=` 鉴权连接、ping/pong、断开清理；事务提交后推送 `event.new`、`event.updated`、`task.assigned`、`task.unassigned`、`task.timeout`，受众按权限+区域+承接账号精确过滤。
- 后台超时扫描每 5 秒（`WS_TIMEOUT_SCAN_SEC`）一次，同任务同 deadline 只推一次且不改状态不写日志。
- 前端 realtime store 管理连接/心跳/重连/补取，通知+声音+侧栏角标（不改菜单文本），事件/任务页面自动刷新。
- 同步 `docs/04` §9 字段与受众、`docs/07`、`server/.env.example`；无表结构、无新依赖。

**Non-Goals**
- 不做客户端→服务端业务指令（仅 `ping`→`pong`）；不做离线消息队列/持久化补偿（重连只按 `docs/02` 补取待复核数量）；不做多进程/多 worker 广播（单 uvicorn 进程内存注册表）；不接摄像头心跳，不发射 `camera.status`；不做浏览器系统推送通知（Notification API）、不做多标签页去重；不改造业务接口。

## Decisions

### D1 `/ws` 端点与连接管理（`services/realtime.py` + `routers/ws.py`）

- `routers/ws.py`：
  ```python
  @router.websocket("/ws")
  async def websocket_endpoint(websocket: WebSocket, token: str | None = Query(default=None)):
      user_id = realtime.authenticate_ws_token(token)  # 内部用 SessionLocal 查 User 并校验状态
      await websocket.accept()
      if user_id is None:
          await websocket.close(code=4401)
          return
      await realtime.hub.register(websocket, user_id)
      try:
          while True:
              text = await websocket.receive_text()
              if text == "ping":
                  await realtime.hub.send_text(websocket, "pong")
      except WebSocketDisconnect:
          pass
      except Exception:
          pass
      finally:
          await realtime.hub.unregister(websocket)
  ```
  `authenticate_ws_token(token)`：无 token/`decode_token` 异常/`sub` 非整数/DB 中用户 `None`、`deleted_at is not None`、`status != 1` → `None`；成功返回 `user_id`。`main.py` 用 `lifespan` 启动/停止 hub 并 `app.include_router(ws_router.router)`（无 `/api/v1` 前缀，路径 `/ws`）。
- `RealtimeHub`：`_connections: dict[int, set[WebSocket]]`、`_locks: dict[WebSocket, asyncio.Lock]`、`_loop`、`_queue: asyncio.Queue`、后台 worker 任务与超时扫描任务。
  - `register` 记录连接并建锁；`unregister` 移除并清理空集合；`send_text/send_envelope` 持锁调用 `websocket.send_text/send_json`，发送异常时捕获并 `unregister`（清理死连接），不向调用方抛出。
  - `publish(user_ids, payload)`（同步、线程安全）：若 `_loop/_queue` 未启动（如脚本/单元测试无 lifespan）直接返回；否则 `_loop.call_soon_threadsafe(_queue.put_nowait, (set(user_ids), {type,data,ts}))`，外层 `try/except` 记 warning 不抛。worker `await queue.get()` 后对每个 recipient 的连接逐个 `send_envelope`。
  - `ts` 用 `events.to_local_iso(datetime.now())`（`+08:00` ISO）。`stop()` 取消任务、关闭所有连接（`code=1001`）并清空注册表。

### D2 受众解析与消息数据（同步 helper 均包 `try/except` 不抛）

- `server/app/services/realtime.py`：
  - `_active_users(db)`：`User.status==1, User.deleted_at.is_(None)`；`_permissions(db, user_id)` 复用 `core/deps.get_user_permissions`。
  - `event_audience(db, camera_area_id)`：活跃用户中具备 `event:view` 且（`account_type != 'post'` 或 `area_id == camera_area_id`）。`task_dispatch_audience(db)`：活跃且具 `task:dispatch`。
  - 消息构造：
    - `publish_event_new(db, event, camera)`：
      `type="event.new"`，`data={eventId:event.id,eventNo:event.event_no,eventType:event.event_type,eventLevel:event.event_level,cameraName:camera.name,startTime:to_local_iso(event.start_time)}`。
    - `publish_event_updated(db, event, camera_area_id)`（事件对象须在 commit 后重新 `db.get(Event, id)` 或先快照字段）：
      `type="event.updated"`，`data={eventId,eventNo,status,statusLabel,eventType,eventLabel}`（`EVENT_LABELS`/`STATUS_LABELS` 中文）。
    - `publish_task_assigned(db, task, event)`：`type="task.assigned"`，`data={taskId,taskNo,eventId,eventNo,title,priority,deadline,status,statusLabel,assigneeId}`（`to_local_iso` 处理时间），`recipients=[task.assignee_id]`（过滤活跃用户）。
    - `publish_task_unassigned(db, event, camera, reason)`：`type="task.unassigned"`，`data={eventId,eventNo,eventType,eventLabel,cameraName,reason}`，recipients=`task_dispatch_audience(db)`。
    - `publish_task_timeout(db, task, event)`：`type="task.timeout"`，`data={taskId,taskNo,eventId,eventNo,title,status,statusLabel,deadline,assigneeId}`，recipients=`{task.assignee_id} | task_dispatch_audience(db)`。
  - 所有 publish helper 在业务 `db.commit()` 之后调用（查询受众用同一 session；commit 后对象可访问，必要时先传简单值/`db.refresh`）。推送失败只记日志，绝不影响 HTTP 返回值。

### D3 业务动作挂钩（在 commit 之后）

- `services/infer.py::ingest_event`：仅当 `state=="open"` 且实际新插入事件（`created=True`）时 `publish_event_new`；幂等返回既有事件、`update`、`close` 均不推。
- `services/events.py::review_event`：
  - 复核无效（`false_alarm`）：`publish_event_updated`；
  - 复核有效且成功创建任务（`pending_accept`）：`publish_event_updated` + `publish_task_assigned(db, task, event)`；
  - 复核有效但自动派发失败（`pending_dispatch`）：`publish_event_updated` + `publish_task_unassigned(db, event, camera, reason)`。
- `services/tasks.py`：
  - `assign_task` 成功：`publish_event_updated`（`pending_accept`）+ `publish_task_assigned`；
  - `accept_task` 成功：`publish_event_updated`（`processing`）；
  - `submit_feedback` 成功：`publish_event_updated`（`pending_recheck`）；
  - `recheck_task`：`pass` → `publish_event_updated`（`archived`）；`return` → `publish_event_updated`（`processing`）+ `publish_task_assigned`（同一任务 `status=processing`）。
- 保持原 commit/异常逻辑不变；推送调用置于成功 commit 之后，异常捕获在 helper 内部。

### D4 超时扫描（lifespan 后台任务）

- `config.py`：`self.ws_timeout_scan_sec: float = float(os.getenv("WS_TIMEOUT_SCAN_SEC", "5"))`（`<=0` 时回退 5.0）；`server/.env.example` 增 `WS_TIMEOUT_SCAN_SEC=5` 注释。
- `services/realtime.py`：
  ```python
  _notified_timeouts: set[tuple[int, datetime]] = set()
  def scan_timeouts_once() -> int:
      now = datetime.now()
      with SessionLocal() as db:
          rows = db.execute(select(DisposalTask).where(
              DisposalTask.status.in_(("pending_accept", "processing")),
              DisposalTask.deadline.is_not(None),
              DisposalTask.deadline < now,
          )).scalars().all()
          sent = 0
          for task in rows:
              key = (task.id, task.deadline)
              if key in _notified_timeouts:
                  continue
              _notified_timeouts.add(key)
              event = db.get(Event, task.event_id)
              if event is not None:
                  publish_task_timeout(db, task, event)
                  sent += 1
          return sent
  ```
  hub `start()` 启动 `_timeout_loop`：`while True: await asyncio.sleep(settings.ws_timeout_scan_sec); await asyncio.to_thread(scan_timeouts_once)`；`stop()` 取消。只读 DB，不改状态、不写日志；`_notified_timeouts` 进程内去重（重启后按当前超时任务重新计算一次，可接受）。超时判定 `< now` 与 `tasks.py::_is_overdue` 口径一致。
- `main.py`：
  ```python
  @asynccontextmanager
  async def lifespan(app: FastAPI):
      await realtime.hub.start()
      try: yield
      finally: await realtime.hub.stop()
  app = FastAPI(title="CampusGuard API", version="0.1.0", lifespan=lifespan)
  ```

### D5 前端 `store/realtime.js`（Pinia）

- `defineStore('realtime', () => { ... })` 状态：`connected`, `pendingEventCount`, `taskUnreadCount`, `eventsRevision`, `tasksRevision`；内部 `let socket = null, stopped = false, retryTimer = null, pingTimer = null, pongTimer = null`。
- `connect()`：读取 `useAuthStore()`；若已有 socket（CONNECTING/OPEN）或 `stopped` 返回；`const proto = location.protocol === 'https:' ? 'wss' : 'ws'; socket = new WebSocket(`${proto}://${location.host}/ws?token=${encodeURIComponent(auth.token)}`)`；events:
  - `onopen`: `connected=true`; `lastPong=Date.now()`; `pingTimer=setInterval(() => { if socket?.readyState===1 { socket.send('ping'); pongTimer = setTimeout(() => { socket.close() }, 60000) } }, 30000)`（每次收到 `pong` 清 `pongTimer`）；调用 `refreshPendingCount()`。
  - `onmessage`: `if (event.data === 'pong') { clearTimeout(pongTimer); return }`；`let msg; try { msg=JSON.parse(event.data) } catch { return }`；`if (!msg || typeof msg !== 'object') return`；按 `msg.type` 分发（见 D6）。
  - `onclose`: `connected=false`; 清 `pingTimer/pongTimer`；`socket=null`；若 `!stopped` 且 `event.code !== 4401` 则 `retryTimer=setTimeout(connect, 3000)`。
  - `onerror`: 不抛错，交由 `onclose` 重连。
- `disconnect()`：`stopped=true`；清 `retryTimer/pingTimer/pongTimer`；关闭 socket 并置空；重置 `connected=false`。登录后由 `MainLayout.vue` 在 `onMounted` 调 `realtime.connect()`、`onBeforeUnmount` 调 `disconnect()`；`MainLayout` 需判断 `auth.token` 存在（看 `store/auth.js` 实际字段）再连接。`auth.logout` 触发路由跳 `/login` 使布局卸载，从而断开。
- `refreshPendingCount()`：仅 `auth.hasPermission('event:view')` 时调用 `listEvents({ status: 'pending', page: 1, size: 1 })`；成功 `pendingEventCount.value = data.total || 0`；异常静默。
- 断线重连补取：`onopen` 每次（首次与重连）都调用 `refreshPendingCount()`，满足 `docs/04` §9“重连后主动调用 GET /events?status=pending”；不拉取历史离线消息。

### D6 消息处理、通知与角标

- `notify(title, message, onClick, type='info')`：`ElNotification({ title, message: h('div', { class: 'realtime-notify', onClick }, message), type, duration: 6000, position: 'top-right' })`（处理 `onClick` 后跳转；`h` 从 vue 导入）。`ElNotification` 失败不影响消息分发。
- 处理分发：
  - `event.new`：`pendingEventCount += 1`；`eventsRevision += 1`；`playBeep()`；`notify('新事件', `${data.eventNo} · ${data.cameraName} · ${EVENT_TYPE_LABELS[data.eventType] || data.eventType}`, () => router.push(`/events/${data.eventId}`), 'warning')`。
  - `event.updated`：`eventsRevision += 1`；`tasksRevision += 1`；`refreshPendingCount()`（轻量 GET size=1）。
  - `task.assigned`：`taskUnreadCount += 1`；`tasksRevision += 1`；`notify('新任务', `${data.taskNo} · ${data.title}`, () => router.push(`/tasks/${data.taskId}`), 'success')`。
  - `task.unassigned`：`eventsRevision += 1`；`notify('有事件待指派', `事件 ${data.eventNo}（${data.cameraName || ''}）待指派`, () => router.push(`/events/${data.eventId}`), 'warning')`。
  - `task.timeout`：`tasksRevision += 1`；`notify('任务超时', `${data.taskNo} · ${data.title} 已超时`, () => router.push(`/tasks/${data.taskId}`), 'error')`。
  - `camera.status`/其他未知 `type`/缺 `data`：直接忽略。
- `playBeep()`：用 WebAudio `AudioContext` 880Hz/0.15s 小音量短音，整体 `try/catch` 忽略自动播放限制与不支持环境；不引入音频文件。
- `MainLayout.vue`：
  - 菜单项模板在原 `{{ item.title }}` 外加 `<span class="menu-title">` 与 `<span v-if="badgeFor(item) > 0" class="menu-badge" :data-count="badgeFor(item)"></span>`；`badgeFor`：`events`→`pendingEventCount`、`tasks`→`taskUnreadCount`，其余 0。CSS 让 `.menu-badge` 显示红色圆角数字（`::after { content: attr(data-count) }`），空 span 不产生文本节点，`menuTexts`/菜单数量与标题保持一致。
  - `watch(() => route.path, (p) => { if (p === '/tasks' || p.startsWith('/tasks/')) realtime.clearTaskUnread() }, { immediate: true })`；`clearTaskUnread()` 置 `taskUnreadCount=0`。
- 页面自动刷新（`watch` store revision，若页面当前正在 loading 可跳过/排队，最简单直接调用加载函数）：
  - `EventsView.vue`：`watch(() => realtime.eventsRevision, () => loadEvents())`（保留筛选条件，新消息后重新请求当前筛选分页）。
  - `EventDetailView.vue`：`watch(() => realtime.eventsRevision, () => loadDetail())`。
  - `TasksView.vue`：`watch(() => realtime.tasksRevision, () => loadTasks())`。
  - `TaskDetailView.vue`：`watch(() => [realtime.tasksRevision, realtime.eventsRevision], () => loadTask())`（注意避免通知本身触发多次重复请求；同批消息可能两个 revision 同时变，用 `watch` 合并即可）。
  - 现有列表行超时标红样式已存在或需补：检查 `TasksView.vue` 的 `overdue` 行 class，确保刷新后 `overdue=true` 行有红色样式/文案；如无则补 `row-class-name` + CSS 红色。
- 菜单权限/路由/页面 API 调用均不变。

### D7 文档同步

- `docs/04-接口契约.md` §9：保留原表并补充：各消息 `data` 字段清单、受众规则（`event.*` 按 `event:view` + 岗位区域；`task.assigned` 仅承接账号；`task.unassigned` 仅 `task:dispatch`；`task.timeout` 承接账号 + `task:dispatch`）、`/ws` token 失败关闭码 `4401`、`ping`/`pong` 与忽略其他客户端消息、`task.timeout` 每 `WS_TIMEOUT_SCAN_SEC`（默认 5 秒）扫描同任务同 deadline 一次且不改状态不写日志、`camera.status` 暂无心跳来源不发射、断线重连前端补取 `GET /events?status=pending`。
- `docs/07-进度.md`：新增「实时推送（WebSocket）」模块行（实现后填证据）、当前阶段、下一步、最近变更；基线不变（13 事件/5 任务/3 反馈/13 SVG/2 条快照 media）。`server/.env.example` 增 `WS_TIMEOUT_SCAN_SEC=5`。
- 不改 `schema.sql`、`docs/03`、`docs/05`，不引入新依赖。

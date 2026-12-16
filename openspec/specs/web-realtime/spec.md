# web-realtime Specification

## Purpose

定义 CampusGuard 前端实时消息能力：登录后建立 WebSocket 连接并心跳重连，按消息类型更新通知、侧栏角标与事件/任务页面数据，断线重连后补取待复核数量，并在异常消息或连接不可用时保持普通 REST 功能可用。

## Requirements

### Requirement: WebSocket 连接、心跳与重连补取

登录后进入主布局（含刷新保持登录）时 MUST 以当前登录 token 建立唯一 WebSocket 连接 `ws(s)://<当前页面 host>/ws?token=<jwt>`（开发期经 Vite `/ws` 代理到业务服务）；每 30 秒发送文本 `ping`，60 秒内未收到 `pong` MUST 关闭并重连；非主动关闭且关闭码不是 `4401` 时 MUST 在 3 秒后自动重连，关闭码 `4401` MUST 停止重连。退出登录 MUST 关闭连接并清理定时器。每次连接/重连成功且账号具备 `event:view` 时 MUST 调用 `GET /api/v1/events?status=pending&page=1&size=1` 并以 `data.total` 更新待复核数量；该请求失败不影响连接。

#### Scenario: 登录建立连接并在重连时补取待复核数量

- **WHEN** `admin` 登录进入主布局，浏览器建立 `/ws?token=...` 连接；随后连接异常断开并自动重连成功
- **THEN** 页面只持有一条 WebSocket 连接，URL 路径为 `/ws` 且查询参数 `token` 为当前 JWT；首次 `open` 与重连 `open` 均发出 `GET /api/v1/events?status=pending&page=1&size=1`，侧栏待复核角标显示返回的 `total`

#### Scenario: 心跳 ping/pong

- **WHEN** 连接建立后等待 30 秒心跳周期，服务端对 `ping` 回复 `pong`
- **THEN** 客户端持续发送 `ping` 并保持连接；若超过 60 秒未收到 `pong` 则连接关闭并触发重连

#### Scenario: 退出登录关闭连接且鉴权失败不重连

- **WHEN** 用户点击退出登录，或以过期/非法 token 连接收到关闭码 `4401`
- **THEN** 退出后连接关闭且定时器清除，不再发起新的连接；收到 `4401` 后不自动重连（直到重新登录）

### Requirement: 实时提醒、角标与页面自动刷新

收到合法业务消息时 MUST 按类型处理：`event.new` 使待复核角标 +1、尝试播放提示音（浏览器禁止自动播放时静默忽略）、弹出含事件编号/摄像头/类型的中文通知（点击跳转 `/events/:id`）并刷新当前事件列表/详情；`event.updated` 刷新当前事件列表/详情并刷新待复核数量；`task.assigned` 使任务中心未读角标 +1、弹出通知（点击跳转 `/tasks/:id`）并刷新当前任务列表/详情；`task.unassigned` 弹出含「有事件待指派」与事件编号的通知（点击跳转 `/events/:id`）；`task.timeout` 弹出通知、刷新任务列表/详情并使对应任务行显示超时标红。侧栏「事件列表」「任务中心」如需显示角标 MUST 以不改变菜单文案与数量的方式呈现；进入 `/tasks` 时 MUST 清零任务未读角标。

#### Scenario: 新事件入库触发提醒与自动展示

- **WHEN** `admin` 停留在 `/events` 页面时，算法通过内部接口新建一条事件（收到 `event.new`）
- **THEN** 页面出现含事件编号与摄像头名称的 Element Plus 通知，待复核角标数字 +1，事件列表在不手动刷新的情况下出现新事件行

#### Scenario: 任务派发提醒与角标

- **WHEN** `post-lab` 停留在 `/tasks` 页面时收到 `task.assigned`
- **THEN** 出现任务通知且任务中心未读角标 +1，任务列表自动出现该新任务；点击侧栏进入 `/tasks` 后未读角标清零；管理员等其他账号不出现该 `task.assigned` 通知

#### Scenario: 待指派与超时提醒

- **WHEN** 管理员在线时收到 `task.unassigned`，以及任务承接账号在线时收到 `task.timeout`
- **THEN** 前者通知文本包含「有事件待指派」与事件编号；后者通知出现，对应任务在任务列表中显示超时为标红/逾期状态

#### Scenario: 事件状态更新自动刷新

- **WHEN** 事件详情页打开期间收到 `event.updated`（状态变为 `pending_accept`）
- **THEN** 详情页自动重新加载并显示最新中文状态，无需手动刷新；待复核角标同步刷新

### Requirement: 异常消息与连接降级兼容

客户端 MUST 容忍畸形 JSON、未知 `type`、缺少 `data` 字段的消息：忽略该消息、保持连接且不抛未捕获错误。WebSocket 连接失败或服务端不可用时 MUST 不影响登录态、页面渲染与普通 REST 请求，后台继续按 3 秒间隔重试。待复核与任务未读角标为 0 时 MUST 隐藏。侧栏菜单数量与文案 MUST 保持原有权限计数（admin 11 / guard 7 / viewer 4）及标题文字不变。

#### Scenario: 非法消息不影响连接

- **WHEN** 服务端向客户端发送 `not-json`、`{"type":"unknown.type","data":{}}`、`{"type":"event.new"}`
- **THEN** 页面不出现未捕获错误弹窗或白屏，WebSocket 仍保持连接，后续合法 `event.new` 仍能正常提醒

#### Scenario: 连接不可用时 REST 仍可用

- **WHEN** WebSocket 服务不可达或连接被拒绝（非 4401）
- **THEN** 页面仍可完成登录、查询事件/任务等普通请求，不出现阻断性错误；客户端按 3 秒间隔重试连接

#### Scenario: 角标隐藏且菜单文案不变

- **WHEN** 无未读消息时查看侧栏，以及有角标时读取菜单文本
- **THEN** 数值为 0 时不渲染角标；菜单项数量仍为 admin 11 / guard 7 / viewer 4，菜单项文本仍为原始中文标题（不拼接角标数字）

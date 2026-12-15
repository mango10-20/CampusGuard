# web-tasks Specification

## Purpose

定义 CampusGuard 前端任务中心列表页、任务详情页、接单/进度/反馈/复查操作与事件详情页人工指派入口的可验证行为：把原占位路由 `/tasks` 替换为真实页面，并打通「任务中心 → 接单 → 追加进度 → 提交反馈 → 复查」与待派发事件的人工指派。

## Requirements

### Requirement: 任务中心列表页

`/tasks` MUST 渲染真实任务中心页（不再显示占位文案），进入时以 `page=1&size=20` 查询 `GET /api/v1/tasks`，展示任务编号、标题、事件编号、优先级、承接账号、处理人、截止时间、状态与操作，并提供状态筛选（含全部与五态）与分页。`overdue=true` 的行 MUST 标红截止时间并显示"已超时"标签；空结果 MUST 显示"暂无任务"，加载失败显示错误提示且筛选可用；点击行或"查看"进入 `/tasks/:id`；侧栏菜单与计数 MUST 保持不变。

#### Scenario: 岗位账号进入任务中心

- **WHEN** `post-lab` 登录后点击侧栏"任务中心"
- **THEN** 地址变为 `/tasks`，页面发出 `GET /api/v1/tasks?page=1&size=20`，表格展示本区域任务（含任务编号、中文优先级、承接账号、中文状态），页面不出现"后续切片实现"字样，侧栏仍为 7 项

#### Scenario: 按状态筛选任务

- **WHEN** 在任务中心把状态选为"待接收"并点击查询
- **THEN** 发出 `GET /api/v1/tasks` 且请求参数包含 `status=pending_accept`、`page=1`、`size=20`，表格每行状态显示"待接收"；改选"全部"查询时请求不携带 `status` 参数

#### Scenario: 逾期任务高亮

- **WHEN** 列表中包含一条 `overdue=true` 的任务与一条未逾期的任务
- **THEN** 逾期行截止时间文字为红色并显示"已超时"标签，未逾期行不显示"已超时"标签且截止时间为默认颜色

#### Scenario: 空态与接口失败

- **WHEN** 列表接口返回空结果，或返回 HTTP 500
- **THEN** 空结果时页面显示"暂无任务"；接口失败时显示任务列表加载失败类错误提示，状态筛选与查询按钮仍可操作

#### Scenario: 普通查看无任务中心

- **WHEN** 仅具备 `event:view`、`stat:view` 的普通查看账号登录
- **THEN** 侧栏为 4 项且不包含"任务中心"，直接访问 `/tasks` 被路由守卫拦回 `/dashboard` 并提示无该页面访问权限

### Requirement: 任务详情页

`/tasks/:id` MUST 为不在侧栏出现的受保护路由（需 `task:view`），进入时侧栏 MUST 高亮"任务中心"。页面 MUST 展示任务编号、标题、状态标签、优先级标签、逾期标记（`overdue=true` 时显示"已超时"）、截止时间、承接账号、派发账号、实际处理人、创建/接单/提交/完成时间与任务内容；MUST 展示事件摘要（事件编号、事件类型、事件等级、摄像头、事件状态、截图或"暂无截图"占位）与跳转 `/events/:id` 的入口；MUST 展示进度流水（时间、动作中文名、操作账号、值守人、内容、状态变化，无记录时显示"暂无进度记录"）与处置反馈列表（时间、提交账号、值守人、处置结果、现场情况说明，无记录时显示"暂无处置反馈"）；顶部 MUST 提供"返回列表"入口。任务不存在（40401）MUST 显示"资源不存在"；岗位账号访问非本区域任务（40301）MUST 提示无权限并回到 `/tasks`。

#### Scenario: 查看任务详情与事件跳转

- **WHEN** `post-lab` 从任务中心点击一条本区域任务进入详情
- **THEN** 地址变为 `/tasks/{id}`，页面展示任务编号、标题、承接账号、截止时间、事件编号与事件类型、进度流水（至少含"生成任务"与"接单"）、返回列表按钮；侧栏高亮"任务中心"；点击"查看事件详情"后地址变为对应 `/events/{eventId}`

#### Scenario: 访问不存在的任务

- **WHEN** 已登录用户访问 `/tasks/999999`
- **THEN** 页面显示"资源不存在"，页面不崩溃，可返回任务中心

#### Scenario: 岗位账号访问非本区域任务

- **WHEN** `post-lab`（区域 2）直接访问事件摄像头归属区域 1 的任务详情地址
- **THEN** 接口返回 40301 后页面提示"无该操作权限"并跳回 `/tasks`

### Requirement: 接单与追加进度

任务详情页在任务为 `pending_accept`、当前账号为承接本人且有 `task:handle` 时 MUST 显示"接单"按钮：岗位账号先弹 `StaffSelectDialog` 带 `staffId` 提交 `POST /tasks/{id}/accept`，个人账号直接提交；接单成功 MUST 提示并刷新状态为"处理中"。任务为 `processing`、承接本人且有 `task:handle` 时 MUST 显示进度输入与"追加进度"按钮，空内容 MUST NOT 发请求并提示"请输入进度内容"。不满足条件时 MUST NOT 显示操作并显示状态提示文案；40901 时 MUST 显示后端 `message` 并刷新详情。

#### Scenario: 岗位账号接单需先选人

- **WHEN** `post-lab` 打开一条本区域 `pending_accept` 任务的详情，点击"接单"
- **THEN** 弹出选人弹窗并请求 `GET /api/v1/staff?areaId=2` 列出"陈明"，未选择时确认按钮禁用；取消后不发出接单请求；选择"陈明"确认后发出 `POST /api/v1/tasks/{id}/accept`，请求体为 `{"staffId": 2}` 且带 Bearer 头；成功后页面提示已接单，状态变为"处理中"，实际处理人显示"陈明"，进度流水新增"接单"

#### Scenario: 个人账号接单直接提交

- **WHEN** `admin` 作为承接账号打开一条自己名下 `pending_accept` 任务的详情，点击"接单"
- **THEN** 不弹出选人弹窗，直接发出 `POST /api/v1/tasks/{id}/accept`（请求体不含 `staffId`），成功后状态变为"处理中"并显示实际处理人

#### Scenario: 追加进度含必填校验

- **WHEN** `post-lab` 打开一条本区域 `processing` 任务详情，不填内容点击"追加进度"，再填写"已到达现场，正在排查"后点击"追加进度"
- **THEN** 首次点击不发出 `POST /api/v1/tasks/{id}/progress` 请求并显示"请输入进度内容"；填写后发出请求体 `{"content": "已到达现场，正在排查"}` 的请求，成功后提示已追加进度且进度流水出现该内容

#### Scenario: 非负责人与无权限不显示操作

- **WHEN** `admin` 打开一条承接账号为 `post-gate` 的 `pending_accept` 任务详情，或打开一条他人处理的 `processing` 任务详情
- **THEN** 页面不显示"接单"按钮与进度输入框，分别显示"等待负责人接单"/"等待负责人处理"提示文案，仅可查看

#### Scenario: 409 冲突提示并刷新

- **WHEN** `post-lab` 点击"接单"时后端返回 HTTP 409、`code=40901`、`message` 为"该任务状态已变更"
- **THEN** 页面显示该 `message`，重新拉取任务详情后按最新状态展示（如已变为"处理中"则不再显示"接单"按钮）

### Requirement: 提交处置反馈

任务详情页在任务状态为 `processing`、当前账号为承接账号本人且有 `task:handle` 权限时 MUST 显示处置反馈表单：现场情况说明（必填，最多 2000 字）、处置结果（选填，最多 64 字）与"提交反馈"按钮，提交中按钮 MUST 禁用；空情况说明点击 MUST NOT 发起请求并提示"请填写现场情况说明"。岗位账号（`needSelectStaff=true`）提交前 MUST 弹 `StaffSelectDialog` 选定值守人并带 `staffId` 调用 `POST /api/v1/tasks/{id}/feedback`（请求体含 `content`，填写了处置结果时含 `result`）；个人账号 MUST 直接提交且不传 `staffId`。提交成功 MUST 提示"已提交处置反馈，等待复查"并刷新详情（状态变为"待复查"，反馈列表出现新记录，进度流水新增"提交反馈"，接单/进度/反馈操作区不再显示）。不满足条件时 MUST NOT 显示反馈表单。页面 MUST NOT 提供附件上传控件。

#### Scenario: 岗位账号提交反馈需选人

- **WHEN** `post-lab` 打开一条本区域 `processing` 任务详情，填写情况说明"现场为实验仪器蒸汽，非真实烟雾，已提醒操作规范"与处置结果"已现场处置"，点击"提交反馈"
- **THEN** 弹出选人弹窗并列出"陈明"，未选时确认按钮禁用；选择"陈明"确认后发出 `POST /api/v1/tasks/{id}/feedback`，请求体含 `staffId: 2`、`content` 与 `result: "已现场处置"`；成功后提示已提交处置反馈，状态变为"待复查"，反馈列表显示该内容、结果与"陈明"，操作区不再显示进度与反馈表单

#### Scenario: 空内容不发起请求

- **WHEN** 在 `processing` 任务详情留空情况说明点击"提交反馈"
- **THEN** 不发出 `POST /api/v1/tasks/{id}/feedback` 请求，页面提示"请填写现场情况说明"

#### Scenario: 个人账号提交反馈直接提交

- **WHEN** `admin` 作为承接账号打开自己名下 `processing` 任务详情，填写情况说明并点击"提交反馈"
- **THEN** 不弹出选人弹窗，直接发出 `POST /api/v1/tasks/{id}/feedback`（请求体不含 `staffId`），成功后状态变为"待复查"

#### Scenario: 非负责人与无权限不显示反馈表单

- **WHEN** 其他账号（非承接账号）打开一条 `processing` 任务详情，或任务已处于 `pending_recheck`
- **THEN** 页面不显示处置反馈表单，仅显示"等待负责人处理"或"等待管理员复查"提示与已有记录

### Requirement: 复查操作

任务详情页在任务为 `pending_recheck` 且有 `task:recheck` 时 MUST 显示复查区：复查意见（≤500 字）与"复查通过""退回"按钮；`退回` 时意见为空 MUST NOT 发请求并提示"退回时必须填写复查意见"；岗位账号先弹 `StaffSelectDialog` 带 `staffId`，个人账号直接提交 `POST /tasks/{id}/recheck`。成功 MUST 提示"复查通过，事件已归档"或"已退回，任务回到处理中"并刷新详情；40901 MUST 显示 `message` 并刷新。无权限或非待复查状态 MUST NOT 显示复查区，并按状态显示终态/等待提示。

#### Scenario: 管理员复查通过

- **WHEN** `admin` 打开一条 `pending_recheck` 任务详情，填写复查意见"现场处置到位，同意归档"后点击"复查通过"
- **THEN** 不弹出选人弹窗，发出 `POST /api/v1/tasks/{id}/recheck`，请求体为 `{"result": "pass", "note": "现场处置到位，同意归档"}` 且不含 `staffId`；成功后页面提示"复查通过，事件已归档"，状态变为"已完成"，进度流水新增"复查通过"，复查区消失

#### Scenario: 退回必须填写复查意见

- **WHEN** `admin` 打开一条 `pending_recheck` 任务详情，不填意见点击"退回"；随后填写"缺少现场照片，请补充"再点击"退回"
- **THEN** 首次点击不发出复查请求并提示"退回时必须填写复查意见"；填写后发出 `{"result": "return", "note": "缺少现场照片，请补充"}`，成功后提示"已退回，任务回到处理中"，状态变为"处理中"，进度流水新增"复查退回"且内容为所填意见，反馈表单重新显示

#### Scenario: 无权限或状态不符不显示复查区

- **WHEN** `post-lab`（不具备 `task:recheck`）打开一条 `pending_recheck` 任务详情，或 `admin` 打开一条 `processing`/`done` 任务详情
- **THEN** 页面不显示复查意见输入框与"复查通过"/"退回"按钮，分别显示"等待管理员复查"或对应终态提示

#### Scenario: 复查冲突提示并刷新

- **WHEN** `admin` 点击"复查通过"时后端返回 HTTP 409、`code=40901`、`message` 为"该任务状态已变更"
- **THEN** 页面显示该 `message` 并重新加载任务详情，按最新状态展示（如已变为"已完成"则不再显示复查区）

### Requirement: 事件详情页人工指派入口

事件详情页在事件为 `pending_dispatch` 且账号有 `task:dispatch` 时 MUST 显示"人工指派"面板：调 `GET /api/v1/users?status=1&size=100` 加载账号，仅以 `permissions` 含 `task:handle` 者为候选；未选择时"指派"按钮 MUST 禁用，无候选显示"暂无可指派的账号"。点击"指派" MUST 调 `POST /api/v1/tasks`（`{eventId, assigneeId}`），成功 MUST 提示"已指派：任务 {taskNo} · 承接 {assigneeName}"并刷新详情；失败显示 `message`，40901 刷新。状态不符或无权限 MUST NOT 显示该面板。

#### Scenario: 管理员对待派发事件人工指派

- **WHEN** `admin` 打开一条 `pending_dispatch` 事件详情页
- **THEN** 页面显示"人工指派"面板并发出 `GET /api/v1/users?status=1&size=100`，下拉只包含具备 `task:handle` 权限的账号（含 6 个岗位账号与 admin），"指派"按钮初始禁用；选择"校门保安亭"后点击"指派"，发出 `POST /api/v1/tasks` 请求体为 `{"eventId": <事件 id>, "assigneeId": <校门保安亭账号 id>}`；成功后页面提示含"已指派：任务 TK-"与"校门保安亭"，事件状态变为"待接收"，人工指派面板消失，时间线出现生成处置任务记录

#### Scenario: 无权限与状态限制不显示面板

- **WHEN** `admin` 打开一条状态为 `pending` 的事件详情，或 `post-lab`（不具备 `task:dispatch`）打开一条 `pending_dispatch` 事件详情
- **THEN** 页面均不显示"人工指派"面板、承接账号下拉与"指派"按钮

#### Scenario: 候选账号为空时保持禁用

- **WHEN** `GET /api/v1/users?status=1&size=100` 返回的账号均不具备 `task:handle`（或返回空列表）
- **THEN** "人工指派"面板显示"暂无可指派的账号"，"指派"按钮保持禁用

#### Scenario: 指派冲突提示并刷新

- **WHEN** 点击"指派"时后端返回 HTTP 409、`code=40901`（如事件已不处于待派发状态或已存在未完成任务）
- **THEN** 页面显示后端 `message`，重新拉取事件详情后按最新状态展示（如状态已变化则人工指派面板消失）

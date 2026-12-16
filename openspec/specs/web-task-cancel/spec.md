# web-task-cancel Specification

## Purpose

为 CampusGuard 前端任务详情页补齐任务取消入口：按状态与权限展示、取消原因弹窗与校验、提交后的反馈与页面刷新。

## Requirements

### Requirement: 取消入口按状态与权限展示

任务详情页（`/tasks/:id`）MUST 仅在任务状态为 `pending_accept` 或 `processing` 且当前账号具备 `task:dispatch` 权限时展示「取消任务」操作区与按钮；任务状态为 `pending_recheck`、`done`、`cancelled` 或当前账号无 `task:dispatch`（如岗位账号、查看账号）时 MUST NOT 展示取消入口。点击「取消任务」按钮 MUST 打开取消原因弹窗，弹窗含原因多行输入（最多 200 字）与「返回」「确认取消」按钮。

#### Scenario: 管理员在待接收与处理中任务可见入口

- **WHEN** `admin` 打开 `pending_accept` 任务详情，再打开 `processing` 任务详情
- **THEN** 两个页面均出现「取消任务」操作区与按钮

#### Scenario: 岗位账号与查看账号不可见入口

- **WHEN** `post-lab` 打开分配给自己的 `pending_accept` 或 `processing` 任务详情，`viewer` 打开同一任务详情
- **THEN** 页面均不出现「取消任务」按钮，也没有原因输入框或取消原因弹窗

#### Scenario: 待复查、已完成、已取消任务不展示入口

- **WHEN** `admin` 分别打开 `pending_recheck`、`done`、`cancelled` 任务详情
- **THEN** 页面均不出现「取消任务」按钮

### Requirement: 取消原因弹窗校验与提交反馈

取消原因弹窗中点击「确认取消」时，原因去首尾空白后为空 MUST 提示「请填写取消原因」且 MUST NOT 发送请求；点击「返回」或关闭弹窗 MUST NOT 发送请求。原因有效时 MUST 调用 `POST /api/v1/tasks/{id}/cancel`，请求体为 `{reason}`（去首尾空白）。成功 MUST 提示「任务已取消，事件已回到待派发」、关闭弹窗、清空原因并刷新详情：页面任务状态显示「已取消」、提示区显示「任务已取消」、进度流水出现动作「取消任务」且内容为该原因、取消入口消失、关联事件状态显示「待派发」。返回 HTTP 409 时 MUST 提示后端 `message` 并刷新详情；其他失败 MUST 提示后端 `message`（无则「操作失败，请稍后重试」）。任务中心状态筛选「已取消」与进度动作、日志动作中文「取消任务」MUST 可用。

#### Scenario: 空原因与返回不发请求

- **WHEN** `admin` 打开 `pending_accept` 任务详情并点击「取消任务」，不填原因直接点「确认取消」；再填写原因后点「返回」
- **THEN** 空原因时出现「请填写取消原因」提示且不发送 `POST /tasks/*/cancel`；点「返回」时弹窗关闭且不发送请求

#### Scenario: 取消成功后的页面刷新

- **WHEN** `admin` 在 `processing` 任务详情填写原因「重复派发，现场已核实无需处置」并点「确认取消」
- **THEN** 发出一次 `POST /tasks/{id}/cancel`，请求体仅含 `reason`；成功提示后弹窗关闭；页面状态标签变为「已取消」、提示区显示「任务已取消」、进度流水出现「取消任务」与原因、取消入口消失、关联事件状态显示「待派发」

#### Scenario: 冲突与失败提示

- **WHEN** `admin` 提交取消时前端 mock 返回 HTTP 409 `code=40901`（或 HTTP 500）
- **THEN** 409 时提示后端 `message` 并重新请求任务详情；500 时提示「操作失败，请稍后重试」或后端 `message`，不出现未捕获错误

#### Scenario: 取消入口与任务列表筛选

- **WHEN** 取消成功后返回任务中心并把状态筛选设为「已取消」并查询
- **THEN** 列表出现该任务且状态显示「已取消」；表单选项包含「已取消」

# web-shell Specification

## Purpose

定义 CampusGuard 前端应用骨架的可验证行为：开发服务器与接口代理、统一响应拆包、登录态持久化与刷新恢复、路由守卫、按权限点渲染的侧栏菜单与占位页。

## Requirements

### Requirement: 开发服务器与接口代理

前端 SHALL 通过 Vite 开发服务器运行在 5173 端口，并把 `/api` 请求代理到 `http://localhost:8000`、`/ws` 代理到 `ws://localhost:8000`，浏览器不直连后端端口。经代理转发的响应 MUST 原样透传后端的状态码与 `{code, message, data}` 包裹。

#### Scenario: 经 5173 代理登录成功

- **WHEN** 前端开发服务器运行时以 `POST http://localhost:5173/api/v1/auth/login` 提交正确凭据
- **THEN** 返回 HTTP 200，响应体为 `{"code":0,"message":"ok","data":{...}}`，与直连 8000 端口的结果一致

#### Scenario: 代理路径下的后端错误原样透传

- **WHEN** 通过 `http://localhost:5173/api/v1/no-such` 请求不存在的接口
- **THEN** 返回 HTTP 404 且响应体 `code` 为 40401，前端不把它改写为 200 或前端错误页

### Requirement: 统一响应拆包

前端所有接口请求 MUST 经过统一 axios 实例，基础路径为 `/api/v1`，请求头携带 `Authorization: Bearer <token>`（登录接口除外）。响应体 `code` 为 0 时调用方直接拿到 `data`；`code` 非 0 时 MUST 以携带 `code` 与 `message` 的错误拒绝，不得把错误响应当正常数据返回。

#### Scenario: 成功响应返回 data

- **WHEN** 已登录用户调用 `GET /api/v1/auth/me` 且后端返回 `code=0`
- **THEN** 调用方拿到的是 `data` 对象（含 `user`），而不是整个 `{code, message, data}` 包裹

#### Scenario: 业务错误被拒绝并带错误码

- **WHEN** 登录接口返回 HTTP 401 且 `{"code":40101,"message":"用户名或密码错误","data":null}`
- **THEN** 调用方收到含 `code=40101` 与后端 `message` 的错误，登录态不被写入

### Requirement: 登录态失效统一处理

当任意请求返回 `code` 为 `40101` 或 `40102` 时，前端 MUST 清空发起请求那个标签页的本地登录态（内存与当前标签的 `sessionStorage`，键 `campusguard_auth`）并跳转该标签到 `/login`，同时以 `redirect` 查询参数保留当前路由路径；其他标签页的登录态 MUST NOT 被清理。`40001`、`40903`、`42301` 等其他业务错误 MUST 只提示错误，不清空登录态、不跳转登录页。

#### Scenario: token 过期后自动回登录页

- **WHEN** 当前标签保存的 token 已过期，用户访问受保护路由 `/events` 时接口返回 `40102`
- **THEN** 当前标签的本地登录态被清空，该标签跳转到 `/login?redirect=/events`，且当前标签 `sessionStorage` 中不再有 token，其他标签保持登录

#### Scenario: 业务错误不打断登录态

- **WHEN** 已登录用户在页面上触发一个返回 `40001` 的请求
- **THEN** 页面提示后端返回的 `message`，不跳转 `/login`，当前标签 `sessionStorage` 中的登录态保留

### Requirement: 登录态持久化与刷新恢复

登录成功后 `token` 与 `user` MUST 持久化到当前标签的 `sessionStorage`（键名 `campusguard_auth`）。刷新当前标签时 MUST 从该标签的会话存储恢复登录态，并调用 `GET /api/v1/auth/me` 刷新用户信息与权限点；刷新后已登录用户 MUST 保持登录、不被重定向到登录页。`GET /api/v1/auth/me` 失败（40101/40102）时 MUST 只清空当前标签的登录态并跳转 `/login`。关闭标签后该标签登录态随浏览器清除，其他标签不受影响。

#### Scenario: 刷新页面保持登录

- **WHEN** 已登录用户刷新 `/dashboard`
- **THEN** 页面仍停留在 `/dashboard`，`GET /api/v1/auth/me` 被调用一次，顶栏显示的用户信息与权限点来自该响应

#### Scenario: 本地 token 已失效时刷新

- **WHEN** 当前标签 `sessionStorage` 中的 token 已被后端判定无效（如账号被停用），用户刷新 `/dashboard`
- **THEN** `GET /api/v1/auth/me` 返回 40101 后当前标签本地登录态被清空，该标签跳转到 `/login?redirect=/dashboard`，其他标签登录态不变

### Requirement: 路由守卫

未登录访问除 `/login` 以外的路由 MUST 被重定向到 `/login?redirect=<原路径>`，登录成功后回到原路径；已登录访问 `/login` MUST 被重定向到 `/dashboard`。已登录但缺少目标页面所需权限点的直接访问 MUST 被拒绝（重定向到 `/dashboard` 并提示无权限），不得渲染目标页面。

#### Scenario: 未登录访问受保护路由

- **WHEN** 未登录用户访问 `/tasks`
- **THEN** 页面跳转到 `/login?redirect=/tasks`；在该页登录成功后跳回 `/tasks`

#### Scenario: 已登录访问登录页

- **WHEN** 已登录用户访问 `/login`
- **THEN** 页面重定向到 `/dashboard`

#### Scenario: 无权限直接访问管理页

- **WHEN** 只有 `guard` 权限点的岗位账号登录后直接访问 `/accounts`
- **THEN** 页面重定向到 `/dashboard` 并提示无权限，不显示账号管理页面内容

### Requirement: 按权限点渲染侧栏菜单

主布局 MUST 为侧栏 + 顶栏结构。侧栏菜单必须按权限点过滤：概览 `/dashboard` 登录即可见；事件列表 `/events` 与历史事件 `/history` 需 `event:view`；任务中心 `/tasks` 需 `task:view`；统计报表 `/statistics` 需 `stat:view`；账号管理 `/accounts` 与人员档案 `/staff` 需 `account:view`；责任区域 `/areas` 与摄像头管理 `/cameras` 需 `camera:view`；检测规则配置 `/rules` 需 `rule:view`；系统日志 `/logs` 需 `log:view`。缺少对应权限点的菜单项 MUST 不渲染；`/events/:id`、`/tasks/:id` 详情路由 MUST 不出现在侧栏。

#### Scenario: 管理员看到全部菜单

- **WHEN** `admin`（角色 `admin`）登录进入主布局
- **THEN** 侧栏显示 11 项：概览、事件列表、任务中心、历史事件、统计报表、账号管理、责任区域、人员档案、摄像头管理、检测规则配置、系统日志

#### Scenario: 安保人员看不到管理菜单

- **WHEN** 岗位账号 `post-lab`（角色 `guard`，权限点 `camera:view`、`event:view`、`event:review`、`task:view`、`task:handle`、`stat:view`）登录进入主布局
- **THEN** 侧栏显示概览、事件列表、任务中心、历史事件、统计报表、责任区域、摄像头管理共 7 项，不包含账号管理、人员档案、检测规则配置、系统日志

#### Scenario: 仅查看权限的账号菜单最少

- **WHEN** 只有 `event:view` 与 `stat:view` 权限点的账号（`viewer` 角色）登录进入主布局
- **THEN** 侧栏只显示概览、事件列表、历史事件、统计报表共 4 项

### Requirement: 未实现页面占位

侧栏中尚未实现真实业务的页面（事件列表、任务中心、历史事件、统计报表、账号管理、责任区域、人员档案、摄像头管理、检测规则配置、系统日志）MUST 可路由并渲染统一占位视图，占位视图显示该页面名称与"后续切片实现"说明；占位页 MUST NOT 伪造业务数据或调用不存在的业务接口。

#### Scenario: 点击菜单进入占位页

- **WHEN** `admin` 点击侧栏"事件列表"
- **THEN** 地址变为 `/events`，页面显示标题"事件列表"与"后续切片实现"说明，不展示伪造的事件数据

#### Scenario: 占位页不请求未实现的业务接口

- **WHEN** 打开任意占位页（如 `/statistics`）
- **THEN** 除 `GET /api/v1/auth/me` 外不发起其他 `/api/v1/*` 请求

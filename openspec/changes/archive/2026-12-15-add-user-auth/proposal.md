# Proposal

## Why

业务后端目前没有任何代码（`server/` 不存在），而后续每个垂直切片（事件列表与复核、区域派发与任务、统计与日志）都要先回答三个问题：当前请求是哪个登录账号、这个账号有哪些权限点、它是个人账号还是岗位账号。把服务骨架与认证链路先做出来，后续切片只挂业务路由和权限点，不必各自重复处理 JWT、响应包裹和异常。

## What Changes

- 新建 `server/` 业务后端骨架：FastAPI + SQLAlchemy 2.0（同步）+ PyMySQL，包含 `app/main.py`、`app/core/`（配置、数据库会话、密码与 JWT、依赖注入、统一响应与异常处理）、`app/models/`、`app/schemas/`、`app/services/`、`app/routers/`。
- 实现 docs/04 第 2 节的 4 个认证端点：`POST /api/v1/auth/login`、`POST /api/v1/auth/logout`、`GET /api/v1/auth/me`、`POST /api/v1/auth/password`。
- 登录行为按 docs/04 §2 与 docs/05 §3：bcrypt 校验密码；账号停用返回 `40903`；连续失败 5 次锁定 10 分钟返回 `42301` 并带 `lockedUntil`；登录成功清零失败计数；签发有效期 28800 秒的 JWT；响应返回 `needSelectStaff`、角色与权限点。
- 鉴权依赖：解析并校验 `Authorization: Bearer <jwt>`，token 缺失或无效返回 `40101`、过期返回 `40102`；每次校验回查账号状态，停用或已逻辑删除的账号立即失效；提供权限点校验依赖（不足返回 `40301`），供后续切片直接复用。
- 账号模型沿用既有 `user` 表字段：`account_type=personal` 时 `needSelectStaff=false`、操作人取 `user.staff_id`；`account_type=post` 时 `needSelectStaff=true`、操作人由操作时选择（本切片只把开关与字段返回，选人校验留给事件/任务切片）。
- 初始化脚本 `server/scripts/init_data.py`：按 `schema.sql` 头部注释建 `admin` 个人账号与 6 个区域岗位账号（`post-teach` / `post-lab` / `post-dorm` / `post-lib` / `post-fire` / `post-gate`），可重复执行。
- 交付 `.env.example`、`server/requirements.txt`（按 `pip freeze` 锁定版本）。

本变更**不做**：账号管理 CRUD（`/users`、`/roles`、`/staff`，docs/04 §3）、前端登录页、WebSocket、以及其他业务路由。`admin01` 第二个个人账号不在本切片，随账号管理切片一起建。

## Capabilities

### New Capabilities

- `user-auth`: 登录、退出、查看当前用户、修改自己的密码；JWT 签发与请求鉴权；登录失败锁定与账号停用处理；个人账号与岗位账号的 `needSelectStaff` 行为。

### Modified Capabilities

（无）

## Impact

- 代码：新增 `server/` 目录；不触碰 `web/`、`vision/`、`yolov8/`。
- 接口：落地 docs/04 §2 的 4 个端点；其余端点未实现。所有响应遵循 docs/04 §1.1 的 `{code, message, data}` 包裹与 §1.2 错误码表。
- 数据库：**不改表结构**，`docs/schema.sql` 与 `docs/03-数据库设计.md` 无需同步。本切片读写 `user`、`role`、`user_role`、`staff`、`area`、`system_log` 共 6 张表；角色、区域、人员已由 `schema.sql` 灌入，`init_data.py` 只补账号。
- 文档：涉及 docs/04（§1 通用约定与错误码、§2 认证）、docs/05（§3 用户状态）、docs/01（§2 环境、§3 端口、§4 目录结构、§5 配置）、docs/03（§1.4 user、§1.5 user_role）。实现与现有文档不冲突，无需修改既有文档；唯 `POST /auth/password` 的请求体与密码规则在 docs/04 §2 没有示例，本变更在 design.md 里给出假设，review 确认后再回填 docs/04。
- 用例规约：与小组《用例规约表》UC-01（登录）无冲突，其错误分支（密码错误 / 账号停用 / 连错锁定）与 docs/04、docs/05 一致；UC-02（修改密码）对应 `/auth/password`。与 UC-06 的流程冲突（复核后本人填工单直接归档 vs 按区域自动派发）不属于本切片，留待 `add-event-review` / `add-task-dispatch` 处理，对齐建议见 docs/06 §1.2。
- 依赖与环境：只用已建好的 `cg-api`（Python 3.11）与本地 MySQL 8.0（`MySQL80` 服务）；不装 torch/ultralytics，不动 `torch241_cu124`；不引入 Redis、Celery、Docker。

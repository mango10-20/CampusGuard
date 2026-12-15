# Design

## Context

- 环境已就绪：`cg-api`（Python 3.11.18）已装 fastapi 0.168.1、uvicorn 0.57.0、sqlalchemy 2.1.10、pymysql、cryptography、pyjwt 2.15.1、bcrypt 5.1.0、python-multipart；MySQL 8.0.45 以 Windows 服务 `MySQL80` 运行在 `127.0.0.1:3306`（root / `campusguard`），`docs/schema.sql` 已执行，18 张表与初始数据（3 角色、6 区域、8 人员、6 摄像头等）就位，`user` 表 0 行。
- `server/` 尚不存在，本变更是它的第一批代码。
- 行为口径见 proposal.md「Why」与 `specs/user-auth/spec.md`；工程约束来自 docs/01（同步 SQLAlchemy、目录结构、`.env` 不提交）、docs/03（字段字典、`utf8mb4`、逻辑删除只在 `user.deleted_at`）、docs/04（响应包裹、错误码表、认证端点）、docs/05 §3（用户状态规则）。
- 时间口径按 docs/03：数据库存服务器本地时间（`+08:00`）的 naive `DATETIME`；接口输出带时区的 ISO 8601。

## Goals / Non-Goals

**Goals**
- 搭出 `server/` 骨架，使后续切片只需在 `models/`、`schemas/`、`services/`、`routers/` 各加一个文件并挂权限点。
- 统一 `{code, message, data}` 响应与异常出口（含 40001 校验错误、50001 兜底），不向客户端吐堆栈。
- 落地 4 个认证端点与 JWT 鉴权依赖、权限点依赖。

**Non-Goals**
- 账号管理 CRUD（`/users`、`/roles`、`/staff`，docs/04 §3），以及第二个个人账号 `admin01`。
- 前端登录页、WebSocket、其他业务路由。
- token 黑名单 / 刷新 token；CORS 配置（开发期由 Vite 代理，docs/01 §3）。

## Decisions

### D1 运行形态：同步 FastAPI + SQLAlchemy 2.0 Session

- `app/db.py`（或 `core/database.py`）用 `create_engine("mysql+pymysql://...", pool_pre_ping=True)` + `sessionmaker`；依赖 `get_db()` 每请求开一个 `Session`，请求结束关闭。业务代码在 `services` 里显式 `commit()`，异常回滚由异常处理器兜底。不用 async、不用 autocommit。
- 理由：docs/01 明确同步模式（好调试、与算法侧同语言）；8 路数据量下连接池默认参数足够。
- 备选：SQLModel / async engine 被否——前者多一层封装，后者与团队约定不符。

### D2 配置与目录

- 目录按 docs/01 §4：`server/app/main.py`、`app/core/`（`config.py`、`database.py`、`security.py`、`deps.py`、`responses.py`、`exceptions.py`）、`app/models/`、`app/schemas/`、`app/services/`、`app/routers/`、`scripts/init_data.py`、`requirements.txt`、`.env.example`。
- `config.py` 用 python-dotenv 读 `server/.env`，读取 `DATABASE_URL`、`JWT_SECRET`、`JWT_EXPIRE_SECONDS`（默认 28800）、`APP_HOST`、`APP_PORT`（默认 8000）。`.env.example` 写占位值，`.env` 由本地创建且已在 `.gitignore`。
- 备选：环境变量直接注入 / pydantic-settings 被否——多装一个依赖，`python-dotenv` 已随 uvicorn 安装。

### D3 统一响应与异常

- 所有成功响应 `{ "code": 0, "message": "ok", "data": ... }`；失败 `{ "code": <错误码>, "message": <中文说明>, "data": null | {...} }`，HTTP 状态码按 docs/04 §1.2（`42301`→423、`40903`→409、`40901`→409 等）。
- 自定义 `AppError(code, message, http_status, data=None)`；`app/core/exceptions.py` 注册三个处理器：
  1. `AppError` → 原样转 JSON；
  2. `RequestValidationError` → `40001` / 400，`message` 拼出缺失或非法的字段名；
  3. `StarletteHTTPException`（未匹配路由 404 → `40401`，方法不允许/其他 → `40001`）与兜底 `Exception` → `50001` / 500，堆栈只进服务端日志。
- 路由统一 `return ok(data)`；Pydantic 输出模型用 `alias_generator=to_camel` + `populate_by_name=True`，`ok()` 内 `model_dump(mode="json", by_alias=True)`，保证接口 camelCase、内部 snake_case。

### D4 密码与 JWT

- 密码用 `bcrypt` 库 `hashpw/checkpw`（`$2b$`，默认 cost）。bcrypt 5.x 对超过 72 字节的输入会抛 `ValueError`：请求模型限制密码最长 32 个字符（按 UTF-8 字节长度仍可能 >72 的路径在 `verify_password` 里捕获并按“不匹配”处理）。
- JWT 用 PyJWT，HS256，claims：`sub`（用户 id 字符串）、`iat`、`exp = iat + JWT_EXPIRE_SECONDS`。不把权限点写进 token，权限每次从数据库实时取（避免停用/改角色后权限残留）。
- 签发用 `security.create_access_token(user_id)`；解析用 `security.decode_token(token)`，`ExpiredSignatureError` → `40102`，其他 `InvalidTokenError` → `40101`。
- 备选：把角色/权限放 claims 省一次查询被否——`user.status` 必须每次回查（spec「账号状态变化后 token 失效」），顺手把角色查出来成本可忽略。

### D5 登录流程与锁定（含并发）

单个事务内对 `user` 行加 `SELECT ... FOR UPDATE`，避免同一账号并发尝试丢更新、绕过 5 次上限：

1. 取 `username` 且 `deleted_at IS NULL` 的行；无 → `40101`（不区分“不存在”与“密码错”）。
2. `status=0` → `40903`（先于密码校验）。
3. `locked_until` 非空且晚于当前时间 → `42301`，`data={"lockedUntil": <+08:00 iso>}`，`message` 含剩余分钟（向上取整）。
4. `locked_until` 已过期 → 把 `fail_count`、`locked_until` 清掉再继续。
5. bcrypt 校验失败：`fail_count += 1`；达到 5 → `locked_until = now + 10 分钟`、返回 `42301`（`data.lockedUntil` 同上）；否则返回 `40101`。
6. 校验成功：`fail_count=0`、`locked_until=NULL`、写 `last_login_at` 与 `last_login_ip`（`request.client.host`），提交，签发 token。
- 时间统一用 `datetime.now()`（服务器本地时间，与 `DATETIME` 列一致）；输出时 `astimezone().isoformat(timespec="seconds")` 得到 `+08:00`。
- 登录成功/失败不写 `system_log`（spec 只要求退出与改密写日志；锁定状态已由 `fail_count`/`locked_until` 表达，避免暴力尝试放大日志写入）。

### D6 用户信息装配

`services/auth.py` 提供 `build_user_payload(session, user)`：查 `user_role` JOIN `role` 得 `roles`（`code` 列表，稳定按 `role.id` 排序）与 `permissions`（按角色顺序合并去重）；返回 `UserOut`：`id, username, real_name, account_type, area_id, staff_id, dept, roles, permissions, need_select_staff, must_change_pwd`。`needSelectStaff = account_type == "post"`；岗位账号的 `staff_id` 强制输出 `None`。登录、`/auth/me` 共用此函数。

### D7 ORM 模型范围

本切片映射 6 张表：`user`、`role`、`user_role`、`staff`、`area`、`system_log`，按 `schema.sql` 完整列定义（`Mapped`/`mapped_column`，`JSON` 列用 SQLAlchemy `JSON`）。其余 12 张表随各自切片补，不在本次顺手建全。`Base` 放 `app/models/base.py`，`models/__init__.py` 导出供 `create_all` 之外的地方使用（表仍由 `schema.sql` 建，代码不调用 `create_all`）。

### D8 鉴权与权限依赖

- `deps.get_current_user`：解析 `Authorization: Bearer ...`（缺失/格式错 → `40101`），解码，回查 `user`：不存在、`deleted_at` 非空、`status=0` → `40101`；返回 `UserOut`（或挂载 `request.state.user`）。
- `deps.require_permissions(*codes)`：依赖工厂，检查当前用户 `permissions` 是否覆盖所有传入权限点，缺任一 → `40301`。本切片的认证端点只挂 `get_current_user`，该工厂留给后续切片。
- `logout` 与 `password` 通过 `get_db` 取 session 写 `system_log`（`module='auth'`、`action='auth.logout' | 'auth.password_change'`、`user_id`、`ip`、`success=1`）。

### D9 修改密码假设（待回填 docs/04）

docs/04 §2 只列了 `POST /auth/password` 未给请求体示例。本设计定为：请求 `{ "oldPassword", "newPassword" }`；旧密码错误 → `40001`（归入参数校验，不新增错误码）；`newPassword` 长度 8–32 且不同于旧密码，否则 `40001`；成功后更新 `password_hash`、`must_change_pwd=0`、写日志，已签发 token 不主动失效。apply 完成后把请求/响应示例补进 docs/04 §2。

### D10 初始化脚本

`server/scripts/init_data.py`：导入 `app.core` 的 settings 与 Session；从 `role` 取 `admin`/`guard` 的 id（缺失则报错提示先执行 `schema.sql`）；按 `username` 查重、已存在则跳过（不覆盖已改密码、不改角色），只新增：
- `admin`：personal，`staff_id=1`，`real_name='张伟'`，`dept='保卫处 · 信息科'`，角色 `admin`，密码 `Admin@123`，`must_change_pwd=0`（与 docs/04 §2 示例一致）。
- `post-teach`/`post-lab`/`post-dorm`/`post-lib`/`post-fire`/`post-gate`：post，`area_id` 1~6，`real_name` 为“{区域名}保安亭”，`dept='保卫处 · 安保一队'`，角色 `guard`，共用密码 `Post@123`，`staff_id=NULL`。
- 结束时打印新增/跳过的账号清单；可重复执行。

## Risks / Trade-offs

- [bcrypt 72 字节上限] 超长或含大量多字节字符的密码会抛异常 → schema 限长 32 字符，校验函数捕获 `ValueError` 按不匹配处理。
- [并发锁定竞态] 两个请求同时用错误密码可能丢一次 `fail_count` → 登录事务用 `SELECT ... FOR UPDATE` 串行化，单行锁成本可忽略。
- [退出后旧 token 仍有效] 无黑名单，最长 8 小时内可用 → 已由“停用即失效”兜底，课程项目接受；文档写明该权衡，不引入 Redis。
- [naive 本地时间与带时区输出混用] 易出现 8 小时偏差 → 全库统一 `datetime.now()` 本地 naive，只在序列化出口加 `astimezone()`；不混用 `utcnow()`。
- [init_data 不重置已有账号密码] 重跑不会覆盖已改密码 → 属预期（避免演示中途被重置）；忘记密码时后续切片提供重置接口，或手工改库。
- [docs/04 未写 /auth/password 请求体] 实现可能偏离组内约定 → 本设计 D9 明确假设，review 确认后在 apply 收尾回填 docs/04 §2。

## Migration Plan

无表结构改动、无数据迁移，可整目录回滚。

1. `server/requirements.txt` 用 `pip freeze` 锁定 `cg-api` 当前版本；从 `.env.example` 复制出 `server/.env` 填 `DATABASE_URL`（`mysql+pymysql://root:campusguard@127.0.0.1:3306/campusguard?charset=utf8mb4`）与随机 `JWT_SECRET`。
2. 跑 `python scripts/init_data.py`，再用 `uvicorn app.main:app --host 0.0.0.0 --port 8000` 启动，按 tasks.md 的 curl 验收。
3. 回填 docs/04 §2 的 `/auth/password` 请求示例；docs/03、schema.sql、docs/05 无改动。
4. 回滚：删除 `server/` 新增代码与 `system_log`/`user` 中由脚本创建的账号即可，不涉及 DDL。

## Open Questions

- 无阻塞问题。`/auth/password` 请求体与密码长度为本次假设（D9），不改变 specs、架构与任务拆分，在执行收尾时随 docs/04 回填一并确认。

# Tasks

## 1. 骨架与基础设施

- [x] 1.1 在 `server/` 写 `requirements.txt`（用 `cg-api` 的 `pip freeze` 锁定）、`.env.example`（含 `DATABASE_URL`、`JWT_SECRET`、`JWT_EXPIRE_SECONDS`、`APP_HOST`、`APP_PORT`）与本地 `.env`；实现 `app/core/config.py` 读取配置与默认值。验证：`cd server && ../D:/software/Anaconda3/envs/cg-api/python.exe -c "from app.core.config import settings; print(settings.app_port, settings.jwt_expire_seconds)"` 输出 `8000 28800`；`git check-ignore -v server/.env` 命中忽略规则。
- [x] 1.2 实现 `app/core/database.py`：`create_engine`（PyMySQL、`pool_pre_ping=True`）、`SessionLocal`、`Base`、`get_db()` 依赖。验证：`python -c "from app.core.database import engine; from sqlalchemy import text; print(engine.connect().execute(text('select 1')).scalar())"` 输出 `1`。
- [x] 1.3 实现 `app/core/responses.py`（`ok(data)`）与 `app/core/exceptions.py`（`AppError`、请求校验错误→`40001`、HTTPException/兜底→`40401`/`50001`），以及 `app/main.py`（创建 FastAPI、注册处理器、挂 `/api/v1`）。验证：`uvicorn app.main:app --host 0.0.0.0 --port 8000` 启动后 `curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8000/docs` 为 `200`；`curl -s -i http://127.0.0.1:8000/api/v1/no-such` 返回 HTTP 404 且 body 为 `{"code":40401,"message":"资源不存在","data":null}`。

## 2. 模型、Schema、安全工具与初始化脚本

- [x] 2.1 在 `app/models/` 映射 6 张表：`user`、`role`、`user_role`、`staff`、`area`、`system_log`，列与 `docs/schema.sql` 一致，`Base` 放 `app/models/base.py`。验证：`python -c` 查询 `information_schema.columns` 与各模型 `__table__.columns` 的列名集合逐一比对无差；`session.query(User).count()` 为 `0`。
- [x] 2.2 在 `app/schemas/auth.py` 写 `LoginIn`、`UserOut`（`alias_generator=to_camel`、`populate_by_name`）、`LoginOut`（`token`、`expires_in`、`user`）、`MeOut`、`PasswordChangeIn`（`old_password`、`new_password`，长度 8–32）。验证：`python -c` 构造 `UserOut` 后 `model_dump(by_alias=True)` 的键为 `realName/accountType/needSelectStaff/mustChangePwd` 等 camelCase；`PasswordChangeIn` 传 7 位新密码抛 `ValidationError`。
- [x] 2.3 实现 `app/core/security.py`：bcrypt 哈希/校验（捕获 >72 字节的 `ValueError` 返回不匹配）、`create_access_token(user_id)`、`decode_token(token)`（过期抛 `ExpiredSignatureError`，其他非法抛 `InvalidTokenError`）。验证：`python -c` 哈希往返为 `True`、错误密码为 `False`；用 `jwt.encode` 造一个 `exp` 在过去的 token，`decode_token` 抛过期异常。
- [x] 2.4 实现 `server/scripts/init_data.py`（幂等，已存在按 `username` 跳过）：`admin`（personal、`staff_id=1`、张伟、`Admin@123`、角色 `admin`）+ `post-teach/lab/dorm/lib/fire/gate`（post、`area_id` 1~6、`{区域名}保安亭`、`Post@123`、角色 `guard`）。验证：`python scripts/init_data.py` 输出新增 7 个；再跑一次全部跳过；`SELECT u.username,u.account_type,u.area_id,r.code FROM user u JOIN user_role ur ON ur.user_id=u.id JOIN role r ON r.id=ur.role_id ORDER BY u.id` 得 7 行且角色映射正确（`admin`→`admin`，其余 6 个→`guard`）。

## 3. 认证接口

- [x] 3.1 实现 `app/core/deps.py`：`get_current_user`（缺/坏 token→`40101`，过期→`40102`，回查 `status=0` 或 `deleted_at` 非空→`40101`）与 `require_permissions(*codes)`（缺权限点→`40301`）。验证：`curl -s -i http://127.0.0.1:8000/api/v1/auth/me` 返回 401 且 `code=40101`；用脚本生成的过期 token 请求 `/auth/me` 返回 401 且 `code=40102`。
- [x] 3.2 实现 `services/auth.py` 的登录逻辑（`FOR UPDATE` 取行、停用→`40903`、锁定期→`42301` 带 `lockedUntil` 与剩余分钟、失败计数到 5 置 `locked_until=+10min` 并返回 `42301`、成功清零并写 `last_login_at/last_login_ip`）与 `POST /api/v1/auth/login` 路由；按 design D6 装配 `user`（`needSelectStaff`、岗位账号 `staffId=null`）。验证（curl）：admin 正确密码→200 且 `needSelectStaff=false`；admin 错密码→401 `40101`；`post-lab` 正确密码→200 且 `needSelectStaff=true`、`staffId=null`、`areaId=2`；缺 `password` 字段→400 `40001`。然后 `UPDATE user SET status=0 WHERE username='post-gate'` 后登录→409 `40903`；再对某账号连错 5 次，第 5 次→423 `42301` 且 `data.lockedUntil` 非空，第 6 次用正确密码仍 `42301`；`UPDATE user SET locked_until=NOW()-INTERVAL 1 MINUTE, fail_count=4` 后正确密码→200 且 `SELECT fail_count, locked_until FROM user` 为 `0, NULL`。
- [x] 3.3 实现 `GET /api/v1/auth/me`（复用 `build_user_payload`）。验证：带登录 token→200，`data.user` 与登录响应 `user` 一致；篡改一位签名的 token→401 `40101`；把 `admin` 置 `status=0`（或 `deleted_at=NOW()`）后旧 token 请求→401 `40101`，测完恢复。
- [x] 3.4 实现 `POST /api/v1/auth/logout`：写 `system_log`（`module='auth'`、`action='auth.logout'`、`user_id`、`ip`、`success=1`）后返回 `{code:0,message:"ok",data:null}`。验证：带 token 调用→200 且 `data=null`，`SELECT module,action,user_id,success FROM system_log WHERE action='auth.logout'` 有 1 行；不带 token→401 `40101` 且不新增日志行。
- [x] 3.5 实现 `POST /api/v1/auth/password`（校验旧密码、新密码 8–32 且不同于旧密码，否则 `40001`；成功 bcrypt 更新 `password_hash`、`must_change_pwd=0`、写 `system_log` `action='auth.password_change'`）。验证（用临时账号 `post-gate` 或改完再改回）：旧密码错→400 `40001`；新密码 `1234567`→400 `40001`；正确改密→200 `data=null`，随后旧密码登录→401、新密码登录→200，`SELECT must_change_pwd FROM user` 为 `0`，`system_log` 新增 `auth.password_change` 一行。

## 4. 集成验收与文档回填

- [x] 4.1 回填 `docs/04-接口契约.md` §2：补 `POST /auth/password` 的请求/响应示例与 8–32 位规则（仅补契约示例，不改既有约定）。验证：`grep -n "oldPassword" docs/04-接口契约.md` 命中示例；文档其他章节无改动。
- [x] 4.2 按 docs/07「验收」7 条逐条用 curl 跑一遍并记录实际输出（登录成功、密码错误、停用 40903、连错 5 次 42301、带 token `/auth/me` 200、无 token 40101、岗位账号 `needSelectStaff=true`）。验证：7 条全部通过，测试期间临时改过的账号状态（`status`、`locked_until`、`deleted_at`、测试密码）全部恢复。
- [x] 4.3 核对交付物：`server/` 仅含 `app/`、`scripts/`、`requirements.txt`、`.env.example`（`.env`、`__pycache__` 不入库），`git status --short` 确认无无关文件。验证：`git status --short` 输出中不含 `server/.env`，含 `server/requirements.txt`。

## Workflow follow-up

- 验收通过并经 review 后归档变更（`/openspec-archive-change`），确认 `openspec/specs/user-auth/spec.md` 生成。
- 更新 `docs/07-进度.md` 中「登录与鉴权（后端）」行与「下一步」。

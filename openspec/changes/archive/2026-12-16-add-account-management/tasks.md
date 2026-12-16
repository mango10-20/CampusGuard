# Tasks

## 1. 后端账号与人员接口

- [x] 1.1 新增 `server/app/schemas/accounts.py`（`UserCreateIn`、`UserUpdateIn`、`UserStatusIn`、`ResetPasswordIn`、`StaffIn`、`StaffStatusIn`，camelCase）；扩展 `app/services/users.py`（`list_users` 追加 `staffName`/`phone`/`roleIds`/`lastLoginAt`/`mustChangePwd`；新增 `list_roles`、`get_user_detail`、`create_user`、`update_user`、`set_user_status`、`reset_user_password`、`delete_user`、`write_account_log` 与校验/唯一性辅助）；扩展 `app/routers/users.py` 增加 `GET /users/{id}`、`POST /users`、`PUT /users/{id}`、`PATCH /users/{id}/status`、`POST /users/{id}/reset-password`、`DELETE /users/{id}`、`GET /roles`；`app/services/logs.py` 的 `ACTION_LABELS` 追加 8 个 `account` 动作（`user.create/update/status/reset_password/delete`、`staff.create/update/status`）。
  - 验证：重启 8000 后 curl（admin token）：`GET /users` 8 条含新字段；`GET /users/{id}` 详情 200、999999 → 404 40401、`post-lab` GET → 403 40301、无 token → 401；`GET /roles` 3 条、`post-lab` → 403；`POST /users` 个人/岗位各建 1 个成功（个人无 areaId、岗位无 staffId、bcrypt 落库、`user_role`、日志）；重复用户名 `admin` → 409 40902；混填（personal 带 areaId / personal 缺 staffId / post 带 staffId / post 缺 areaId）→ 400 40001 中文提示；staff/area 不存在 → 400；`roleIds=[]`/`[999]` → 400；密码 7 位 → 400；岗位到 areaId=2（已有 post-lab）→ 409 40904；`PUT /users/{id}` 改姓名/角色(去重为两个)/staffId 成功且 `username`/`accountType` 不变；岗位改区域到 area 2 → 40904（自身同区域不冲突）；`PATCH status` 停用/启用、自停 admin → 409 40901、非法值 → 400、重新启用岗位冲突 → 409 40904、停用后旧 token `/auth/me` → 401 40101；`POST reset-password` 默认 `Campus@123`、自定义 `NewInit@789`、短密码 → 400、解锁（预置 fail_count=5/locked_until），旧密码登录 401、新密码登录 200 且 `mustChangePwd=true`；`DELETE` 无记录临时账号成功（列表消失、`deleted_at` 非空、`status=0`、登录 40101、重名再建 40902），`admin01` 登录尝试删 `admin` → 409 40901 含「关联记录」，删除当前 `admin01` → 409 40901，999999 → 404，`post-lab` → 403；`GET /logs?module=account` 中文标签命中 8 类动作、无明文密码、失败请求前后 `account` 日志数不变。
- [x] 1.2 扩展 `app/services/staff.py` 与 `app/routers/staff.py`：`GET /staff` 新增 `includeDisabled`（true 需 `account:view`，返回含离职的完整项 `id/name/phone/areaId/areaName/enabled`；默认保持精确 `[{id,name}]` 在岗）；新增 `POST /staff`、`PUT /staff/{id}`、`PATCH /staff/{id}/status`（写 `staff.create/update/status` 日志）。
  - 验证：默认 `GET /staff?areaId=2` 仍 `[{"id":2,"name":"陈明"}]`；`post-lab` 访问 `includeDisabled=true` → 403 40301；admin 访问 `GET /staff?includeDisabled=true` 返回 ≥8 条完整字段（含 `enabled=0` 后可返回）、带 `areaId=2` 过滤正确；`POST /staff` 合法成功（默认 enabled=1）、空名/33 字名/21 位电话/areaId=999999 → 400 40001；`PUT /staff/{id}` 改名/电话/区域成功且 enabled 不变、999999 → 404、`post-lab` → 403；`PATCH /staff/{id}/status {"enabled":0}` 后默认 `GET /staff?areaId=2` 不含该人员、`includeDisabled=true` 仍含且 `enabled=0`，`{"enabled":1}` 恢复；临时停用 staff 1 后查其历史 `GET /events/{有 review 的事件}` 的 `staffName` 仍为「王强」并恢复；非法值 2/`{}` → 400 40001、999999 → 404、`post-lab` → 403 40301；`GET /logs?module=account` 含人员动作中文。
- [x] 1.3 `server/scripts/init_data.py` 追加 `admin01` 定义并更新 docstring；执行两次核对幂等；当新增账号/人员测试完成后清理临时数据，恢复基线（8 账号保留 `admin01`、8 人员启用、所有 `must_change_pwd=0`/`fail_count=0`/`locked_until=NULL`、`account` 测试日志视情况清理）。
  - 验证：`cd server && D:/software/Anaconda3/envs/cg-api/python.exe scripts/init_data.py` 首次输出新增 `admin01`（跳过 7 个）、第二次新增 0 跳过 8 个；`admin01 / Admin@123` 登录 HTTP 200 且 `accountType=personal`、`staffId=1`、`roles=["admin"]`；SQL 查 `user` 8 行且 `admin01` 绑定 `admin` 角色。

## 2. 文档回填

- [x] 2.1 在 `docs/04-接口契约.md` §3 回填：`GET /users` 扩展字段、`GET /users/{id}`、`POST/PUT /users`、`PATCH /users/{id}/status`、`POST /users/{id}/reset-password`（默认 `Campus@123`、返回 `{userId,username,password,mustChangePwd}`、`must_change_pwd=1` 与前端强制改密）、`DELETE /users/{id}`（40901 自删/关联记录）、`GET /roles`、`GET /staff?includeDisabled=true`、`POST/PUT/PATCH /staff` 的请求/响应示例与 40904/40901/40001/40401/40301 约定，以及"账号/人员写操作 `system_log(module='account')` 八类动作"；不改 `schema.sql`、`docs/03`、`docs/05`。
  - 验证：`grep` 核对新增示例与字段、权限与错误码描述完整；`git diff --stat docs/04-接口契约.md` 仅 §3 区域变更（及必要的 §1.2 说明）。

## 3. 前端页面与强制改密

- [x] 3.1 新增 `web/src/api/accounts.js`（账号列表/详情/新增/修改/启停/重置/删除、角色字典、人员管理列表（强制 `includeDisabled: true`）/新增/修改/启停）；`web/src/utils/dict.js` 的 `LOG_ACTION_LABELS` 追加 8 个账号/人员动作中文名（与后端一致）。
- [x] 3.2 新增 `web/src/views/AccountsView.vue`：筛选（关键字/角色/状态/账号类型）+ 查询/重置 + 分页表格；当前账号行“当前账号”标签、状态开关禁用、删除按钮禁用；新增/编辑弹窗（账号类型、用户名、姓名/岗位名、部门、电话、初始密码仅新增、绑定人员/所属区域二选一、角色多选）含前端校验、`el-alert` 展示后端 `message`；状态开关 `PATCH status`、重置密码确认+成功提示初始密码、删除确认+失败保留；空态“暂无账号”/加载失败重试；`web/src/router/index.js` 的 `VIEW_BY_NAME` 增加 `accounts: AccountsView`。
- [x] 3.3 新增 `web/src/views/StaffView.vue`：常驻区域筛选（来自 `GET /areas`）+ 查询/重置；调用 `GET /staff?includeDisabled=true`；表格（姓名/电话/常驻区域“未分配”/在职状态标签/状态开关/编辑）；新增与编辑弹窗（姓名必填、电话、常驻区域含“未分配”）；状态切换 `PATCH enabled` 成功刷新提示/失败回滚；无删除按钮；空态“暂无人员”/失败重试；`VIEW_BY_NAME` 增加 `staff: StaffView`；`MENU_ROUTES` 与侧栏计数保持 11/7/4。
- [x] 3.4 修改 `web/src/router/index.js` 守卫：登录态用户 `auth.user?.mustChangePwd` 为 true 且目标不是 `/password` 时返回 `{ path: '/password', query: { forced: '1' } }`；修改 `web/src/views/PasswordView.vue`：`route.query.forced === '1' || auth.user?.mustChangePwd` 时在表单上方显示 `el-alert type="warning"` 提示「密码已重置，请先修改密码后再继续使用系统」，其余改密/清态/跳转逻辑不变。
  - 验证（3.1–3.4）：`cd web && npm run build` 退出码 0；无控制台语法/模板错误。
- [x] 3.5 构建与路由核对：`npm run build` exit 0；`accounts`/`staff` 已指向真实视图；`MENU_ROUTES` 未改；`post-lab`/`viewer_tmp` 访问 `/accounts`、`/staff` 仍被守卫拦截；`mustChangePwd=false` 的 admin/post 账号导航不受影响。

## 4. 页面验收与回归

- [x] 4.1 编写并运行无头 Edge 脚本（Temp/cg-pw 下 `check_accounts.cjs`，复用 `playwright-core` + 本机 Edge），按 `specs/web-account-management` 逐条验证：
  - 账号页：admin 侧栏 11 项、`/accounts` 列表 8 行无占位、当前账号标记、admin 行开关/删除禁用；筛选状态+类型请求参数与行过滤、角色筛选、重置、mock 分页/空态/500；新增个人账号弹窗字段联动、空提交提示且 0 请求、密码 7 位/角色为空/无绑定人员校验、取消 0 请求、保存请求体断言与列表刷新；新增岗位账号成功与 40904 提示（用已有岗位的区域）；用户名重复 40902 提示；编辑回填、只读用户名/类型、修改保存请求体与列表更新、岗位改到实验楼 40904；状态开关停用/启用请求体与提示、mock 409 回滚；重置密码确认取消/确认成功提示 `Campus@123` 与“首次登录需修改密码”；删除当前账号按钮禁用、普通临时账号删除确认/取消/成功、mock 409 关联提示保留行；空态/失败 mock；
  - 人员页：列表 ≥8 行字段、区域筛选请求带 `includeDisabled=true&areaId=2`、新增人员请求体、编辑、姓名空校验 0 请求、取消 0 请求、状态开关离职/恢复提示与行保留、mock 500 回滚、无删除按钮、空态/500；
  - 强制改密：先通过接口创建临时个人账号 → 管理页重置密码弹窗并确认（或 API 重置）→ 退出后以初始密码登录被守卫带到 `/password?forced=1`、提示条可见 → 直接访问 `/events`、`/dashboard` 仍回 `/password?forced=1` → 页面填写旧/新密码提交成功跳 `/login` 且本地登录态清空 → 新密码登录进 `/dashboard` 不再提示；
  - 权限：admin 侧栏 11 项含账号管理/人员档案；`post-lab` 侧栏 7 项、`viewer_tmp` 4 项且无这两项；两者直接访问 `/accounts`、`/staff` 被拦回 `/dashboard` 并提示无权限；普通 admin 登录不受强制改密影响。
  - 期望：全部 PASS（贴 TOTAL 计数）；临时账号通过 `DELETE /users/{id}` 清理（无业务记录），临时人员/状态用 SQL 恢复。
- [x] 4.2 回归：恢复临时数据后运行 `check_password.cjs`（登录/退出/改密/侧栏 11-7-4）期望 27/27 PASS；`check_statistics.cjs` 期望 25/25 PASS（若因 `admin01` 导致既有脚本候选数量断言变化则记录并仅调整临时脚本断言，不改业务代码）；确认 `admin01` 与 `admin`、6 个岗位账号、8 名人员及事件/任务/规则基线完整，8000 `/docs` 与 5173 首页均 200。

## 5. 收尾

- [x] 5.1 清理临时测试账号/人员与测试数据（保留 `admin01`），恢复账号状态、人员在职、密码与 `must_change_pwd`/`fail_count`/`locked_until` 基线；`npm run build` 通过；`openspec validate add-account-management --strict` 通过；核对 `git status` 交付文件清单；更新 `docs/07-进度.md`（账号/人员/区域管理行=完成待归档、当前阶段、下一步、最近变更）并追加项目日志。
- [x] 5.2 用户 review 后归档：`/openspec-archive-change add-account-management`，同步 delta 生成 `openspec/specs/account-management/spec.md` 与 `openspec/specs/web-account-management/spec.md`，`openspec validate --specs` 通过，变更移入 `archive/YYYY-MM-DD-add-account-management/`，更新 `docs/07-进度.md`。

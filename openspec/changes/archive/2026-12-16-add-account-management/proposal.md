# Proposal

## Why

认证、事件复核、任务闭环、统计日志与摄像头/规则配置六个变更都已归档，主链路可以演示；但账号与人员的管理仍是只读或占位：`GET /users` 只能看列表，`/accounts` 与 `/staff` 还是“该页面将在后续切片实现”，docs/04 §3 定义的账号新增、修改、启停用、重置密码、逻辑删除，以及人员档案的增改与在职/离职均无接口与页面。UC-07（账号管理）、UC-10（人员档案维护）尚未落地，UC-09 里“为区域配置岗位账号”也只能靠初始化脚本；同时 `admin01` 第二个个人账号还没补。没有这块，管理员无法在界面上给新保安亭建岗位账号、给人员办理离职，也无法验证“不能停用/删除当前账号”和“有关联记录只能停用”等约束。本切片补齐账号、角色字典、人员档案的后端接口与 `/accounts`、`/staff` 页面，并让重置密码后的首次登录真正走强制改密。

## What Changes

**后端 `server/`**

- 扩展 `GET /api/v1/users`（`account:view`，仍支持 `keyword`/`role`/`status`/`accountType` 过滤、`page`/`size` 分页默认 20 上限 100、排除逻辑删除、按 `id` 升序、返回 `{items,total,page,size}`）：列表项在原有 `id`、`username`、`realName`、`accountType`、`areaId`、`areaName`、`staffId`、`dept`、`status`、`roles`、`permissions` 基础上追加 `staffName`、`phone`、`roleIds`、`lastLoginAt`、`mustChangePwd`。
- 新增 `GET /api/v1/users/{id}`（`account:view`）：返回账号详情（列表字段 + `createdAt`、`updatedAt`），账号不存在或已逻辑删除返回 40401。
- 新增 `POST /api/v1/users`（`account:manage`）：请求体 `{username, realName, accountType, staffId?, areaId?, dept?, phone?, roleIds:[int], password}`。
  - 个人账号（`personal`）必须传 `staffId` 且不能传 `areaId`；岗位账号（`post`）必须传 `areaId` 且不能传 `staffId`，混填/缺失返回 40001 并指出字段；`staffId`/`areaId` 不存在也返回 40001。
  - `username` 去空白非空且 ≤32，与 `user` 表所有行（含已逻辑删除）重复返回 40902「该用户名已存在」；`realName` 必填 ≤32；`dept` ≤64、`phone` ≤20；`password` 必须 8–32 位；`roleIds` 至少 1 个且每个存在（去重）。
  - 新增的启用岗位账号若其区域已有其他启用未删除的岗位账号，返回 40904「该区域已有岗位账号」（已停用的旧岗位账号不阻止新建）。
  - 创建成功写 `user_role`、写 `system_log`（`module='account'`、`action='user.create'`），初始 `status=1`、`must_change_pwd=0`，返回账号详情。
- 新增 `PUT /api/v1/users/{id}`（`account:manage`）：请求体 `{realName, dept?, phone?, staffId?, areaId?, roleIds}`，可改姓名、部门、电话、绑定人员/所属区域与角色；`username`、`accountType` 不可改；`roleIds` 至少 1 个；账号类型与 `staffId`/`areaId` 的必填互斥同新增；岗位账号的 `areaId` 变更若目标区域已有其他启用岗位账号返回 40904（排除自身）；不存在/已删除 40401；成功写 `user.update` 并返回账号详情。
- 新增 `PATCH /api/v1/users/{id}/status`（`account:manage`）：请求体 `{status: 0|1}`；`status` 非 0/1 返回 40001；账号不存在 40401；停用当前登录账号返回 40901「不能停用当前登录账号」；重新启用岗位账号时若其区域已有其他启用岗位账号返回 40904；成功写 `user.status`，停用立即让已签发 token 在下一次鉴权失效（沿用既有 `get_current_user` 回查），返回账号详情。
- 新增 `POST /api/v1/users/{id}/reset-password`（`account:manage`）：请求体可选 `{password?: string}`（省略或 `null` 时默认 `Campus@123`，传入时须 8–32 位否则 40001）；账号不存在/已删除 40401；成功更新 `password_hash`、置 `must_change_pwd=1`、清零 `fail_count` 与 `locked_until`，写 `user.reset_password`（`detail` 不记录明文密码），返回 `data={userId, username, password, mustChangePwd: true}`。
- 新增 `DELETE /api/v1/users/{id}`（`account:manage`）：账号不存在/已删除 40401；删除当前登录账号返回 40901「不能删除当前登录账号」；账号在 `event_review.reviewer_id`、`disposal_task.assigner_id`/`assignee_id`、`task_progress.operator_id`、`disposal_feedback.submitter_id` 任一存在引用时返回 40901「该账号存在关联记录，无法删除，可改为停用」；否则置 `deleted_at=NOW()`（同时 `status=0`）完成逻辑删除，写 `user.delete`，返回 `data=null`。
- 新增 `GET /api/v1/roles`（`account:view`）：返回角色数组（按 `id` 升序），每项含 `id`、`code`、`name`、`permissions`、`description`。
- 人员接口：
  - `GET /api/v1/staff` 保持既有行为（登录即可、默认只返回 `enabled=1` 的 `{id,name}`、按 `areaId` 过滤）；新增可选 `includeDisabled=true`（需 `account:view`，否则 40301）：返回该区域或全部人员（含离职），每项含 `id`、`name`、`phone`、`areaId`、`areaName`、`enabled`，按 `id` 升序。
  - `POST /api/v1/staff`（`account:manage`）：请求体 `{name, phone?, areaId?}`；`name` 必填 ≤32、`phone` ≤20、`areaId` 可空但非空时必须存在（40001）；新建 `enabled=1`；写 `staff.create`；返回人员项。
  - `PUT /api/v1/staff/{id}`（`account:manage`）：请求体 `{name, phone?, areaId?}`，改姓名/电话/常驻区域，不改在职状态；不存在 40401；写 `staff.update`；返回人员项。
  - `PATCH /api/v1/staff/{id}/status`（`account:manage`）：请求体 `{enabled: 0|1}`；不存在 40401；值非法 40001；成功写 `staff.status`，置离职后不再出现在默认 `GET /staff` 选人结果，历史记录仍可按 `staff_id` 显示姓名；返回人员项。不提供删除人员端点。
- `app/services/logs.py` 的 `ACTION_LABELS` 追加 8 个 `account` 模块动作中文名：`user.create` 新增账号、`user.update` 修改账号、`user.status` 启用/停用账号、`user.reset_password` 重置密码、`user.delete` 删除账号、`staff.create` 新增人员、`staff.update` 修改人员、`staff.status` 启用/停用人员。
- 新增 `app/schemas/accounts.py`；扩展 `app/services/users.py`、`app/services/staff.py`、`app/routers/users.py`、`app/routers/staff.py`；`app/main.py` 注册 `/roles` 路由；不新增第三方依赖、不改表结构。
- `server/scripts/init_data.py` 追加第二个个人管理员账号 `admin01`（`realName="张伟"`、`accountType=personal`、`staffId=1`、`dept="保卫处 · 信息科"`、`role=admin`、密码 `Admin@123`），幂等跳过已存在；首次运行后登录账号共 8 个。

**前端 `web/`**

- 新增 `api/accounts.js`：账号列表/详情/新增/修改/启停/重置密码/删除、`GET /roles`、人员管理列表（`includeDisabled=true`）/新增/修改/启停的请求函数。
- `/accounts` 由占位视图替换为真实“账号管理”页（`AccountsView.vue`）：
  - 筛选：关键字、角色（来自 `/roles`）、状态（全部/启用/停用）、账号类型（全部/个人账号/岗位账号）、查询、重置；分页表格（`page`/`size=20`）展示用户名、姓名/岗位名、类型标签、部门、联系电话、绑定人员或所属区域、角色、状态、最近登录；当前登录账号行标注“当前账号”；空态“暂无账号”、加载失败含重试。
  - 顶栏“新增账号”弹窗：账号类型单选（个人账号/岗位账号）、用户名、姓名/岗位名、部门、联系电话、初始密码（仅新增，掩码输入，8–32 位）、角色多选（至少 1 个）、个人账号显示绑定人员下拉、岗位账号显示所属区域下拉（区域列表复用 `GET /areas`）；前端校验必填/长度/角色至少一个/初始密码 8–32，校验失败不发请求；类型切换清空并隐藏另一类字段；提交失败在弹窗 `el-alert` 展示后端 `message`（含 40902/40904），成功后关闭并刷新列表。
  - “编辑”弹窗：账号类型与用户名只读，可改姓名/部门/电话/角色，个人账号绑定人员、岗位账号所属区域；校验同新增（无密码字段）；`PUT` 成功后刷新；失败展示 `message`。
  - 状态列开关（`account:manage` 才可操作；当前账号开关禁用）：请求 `PATCH /users/{id}/status`，请求体 `{"status": 0|1}`；成功更新并提示“已启用/已停用”，失败回滚并展示 `message`（如“不能停用当前登录账号”“该区域已有岗位账号”）。
  - “重置密码”按钮：确认框（提示重置为默认初始密码并需首次登录改密）→ `POST /users/{id}/reset-password`，成功提示返回的初始密码并注明首次登录需修改；失败展示 `message`。“删除”按钮：当前账号禁用；其余确认后调 `DELETE /users/{id}`，40901 关联记录提示展示在页面并保留该行；成功移除并刷新。无 `account:manage`（当前仅 admin 角色拥有）时不显示新增/编辑/重置/删除按钮且开关禁用。
- `/staff` 由占位视图替换为真实“人员档案”页（`StaffView.vue`）：
  - 筛选：常驻区域下拉（全部 + 区域列表，来自 `GET /areas`）；列表调用 `GET /staff?includeDisabled=true`（可带 `areaId`），展示姓名、联系电话、常驻区域（空显示“未分配”）、在职状态标签（在职/离职）、操作；空态“暂无人员”、加载失败含重试。
  - 顶栏“新增人员”弹窗与“编辑”弹窗：姓名（必填 ≤32）、联系电话（≤20）、常驻区域（含“未分配”选项）；校验失败不发请求；成功刷新并提示，失败在弹窗展示 `message`。
  - 在职状态开关/按钮（`account:manage`）：请求 `PATCH /staff/{id}/status`，请求体 `{"enabled": 0|1}`，成功刷新并提示“已设为在职/已设为离职”，失败回滚并展示 `message`；页面说明离职人员不会出现在选人下拉、历史记录仍保留姓名；不提供删除按钮。
  - `router/index.js` 的 `VIEW_BY_NAME` 增加 `accounts`、`staff`；`MENU_ROUTES` 与侧栏计数不变（admin 11、guard 7、viewer 4）；`guard`/`viewer` 访问 `/staff`、`/accounts` 仍由守卫拦回 `/dashboard`。
- 重置密码后首次登录强制改密（仅当 `user.mustChangePwd=true` 时生效，不影响现有 `admin`/`post-*` 账号）：
  - `router/index.js` 守卫在刷新/登录后如果 `auth.user.mustChangePwd` 为 `true` 且目标不是 `/password`，重定向到 `/password?forced=1`；`/password` 自身放行。
  - `PasswordView.vue` 在 `forced=1` 或 `mustChangePwd=true` 时在表单上方显示提示条“密码已重置或首次登录，请先修改密码后再继续使用系统”；改密成功的既有流程（清登录态跳 `/login`）不变，重新登录后 `mustChangePwd=false` 可正常进入目标页。
- `utils/dict.js` 的 `LOG_ACTION_LABELS` 追加上述 8 个账号/人员动作中文名；复用现有 `ACCOUNT_TYPE_LABELS`、`ROLE_LABELS`、`roleNames`。

**不在本切片**

- 角色新增/编辑/删除与权限点配置（`/roles` 只读字典）；账号解锁专用端点（通过重置密码清零锁定）；人员删除端点（离职用 `enabled=0`）。
- 不存在关联记录校验扩展到 `system_log` 之外的更多业务表（按 design 列出的四类业务引用为准）；`admin01` 的独立演示数据脚本（仅加入 `init_data.py`）。
- 历史事件页 `/history`、检测服务（方案 C 合成序列 + `/infer/events`）、WebSocket、反馈附件上传；摄像头/规则页面与统计日志页面逻辑不变。

## Capabilities

### New Capabilities

- `account-management`: 账号与人员管理的后端可验证行为：账号列表扩展与详情、账号新增/修改/启停/重置密码/逻辑删除、角色字典、人员档案增改与在职/离职、`admin01` 初始化、权限边界、错误码与操作日志。
- `web-account-management`: 账号管理页、人员档案页与重置密码后强制改密的前端可验证行为，含筛选分页、两类账号表单校验、自保护禁用、错误提示与只读角色边界。

### Modified Capabilities

（无。既有 `user-auth` 登录/鉴权/改密与停用失效行为不变；`web-login`、`web-shell` 的现有场景使用 `mustChangePwd=false` 的账号，新增的 `mustChangePwd=true` 重定向作为 `web-account-management` 的新行为补充，不修改其既有 Requirement；`task-dispatch` 的 `GET /users` 列表数据结构保持向下兼容并只追加字段；`event-review` 的默认 `GET /staff` 仍只返回在岗 `{id,name}`。）

## Impact

- 代码：`server/app/schemas/accounts.py`（新增）、`server/app/services/users.py`、`server/app/services/staff.py`、`server/app/routers/users.py`、`server/app/routers/staff.py`、`server/app/routers/roles.py` 或并入现有 router（新增/扩展）、`server/app/services/logs.py`、`server/app/main.py`、`server/scripts/init_data.py`；`web/src/api/accounts.js`（新增）、`web/src/api/users.js`/`web/src/api/staff.js`（如需保持兼容复用）、`web/src/views/{AccountsView,StaffView}.vue`（新增）、`web/src/views/PasswordView.vue`、`web/src/router/index.js`、`web/src/utils/dict.js`。
- 接口：实现 docs/04 §3 的账号 8 个端点、`/roles` 1 个、人员 4 个端点并扩展 `GET /users` 字段与 `GET /staff` 可选参数；docs/04 §3 未给出详情/更新/状态/重置/删除/人员写接口的请求与响应示例，由 design 定义，apply 收尾回填 docs/04 §3 示例、错误码约定（40904、40901 自保护/关联记录、重置默认密码与强制改密）与 `GET /staff includeDisabled` 说明。
- 数据库：**不改表结构**，`schema.sql`、`docs/03`、`docs/05` 无需同步；使用现有 `user`、`user_role`、`role`、`staff`、`area`、`system_log` 及四类关联记录表。`init_data.py` 新增 `admin01` 属演示账号数据。
- 文档与课程：`docs/04` §3 回填；`docs/06` 账号/人员验收目标（§4 第 116–118 行）对应满足；`docs/07` 更新进度；覆盖课程规约 UC-07（账号管理）、UC-10（人员档案维护）以及 UC-09 中“在账号管理中为区域新增岗位账号”的步骤。
- **待 review 确认的假设**：
  1. `POST /users/{id}/reset-password` 省略 `password` 时使用默认初始密码 `Campus@123`，并返回 `data.password` 供管理员告知；重置同时清零 `fail_count`、`locked_until` 并置 `must_change_pwd=1`；登录成功但 `mustChangePwd=true` 的用户由前端路由守卫强制进入 `/password?forced=1` 后才能访问其他页面。
  2. 不强制 `staff_id` 在个人账号间唯一（docs/04 示例中 `admin01` 与 `admin` 均绑定 `staffId=1`），按“一人一号”只约束用户名唯一；`admin01` 加到 `init_data.py`（`admin`/`Admin@123` 同款密码、`admin` 角色）。
  3. 岗位账号同区域唯一只约束“启用且未删除”的岗位账号：新增、修改所属区域、重新启用时均检查，重复返回 40904；普通停用账号不阻碍新建。
  4. 自保护与删除约束：停用/删除当前登录账号返回 40901；删除有关联记录账号的判据限定为 `event_review.reviewer_id`、`disposal_task.assigner_id`/`assignee_id`、`task_progress.operator_id`、`disposal_feedback.submitter_id` 任一引用；不把 `system_log` 计为关联记录（日志保留账号行）。
  5. `GET /staff` 默认响应仍严格为 `[{id,name}]`（仅 enabled=1）以兼容既有选人场景；人员管理页使用 `includeDisabled=true`（要求 `account:view`）获取含离职的完整字段列表。
  6. 账号与人员的所有写操作写 `system_log`（`module='account'`，动作与中文名见上）；日志`detail` 不记录密码明文/哈希；`/roles` 只读，不提供角色维护；人员不提供删除，仅 `enabled=0`。

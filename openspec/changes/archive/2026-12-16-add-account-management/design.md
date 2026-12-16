# Design

## Context

- 后端已有：FastAPI 路由与统一 `{code,message,data}`、`get_current_user`/`require_permissions`（`app/core/deps.py`）、`User`/`Role`/`UserRole`/`Staff`/`Area`/`SystemLog` 模型；只读 `GET /users`（`services/users.py`、`routers/users.py`）与 `GET /staff`（`services/staff.py`、`routers/staff.py`）；`system_log` 已有 `auth/event/task/camera` 模块，`services/logs.py` 的 `MODULE_LABELS` 已含 `account='账号管理'`，`ACTION_LABELS` 尚无账号/人员动作；`scripts/init_data.py` 创建 `admin` + 6 个 `post-*` 账号（共 7 个）；种子 `staff` 8 人（区域 1: 王强、吴磊；2: 陈明；3: 刘洋；4: 赵敏；5: 孙浩、郑凯；6: 周涛），`area` 6 个、`role` 3 个（`admin` 全部权限、`guard`、`viewer`）。
- 现有 `GET /users` 列表项：`id`、`username`、`realName`、`accountType`、`areaId`、`areaName`、`staffId`、`dept`、`status`、`roles`（角色码数组，按角色 id 升序）、`permissions`；`GET /staff` 默认仅返回启用人员 `[{id,name}]`（任务选人弹窗与复核选人使用）；`GET /staff` 现有权限为“登录即可”。
- 前端已有：`MENU_ROUTES` 含 `/accounts`（`account:view`）与 `/staff`（`account:view`），均指向 `PlaceholderView`；`auth.login/fetchMe` 会保存/刷新 `user`（含 `mustChangePwd`）；`LoginView` 登录成功后 `markBootstrapped()` 并跳 `redirect || /dashboard`；`PasswordView` 已有修改密码表单与成功清态跳 `/login`；`router/index.js` 守卫顺序：`public` → `isLoggedIn` → 首次 `fetchMe` → 权限点检查；`utils/dict.js` 有 `ACCOUNT_TYPE_LABELS`、`ROLE_LABELS`、`roleNames`、`LOG_ACTION_LABELS`；`api/users.js` 有 `listUsers`、`api/staff.js` 有 `listStaff`、`api/config.js` 有 `listAreas`（可复用取区域下拉）。
- 行为契约见 `specs/account-management`、`specs/web-account-management`；接口清单见 docs/04 §3，状态定义见 docs/05 §3，字段定义见 docs/03 §1。

## Goals / Non-Goals

**Goals**
- 补齐账号管理 8 个端点（含既有列表扩展与详情）、角色字典、人员档案 4 个端点，字段/校验/错误码与 docs/04 §3、UC-07、UC-10 一致；写操作全部记录 `account` 模块日志且不含密码。
- 前端把 `/accounts`、`/staff` 从占位换成真实页面，支持两类账号表单、校验、状态切换、重置密码、删除与错误提示；`mustChangePwd=true` 时强制进入 `/password?forced=1`。
- `init_data.py` 幂等补 `admin01`；菜单与侧栏计数不变（11/7/4）。

**Non-Goals**
- 角色 CRUD/权限点编辑；人员删除；账号解锁专用端点；角色变更保护/最后一个管理员保护（仅按 docs 实现“不能停用/删除当前账号”与“有关联记录不能删”）；历史事件页、检测服务、WebSocket、附件上传。

## Decisions

### D1 后端模块划分

- 新增 `app/schemas/accounts.py`：`UserCreateIn`（`username`、`real_name`、`account_type`、`staff_id`、`area_id`、`dept`、`phone`、`role_ids`、`password` 默认空/None）、`UserUpdateIn`（`real_name`、`dept`、`phone`、`staff_id`、`area_id`、`role_ids`）、`UserStatusIn`（`status: int`）、`ResetPasswordIn`（`password: str | None = None`）、`StaffIn`（`name`、`phone`、`area_id`）、`StaffStatusIn`（`enabled: int`），均继承 `app.schemas.events.CamelModel`（camelCase 别名）。
- 扩展 `app/services/users.py`：保留并扩展 `list_users`；新增 `get_user_detail`、`list_roles`、`create_user`、`update_user`、`set_user_status`、`reset_user_password`、`delete_user` 与内部校验/序列化/CAS 辅助；导出 `write_account_log(db, *, user_id, action, target_type, target_id, detail, ip)` 供 staff 复用（`services/staff.py` 导入，避免循环依赖）。
- 扩展 `app/services/staff.py`：保留 `list_staff`（默认选人行为不动）；新增 `list_staff_manage`、`create_staff`、`update_staff`、`set_staff_status`。
- 扩展 `app/routers/users.py`：增加 `GET /users/{user_id}`、`POST /users`、`PUT /users/{user_id}`、`PATCH /users/{user_id}/status`、`POST /users/{user_id}/reset-password`、`DELETE /users/{user_id}`、`GET /roles`（`/roles` 放在同一 router，`main.py` 无需新增 include；如单独文件则注册）。Python 路由匹配上 `/users/{user_id}`（int）与静态 `/users` 无冲突；声明顺序把静态/`/roles` 放前即可。
- 扩展 `app/routers/staff.py`：`GET /staff` 增加 `includeDisabled` 查询与权限判断；新增 `POST /staff`、`PUT /staff/{id}`、`PATCH /staff/{id}/status`。
- `app/services/logs.py` 的 `ACTION_LABELS` 追加 8 项（key 与中文见 D5）。

### D2 账号序列化与列表扩展

- `_serialize_user(db, user, *, detail: bool)`：
  - 角色：`select(Role.id, Role.code, Role.permissions).join(UserRole...).where(UserRole.user_id==user.id).order_by(Role.id)` → `roles`（code 列表）、`roleIds`（id 列表）、`permissions`（合并去重保序）；
  - `staffName`：`user.staff_id` 非空时取 `Staff.name`；`areaName`：`user.area_id` 非空时取 `Area.name`；岗位账号 `staffId` 按库中值返回（库中为 NULL）。
  - 公共字段：`id`、`username`、`realName`、`accountType`、`areaId`、`areaName`、`staffId`、`staffName`、`dept`、`phone`（追加）、`status`、`roles`、`roleIds`、`permissions`、`lastLoginAt`（`to_local_iso`）、`mustChangePwd`（bool）；`detail=True` 时追加 `createdAt`、`updatedAt`。
- `list_users` 过滤/分页/排序保持现状（仅未删除、keyword 匹配用户名/姓名、role/status/accountType、size 1..100、默认 20、按 id 升序），查询后批量取角色与 area/staff 名称（避免 N+1；角色权限仍使用 `get_user_permissions` 或从角色结果合并，两者一致）；返回项即上述 list 序列化。
- `get_user_detail(db, user_id)`：`User.deleted_at.is_(None)`，否则 `AppError(40401,"资源不存在",404)`。
- `list_roles(db)`：全部 `Role` 按 id 升序，项 `{id, code, name, permissions, description}`。

### D3 账号写接口校验与事务

- 公共校验（返回 strip 后的值，失败抛 `AppError(40001, "参数校验失败：" + 具体原因, 400)`）：
  - 用户名（仅新增）：空白 → `用户名不能为空`；长度 >32 → `用户名最长为 32 个字符`；与 `User` 任意行（含已删除）同名 → `AppError(40902, "该用户名已存在", 409)`。
  - `realName`：空白 → `姓名或岗位名不能为空`；>32 → `姓名或岗位名最长为 32 个字符`。
  - `dept`：strip 空转 `None`；>64 → `部门最长为 64 个字符`；`phone`：strip 空转 `None`；>20 → `联系电话最长为 20 个字符`。
  - 密码：`len(value)` 不 strip 去判断空白？按字符串长度 8–32；空白全空格视为不合法：`if not pwd or not 8 <= len(pwd) <= 32 or not pwd.strip(): 初始密码长度需为 8–32 个字符`（重置用“新密码长度需为 8–32 个字符”）。
  - 账号类型字段互斥：`accountType=="personal"`：`staffId is None` → `个人账号必须绑定人员`；`areaId is not None` → `个人账号不能指定区域`；`Staff` 必须存在否则 `绑定人员不存在`。`accountType=="post"`：`areaId is None` → `岗位账号必须指定区域`；`staffId is not None` → `岗位账号不能绑定人员`；`Area` 必须存在否则 `所属区域不存在`。`accountType` 其他值 → `账号类型不合法`。
  - 角色：`roleIds` 去重（保序）；为空 → `角色不能为空`；查询存在的 `Role.id` 集合，缺失任一 → `角色不存在`。
- 岗位区域唯一 `_assert_post_area_free(db, area_id, exclude_user_id=None)`：查询 `User` 中 `account_type='post'`、`area_id==area_id`、`status==1`、`deleted_at is None` 且 `id != exclude` 是否存在，存在则 `AppError(40904, "该区域已有岗位账号", 409)`。调用时机：新增岗位账号（新账号启用）；`PUT` 修改启用的岗位账号（`user.status==1` 且其 `area_id` 变更后；对停用账号不校验）；`PATCH status` 把岗位账号启用时（`area_id` 非空）。
- `create_user`：校验全部字段 → 按类型构造 `User(username, password_hash=hash_password(password), real_name, account_type, area_id, staff_id, dept, phone, status=1, must_change_pwd=0, fail_count=0)` → `flush()` → 写 `UserRole` 行 → `write_account_log(action="user.create", target_type="user", target_id=str(user.id), detail={"username":..., "accountType":..., "roleIds": [...]})` → `commit()` → 返回 `_serialize_user(detail=True)`。
- `update_user(db, current_user, user_id, payload, ip)`：取未删除 `User` 否则 40401；字段校验（personal/post 的 `staffId` 必填、`areaId` 必空；post 的 `areaId` 必填、`staffId` 必空；角色同新增）；对 `post` 且 `user.status==1` 执行 `_assert_post_area_free(exclude=user.id)`；写入 `real_name/dept/phone` 及类型对应 `staff_id/area_id`（另一列显式置 `None`）；`db.execute(delete(UserRole).where(UserRole.user_id==user.id))` 后重新插入去重后的角色行（按传入顺序）；写 `user.update` 日志；`commit()`；返回详情。`username`/`account_type` 不接收（Pydantic 忽略多余字段），因此 Pydantic model 不包含这两字段；文档注明不可改。
- `set_user_status(db, current_user, user_id, payload, ip)`：`payload.status not in (0,1)` → 40001 `账号状态只能为 0 或 1`；取未删除 user 否则 40401；`status==0 and user.id==current_user.id` → `AppError(40901,"不能停用当前登录账号",409)`；`status==1 and user.account_type=="post" and user.area_id is not None` → `_assert_post_area_free(exclude=user.id)`；置 `user.status`；写 `user.status` 日志 `{"username":..., "status":...}`；`commit()`；返回详情。停用后 token 失效由既有 `get_current_user` 回查保证。
- `reset_user_password(db, current_user, user_id, payload, ip)`：取未删除 user 否则 40401；`password = payload.password if payload and payload.password is not None else DEFAULT_RESET_PASSWORD("Campus@123")`；若显式传入则校验 `len 8–32` 且非全空白（“新密码长度需为 8–32 个字符”）；置 `password_hash=hash_password(password)`、`must_change_pwd=1`、`fail_count=0`、`locked_until=None`；写 `user.reset_password` 日志 `{"username":..., "mustChangePwd": True}`（不写任何密码）；`commit()`；返回 `{"userId": user.id, "username": user.username, "password": password, "mustChangePwd": True}`。
- `delete_user(db, current_user, user_id, ip)`：取未删除 user 否则 40401；`user.id == current_user.id` → `AppError(40901,"不能删除当前登录账号",409)`；关联存在判定（`or_` 组合四个 `exists()`）：
  - `select(EventReview.id).where(EventReview.reviewer_id==user.id).exists()`；
  - `select(DisposalTask.id).where(or_(DisposalTask.assigner_id==user.id, DisposalTask.assignee_id==user.id)).exists()`；
  - `select(TaskProgress.id).where(TaskProgress.operator_id==user.id).exists()`；
  - `select(DisposalFeedback.id).where(DisposalFeedback.submitter_id==user.id).exists()`；
  任一为真 → `AppError(40901,"该账号存在关联记录，无法删除，可改为停用",409)`；否则 `user.deleted_at=datetime.now(); user.status=0`；写 `user.delete` 日志 `{"username":...}`；`commit()`；返回 `None`。
- 日志统一通过 `write_account_log` 写 `SystemLog(module="account", success=1, user_id=操作人 id, target_type="user"/"staff", target_id=str(id), detail=dict, ip=ip)`；全部校验在任何写入前完成，失败请求不落日志，异常时事务回滚。

### D4 人员接口

- `list_staff`（默认，保持既有）：登录即可，条件 `Staff.enabled==1` + 可选 `area_id`，按 id 升序，返回精确 `[{"id":..., "name":...}]`（不改字段，兼容 event-review 规范与选人弹窗）。
- `list_staff_manage(db, area_id=None)`（扩展）：`select(Staff).order_by(Staff.id)` + 可选 `area_id` 过滤（全部含停用）；批量取 `Area` 名称；项 `{id, name, phone, areaId, areaName, enabled}`。路由 `GET /staff`：`include_disabled: bool = Query(default=False, alias="includeDisabled")`；为 true 时在 router 内用 `get_user_permissions(db, current_user.id)` 检查 `account:view`，缺失抛 `AppError(40301,"无该操作权限",403)`，然后 `ok(list_staff_manage(db, area_id))`；为 false 时走既有 `list_staff`。
- 写校验 `_validate_staff_fields`：`name` strip 非空、≤32 → `姓名不能为空` / `姓名最长为 32 个字符`；`phone` strip 空→None、≤20 → `联系电话最长为 20 个字符`；`areaId` 非空时 `Area` 必须存在 → `所属区域不存在`；`Staff` 不存在（PUT/PATCH）→ 40401。
- `create_staff`：校验 → `Staff(name, phone, area_id, enabled=1)` → flush → 写 `staff.create` 日志 `{"name":...}` → commit → 返回人员项（带 `areaName`）。
- `update_staff`：取 Staff 否则 40401 → 校验 → 改 `name/phone/area_id`（`enabled` 不变）→ 写 `staff.update` 日志 `{"name":...}` → commit → 返回项。
- `set_staff_status`：`enabled not in (0,1)` → 40001 `人员状态只能为 0 或 1`；取 Staff 否则 40401；置 `enabled`；写 `staff.status` 日志 `{"name":..., "enabled":...}`；commit；返回项。不提供删除。
- 离职人员历史姓名保留依赖既有查询按 `staff_id` 联表 `Staff.name`（不筛 enabled）；`GET /staff` 默认/finish 选人仅 `enabled=1`，与 docs/05 与既有 `resolve_staff_id` 校验一致。

### D5 日志标签与初始化脚本

- `app/services/logs.py` `ACTION_LABELS` 追加：
  - `"user.create": "新增账号"`、`"user.update": "修改账号"`、`"user.status": "启用/停用账号"`、`"user.reset_password": "重置密码"`、`"user.delete": "删除账号"`；
  - `"staff.create": "新增人员"`、`"staff.update": "修改人员"`、`"staff.status": "启用/停用人员"`。
  （既有 `MODULE_LABELS["account"]="账号管理"` 已存在。）
- `web/src/utils/dict.js` `Object.assign(LOG_ACTION_LABELS, {...})` 同步 8 项中文。
- `server/scripts/init_data.py`：`definitions` 追加：
  ```python
  {"username": "admin01", "password": ADMIN_PASSWORD, "real_name": "张伟",
   "account_type": "personal", "area_id": None, "staff_id": 1,
   "dept": "保卫处 · 信息科", "role_code": "admin"}
  ```
  放在 `admin` 之后、岗位账号之前；更新模块 docstring 为“admin + admin01 + 6 个岗位账号”。脚本首次在已有库运行只新增 `admin01`（输出 1 个新增），再次运行全部跳过。不加 `staff_id` 唯一约束（`admin` 与 `admin01` 均绑定 1 号张伟，与 docs/04 §3 示例一致）。

### D6 前端账号管理页 `AccountsView.vue`

- 新增 `web/src/api/accounts.js`：
  - `listAccounts(params)`（`GET /users`）、`getAccount(id)`、`createAccount(payload)`、`updateAccount(id, payload)`、`updateAccountStatus(id, status)`（`PATCH /users/{id}/status`，`data:{status}`）、`resetAccountPassword(id, payload = {})`（`POST /users/{id}/reset-password`，`data: payload`）、`deleteAccount(id)`、`listRoles()`（`GET /roles`）、`listStaffManage(params)`（`GET /staff`，强制合并 `includeDisabled: true`）、`createStaff(payload)`、`updateStaff(id, payload)`、`updateStaffStatus(id, enabled)`（`PATCH /staff/{id}/status`，`data:{enabled}`）。
- 页面状态：`filters={keyword:'',role:'',status:'',accountType:''}`、`page=1`、`size=20`、`total`、`items`、`loading`、`errorMessage`；`roles`、`staffOptions`（来自 `listStaffManage()` 全部含离职，选项文案 `姓名（区域名）`，离职附“ · 已离职”）、`areas`（复用 `api/config.js` 的 `listAreas()`）。`onMounted` 并发加载列表与三个下拉字典，字典加载失败置空并允许重试（不阻塞列表）。
- `buildParams`：`{page,size}` + 非空 `keyword`(trim)/`role`/`status`(number)/`accountType`。查询重置 `page=1`；`handleReset` 清空筛选并 `page=1`。分页 `el-pagination` 绑定 `current-page`、`page-size=20`，`total`，`layout="total, prev, pager, next"`，`@current-change` 设 `page` 并重载。
- 表格列：`username`、`realName`、类型 `el-tag`（`personal`「个人账号」primary/info、`post`「岗位账号」warning）、`dept || '-'`、`phone || '-'`、绑定信息列（个人：`staffName || '-'`；岗位：`areaName || '未配置'`）、角色（`roleNames(row.roles)`）、状态开关列、最近登录（`formatDateTime(row.lastLoginAt)`），操作列（`编辑`、`重置密码`、`删除`）。当前账号行：`row.id === auth.user?.id`，用户名旁加 `<el-tag size="small">当前账号</el-tag>`；状态开关 `:disabled="!canManage || isSelf(row) || togglingId===row.id"`；删除按钮 `:disabled="isSelf(row)"`。
- 状态开关：`:model-value="row.status === 1"` + `@change="(val)=>handleStatus(row,val)"`；成功 `row.status = updated.status`、`ElMessage.success(target===1?'已启用':'已停用')`；失败 `ElMessage.error(e?.message||'操作失败')`，因为受控开关不改 `row.status` 自动回滚。
- 重置密码：`ElMessageBox.confirm('将重置为默认初始密码并需要首次登录修改密码，确定继续？','重置密码')` → `resetAccountPassword(row.id)` → `ElMessage.success(\`密码已重置为 ${res.password}，首次登录需修改密码\`)`；失败 `ElMessage.error(e.message)`。
- 删除：确认框 → `deleteAccount` → 成功 `ElMessage.success('删除成功')` 并重载；失败 `ElMessage.error(e.message)`（40901 的关联提示直接展示）。
- 新增/编辑弹窗：
  - 表单 `reactive({ accountType:'personal', username:'', realName:'', dept:'', phone:'', password:'', staffId:null, areaId:null, roleIds:[] })`，`editingId`、`dialogTitle`、`submitting`、`formError`；`formRef`。
  - 规则（`computed`，随类型变化）：`username`（required、max32，仅新增渲染表单项）、`realName`（required、max32）、`dept`（max64）、`phone`（max20）、`password`（仅新增：required + 8–32 自定义 validator）、`staffId`（`v-if personal` required change 触发，`message:'请选择绑定人员'`）、`areaId`（`v-if post` required，`message:'请选择所属区域'`）、`roleIds`（type array required min 1 `请至少选择一个角色`）。
  - 账号类型 `el-radio-group`（`:disabled="Boolean(editingId)"`），切换时清空另一类字段（`staffId`/`areaId`）并 `clearValidate`；用户名 `:disabled="Boolean(editingId)"`；`password` 仅新增（`type="password" show-password`）；角色 `el-checkbox-group` 渲染 `roles`（`label` 显示 `r.name`，值 `r.id`）；个人绑定人员下拉 `el-select` 选项来自 `staffOptions`（value id，label `name` + 区域名）；岗位所属区域下拉来自 `areas`（value id，label `name`）。
  - `openCreate` 重置全部；`openEdit(row)` 回填 `username/accountType/realName/dept/phone/staffId/areaId/roleIds:[...row.roleIds]`（`roleIds` 若旧列表缺省则由 `roles` 代码映射？列表已返回 `roleIds`）。
  - `submitForm`：`el-form.validate()` 失败直接返回（不发请求）；构造 payload：`{ realName: trim, dept: trim||null, phone: trim||null, roleIds: [...form.roleIds], ...(personal ? { staffId: form.staffId } : { areaId: form.areaId }) }`，新增再加 `username`、`accountType`、`password`；编辑调用 `updateAccount(editingId, payload)`，新增调 `createAccount({...payload, username, accountType:'personal'|'post'})`；成功关闭、`ElMessage.success('保存成功')`、重载列表；失败 `formError = e?.message` 在弹窗顶部 `el-alert` 展示（40902/40904 原样）。
  - 弹窗 footer 取消仅关闭，不发请求。

### D7 前端人员档案页 `StaffView.vue`

- 页面状态：`filters={areaId:''}`、`items`、`areas`、`loading`、`errorMessage`、`togglingId`、弹窗状态。`buildParams`：`{includeDisabled: true, ...(filters.areaId !== '' ? {areaId: filters.areaId} : {})}`；列表 `listStaffManage(params)`；`onMounted` 加载 `areas`（失败不影响列表，只显示空选项）与列表。区域筛选下拉“全部”+ 区域名，`@change` 或“查询/重置”按钮触发重载（提供查询与重置更符合其他页面风格；重置清空 `areaId`）。
- 表格列：姓名、联系电话（`phone || '-'`）、常驻区域（`areaName || '未分配'`）、在职状态标签（`enabled===1` 绿色“在职”，否则灰色“离职”）、操作列：状态开关（`:model-value="row.enabled===1"`，`:disabled="!canManage || togglingId===row.id"`，`@change` 调 `updateStaffStatus(row.id, target)`；成功 `row.enabled = res.enabled`，`ElMessage.success(target===1?'已设为在职':'已设为离职')`；失败 `ElMessage.error(msg)` 且开关因受控保持原状态）+ `编辑` 按钮；无删除按钮。页面副标题说明“离职人员不会出现在选人下拉，历史记录仍保留姓名”。
- 弹窗：字段姓名（required、max32，消息 `请输入姓名`）、联系电话（max20）、常驻区域下拉（选项 `[{value:0,label:'未分配'}, ...areas]`）；`submitForm` validate 后 payload `{name:trim, phone:trim||null, areaId: form.areaId === 0 ? null : form.areaId}`；新增 `createStaff` / 编辑 `updateStaff(editingId,payload)`；成功关闭并重载，失败 `formError` 在弹窗 `el-alert` 展示。
- `/accounts`、`/staff` 在 `router/index.js` 的 `VIEW_BY_NAME` 注册；`MENU_ROUTES` 不变。

### D8 强制改密守卫与 `PasswordView`

- `router/index.js` 守卫：在确保 `bootstrapped`（或刚登录标记）后、权限点检查前加入：
  ```js
  if (auth.user?.mustChangePwd && to.path !== '/password') {
    return { path: '/password', query: { forced: '1' } }
  }
  ```
  `public` 的 `/login` 分支优先级保持（已登录访问 /login 先回 `/dashboard`，下一次导航命中本分支进入 `/password?forced=1`）。
- `LoginView` 不改：登录成功后仍 `router.replace(redirect || '/dashboard')`，由守卫把 `mustChangePwd=true` 账号导向 `/password?forced=1`；无 `mustChangePwd` 的账号行为与既有测试完全一致。
- `PasswordView.vue`：读取 `useRoute().query.forced === '1' || auth.user?.mustChangePwd` 作为 `forcedHint`，为 true 时在表单上方显示 `el-alert type="warning" :closable="false" title="密码已重置，请先修改密码后再继续使用系统"`；其他逻辑不变（改密成功 `ElMessage.success` → `auth.clear()` → `router.replace('/login')`）。

### D9 验证方式

- 后端（先重启 8000 服务加载新路由，`python scripts/init_data.py` 生成 `admin01`）：
  - 执行 `init_data.py` 两次验证 `admin01` 首次新增/二次跳过、`admin01/Admin@123` 登录成功角色 admin、staffId=1；
  - `GET /users` 列表（8 个账号）含新增字段，`GET /users/{id}`、`GET /roles`、权限 401/403/404；`GET /staff` 默认响应仍严格 `[{id,name}]`，`includeDisabled=true` 返回完整字段且 `post-lab` 403；
  - `POST /users` 个人/岗位两种合法创建、重复 40902（含已删除用户重名）、字段混填/缺 staff/area/空角色/角色不存在/密码过短/区域不存在等 40001、同区域启用岗位 40904、停用旧岗位后新建成功（及再启用旧账号 40904）；
  - `PUT /users/{id}` 修改资料/角色/绑定人员与区域、跨区冲突 40904、不可改 username/account_type、404/403/400；`PATCH status` 启停、自停 40901、非法值 40001、重新启用冲突 40904、停用后旧 token 40101；`POST reset-password` 默认 `Campus@123`/自定义/短密码 40001/解锁并 must_change_pwd=1/旧密码失效新密码可登录/403/404/日志不含密码；`DELETE` 成功删除后列表与详情不可见、登录 40101、重名 40902、自删 40901（用 `admin01` 尝试删自己）、删除有复核/任务记录的 `admin`（用 `admin01` 登录尝试）40901 关联提示、404/403；`GET /logs?module=account` 八类动作中文标签且失败不写日志（计数前后一致）；
  - 人员：`POST/PUT /staff` 正常/字段非法 40001/区域不存在 40001/404/403；`PATCH /staff/{id}/status` 离职后默认 `GET /staff` 不返回、`includeDisabled=true` 可见、历史复核 `staffName` 仍显示（临时停用 staff 1 再恢复）、非法值/404/403；用后的临时人员与临时账号通过 API 删除（无记录账号）或 SQL 清理（人员无删除接口）；`admin`/`admin01`/员工状态恢复，最终库 8 账号（含 admin01）、8 人员、`must_change_pwd=0`、`fail_count=0`、`locked_until=NULL`；清理 `system_log` 中 `account` 模块测试行保持基线干净（或保留说明）。
- 前端：`npm run build`；无头 Edge 新脚本 `check_accounts.cjs`（Temp/cg-pw，复用 `playwright-core`）覆盖：账号页列表/筛选分页/新增个人与岗位/校验 0 请求/40902/40904 提示/编辑/取消/开关成功与 mock 409 回滚/自保护禁用/重置密码确认取消与成功提示/删除取消成功与关联提示 mock/空态与 500；人员页列表/区域筛选/新增编辑/校验/在职离职切换与 mock 失败回滚/无删除按钮/空态 500；强制改密：用 API 建临时账号→重置密码→登录被守卫跳到 `/password?forced=1` 且提示条可见→访问 `/events` 仍回改密页→通过页面改密成功回 `/login`→新密码登录回 `/dashboard`；权限：`post-lab`/`viewer_tmp` 侧栏计数 7/4、无账号/人员菜单、访问 `/accounts`、`/staff` 被拦回；admin 侧栏 11 项仍含账号管理/人员档案。回归 `check_password.cjs`（27 项）通过。
- 文档：apply 收尾回填 `docs/04` §3（账号详情/更新/状态/重置/删除/角色/人员写接口示例、40904/40901/40001 约定、`GET /staff includeDisabled`、默认重置密码与 must_change_pwd 说明）；`docs/03`、`schema.sql`、`docs/05` 不改；`docs/07` 更新。

## Risks / Trade-offs

- 重置密码返回明文初始密码仅限 `account:manage`（当前仅 admin）；日志不记录密码；默认密码 `Campus@123` 对所有被重置账号一致，演示方便但生产应改随机口令。
- 允许 `admin` 与 `admin01` 同时绑定 `staff_id=1`，与“一人一号”理想表述有差；按 docs/04 示例处理，若 review 要求强制唯一则在 `POST/PUT /users` 增加 `staff_id` 唯一校验并调整 `admin01` 绑定（如绑定 staff 2 陈明或新建演示自然人）。
- 不做“最后一个 admin / 不能改自己角色”保护：管理员可在编辑自己账号时移除 `account:manage` 导致失去管理入口，需另用 `admin01` 恢复；课程演示可接受，如需保护可后续补 40901 分支。
- 逻辑删除后用户名仍占用（`uk_user_username` 含已删行），同名重建返回 40902；如需释放用户名需改唯一索引/重命名策略，不在本切片。
- 未把 `system_log` 计入“关联记录”：删除账号后历史日志仍保留且日志查询仍可显示已删账号姓名（用户行还在），符合审计需要。
- 强制改密只在前端守卫层强制，后端不阻止 `mustChangePwd=true` 的 token 调用其他接口；若要后端强制需在 `get_current_user` 增加白名单例外（会影响 `/auth/me`、`/auth/password`、`/auth/logout`），留待后续按需强化。
- 新增 `admin01` 使 `GET /users` 与任务人工指派候选账号由 7 增至 8，旧临时验收脚本 `check_tasks.cjs` 若重跑需更新候选数量断言（不在仓库内）。

## Migration Plan

- 不改表结构、无数据迁移；部署时重启后端并执行 `python scripts/init_data.py` 新增 `admin01`（幂等）。回滚：还原代码文件，删除 `admin01`（`DELETE FROM user_role WHERE user_id=(SELECT id FROM user WHERE username='admin01'); DELETE FROM user WHERE username='admin01';`），无表结构变更。
- 前端纯新增/路由接入，回滚还原对应文件即可。`docs/04` §3 回填先于归档进行。

## Open Questions

- 待 review 确认 proposal 中 6 条假设：重置默认密码 `Campus@123` 与强制改密；不强制 `staff_id` 唯一及 `admin01` 绑定 staff 1；40904 仅对启用岗位账号生效（新增/改区域/重新启用三处）；自保护/关联记录返回 40901（关联表四类）；`GET /staff includeDisabled=true` 需 `account:view` 且默认响应严格不变；日志不含密码且 `/roles` 只读。无阻塞项，如无异议按 tasks 实施。

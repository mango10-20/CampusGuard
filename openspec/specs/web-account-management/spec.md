# web-account-management Specification

## Purpose

定义 CampusGuard 前端账号管理页、人员档案页与重置密码后强制改密的前端可验证行为：把 `/accounts`、`/staff` 占位页替换为真实页面，覆盖账号与人员的新增、修改、启停、重置密码、逻辑删除、筛选分页、错误提示、权限边界及 `mustChangePwd=true` 时的强制改密跳转。

## Requirements

### Requirement: 账号管理列表与筛选分页

`/accounts` MUST 渲染真实“账号管理”页（不再出现“该页面将在后续切片实现”占位文案），进入时调用 `GET /api/v1/users?page=1&size=20` 展示账号列表。列 MUST 包含用户名、姓名/岗位名、类型标签（个人账号/岗位账号）、部门、联系电话、绑定人员或所属区域、角色、状态与操作；支持关键字、角色（来自 `GET /api/v1/roles`）、状态（启用/停用）、账号类型筛选与查询/重置，并支持分页（默认 20 条/页）。当前登录账号行 MUST 标注“当前账号”。空数据显示“暂无账号”，加载失败显示错误提示；有 `account:manage` 才显示“新增账号”与行内写操作。

#### Scenario: 管理员打开账号管理页

- **WHEN** `admin` 登录后点击侧栏“账号管理”进入 `/accounts`
- **THEN** 请求 `GET /api/v1/users` 带 `page=1` 与 `size=20` 返回账号列表；表格显示 8 个账号（含 `admin`、`admin01` 与 6 个 `post-*`）且不含占位文案；`admin` 行有“当前账号”标记；`post-lab` 行显示类型“岗位账号”、所属区域「实验楼」、角色「安保人员」；页面有“新增账号”按钮与行内“编辑”“重置密码”“删除”按钮

#### Scenario: 按状态、账号类型和角色筛选

- **WHEN** 在 `/accounts` 选择状态“启用”与类型“岗位账号”并点击“查询”；再选择角色“安保人员”并点击“查询”；最后点击“重置”
- **THEN** 第一次请求参数含 `status=1&accountType=post&page=1&size=20`，表格只显示岗位账号；第二次请求参数含 `role=guard`，表格只显示 `roles` 含 `guard` 的账号；重置后请求不含筛选参数且筛选框清空

#### Scenario: 分页切换

- **WHEN** 账号总数超过 20 条时在 `/accounts` 点击第 2 页
- **THEN** 发出 `GET /api/v1/users?page=2&size=20` 请求并渲染第 2 页数据

#### Scenario: 空态与加载失败

- **WHEN** mock `GET /api/v1/users` 返回空数组 `data.items=[]` 时打开 `/accounts`；或 mock 返回 500 错误
- **THEN** 空数组显示“暂无账号”；500 时显示含“账号列表加载失败”的错误提示与重试入口

### Requirement: 新增个人账号表单与前端校验

账号管理页"新增账号" MUST 打开弹窗：账号类型单选（个人账号/岗位账号）、用户名、姓名/岗位名、部门、联系电话、初始密码（掩码，仅新增）、角色多选（至少 1 个）、个人账号显示"绑定人员"下拉（选项来自 `GET /api/v1/staff?includeDisabled=true`，可清空、非必填）、岗位账号显示"所属区域"下拉（选项来自 `GET /api/v1/areas`）。空提交或字段非法 MUST 在前端提示且 NOT 发起 `POST /api/v1/users`；绑定人员留空合法，代表创建不绑定自然人的个人账号；提交成功 MUST 关闭弹窗、提示成功并刷新列表；取消 MUST NOT 发起请求。

#### Scenario: 新增个人账号成功

- **WHEN** `admin` 在 `/accounts` 点"新增账号"，账号类型保持"个人账号"，填写用户名 `ui_personal`、姓名"界面测试"、部门"保卫处"、联系电话 `13800000002`、初始密码 `UiTest@123`、选择绑定人员「陈明」、勾选角色"安保人员"，点击"保存"
- **THEN** 发送 `POST /api/v1/users`，请求体含 `username:"ui_personal"`、`realName:"界面测试"`、`accountType:"personal"`、`staffId:2`、`dept`、`phone`、`password:"UiTest@123"`、`roleIds:[2]` 且不含 `areaId`；成功后弹窗关闭、列表刷新出现 `ui_personal` 行并提示成功

#### Scenario: 新增个人账号成功（绑定人员留空）

- **WHEN** `admin` 在新增弹窗保持"个人账号"，填写用户名 `ui_admin_nostaff`、姓名"界面管理员"、初始密码 `UiTest@123`、勾选角色"系统管理员"，不选择绑定人员，点击"保存"
- **THEN** 发送 `POST /api/v1/users`，请求体 `accountType:"personal"` 且不含 `staffId`（或 `staffId:null`）；成功后弹窗关闭、列表出现该行且"绑定人员"列显示"-"

#### Scenario: 前端校验失败不发请求

- **WHEN** 在新增账号弹窗中不填任何字段直接点"保存"；或填写用户名、姓名、角色但初始密码填 `1234567`；或不勾选任何角色
- **THEN** 弹窗内出现对应提示（如"请输入用户名""请输入初始密码""初始密码长度需为 8–32 个字符""请至少选择一个角色"），Network 不出现 `POST /api/v1/users` 请求；绑定人员留空 NOT 视为校验失败

#### Scenario: 取消不发请求

- **WHEN** 在新增账号弹窗修改内容后点击"取消"
- **THEN** 弹窗关闭，不发送 `POST /api/v1/users` 请求

### Requirement: 新增岗位账号与后端冲突提示

新增弹窗切换为“岗位账号”MUST 隐藏“绑定人员”并显示“所属区域”下拉；提交请求体 MUST 含 `accountType:"post"` 与 `areaId` 且不含 `staffId`。后端返回 40902（用户名已存在）或 40904（该区域已有岗位账号）MUST 在弹窗内以错误提示展示 `message` 并保留已填内容与弹窗。

#### Scenario: 新增岗位账号成功

- **WHEN** `admin` 在新增弹窗切换账号类型为“岗位账号”，填写用户名 `ui-post`、岗位名“界面测试保安亭”、选择所属区域「图书馆」、初始密码 `UiPost@123`、勾选角色“安保人员”，点击“保存”
- **THEN** 发送 `POST /api/v1/users`，请求体含 `accountType:"post"`、`areaId:4`、不含 `staffId`；成功后弹窗关闭，列表出现 `ui-post` 行，类型显示“岗位账号”、所属区域显示「图书馆」

#### Scenario: 用户名重复提示 40902

- **WHEN** 新增账号时用户名填已存在的 `admin`，其余字段合法并点击“保存”
- **THEN** 弹窗保留，`el-alert` 显示后端 `message`「该用户名已存在」，列表不新增行

#### Scenario: 同区域已有岗位账号提示 40904

- **WHEN** 新增岗位账号选择所属区域“实验楼”（已有启用的 `post-lab`）并点击“保存”
- **THEN** 弹窗保留，弹窗内错误提示显示后端 `message`「该区域已有岗位账号」，网络请求返回 409 且未创建账号

### Requirement: 编辑账号弹窗

账号行"编辑" MUST 打开弹窗并回填账号数据：账号类型与用户名只读，个人账号显示绑定人员（可清空、非必填）、岗位账号显示所属区域（必填）；可修改姓名/岗位名、部门、联系电话、角色与绑定人员/所属区域；无密码字段。前端校验同新增（不含密码）：清空个人账号绑定人员 MUST 合法并提交 `staffId:null`；保存 MUST 调用 `PUT /api/v1/users/{id}`，成功关闭并刷新；后端 40904/40001 等 `message` MUST 在弹窗展示。

#### Scenario: 编辑个人账号成功

- **WHEN** `admin` 对 `ui_personal` 点"编辑"，将姓名改为"界面测试二"、联系电话改为 `13900000003`、在角色中追加"普通查看"，点击"保存"
- **THEN** 弹窗中用户名与账号类型为禁用状态；发送 `PUT /api/v1/users/{id}`，请求体含 `realName:"界面测试二"`、`phone:"13900000003"`、`staffId:2`、`roleIds` 含安保人员与普通查看两个角色且不含 `username`/`password`；成功后列表刷新显示新姓名与角色

#### Scenario: 编辑个人账号清空绑定人员

- **WHEN** `admin` 对已绑定自然人的个人账号点"编辑"，清空"绑定人员"下拉后点击"保存"
- **THEN** 前端不做拦截，发送 `PUT /api/v1/users/{id}` 且请求体 `staffId:null`；成功后列表该行"绑定人员"列显示"-"，账号类型仍为个人账号

#### Scenario: 编辑岗位账号改到已有岗位账号区域

- **WHEN** `admin` 对岗位账号 `ui-post`（区域 4）点"编辑"，将所属区域改为"实验楼"并保存
- **THEN** 发送 `PUT /api/v1/users/{id}` 且 `areaId:2`；弹窗内显示后端 `message`「该区域已有岗位账号」并保留弹窗

#### Scenario: 取消编辑不发请求

- **WHEN** 在编辑弹窗修改姓名后点击"取消"
- **THEN** 弹窗关闭，不发送 `PUT /api/v1/users/{id}` 请求

### Requirement: 账号启停与当前账号保护

账号列表状态开关在 `account:manage` 且非当前登录账号时可操作，MUST 调用 `PATCH /api/v1/users/{id}/status`，请求体 `{"status": 0|1}`；成功 MUST 更新状态并提示“已启用/已停用”；失败 MUST 回滚开关并显示后端 `message`。当前登录账号行开关 MUST 为禁用状态，点击不发请求。

#### Scenario: 停用与启用账号

- **WHEN** `admin` 在 `/accounts` 将 `ui_personal` 行状态开关从启用切到停用，再切回启用
- **THEN** 第一次请求 `PATCH /api/v1/users/{id}/status` 请求体 `{"status":0}`，成功后行状态显示“停用”并提示“已停用”；第二次请求体 `{"status":1}`，成功后恢复“启用”并提示“已启用”

#### Scenario: 切换失败回滚

- **WHEN** mock `PATCH /api/v1/users/*/status` 返回 409 且 `message`「该区域已有岗位账号」时管理员切换岗位账号状态
- **THEN** 开关保持原状态，页面显示错误提示「该区域已有岗位账号」

#### Scenario: 当前登录账号不能停用

- **WHEN** `admin` 查看 `/accounts` 中 `admin` 行的状态开关并尝试点击
- **THEN** 该行开关为禁用状态或不可点击，不发送 `PATCH /api/v1/users/{admin id}/status` 请求

### Requirement: 重置密码与删除账号交互

行内“重置密码” MUST 先弹出确认框，确认后调用 `POST /api/v1/users/{id}/reset-password`，成功 MUST 提示返回的初始密码并说明首次登录需修改密码；取消 NOT 发请求。“删除” MUST 先确认：当前登录账号的删除按钮 MUST 禁用；确认后调用 `DELETE /api/v1/users/{id}`，成功提示并刷新列表；40901 等失败 MUST 展示后端 `message` 且保留该行；取消 NOT 发请求。

#### Scenario: 重置密码成功并提示初始密码

- **WHEN** `admin` 对 `ui_personal` 点“重置密码”并在确认框点“确定”
- **THEN** 发送 `POST /api/v1/users/{id}/reset-password`，成功后页面提示含返回密码 `Campus@123` 与“首次登录需修改密码”的说明

#### Scenario: 重置密码取消不发请求

- **WHEN** 点击“重置密码”后在确认框点“取消”
- **THEN** 不发送 `POST /api/v1/users/*/reset-password` 请求

#### Scenario: 删除账号成功与取消

- **WHEN** `admin` 对 `ui_personal` 点“删除”，先点“取消”，再重新点“删除”并点“确定”
- **THEN** 取消时不发送 `DELETE /api/v1/users/*` 且行保留；确认后发送 `DELETE`，成功后列表移除该行并提示成功

#### Scenario: 删除当前账号禁用与关联记录提示

- **WHEN** 查看 `admin` 行删除按钮；或对存在关联记录的账号（如 `admin` 以外的已复核账号）点“删除”并确认
- **THEN** `admin` 行的删除按钮为禁用状态；存在关联记录时页面显示后端 `message` 含“关联记录”与“可改为停用”，该行仍保留在列表

### Requirement: 人员档案页与区域筛选

`/staff` MUST 渲染真实“人员档案”页（替换占位文案），进入时调用 `GET /api/v1/staff?includeDisabled=true`，展示姓名、联系电话、常驻区域（空显示“未分配”）、在职状态（在职/离职标签）与操作；提供常驻区域下拉筛选（来自 `GET /api/v1/areas`，含“全部”）与“新增人员”按钮；空态“暂无人员”，加载失败显示错误提示。

#### Scenario: 管理员打开人员档案页

- **WHEN** `admin` 点击侧栏“人员档案”进入 `/staff`
- **THEN** 请求 `GET /api/v1/staff` 且查询参数含 `includeDisabled=true`；表格显示至少 8 名人员，含「王强」「陈明」、所属区域与在职状态；页面有区域筛选下拉与“新增人员”按钮，不含占位文案

#### Scenario: 按常驻区域筛选

- **WHEN** 在 `/staff` 选择常驻区域“实验楼”并点击“查询”
- **THEN** 请求参数含 `includeDisabled=true` 与 `areaId=2`，表格只显示常驻区域为「实验楼」的人员（「陈明」）

#### Scenario: 空态与加载失败

- **WHEN** mock 人员列表返回空数组时打开 `/staff`；或返回 500 错误
- **THEN** 空数组显示“暂无人员”；500 时显示含“人员列表加载失败”的错误提示与重试入口

### Requirement: 人员新增与编辑表单

“新增人员”和“编辑”MUST 打开弹窗，字段为姓名、联系电话、常驻区域（下拉含“未分配”）；姓名必填且 ≤32 字、电话 ≤20 字；校验失败 MUST NOT 发请求；保存分别调用 `POST /api/v1/staff` 与 `PUT /api/v1/staff/{id}`，成功关闭、提示并刷新；失败在弹窗内展示后端 `message`；取消不发请求。页面 MUST NOT 提供删除人员按钮。

#### Scenario: 新增与编辑人员成功

- **WHEN** `admin` 在 `/staff` 点“新增人员”，填写姓名“界面安保”、电话 `13700000011`、常驻区域“图书馆”并保存；随后对该行点“编辑”，将姓名改为“界面安保改”、常驻区域改为“宿舍区”并保存
- **THEN** 新增请求 `POST /api/v1/staff` 请求体含 `name:"界面安保"`、`phone:"13700000011"`、`areaId:4`，成功后列表出现该人员并显示「图书馆」「在职」；编辑请求 `PUT /api/v1/staff/{id}` 修改为 `name:"界面安保改"`、`areaId:3`，成功后列表更新为「界面安保改」「宿舍区」

#### Scenario: 姓名必填与取消不发请求

- **WHEN** 在新增人员弹窗不填姓名点击“保存”；再填写内容后点击“取消”
- **THEN** 姓名为空时出现“请输入姓名”提示且不发送 `POST /api/v1/staff`；取消时弹窗关闭且不发送任何写请求

#### Scenario: 无删除人员入口

- **WHEN** 查看 `/staff` 表格操作列与页面按钮
- **THEN** 页面只有“新增人员”“编辑”与在职状态控制，不出现“删除”按钮

### Requirement: 人员在职状态切换

人员行在职状态开关/按钮 MUST 调用 `PATCH /api/v1/staff/{id}/status`，请求体 `{"enabled": 0|1}`；成功 MUST 刷新列表并把状态标签更新为“离职”或“在职”，提示“已设为离职”或“已设为在职”；失败 MUST 回滚并展示后端 `message`；离职人员仍 MUST 留在人员档案列表（显示“离职”）。

#### Scenario: 设为离职与恢复在职

- **WHEN** `admin` 在 `/staff` 将“界面安保改”行的在职状态开关从在职切到离职，再切回在职
- **THEN** 第一次请求 `PATCH /api/v1/staff/{id}/status` 请求体 `{"enabled":0}`，成功后该行状态显示“离职”并提示“已设为离职”且该行仍保留；第二次请求体 `{"enabled":1}`，成功后恢复“在职”并提示“已设为在职”

#### Scenario: 切换失败回滚

- **WHEN** mock `PATCH /api/v1/staff/*/status` 返回 500 错误时管理员切换人员在职状态
- **THEN** 状态开关保持切换前状态，页面显示错误提示

### Requirement: 重置密码后强制改密

当登录响应或 `GET /api/v1/auth/me` 返回的 `user.mustChangePwd` 为 `true` 时，前端路由守卫 MUST 将发往 `/password` 以外受保护页面的导航重定向到 `/password?forced=1`；`/password` 页面在此情形 MUST 显示提示条「密码已重置，请先修改密码后再继续使用系统」。改密成功按既有流程清空登录态并跳 `/login`；使用新密码重新登录且 `mustChangePwd` 为 `false` 后 MUST 可正常进入 `/dashboard`。`mustChangePwd` 为 `false` 的普通账号登录与访问 MUST 不受影响。

#### Scenario: 重置密码账号登录后被带到改密页

- **WHEN** 某测试账号被重置密码（`must_change_pwd=1`）后，在 `/login` 使用初始密码登录
- **THEN** 登录请求成功后 URL 变为 `/password?forced=1`（而不是 `/dashboard`），页面显示“密码已重置，请先修改密码后再继续使用系统”提示条与修改密码表单

#### Scenario: 未改密前访问其他页面被拦回改密页

- **WHEN** 上述 `mustChangePwd=true` 账号登录后直接访问 `/events`、`/dashboard` 或 `/accounts`
- **THEN** 路由被重定向到 `/password?forced=1`，不显示目标页面内容

#### Scenario: 修改密码后恢复完整访问

- **WHEN** 该账号在 `/password?forced=1` 提交原密码与新密码（8–32 位且不同）并成功
- **THEN** 本地登录态被清空并跳转 `/login`；使用新密码登录后进入 `/dashboard`，不再被重定向到 `/password`，提示条不显示

#### Scenario: 普通账号不受影响

- **WHEN** `admin`（`mustChangePwd=false`）登录
- **THEN** 直接进入 `/dashboard` 或 `redirect` 指定页面，不出现强制改密提示

### Requirement: 账号与人员页权限边界

账号管理页 `/accounts` 与人员档案页 `/staff` 均需要 `account:view`；侧栏菜单与计数 MUST 保持不变（admin 11、guard 7、viewer 4）。`guard` 与 `viewer` 侧栏 MUST NOT 出现“账号管理”或“人员档案”，直接访问 `/accounts` 或 `/staff` MUST 被守卫拦回 `/dashboard` 并提示无权限。

#### Scenario: 非管理员访问被拦截

- **WHEN** `post-lab`（guard）或 `viewer_tmp`（viewer）登录后直接访问 `/accounts` 或 `/staff`
- **THEN** URL 变为 `/dashboard`，页面提示“无该页面访问权限”，不渲染账号管理或人员档案内容

#### Scenario: 侧栏计数保持

- **WHEN** 分别以 `admin`、`post-lab`、`viewer_tmp` 登录进入主布局
- **THEN** 侧栏菜单项数量仍为 11、7、4 项；`post-lab` 与 `viewer_tmp` 的菜单不包含“账号管理”“人员档案”

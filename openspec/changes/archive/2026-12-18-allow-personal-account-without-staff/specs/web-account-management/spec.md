# Spec Delta

## MODIFIED Requirements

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

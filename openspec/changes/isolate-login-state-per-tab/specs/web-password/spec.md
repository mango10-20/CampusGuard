# Spec Delta

## MODIFIED Requirements

### Requirement: 修改成功清态并回到登录页

校验通过后前端 MUST 携带 `Authorization: Bearer <token>` 调用 `POST /api/v1/auth/password`，请求体为 `{ "oldPassword": string, "newPassword": string }`。响应 `code=0` 成功后 MUST 给出"密码修改成功，请重新登录"提示，清空内存与当前标签 `sessionStorage`（键 `campusguard_auth`）中的登录态并跳转当前标签到 `/login`；其他标签的登录态 MUST NOT 被清理。此后用旧密码登录返回 40101，用新密码登录成功。

#### Scenario: 正确原密码修改成功

- **WHEN** 已登录用户在 `/password` 填写正确的原密码、合法的新密码与一致的确认新密码并提交
- **THEN** 发出 `POST /api/v1/auth/password` 返回 HTTP 200 且 `code=0`，页面出现修改成功提示并跳转到 `/login`，当前标签 `sessionStorage` 中不存在 `campusguard_auth`；随后在登录页用旧密码登录显示"用户名或密码错误"，用新密码登录成功进入 `/dashboard`

#### Scenario: 成功后不会因残留登录态被弹回首页

- **WHEN** 修改成功后停留在 `/login` 或刷新 `/login`
- **THEN** 页面保持登录页，不自动跳转到 `/dashboard`

### Requirement: 失败提示并保持登录态

后端返回业务错误（如 `40001` 旧密码不正确、新密码不符合规则）时，页面 MUST 在表单上方以可见提示展示后端 `message`，停留在 `/password`，MUST NOT 清空当前标签的登录态；网络异常或 `50001` 同样停留页面并给出可见提示。`40101`/`40102` 由统一请求层处理（只清当前标签的登录态并跳登录），页面不重复处理。

#### Scenario: 原密码错误

- **WHEN** 已登录用户填写错误的原密码并提交
- **THEN** 页面显示含"旧密码不正确"的提示，地址仍为 `/password`，当前标签 `sessionStorage` 中仍保留 `campusguard_auth`（未被登出），其他标签不受影响

#### Scenario: 网络异常停留页面并提示

- **WHEN** 提交时业务服务不可用或返回 `50001`
- **THEN** 页面显示错误提示（网络异常或后端 message），地址仍为 `/password`，当前标签登录态保留

#### Scenario: token 失效时由请求层清态跳登录

- **WHEN** 当前标签的 token 已被停用或过期，用户仍提交修改密码
- **THEN** 返回 `40101`/`40102` 后当前标签本地登录态被清空并跳转到 `/login`，页面不再停留在 `/password`，其他标签登录态不变

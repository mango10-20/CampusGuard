# web-password Specification

## Purpose

定义 CampusGuard 修改密码页（/password）的前端可验证行为：顶栏入口与路由、表单前端校验、调用改密接口成功后的清态跳转，以及失败提示与登录态保持。

## Requirements

### Requirement: 修改密码入口与路由

`/password` 为登录后可访问页面，不要求额外权限点，侧栏 MUST NOT 新增菜单项（管理员 11 项、安保人员 7 项、普通查看 4 项保持不变）。登录后顶栏 MUST 提供"修改密码"入口，点击进入 `/password`。未登录直接访问 `/password` MUST 被重定向到 `/login?redirect=/password`。页面 MUST 展示原密码、新密码、确认新密码三个掩码输入框与提交按钮。

#### Scenario: 从顶栏入口进入修改密码页

- **WHEN** `admin` 登录后点击顶栏"修改密码"入口
- **THEN** 地址变为 `/password`，页面顶栏标题显示"修改密码"，页面有原密码、新密码、确认新密码三个 `type=password` 输入框与提交按钮；侧栏菜单数量仍为 11 项且不含"修改密码"

#### Scenario: 未登录访问修改密码页

- **WHEN** 未登录状态下直接访问 `/password`
- **THEN** 页面跳转到 `/login?redirect=/password`，登录成功后回到 `/password`

### Requirement: 前端校验前置不误发请求

提交前前端 MUST 校验：原密码、新密码、确认新密码均非空；新密码长度为 8–32 个字符；确认新密码与新密码一致；新密码不与原密码相同。任一不满足 MUST 在表单对应位置显示校验错误，且 MUST NOT 发起 `POST /api/v1/auth/password` 请求。请求进行中提交按钮 MUST 处于禁用或加载状态，防止重复提交。

#### Scenario: 空表单提交被拦截

- **WHEN** 三项均不填写直接点击提交
- **THEN** 表单出现"请输入原密码/新密码/确认新密码"类提示，不发起 `/auth/password` 请求，地址仍为 `/password`

#### Scenario: 新密码长度非法被拦截

- **WHEN** 新密码填 7 个字符（少于 8 位）并提交
- **THEN** 页面显示新密码长度需为 8–32 个字符的提示，不发起 `/auth/password` 请求

#### Scenario: 两次新密码不一致被拦截

- **WHEN** 新密码与确认新密码填写不同内容并提交
- **THEN** 页面提示两次输入的新密码不一致，不发起 `/auth/password` 请求

#### Scenario: 新密码与原密码相同被拦截

- **WHEN** 新密码填写与原密码相同的内容并提交
- **THEN** 页面提示新密码不能与原密码相同，不发起 `/auth/password` 请求

#### Scenario: 提交中不可重复点击

- **WHEN** 提交请求尚未返回时用户再次点击提交按钮
- **THEN** 按钮为禁用或加载状态，只发出一次 `POST /api/v1/auth/password` 请求

### Requirement: 修改成功清态并回到登录页

校验通过后前端 MUST 携带 `Authorization: Bearer <token>` 调用 `POST /api/v1/auth/password`，请求体为 `{ "oldPassword": string, "newPassword": string }`。响应 `code=0` 成功后 MUST 给出"密码修改成功，请重新登录"提示，清空内存与当前标签 `sessionStorage`（键 `campusguard_auth`）中的登录态并跳转当前标签到 `/login`；其他标签的登录态 MUST NOT 被清理。此后用旧密码登录返回 40101，用新密码登录成功。

#### Scenario: 正确原密码修改成功

- **WHEN** 已登录用户在 `/password` 填写正确的原密码、合法的新密码与一致的确认新密码并提交
- **THEN** 发出 `POST /api/v1/auth/password` 返回 HTTP 200 且 `code=0`，页面出现修改成功提示并跳转到 `/login`，当前标签 `sessionStorage` 中不存在 `campusguard_auth`；随后在登录页用旧密码登录显示"用户名或密码错误"，用新密码登录成功进入 `/dashboard`

#### Scenario: 成功后不会因残留登录态被弹回首页

- **WHEN** 修改成功后停留在 `/login` 或刷新 `/login`
- **THEN** 页面保持登录页，不自动跳转到 `/dashboard`

### Requirement: 失败提示并保持登录态

后端返回业务错误（如 `40001` 旧密码不正确、新密码不符合规则）时，页面 MUST 在表单上方以可见提示展示后端 `message`，停留在 `/password`，MUST NOT 清空登录态；网络异常或 `50001` 同样停留页面并给出可见提示。`40101`/`40102` 由统一请求层处理（只清当前标签的登录态并跳登录），页面不重复处理。

#### Scenario: 原密码错误

- **WHEN** 已登录用户填写错误的原密码并提交
- **THEN** 页面显示含"旧密码不正确"的提示，地址仍为 `/password`，当前标签 `sessionStorage` 中仍保留 `campusguard_auth`（未被登出），其他标签不受影响

#### Scenario: 网络异常停留页面并提示

- **WHEN** 提交时业务服务不可用或返回 `50001`
- **THEN** 页面显示错误提示（网络异常或后端 message），地址仍为 `/password`，登录态保留

#### Scenario: token 失效时由请求层清态跳登录

- **WHEN** 当前标签的 token 已被停用或过期，用户仍提交修改密码
- **THEN** 返回 `40101`/`40102` 后当前标签本地登录态被清空并跳转到 `/login`，页面不再停留在 `/password`，其他标签登录态不变

# Proposal

## Why

登录态存在 `localStorage['campusguard_auth']`，同源下所有标签页共用一份，第二个账号登录会覆盖第一个，出现"界面还是管理员、接口却报无权限"。演示要用两个账号走完复核与接单闭环，现在只能靠无痕窗口或两个浏览器 profile 隔离，操作复杂且容易忘。改成按标签页隔离的会话存储后，同一浏览器开两个标签分别登录即可，互不干扰。

## What Changes

- 前端登录态的持久化载体从 `localStorage` 改为 `sessionStorage`，键名 `campusguard_auth` 与值结构（token + user）保持不变。
- 请求拦截器读取 token、退出登录清理、401/40102 自动清理统一改为读写 `sessionStorage`，只影响当前标签页。
- 同一浏览器多个标签页各自保存登录态：刷新当前标签登录态保留，关闭标签后该标签登录态消失，其他标签不受影响。
- 同步修改写死 `localStorage.campusguard_auth` 的 UI 测试断言（约 12 个测试文件）与 `tests/CASES.md` 对应断言行。
- 同步修改 `docs/10`（多窗口方案与"不要开两个标签"说明）、`docs/11`（顶部单登录态限制说明）与 `docs/07`（登录态存储口径与最近变更）。
- 后端认证接口、JWT 结构、权限判定与数据库均不变。

## Capabilities

### New Capabilities

- （无）

### Modified Capabilities

- `web-login`: 登录成功保存会话、登录失败不写会话、退出清理会话三条需求改为 `sessionStorage`，并新增"多标签页登录态隔离"需求，明确同浏览器多标签各自独立、刷新保留、关闭清除、401 只清当前标签。
- `web-shell`: 登录态失效统一处理、登录态持久化与刷新恢复两条需求改为当前标签 `sessionStorage`，401/40102 只清发起请求的标签。
- `web-password`: 修改成功清态、失败保持登录态两条需求改为当前标签 `sessionStorage`，改密只清当前标签，不影响其他标签。

## Impact

- 代码：`web/src/store/auth.js`（加载/持久化/清理 4 处）、`web/src/api/request.js`（请求拦截器读 token 1 处）。`web/src/store/realtime.js` 的 WebSocket token 取自 auth store，不改。
- 测试：`tests/ui/test_TC-01-01/01-02/01-03/01-04/01-05/01-06.mjs`、`test_TC-02-01/02-02/02-03/02-04/02-06.mjs`、`test_TC-IT-04.mjs`、`test_TC-03-02.mjs`、`test_TC-detection-task.mjs` 中的 `localStorage` 断言改为 `sessionStorage`；新增一条双标签隔离的 UI 用例。`tests/CASES.md` 同步断言描述。
- 文档：`docs/10-演示与答辩准备.md`、`docs/11-系统走查流程.md`、`docs/07-进度.md`。`schema.sql` 不涉及（无表结构或数据变更）。
- 规范一致性：`web-shell` 与 `web-password` 主规范原本写死 `localStorage`，本变更同步补 delta，避免归档后与主规范矛盾；`docs/04` 的接口与错误码不涉及前端存储，不改。
- 用例规约表：UC-01「用户登录」只写"前端保存登录态并按角色渲染菜单"，未指定存储介质，与本次改动无冲突，不需要改；`docs/course/03-软件需求说明书.md` 与 `docs/course/用例规约表.md` 保持原样。
- 行为边界：本变更只解决同一浏览器多标签的会话隔离，不引入账号切换器、不做多会话并发上限，也不改变 JWT 8 小时有效期与退出后端不吊销 token 的既有口径。

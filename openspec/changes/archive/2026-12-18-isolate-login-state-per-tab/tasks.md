# Tasks

## 1. 前端会话存储改造

- [x] 1.1 将 `web/src/store/auth.js` 的 `loadStoredAuth`、`persist`、`clear` 三处 `localStorage` 读写改为 `sessionStorage`，键名 `campusguard_auth` 与 `{token, user}` 结构不变；验证：全文搜索该文件无 `localStorage` 残留（旧键清理按 1.3 保留一处显式 removeItem），`npm run build` 通过。
- [x] 1.2 将 `web/src/api/request.js` 请求拦截器读取 token 改为 `sessionStorage.getItem('campusguard_auth')`，401/40102 清理仍走 store 的 `clear()`；验证：登录后请求头带正确 Bearer token，全文搜索该文件无 `localStorage` 残留。
- [x] 1.3 清理旧 `localStorage` 残留键：在 store 初始化读取 `sessionStorage` 为空时移除 `localStorage['campusguard_auth']`；验证：浏览器控制台旧键在新版页面加载后不存在。

## 2. 测试断言同步

- [x] 2.1 将 `tests/ui/test_TC-01-01/01-02/01-03/01-04/01-05/01-06.mjs` 与 `test_TC-02-01/02-02/02-03/02-04/02-06.mjs` 中写死 `localStorage` 的登录态断言改为 `sessionStorage`；验证：`run_all.cmd` UI 段逐个执行全部 0 FAIL。
- [x] 2.2 将 `tests/ui/test_TC-IT-04.mjs`、`test_TC-03-02.mjs`、`test_TC-detection-task.mjs` 中读取或清理 `localStorage` 的片段改为 `sessionStorage`；验证：三个用例各自 0 FAIL，走查脚本清登录态后能正常重新登录。
- [x] 2.3 新增 `tests/ui/test_TC-01-07.mjs`，用两个标签页分别登录 `admin` 与 `post-lab`，断言各标签会话存储独立、A 退出不影响 B、刷新保留、401 只清当前标签；验证：11 PASS / 0 FAIL，报告 `tests/reports/run_TC-01-07_ui_20261218_231023.md`。
- [x] 2.4 在 `tests/CASES.md` 同步修改登录态断言行并新增 TC-01-07 一行；验证：用例表仍为 5 列，`run_all.cmd` 全量回归 0 FAIL。

## 3. 文档与台账同步

- [x] 3.1 更新 `docs/10-演示与答辩准备.md`：把"不要开两个标签"改为"按标签隔离，可直接开两个标签"，多账号方案表保留但标注不再必需；验证：文中旧结论已删除，启动与演示动线仍可执行。
- [x] 3.2 更新 `docs/11-系统走查流程.md` 顶部单登录态限制说明为多标签隔离口径，`docs/07-进度.md` 的登录态存储口径与最近变更加一行；验证：三份文档互相不矛盾，`docs/04` 与 `schema.sql` 未改。

## 4. 集成验证

- [x] 4.1 运行 `tests\run_all.cmd` 全量回归，确认 API、UI、单元三组全部通过且数据回到基线；验证：78 API + 全部 UI + 2 unit，0 FAIL，ALL PASS，基线已恢复。
- [x] 4.2 同一 Edge 开两个标签分别登 `admin` 与 `post-lab`，admin 复核事件 171 自动派发、post-lab 接单选陈明，确认两个身份互不干扰；验证：顶栏身份与会话存储各自独立，5 张截图与 RESULT.md 留档 `tests/reports/multi_account_1797607000950/`。

## Workflow follow-up

- Review 通过后按 `openspec-archive-change` 归档：delta 合并回 `web-login` 主 spec，变更移入 `openspec/changes/archive/`。

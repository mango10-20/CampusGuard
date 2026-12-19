# Tasks

## 1. 前端详情弹窗

- [x] 1.1 在 `web/src/api/accounts.js` 新增默认在岗人员列表封装 `listStaff(params)`，请求 `GET /staff` 且不带 `includeDisabled`；验证：全文检查该函数只传 `areaId`，不改现有 `listStaffManage`，`npm run build` 通过。
- [x] 1.2 在 `web/src/views/AreasView.vue` 的操作列增加“详情”按钮，所有账号可见，点击打开 `el-dialog`；弹窗展示区域基本信息（编码、名称、描述、启用状态、岗位账号、派发状态）与人员/摄像头两块只读明细表，无任何写操作入口；验证：`admin` 与 `post-lab` 登录后 `/areas` 每行都能看到并点击“详情”，弹窗内无新增/编辑/删除/启停按钮。
- [x] 1.3 实现明细加载：打开弹窗时按 `areaId` 并行取人员与摄像头；有 `account:view` 用 `listStaffManage`（`includeDisabled=true`，展示姓名、电话、在职状态），否则用 `listStaff`（只展示姓名）；摄像头用 `listCameras()` 按 `areaId` 前端过滤；验证：管理员详情人员区含电话与在职状态，`post-lab` 详情只有姓名且 Network 中 `GET /staff` 不带 `includeDisabled=true`，两个账号摄像头区行数与列表“摄像头数”一致。
- [x] 1.4 实现加载失败与重试：任一明细请求失败时弹窗保留并显示错误提示与重试按钮，不显示空明细；验证：mock `GET /staff` 或 `GET /cameras` 返回 500 时弹窗出现错误提示，点重试后明细正常显示，列表页不受影响。

## 2. 测试与用例台账

- [x] 2.1 新增 `tests/ui/test_TC-09-05.mjs`：管理员打开教学楼详情，断言区域基本信息、3 名在岗人员含电话与在职状态、摄像头数与列表列一致、无写操作按钮；验证：用例 0 FAIL，报告写入 `tests/reports/run_TC-09-05_ui.md`。
- [x] 2.2 在同一用例中增加岗位账号场景：`post-lab` 打开详情，断言人员区只有姓名、请求不带 `includeDisabled=true`、无写操作按钮；验证：`node tests/ui/test_TC-09-05.mjs` 0 FAIL，两种权限场景均通过（12/12 PASS，加载失败重试 3 项亦通过）。
- [x] 2.3 在 `tests/CASES.md` 新增 TC-09-05 一行，写明详情展示与权限降级断言；验证：用例表列数一致，`run_all.cmd` 全量回归 0 FAIL。

## 3. 文档与集成验证

- [x] 3.1 在 `docs/07-进度.md` 的“最近变更”增加本变更一行，并在相关模块状态行补上“区域详情只读弹窗”；验证：`docs/04-接口契约.md` 与 `docs/schema.sql` 未改，文档与 specs 口径一致。
- [x] 3.2 运行 `tests\run_all.cmd` 全量回归，确认 API、UI、单元三组通过且数据回到基线；验证：报告 ALL PASS、0 FAIL（78 API + 全部 UI + 2 unit），新增用例 `run_TC-09-05_ui.md` 已生成且为当轮结果，基线恢复。

## Workflow follow-up

- 用户 review 后按项目流程归档本变更，合并 delta 到 `openspec/specs/`。

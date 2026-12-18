# Tasks

## 1. 后端账号校验与种子

- [x] 1.1 改 `server/app/services/users.py::_validate_account_binding`：`personal` 分支删除"缺 staffId 抛 40001"，保留"传了必须存在""不得传 areaId"；`post` 分支不动。验证：`pytest tests/api/test_TC-01-03.py -q` 通过，且新增不传 staffId 的个人账号返回 HTTP 200、`staffId=null`
- [x] 1.2 改 `server/scripts/init_data.py`：`admin`/`admin01` 的 `staff_id` 改为 `None`，删除"staff 表缺 id=1 退出"的前置检查；幂等逻辑不变。验证：在临时库或核对脚本输出，两个管理员 `staff_id` 为 NULL，重复运行不覆盖已有账号
- [x] 1.3 更新 `docs/04-接口契约.md` 账号新增/修改段落：`staffId` 由必填改为可选、传值须存在、`areaId` 仍禁止。验证：`grep -n "个人账号.*必须.*staffId\|必须绑定人员" docs/04-接口契约.md` 无旧口径残留，新段落写明可选

## 2. 前端账号表单

- [x] 2.1 改 `web/src/views/AccountsView.vue`：`formRules.staffId` 删除 `required`，"绑定人员" `el-select` 加 `clearable`，标签提示"（可选）"；`handleTypeChange`/`resetForm` 逻辑保留。验证：`test_TC-01-03.mjs` 与新增/编辑账号两屏：绑定人员留空可保存，请求体不含 staffId 或为 null；岗位账号所属区域仍必填
- [x] 2.2 更新 `web-account-management` 对应 UI 测试：台账中不存在"清空绑定人员应报错"的旧断言，故新增 `tests/ui/test_TC-07-01.mjs`，验证绑定人员留空可保存、编辑不发拦截、岗位账号所属区域仍必填。验证：`tests/ui/test_TC-07-01.mjs` 10 PASS / 0 FAIL，`tests/ui/test_TC-01-03.mjs` 全绿

## 3. 后端 spec 与业务口径

- [x] 3.1 核对 `event-review`/`task-cancel`/`task-dispatch` 三份 delta spec 的 MODIFIED 需求名与场景名与原 spec 完全一致（本 change 里已修正过一次）。验证：`openspec validate allow-personal-account-without-staff` 无 ERROR、无 archive 拒绝的 INFO
- [x] 3.2 运行时代码 `resolve_staff_id` 与 `_latest_reviewers` 不改，确认个人账号 `staff_id=null` 时写入 NULL、复核人回退账号姓名。验证：API 全量回归中 admin 新发生复核/复查的 `reviewer` 为"张伟"

## 4. 测试断言（新发生操作改 null，历史记录保留）

- [x] 4.1 改 API 测试里 admin 新发生操作的断言：`test_TC-04-01/02/03/04/06/08`、`test_TC-06-01/06`、`test_TC-11-11`、`test_TC-12-01/02` 中新增 `event_review`/`task_progress`/`disposal_feedback` 的 `staff_id` 从 1 改为 null，相关说明文字同步。验证：`pytest tests/api/test_TC-04-01.py tests/api/test_TC-12-01.py -q` 通过
- [x] 4.2 核对个人账号展示断言：`test_TC-03-02.py`、`test_TC-08-06.py` 中的"王强"全部来自基线历史归档事件 181，没有新发生复核断言，按设计保留；`TC-10-03` 历史离职断言亦保留。验证：三个测试在 6.1 全量回归中全绿
- [x] 4.3 改 admin 账号属性断言：`test_TC-01-01.py`、`test_TC-01-03.py`、`test_TC-12-02.py` 中"绑定 staff_id=1"改为"未绑定"；`test_TC-01-03` 创建个人账号的正例改用显式 `staffId=2`。验证：三个测试全绿
- [x] 4.4 核对 UI 断言：`test_TC-03-02.mjs`、`test_TC-08-06.mjs` 的"王强"均来自历史归档事件 181，按设计保留；无新发生展示需改。验证：两个 UI 用例在 6.2 全量回归中全绿
- [x] 4.5 同步 `tests/CASES.md` 对应用例描述与前置文字（20 行），TC-10-03 历史归因条目保留。验证：`grep -n "staff_id=1" tests/CASES.md` 仅剩 TC-10-03

## 5. 课程文档对齐

- [x] 5.1 改 `docs/course/用例规约表.md`：UC-07 基本事件流第 3–4 步与业务规则 1、UC-04 业务规则 5、UC-11 业务规则 1，把"个人账号必须绑定人员"改为"可绑定可不绑定；未绑定时 staff_id 记 null，复核人显示账号姓名"，保留"一人一号"术语并重定义。验证：三处旧口径 grep 无残留
- [x] 5.2 按 README 的 HTML→DOCX 链路重导受影响文档：03/04/05（01/02/07 无旧口径）。验证：三份 docx preflight/verify 全通过、图片内联，表述与 md 一致

## 6. 全量回归与验收

- [x] 6.1 跑 API 全量：`tests/run_all.cmd`（或等价 pytest 全量），核对测试报告中 admin 新发生操作断言为 null/张伟、历史断言仍为王强，0 FAIL。验证：报告末行 ALL PASS
- [x] 6.2 跑 UI 全量并抽查一屏：`test_TC-07-01.mjs` 覆盖新增不绑人账号、编辑留空保存、岗位账号区域必填；历史列表"王强"仅来自基线归档记录，新复核显示"张伟"已由 6.1 复核探针确认。验证：UI 报告 0 FAIL
- [x] 6.3 核对库状态未污染：`SELECT username,staff_id FROM user WHERE username IN ('admin','admin01')` 均为 NULL；事件/任务/复核记录数与基线一致（13/5/9）。验证：SQL 输出符合

## Workflow follow-up

- 归档本 change：`openspec archive allow-personal-account-without-staff`（delta 合并回 `openspec/specs/`）。
- 归档后把 OpenSpec 技能从 `.codebuddy/skills`、`.agents/skills` 同步回 `.workbuddy/skills`（项目既有约定）。
- 更新 `docs/07-进度.md` 当前阶段与最近变更，追加项目工作日志。

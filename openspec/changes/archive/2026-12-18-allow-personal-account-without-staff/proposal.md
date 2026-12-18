# Proposal: allow-personal-account-without-staff

## Why

种子脚本 `server/scripts/init_data.py` 把两个管理员账号 `admin`/`admin01` 写死为 `staff_id=1`（王强，教学楼保安），导致管理员复核后历史查询的"复核人"显示王强而不是账号姓名张伟。这违反 `docs/schema.sql` 的原始设计——`event_review.staff_id` 注释为"实际操作人；个人账号可空"，手工插入示例里 admin 就是 `personal, NULL, NULL`，管理员本不绑自然人。

前端 `AccountsView.vue` 把"绑定人员"设为个人账号必填、下拉只列安保人员，后端 `_validate_account_binding` 对个人账号缺 `staffId` 抛 40001，两份 spec 与 `docs/04` 又把这条写成了契约。于是错误数据被层层固化成"设计如此"：手动改库让管理员不绑人，只要在账号管理里编辑一次就会被强制绑回某个保安。根因是账号模型把"个人账号"和"必须绑定安保人员"焊死，而不是一次数据错误。

## What Changes

- 放开个人账号的 `staffId` 约束：新增/修改个人账号时 `staffId` 从必填改为可选；传入时必须存在，不传或传 `null` 合法，`areaId` 仍禁止。岗位账号规则不变（必须指定本区域唯一启用岗位账号、不得绑人）。
- 前端账号管理弹窗"绑定人员"从必填改为可选，标签可加"（可选）"，允许清空；清空后保存不再拦截。岗位账号"所属区域"仍必填。
- 种子脚本 `init_data.py` 的 `admin`/`admin01` 不再写死 `staff_id=1`，改为 `staff_id=None`；幂等口径不变。
- 复核/取消/反馈/复查等"个人账号取 `user.staff_id`"的路径无需改代码：`resolve_staff_id` 本就返回 `user.staff_id`，值为 `None` 时写入 `staff_id=NULL`；事件详情与历史列表的复核人按既有 `staff_name or real_name` 回退显示账号姓名。
- **不改动任何历史数据**：基线里已有的 `event_review`/`task_progress` 的 `staff_id=1` 是当时的真实归因，`TC-10-03`（离职后历史姓名保留）等用例依赖它，保持原样。本变更只影响此后新发生的个人账号操作与管理员账号绑定。
- 同步 5 份 capability 的 spec、`docs/04`、`docs/08`、`docs/10` 与受影响的测试断言（admin 新发生操作的 `staff_id` 从 1 改为 `null`、`reviewer` 从"王强"改为"张伟"）；用作"个人账号取绑定人员"验证的用例改用显式绑定了 staff 的个人账号，不依赖 admin。

## Capabilities

### New Capabilities

无。

### Modified Capabilities

- `account-management`：个人账号新增与资料修改的 `staffId` 由必填改为可选；`admin01` 初始化绑定改为 `null`；列表 `admin` 项 `staffId`/`staffName` 改为 `null`。
- `web-account-management`：新增/编辑弹窗"绑定人员"必填改可选，清空不再拦截；前端校验失败场景里移除"清空绑定人员应报错"。
- `event-review`：`个人账号复核不传 staffId` 场景改为"管理员个人账号未绑定自然人"，`event_review.staff_id` 由 1 改为 `null`，详情复核人显示账号姓名。
- `task-cancel`：个人账号取消任务时 `task_progress.staff_id` 允许为 `null`（管理员未绑人）。
- `task-dispatch`：个人账号提交反馈/复查时 `disposal_feedback.staff_id`、`event_review.staff_id` 允许为 `null`（管理员未绑人）。

## Impact

- 代码：`web/src/views/AccountsView.vue`（校验规则）、`server/app/services/users.py`（`_validate_account_binding`）、`server/scripts/init_data.py`（种子）。`server/app/services/events.py`/`tasks.py` 的 `resolve_staff_id` 与复核人回退逻辑不动。
- 文档：`docs/04-接口契约.md` §账号新增/修改、`docs/08-运行方式与账号清单.md` §4（已先行修正）、`docs/10-演示与答辩准备.md` §4 答辩口径（已先行修正）。`docs/schema.sql` 表结构无需改（`staff_id` 本就 nullable），手工示例与注释已符合目标状态。
- 测试：`tests/api/` 与 `tests/ui/` 中 admin 新发生操作的断言；`tests/CASES.md` 对应描述；基线 SQL 仅同步 admin/admin01 两个账号行的 `staff_id=NULL`（历史业务记录保留），当前库已手工执行同样修正。
- **与小组《用例规约表》存在冲突**：`docs/course/用例规约表.md` UC-07 基本事件流第 3–4 步与业务规则 1 写"个人账号（一人一号，绑定自然人 staff）""个人账号必须绑定人员"；UC-04 业务规则 5、UC-11 业务规则 1 写"个人账号的 staffId 由服务端取账号绑定人员"。对齐建议：把这三处改为"个人账号可绑定自然人，也可不绑定；未绑定时 `staff_id` 记 null，复核人显示账号姓名"，并明确"一人一号"指登录账号与人不共用，不再等于强制绑定。此项纳入本变更的文档同步任务，避免答辩时课程文档与系统行为不一致。
- 不新增依赖、不改数据库表结构、不影响岗位账号全链路与算法服务。

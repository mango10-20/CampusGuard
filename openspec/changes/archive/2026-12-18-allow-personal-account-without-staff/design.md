# Design: allow-personal-account-without-staff

## Context

动机见 proposal.md。当前状态：`user.staff_id` 字段在 `docs/schema.sql` 本就 nullable，`event_review.staff_id`/`task_progress.staff_id`/`disposal_feedback.staff_id` 也都 `DEFAULT NULL` 且外键 `ON DELETE SET NULL`，数据模型已支持个人账号不绑人。卡点在三处校验与一份种子数据：

- `server/app/services/users.py::_validate_account_binding` 对 `personal` 强制 `staff_id is not None`；
- `web/src/views/AccountsView.vue` 的 `formRules.staffId` 为 `required: true`；
- `server/scripts/init_data.py` 把 `admin`/`admin01` 写死 `staff_id=1`。

业务运行时代码无需改：`server/app/services/events.py::resolve_staff_id` 对 `personal` 直接 `return user.staff_id`，`_latest_reviewers` 用 `staff_name or real_name` 回退，`tasks.py` 各动作统一走 `resolve_staff_id`。这正是当前库手工把 admin 改成 `staff_id=NULL` 后，复核人正确显示"张伟"的原因。

## Goals / Non-Goals

- Goals：让个人账号 `staffId` 在新增/编辑时可选；两个管理员种子不绑自然人；对外文档与测试断言与新行为一致。
- Non-Goals：不改岗位账号任何规则；不改数据库表结构与外键；不重写运行时 `resolve_staff_id`/复核人回退逻辑；**不改历史数据**（基线里已有的 `staff_id=1` 记录保留）；不重建基线 SQL；不引入新依赖。

## Decisions

1. **只放宽 personal 的 staffId 必填，不动岗位账号互斥规则。** `_validate_account_binding` 里 `personal` 分支删去 `staff_id is None` 的拒绝，保留"传了就必须存在"与"不得传 areaId"；`post` 分支原样。理由：管理员/领导账号需要不绑人，但岗位账号必须靠区域唯一定位，两者约束独立。备选"给管理员新增第三种 account_type"被否——会牵动所有权限、菜单、登录分支，远超本切片。
2. **前端把"绑定人员"改为可选，下拉加 clearable。** `formRules.staffId` 删除 `required`，`el-select` 加 `clearable`，标签提示"（可选，管理员等账号可不绑）"。提交时 `staffId` 为 `null` 或不带，后端都能接受。备选"保留必填但塞一个虚拟人员"被否——正是当前 bug 的来源。
3. **种子脚本管理员改为 `staff_id=None`。** `init_data.py` 的 `admin` 与 `admin01` 两条记录去掉 `staff_id=1`，并删除"staff 表缺少 id=1 则退出"的前置检查（管理员不再依赖人员 1）。幂等逻辑不变。
4. **历史业务记录不动，基线的账号行对齐新模型。** 基线 `baseline_20261216_233401.sql` 里的 `event_review`/`task_progress` 的 `staff_id=1` 是历史真实归因，`TC-10-03` 依赖它验证"离职后姓名保留"，保持原样。但基线中 `user` 表的 admin/admin01 两行 `staff_id` 改为 `NULL`，因为 `run_all.cmd` 每次运行都会从该文件恢复；若不同步这两行，回归测试会在恢复后重新绑回王强、与新断言冲突。这一改动只影响账号绑定，不改写任何历史业务记录。
5. **测试断言按"新发生操作"与"历史记录"分两类处理。** 新发生的复核/复查/反馈/取消：admin 的 `staff_id` 从 1 改为 `null`、`reviewer`/`staffName` 从"王强"改为"张伟"（列表回退账号姓名）。依赖基线的历史断言（如 `TC-10-03` 事件 176、`TC-03-02`/`TC-08-06` 的历史归档事件）保留"王强"不动。用作"个人账号取绑定人员"正例的用例改用显式 `staffId=2` 创建的个人账号，不再借 admin 的 `staff_id=1`。
6. **文档同步范围**：`docs/04` 账号新增/修改契约（staffId 可选）、`docs/08`（已先行修正）、`docs/10`（已先行修正）、`docs/course/用例规约表.md` UC-04/UC-07/UC-11（与小组规约对齐，见 proposal Impact）。`docs/schema.sql` 无需改结构。

## Risks / Trade-offs

- [风险] 改后存量个人账号若原本依赖 admin 的 `staff_id=1` 做归因展示，历史页会出现同一事件不同复核人（旧王强、新张伟）。→ 缓解：这是数据模型允许的（历史记当时归因），答辩口径写清"历史记录不追溯改写"；`TC-10-03` 继续锁住旧记录的姓名保留行为。
- [风险] 用例规约表是小组共同文档，单方面改可能与组员口径不一致。→ 缓解：proposal 已列对齐建议，apply 时只改三处明确冲突的措辞，不重写整份规约；保留"一人一号"术语但重新定义。
- [风险] 基线 SQL 若只改账号行而不动业务记录，历史归因与新归因会共存。→ 缓解：这是数据模型允许的行为，`docs/08` 常见问题已写明；`TC-10-03` 继续锁住历史记录的姓名保留，`TC-04-01` 等锁住新记录写 NULL。
- [取舍] 不新增 `account_type` 或"是否绑人"标志位，用 `staff_id IS NULL` 本身表达"未绑定"，最小改动。

## Migration Plan

1. apply 阶段按 tasks.md 顺序改代码、spec、docs、测试断言。
2. 当前库已是目标状态（admin/admin01 `staff_id=NULL`），无需迁移脚本；若从旧库恢复，执行上述 UPDATE。
3. 验证：`openspec validate allow-personal-account-without-staff` 通过；API 全量回归通过（admin 新发生操作断言 null/张伟，历史断言王强保留）；UI 关键路径通过；前端新增不绑人账号、编辑清空绑定人员两屏可操作。
4. 回滚：代码层 git revert；数据层当前库若要回到旧绑定，执行 `UPDATE user SET staff_id=1 WHERE username IN ('admin','admin01');`（仅演示回滚用，不推荐）。

## Open Questions

无。

# Tasks

## 1. 现象类场景级判定（vision/rules.py）

- [x] 1.1 改 `vision/rules.py` 的 `_process_presence`：`self._presence[(cameraCode, ruleId)]` 改为单候选（不再按 targetId 分桶），每帧取达标检测中 `conf` 最高的一条；命中累加 `frames`/刷新 `last_t`、未命中 `gap += 1` 超 `maxGapFrames` 关闭并重置；`targetId` 固定 `B{regionId或0}-FULL`；保留 `confirmFrames`/`minDurationSec`/`maxGapFrames`/`cooldownSec`、`_update_event`/`_open_event`/`_close_event` 与 `reset_camera` 清理口径；同步模块顶部 docstring（去掉 32px 网格描述）
- [x] 1.2 更新 `vision/tools/test_rules.py`：把 `B0-`、`B0-14-6` 类量化断言改为 `B0-FULL`，新增「中心框抖动跨 32px 边界仍只开一条事件且 targetId 恒为 B0-FULL」「同帧多个达标框取最高 conf、低 conf 不影响计数」两条；验证：`D:\software\Anaconda3\envs\torch241_cu124\python.exe vision/tools/test_rules.py` 末行 `TOTAL 34 passed, 0 failed`（或按实际条数，0 failed），`D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\unit -q` 2 passed
- [x] 1.3 核对 `tests/unit/test_vision_refs.py` 的 docstring 语法：`py_compile` 与 `pytest tests/unit -q` 均已通过（首行已是 raw string）；若 apply 过程中复现 SyntaxError，仅修正 docstring 字面量，不改测试逻辑

## 2. 文档同步

- [x] 2.1 更新 `docs/05-状态机与业务规则.md` §5.3 去重描述（第 220 行）：现象类 `targetId` 改为场景级固定 `B{regionId或0}-FULL`，说明火烟框抖动导致网格身份漂移的动机；更新 `docs/04-接口契约.md` §8 字段表 `eventKey` 行（第 692 行）为同一口径；不修改 `schema.sql`/`docs/03`；验证：`grep -n '32px\|round(cx/32)\|B{regionId或0}-{round' docs/04-接口契约.md docs/05-状态机与业务规则.md` 无残留，且两处均写 `B{regionId或0}-FULL`
- [x] 2.2 回填 `docs/07-进度.md`：模块表新增/修改对应行与验证证据、当前阶段、下一步（清除 `simplify-presence-scene-level` 待 propose 表述）、最近变更；追加项目日志；验证：`grep -n 'simplify-presence-scene-level' docs/07-进度.md` 显示状态已更新，且「下一步」不再要求 propose 本变更

## 3. 回归验收

- [x] 3.1 运行 `tests\run_all.cmd` 全量回归（27 API + 8 UI + 2 unit）确认 ALL PASS、跑前后基线恢复；验证：输出末行 `ALL PASS`，`tests/reports/run_all_*.log` 无 FAIL
- [x] 3.2 核对变更范围：`git status --short` 仅出现 `vision/rules.py`、`vision/tools/test_rules.py`、`docs/04`、`docs/05`、`docs/07`、`openspec/changes/simplify-presence-scene-level/**`（以及 `tests/unit/test_vision_refs.py` 若确有 docstring 修正）；`openspec validate simplify-presence-scene-level --strict` 通过

## Workflow follow-up

- 归档时把 `vision-detection` delta 同步到 `openspec/specs/vision-detection/spec.md`，核对 `openspec validate --specs --strict` 全过、`docs/07` 与项目日志已回填。
- `cam01`/`cam04` 素材缩放还原另起一步，不属于本 change。
- P1 测试用例选补待定。

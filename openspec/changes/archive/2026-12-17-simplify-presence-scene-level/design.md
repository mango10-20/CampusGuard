# Design: simplify-presence-scene-level

## Context

现状见 `vision/rules.py`：

- `_PresenceCandidate` 按 `targetId` 分桶存在 `self._presence[(cameraCode, ruleId)][targetId]` 里，`targetId = B{regionId或0}-{round(cx/32)}-{round(cy/32)}`。
- 同一条规则在同一路摄像头里可以同时有多个候选，中心抖动跨网格就会新建一个桶；旧桶按 `maxGapFrames` 超时关闭。
- `_process_tracking`（跟踪类：`intrusion`/`illegal_park`/`fire_lane`）使用 `_track_rules` 与 `TRK-xxxx`，与本次无关。
- `eventKey = cameraCode|ruleId|eventType|targetId` 是上报去重键，业务后端按「同一 `event_key` 且 `end_time IS NULL` 唯一活跃」处理（`services/infer.py`），数据库无唯一索引，`event_key` 仅普通索引，无 DDL 需求。

## Goals / Non-Goals

**Goals:**

- 现象类规则（`confirmFrames > 0`）每个 `(cameraCode, ruleId)` 只维护一个场景级计数器；同一场景持续出现只开一条事件。
- 保持 `confirmFrames` / `minDurationSec` / `maxGapFrames` / `cooldownSec` / 生效时段 / 等级升级 / 快照与片段行为不变。

**Non-Goals:**

- 不改跟踪类规则、`_update_tracks`、`_process_tracking`、`_region_hit_state`。
- 不改业务后端、前端、数据库结构；不做旧 `event_key` 迁移。
- 不改 `cam01`/`cam04` 素材（另起一步）。

## Decisions

1. **单计数器数据结构**：`self._presence[(cameraCode, ruleId)]` 从 `dict[targetId, _PresenceCandidate]` 简化为单个 `_PresenceCandidate`（或 `None`）。每帧只更新这一个候选；不再遍历候选字典，省掉多桶关闭逻辑。
   - 备选：保留字典但只往固定 `B…-FULL` 写一个键——可行但留下无意义的分桶遍历与清理代码，放弃。
2. **目标选择**：每帧遍历本帧专项检测，筛 `cls_name in class_names` 且 `conf >= confThreshold`，取最高 `conf` 的一条（并列取先遍历到的）。没有任何达标检测即视为未命中。
   - 备选：对多个达标框求和/取面积最大——规则语义只要求「现象存在且置信度过阈值」，取最高 `conf` 与现有 `best` 逻辑一致，改造成本最小。
3. **事件身份**：`targetId` 固定 `B{regionId或0}-FULL`（规则 `regionId` 缺省为 0，与现有 `region_or_zero` 一致），`eventKey = cameraCode|ruleId|eventType|targetId`。同一规则重新开启仍沿用同一 key（关闭后在冷却期外可再次 open，和现有 `reopen-presence` 用例一致）。
4. **状态机时序**：
   - 命中：
     - 无候选 → 建候选 `frames=1, first_t=t, last_t=t, gap=0, conf/bbox`；
     - 有候选 → `frames += 1, last_t = t, gap = 0, conf/bbox = 本帧最佳`。
     - 存在活跃事件 → 走 `_update_event`（沿用每秒最多一次）；
     - 无活跃事件且 `frames >= confirmFrames`、`t - first_t >= minDurationSec`、`not in_cooldown(key)` → `_open_event(..., first_t, t, ...)`。
   - 未命中且无候选 → 无事发生；
   - 未命中且有候选 → `gap += 1`；`gap > maxGapFrames` 时若有活跃事件则 `_close_event`，并丢弃候选；否则保留候选等待恢复。
   - 与现状差异仅在「同一帧里位置变了」不再切换候选/不拆事件；帧数、持续时长、容忍中断、冷却判定公式不变。
5. **清理路径**：`reset_camera` 仍按 `(cameraCode, *)` 清空 `_presence`；`finish_camera` 关闭活跃事件不变；冷却表 `_cooldown` 仍以 `eventKey` 为键。
6. **文档同步**：
   - `openspec/specs/vision-detection/spec.md` 的「连续帧类规则」Requirement 在归档时按 delta 更新；
   - `docs/05-状态机与业务规则.md` §5.3 第 220 行：改成场景级固定 `B{regionId或0}-FULL`，说明理由（火烟框抖动导致网格身份漂移、拆事件/漏报）；
   - `docs/04-接口契约.md` §8 字段表 `eventKey` 行：连续帧类 `targetId` 改为 `B{regionId或0}-FULL`；
   - `schema.sql` / `docs/03` 无变化。
7. **测试断言**：`vision/tools/test_rules.py` 现有的 `B0-`、`B0-14-6` 类断言改为 `B0-FULL`；新增两条：
   - 中心框左右抖动跨 32px 边界仍只开一条事件、targetId 恒为 `B0-FULL`；
   - 同帧多个达标框取最高 conf、低 conf 不影响计数。
   `vision/tools/test_reporter.py` 里的 `B0-14-6` 只是任意的 `RuleEvent` 样例字符串、只验证载荷透传，不需要改。

## Risks / Trade-offs

- [R1 旧数据 `event_key` 仍是 `B0-xx-yy`，新事件 key 为 `B0-FULL`] → 旧事件已关闭（`end_time` 非空），按活跃期唯一语义并不冲突；不做回填，只影响历史记录里的 `target_id` 展示，无功能影响。
- [R2 同一规则场景内出现两处独立现象（例如两团火）只报一条] → 这是期望行为：现象类按画面级「有火/有烟」上报，由人复核；合并后少报点位置信息，但不再拆成两条重复事件，符合「疑似事件 + 人工复核」的定位。
- [R3 任一帧取最高 conf 会掩盖同一帧的另一类达标类别] → 规则已限定 `class_names`（如 `fire` 与 `flame` 同属火），不混淆事件类型；且原来也只有一个 `best` 参与计数。
- [R4 `tests/unit/test_vision_refs.py` 的 docstring 语法] → 当前文件首行已是 raw string（`r"""`），`py_compile`/`ast.parse` 通过、`pytest tests/unit` 2 passed；apply 时若复现 SyntaxError，仅修正 docstring 字面量，不改测试逻辑。

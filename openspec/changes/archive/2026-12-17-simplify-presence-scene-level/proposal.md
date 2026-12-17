# Proposal: simplify-presence-scene-level

## Why

现象类规则（`fire`、`smoke`，连带 `fall`）当前把事件身份绑在「32px 网格量化后的检测框中心」上（`targetId = B{regionId或0}-{qx}-{qy}`）。火焰、烟雾的检测框中心不稳定，轻微抖动就会让中心跨过网格边界，换到新的 `targetId`：候选计数器从头累计（漏报）或同一场景拆成多条并行事件（重复上报）。现象类判定关心的是「画面里是否持续出现该现象」，不关心某个人或某团火的精确位置，网格身份与判定意图不匹配。

## What Changes

- `vision/rules.py` 的 `_process_presence` 取消 32px 网格目标身份，改为 `(camera_code, rule_id)` 场景级单计数器：每帧遍历本帧达标检测，取最高 `conf` 的一条参与累计；命中则累加帧数与持续秒数，未命中则按 `maxGapFrames` 容忍中断，超过即重置候选并关闭活跃事件。
- 现象类事件的 `targetId` 固定为 `B{regionId或0}-FULL`（规则未配区域时为 `B0-FULL`），`eventKey` 随之稳定为 `{cameraCode}|{ruleId}|{eventType}|B{regionId或0}-FULL`。
- 保留 `confirmFrames`、`minDurationSec`、`maxGapFrames`、`cooldownSec` 的语义与阈值；`level_for` 分级升级、快照/片段、上报与离线队列行为不变。
- 跟踪类规则（`confirmFrames == 0`，`intrusion`/`illegal_park`/`fire_lane`）及其 `_process_tracking` 完全不动。
- 同步更新 `openspec/specs/vision-detection/spec.md` 中现象类 `targetId` 与连续帧判定口径、`docs/05-状态机与业务规则.md` §5.3 去重描述、`docs/04-接口契约.md` §8 `eventKey` 字段说明；`vision/tools/test_rules.py` 的量化断言改为场景级断言。
- 顺手核对 `tests/unit/test_vision_refs.py` 的 docstring 语法（当前已可编译，若仍存在异常一并修正）。
- 不改数据库结构（`event.event_key` 仍为变长字符串，无 DDL），不改业务后端接口与前端页面。

## Capabilities

### New Capabilities

（无）

### Modified Capabilities

- `vision-detection`: 连续帧类（现象类）规则的事件身份与判定口径由 32px 网格目标级改为 `(camera, rule)` 场景级单计数器，`targetId` 固定为 `B{regionId或0}-FULL`。

## Impact

- 代码：`vision/rules.py`（`_process_presence` 及模块 docstring）、`vision/tools/test_rules.py`（断言）、`tests/unit/test_vision_refs.py`（仅核对 docstring，不改引用方式）。
- 文档：`docs/05-状态机与业务规则.md` §5.3、`docs/04-接口契约.md` §8 字段表；`docs/03-数据库设计.md` 与 `schema.sql` 无字段/结构变化，不同步。
- 与小组《用例规约表》：无冲突。UC-14 只约定「连续帧/时长」等规则参数可配置，未规定 `targetId` 的生成方式；本次只改算法侧事件身份。
- 不涉及：`_process_tracking`、跟踪类规则配置、`model_version`、快照/片段生成、业务后端、前端、数据库。
- 遗留另起一步（不进本 change）：`cam01`/`cam04` 素材的缩放还原。

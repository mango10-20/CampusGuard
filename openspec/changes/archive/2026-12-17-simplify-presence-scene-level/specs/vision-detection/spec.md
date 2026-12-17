# Spec Delta: vision-detection

## MODIFIED Requirements

### Requirement: 连续帧类规则（明火、烟雾、跌倒）

`confirm_frames > 0` 的规则 MUST 使用专项模型输出，按 `class_names` 与 `conf_threshold` 匹配；判定 MUST 以 `(cameraCode, ruleId)` 为粒度的场景级单计数器进行，不按目标身份分别计数。每帧 MUST 从本帧达标检测中取 `conf` 最高的一条作为命中证据（并列时取先出现者），命中后 `targetId` MUST 固定为 `B{regionId或0}-FULL`（规则未配区域时 `regionId` 取 0），`eventKey` MUST 为 `{cameraCode}|{ruleId}|{eventType}|{targetId}`。同一计数器连续命中帧数 MUST ≥ `confirm_frames` 且持续秒数 ≥ `min_duration_sec` 才发送 `state:"open"`；允许中断不超过 `max_gap_frames` 帧，超过后 MUST 重置计数器并关闭活跃事件；命中不足或持续不足 MUST NOT 产生事件。

#### Scenario: 三路连续帧素材各产生一条事件

- **WHEN** 以 `--once` 处理 `cam01`（明火，hold 5s）、`cam03`（跌倒，hold 4s）、`cam04`（烟雾，hold 5s）素材
- **THEN** 分别产生且仅产生 1 条 `fire`（CAM-01/规则 1）、`fall`（CAM-03/规则 12）、`smoke`（CAM-04/规则 7）事件；三条事件的 `targetId` 均为 `B0-FULL`、`eventKey` 均为 `{cameraCode}|{ruleId}|{eventType}|B0-FULL`；事件在目标出现后开启、在尾部失焦后关闭，lead/tail 不产生额外事件；置信度均不低于各自规则阈值

#### Scenario: 检测框抖动跨网格边界与多框同帧不拆分事件

- **WHEN** 同一条连续帧规则逐帧命中，但检测框中心在 32px 网格边界两侧来回抖动，且某几帧同时出现多个达标检测（置信度不同）
- **THEN** 计数器不因位置变化或检测框数量变化而重置，仍累计到 `confirm_frames` 与 `min_duration_sec` 后只发送 1 次 `open`（`targetId` 固定 `B{regionId或0}-FULL`），持续命中期间按 `update` 上报；每帧仅最高 `conf` 的检测参与计数与上报

#### Scenario: 命中不足或中断超限不产生事件

- **WHEN** 规则函数收到少于 `confirm_frames` 帧的命中，或命中后连续缺失超过 `max_gap_frames` 帧再命中，或总持续小于 `min_duration_sec`
- **THEN** 不产生 `open` 状态；缺失超过 `max_gap_frames` 前不累计为已完成事件

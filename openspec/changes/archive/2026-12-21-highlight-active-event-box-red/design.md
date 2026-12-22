# Design

## Context

见 proposal.md 的 Why。`vision/infer.py::show_tick` 目前把通用模型框画青色、专项模型框画红色，事件只通过底部横幅提示。跟踪类规则的目标框来自通用模型检测（青色），触发事件后与普通车辆无法区分。

规则引擎 `vision/rules.py` 内部维护 `_active`（`eventKey -> _ActiveEvent`），每条活跃事件保存 `target_id`（如 `TRK-0001`）、`camera_code`、`bbox`、`kind`（`presence`/`tracking`）。`bbox` 在每次命中时刷新为当前帧该目标的最新检测框，与 `show_tick` 画的通用模型框是同一坐标系（480p 像素）。因此可用活跃事件的 bbox 反查当前帧该画红的检测框。

## Goals / Non-Goals

**Goals:**
- 演示窗口在跟踪类事件活跃期间，把对应目标车辆框画成红色并标注事件类型，结束后恢复。
- 着色只作用于窗口画面，不动检测、规则、上报、媒体。

**Non-Goals:**
- 不改变快照与视频片段（仍是无框原始画面）。
- 不改变专项模型框既有红色与连续帧类规则的画面行为。
- 不改变事件数据结构，不新增上报字段。

## Decisions

### 决策 1：从规则引擎活跃事件表取目标框，而非本帧事件列表

`process_tick` 拿到的 `events_by_cam` 只含本帧状态变化的事件（`open`/`update`/`close`），而 `update` 有 1 秒节流，大部分帧为空。若只用本帧事件列表，红框会闪烁。改为每帧从规则引擎读取"当前所有处于活跃状态的跟踪类事件"的 `(camera_code, bbox, event_type)`，供画框匹配，红框才能覆盖 open 到 close 整段。

备选：在 `show_tick` 里自己累积事件状态——放弃，状态机已在规则引擎维护，重复实现会漂移。

### 决策 2：用 bbox 重合匹配检测框，无需改 Detection 结构

`Detection` 只有 `cls_name/conf/bbox`，没有 track_id；跟踪目标与检测框的关联在规则引擎内部。由于活跃事件 bbox 每帧刷新为当前帧的检测框坐标，画框时直接判断"检测框 bbox 是否与任一活跃事件 bbox 相同（或足够接近）"即可命中，无需给 Detection 加 track_id 字段。匹配用 IoU 阈值（如 ≥0.9），兼容浮点误差。

备选：给 Detection 加 track_id 并在跟踪阶段回填——侵入性大，且跟踪逻辑在规则引擎内部，不值得为纯显示改动。

### 决策 3：新增纯函数做匹配，便于单测

在 `vision/rules.py` 增加 `active_event_boxes(engine, camera_code)` 返回活跃跟踪类事件的 `(bbox, event_type)` 列表，以及 `match_active_box(det_bbox, active_boxes)` 纯函数返回匹配到的事件类型或 `None`。`show_tick` 调用这两个函数决定画色。`process_tick` 把 `self.engine` 传给 `show_tick`（或由 show_tick 直接访问 runtime 的 engine）。

## Risks / Trade-offs

- [两车框重叠时可能互相串色] → 用 IoU ≥0.9 严格匹配，且只匹配同类别；演示素材车辆分离，风险低。
- [活跃事件 bbox 与当前帧检测框因跟踪抖动略有差异] → `_update_event` 每次命中都刷新 bbox，正常情况下完全一致；IoU 阈值留少量容差。
- [连续帧类事件（fire/fall）目标框] → 这些是场景级事件（`targetId` 为 `B0-FULL`），不属于跟踪类，不参与红框着色，保持原行为。

## Migration Plan

无数据迁移。改动仅涉及算法可视化，重启检测服务即可生效；不影响已有事件与数据。

## Open Questions

无。

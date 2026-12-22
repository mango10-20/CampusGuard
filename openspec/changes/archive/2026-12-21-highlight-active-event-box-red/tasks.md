# Tasks

## 1. 规则引擎暴露活跃目标框

- [x] 1.1 在 `vision/rules.py` 增加 `active_event_boxes(engine, camera_code)`，返回该摄像头当前活跃（`open` 至 `close`）且 `kind="tracking"` 的事件 `(bbox, event_type)` 列表；验证：构造含跟踪类与连续帧类活跃事件的引擎，只返回跟踪类事件且其 bbox 为当前值
- [x] 1.2 在 `vision/rules.py` 增加纯函数 `match_active_box(det_bbox, active_boxes)`，用 IoU 阈值判断检测框是否命中活跃事件框，返回命中的事件类型或 `None`；验证：单测覆盖命中、不命中、框小幅抖动仍命中、连续帧类框不参与

## 2. 演示窗口红色着色

- [x] 2.1 修改 `vision/infer.py::show_tick`，接收规则引擎并按帧调用 1.1/1.2：命中的通用模型框画红色边框并标注事件类型，未命中保持青色；`--show-classes` 过滤与横幅逻辑不变；验证：构造一帧含两辆车、其中一辆命中活跃事件，确认只有该车框为红色且标注事件类型
- [x] 2.2 在 `vision/infer.py::process_tick` 把规则引擎传给 `show_tick`，保证每帧取到最新活跃框；验证：消防通道占用素材跑 `--service --show`，占用车在整个事件期间持续红框，事件结束后恢复青色，其他车辆始终青色

## 3. 回归验证

- [x] 3.1 运行 `vision/tools/test_rules.py` 全量用例，验证：全部通过，含新增的活跃框查询与匹配用例
- [x] 3.2 运行 `openspec validate highlight-active-event-box-red --strict`，验证：严格校验通过

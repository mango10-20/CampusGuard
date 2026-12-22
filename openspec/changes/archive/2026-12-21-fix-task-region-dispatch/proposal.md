# Proposal

## Why

上传视频检测任务里，网页设置的检测区域（禁停区等）没有生效：CAM-05 一段消防通道视频触发 4 条占用事件，其中 3 辆远处停车区的车明显在禁停区梯形之外。根因是领任务接口下发的规则缺少 `regionId`，算法侧 `rule.get("regionId")` 为空时按"无区域"处理，任何静止车辆都算占用；同时 `--no-sync-config` 让算法只用本地 YAML 的旧区域，页面改动无法进入任务链路。

## What Changes

- 领任务接口 `GET /api/v1/infer/tasks/next` 下发的规则补齐 `regionId` 与 `cameraCode`，字段与配置导出端点口径一致。
- 领任务响应新增 `regions` 段，下发该摄像头当前启用的检测区域（含归一化顶点、bufferPx、启用状态），使任务自带区域快照。
- 算法侧执行任务时，用任务下发的 `regions` 覆盖本地配置中的区域，再用带 `regionId` 的规则构造规则引擎；无区域下发的任务维持现有行为。
- 同步更新接口契约文档 §8.5 的领取任务响应示例。
- 补充 API 用例验证下发字段与区域快照，补充算法侧用例验证带区域规则的判定不再误报区域外目标。

## Capabilities

### New Capabilities

无。

### Modified Capabilities

- `detection-task`: 领任务响应新增 `regions` 段，规则下发补齐 `regionId`/`cameraCode`，使算法层拿到完整判定配置。
- `vision-detection`: 任务执行时使用任务自带区域快照与规则里的 `regionId` 做区域判定，区域外目标不再计入占用类事件。

## Impact

- 后端：`server/app/services/detection_tasks.py`（`claim_next_task` 的响应组装）。
- 算法：`vision/infer.py`（`execute_detection_task` 的任务配置构造）。
- 文档：`docs/04-接口契约.md` §8.5。
- 测试：`tests/api/test_detection_task.py` 增加下发字段断言；`tests/unit/` 或算法侧回归增加区域判定用例。
- 兼容性：新增字段为增量，不改变任务状态流转与事件上报格式；无 `regions` 或无 `regionId` 的旧任务仍按原逻辑执行。

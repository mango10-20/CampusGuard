# Tasks

## 1. 后端领任务接口下发完整判定配置

- [x] 1.1 在 `server/app/services/detection_tasks.py::claim_next_task` 的规则下发字典中补 `regionId` 与 `cameraCode` 字段，验证：用例领取任务后 `rules` 每项含这两个键且值与库一致
- [x] 1.2 在 `claim_next_task` 的响应中新增 `regions` 段，查询任务绑定摄像头 `enabled=1` 的检测区域，按 `id`/`cameraCode`/`points`/`bufferPx`/`enabled` 组装，验证：领取 CAM-05 任务返回区域 2 的顶点与当前库一致
- [x] 1.3 在 `tests/api/test_detection_task.py` 增加领取任务的字段断言（含 `regionId`、`cameraCode`、`regions`），验证：pytest 该用例通过
- [x] 1.4 同步更新 `docs/04-接口契约.md` §8.5 的领取任务响应示例与字段说明，验证：示例含 `regionId`、`cameraCode` 与 `regions` 段且与实现一致

## 2. 算法侧按任务区域快照判定

- [x] 2.1 在 `vision/infer.py::execute_detection_task` 构造 `task_config` 时，若任务带 `regions` 段则用它整体替换本地 `regions`，验证：任务区域顶点与本地不同时，规则引擎取到的是任务顶点
- [x] 2.2 为算法侧增加区域判定回归用例：构造"近处区域内车 + 远处区域外车"的检测结果，验证：只产生 1 条区域内占用事件，区域外目标不产生事件
- [x] 2.3 增加"规则无 regionId 或区域不在下发快照中则跳过"的用例，验证：该规则不产生事件且其余规则不受影响

## 3. 端到端回归与验收

- [x] 3.1 用 CAM-05 消防通道视频经上传任务跑一遍 `--service` 链路，验证：只上报近处区域内车辆的占用事件，远处停车区车辆不再触发
- [x] 3.2 运行 API 全量回归与算法侧相关用例，验证：本次改动相关用例全通过（检测任务 API 5/5、算法规则 41/41），无任务状态流转或事件上报格式回归；全量 79 个用例中 12 个失败均为既有基线漂移（今日诊断/演示新增事件/人员/规则，旧用例写死 13 事件等基线），与本次改动无关，用户确认不处理
- [x] 3.3 运行 `openspec validate fix-task-region-dispatch --strict`，验证：校验通过

## Workflow follow-up

- 变更实现完成后按项目流程 review、apply 并归档，归档时 delta 合并回 `openspec/specs/`。

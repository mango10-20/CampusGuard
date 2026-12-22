# Spec Delta

## MODIFIED Requirements

### Requirement: 算法领取与完成任务

系统 MUST 提供内部接口 `GET /api/v1/infer/tasks/next` 与 `POST /api/v1/infer/tasks/{taskId}/finish`，沿用 `/infer/*` 共享令牌与本机或私网来源限制，不读取 JWT。`next` MUST 返回一条 `queued` 任务（含摄像头编号、规则所需配置与原始视频路径），没有则返回 `data: null`；返回的 `rules` MUST 包含每条规则的 `regionId` 与 `cameraCode`，并 MUST 额外包含 `regions` 段，内容为任务绑定摄像头当前启用的检测区域（含 `id`、`cameraCode`、`points`、`bufferPx`、`enabled`），使算法层无需读取本地配置即可按页面当前设置判定。`finish` MUST 接收 `eventCount` 与可选 `errorMessage`，把任务置为 `done`（成功）或 `failed`（带错误信息）。非法状态流转 MUST 返回 HTTP 409 `40901`。

#### Scenario: 领取一条排队任务

- **WHEN** 常驻算法层携带正确内部令牌从本机调用 `next`，且存在 `queued` 任务
- **THEN** HTTP 200、`code` 为 0，`data` 含任务详情，任务状态在服务端置为 `running`

#### Scenario: 领取任务携带完整区域判定配置

- **WHEN** CAM-05 配有一条绑定区域 2 的 `fire_lane` 规则且该摄像头启用该区域，算法层领取 CAM-05 的任务
- **THEN** 返回 `rules` 中该规则含 `regionId=2` 与 `cameraCode=CAM-05`，`regions` 段含区域 2 的 `points`、`bufferPx`、`enabled`，其值与当前库中配置一致

#### Scenario: 页面改动区域后新任务立即反映

- **WHEN** 管理员修改 CAM-05 禁停区顶点后上传并启动新任务，算法层领取该任务
- **THEN** 下发 `regions` 中该区域的 `points` 为修改后的顶点，不依赖算法侧本地配置是否已同步

#### Scenario: 队列为空

- **WHEN** 算法层调用 `next` 但无 `queued` 任务
- **THEN** HTTP 200、`code` 为 0，`data` 为 `null`，不产生任何写入

#### Scenario: 完成任务并记录事件数

- **WHEN** 算法层调用 `finish` 上报 `eventCount` 为 2
- **THEN** HTTP 200、`code` 为 0，任务置为 `done`，`eventCount` 为 2、`finishedAt` 有值；事件详情媒体证据仍为无框原始片段

#### Scenario: 无检测事件的任务正常完成

- **WHEN** 视频中未检出任何事件，算法层上报 `eventCount` 为 0
- **THEN** HTTP 200、`code` 为 0，任务置为 `done`，`eventCount` 为 0，不新增任何事件、不改变既有数据

#### Scenario: 内部鉴权或来源失败

- **WHEN** 不带内部令牌、令牌错误或从公网来源调用 `next` 或 `finish`
- **THEN** 分别返回 HTTP 401 `40101` 与 HTTP 403 `40301`，任务状态不变

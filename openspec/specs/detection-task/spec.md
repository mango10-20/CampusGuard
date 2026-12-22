# detection-task Specification

## Purpose

提供按摄像头上传本地视频并发起一次性检测的对外能力：前端创建任务、算法常驻层领取并执行、任务状态回显，检测产生的事件在既有数据上增量写入而不清空历史。

## Requirements

### Requirement: 摄像头视频上传端点

系统 MUST 提供 `POST /api/v1/cameras/{cameraId}/video`（需登录且 `camera:manage`），请求体为单文件 `multipart/form-data` 字段 `file`，响应 `{code,message,data}` 的 `data` 含 `taskId`、`sourcePath`、`fileName`、`fileSize`。上传后 MUST 生成一条 `pending` 状态检测任务并绑定该摄像头；文件名 MUST 由服务端生成，忽略客户端原始文件名，保证连续上传互不覆盖。

#### Scenario: 管理员上传合法视频创建任务

- **WHEN** `admin` 对存在的摄像头上传一个不超过上限的 `.mp4` 文件
- **THEN** HTTP 200、`code` 为 0，`data.taskId` 非空、`sourcePath` 指向服务端存储路径，任务初始状态为 `pending`

#### Scenario: 摄像头不存在或文件非法

- **WHEN** 对不存在的摄像头上传，或上传空文件、非视频扩展名、超过大小上限的文件
- **THEN** 分别返回 HTTP 404 `40401` 与 HTTP 400 `40001`，`message` 指出具体字段，且不创建任务、不写文件

#### Scenario: 无权限或未登录

- **WHEN** 不带 token 请求，或使用无 `camera:manage` 的账号请求
- **THEN** 分别返回 HTTP 401 `40101` 与 HTTP 403 `40301`，不创建任务

### Requirement: 启动检测任务

系统 MUST 提供 `POST /api/v1/detection-tasks/{taskId}/start`（需登录且 `camera:manage`），把 `pending` 任务置为 `queued` 供算法层领取。任务 MUST 处于 `pending` 才能启动；重复启动或非该状态 MUST 返回 HTTP 409 `40901` 且 `data.status` 为当前状态。任务不存在返回 `40401`。

#### Scenario: 启动已上传的任务

- **WHEN** `admin` 对 `pending` 任务调用启动
- **THEN** HTTP 200、`code` 为 0，`data.status` 为 `queued`，任务可被算法层领取

#### Scenario: 重复启动与非法状态

- **WHEN** 对已 `queued`、`running` 或 `done` 的任务再次调用启动
- **THEN** 返回 HTTP 409 `40901`，`data.status` 为任务当前状态，任务状态不变

#### Scenario: 无权限或任务不存在

- **WHEN** 无 `camera:manage` 的账号启动任务，或任务 id 不存在
- **THEN** 分别返回 HTTP 403 `40301` 与 HTTP 404 `40401`，不改变任何任务

### Requirement: 检测任务状态查询

系统 MUST 提供 `GET /api/v1/detection-tasks`（需登录且 `camera:view`）返回任务数组，以及 `GET /api/v1/detection-tasks/{taskId}` 返回单条，均使用 `{code,message,data}` 包裹。每条 MUST 含 `taskId`、`cameraId`、`cameraCode`、`status`、`eventCount`、`createdAt`、`startedAt`、`finishedAt`、`errorMessage`。列表 MUST 可按摄像头过滤并按创建时间倒序。

#### Scenario: 查看任务列表与最近检测状态

- **WHEN** `admin` 请求任务列表并按摄像头过滤
- **THEN** HTTP 200、`code` 为 0，返回该摄像头的任务按 `createdAt` 倒序，每条含 `status`、`eventCount` 与时间戳

#### Scenario: 任务不存在与权限边界

- **WHEN** 查询不存在的任务 id，或未登录/无 `camera:view` 的账号查询列表
- **THEN** 分别返回 HTTP 404 `40401`、401 `40101`、403 `40301`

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

### Requirement: 任务产生事件只增不改

系统 MUST 保证检测任务产生的事件按现有 `eventKey` 幂等规则写入：同 key 活跃期复用、关闭后同 key 再次上报生成新事件。任务执行 MUST NOT 删除、清空或改写任何既有事件、复核、任务与统计数据；全黑或无命中视频 MUST NOT 产生任何事件。

#### Scenario: 新一轮检测在既有事件上增量追加

- **WHEN** 库中已有事件时执行一次检测任务且视频命中规则
- **THEN** 既有事件数量与内容不变，新增一条状态为 `pending` 的事件，其快照与片段可在事件详情查看

#### Scenario: 无命中视频不改变数据

- **WHEN** 执行一段全黑视频的检测任务且模型无任何命中
- **THEN** 事件表与媒体表行数不变，任务仍为 `done` 且 `eventCount` 为 0

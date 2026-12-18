# Spec Delta

## ADDED Requirements

### Requirement: 摄像头视频上传与启动检测

`/cameras` MUST 在每行操作列提供“添加本地视频”与“启动检测”两个按钮，仅 `camera:manage` 可见可点，岗位账号只读时不得显示。“添加本地视频”MUST 弹出文件选择并调用 `POST /api/v1/cameras/{cameraId}/video` 上传，成功后在最近检测区显示新任务；“启动检测”MUST 对该摄像头最近一条 `pending` 任务调用 `POST /api/v1/detection-tasks/{taskId}/start`。上传中或任务处于 `queued`/`running` 时 MUST 阻止重复启动并给出提示。

#### Scenario: 管理员上传视频并启动检测

- **WHEN** `admin` 在 `CAM-01` 行选择 `.mp4` 文件并点击“启动检测”
- **THEN** 上传返回任务 id 后启动该任务，页面提示“已加入检测队列”，任务状态显示为 `queued`

#### Scenario: 岗位账号看不到检测按钮

- **WHEN** `post-lab` 打开 `/cameras`
- **THEN** 表格不显示“添加本地视频”与“启动检测”按钮，直接请求两个接口被后端以 `40301` 拒绝

#### Scenario: 重复启动与上传失败

- **WHEN** 该摄像头已有 `queued` 任务时再次点击“启动检测”，或上传接口返回错误
- **THEN** 前端提示任务已在队列或展示上传错误，不发起重复启动请求，不跳转页面

### Requirement: 最近检测状态展示

`/cameras` MUST 在摄像头行显示该摄像头最新一条检测任务的摘要：`status` 对应的中文文案（等待/排队中/检测中/完成/失败）与事件数；无任务时显示“未检测”。页面 MUST 轮询 `GET /api/v1/detection-tasks`，在任务由 `queued` 变为 `running` 或 `done` 后更新显示，无需手动刷新。

#### Scenario: 任务完成后状态自动更新

- **WHEN** 页面显示某摄像头任务为“检测中”，算法完成上报使任务变为 `done` 且 `eventCount` 为 2
- **THEN** 下一次轮询后该行显示“完成 · 检出 2 条”，无整页刷新

#### Scenario: 无命中视频显示完成零事件

- **WHEN** 检测任务完成且 `eventCount` 为 0
- **THEN** 该行显示“完成 · 检出 0 条”，不报错、不显示异常标记

#### Scenario: 列表加载失败

- **WHEN** `GET /api/v1/detection-tasks` 返回 500
- **THEN** 最近检测列保持上一次显示值或“未检测”，页面不崩溃，不影响摄像头列表其余列

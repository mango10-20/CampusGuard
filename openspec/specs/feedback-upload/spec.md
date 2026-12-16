# feedback-upload Specification

## Purpose

为 CampusGuard 任务处置反馈补齐现场照片附件的后端能力：上传接口的鉴权、任务状态与文件校验、安全落盘，以及提交反馈时对 `mediaPaths` 的归属与存在性校验。

## Requirements

### Requirement: 反馈附件上传端点

`POST /api/v1/tasks/{id}/feedback/media` MUST 要求登录（`40101`）且具备 `task:handle` 权限（`40301`），仅任务承接账号本人可调用（否则 `40301`），岗位账号跨区域仍返回 `40301`；任务不存在返回 `40401`；任务状态 MUST 为 `processing`，否则返回 HTTP 409、`code=40901` 且 `data.status` 为当前状态。请求 MUST 为 `multipart/form-data` 单文件字段 `file`，成功返回 `{code:0,message:"ok",data:{path,fileSize,mimeType}}`。上传 MUST NOT 修改任务/事件状态，MUST NOT 写 `disposal_feedback`、`task_progress` 或 `system_log`，也不需要 `staffId`。

#### Scenario: 承接账号上传合法图片

- **WHEN** `post-lab` 对分配给自己的 `processing` 任务上传一张合法 PNG 图片（字段 `file`）
- **THEN** HTTP 200、`code` 为 0，`data.path` 形如 `/static/feedback/{任务编号}-{8位十六进制}.png`，`data.fileSize` 为文件字节数，`data.mimeType` 为 `image/png`；用 GET 请求 `data.path` 返回 200；该任务状态、反馈数量与 `system_log` 数量不变

#### Scenario: 非承接账号与越权上传被拒

- **WHEN** `admin` 对分配给 `post-lab` 的任务调用上传端点
- **THEN** HTTP 403、`code` 为 40301、`data` 为 `null`，不保存文件

#### Scenario: 任务状态不是处理中

- **WHEN** 承接账号对 `pending_accept` 状态任务上传图片
- **THEN** HTTP 409、`code` 为 40901、`data.status` 为 `pending_accept`，不保存文件

#### Scenario: 未登录、缺任务与缺文件

- **WHEN** 不带 token，或对不存在任务上传，或上传请求缺少 `file` 字段
- **THEN** 分别返回 HTTP 401 `40101`、HTTP 404 `40401`、HTTP 400 `40001`，均不保存文件

### Requirement: 附件文件类型与存储约束

上传端点 MUST 以文件内容魔数识别 JPEG/PNG/WebP（不信任原始文件名与 `Content-Type`），单文件 MUST NOT 超过 5 MiB（5×1024×1024 字节）且不能为空。格式不符返回 HTTP 400、`code=40001`「仅支持 JPG/PNG/WebP 图片」；超过上限返回 `40001`「附件大小不能超过 5MB」。文件 MUST 保存到 `static/feedback/`，文件名由服务端按 `{taskNo}-{8位十六进制随机}.{jpg|png|webp}` 生成并保证不覆盖已有文件，MUST NOT 使用客户端原始文件名拼接磁盘路径（忽略 `../`、斜杠等路径字符），目录不存在时自动创建。

#### Scenario: 伪装扩展名的文本文件被拒绝

- **WHEN** 上传一个文件名为 `photo.jpg` 但内容为普通文本的文件
- **THEN** HTTP 400、`code` 为 40001、`message` 为「仅支持 JPG/PNG/WebP 图片」，`static/feedback/` 不新增文件

#### Scenario: 超过 5MB 的图片被拒绝

- **WHEN** 上传一张超过 5 MiB 的 PNG 图片
- **THEN** HTTP 400、`code` 为 40001、`message` 为「附件大小不能超过 5MB」，`static/feedback/` 不新增文件

#### Scenario: 原始文件名被忽略且连续上传不覆盖

- **WHEN** 承接账号以原始文件名 `../../evidence.png` 连续两次上传两张不同的合法 PNG
- **THEN** 两次均 HTTP 200，返回两个不同的 `/static/feedback/{taskNo}-{8位十六进制}.png` 路径，磁盘文件都位于 `static/feedback/` 目录内且内容分别与上传内容一致

### Requirement: 处置反馈附件引用校验

`POST /api/v1/tasks/{id}/feedback` 的 `mediaPaths` 可省略或为空数组（视为无附件）；提供时 MUST 最多 9 条，每条 MUST 是字符串且匹配 `/static/feedback/{本任务 taskNo}-{安全文件名}.{jpg|png|webp}`（不含 `..`、斜杠或查询串），且对应文件在 `static/feedback/` 下真实存在；任一条不合法、不属于本任务或文件不存在 MUST 返回 HTTP 400、`code=40001`，且 MUST NOT 修改任务/事件状态或写入反馈、进度、日志。合法路径 MUST 按原顺序保存到 `disposal_feedback.media_paths`，并出现在 `GET /api/v1/tasks/{id}` 的 `feedbacks[].mediaPaths` 中。

#### Scenario: 上传后的附件随反馈提交并回显

- **WHEN** 承接账号先上传两张图片获得 `path1`、`path2`，再提交 `processing` 任务反馈，`mediaPaths` 为 `[path1, path2]`
- **THEN** HTTP 200、`code` 为 0，任务与事件状态变为 `pending_recheck`；`GET /api/v1/tasks/{id}` 的 `feedbacks[]` 最新记录 `mediaPaths` 等于 `[path1, path2]`；`path1`、`path2` 静态访问均返回 200

#### Scenario: 跨任务或不存在的附件路径被拒绝

- **WHEN** 承接账号提交反馈时 `mediaPaths` 包含其他任务的路径、`/static/feedback/../secret.jpg` 或未上传过的 `/static/feedback/{taskNo}-deadbeef.jpg`
- **THEN** HTTP 400、`code` 为 40001，任务保持 `processing`、事件保持 `processing`，不新增反馈/进度/日志

#### Scenario: 超过 9 条附件被拒绝

- **WHEN** 提交反馈时 `mediaPaths` 包含 10 条路径
- **THEN** HTTP 400、`code` 为 40001、`data` 为 `null`，不改变任务状态

#### Scenario: 无附件反馈保持原行为

- **WHEN** 承接账号提交反馈时不传 `mediaPaths` 或传 `[]`
- **THEN** HTTP 200、`code` 为 0，反馈记录 `mediaPaths` 返回 `[]`，任务与事件正常进入 `pending_recheck`

# Proposal

## Why

UC-11 要求承接人在提交处置反馈时可附现场照片附件，`docs/04` §6 的反馈接口也已预留 `mediaPaths`（最多 9 条，示例 `/static/feedback/TK-...jpg`），`static/feedback/` 目录早已建好。但目前既没有上传端点，前端也没有选择和上传入口；`mediaPaths` 只在接口层接收字符串并原样回显，无法真正保存和展示图片。本切片补齐“选择图片 → 上传落盘 → 随反馈提交 → 任务详情回显/打开”的完整链路，让现场照片成为可用的复盘与审计证据。

## What Changes

- **新增后端上传端点 `POST /api/v1/tasks/{id}/feedback/media`**：
  - 鉴权：登录（`40101`）+ `task:handle` 权限（`40301`）；仅任务承接账号本人可调用（否则 `40301`），岗位账号跨区域仍按区域边界返回 `40301`；任务不存在 `40401`；任务状态必须为 `processing`，否则 `40901` 并在 `data.status` 返回当前状态。
  - 请求为 `multipart/form-data`，单文件字段 `file`；仅支持 JPG / PNG / WebP 图片，单张不超过 5 MiB；缺失/空文件/类型不符/超限返回 HTTP 400、`code=40001`（中文提示，如「仅支持 JPG/PNG/WebP 图片」「附件大小不能超过 5MB」）。
  - 按文件内容魔数判定真实格式，不信任原始文件名与 `Content-Type`；不使用原始文件名落盘，生成 `static/feedback/{taskNo}-{8位十六进制随机}.{jpg|png|webp}`，返回 `{ path: "/static/feedback/...", fileSize, mimeType }`；文件通过现有 `/static` 静态挂载访问。
  - 上传为中间步骤：不修改任务/事件状态，不写 `disposal_feedback`、`task_progress`、`system_log`，不需要 `staffId`。
- **收紧反馈提交的附件引用校验**：`POST /api/v1/tasks/{id}/feedback` 的 `mediaPaths` 仍最多 9 条；每条必须是 `/static/feedback/{本任务 taskNo}-...` 形式的已上传图片（`.jpg/.png/.webp`、文件名安全无 `..`/查询串、文件实际存在），否则返回 HTTP 400、`code=40001`，且不推进任务/事件状态、不写反馈/进度/日志。合法路径按原顺序写入 `disposal_feedback.media_paths`，`GET /tasks/{id}` 的 `feedbacks[].mediaPaths` 原样返回。
- **前端任务详情反馈表单增加附件上传**：
  - 在 `TaskDetailView.vue` 的「提交处置反馈」区增加图片上传控件（JPG/PNG/WebP、单张 ≤5MB、最多 9 张）；选择前校验并提示「仅支持 JPG/PNG/WebP 图片」「单张附件不能超过 5MB」「附件最多 9 个」，校验失败不发起上传；选择后立即调用新接口字段 `file`，成功后显示缩略图并记录路径，失败提示并移除失败项。
  - 上传中阻止提交并提示「附件上传中，请稍候」；提交反馈时带 `mediaPaths` 数组（无附件时保持原请求体不传该字段），成功后清空说明、结果与附件；失败或关闭选人弹窗时保留已上传附件与填写内容。
  - 处置反馈记录表沿用现有「附件」列，把每个路径渲染为可点击的「附件1/附件2…」新窗口链接。
- **文档**：`docs/04-接口契约.md` §6 增加上传端点、请求/响应示例、校验与错误口径、`mediaPaths` 新约束；§10 说明反馈附件由上传接口写入 `static/feedback/`；`docs/07-进度.md` 更新模块、下一步、最近变更；无表结构变更（`disposal_feedback.media_paths` JSON 已存在），不改 `schema.sql` / `docs/03`。

## Capabilities

### New Capabilities

- `feedback-upload`: 后端处置反馈附件上传与引用校验：上传端点的权限/状态/文件校验、魔数识别与安全落盘、反馈提交时附件路径归属与存在性校验。
- `web-feedback-upload`: 前端任务详情反馈表单的附件选择、校验、上传、提交携带 `mediaPaths`、失败/取消保留与反馈记录附件链接展示。

### Modified Capabilities

- 无：`task-dispatch` 的任务/反馈主流程与响应结构不变；新端点与 `mediaPaths` 约束是向后兼容的增量（无附件时原请求与响应保持不变）。

## Affected Docs & Spec Alignment

- `docs/04-接口契约.md` §6（新增上传端点、字段与错误、`mediaPaths` 约束）与 §10（`static/feedback/` 由上传接口写入）；`docs/07-进度.md`（模块状态、下一步、最近变更）。
- 与小组《用例规约表》UC-11「可附现场照片附件」一致，无冲突；附件上限 9 张、单张 5MB、JPG/PNG/WebP 为实现细化口径。
- 无需同步 `docs/schema.sql`、`docs/03-数据库设计.md`（复用 `disposal_feedback.media_paths` JSON）；无需新增 Python/npm 依赖（`python-multipart`、axios `FormData` 已具备）。

## Impact

- **后端**：`server/app/routers/tasks.py`（上传路由）、`server/app/services/tasks.py`（`save_feedback_media`、魔数/大小/路径校验、`submit_feedback` 增强 `mediaPaths` 校验）；`server/app/schemas/tasks.py` 保持最多 9 条/长度限制；`static/feedback/` 运行时写入图片（`.gitignore` 需补 `static/feedback/` 避免演示产物入库）。
- **前端**：`web/src/api/tasks.js`（`uploadFeedbackMedia`，FormData 字段 `file`）、`web/src/views/TaskDetailView.vue`（附件上传、校验、缩略图、提交与清理、失败保留）。
- **文档与配置**：`docs/04` §6/§10、`docs/07`、`.gitignore`；不动数据库、不动检测服务/事件/统计代码。

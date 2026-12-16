# Design

## Context

- 现有反馈接口 `POST /api/v1/tasks/{id}/feedback`（`services/tasks.py::submit_feedback`）接收 `FeedbackIn`，其中 `media_paths` 只校验“最多 9 条、每条 ≤255 字符”，随后原样写入 `disposal_feedback.media_paths`，不检查路径来源或文件是否存在。
- `FeedbackIn` / 前端 `TaskDetailView.vue` 目前没有上传入口；`static/feedback/` 已存在但为空；`.gitignore` 仅忽略 `static/snapshots/`、`static/clips/`、`static/thumbs/`，尚未忽略 `static/feedback/`。
- 前端 `web/src/api/request.js` 基于 axios 实例（`baseURL=/api/v1`），请求拦截器自动带 `Authorization`；上传可用 `FormData` 直接传入，不需要手动设置 `Content-Type`。
- 后端依赖已有 `python-multipart`；`server/app/main.py` 将 `static/` 挂载到 `/static`（无鉴权）；`config.py` 提供 `SERVER_DIR`（`server/`），静态根为 `SERVER_DIR.parent / "static"`。
- 任务权限与状态工具：`services/tasks.py` 已有 `_load_task_scope`（40401 / 岗位跨区域 40301）、`_require_assignee`（40301）、`_task_state_error`（40901 带当前状态）；反馈提交前置为 `task.status == "processing"`。

## Goals / Non-Goals

**Goals**
- 新增上传端点 `POST /api/v1/tasks/{id}/feedback/media`，按任务归属与 `processing` 状态限制，校验图片类型/大小并安全落盘到 `static/feedback/`。
- 提交反馈时校验 `mediaPaths` 归属本任务、格式安全、文件存在，防止伪造路径或跨任务引用。
- 前端任务详情反馈表单支持选图、本地校验、即时上传、缩略图、提交带 `mediaPaths`、失败/取消保留、回显链接。

**Non-Goals**
- 不做附件删除端点、不做孤儿文件定时清理、不做图片压缩/缩略图生成/水印、不把附件落到数据库新表（继续用 `disposal_feedback.media_paths` JSON）。
- 不改 `POST /tasks/{id}/feedback` 的成功响应结构与 `system_log` 明细结构；不做视频附件、不做对象存储/公网签名 URL。
- 不改任务状态机、权限点、事件/统计/检测代码；无表结构变更。

## Decisions

### D1 上传端点路径、鉴权与状态前置

- 路由：`POST /api/v1/tasks/{task_id}/feedback/media`，定义在 `server/app/routers/tasks.py`。为读取 `UploadFile`，路由函数用 `async def`：
  ```python
  @router.post("/tasks/{task_id}/feedback/media")
  async def upload_feedback_media(
      task_id: int, request: Request, file: UploadFile = File(...),
      db: Session = Depends(get_db),
      current_user: User = Depends(require_permissions("task:handle")),
  ):
      data = await file.read(MAX_FEEDBACK_BYTES + 1)  # 多读 1 字节判超限
      return ok(task_service.save_feedback_media(db, current_user, task_id, data, _client_ip(request)))
  ```
- 服务 `save_feedback_media(db, user, task_id, data, ip=None)`：
  1. `_load_task_scope(db, user, task_id)` → 任务不存在 40401、岗位跨区域 40301；
  2. `_require_assignee(task, user)` → 非承接账号 40301；
  3. `if task.status != "processing": raise AppError(40901, "该任务状态已变更", 409, {"status": task.status})`；
  4. 校验文件（见 D2）；
  5. 落盘并返回 `{"path": f"/static/feedback/{filename}", "fileSize": len(data), "mimeType": mime}`。
- 不写 `system_log`（上传是中间步骤，正式操作日志仍由 `POST /tasks/{id}/feedback` 写 `task.feedback`）；不修改任务/事件状态；不需要 `staffId`。多余 `ip` 参数可省略；错误信息由 service 抛 `AppError`。缺 `file` 字段由 FastAPI 校验异常转 `40001`（`core/exceptions.py` 已统一）。

### D2 文件校验、魔数识别与安全命名

- 常量（`services/tasks.py`）：
  ```python
  FEEDBACK_DIR = SERVER_DIR.parent / "static" / "feedback"
  MAX_FEEDBACK_BYTES = 5 * 1024 * 1024
  FEEDBACK_TYPES = ("image/jpeg", "image/png", "image/webp")
  ```
- 校验顺序与错误：
  - `if not data: raise AppError(40001, "附件文件不能为空", 400)`
  - `if len(data) > MAX_FEEDBACK_BYTES: raise AppError(40001, "附件大小不能超过 5MB", 400)`
  - 魔数识别：
    ```python
    if data[:3] == b"\xff\xd8\xff": ext, mime = "jpg", "image/jpeg"
    elif data[:8] == b"\x89PNG\r\n\x1a\n": ext, mime = "png", "image/png"
    elif data[:4] == b"RIFF" and data[8:12] == b"WEBP": ext, mime = "webp", "image/webp"
    else: raise AppError(40001, "仅支持 JPG/PNG/WebP 图片", 400)
    ```
  - 忽略客户端 `filename` 与 `Content-Type`（路由不必传 `file.filename`）。
- 落盘：
  ```python
  FEEDBACK_DIR.mkdir(parents=True, exist_ok=True)
  name = f"{task.task_no}-{uuid.uuid4().hex[:8]}.{ext}"
  target = FEEDBACK_DIR / name
  target.write_bytes(data)
  ```
  `task_no` 由服务端生成（`TK-YYYYMMDD-NNNN`），随机段 8 位十六进制；不覆盖已有文件（碰撞概率可忽略，若需严格可用 `open(target, "xb")` 重试一次）。`.gitignore` 增 `static/feedback/`。
- 响应 `{ "path": "/static/feedback/TK-20261216-9002-a1b2c3d4.png", "fileSize": 12345, "mimeType": "image/png" }`，由 `main.py` 的 `/static` 挂载直接访问。

### D3 反馈提交 `mediaPaths` 校验

- 在 `FeedbackIn.check_media_paths` 保留现有：可选、`len ≤ 9`、每项 `str` 且 `len ≤ 255`；补充：每项先去首尾空白？不修改原值，拒绝空串。
- 在 `submit_feedback` 中、状态条件更新**之前**校验路径：
  ```python
  media_paths = _validate_feedback_media_paths(task.task_no, payload.media_paths)
  ```
  - 空/None → `None`（DB 存 NULL；`get_task` 返回 `[]` 逻辑已有 `or []`）；非空数组继续校验。
  - 前缀必须是 `/static/feedback/{task.task_no}-`；剩余文件名单段（不得含 `/`、`\`、`..`），后缀属于 `.jpg/.png/.webp`（正则 `^/static/feedback/{re.escape(task_no)}-[A-Za-z0-9_-]+\.(jpg|png|webp)$`）；
  - `name = path.rsplit("/", 1)[-1]`，目标文件 `FEEDBACK_DIR / name` 必须 `is_file()` 存在，且 `resolve()` 位于 `FEEDBACK_DIR.resolve()` 下；重复路径可拒绝或保留原顺序（按规格“原顺序”，允许重复则原样保留；不额外去重）。
  - 任一失败抛 `AppError(40001, "附件路径不合法或文件不存在，请重新上传", 400)`（或更细：路径格式错「附件路径不合法」/文件缺失「附件不存在，请重新上传」）；不写库、不改状态。
- 校验通过后 `DisposalFeedback(media_paths=media_paths)`，其余流程与日志保持原样。`get_task` 已返回 `mediaPaths: fb.media_paths or []`。

### D4 前端上传控件实现

- `web/src/api/tasks.js` 新增：
  ```js
  export function uploadFeedbackMedia(taskId, file) {
    const form = new FormData()
    form.append('file', file)
    return request({ url: `/tasks/${taskId}/feedback/media`, method: 'post', data: form, timeout: 30000 })
  }
  ```
  不手动设置 `Content-Type`，让浏览器生成 boundary；响应拦截器返回 `data`（`{path,fileSize,mimeType}`）。`task-detail` 现有 `submitTaskFeedback` 不变。
- `TaskDetailView.vue`：
  - 新增 `feedbackFiles = ref([])`（每项 `{ uid, name, status, url, path }`），`uploadingCount = computed(() => feedbackFiles.value.filter(f => f.status === 'uploading').length)`；新增 `mediaPaths = computed(() => feedbackFiles.value.filter(f => f.path).map(f => f.path))`。底部组件在 `canHandle` 区显示：
    ```html
    <div class="upload-row">
      <el-upload
        :show-file-list="false"
        :auto-upload="false"
        multiple
        accept="image/jpeg,image/png,image/webp"
        :on-change="onFeedbackFileChange"
      >
        <el-button :disabled="uploadingCount > 0">选择图片</el-button>
      </el-upload>
      <span class="upload-hint">选填，最多 9 张，JPG/PNG/WebP，单张不超过 5MB</span>
    </div>
    <div v-if="feedbackFiles.length" class="upload-list">
      <div v-for="f in feedbackFiles" :key="f.uid" class="upload-item">
        <img v-if="f.url" :src="f.url" class="upload-thumb" />
        <span class="upload-name">{{ f.name }}</span>
        <span v-if="f.status === 'uploading'" class="upload-status">上传中…</span>
        <button v-else-if="f.status === 'error'" class="upload-fail">上传失败</button>
        <button v-else type="button" class="upload-remove" @click="removeFeedbackFile(f)">移除</button>
      </div>
    </div>
    ```
    （具体标签/类名实现可微调，但需满足可测试：有可点击触发文件选择按钮、隐藏的 `input[type=file]`、附件缩略图 `img` 与「移除」按钮；Element Plus `el-upload` 自带的 `input[type=file]` 便于无头浏览器 `setInputFiles`。）
  - `onFeedbackFileChange(uploadFile)`：
    - `const file = uploadFile.raw`；校验扩展名/类型属于 `jpg/jpeg/png/webp`（`file.type` 或文件名后缀），否则 `ElMessage.warning('仅支持 JPG/PNG/WebP 图片')` 并从 `feedbackFiles` 移除/不加入，返回；
    - `file.size > 5 * 1024 * 1024` → `ElMessage.warning('单张附件不能超过 5MB')`，不加入；
    - `feedbackFiles.value.length >= 9` → `ElMessage.warning('附件最多 9 个')`，不加入；
    - 先加入 `{ uid, name: file.name, status: 'uploading', url: URL.createObjectURL(file), path: '' }`；调用 `uploadFeedbackMedia(task.value.id, file)`；成功则设置 `item.path = data.path`、`item.url = data.path`（改用静态地址显示真实缩略图）、`item.status = 'success'`；失败则 `ElMessage.error(e?.message || '附件上传失败，请稍后重试')` 并从列表过滤掉该项（`URL.revokeObjectURL` 释放）。
    - 注意 `el-upload` 的 `auto-upload=false` 与 `show-file-list=false` 时仍需 `:on-change` 在选文件后触发；如组件对每次选中的文件回调 `on-change`，直接处理即可；测试只需定位隐藏 `input[type=file]`。
  - `clickFeedback()` 增加：若 `uploadingCount.value > 0` → `ElMessage.warning('附件上传中，请稍候'); return`；其他校验/选人逻辑不变。
  - `doFeedback(staffId)`：`payload = { content }`，`result` 非空才加；`if (mediaPaths.value.length) payload.mediaPaths = mediaPaths.value`；成功后清空 `feedbackContent/feedbackResult/feedbackFiles`（并释放 object URLs）；失败 `handleActionError` 只刷新/提示，不清空 feedbackFiles 与输入（现有 catch 不清空，保持）。
  - 关闭选人弹窗/取消：`onStaffConfirm` 仅确认时调用 doFeedback；对话框取消不触碰 feedbackFiles，保留附件。
  - 反馈记录表「附件」列已有 `row.mediaPaths` 链接循环，保持 `:href="path" target="_blank"`「附件{{ idx+1 }}」；可给链接加 `:title="path"`。
  - 现有 `check_tasks.cjs` 依赖的占位符「现场情况说明（必填，最多 2000 字）」「处置结果（选填，如：已现场处置）」、按钮「提交反馈」、选人弹窗流程必须不变；无附件时请求体保持原样。

### D5 文档与忽略规则

- `docs/04-接口契约.md` §6：新增 `POST /tasks/{id}/feedback/media` 行与说明（鉴权/状态/字段/5MB/格式/返回示例/错误码；上传不改状态不写日志）；`mediaPaths` 说明改为仅接受本任务已上传路径（≤9、存在性校验、40001）；§10 备注 `feedback/` 由上传接口写入，文件名 `{taskNo}-{8位hex}.{ext}`。
- `.gitignore` 增 `static/feedback/`（运行时上传文件不入库；`static/feedback` 目录保留由代码 `mkdir` 创建）。
- `docs/07-进度.md`：新增「反馈附件上传」模块行、当前阶段、下一步、基线（仍 13 事件/5 任务/13 SVG/2 条快照 media，清理测试反馈与上传文件后不变）、最近变更。
- 不改 `schema.sql`、`docs/03`、`docs/05`、`docs/02`；不改检测服务/统计/前端其他页面。

# Tasks

## 1. 后端上传端点与校验

- [x] 1.1 文件校验与安全落盘工具：在 `server/app/services/tasks.py` 增加 `FEEDBACK_DIR = SERVER_DIR.parent / "static" / "feedback"`、`MAX_FEEDBACK_BYTES = 5*1024*1024` 与魔数识别函数（JPEG `FF D8 FF`、PNG `89 50 4E 47 0D 0A 1A 0A`、WebP `RIFF....WEBP`），实现 `save_feedback_media(db, user, task_id, data, ip=None)`：`_load_task_scope`→`_require_assignee`→任务须 `processing` 否则 40901 带 `data.status`；空文件 40001「附件文件不能为空」、超 5MB 40001「附件大小不能超过 5MB」、非白名单格式 40001「仅支持 JPG/PNG/WebP 图片」；`mkdir(exist_ok=True)` 后写入 `{task.task_no}-{uuid4().hex[:8]}.{jpg|png|webp}`，返回 `{path, fileSize, mimeType}`；不改任务/事件状态、不写反馈/进度/日志；`server/app/routers/tasks.py` 增加 `async def upload_feedback_media(...)` 读取 `await file.read(MAX_FEEDBACK_BYTES + 1)` 并调用 service；`.gitignore` 增加 `static/feedback/`。
  - 验证：重启 8000 后临时 Python/curl 脚本：合法 PNG 上传返回 200 且 `data.path` 以 `/static/feedback/{taskNo}-` 开头、`fileSize` 等于字节数、`mimeType=image/png`，GET 该路径 200；上传前后任务/事件状态与 `system_log` 条数不变；伪装 `.jpg` 文本返回 400 `40001`「仅支持 JPG/PNG/WebP 图片」且无新文件；>5MB 图片返回 400 `40001`「附件大小不能超过 5MB」；缺 `file` 字段 400 `40001`；不带 token 401 `40101`；admin 对 post-lab 任务 403 `40301`；post-lab 跨区域 40301；不存在任务 404 `40401`；pending_accept 任务 409 `40901` 且 `data.status=pending_accept`；连续上传原始名 `../../x.png` 两次得到两个不同文件且落盘目录内；测试后删除临时文件并恢复任务状态。
- [x] 1.2 反馈提交附件引用校验：`server/app/services/tasks.py::submit_feedback` 在状态更新前校验 `payload.media_paths`：None/空视为无附件；每条匹配 `^/static/feedback/{re.escape(task.task_no)}-[A-Za-z0-9_-]+\.(jpg|png|webp)$`，文件名不含 `/`、`\`、`..`，且 `FEEDBACK_DIR / name` 真实存在并位于 `FEEDBACK_DIR` 下，否则抛 `AppError(40001, "附件路径不合法或文件不存在，请重新上传", 400)`；合法路径按原顺序存入 `disposal_feedback.media_paths`；`FeedbackIn` 保留最多 9 条/长度 ≤255 并拒绝空白字符串。
  - 验证：临时脚本创建一条 processing 测试任务（或临时事件/任务）与 post-lab 账号：先上传两张图，再提交反馈带 `mediaPaths=[p1,p2]` → 200，`GET /tasks/{id}` 最新反馈 `mediaPaths` 等于 `[p1,p2]`，任务/事件 `pending_recheck`；分别提交跨任务路径、`/static/feedback/../x.jpg`、不存在文件 `.../deadbeef.jpg`、10 条路径、伪造 `https://evil/x.jpg` → 均 400 `40001` 且任务保持 `processing`、无新增 feedback/progress/log；无 `mediaPaths` 或 `[]` 提交成功且详情返回 `[]`；清理临时任务/文件/日志。
- [x] 1.3 契约回填：更新 `docs/04-接口契约.md` §6（新增 `/tasks/{id}/feedback/media` 端点表行、请求字段/响应示例、5MB/格式/文件名/错误码、不写日志不改状态；修改 `mediaPaths` 说明为本任务已上传路径校验）与 §10（`feedback/` 写入与命名）；确认不改 `schema.sql`/`docs/03`。
  - 验证：`grep` 核对 §6/§10 新端点与约束；`git diff --stat` 不包含 schema.sql/docs/03。

## 2. 前端反馈附件上传与回显

- [x] 2.1 前端 API 与 TaskDetailView：`web/src/api/tasks.js` 新增 `uploadFeedbackMedia(taskId, file)`（`FormData` 字段 `file`，`POST /tasks/{id}/feedback/media`，timeout 30000）；`TaskDetailView.vue` 在 `canHandle` 反馈区增加选图/上传控件（JPG/PNG/WebP、单张 ≤5MB、最多 9 张），本地校验提示「仅支持 JPG/PNG/WebP 图片」「单张附件不能超过 5MB」「附件最多 9 个」，上传中状态、成功缩略图、失败移除并提示；上传中点击提交提示「附件上传中，请稍候」且不发请求；`doFeedback` 在上传成功附件非空时带 `mediaPaths`（顺序一致），无附件时不传；成功后清空附件/说明/结果，失败与关闭选人弹窗保留；保留原占位符与按钮文案。
  - 验证：`cd web && npm run build` exit 0；检查无附件提交时请求体仍只有 content/result/staffId，不出现 `mediaPaths`。
- [x] 2.2 无头 Edge 验收（`Temp/cg-pw/check_feedback_upload.cjs`，不入库）：在临时 processing 任务用 post-lab 登录：进入任务详情可见「选择图片」控件；`setInputFiles` 选合法 PNG → 捕获 `POST /tasks/{id}/feedback/media` FormData 含 `file`、缩略图 `img` 出现且 `src` 为 `/static/feedback/...`、无选人弹窗；选 `.txt` 与 >5MB 文件 → 对应提示且 0 上传请求；上传 READ 返回 500 mock → 显示「附件上传失败，请稍后重试」且项移除、已填说明保留；上传中 mock 延迟点击提交 → 提示「附件上传中，请稍候」无 `/feedback` 请求；选两张图+填写说明结果+提交（岗位账号弹窗选陈明）→ `/feedback` 请求体含 `mediaPaths` 两项且顺序正确，反馈记录出现「附件1」「附件2」链接且 `href` 指向路径、点击链接对应静态地址 200，成功后缩略图与输入清空；另测上传后取消选人弹窗保留附件且无 `/feedback` 请求、提交 500 mock 保留内容与附件；清理临时任务与上传文件。
  - 验证：脚本输出 PASS/TOTAL 全部通过；回归 `npm run build` exit 0。

## 3. 回归、文档与归档

- [x] 3.1 回归与清理：运行后端上传/反馈场景脚本（含 1.1/1.2 全部断言）通过；无头 Edge `check_feedback_upload.cjs` 通过；`npm run build` exit 0；必要时按基线跑 `check_tasks.cjs` / `check_events.cjs`（旧脚本硬编码 20261215 编号时以当前 20261216 基线校正）；删除测试临时事件/任务/反馈/进度/日志与 `static/feedback/` 测试图片，确认基线 13 事件/5 任务/13 SVG 快照/2 条快照 media/8 账号/8 人员/6 区/6 摄像头/13 规则，`ls static/feedback` 为空（目录保留），8000 `/docs` 与 5173 均 200。
  - 验证：贴出各脚本 PASS/TOTAL；SQL 计数与基线一致；`git status` 无 `.env`、`media/`、上传图片入库；`docs/07-进度.md` 更新（模块行=完成待归档、当前阶段、下一步、最近变更、任务计数）。
- [x] 3.2 用户 review 后归档：勾选本文件全部任务，`/openspec-archive-change add-feedback-upload` 同步 delta 生成 `openspec/specs/feedback-upload/spec.md` 与 `openspec/specs/web-feedback-upload/spec.md`，`openspec validate --specs --strict` 通过，变更移入 `openspec/changes/archive/YYYY-MM-DD-add-feedback-upload/`，更新 `docs/07-进度.md` 主 spec/归档计数与下一步。
  - 验证：`openspec list --specs` 含两份新 spec、`validate --specs --strict` 全过、活跃变更为空、`docs/07` 更新。

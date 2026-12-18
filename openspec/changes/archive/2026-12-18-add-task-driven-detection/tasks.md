# Tasks

## 1. 数据模型与文档基线

- [x] 1.1 在 `docs/schema.sql` 新增 `detection_task` 表（第十九张，字段 `id/camera_id/source_path/status/event_count/error_message/created_at/started_at/finished_at`，`status` 枚举 pending/queued/running/done/failed），并执行一次 `ALTER`/建表让本地库生效；用 `mysql -e "SHOW CREATE TABLE detection_task\G"` 验证字段与索引齐全。
- [x] 1.2 新建 `server/app/models/detection_task.py` 模型并在 `server/app/models/__init__.py` 注册；用 `python -c "from app.models.detection_task import DetectionTask; print(DetectionTask.__tablename__)"` 验证可导入。
- [x] 1.3 同步 `docs/03-数据库设计.md`（第十九张表字段字典）与 `docs/05-状态机与业务规则.md`（pending→queued→running→done/failed 及非法转移 40901）；在文档末尾标注本次变更日期，验证文档人数/表数与 schema 一致。

## 2. 检测任务后端接口

- [x] 2.1 在 `server/app/schemas/` 新增任务请求/响应 schema（`taskId/cameraId/cameraCode/status/eventCount/createdAt/startedAt/finishedAt/errorMessage`），遵循 camelCase；用 pytest 断言响应字段名，验证与 `docs/04` 一致。
- [x] 2.2 新增 `server/app/services/detection_tasks.py`：上传落盘（复用 `save_feedback_media` 模式，仅 mp4/avi/mov、≤50MB、服务端生成文件名到 `static/uploads/`）、创建任务、启动、查询；用 `pytest tests/api/test_detection_task.py -k upload` 验证合法上传建任务、空文件/非法扩展名/超限返回 40001、摄像头不存在 40401。
- [x] 2.3 新增 `server/app/routers/detection_tasks.py`：`POST /cameras/{id}/video`、`GET/POST /detection-tasks*`（JWT + `camera:manage`/`camera:view`）；用 curl 验证未登录 40101、无权限 40301、重复启动 40901 且 `data.status` 正确。
- [x] 2.4 在 `server/app/routers/infer.py` 新增 `GET /infer/tasks/next` 与 `POST /infer/tasks/{id}/finish`，沿用内部令牌与来源限制；用 `pytest tests/api/test_detection_task.py -k internal` 验证领取置 running、空队列返回 data null、finish 写 eventCount、无令牌 40101、公网来源 40301。
- [x] 2.5 在 `docs/04-接口契约.md` 补齐上述六个端点的路径、鉴权、字段、错误码与上传约束；逐条对照 curl 实测，验证文档与实现零偏差。

## 3. 常驻算法层

- [x] 3.1 在 `vision/infer.py` 增加 `--service` 模式：启动不读素材、周期轮询 `/infer/tasks/next`、空队列不推理不占 GPU；用 `python vision/infer.py --service --no-sync-config` 观察 30 秒日志，验证无素材打开、无事件上报。
- [x] 3.2 实现任务执行：领到任务后用 `imageio_ffmpeg` 把 `source_path` 转成 854×480/5fps 临时检测版，按绑定摄像头与现有规则跑一遍推理，走既有上报与 `save_clip`，`eventKey` 追加任务 id 后缀；用一段已知火灾素材执行任务，验证新增 pending 事件且 `eventKey` 含任务 id。
- [x] 3.3 实现完成回执：任务结束（含零命中）调用 `finish` 上报 `eventCount`，临时文件与视频资源释放，回到空闲；用全黑视频执行任务，验证 `eventCount=0` 且事件表行数不变。
- [x] 3.4 实现任务期间心跳：按现有 `heartbeat()` 对该摄像头周期上报；用 >离线阈值的长视频执行任务，验证该摄像头状态保持在线。
- [x] 3.5 实现有头/无头：`--service --show` 时仅在任务期间创建窗口、复用 `show_tick` 画框、结束关窗；不带则不建窗口；用有头和无头各跑同一任务，验证事件数、置信度、片段一致且仅前者弹窗。
- [x] 3.6 新增 `vision/service.cmd` 常驻启动脚本（UTF-8/GBK 与 CRLF 按 Windows 规范，末尾 pause），文档化有头/无头两种命令；双击验证进程常驻、`Ctrl+C` 可正常收尾。
- [x] 3.7 在 `docs/02-架构与运行时.md` 与 `docs/08-运行方式与账号清单.md` 写明三终端启动顺序与空闲策略；按文档命令实际启动三终端，验证顺序无误。

## 4. 前端按钮与状态

- [x] 4.1 在 `web/src/api/config.js` 增加上传视频、启动检测、任务列表三个 API 方法；用浏览器控制台调用验证请求路径与 `{code,message,data}` 解析正确。
- [x] 4.2 在 `web/src/views/CamerasView.vue` 操作列增加“添加本地视频”“启动检测”按钮（`camera:manage` 可见），上传用 `<el-upload>` 单文件、启动取最近 `pending` 任务 id；用管理员账号打开 `/cameras`，验证按钮出现、上传成功提示、启动后提示“已加入检测队列”。
- [x] 4.3 在摄像头行增加最近检测列并每 3 秒轮询 `GET /detection-tasks`，显示中文状态与事件数（含“完成 · 检出 0 条”与“未检测”）；用岗位账号 `post-lab` 打开 `/cameras`，验证按钮不可见且轮询请求仍只读成功。
- [x] 4.4 新增 `tests/ui/test_TC-detection-task.mjs`：覆盖上传+启动成功、重复启动提示、无命中零事件显示、岗位账号只读；运行得到 0 FAIL。
- [x] 4.5 在 `docs/10-演示与答辩准备.md` 与 `docs/11-系统走查流程.md` 更新演示动线（三终端 → 上传 → 启动 → 看窗口 → 前端新事件）；按文档步骤走一遍，验证每步可见。

## 5. 集成验收

- [x] 5.1 跑 `tests/run_all.cmd` 全量回归，验证原有 API/UI/Unit 全通过且 `detection_task` 表不干扰既有用例。
- [x] 5.2 端到端验收：管理员上传火灾视频并启动 → 有头窗口出现检测框 → 前端任务变“完成 · 检出 2 条” → 事件列表新增两条 pending → 详情媒体证据可播放无框片段；再上传全黑视频 → 完成零事件、既有数据不变；记录截图与事件编号写入 `docs/07-进度.md`。

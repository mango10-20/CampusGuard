# Tasks

## 1. 数据库与配置底座

- [x] 1.1 数据模型与配置：`server/app/models/event.py` 增加 `event_key`（`String(160), nullable=True`）；对当前库执行 `ALTER TABLE event ADD COLUMN event_key VARCHAR(160) DEFAULT NULL, ADD KEY idx_event_key (event_key)`；同步 `docs/schema.sql` 的 `event` 建表与索引、`docs/03-数据库设计.md` §3 的 `event` 字段表；修正 `model_version` 第 1 行 `weights_path` 为 `yolov8/yolov8s.pt`（当前库 UPDATE + `docs/schema.sql` INSERT + docs/03 备注）；`server/app/core/config.py` 增加 `internal_token`（`INTERNAL_TOKEN`，默认 `campusguard-internal-dev-token`）与 `app_gpu_name`（`APP_GPU_NAME`，缺省 `None`）；`server/.env.example` 增两变量说明。
  - 验证：`SHOW COLUMNS FROM event LIKE 'event_key'` 与 `SHOW INDEX FROM event LIKE 'idx_event_key'` 命中；`model_version.id=1` 的路径文件存在；schema.sql 文本 grep `event_key` 与 `yolov8/yolov8s.pt`；导入 `app.core.config.settings` 打印两值。
- [x] 1.2 新建 `vision/config.yaml`：按 design D5 录入 server、models（`yolov8/yolov8s.pt`、专项 `best.pt`）、6 摄像头（source/detect/fps）、3 区域（points/bufferPx）、13 条规则（参数与库 `detection_rule` 一致，含 levelRules）与 `vision/requirements.txt`（说明复用 `torch241_cu124` 环境，不装新包）。
  - 验证：`D:\software\Anaconda3\envs\torch241_cu124\python.exe -c` 载入 yaml 打印 cameras=6、regions=3、rules=13、models=2，所有 source/detect/weights 路径存在。

## 2. 业务后端内部上报接口

- [x] 2.1 内部鉴权与健康检查：新增 `server/app/schemas/infer.py`、`server/app/services/infer.py`、`server/app/routers/infer.py`，`main.py` 注册 `infer` 路由；实现 `require_internal`（`X-Internal-Token` 常量时间比较 → 错误 401 `40101`；`request.client.host` 非回环/私网/链路本地 → 403 `40301`）与 `GET /api/v1/infer/health`（不写库，返回 `status:"up"`、`cameras`=camera 表行数、`gpu`=配置值或 null）。
  - 验证：重启 8000；`curl` 带正确 `X-Internal-Token` 访问 `/api/v1/infer/health` 返回 200 `{code:0,data:{status:"up",cameras:6,gpu:null}}`；不带/错 token 返回 401 `40101`；用 Python 假 Request（client `("8.8.8.8",1234)`）直调鉴权依赖断言 403 `40301`；不带 token 或带管理员 JWT 但不带 X-Internal-Token 仍 401。
- [x] 2.2 事件上报接口：在 `services/infer.py` 实现 `ingest_event(db, payload)` 并在 `POST /api/v1/infer/events` 暴露：Pydantic 字段与 service 校验（state/level/duration/confidence/路径/摄像头/规则匹配/regionId/modelVersionId，失败 400 `40001`）；`open` 查活跃事件（`event_key` 且 `end_time IS NULL`）幂等返回 `created:false`，否则生成 `AL-yyyymmdd-nnnn`、落 `event`（`status='pending'`、字段/默认值/region/model 回退）与快照 `event_media`、返回 `created:true`；`update`/`close` 按 key 取最新事件（无则 404 `40401`），更新 `end_time/duration_sec/confidence/event_level/snapshot_path`，`close` upsert 唯一 `clip` 媒体行，**不修改 `event.status`**、不写 review/task/log/camera；重复 `close` 幂等；`IntegrityError` 重试生成编号最多 3 次。
  - 验证：临时脚本（Temp，不入库）或 curl 覆盖：正确 open 新建并核对响应/字段/编号递增/快照媒体；缺省 regionId/modelVersionId/eventLevel 回退规则与启用模型；非法 state/level/路径/置信度/时长、不存在摄像头/规则、规则与摄像头或类型不匹配 → 400 `40001` 且无新增；重复 open 同 key → `created:false` 同 eventId/eventNo 且无重复媒体；close 后同 key 再 open → 新 eventId `created:true`；update/close 未知 key → 404 `40401`；update/close 更新时长/等级/快照路径（媒体行不重复）/clip 行且 status 仍 pending；人工 `POST /events/{id}/review` 判无效 → `false_alarm` 后再 close 状态仍 `false_alarm`；重复 close clip 行仍 1 条；全流程前后 review/task/system_log/camera 行与字段不变（`cameraOnline:false` 不改 camera.status/last_heartbeat）；`GET /events?status=pending&keyword=<eventNo>` 与 `GET /events/{id}` 看到 `snapshotUrl`、`media` 的 snapshot/clip 项；对上报事件调用复核成功并记录；清理测试事件/媒体。
- [x] 2.3 契约回填：更新 `docs/04-接口契约.md` §8（端点鉴权、请求/响应示例、幂等与活跃期规则、错误码 401/403/404/400、`gpu` 可选、健康 `cameras` 口径）与 §5 事件字段说明（`event_key` 不对外返回）；更新 `docs/05-状态机与业务规则.md` §5（32px 量化四舍五入、跟踪静止取最近 5 帧、eventKey 活跃期唯一）；确认 `docs/03`/`docs/schema.sql` 已在 1.1 同步，不改表结构以外内容。
  - 验证：`grep` 核对 §8 新增示例/错误码/口径；`git diff --stat docs/04-接口契约.md docs/05-状态机与业务规则.md docs/03-数据库设计.md docs/schema.sql` 仅相关段落变更。

## 3. 算法规则引擎

- [x] 3.1 `vision/rules.py` 连续帧与公共机制：实现 `eventKey` 拼接、32px 四舍五入量化 `targetId="B{regionId或0}-{qx}-{qy}"`、`levelFor`（默认取 levelRules.default，持续时间 `>2×min_duration_sec` 升一级、high 封顶）、生效时段判断、冷却字典；`confirm_frames > 0` 规则每帧取匹配类别且 `conf≥threshold` 的最高置信框，累计连续命中与首次时间，命中帧数 ≥ confirm_frames 且持续 ≥ min_duration_sec 且不在冷却才产生 `open`，缺失 `>max_gap_frames` 帧则 `close`/重置候选，输出 `open/update/close` 载荷（update 每秒最多一次）；`--once`/退出时关闭活跃事件。
  - 验证：随 3.3 单元测试；`python -c "import sys; sys.path.insert(0,'vision'); import rules"` 在 torch 环境导入通过。
- [x] 3.2 `vision/rules.py` 跟踪与区域静止：实现 IoU 贪心跟踪（同类别 IoU≥0.3，`TRK-0001` 递增，丢失 30 帧清除）、底边中心点与归一化多边形换算 854×480、`cv2.pointPolygonTest` 内缩/外扩 `buffer_px` 迟滞、停留计时、最近 N 帧（`confirm_frames>0` 否则 5）底边中心最大点对位移 `<stationary_threshold_px` 静止判定；`intrusion`（阈值 0）与 `illegal_park`/`fire_lane`（阈值>0）共用，进入/停留/离开/丢失关闭并写冷却。
  - 验证：随 3.3 单元测试；模型样例检测框（`media` 抽检结果）喂入规则可触发 CAM-02 intrusion、CAM-05 fire_lane、CAM-06 illegal_park。
- [x] 3.3 新增 `vision/tools/test_rules.py` 单元测试：覆盖 (a) 连续帧不足 confirm/min_duration 不开事件、中断 ≤max_gap 容忍、>max_gap 重置/关闭；(b) 冷却期内同 key 不开、冷却后可开；(c) fall mid→high 升级、high 不降、时段外跳过；(d) 禁区进入 <3s 不触发、迟滞带不抖动；(e) 区域内移动车辆不触发、回落后触发；(f) 事件关闭后同 key 再次可开（连续帧与跟踪各一）；(g) 退出时活跃事件被 close。
  - 验证：`D:\software\Anaconda3\envs\torch241_cu124\python.exe vision\tools\test_rules.py` 输出全部通过（exit 0）。

## 4. 算法服务运行时

- [x] 4.1 `vision/infer.py` 读帧与推理：实现 argparse（`--config` 默认 `vision/config.yaml`、`--once`）、配置/权重校验（缺失中文错误非 0 退出）、YOLO 模型加载（通用+专项自动设备）、启动健康检查（每 3 秒重试不退出，成功后开始）、`--once` 同步推进 6 路虚拟时间轴（事件时间落在近日窗口）与默认常驻模式 5fps 真实节拍循环、每 tick 帧按批 ≤4 分别过双模型（`imgsz=480,conf=0.25`），结果映射到摄像头/规则；单路素材缺失只记日志跳过不崩溃；Ctrl+C 收尾。
  - 验证：构造临时 config 将某摄像头 detect 指向不存在文件执行 `--once`（后端在线）→ 日志记录该路失败、其余路正常、退出 0；权重路径改写不存在 → 非 0 退出并输出中文错误；对 `infer.py` 加一个仅跑 1 个短素材（cam01）的临时配置 → 退出 0 并上报事件（真实全量在 5.1）。
- [x] 4.2 媒体生成：`open` 时保存 854×480 JPEG 到 `static/snapshots/{cam}-{ruleId}-{epochMs}.jpg` 并生成 `snapshotPath`；`close` 时用 `imageio_ffmpeg` 的 ffmpeg 从 `source` 截取 `max(0, 事件视频开始-3)` 起 10 秒到 `static/clips/{cam}-{ruleId}-{epochMs}.mp4`（先 `-c copy`，失败/时长异常回退 libx264 重编码），`source` 缺失或失败仅警告并省略 `clipPath`；目录不存在时创建。
  - 验证：在 4.1/5.1 产物上检查 JPEG 可 OpenCV 读取且 854×480、MP4 可读取且时长 ≤10.5s；临时配置将 CAM-01 source 改为不存在路径执行短流程 → `close` 仍发出、`clipPath` 为 null、快照存在（测后还原配置）。
- [x] 4.3 上报客户端与队列：在 `vision/infer.py`（或 `vision/client.py`）实现 `Reporter`：请求头 `X-Internal-Token`、`POST {baseUrl}/api/v1/infer/events` JSON、超时 2 秒、判定 HTTP 200 且 `code==0`；失败时载荷入 `deque`（上限 50，满则丢弃最旧并警告）按序重试；重试/发送不阻塞读帧且不抛到主循环崩溃；`--once` 结束前最多 5 秒尝试清空队列并记录剩余；载荷字段与 docs/04 §8.1 一致（含 `bbox`、`cameraOnline`、ISO 时间）。
  - 验证：临时 Python 假 HTTP 服务（`http.server`）先对前 2 次 POST 返回 503 后返回 200（记录顺序）→ Reporter 重试后全部成功且 `open` 先于 `update/close`；持续返回 503 并投递 >50 条 → 队列保留 50、最旧被丢弃日志出现、不抛异常；抓取请求体断言 17 个字段与 `X-Internal-Token` 头。
- [x] 4.4 端到端运行与行为核对：在后端在线、`INTERNAL_TOKEN` 一致下执行 `vision/infer.py --once`（6 路合成素材），核对进程 exit 0、6 路各 1 条事件、事件字段/时长/状态/媒体文件与 `event_media` 记录；事件列表/详情与人工复核流程可用；同时确认健康检查失败场景（后端停止时启动 `--once` 会持续重试且不写入事件，测后清理）。
  - 验证：贴 `--once` 终端输出与 SQL/API 结果：6 条新增 `pending` 事件（CAM-01 fire、CAM-02 intrusion、CAM-03 fall、CAM-04 smoke、CAM-05 fire_lane、CAM-06 illegal_park），duration 分别 ≥2/3/2/3/120/180，`event_media` 含 6 快照 + 2 片段（或更多），`static/snapshots` 与 `static/clips` 对应文件存在；总事件 17、任务仍 4；`GET /events/{id}` media 含 snapshot/clip；成功复核一条新事件后状态按预期变化。所有测试新增数据在 5.2 清理。

## 5. 页面验证、清理与收尾

- [x] 5.1 页面验收（无头 Edge 或现有脚本）：在端到端数据存在时打开 `/events`（待复核）与某条新事件详情，确认新事件行出现且缩略图可加载、详情包含快照图片与媒体列表中的 `.jpg`/`.mp4` 链接，控制台无报错；不改前端代码（如发现问题只修服务/配置）。
  - 验证：无头 Edge 截图/断言日志：新事件条目数量与 `snapshotUrl` 返回 HTTP 200、媒体链接存在；`npm run build` exit 0（未改前端）。
- [x] 5.2 清理与基线恢复：删除本轮验收新增的事件、`event_media`、`static/snapshots/` 与 `static/clips/` 生成文件（保留原有 AL-*.svg 与 seeds），确认事件恢复 11 条、任务 4 条、账号 8/人员 8/区域 6/摄像头 6/规则 13；如测试产生日志/相册文件一并清理。
  - 验证：SQL 计数输出与 `docs/07` 基线一致；`ls static/snapshots` 仅原 11 个 SVG、`static/clips` 为空。
- [x] 5.3 文档收尾：更新 `docs/08-运行方式与账号清单.md`（检测服务启动命令、`--once`、`INTERNAL_TOKEN` 默认值与修改方式、端口 8001 规划改为已启用进程说明）、`docs/09`（`model_version` 路径问题已处理、素材/验收结果）、`docs/07-进度.md`（检测服务行=完成待归档、当前阶段、下一步、最近变更）；追加项目日志。
  - 验证：`openspec validate add-detection-service --strict` 通过；`git status` 核对交付文件清单；`docs/07` 行更新。
- [x] 5.4 回归：清理后重跑 `Temp/cg-pw/check_password.cjs` 27/27、`check_statistics.cjs` 25/25；核对 8000 `/docs` 与 5173 首页 200、`server/.env` 未被提交、`media/` 与 `static/snapshots/clips` 未误入 Git。
  - 验证：脚本输出计数贴出；`git status --short` 不含 `.env`、`media/`、生成媒体。
- [x] 5.5 用户 review 后归档：`/openspec-archive-change add-detection-service`，同步 delta 生成 `openspec/specs/detection-ingest/spec.md` 与 `openspec/specs/vision-detection/spec.md`，`openspec validate --specs --strict` 通过，变更移入 `archive/YYYY-MM-DD-add-detection-service/`，更新 `docs/07-进度.md`。
  - 验证：`openspec list --specs` 含两份新 spec，`validate --specs --strict` 全通过，活跃变更为空。

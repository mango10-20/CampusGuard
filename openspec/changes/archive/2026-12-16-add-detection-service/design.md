# Design

## Context

- 业务端已完成认证、事件复核、任务派发/处置/复查、统计日志、配置域与账号管理；`event` 表有 `event_no`、`camera_id`、`rule_id` 等 17 列，`event_media` 已有 `media_type/path/offset_sec/file_size`，但 `event` 表没有保存 `eventKey` 的列。
- 后端尚无 `POST /api/v1/infer/events` 与 `GET /api/v1/infer/health`，`main.py` 没注册 infer 路由；`Vision config` 也不存在。
- 算法环境 `D:\software\Anaconda3\envs\torch241_cu124` 已有本地 `yolov8` 源码（`ultralytics`）、`opencv-python`、`numpy`、`PyYAML`、`imageio-ffmpeg`（自带 ffmpeg exe）与 `requests`，不装新依赖。通用权重实际在 `yolov8/yolov8s.pt`，专项权重 `yolov8/runs/campus_safety_5cls/weights/best.pt`；`model_version` 种子中通用路径 `yolov8/weights/yolov8s.pt` 写错，需修正。
- 6 路合成测试素材已就绪：`media/cam01..06.mp4`（1280×720@25fps）与 `media/camXX_detect.mp4`（854×480@5fps），方案 C 抽检 6/6 通过（docs/09、`media/test_media_manifest.json`）。6 路主测事件：CAM-01 fire、CAM-02 intrusion（区域 1）、CAM-03 fall、CAM-04 smoke、CAM-05 fire_lane（区域 2）、CAM-06 illegal_park（区域 3）。
- 行为契约见 `specs/detection-ingest`、`specs/vision-detection`；视频策略与片段口径见 docs/02 §3；规则参数见 docs/05 §4/§5 与库中 `detection_rule`。

## Goals / Non-Goals

**Goals**
- 补齐内部上报与健康检查端点，按 `eventKey` 幂等写入 `event`/`event_media`，不改人工状态，生成 `AL-yyyymmdd-nnnn`。
- 实现独立算法服务：6 类规则、双模型 480p 推理、IoU 跟踪、区域迟滞、静止与持续判定、冷却/分档、快照与 10 秒片段、上报重试。
- 用现有 6 路合成素材 `--once` 端到端验收，产出 6 条待复核事件并可在事件页看到截图/片段链接，不破坏基线 11 事件/4 任务。
- 同步 docs/03、04 §8、05 §5、schema.sql、docs/08、09。

**Non-Goals**
- WebSocket 推送、摄像头在线/心跳更新（`cameraOnline` 只接收不使用）、历史事件页 `/history`、反馈附件上传。
- 摄像头/规则配置改动自动同步到 `vision/config.yaml`（本切片为静态副本）。
- 真实视频拍摄/替换、模型重训、多机部署、性能压测（8 路）。

## Decisions

### D1 数据模型：event.event_key 为可空普通索引列

- `event` 加 `event_key VARCHAR(160) NULL`，索引 `idx_event_key(event_key)`，**不唯一**。理由：docs/05 §5.3 的语义是"同一 eventKey 在事件未结束前只对应一条 event"，关闭后同 key 可再次 `open`（冷却由算法控制）；唯一约束会永久占位导致再次运行/重启后无法产生新事件，也使重复 `--once` 不可验收。
- 种子/历史事件该列为 `NULL`；新上报事件必有值。同步 `server/app/models/event.py`、`docs/schema.sql`（CREATE TABLE + 索引）、`docs/03-数据库设计.md` §3 `event` 字段表；当前库执行：
  ```sql
  ALTER TABLE `event` ADD COLUMN `event_key` VARCHAR(160) DEFAULT NULL COMMENT '算法去重键' AFTER `event_no`,
    ADD KEY `idx_event_key` (`event_key`);
  ```
- `model_version` 第 1 行路径修正：`UPDATE model_version SET weights_path='yolov8/yolov8s.pt' WHERE id=1;` 并同步 `docs/schema.sql` 的 `INSERT INTO model_version` 与 docs/03 备注；`vision/config.yaml` 直接用真实路径。

### D2 后端结构、鉴权与健康检查

- 新增 `server/app/schemas/infer.py`（`InferEventIn` 继承 `CamelModel`，`eventKey` 必填 `min_length=1,max_length=160`，`state: Literal["open","update","close"]`，其余字段默认空；`snapshotPath`/`clipPath` 在 service 校验），`server/app/services/infer.py`，`server/app/routers/infer.py`；`main.py` 注册 `infer_router.router` 到 `/api/v1`。路由只做依赖与类型转换，校验与落库在 service。
- `core/config.py` 增加 `self.internal_token = os.getenv("INTERNAL_TOKEN", "campusguard-internal-dev-token")`、`self.app_gpu_name = os.getenv("APP_GPU_NAME") or None`；`.env.example` 增 `INTERNAL_TOKEN=campusguard-internal-dev-token` 与说明（改值需算法侧同改环境变量）；`.env` 本地可用默认值。
- 内部鉴权依赖 `require_internal(request)`（或 `_check_internal`）：
  - 取 `request.headers.get("X-Internal-Token")`，用 `hmac.compare_digest` 与 `settings.internal_token` 比较；缺失/不符抛 `AppError(40101, "内部调用凭据无效", 401)`。
  - 取 `request.client.host`，用 `ipaddress.ip_address` 判断 `is_loopback or is_private or is_link_local`；解析失败按非内网处理；不满足抛 `AppError(40301, "仅允许本机或内网调用", 403)`。不读 JWT；算法携带 Authorization 也无效。
  - 两个 `/infer/*` 路由都挂此依赖；顺序为先校验来源/令牌再读 body 业务校验（FastAPI 依赖先于 service；Pydantic body 解析仍在依赖之后? FastAPI 同时解析依赖与 body，但校验错误 400 可能先于鉴权；不要求严格顺序，测试非法 token 用合法 body）。
- `GET /infer/health`：`cameras = db.scalar(select(func.count()).select_from(Camera))`，返回 `ok({"status":"up","cameras":cameras,"gpu":settings.app_gpu_name})`；不写库。
- `POST /infer/events` 成功统一 `ok(data)`，响应 `{eventId,eventNo,created}`；错误统一走 `AppError`/`RequestValidationError`（40001/40101/40301/40401）。

### D3 上报服务逻辑与幂等

- 校验顺序（全部在写入前完成）：
  1. Pydantic 基础类型：`state` 枚举、`startTime`/`endTime` datetime（带时区→`to_local_naive`）、`durationSec` int ≥0、`confidence` 0–1、`eventLevel` 空或 `high/mid/low`；越界由 service 抛 `_bad()`（`40001` 中文消息）。
  2. `camera = select(Camera).where(Camera.code == cameraCode)`，不存在 `40001「摄像头不存在」`；`rule = db.get(DetectionRule, ruleId)` 不存在 `40001「规则不存在」`；`rule.camera_id != camera.id` 或 `rule.event_type != payload.event_type` → `40001「规则与摄像头或事件类型不匹配」`。
  3. `regionId` 非空时须 `DetectionRegion` 存在且 `camera_id == camera.id`，否则 `40001`；`modelVersionId` 非空时须 `ModelVersion` 存在，否则 `40001`；`bbox` 若非空须 4 个数值，仅校验不落库。
  4. `snapshotPath`/`clipPath`：strip 后空→`None`；以 `/` 开头、含 `..`、长度 >255 → `40001`；存储保持相对路径（如 `snapshots/x.jpg`）。
  5. `eventLevel` 缺省：`payload.event_level or (rule.level_rules or {}).get("default") or "mid"`；`targetId` strip 空→`None`。
- `open`：
  - 找活跃事件：`select(Event).where(Event.event_key == key, Event.end_time.is_(None)).order_by(Event.id.desc()).limit(1)`（加 `.with_for_update()`）；存在直接返回 `{eventId,eventNo,created:false}`，不改任何字段/媒体。
  - 不存在：解析 `start_local = to_local_naive(payload.start_time)`，日期 `%Y%m%d`；生成 `eventNo`：查 `select(Event.event_no).where(Event.event_no.like(f"AL-{day}-%"))`，取后缀可转 int 的最大值 +1，格式 4 位（无则 `0001`；已有 9006 则 `9007`）；插入 `Event(... status="pending", start_time=start_local, end_time=None, duration_sec=payload.duration_sec, snapshot_path=normalized_snapshot, event_key=key ...)`；`db.flush()`；`snapshotPath` 非空插入 `EventMedia(event_id, media_type="snapshot", path, offset_sec=0, file_size=_static_size(db_path))`（`file_size` 若 `static/<path>` 存在则取 `stat().st_size` 否则 `None`）。`IntegrityError`（并发同 eventNo）回滚重试最多 3 次；仍失败抛 `AppError(40901,"事件编号冲突，请重试",409)`。
  - `region_id = payload.region_id if not None else rule.region_id`；`model_version_id = payload.model_version_id if not None else select(active ModelVersion by rule.model_type)`；`target_id = payload.target_id`；`confidence` 直接存；`event_type = payload.event_type`。
  - commit 后返回 `created=true`。
- `update`/`close`：按 `Event.event_key == key` 取 `order_by(Event.id.desc()).limit(1)`（最新一条）；无 → `40401「事件不存在」`。
  - 公共更新：`duration_sec = payload.duration_sec`（update 时若提供；close 时若值为 0 且 end-start>0 则取 `max(0, int((end-start).total_seconds()))`）；`confidence` 仅当 payload 非空时覆盖；`event_level` 仅当 payload 非空（update/close 可升级，不降级由算法保证，服务端按给定值存储）；`end_time`：update 仅当 payload.end_time 非空时覆盖，close 用 payload.end_time or `datetime.now()`；`snapshot_path`：payload 非空且与当前不同时更新 `event.snapshot_path` 并同步唯一 `media_type="snapshot"` 的 `event_media.path`（无则插入）；`target_id` 不改。
  - `close` 额外：`clipPath` 非空时在 `event_media` 中 `media_type="clip"` 唯一行 upsert（存在则更新 path/file_size，否则插入，`offset_sec=0`）；重复 close 不新建第二行。`update` 不接受创建 clip。
  - **始终不改 `event.status`**，不写 review/task/log/camera；`cameraOnline` 忽略。
- 不做幂等去重日志；不写 `system_log`。异常自动回滚（Session 上下文/显式 rollback）。
- 服务函数导出：`ingest_event(db, payload) -> dict`、`health(db) -> dict`；`db.commit()` 在 service 内。`GET /events` 等现有查询无需改动，直接读取新行。

### D4 媒体文件约定与查询联动

- 算法侧生成文件后上报路径；业务服务不校验文件存在（`file_size` 能取则取）。
- 路径命名（算法）：`snapshots/{camLower}-{ruleId}-{targetId}-{epochMs}.jpg`、`clips/{camLower}-{ruleId}-{targetId}-{epochMs}.mp4`（包含 targetId 防同帧多目标重名），`epochMs` 取事件开始时间毫秒，重复运行/不同事件天然不覆盖；长度 <255。`static/snapshots/`、`static/clips/` 已存在且被 `.gitignore` 忽略。
- `GET /events/{id}` 现有 `media[]` 直接展示两类记录；事件列表 `snapshotUrl` 从 `event.snapshot_path` 拼 `/static/...`，已支持 `.jpg`。前端无需改动；事件列表/详情刷新后可见。

### D5 算法配置 vision/config.yaml

- 提交到仓库的静态配置副本（不含密钥，令牌读环境变量 `INTERNAL_TOKEN`，默认 `campusguard-internal-dev-token` 与后端一致）。结构：
  ```yaml
  server:
    baseUrl: http://127.0.0.1:8000
    tokenEnv: INTERNAL_TOKEN
    requestTimeoutSec: 2
    healthRetrySec: 3
  models:
    general: { path: yolov8/yolov8s.pt, imgsz: 480, confFloor: 0.25 }
    special: { path: yolov8/runs/campus_safety_5cls/weights/best.pt, imgsz: 480, confFloor: 0.25 }
  cameras:
    - { code: CAM-01, enabled: true, source: media/cam01.mp4, detect: media/cam01_detect.mp4, fps: 5 }
    # CAM-02..CAM-06 同上
  regions:
    - { id: 1, cameraCode: CAM-02, name: 实验室核心操作区, points: [[0.38,0.30],...], bufferPx: 8, enabled: true }
    # id 2 / 3 同库值
  rules:
    - { id: 1, cameraCode: CAM-01, regionId: null, eventType: fire, modelType: special,
        classNames: [fire, flame], confThreshold: 0.35, confirmFrames: 3, minDurationSec: 2,
        maxGapFrames: 3, stationaryThresholdPx: 0, cooldownSec: 60,
        activeStart: null, activeEnd: null, levelRules: { default: high }, enabled: true }
    # 其余 12 条按库中 detection_rule 原值抄录（含 intrusion 14 / illegal_park 15 / fire_lane 16）
  ```
- 摄像头/规则/区域的路径相对仓库根目录；`vision/infer.py` 以 `Path(__file__).resolve().parents[1]` 为根解析相对路径。配置校验：必填键缺失、规则引用不存在摄像头/区域/模型权重文件不存在 → 中文错误 + 非 0 退出。允许 `--config` 指向临时测试配置。
- `vision/requirements.txt` 只记录实际使用的包名（注释说明复用 `torch241_cu124` 环境、无需 pip install）与本地 `yolov8` 源码路径。

### D6 读帧、推理与时间轴

- 入口 `vision/infer.py`：argparse `--config`、`--once`；加载配置与模型（`YOLO(general_path)`、`YOLO(special_path)`，设备自动 cuda/CPU）；先探活（requests GET `/infer/health` 带 `X-Internal-Token`），失败日志后 `sleep(healthRetrySec=3)` 循环，直到 `code==0 && data.status=="up"`；Ctrl+C 设停止标志、跳出循环、flush 队列最多 5 秒、各资源释放后退出 0。
- 摄像头读取：对每个 `enabled` 摄像头用 OpenCV `VideoCapture(detect)` 读取 480p/5fps；`--once` 下每个文件从第 0 帧到 EOF 一次；默认常驻模式按 `1/fps=0.2s` 节拍（`time.monotonic` 调度）循环播放，EOF 后 `cap.set(POS_FRAMES,0)` 重播并保持全局时间单调。
- 时间轴：
  - 常驻模式：事件时间 = 真实本地时间 `datetime.now()`（帧时刻）。
  - `--once` 快跑：为让 192s 素材无需真实等待且事件时间落在近期，读取每路帧数 `N`（`CAP_PROP_FRAME_COUNT`，异常/0 时顺序读完缓存或按 EOF 估计），取 `T_end = run_started_at`，每帧虚拟时间 `T0 + t`，其中该路 `T0 = run_started_at - N/fps`；多路在统一虚拟时间轮询推进（按 tick i/fps，最大帧数 `maxN`），某路不存在该 tick 帧则跳过。事件 `startTime/endTime` 用该虚拟时间（带本地时区 `+08:00` 的 ISO），`durationSec` 由时间差取整。视频裁剪时间使用视频内时间 `t`（与虚拟时间解耦）。
  - 同一 tick 各摄像头的新帧收集为列表，按每批最多 4 帧调用 `general_model.predict(frames, imgsz=480, conf=0.25, verbose=False)` 与 `special_model.predict(...)`，将结果按帧序号映射回对应摄像头/规则；批处理失败重试一次，仍失败记日志跳过该批不崩溃。
- 框过滤：规则层按 `class_names` 与 `conf_threshold` 筛选；`confFloor=0.25` 作为模型输出下限减少无效框。多检测框时，连续帧类规则（fire/smoke/fall）每帧只取置信度最高的匹配框作为候选（避免同一团烟雾多框开出多事件）。

### D7 规则引擎 vision/rules.py

- 纯 Python 状态机（不依赖模型/IO，方便单元测试）：输入 `(cameraCode, t, detections_by_model, rules, regions)`，输出待发送的 payload 事件列表（`open/update/close`）与内部回调（用于生成快照/片段）。
- 数据：`RuleState`（每条规则）+ 字典：`presence[targetId] = {frames, first_t, last_t, gap, conf, bbox}`、`tracks`（跟踪器）、`active[eventKey] = ActiveEvent`、`cooldown[eventKey] = expiry_t`。
- 公共：`eventKey = f"{cameraCode}|{ruleId}|{eventType}|{targetId}"`；`levelFor(rule, duration)`：`base = (level_rules or {}).get("default") or "mid"`，若 `min_duration_sec>0 and duration > 2*min_duration_sec` 则升一级（`low→mid→high`，`high` 封顶）；时段：`active_start/active_end` 非空时用当前帧时刻的本地 `time` 判断（含两端；支持 `HH:MM` / `HH:MM:SS` 解析），区间外跳过该规则。
- 连续帧类（`confirm_frames > 0`，model_type=special）：
  - 对每条规则取最佳匹配框 `(cls in class_names, conf >= conf_threshold)`；计算中心 `(cx,cy)`（480p 像素），`qx=round(cx/32), qy=round(cy/32)`，`targetId=f"B{region_id or 0}-{qx}-{qy}"`。
  - 命中：对应 state `frames+=1`；`first_t` 首次记录；`last_t=t`；`gap=0`；若未激活且 `frames>=confirm_frames` 且 `(t-first_t)>=min_duration_sec` 且不在冷却 → 创建 active，`start=t_first`，`duration=(t-first_t)`，触发 `open`（snapshot 用当前帧，`targetId/conf/bbox` 当前）；若已激活且 `t - last_update >= 1.0` → 触发 `update`（duration/conf/bbox/level 按升级规则）。
  - 未命中：规则下所有候选 `gap+=1`；`gap > max_gap_frames` 时：若该候选项有 active → 触发 `close`（`endTime=last_t`，`duration=max(0,last_t-first_t)`，`state=close`）；清理候选并设 `cooldown[eventKey]=t_close+cooldown_sec`；无 active 的候选直接清理。候选仅在一个 key 上累计；每帧只更新最佳框对应 key，其余 key 记 miss。
- 跟踪类（`confirm_frames == 0`，model_type=general）：
  - 跟踪器 `IoU`（同类别匹配，IoU≥0.3，贪心最大匹配；未匹配检测新建 `TRK-0001` 递增；track 连续丢失 > 30 帧或标定 `max_gap_frames` 大值后删除；每次命中更新 bbox/conf/last_seen）。
  - 对每条规则取当前帧中类别属于 `class_names` 且 `conf >= conf_threshold` 的 track；对每个 track+rule 维持 `in_region / enter_t / last_t / gap / positions(last 5 bottom-center)`：
    - 区域：若规则 `region_id` 对应区域存在且启用；将归一化多边形换算到 854×480；底边中心 `((x1+x2)/2, y2)`；`d = cv2.pointPolygonTest(poly, point, True)`（内正外负）；未在区时 `d >= buffer_px` 进入（`in_region=True, enter_t=t, positions=[]`）；在区时 `d < -buffer_px` 离开 → 若 active 触发 `close`（end=last_t），清理该 track+rule 状态并设冷却；中间带保持。
    - 在区每帧更新 `last_t=t`、`gap=0`、`positions.append(point)` 保留最近 N（`N=confirm_frames or 5`）、conf/bbox；静止：若 `stationary_threshold_px > 0`，需 `len(positions)>=N` 且所有点对欧氏距离最大值 `< stationary_threshold_px`；否则静止检查视为通过。持续：`t - enter_t >= min_duration_sec` 且静止通过且未激活且不在冷却 → `open`（`start=enter_t`）；已激活每秒最多一次 `update`（含升级等级）。
    - 未出现在当前帧命中：该 track+rule `gap += 1`；`gap > max_gap_frames` → 关闭 active（`end=last_t`，duration=`last_t-enter_t`），清理状态并写冷却。
  - `intrusion`（静止阈值 0）与 `illegal_park/fire_lane`（阈值>0）共用同一逻辑，仅 `stationary_threshold_px` 区分。
- 全局结束：`--once` 所有 tick 读完或常驻模式 Ctrl+C/loop 边界时，对仍 active 的事件触发 `close`（`end=last_t`，duration=`last_t-enter_t`），并生成片段。冷却/候选在关闭后清理。

### D8 快照、片段与媒体生成

- 快照（open 时，在 `rules.py` 回调中执行）：当前帧 `frame`（854×480 BGR）`cv2.imwrite(static/snapshots/{camLower}-{ruleId}-{targetId}-{epochMs}.jpg, frame, [IMWRITE_JPEG_QUALITY, 90])`（含 targetId 防同帧多目标重名）；`epochMs=int(start_wall.timestamp()*1000)`；`snapshotPath=f"snapshots/{file}"`；写前 `mkdir(parents=True, exist_ok=True)`。失败记日志，仍上报 open（`snapshotPath=None`）。
- 片段（close 时）：`ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()`；`clip_start = max(0.0, event_video_start - 3.0)`（`event_video_start` 为事件开始对应的视频内秒数）；输出 `static/clips/{camLower}-{ruleId}-{targetId}-{epochMs}.mp4`；命令先尝试流拷贝：
  `ffmpeg -y -hide_banner -loglevel error -ss <clip_start> -i <source> -t 10 -an -c copy -movflags +faststart <out>`；
  若失败或 OpenCV 读出结果不存在/时长 > 10.5s/为 0，则回退重编码：
  `ffmpeg -y -hide_banner -loglevel error -ss <clip_start> -i <source> -t 10 -an -c:v libx264 -preset veryfast -crf 24 -pix_fmt yuv420p -movflags +faststart <out>`；
  成功 `clipPath=f"clips/{file}"`；`source` 缺失或两种命令都失败仅警告并 `clipPath=None`，不阻止 `close` 上报。
- `close` 的 `epochMs` 沿用事件开始时间，保证 snapshot/clip 同名不同后缀。

### D9 上报客户端与离线队列

- `vision/infer.py` 内 `Reporter`（或 `vision/client.py`）：基于 `requests`；`headers={"X-Internal-Token": token}`；`POST {baseUrl}/api/v1/infer/events` JSON，timeout=`requestTimeoutSec`；成功判定 HTTP 200 且 JSON `code==0`。
- 队列 `collections.deque()`；`enqueue(payload)`：若 `len>=50` 先 `popleft()` 并 `log.warning("待发队列已满，丢弃最旧事件 %s", dropped.eventKey)`；append；随后尝试 `flush()`。
- `flush()`：按序取队头发送；失败立即停止本轮，保留队头并记录日志（每类错误最多每 5 秒提示一次避免刷屏），下个 tick 或每秒重试；成功后 `popleft()` 继续下一条。不阻塞读帧/规则更新（请求超时 2 秒内；失败计入下一轮重试）。`--once` 结束/退出前调用 `flush(deadline=5s)` 循环重试；仍有剩余打日志（进程仍退出 0，因为已经完成素材处理；测试后端在线时应为 0 条）。
- 载荷字段与 docs/04 §8.1 完全一致：`eventKey, cameraCode, ruleId, regionId, modelVersionId, eventType, eventLevel, targetId, state, startTime, endTime, durationSec, confidence, bbox, snapshotPath, clipPath, cameraOnline`；`cameraOnline` 固定 `true`（本地文件可读时）；`bbox` 为 `[x,y,w,h]` 浮点四舍五入 1 位（由 xyxy 转换 `w=x2-x1,h=y2-y1`）；`startTime/endTime` ISO 带 `+08:00`；`endTime/clipPath` 在 open/update 为 `null`（`clipPath` 仅 close 非空）。
- `update` 频率由规则引擎保证 ≤1 次/秒/事件；`open` 后首个 update 至少在 1 秒后。

### D10 配置/权重修正与验收方式

- 配置中的规则原值抄自当前库：cameras 6、regions 3、rules 13、models 2；`weights_path` 使用实际存在文件；`model_version` 种子/库同步改为 `yolov8/yolov8s.pt`。
- 验收分层：
  1. 后端 API：Python/curl 脚本覆盖 D2/D3 全部场景（鉴权 401/403、health、参数 400、open 字段/编号/媒体、重复 open created=false、close 后同 key 新事件、update/close/404、重复 close 幂等、人工复核后 close 不改状态、事件列表/详情可见、不写 review/task/log/camera）。
  2. 规则单元测试：`vision/tools/test_rules.py`（或 `vision/rules.py` 自测入口）用合成检测序列验证：连续帧不足/中断超 gap、冷却、等级升级、时段窗口、短暂穿行、移动车辆、边界迟滞不抖动；不依赖模型/IO。
  3. 上报与队列：测试脚本用本地假 HTTP 服务（Python `http.server`）模拟先 503/超时后 200、超过 50 条，验证重试顺序、队列上限与不崩溃。
  4. 端到端：后端在线、令牌一致，`--once` 处理 6 路素材 → 6 条 pending 事件，核对类型/摄像头/时长/快照/片段；通过 8000 `/docs`/API 与无头 Edge 页面检查事件列表和详情显示截图与片段链接；验证后删除测试新增事件、event_media、快照/片段文件，恢复 11 事件/4 任务基线；回归 `check_password.cjs` 27 项、`check_statistics.cjs` 25 项（如统计基线被新事件影响则仅清理后重跑）。
- 时间成本预估：约 1795 帧检测版，批量 4 双模型在 4060 上约数十秒内完成；`--once` 不按视频真实时长等待。

## Risks / Trade-offs

- **配置副本漂移**：`vision/config.yaml` 与数据库 `detection_rule`/`camera`/`detection_region` 分离，页面改规则不会自动生效 → 本切片记录"修改后需同步 config.yaml"；后续可加导出脚本。
- **`event_key` 非唯一**：同一 key 结束后的新事件共享 key，靠 `end_time IS NULL` 找活跃事件；极端并发（两个 open 同时到达）可能创建两条活跃事件 → 单算法进程顺序上报；service 查询用 `FOR UPDATE` 并尽快提交；后续可加唯一约束（event_key, active flag）或会话后缀。
- **静态合成素材与真实视频差异**：合成素材只有静态平移/缩放，规则阈值/去重可能对真实素材的抖动/遮挡更敏感 → 阈值全在 config 中可调，真实素材接入后先调参；本切片验收只证明规则链路可工作。
- **方案 C 虚拟时间**：`--once` 的事件时间落在近几分钟内（不是真实等待 192s），`start/end` 与 `duration_sec` 自洽；常驻循环模式走真实时间。验收用 `--once` 快速完成，演示可用默认常驻模式。
- **`--once` 与常驻模式追踪 ID 重启**：`TRK-0001` 每次运行重新编号；因 `event_key` 只约束活跃期，旧事件已关闭后新开事件正常创建；若算法崩溃后立即重跑，同一场景会再产生事件（符合"疑似事件可重复上报"）。
- **模型推理无 GPU 时耗时长**：torch 环境默认用 CUDA；退 CPU 时 `--once` 可能分钟级，验收仍可跑通。
- **`close` 时片段生成失败**：只丢片段不丢事件；前端详情 media 少 clip 项，事件仍可复核。
- **不更新摄像头在线状态**：`cameraOnline` 被忽略，摄像头列表仍保持 `status=0`/无心跳；本切片不做心跳，页面在线状态维持已知占位。

## Migration Plan

1. 备份/确认数据库；执行 `ALTER TABLE event ADD COLUMN event_key ... ADD KEY idx_event_key`（幂等检查若列已存在跳过）；执行 `UPDATE model_version SET weights_path='yolov8/yolov8s.pt' WHERE id=1`。
2. 同步 `docs/schema.sql`、`docs/03-数据库设计.md`、`docs/04-接口契约.md` §8、`docs/05-状态机与业务规则.md` §5（量化四舍五入、N=5、事件 key 活跃期语义）、`docs/08`、`docs/09`、`server/.env.example`；重启 8000 加载 infer 路由。
3. 新增 `vision/config.yaml`、`vision/infer.py`、`vision/rules.py`、`vision/requirements.txt`；确认权重路径与令牌默认值；验证 `--config` 缺失路径报错退出。
4. 验收后清理测试事件/媒体行/static 文件，恢复基线；回滚：还原代码与文档，执行 `ALTER TABLE event DROP INDEX idx_event_key, DROP COLUMN event_key`，恢复 `model_version.weights_path`，删除生成的 `static/snapshots/clips` 新增文件（`static/` 内的测试文件均按文件名识别）。

## Open Questions

- 规则配置自动同步（DB→`vision/config.yaml`）与摄像头心跳/在线状态是否做、何时做，留待后续切片；本切片按上述静态配置与忽略 `cameraOnline` 处理。
- WebSocket 推送（docs/04 §9）与历史事件页 `/history` 仍为后续项，不在本切片。

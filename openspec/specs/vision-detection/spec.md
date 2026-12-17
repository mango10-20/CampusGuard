# vision-detection Specification

## Purpose

定义独立算法检测服务从本地测试素材读帧、双模型推理、连续帧类与跟踪区域停留类规则判定、去重冷却分级、快照片段生成及向业务服务上报与离线重试的行为契约，使 6 类事件可由视频自动产生并进入现有复核流程。

## Requirements

### Requirement: 配置加载与启动探活

`vision/infer.py` MUST 支持 `--config <path>`（默认 `vision/config.yaml`）与 `--once`。配置 MUST 提供服务地址、令牌环境变量、双模型路径、摄像头（`code/enabled/source/detect/fps`）、规则（参数与 `detection_rule` 一致，字段见 design D5）与检测区域。配置或权重文件缺失 MUST 输出中文错误并以非 0 退出。启动 MUST 轮询 `GET /infer/health`，失败每 3 秒重试不退出，收到 `status:"up"` 后才开始处理；Ctrl+C MUST 停止读帧、尝试清空待发队列后退出；`--once` 处理一遍启用摄像头素材后退出 0。

#### Scenario: 业务服务未就绪时持续重试探活

- **WHEN** 启动服务时 `/infer/health` 先返回 503 或连接失败、随后返回 200
- **THEN** 服务按约 3 秒间隔重试并记录日志，不退出，健康检查通过后才开始读帧与上报

#### Scenario: 权重文件缺失时快速失败

- **WHEN** 配置中的专项或通用模型权重路径不存在，执行 `--once`
- **THEN** 非 0 退出码，输出包含缺失权重路径的中文错误，不产生任何上报

### Requirement: 双模型推理与多路读帧

服务 MUST 以配置的 `detect` 文件（480p/5fps）作为输入，按文件帧率逐帧读取；`--once` 模式下每个启用摄像头按顺序处理完整文件一次后结束，默认常驻模式按 5fps 节拍循环播放。每帧 MUST 同帧串行过通用模型与专项模型（`imgsz=480`），置信度低于 0.25 的检测框先丢弃，再按各规则 `conf_threshold` 过滤；`enabled=false` 的摄像头 MUST 被跳过；单个摄像头素材缺失或损坏 MUST 记录错误日志并跳过该路，其他摄像头继续处理且进程不崩溃。

#### Scenario: 六路素材全量读取

- **WHEN** 以 `--once` 启动且 6 路配置摄像头均启用、素材存在
- **THEN** 6 路 `detect` 文件各被完整读取一次，进程退出码为 0

#### Scenario: 单路素材缺失不影响其他路

- **WHEN** 配置中 `cam03` 的 `detect` 路径指向不存在的文件，其余 5 路正常，执行 `--once`
- **THEN** 日志记录 cam03 读取失败，其余路照常推理并上报事件，进程不崩溃

### Requirement: 连续帧类规则（明火、烟雾、跌倒）

`confirm_frames > 0` 的规则 MUST 使用专项模型输出，按 `class_names` 与 `conf_threshold` 匹配；判定 MUST 以 `(cameraCode, ruleId)` 为粒度的场景级单计数器进行，不按目标身份分别计数。每帧 MUST 从本帧达标检测中取 `conf` 最高的一条作为命中证据（并列时取先出现者），命中后 `targetId` MUST 固定为 `B{regionId或0}-FULL`（规则未配区域时 `regionId` 取 0），`eventKey` MUST 为 `{cameraCode}|{ruleId}|{eventType}|{targetId}`。同一计数器连续命中帧数 MUST ≥ `confirm_frames` 且持续秒数 ≥ `min_duration_sec` 才发送 `state:"open"`；允许中断不超过 `max_gap_frames` 帧，超过后 MUST 重置计数器并关闭活跃事件；命中不足或持续不足 MUST NOT 产生事件。

#### Scenario: 三路连续帧素材各产生一条事件

- **WHEN** 以 `--once` 处理 `cam01`（明火，hold 5s）、`cam03`（跌倒，hold 4s）、`cam04`（烟雾，hold 5s）素材
- **THEN** 分别产生且仅产生 1 条 `fire`（CAM-01/规则 1）、`fall`（CAM-03/规则 12）、`smoke`（CAM-04/规则 7）事件；三条事件的 `targetId` 均为 `B0-FULL`、`eventKey` 均为 `{cameraCode}|{ruleId}|{eventType}|B0-FULL`；事件在目标出现后开启、在尾部失焦后关闭，lead/tail 不产生额外事件；置信度均不低于各自规则阈值

#### Scenario: 检测框抖动跨网格边界与多框同帧不拆分事件

- **WHEN** 同一条连续帧规则逐帧命中，但检测框中心在 32px 网格边界两侧来回抖动，且某几帧同时出现多个达标检测（置信度不同）
- **THEN** 计数器不因位置变化或检测框数量变化而重置，仍累计到 `confirm_frames` 与 `min_duration_sec` 后只发送 1 次 `open`（`targetId` 固定 `B{regionId或0}-FULL`），持续命中期间按 `update` 上报；每帧仅最高 `conf` 的检测参与计数与上报

#### Scenario: 命中不足或中断超限不产生事件

- **WHEN** 规则函数收到少于 `confirm_frames` 帧的命中，或命中后连续缺失超过 `max_gap_frames` 帧再命中，或总持续小于 `min_duration_sec`
- **THEN** 不产生 `open` 状态；缺失超过 `max_gap_frames` 前不累计为已完成事件

### Requirement: 跟踪与区域判定（禁区入侵）

`confirm_frames == 0` 且 `stationary_threshold_px == 0` 的规则 MUST 对通用模型 `class_names` 检测做 IoU 跟踪（IoU 不低于 0.3，贪心匹配）并分配 `targetId="TRK-0001"` 递增编号；以检测框底边中心 `((x1+x2)/2, y2)` 对规则 `region_id` 归一化多边形（换算到 854×480）判定：进入要求点在内缩 `buffer_px` 的多边形内，离开要求点在外扩 `buffer_px` 的多边形外，中间带保持原在区状态。在区域内连续停留 ≥ `min_duration_sec` 秒才 `open`；点离开外扩多边形 MUST `close`；连续未命中超过 `max_gap_frames` 帧 MUST `close`。

#### Scenario: 实验室素材产生一条禁区入侵事件

- **WHEN** 以 `--once` 处理 `cam02` 素材（人员停在实验室核心操作区 hold 5s）
- **THEN** 产生且仅产生 1 条 `intrusion` 事件（CAM-02/规则 14/区域 1，`targetId` 形如 `TRK-0001`），在目标进入区域满 3 秒后开启，尾部失焦后关闭；lead/tail 不产生事件

#### Scenario: 短暂穿行与边界带不触发

- **WHEN** 规则函数模拟人员在区域内停留 2 秒后离开，或底边中心点仅处于内缩与外扩多边形之间的迟滞带
- **THEN** 前者不产生 `open`；后者保持原状态，不因抖动反复开启或关闭

### Requirement: 违停与消防通道占用（区域 + 静止）

`confirm_frames == 0` 且 `stationary_threshold_px > 0` 的规则 MUST 对通用模型 `class_names`（`car`/`truck`/`bus`）做 IoU 跟踪并按同一区域迟滞口径判定；静止判定 MUST 取最近 N 帧有效底边中心点（N 为 `confirm_frames` 大于 0 时取该值，否则固定 5），任意两点最大位移 MUST 小于 `stationary_threshold_px`（480p 像素）。区域停留 ≥ `min_duration_sec` 且满足静止条件才 `open`；移动或离开后不满足条件 MUST NOT `open`，`close` 条件同禁区入侵。

#### Scenario: 静止车辆满足长时规则

- **WHEN** 以 `--once` 处理 `cam05`（消防通道占用，hold 126s）与 `cam06`（违停，hold 186s）素材
- **THEN** 分别产生且仅产生 1 条 `fire_lane`（CAM-05/规则 16/区域 2）与 1 条 `illegal_park`（CAM-06/规则 15/区域 3）事件，持续秒数分别不小于 120 与 180，尾部失焦后关闭；lead/tail 不产生事件

#### Scenario: 车辆在区域内移动不触发

- **WHEN** 规则函数模拟车辆在区域内停留超过 `min_duration_sec`，但最近 5 帧底边中心最大位移不小于 `stationary_threshold_px`
- **THEN** 不产生 `open`；当位移回落到阈值内并满足停留时长后才开启

### Requirement: 去重冷却、生效时段与等级

同一 `eventKey` 同时 MUST 只存在一个未结束事件；事件关闭后 `cooldown_sec` 内同一 `eventKey` MUST NOT 再次 `open`，冷却结束后才允许；规则配置了 `active_start`/`active_end` 时，不在本地时间区间内 MUST 跳过该规则判定。事件默认等级 MUST 取 `level_rules.default`（缺失时 `mid`）；事件持续秒数超过 `2 × min_duration_sec` 时 MUST 升一级（`low→mid→high`，最高 `high`，不降级），并通过后续 `update`/`close` 上报最新 `eventLevel`。

#### Scenario: 冷却期内不重复开事件

- **WHEN** 规则函数在 t=0 开启事件、t=10s 关闭且 `cooldown_sec=60`，同一 `eventKey` 在 t=30s 再次满足条件，t=80s 再次满足条件
- **THEN** t=30s 不产生新 `open`，t=80s 允许产生新事件

#### Scenario: 持续超时升级等级

- **WHEN** `fall` 规则默认等级为 `mid`、`min_duration_sec=2`，事件持续到第 5 秒（超过 4 秒）
- **THEN** 上报的 `eventLevel` 由 `mid` 升为 `high`；原本为 `high` 的事件保持 `high`；不在 `active_start`–`active_end` 时间内不判定该规则

### Requirement: 快照与事件片段

事件首次 `open` 前 MUST 将触发帧保存为 JPEG（854×480，非空）到 `static/snapshots/`，并上报相对路径 `snapshots/<文件名>.jpg`，文件名 MUST 包含摄像头代码、规则 id 与毫秒时间戳以避免多次运行覆盖；事件 `close` 前 MUST 用 ffmpeg 从该规则对应摄像头的原始素材（`source`）截取事件开始前 3 秒起最长 10 秒的 H.264 MP4 到 `static/clips/`，并上报 `clips/<文件名>.mp4`。原始素材缺失或 ffmpeg 失败 MUST 记录警告日志，仍发送不带 `clipPath` 的 `close` 上报；快照成功文件 MUST 可被 OpenCV 读取，片段 MUST 可被 OpenCV/ffprobe 识别且时长不超过 10 秒。

#### Scenario: 合成素材产生可读快照与片段

- **WHEN** 以 `--once` 处理 6 路素材并完成后检查 `static/snapshots/` 与 `static/clips/`
- **THEN** 每个事件的 `snapshotPath` 对应 JPEG 文件存在且宽 854、高 480；已关闭事件中 CAM-05、CAM-06 的 `clipPath` 对应 MP4 存在、可读取且时长约 10 秒（不超过 10.5 秒）

#### Scenario: 原始素材缺失时仍完成关闭上报

- **WHEN** 配置中某摄像头 `source` 路径不存在，其事件触发并关闭
- **THEN** 日志记录片段生成失败，`close` 上报的 `clipPath` 为空且事件正常结束，快照文件仍存在

### Requirement: 上报调用、离线队列与重试

服务 MUST 使用 `X-Internal-Token` 调用 `POST /api/v1/infer/events`，载荷包含 `eventKey`、`cameraCode`、`ruleId`、`regionId`、`modelVersionId`、`eventType`、`eventLevel`、`targetId`、`state`、`startTime`、`endTime`、`durationSec`、`confidence`、`bbox`、`snapshotPath`、`clipPath`、`cameraOnline`；事件状态序列 MUST 为 `open` → 若干 `update`（同一事件每秒最多一次）→ `close`。上报失败 MUST NOT 阻塞读帧或导致进程退出，载荷 MUST 进入本地内存队列（上限 50 条，满时丢弃最旧一条并记日志）并按原顺序重试，恢复后按序补齐；`--once` 结束前最多等待 5 秒清空队列，仍未发出的记录日志。

#### Scenario: 服务短暂不可用后按序补齐

- **WHEN** 业务服务对前 2 次 `POST /api/v1/infer/events` 返回 503、随后恢复 200
- **THEN** 服务不退出、不丢事件，恢复后按原顺序重发相同载荷（同一 `eventKey` 的 `open` 先于 `update`/`close`）并全部成功

#### Scenario: 队列达到上限丢弃最旧

- **WHEN** 业务服务持续不可用且待发载荷超过 50 条
- **THEN** 内存队列保留最近 50 条，最旧载荷被丢弃并写入警告日志，读帧与判定继续运行

### Requirement: 方案 C 测试素材端到端验收

在业务服务在线、`server/.env` 的 `INTERNAL_TOKEN` 与算法环境令牌一致时，对 6 个合成素材执行 `--once` MUST 退出码 0，并在库中新增且仅新增 6 条 `pending` 事件：CAM-01/`fire`、CAM-02/`intrusion`、CAM-03/`fall`、CAM-04/`smoke`、CAM-05/`fire_lane`、CAM-06/`illegal_park`；各事件 `end_time` 非空，`duration_sec` 分别不小于 2、3、2、3、120、180，`snapshot_path` 均指向存在的快照文件，`event_media` 含对应快照记录，且 CAM-05/CAM-06 含片段记录。

#### Scenario: 六路素材产生六条可复核事件

- **WHEN** 在基线 11 条事件、4 条任务下执行 `python vision/infer.py --once`（6 路素材均启用）
- **THEN** 进程退出 0；事件表新增 6 条 `status='pending'` 事件且摄像头/类型与预期一一对应，总事件数为 17、任务仍为 4；所有新增事件可在 `GET /api/v1/events?status=pending` 查到并带可用 `snapshotUrl`

#### Scenario: 业务服务未启动时不产生脏数据

- **WHEN** 业务服务 :8000 未启动时运行 `infer.py --once`
- **THEN** 服务停留在每 3 秒一次的健康检查重试，不发送事件、不创建事件或媒体记录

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

### Requirement: 演示可视化窗口（可选开关）

服务 MAY 在启动参数带 `--show` 时弹出一个本地窗口展示逐帧检测过程，用于现场演示；不带该参数时 MUST 完全不弹窗、不改变无人值守运行行为。`--show-fps` MUST 控制画面停留速度（默认 5，即 200ms/帧）。窗口 MUST 将同一批各路画面横向拼成一张，MUST 画出双模型检测框（通用模型青色、专项模型红色）并标注类别与置信度，MUST 在规则触发的帧显示含事件类型与状态的横幅；`--once` 结束前 MUST 停留约 1.5 秒再关闭窗口。`--show-classes` MUST 支持逗号分隔的类别白名单，仅画白名单内的框（如 `fire,flame,fall,person`），不指定时画全部；该过滤 MUST 只作用于窗口画面，不得改变检测、规则判定、媒体生成与上报的任何数据。可视化整体 MUST 只影响画面显示。

#### Scenario: 演示模式弹出带检测框的窗口

- **WHEN** 以 `--once --show --show-fps 5` 处理含明火与跌倒的素材
- **THEN** 本地弹出窗口逐帧显示画面与检测框，命中帧出现 `FIRE OPEN` / `FALL OPEN` 横幅，结束后窗口自动关闭，事件与快照/片段照常生成上报

#### Scenario: 只画白名单类别的框

- **WHEN** 以 `--once --show --show-classes fire,flame,fall,person` 处理素材，某帧还检出 truck、tv 等杂物类
- **THEN** 窗口只显示火/摔倒/人类别的框，杂物框不画；该帧的检测、规则判定与上报仍包含全部检出，事件与置信度不受过滤影响

#### Scenario: 默认运行不弹窗

- **WHEN** 以 `--once` 启动但不带 `--show`
- **THEN** 推理全程不创建图形窗口，行为与未引入可视化前一致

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

#### Scenario: 原始素材为 HEVC 时片段仍可被浏览器播放

- **WHEN** 摄像头原始素材是 HEVC 编码的 MP4，事件关闭后用 ffmpeg 生成片段
- **THEN** 片段被重编码为 H.264 / yuv420p，浏览器 Video 元素可直接播放，不再沿用源素材的 HEVC 编码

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

### Requirement: 常驻任务轮询模式

算法服务 MAY 以 `--service` 启动为常驻第三终端。该模式 MUST NOT 在启动时打开任何配置内摄像头素材；MUST 周期性轮询内部任务接口领取 `queued` 任务，空闲期间不占用 GPU 推理资源。领到任务后 MUST 临时以该任务绑定的摄像头与上传视频作为唯一推理源执行一次，完成后 MUST 释放该视频资源、回到空闲继续轮询。

#### Scenario: 空闲时不读素材

- **WHEN** 以 `--service` 启动且队列为空
- **THEN** 服务保持进程存活并周期性轮询，不打开任何视频文件、不产生事件上报、不占用 GPU 进行推理

#### Scenario: 领到任务后按任务素材推理

- **WHEN** 队列出现一条绑定 `CAM-01` 与上传视频的任务
- **THEN** 服务领取任务，仅以该上传视频为推理源执行一次，按 `CAM-01` 现有规则上报事件，完成后回到空闲轮询

#### Scenario: 算法未启动时任务不丢失

- **WHEN** 前端已启动任务但算法层进程尚未运行，随后算法层启动
- **THEN** 任务保持 `queued` 不被丢弃，算法层启动后领取并执行

### Requirement: 任务执行按区域快照判定占用

常驻任务模式执行上传视频时，`illegal_park` 与 `fire_lane` 规则 MUST 按规则 `regionId` 取得绑定区域后判定目标底边中心是否落入；区域 MUST 优先取任务下发的 `regions` 段，规则 MUST 取任务下发的 `rules` 段（含 `regionId`），不得用本地配置中同 id 的旧区域顶点覆盖任务快照。规则未绑定区域，或绑定的区域在任务下发 `regions` 中不存在/停用时，该规则 MUST 跳过而不产生事件，不得退化为"画面内任意静止目标均算占用"。

#### Scenario: 区域外静止车辆不计入占用

- **WHEN** 一段视频里近处一辆车停在禁停区内、远处 3 辆车停在禁停区外，`fire_lane` 规则绑定该区域且满足静止条件
- **THEN** 只上报近处这一辆车的占用事件，区域外 3 辆不产生事件，事件数按实际区域内目标计

#### Scenario: 任务执行采用下发区域快照

- **WHEN** 管理员在页面修改禁停区顶点后执行检测任务，任务下发的 `regions` 含新顶点、本地配置仍是旧顶点
- **THEN** 算法按任务下发的新顶点判定，区域外目标不误报，区域内目标正常上报

#### Scenario: 未绑定区域的规则被跳过

- **WHEN** 一条 `fire_lane` 规则的 `regionId` 为空，或引用的区域在任务下发 `regions` 中不存在
- **THEN** 该规则不产生任何占用事件，其余规则不受影响

### Requirement: 有头与无头窗口行为

`--service` 模式 MUST 支持带 `--show` 的有头启动与不带参数的无头启动。带 `--show` 时，MUST 仅在任务推理期间弹出检测窗口显示检测框，任务完成后 MUST 自动关闭窗口；不带 `--show` 时 MUST 全程不创建图形窗口。窗口行为 MUST NOT 改变检测、规则、上报、媒体生成与任务状态的任何数据。

#### Scenario: 有头启动显示检测窗口

- **WHEN** 以 `--service --show` 启动并领取一条检测任务
- **THEN** 任务推理期间弹出本地检测窗口显示逐帧检测框，任务完成后窗口自动关闭，事件与任务状态正常写入

#### Scenario: 无头启动不弹窗

- **WHEN** 以 `--service` 启动但不带 `--show` 执行同一任务
- **THEN** 全程无图形窗口，事件数量、置信度、片段与任务状态与有头模式一致

### Requirement: 活跃事件目标框红色着色

`--show` 演示窗口对跟踪类规则（`illegal_park`、`fire_lane` 等按目标跟踪判定的规则）MUST 在事件活跃期间（从 `open` 到 `close`）把对应目标车辆的检测框画成红色并标注事件类型，事件 `close` 后 MUST 恢复该框的常规颜色。同帧其他未触发事件的车辆框 MUST 保持常规颜色。该着色 MUST 只改变窗口画面颜色，MUST NOT 改变检测框坐标、置信度、规则判定、事件上报与媒体生成的任何数据。

#### Scenario: 占用事件活跃期间目标车辆框变红

- **WHEN** 以 `--show` 运行消防通道占用素材，某辆车触发 `fire_lane` 事件且处于 `open` 至 `close` 之间，同帧画面还有其他未触发事件的车辆
- **THEN** 该触发事件的车辆框画成红色并标注事件类型，其他车辆框保持常规颜色；本帧检测、规则判定、事件上报与快照/片段数据不受着色影响

#### Scenario: 事件结束后目标框恢复常规颜色

- **WHEN** 承接上场景，该车的占用事件 `close` 后，车辆仍在画面中且被继续检出
- **THEN** 该车检测框恢复为常规通用模型框颜色，不再显示红色与事件类型标注

#### Scenario: 不带 show 时无着色行为

- **WHEN** 以不带 `--show` 的方式运行同一素材并触发同一占用事件
- **THEN** 不创建图形窗口，也不产生任何与框着色相关的数据变化，检测、上报与媒体行为与引入着色前一致

### Requirement: 任务执行期间心跳与收尾

常驻模式 MUST 在任务执行期间对任务绑定的摄像头上报心跳，避免被后端离线扫描误判；任务结束（含命中与无命中）MUST 调用完成接口上报事件数，无命中时上报 0。推理产生的事件 MUST 按现有 `eventKey` 幂等规则写入，不得清空或改写既有数据。

#### Scenario: 任务期间维持在线

- **WHEN** 一条检测任务运行超过后端离线判定阈值
- **THEN** 该摄像头在任务期间保持在线状态，不被回落为离线

#### Scenario: 无命中任务正常收尾

- **WHEN** 上传全黑视频执行任务且模型无命中
- **THEN** 服务上报 `eventCount` 为 0 并完成任务，不产生事件，既有事件与其他数据保持不变

# Design

## Context

见 proposal.md 的 Why。当前系统是两个终端：业务后端 `:8000` 与前端 `:5173`；算法 `vision/infer.py` 只有 `--once`（跑完退出）和常驻循环播放配置素材两种模式，均由命令行手动启动，前端无法触发。后端已有反馈附件上传（单文件 multipart、服务端生成文件名、大小与类型校验）与按 `eventKey` 幂等上报的现成实现，可直接复用其模式。后端环境无 `imageio_ffmpeg`，转码只能在算法侧进行。

## Goals / Non-Goals

**Goals:**
- 打通"摄像头页上传视频 → 启动检测 → 算法领取执行 → 事件增量落库 → 状态回显"一条闭环。
- 算法作为第三个常驻终端，空闲零推理、有任务才跑，跑完自动回空闲。
- 有头/无头两种启动，演示时能看到实时检测框，且不改变任何数据结果。
- 任务执行不清库、不删历史，全黑视频自然零事件。

**Non-Goals:**
- 不上云、不做公网访问、不做多路实时推流、不引入任务队列中间件或额外数据库。
- 不改变检测规则、人工复核、派发处置、统计报表行为。
- 不做画框切片；事件详情媒体证据继续用无框原始片段。
- 不改变现有 `--once` 演示脚本的定位，常驻模式是新增而非替换。

## Decisions

1. **任务存储用一张新表 `detection_task`，不复用现有表。** 状态机与事件、处置任务都不同（pending→queued→running→done/failed），塞进现有业务表会污染状态语义。字段用 snake_case：`id`、`camera_id`、`source_path`、`status`、`event_count`、`error_message`、`created_at`、`started_at`、`finished_at`。第十九张表，同步 `docs/schema.sql`、`docs/03-数据库设计.md`、`docs/05-状态机与业务规则.md`。备选方案是放内存或文件，但重启即丢失、无法跨进程共享，否决。

2. **前后端接口与内部接口分域。** 面向前端的 `/cameras/{id}/video`、`/detection-tasks*`（JWT + `camera:manage`/`camera:view`，`{code,message,data}` 包裹）放 `routers/cameras.py` 与新增 `routers/detection_tasks.py`；面向算法的 `/infer/tasks/next`、`/infer/tasks/{id}/finish` 放 `routers/infer.py`，沿用共享令牌与本机/私网来源限制。备选是全部塞进 `infer.py` 并复用内部鉴权，但那样前端要持有内部令牌，越权风险高，否决。

3. **上传只落原片，转码放到算法侧。** 后端复用 `save_feedback_media` 的模式：只按扩展名与大小校验，服务端生成唯一文件名，存到 `static/uploads/`，写 `detection_task.source_path`。算法领到任务后，用 `imageio_ffmpeg` 把原片转成 854×480/5fps 检测版临时文件，任务结束删除。备选是后端转码，但后端环境没有 ffmpeg 依赖，否决。

4. **任务级素材覆盖，不改写摄像头配置。** 算法临时把任务的摄像头与检测版路径注入推理上下文，只跑这一路；不修改 `camera.source_path`/`detect_path`，避免演示污染正式配置。切片仍按现有 `save_clip` 从该摄像头原始素材截取，保证媒体证据是无框原片。

5. **`eventKey` 加任务后缀隔离。** 现有 key 为 `摄像头|规则|类型|B0-FULL`，同 key 已结束再开会自动生成新事件，本身支持增量；为彻底杜绝与历史撞 key，任务模式下在 key 末尾追加任务 id。这样每轮演示必然新增事件，且绝不改写历史。这属于算法侧 key 生成规则变化，已由 `detection-task` 的"只增不改"需求覆盖。

6. **空闲心跳与完成回执分开处理。** 常驻模式空闲时不发心跳、不扫离线；任务执行期间按现有 `heartbeat()` 周期上报绑定摄像头，避免被后端离线扫描回落。任务结束统一调 `finish` 上报 `eventCount`，无命中也上报 0，让前端能从"检测中"切到"完成"。

7. **有头窗口复用现有 `show_tick`。** `--service --show` 只控制窗口创建时机：任务开始 `namedWindow`，逐帧复用 `show_tick` 画框，任务结束 `destroyWindow`；不带 `--show` 走无窗口分支。可视化代码路径与 `--once --show` 完全一致，保证"窗口看到的效果"与"真实检测结果"是同一批数据。

8. **最近检测状态走轮询而非 WebSocket。** 前端每 3 秒 `GET /detection-tasks`，任务量小、状态字段轻，轮询足够且改动最小。备选是复用现有实时推送，但那要新增消息类型并改 `web-realtime`，超出本切片范围。

## Risks / Trade-offs

- [任务执行期间后端或算法重启] → 任务状态可能停在 `running`；不新增对外接口，由运维在库中把该行 `status` 改回 `pending` 后重新排队。本切片不实现自动超时回滚，避免误判长视频。
- [上传大文件占带宽与磁盘] → 设 50MB 上限、只收 mp4/avi/mov，服务端生成文件名防覆盖；与反馈附件 5MB 口径不同，在 `docs/04` 明确。
- [两个浏览器标签登录不同账号] → 沿用已记录的 localStorage 单登录态限制，演示按 `docs/10` 的双 profile 方案，本变更不处理。
- [算法 `next` 领取后崩溃] → 任务停留在 `running`，靠 reset 接口恢复；不做自动超时回滚，避免误判长视频。
- [无头模式现场看不到检测过程] → 演示统一用 `--service --show`，无头留给不演示的常驻运行。

## Migration Plan

1. 停掉当前算法进程；按 `docs/schema.sql` 给现有库 `ALTER TABLE`/建 `detection_task` 表，不迁移历史数据。
2. 更新 `docs/02/03/04/05/08/10` 与 baseline SQL（基线不含任务行即可）。
3. 启动顺序改为三终端：MySQL → 业务后端 `:8000` → 前端 `:5173` → 算法 `--service [--show]`。
4. 回滚：算法进程停掉即可回到两终端状态；新表可保留为空，不影响既有功能。

## Open Questions

无。用户已确认：任务完成后自动回空闲并关窗；摄像头列表显示最近检测状态。其余细节已在本 design 定稿，不阻塞实现。

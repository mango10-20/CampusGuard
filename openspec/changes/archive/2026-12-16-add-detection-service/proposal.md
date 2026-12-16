# Proposal

## Why

业务闭环的复核、派发、处置、统计都已可用，但事件只能来自 `seed_demo_events.py` 的演示数据：算法服务 `vision/` 目前只有合成素材脚本 `make_test_media.py`，业务后端也还没有 `docs/04` §8 约定的 `/infer/events`、`/infer/health` 端点。测试视频（6 路、覆盖 6 类事件与 3 个检测区域）和双模型权重已就绪，本切片把"视频 → 规则判定 → 事件落库"这段接通，让系统第一次跑通从检测到复核的完整链路。

## What Changes

- **数据库**：`event` 表新增可空索引列 `event_key`（`VARCHAR(160)`，普通索引，历史/种子事件为 `NULL`）。按 `docs/05` §5.3 的口径，同一 `eventKey` 只在事件未结束期间（`end_time IS NULL`）对应一条事件；事件关闭后同 key 再次 `open` 允许创建新事件（冷却期由算法控制），用于按 `eventKey` 幂等与去重；同步 `docs/schema.sql`、`docs/03-数据库设计.md`，当前库执行 `ALTER TABLE` 迁移。
- **业务后端内部接口**：
  - `POST /api/v1/infer/events`：算法推送 `open` / `update` / `close`，按 `eventKey` 幂等创建/更新 `event` 与 `event_media`（快照、片段），生成 `AL-YYYYMMDD-NNNN` 事件编号；只写事件域字段，**不修改 `event.status`**，不代替人工复核。
  - `GET /api/v1/infer/health`：返回 `{status:"up", cameras, gpu}` 供算法服务启动探活。
  - 两个端点不认 JWT，改用 `X-Internal-Token`（`INTERNAL_TOKEN`，有本地开发默认值）并限制来源为本机/私网；凭据错误 401 `40101`，非本机/私网来源 403 `40301`。
- **算法检测服务 `vision/`**：
  - `vision/config.yaml`：服务地址、模型路径、6 路摄像头、13 条规则、3 个检测区域的配置副本；权重路径按实际文件修正（通用模型 `yolov8/yolov8s.pt`，并同步 `model_version.weights_path`）。
  - `vision/infer.py` + `vision/rules.py`：读 `media/camXX_detect.mp4`（480p/5fps），通用 + 专项双模型推理；对 4 类事件做连续帧确认（火、烟、跌倒），对违停、消防通道占用、禁区入侵做跟踪 + 底边中心区域判定 + 最短持续/静止位移判定；实现去重键、冷却期、生效时段、等级默认值与持续时间升级。
  - 事件开始时生成快照（`static/snapshots/*.jpg`），结束时用 ffmpeg 从原始素材截取 10 秒 H.264 片段（`static/clips/*.mp4`，前 3 秒 + 后 7 秒）。
  - 启动先探活（每 3 秒重试，不退出）；上报失败进入本地内存队列（上限 50 条）按序重试；支持 `--once` 快速处理一遍测试素材后退出（用于验收），默认常驻按 5fps 节拍循环播放；Ctrl+C 收尾后退出。
- **文档与配置**：回填 `docs/04` §8（请求/响应示例、幂等与错误码、`gpu` 可选）、`docs/05` §5 实现口径（32px 网格四舍五入量化、跟踪静止取最近 5 帧）、`docs/03` 与 `docs/schema.sql`、`docs/08`/`docs/09` 的运行与素材说明；`server/.env.example` 增 `INTERNAL_TOKEN`；`model_version` 种子权重路径修正。不改前端代码（现有事件列表/详情已展示 `snapshotUrl` 与 `media` 列表；新事件刷新可见）。

## Capabilities

### New Capabilities

- `detection-ingest`: 业务后端接收算法事件的内部接口：鉴权与来源限制、健康检查、上报参数校验、`open`/`update`/`close` 幂等落库、事件编号与媒体关联，不改变人工状态机。
- `vision-detection`: 算法服务的推理与规则判定行为：配置加载、双模型读帧、连续帧类与跟踪/区域/静止类规则、去重冷却与分级、快照与片段、上报重试与 `--once` 验收流程。

### Modified Capabilities

- 无：既有 `event-review` / `task-dispatch` / `statistics-logs` / `camera-config` 的对外行为不变；本切片只新增事件来源入口与算法侧实现。

## Impact

- **数据库**：`event.event_key` 新列与唯一索引；`model_version` 第 1 行 `weights_path` 改为 `yolov8/yolov8s.pt`；不新增表，不改其他表结构。
- **后端**：新增 `server/app/routers/infer.py`、`services/infer.py`、`schemas/infer.py`，`core/config.py` 读 `INTERNAL_TOKEN`，`models/event.py` 加列，`main.py` 注册路由；`server/.env.example` 增变量。
- **算法侧**：新增 `vision/config.yaml`、`vision/infer.py`、`vision/rules.py`、`vision/requirements.txt`（只记录依赖，复用 `torch241_cu124` 环境；不装新依赖：`ultralytics` 本地源码、`opencv-python`、`numpy`、`PyYAML`、`imageio-ffmpeg` 已具备）。
- **前端**：不改；验证新事件在事件列表/详情可见（快照与片段链接）。
- **文档**：`docs/schema.sql`、`03`、`04` §8、`05` §5、`08`、`09`；无表结构以外的 API 变更。

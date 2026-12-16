# add-config-sync-heartbeat

## Why

算法服务的 `vision/config.yaml` 目前是数据库摄像头/区域/规则的静态副本，页面改完规则要手工抄一遍，抄漏了检测结果就和页面口径不一致。摄像头 `status`/`last_heartbeat` 字段虽然预留了心跳语义，但没有任何来源，列表永远显示离线。这两处断点让"摄像头与规则配置"和"检测服务"两个已归档切片在系统里仍是两张皮。

## What Changes

- 业务服务新增内部端点 `GET /api/v1/infer/config`，把启用模型、摄像头、检测区域、检测规则导出为算法配置 JSON；沿用 `X-Internal-Token` + 本机/私网限制，不写库。
- 算法服务启动时（探活通过后、读帧前）拉取该端点，把结果原子写入 `--config` 指向本地文件，再按既有 `load_config` 加载；拉取失败保留原文件、记录日志并按原配置继续，不阻断 `--once` 验收。显式 `--no-sync-config` 可关闭拉取。
- 业务服务新增内部端点 `POST /api/v1/infer/heartbeat`，按 `cameraCode` 更新 `camera.status=1`、`last_heartbeat=now()`；摄像头不存在或 `enabled=0` 时拒绝且不写库，不写系统日志。
- 后台扫描把超过心跳超时阈值的在线摄像头回落为 `status=0`，阈值与扫描间隔走环境变量；`camera.status` WebSocket 消息仍保持预留，不在本切片推送。
- 算法服务常驻模式按间隔向启用摄像头上报心跳，`--once` 模式每路开始前上报一次；心跳失败只记日志，不进事件离线队列、不影响推理。
- 回填 `docs/04` §4、§8、§9.2 与 `docs/05` 摄像头在线口径；`docs/03`、`schema.sql` 无需改表结构（只使用既有 `camera.status`/`last_heartbeat` 字段）。

## Capabilities

### New Capabilities

- `config-sync`: 业务服务导出算法可直接使用的检测配置，算法服务启动时拉取并以原子方式更新本地配置；覆盖端点鉴权、导出内容、拉取失败降级。
- `camera-heartbeat`: 算法服务上报摄像头心跳、业务服务更新在线状态与时间戳、超时回落与页面可见；覆盖端点鉴权、参数校验、状态语义与失败不写库。

### Modified Capabilities

无。现有 `vision-detection` 的「配置加载与启动探活」仍以本地 `--config` 文件为准，新增的拉取只是写入该文件的前置步骤；`detection-ingest` 的内部鉴权与健康检查原样复用，不修改其 Requirement。

## Impact

- 代码：`server/app/routers/infer.py`、`server/app/services/infer.py` 新增两个内部端点；`server/app/core/config.py` 与 `.env.example` 增加心跳阈值/扫描间隔；`server/app/main.py` lifespan 注册扫描任务；`vision/infer.py` 增加配置拉取、原子落盘与心跳上报。
- 接口：`GET /api/v1/infer/config`、`POST /api/v1/infer/heartbeat`，错误码沿用 40001/40101/40301/40401/40901。
- 文档：`docs/04-接口契约.md`（§4 在线状态来源、§8.3/§8.4、§9.2 预留说明）、`docs/05-状态机与业务规则.md`（摄像头在线口径）；`docs/03-数据库设计.md` 与 `docs/schema.sql` 不改表结构，仅在 §4 补字段使用说明。
- 依赖：无新增第三方库（复用 `requests`、`PyYAML`、`SQLAlchemy`）；素材路径沿用 `media/camXX_detect.mp4`，不动 `vision/config.yaml` 中 `server` 段常量。
- 用例规约：与小组《用例规约表》UC-13「摄像头管理」、UC-14「检测规则配置」无冲突，本切片是这两条用例的后台数据来源补齐，不新增用例、不改用例步骤；心跳与配置导出属于服务间运维契约，不应写进面向用户的用例规约。

# Tasks

## 1. 配置导出（后端）

- [x] 1.1 `server/app/services/infer.py` 新增配置序列化：从启用模型、摄像头、检测区域、检测规则生成 `server`/`models`/`cameras`/`regions`/`rules` 五段，按 D2 映射字段（`fps=5`、`imgsz=480`、`confFloor=0.25`，路径取库内原值），不输出令牌或密码。验证：携带正确令牌 `curl http://127.0.0.1:8000/api/v1/infer/config`，`data` 五段齐备、6 摄像头/13 规则、无 `token`/`password` 字段；把 CAM-01 `fire` 规则 `confThreshold` 改为 0.50 后导出值同步变化并改回。
- [x] 1.2 `server/app/routers/infer.py` 新增 `GET /api/v1/infer/config`，复用 `require_internal`，沿用 `{code,message,data}` 与 40101/40301，不写库。验证：无令牌 401 40101、错误令牌 401 40101、构造公网来源 403 40301；失败前后 `system_log`/`camera` 行数不变。
- [x] 1.3 回填 `docs/04-接口契约.md` §8.3 配置导出（端点、字段映射、示例响应、鉴权与错误）与 §4 配置来源说明。验证：文档示例字段与实际 curl 响应逐项一致，`docs/04` 中不再写「需手动同步」。

## 2. 算法侧配置拉取

- [x] 2.1 `vision/infer.py` 在健康探活后、读帧前请求配置端点，校验五段齐备后用临时文件 + `os.replace` 原子写入 `--config` 指定文件，保留 `server` 段常量；新增 `--no-sync-config` 关闭开关。验证：改库内规则阈值后默认运行按新值判定；端点失败/缺段时 YAML 与运行前逐字一致且日志为中文；带 `--no-sync-config` 时抓包无配置请求。
- [x] 2.2 用导出的 JSON 直接构造配置文件并执行 `load_config` 与 `--once` 单路短素材，验证字段无缺失、规则参数与库内一致、进程退出 0；回填 `docs/08` 运行命令与 `docs/09` 同步说明。验证：文档命令可原样复制执行。

## 3. 心跳上报与状态回落（后端）

- [x] 3.1 `server/app/schemas/infer.py` 新增心跳请求模型（`cameraCode` 去空白 1–32），`server/app/services/infer.py` 新增更新逻辑：成功置 `status=1`/`last_heartbeat=now()`，不写日志、不改其他档案字段；不存在 40401、`enabled=0` 为 40901。验证：curl 合法心跳返回 `data.status=1` 与本地 ISO 时间；空字段 400 40001、CAM-99 404 40401、停用摄像头 409 40901；失败前后 `camera` 行不变。
- [x] 3.2 `server/app/routers/infer.py` 新增 `POST /api/v1/infer/heartbeat` 复用 `require_internal`。验证：无令牌/错令牌 401 40101、公网来源 403 40301，均不写库。
- [x] 3.3 `server/app/core/config.py`、`server/.env.example` 增加 `CAMERA_HEARTBEAT_TIMEOUT_SEC=90`、`CAMERA_HEARTBEAT_SCAN_SEC=10`（非法/非正数回退默认），`server/app/main.py` lifespan 注册独立扫描任务：把超时在线摄像头置 0，不改 `last_heartbeat`。验证：人工把 `last_heartbeat` 改为 2 分钟前后一扫描周期 `status=0`；刚心跳的摄像头不被误判；环境变量设为非法值时使用默认；扫描异常不影响 HTTP 与 WS。
- [x] 3.4 回填 `docs/04` §4/§8.4/§9.2、`docs/05` 摄像头在线口径、`docs/03` §4 `camera` 字段使用说明（表结构不变）。验证：文档阈值/错误码/字段与实测一致，`camera.status` 仍标注为 WebSocket 预留。

## 4. 算法侧心跳

- [x] 4.1 `vision/infer.py` 常驻模式按 `heartbeatIntervalSec`（默认 30）向启用摄像头上报，`--once` 每路读帧前上报一次；上报失败只记中文日志，不进事件离线队列、不阻断退出。验证：`--once` 6 路各一次心跳且进程退出 0；`enabled=false` 的 CAM-03 无心跳请求；心跳端点返回 500 时事件数量与未开启心跳一致。

## 5. 集成回归与清理

- [x] 5.1 后端 Python 场景脚本覆盖两份 delta spec 全部场景（导出字段与鉴权、改规则生效、拉取失败的三种降级、心跳四种错误、超时回落、幂等、不误判、停用不上报），验证：全部断言通过，临时修改的规则/摄像头状态与日志恢复基线。
- [x] 5.2 无头 Edge 检查摄像头列表在线/离线标签与规则修改后的一次算法运行链路；回归 `check_events.cjs`、`check_password.cjs`、`check_statistics.cjs`、`check_config.cjs`，验证：脚本全过、`npm run build` exit 0。
- [x] 5.3 清理临时账号/事件/日志与 YAML 改动，核对 13 事件/5 任务/6 摄像头/13 规则基线、`static/feedback` 空、8000 `/docs` 与 5173 均 200、工作区无临时文件。

## Workflow follow-up

- 实现完成后由用户 review，再执行归档：同步 `config-sync`/`camera-heartbeat` 到主 spec、移动变更到 `openspec/changes/archive/`、更新 `docs/07-进度.md` 与项目日志。

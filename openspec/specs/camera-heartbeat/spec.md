# camera-heartbeat Specification

## Purpose

为 CampusGuard 摄像头在线状态提供真实数据来源：算法服务按周期上报心跳，业务服务更新时间戳与在线标记并在超时后回落离线，使摄像头列表的在线/离线显示有可验证依据。

## Requirements

### Requirement: 心跳端点与参数校验

`POST /api/v1/infer/heartbeat` MUST 校验 `X-Internal-Token` 与本机/私网来源（不读 JWT），失败返回 40101/40301。请求体 MUST 含 `cameraCode`（去首尾空白后 1–32 字符），缺失或超长返回 40001；摄像头不存在返回 40401，`enabled=0` 返回 40901。成功 MUST 返回 `{code,message,data}`，`data` 含 `cameraCode`、`status:1` 与本地 ISO 8601 格式的 `lastHeartbeat`。失败请求 MUST NOT 写库。

#### Scenario: 合法心跳更新在线状态

- **WHEN** 算法服务携带正确令牌对 `enabled=1` 的 CAM-01 上报 `{"cameraCode":"CAM-01"}`
- **THEN** HTTP 200、`code=0`，`data.status=1`、`data.lastHeartbeat` 形如 `2026-12-16T20:30:00+08:00`，摄像头列表该路显示「在线」

#### Scenario: 缺字段、不存在或停用摄像头

- **WHEN** 上报空 `cameraCode`、不存在的 CAM-99、或 `enabled=0` 的摄像头
- **THEN** 分别返回 HTTP 400 `code=40001`、HTTP 404 `code=40401`、HTTP 409 `code=40901`，`camera.status` 与 `last_heartbeat` 均不变

#### Scenario: 鉴权与来源失败不写库

- **WHEN** 不带令牌、令牌错误或从公网来源携带正确令牌上报心跳
- **THEN** 分别返回 HTTP 401 `code=40101` 与 HTTP 403 `code=40301`，`camera` 表无任何字段变化

### Requirement: 心跳写入与超时回落

成功心跳 MUST 把 `camera.status` 置 1、`last_heartbeat` 置服务端当前时间，MUST NOT 修改 `enabled`、`area_id`、素材路径或档案其他字段，MUST NOT 写 `event` 或 `system_log`；同一摄像头重复心跳 MUST 幂等。后台扫描 MUST 每 `CAMERA_HEARTBEAT_SCAN_SEC` 秒（默认 10）把 `status=1` 且 `last_heartbeat` 早于当前时间减去 `CAMERA_HEARTBEAT_TIMEOUT_SEC` 秒（默认 90）的摄像头置 `status=0`；扫描 MUST NOT 改写 `last_heartbeat`；环境变量非法或非正数时 MUST 回退默认值。

#### Scenario: 心跳只改在线字段

- **WHEN** 对 `status=0` 且 `last_heartbeat=NULL` 的摄像头上报一次合法心跳
- **THEN** `status` 变为 1、`last_heartbeat` 为当前时间；`enabled`、`detect_path` 等档案字段保持原值，`system_log` 与 `event` 行数不变

#### Scenario: 超时后回落离线

- **WHEN** 把一台 `status=1` 摄像头的 `last_heartbeat` 改为 2 分钟前，等待一个扫描周期
- **THEN** `status` 变为 0，`last_heartbeat` 仍为该旧时间；列表显示「离线」，不产生日志

#### Scenario: 刚心跳的摄像头不被误判

- **WHEN** 一台摄像头刚上报心跳，扫描周期随即触发
- **THEN** `status` 仍为 1，`lastHeartbeat` 未被扫描改写

#### Scenario: 重复心跳幂等

- **WHEN** 对同一摄像头连续上报两次合法心跳
- **THEN** 两次均返回 `code=0`，`status` 仍为 1，`system_log` 无新增记录

### Requirement: 算法侧心跳上报

算法服务常驻模式 MUST 每 `heartbeatIntervalSec` 秒（默认 30）向所有 `enabled=true` 摄像头上报心跳；`--once` 模式 MUST 在每路读帧前上报一次。上报失败 MUST 记录中文日志并继续推理，MUST NOT 进入事件离线队列、MUST NOT 阻断进程退出；对 `enabled=false` 摄像头 MUST NOT 上报。事件上报中的 `cameraOnline` 字段仍接收但忽略，不参与在线状态判定。

#### Scenario: 常驻模式周期上报

- **WHEN** 以默认心跳间隔常驻运行 70 秒且 6 路摄像头启用
- **THEN** 6 台摄像头的 `last_heartbeat` 均被更新、`status=1`，业务列表显示在线

#### Scenario: 单次模式每路上报一次

- **WHEN** 以 `--once` 运行 6 路素材，业务服务心跳端点可用
- **THEN** 6 路各上报一次心跳，进程正常退出 0，事件照常生成

#### Scenario: 心跳失败不影响推理

- **WHEN** 心跳端点返回 500，其余推理与事件上报端点正常，执行 `--once`
- **THEN** 日志记录心跳失败，6 路素材照常处理、事件数量与未开启心跳时一致，进程退出 0

#### Scenario: 停用摄像头不上报

- **WHEN** CAM-03 的 `enabled=false`，运行算法服务
- **THEN** 心跳端点未收到 CAM-03 的请求，该路按既有规则跳过，不产生该路事件

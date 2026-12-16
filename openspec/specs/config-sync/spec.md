# config-sync Specification

## Purpose

为 CampusGuard 算法服务提供配置自动同步：业务服务从数据库导出摄像头、检测区域、检测规则与启用模型，算法服务启动时拉取并原子更新本地配置，消除页面配置与检测参数之间的手工抄写。

## Requirements

### Requirement: 配置导出端点与鉴权

`GET /api/v1/infer/config` MUST 校验 `X-Internal-Token` 与本机/私网来源（与既有内部端点一致，不读 JWT），失败返回 40101/40301 且不写库。成功 MUST 返回 `{code,message,data}`，`data` 含 `server`、`models`、`cameras`、`regions`、`rules` 五段，结构与算法配置文件兼容，字段名维持 camelCase；内容 MUST 来自数据库当前值，MUST NOT 返回任何令牌或账号密码明文。

#### Scenario: 导出当前库内配置

- **WHEN** 从 `127.0.0.1` 携带正确 `X-Internal-Token` 请求 `GET /api/v1/infer/config`
- **THEN** HTTP 200、`code=0`，`data` 含五段；`cameras` 有 6 条且 `code` 为 CAM-01～CAM-06，`rules` 有 13 条；`data` 不含 `token`/`password` 字段

#### Scenario: 规则修改后导出反映新值

- **WHEN** 把 CAM-01 的 `fire` 规则 `confThreshold` 从 0.35 改为 0.50 后导出配置
- **THEN** 导出结果中该规则的 `confThreshold` 为 0.50，其余规则不受影响

#### Scenario: 无凭据或公网来源被拒绝

- **WHEN** 不带 `X-Internal-Token`、携带错误令牌，或从公网来源携带正确令牌请求配置导出
- **THEN** 分别返回 HTTP 401 `code=40101` 与 HTTP 403 `code=40301`，不返回配置内容且不写库

### Requirement: 导出字段与素材路径口径

导出 `cameras` MUST 使用 `code/name/enabled/source/detect/fps`，`source`/`detect` 取摄像头档案中的素材路径原值，`fps` 固定为检测版帧率 5，MUST NOT 把原始帧率字段当作检测帧率。`models.general`/`models.special` MUST 取各类型最新启用模型的权重路径与固定检测参数；`regions`/`rules` MUST 保留既有配置的全部参数字段与启用状态。各字段 MUST 使用算法侧已有名称，不做重命名。

#### Scenario: 摄像头路径与帧率

- **WHEN** 导出基线配置
- **THEN** CAM-01 的 `source` 为 `media/cam01.mp4`、`detect` 为 `media/cam01_detect.mp4`、`fps` 为 5，而非原始帧率 25

#### Scenario: 模型与长时规则参数

- **WHEN** 导出基线配置中的模型与 CAM-06 违停规则
- **THEN** `models.special` 权重路径指向专项模型 `best.pt`，`imgsz` 为 480、`confFloor` 为 0.25；违停规则 `minDurationSec=180`、`stationaryThresholdPx=15`

#### Scenario: 停用项仍导出

- **WHEN** 将某摄像头 `enabled` 置 0 后导出配置
- **THEN** 该摄像头仍在 `cameras` 中且 `enabled=false`，算法侧按既有规则跳过该路，不产生新增事件

### Requirement: 算法启动拉取与原子落盘

算法服务启动 MUST 在健康探活通过后、读帧前请求配置导出端点；成功时 MUST 先校验五段齐备，再原子写入 `--config` 指定文件并按既有加载流程使用新内容，写入 MUST NOT 改动 `server` 段常量。拉取失败（连接失败、非 200、`code≠0`、段缺失）MUST 保留原文件、输出中文日志并按原配置继续，不阻断 `--once` 退出。`--no-sync-config` MUST 完全跳过拉取。

#### Scenario: 页面改规则后一次运行生效

- **WHEN** 页面把 CAM-01 的 `fire` 规则 `confThreshold` 改为 0.50，再以默认参数运行算法服务
- **THEN** 启动阶段请求一次配置导出并把新阈值写入本地配置，该路按 0.50 判定，未再出现按 0.35 判定的事件

#### Scenario: 业务服务不可用时保留原配置

- **WHEN** 业务服务返回连接失败或配置端点返回 `code≠0`，执行 `--once`
- **THEN** 本地配置文件内容与运行前逐字一致，日志说明同步失败，算法按原配置继续处理并正常退出

#### Scenario: 配置结构缺段时保留原配置

- **WHEN** 配置端点成功返回但缺少 `rules` 段，执行算法服务
- **THEN** 不覆盖本地配置文件，输出包含缺失字段名的中文日志，按原配置继续

#### Scenario: 显式关闭同步

- **WHEN** 带 `--no-sync-config` 运行算法服务
- **THEN** 不发起配置导出请求，直接使用 `--config` 指向的本地文件

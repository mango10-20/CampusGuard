# camera-config Specification

## Purpose

提供 CampusGuard 设备与规则配置域的后端能力：责任区域、摄像头、检测区域（检测范围）、检测规则与模型版本查询的增删改查，含权限边界、唯一性与参数校验、派发可行性标记、删除约束与配置操作日志。

## Requirements

### Requirement: 责任区域列表查询

系统 MUST 提供 `GET /api/v1/areas`（需登录且 `camera:view`），返回 `{code,message,data}`，`data` 为区域数组（按 `id` 升序）。每项 MUST 含 `id`、`code`、`name`、`description`、`enabled`、`postAccountId`、`postAccountName`、`staffCount`、`cameraCount`、`assignable`；`assignable` 当且仅当区域启用、`cameraCount>0` 且存在启用未删除的岗位账号。

#### Scenario: 管理员查看区域列表与派发标记

- **WHEN** `admin` 请求 `GET /api/v1/areas`
- **THEN** HTTP 200，`code` 为 0，返回 6 个区域且按 `id` 升序；每项含 `postAccountId`、`postAccountName`、`staffCount`、`cameraCount`、`assignable`；区域「实验楼」的 `postAccountName` 为「实验楼保安亭」、`staffCount` 为 1、`cameraCount` 为 1、`assignable` 为 `true`

#### Scenario: 区域不可派发时 assignable 为 false

- **WHEN** 某区域未启用，或没有摄像头，或没有启用状态的岗位账号（其余条件满足）时请求 `GET /api/v1/areas`
- **THEN** 该区域 `assignable` 为 `false`（三者任一不满足即 `false`）；三个条件均满足时为 `true`

#### Scenario: 岗位账号只读与未登录/无权限

- **WHEN** `post-lab` 请求 `GET /api/v1/areas`，以及不带 token 请求、`viewer_tmp`（无 `camera:view`）请求同一端点
- **THEN** `post-lab` HTTP 200 可读；不带 token HTTP 401 且 `code` 为 40101；无 `camera:view` HTTP 403 且 `code` 为 40301

### Requirement: 责任区域新增与修改

系统 MUST 提供 `POST /api/v1/areas` 与 `PUT /api/v1/areas/{id}`（`camera:manage`），请求体 `{code,name,description?,enabled?}`。`code`、`name` MUST 非空且长度分别 ≤32、≤64；`code` 唯一冲突 40902；`enabled` 取 0/1（默认 1）；`PUT` 区域不存在 40401；校验失败 40001 并在 `message` 指出字段。

#### Scenario: 新增与修改区域成功

- **WHEN** `admin` 请求 `POST /api/v1/areas`，请求体 `{"code":"AREA-TEST","name":"测试区域","description":"临时","enabled":1}`，随后请求 `PUT /api/v1/areas/{新id}` 修改名称为「测试区域二」并置 `enabled=0`
- **THEN** 两次均 HTTP 200 且 `code` 为 0；新增后区域列表出现该区域（`assignable=false`，无摄像头无岗位账号）；修改后列表该区域名称为「测试区域二」、`enabled` 为 0、`code` 仍为 `AREA-TEST`

#### Scenario: 编码重复返回 40902

- **WHEN** `admin` 请求 `POST /api/v1/areas`，`code` 为已存在的 `AREA-LAB`
- **THEN** HTTP 409，`code` 为 40902，`data` 为 `null`，区域数量不变

#### Scenario: 必填缺失或长度超限返回 40001

- **WHEN** `admin` 请求 `POST /api/v1/areas`，`code` 为空或 `name` 缺失或 `name` 超过 64 字符
- **THEN** HTTP 400，`code` 为 40001，`message` 含字段提示（如「区域编码」「区域名称」），未创建区域

#### Scenario: 修改不存在的区域返回 40401

- **WHEN** `admin` 请求 `PUT /api/v1/areas/999999`，请求体合法
- **THEN** HTTP 404，`code` 为 40401

#### Scenario: 岗位账号无管理权限

- **WHEN** `post-lab`（有 `camera:view` 无 `camera:manage`）请求 `POST /api/v1/areas`
- **THEN** HTTP 403，`code` 为 40301，未创建区域

### Requirement: 责任区域删除

系统 MUST 提供 `DELETE /api/v1/areas/{id}`（`camera:manage`）。区域下仍有摄像头时 MUST 拒绝并返回 40901；区域不存在返回 40401。删除成功后，原属该区域的摄像头 `area_id` 置空，人员与岗位账号的 `area_id` 由外键置空（若存在）。

#### Scenario: 区域下有摄像头时拒绝删除

- **WHEN** `admin` 请求 `DELETE /api/v1/areas/2`（实验楼，下辖 CAM-02）
- **THEN** HTTP 409，`code` 为 40901，`message` 含「仍有摄像头」，区域与摄像头保持原状

#### Scenario: 删除无摄像头的区域成功

- **WHEN** `admin` 先新增无摄像头区域 `AREA-TMP`，再请求 `DELETE /api/v1/areas/{id}`
- **THEN** HTTP 200，`code` 为 0，该区域从列表消失；再删同一 id 返回 HTTP 404 且 `code` 为 40401

#### Scenario: 无权限或未登录

- **WHEN** `post-lab` 请求 `DELETE /api/v1/areas/{id}`，以及不带 token 请求
- **THEN** `post-lab` HTTP 403 且 `code` 为 40301；不带 token HTTP 401 且 `code` 为 40101

### Requirement: 摄像头列表查询

系统 MUST 提供 `GET /api/v1/cameras`（`camera:view`），返回摄像头数组（按 `id` 升序）。每项 MUST 含 `id`、`code`、`name`、`areaId`、`areaName`、`areaAssignable`、`scene`、`sourceType`、`sourcePath`、`detectPath`、`fpsOriginal`、`status`、`lastHeartbeat`、`thumbPath`、`enabled`；`areaAssignable` 与所属区域的 `assignable` 一致，未归属区域时为 `false`。

#### Scenario: 管理员查看摄像头列表

- **WHEN** `admin` 请求 `GET /api/v1/cameras`
- **THEN** HTTP 200，`code` 为 0，返回 6 个摄像头且按 `id` 升序；`CAM-02` 项 `areaId` 为 2、`areaName` 为「实验楼」、`areaAssignable` 为 `true`、`sourcePath` 为 `media/cam02.mp4`、`detectPath` 为 `media/cam02_detect.mp4`、`fpsOriginal` 为 25

#### Scenario: 未归属区域或区域不可派发

- **WHEN** 某摄像头 `area_id` 为空，或其所属区域不可派发（如岗位账号停用）时请求 `GET /api/v1/cameras`
- **THEN** 该摄像头 `areaId` 为 `null` 或原区域 id、`areaAssignable` 为 `false`

#### Scenario: 权限边界

- **WHEN** `post-lab`（有 `camera:view`）请求 `GET /api/v1/cameras`，以及 `viewer_tmp` 请求同一端点、不带 token 请求
- **THEN** `post-lab` HTTP 200；`viewer_tmp` HTTP 403 且 `code` 为 40301；不带 token HTTP 401 且 `code` 为 40101

### Requirement: 摄像头新增与修改

系统 MUST 提供 `POST /api/v1/cameras` 与 `PUT /api/v1/cameras/{id}`（`camera:manage`），请求体 `{code,name,areaId?,scene?,sourceType?,sourcePath?,detectPath?,fpsOriginal?}`。`code`/`name` 必填，`code` 唯一冲突 40902；`areaId` 非空时必须存在（否则 40001）；`sourceType` 为 1/2（默认 1）；`fpsOriginal` 1–120（默认 25）；响应附加 `dispatchWarning`：所属区域不可派发或为空时为「该摄像头事件将无法自动派发」，否则为 `null`；`PUT` 不存在 40401。

#### Scenario: 新增摄像头并返回派发提示

- **WHEN** `admin` 请求 `POST /api/v1/cameras`，请求体 `{"code":"CAM-99","name":"测试点位","areaId":7,"scene":"corridor","sourceType":1,"sourcePath":"media/cam99.mp4","detectPath":"media/cam99_detect.mp4","fpsOriginal":25}`，其中区域 7 为无启用岗位账号的区域
- **THEN** HTTP 200，`code` 为 0，`data` 含新摄像头字段（`code` 为 `CAM-99`、`enabled` 为 1、`status` 为 0）且 `dispatchWarning` 为「该摄像头事件将无法自动派发」；所属区域可派发时 `dispatchWarning` 为 `null`

#### Scenario: 编号重复返回 40902

- **WHEN** `admin` 请求 `POST /api/v1/cameras`，`code` 为已存在的 `CAM-01`
- **THEN** HTTP 409，`code` 为 40902，`data` 为 `null`，摄像头数量不变

#### Scenario: 所属区域不存在或字段非法返回 40001

- **WHEN** `admin` 请求 `POST /api/v1/cameras`，`areaId` 为不存在的 999999，或 `fpsOriginal` 为 0，或 `sourceType` 为 3，或 `name` 为空
- **THEN** HTTP 400，`code` 为 40001，`message` 指出具体字段，未创建摄像头

#### Scenario: 修改摄像头与不存在资源

- **WHEN** `admin` 请求 `PUT /api/v1/cameras/{CAM-01 id}` 修改名称为「走廊东口」、`areaId` 置 `null`；再请求 `PUT /api/v1/cameras/999999`
- **THEN** 第一次 HTTP 200，`code` 为 0，响应 `name` 为「走廊东口」、`areaId` 为 `null`、`dispatchWarning` 非空；第二次 HTTP 404，`code` 为 40401

#### Scenario: 岗位账号无管理权限

- **WHEN** `post-lab` 请求 `POST /api/v1/cameras` 或 `PUT /api/v1/cameras/{id}`
- **THEN** HTTP 403，`code` 为 40301

### Requirement: 摄像头分析启停

系统 MUST 提供 `PATCH /api/v1/cameras/{id}/status`（`camera:manage`），请求体 `{enabled: 0|1}`；仅更新 `camera.enabled`（分析开关），MUST NOT 修改在线状态 `status` 与 `lastHeartbeat`。`enabled` 非法返回 40001；摄像头不存在 40401；响应返回更新后的摄像头项。

#### Scenario: 停用分析与恢复

- **WHEN** `admin` 请求 `PATCH /api/v1/cameras/{CAM-01 id}/status`，请求体 `{"enabled":0}`，随后再请求 `{"enabled":1}`
- **THEN** 第一次 HTTP 200 且 `code` 为 0，`data.enabled` 为 0；数据库该摄像头 `enabled` 为 0 且 `status`、`last_heartbeat` 不变；第二次 `data.enabled` 为 1

#### Scenario: 非法取值或资源不存在

- **WHEN** `admin` 请求 `PATCH /api/v1/cameras/{id}/status`，请求体分别为 `{"enabled":2}`、`{}`、以及 id 为 999999
- **THEN** 前两者 HTTP 400 且 `code` 为 40001；不存在资源 HTTP 404 且 `code` 为 40401

#### Scenario: 无管理权限或未登录

- **WHEN** `post-lab` 请求 `PATCH /api/v1/cameras/{id}/status`，以及不带 token 请求
- **THEN** `post-lab` HTTP 403 且 `code` 为 40301；不带 token HTTP 401 且 `code` 为 40101

### Requirement: 检测区域查询与新增修改

系统 MUST 提供 `GET /api/v1/cameras/{id}/regions`（`camera:view`）与 `POST /api/v1/regions`、`PUT /api/v1/regions/{id}`（`camera:manage`）。检测区域字段 `id`、`cameraId`、`name`、`regionType`、`points`、`bufferPx`、`enabled`；`regionType` 取 `forbidden`/`parking`/`fire_lane`/`monitor`；`points` 为 `[[x,y],...]`，至少 3 个顶点且每坐标 0–1；`bufferPx` 0–200（默认 8）。摄像头不存在或区域不存在 40401；参数非法 40001。

#### Scenario: 查询摄像头检测区域

- **WHEN** `admin` 请求 `GET /api/v1/cameras/{CAM-02 id}/regions`
- **THEN** HTTP 200，`code` 为 0，返回数组且每项 `cameraId` 等于该摄像头 id；`CAM-02` 返回「实验室核心操作区」、`regionType` 为 `forbidden`、`points` 为 4 个点、`bufferPx` 为 8

#### Scenario: 新增、修改检测区域

- **WHEN** `admin` 请求 `POST /api/v1/regions`，请求体 `{"cameraId":{CAM-01 id},"name":"走廊监测区","regionType":"monitor","points":[[0.1,0.1],[0.9,0.1],[0.9,0.9],[0.1,0.9]],"bufferPx":6}`，再请求 `PUT /api/v1/regions/{新id}` 修改名称为「走廊监测区二」、`bufferPx` 为 10、`enabled` 为 0
- **THEN** 两次均 HTTP 200 且 `code` 为 0；新增响应含 `cameraId`、`points` 四点、`enabled` 默认 1；修改后名称为「走廊监测区二」、`bufferPx` 为 10、`enabled` 为 0

#### Scenario: 非法类型、点数与坐标返回 40001

- **WHEN** `admin` 请求 `POST /api/v1/regions`，分别传入 `regionType` 为 `corridor`、`points` 仅 2 个点、某坐标 1.2、`bufferPx` 为 201、`name` 为空，或 `cameraId` 为 999999
- **THEN** 均 HTTP 400，`code` 为 40001，`message` 指出字段，未创建检测区域

#### Scenario: 查询/修改不存在资源返回 40401

- **WHEN** `admin` 请求 `GET /api/v1/cameras/999999/regions`、`PUT /api/v1/regions/999999`
- **THEN** 均 HTTP 404，`code` 为 40401

#### Scenario: 权限边界

- **WHEN** `post-lab` 请求 `POST /api/v1/regions`，以及 `viewer_tmp` 请求 `GET /api/v1/cameras/{id}/regions`，不带 token 请求同一端点
- **THEN** `post-lab` HTTP 403 且 `code` 为 40301；`viewer_tmp` HTTP 403 且 `code` 为 40301；不带 token HTTP 401 且 `code` 为 40101

### Requirement: 检测区域删除

系统 MUST 提供 `DELETE /api/v1/regions/{id}`（`camera:manage`）；检测区域不存在返回 40401。删除成功后，引用它的规则 `region_id` 与事件 `region_id` MUST 自动置空，记录保留。

#### Scenario: 删除被规则引用的检测区域

- **WHEN** `admin` 请求删除一个被检测规则引用的检测区域（可用临时摄像头下新建的检测区域与临时规则/事件验证，避免破坏演示数据）
- **THEN** HTTP 200，`code` 为 0，该摄像头检测区域列表不再包含它；引用它的规则 `regionId` 变为 `null` 且规则保留；关联事件保留且 `regionId` 为 `null`

#### Scenario: 删除不存在资源与权限

- **WHEN** `admin` 请求 `DELETE /api/v1/regions/999999`；`post-lab` 请求 `DELETE /api/v1/regions/{id}`
- **THEN** `admin` 返回 HTTP 404 且 `code` 为 40401；`post-lab` 返回 HTTP 403 且 `code` 为 40301

### Requirement: 检测规则列表查询

系统 MUST 提供 `GET /api/v1/rules`（`rule:view`），支持可选 `cameraId`、`eventType` 过滤，返回规则数组（按 `id` 升序）。每项 MUST 含 `id`、`cameraId`、`cameraName`、`regionId`、`regionName`、`eventType`、`eventLabel`、`modelType`、`classNames`、`confThreshold`、`confirmFrames`、`minDurationSec`、`maxGapFrames`、`stationaryThresholdPx`、`cooldownSec`、`activeStart`、`activeEnd`、`levelRules`、`enabled`、`updatedAt`。

#### Scenario: 全量与过滤查询

- **WHEN** `admin` 请求 `GET /api/v1/rules`，再请求 `GET /api/v1/rules?cameraId={CAM-02 id}&eventType=smoke`
- **THEN** 全量 HTTP 200 且 `code` 为 0，返回 13 条规则按 `id` 升序，`eventLabel` 为中文类型名；过滤后所有项 `cameraId` 为该摄像头且 `eventType` 为 `smoke`，`cameraName` 与 `regionName` 正确（`regionId` 为空时 `regionName` 为 `null`）

#### Scenario: 按事件类型过滤与空结果

- **WHEN** `admin` 请求 `GET /api/v1/rules?eventType=fire_lane`，以及 `eventType=fire_lane&cameraId=1`（CAM-01 无该类型规则）
- **THEN** 前者返回 1 条 `fire_lane` 规则且 `regionName` 为「消防通道 A 段禁停区」；后者返回空数组 `[]`

#### Scenario: 权限边界

- **WHEN** `post-lab`（无 `rule:view`）请求 `GET /api/v1/rules`，以及不带 token 请求同一端点
- **THEN** `post-lab` HTTP 403 且 `code` 为 40301；不带 token HTTP 401 且 `code` 为 40101

### Requirement: 检测规则新增与修改

系统 MUST 提供 `POST /api/v1/rules` 与 `PUT /api/v1/rules/{id}`（`rule:manage`）。校验：摄像头存在；`eventType` 六类之一；`modelType` 由事件类型推导且传入须一致；`classNames` 非空去重且属于该类型启用模型 `classes`（排除 `cloud`）；`confThreshold` 0–1 三位小数；各数值非负且不超过上限（确认帧 100/持续 3600/容忍 100/静止 200/冷却 86400）；两套机制互斥（火烟跌倒确认帧>0 且静止=0；跟踪类确认帧=0，违停/通道占用静止>0，入侵允许 0）；`regionId` 属同一摄像头；生效时段成对且起早于止；`levelRules.default` 为 high/mid/low；失败 40001 并指出字段；规则不存在 40401。

#### Scenario: 新增合法规则与响应字段

- **WHEN** `admin` 请求 `POST /api/v1/rules`，请求体 `{"cameraId":{CAM-01 id},"eventType":"fall","modelType":"special","classNames":["fall"],"confThreshold":0.45,"confirmFrames":4,"minDurationSec":2,"maxGapFrames":3,"stationaryThresholdPx":0,"cooldownSec":60,"activeStart":null,"activeEnd":null,"levelRules":{"default":"mid"},"enabled":1}`
- **THEN** HTTP 200，`code` 为 0；列表新增一条规则，`modelType` 为 `special`、`classNames` 为 `["fall"]`、`confThreshold` 为 0.45、`levelRules` 为 `{"default":"mid"}`、`eventLabel` 为「跌倒」；`PUT /api/v1/rules/{id}` 修改 `confThreshold` 为 0.5 后生效

#### Scenario: 确认机制与数值越界校验

- **WHEN** `admin` 请求 `POST /api/v1/rules`，分别传入 `eventType=fire` 且 `confirmFrames=0`、`eventType=fire` 且 `stationaryThresholdPx=5`、`eventType=illegal_park` 且 `confirmFrames=3`、`eventType=illegal_park` 且 `stationaryThresholdPx=0`、`confThreshold=1.2`、`cooldownSec=-1`、`eventType=bad`、`modelType=general` 配 `eventType=fire`
- **THEN** 均 HTTP 400，`code` 为 40001，`message` 指出字段，规则数量不变

#### Scenario: 命中类别必须属于模型且排除 cloud

- **WHEN** `admin` 请求 `POST /api/v1/rules`，分别传入 `eventType=smoke` 且 `classNames=["person"]`、`classNames=[]`、`classNames=["cloud"]`，以及 `eventType=intrusion` 且 `classNames=["person"]`（其余字段合法）
- **THEN** 前三个 HTTP 400 且 `code` 为 40001（`message` 分别提示命中类别不属于该模型、命中类别不能为空、命中类别不能包含 cloud）；第四个 HTTP 200 且 `code` 为 0，规则保存成功

#### Scenario: 检测区域归属与时段时间校验

- **WHEN** `admin` 请求 `POST /api/v1/rules`，分别传入 `regionId` 为其他摄像头的检测区域、仅填 `activeStart`、`activeStart` 晚于 `activeEnd`、`levelRules` 为 `{"default":"urgent"}`
- **THEN** 均 HTTP 400，`code` 为 40001，`message` 指出字段

#### Scenario: 默认值与修改不存在资源

- **WHEN** `admin` 请求 `POST /api/v1/rules` 只传必填字段 `{"cameraId":{CAM-03 id},"eventType":"smoke","classNames":["smoke"],"confThreshold":0.4,"confirmFrames":5,"minDurationSec":3,"maxGapFrames":4,"stationaryThresholdPx":0,"cooldownSec":90}`；再请求 `PUT /api/v1/rules/999999`
- **THEN** 第一次 HTTP 200，`code` 为 0，`modelType` 为 `special`、`enabled` 为 1、`levelRules` 为 `{"default":"high"}`、`activeStart`/`activeEnd` 为 `null`；第二次 HTTP 404 且 `code` 为 40401

#### Scenario: 无管理权限

- **WHEN** `post-lab` 请求 `POST /api/v1/rules` 或 `PUT /api/v1/rules/{id}`
- **THEN** HTTP 403，`code` 为 40301

### Requirement: 检测规则删除

系统 MUST 提供 `DELETE /api/v1/rules/{id}`（`rule:manage`）；规则不存在返回 40401。删除后引用该规则的历史事件 MUST 保留且 `rule_id` 置空（外键 `ON DELETE SET NULL`）。

#### Scenario: 删除被事件引用的规则

- **WHEN** `admin` 请求 `DELETE /api/v1/rules/{id}`，该规则被至少一条历史事件引用
- **THEN** HTTP 200，`code` 为 0，规则列表不再包含它；对应历史事件仍存在且 `ruleId` 为 `null`（详情接口返回 `ruleId: null`）

#### Scenario: 删除不存在资源与权限

- **WHEN** `admin` 请求 `DELETE /api/v1/rules/999999`；`post-lab` 请求 `DELETE /api/v1/rules/{id}`
- **THEN** `admin` HTTP 404 且 `code` 为 40401；`post-lab` HTTP 403 且 `code` 为 40301

### Requirement: 模型版本查询

系统 MUST 提供 `GET /api/v1/models` 与 `GET /api/v1/models/active`（`rule:view`）。`/models` 返回模型版本数组（按 `id` 升序），项含 `id`、`name`、`modelType`、`version`、`weightsPath`、`classes`、`imgsz`、`map50`、`map50_95`、`isActive`、`trainedAt`、`createdAt`；`/models/active` 返回 `{general: {...}|null, special: {...}|null}`，取每个类型 `is_active=1` 者（多个取 id 最大）。

#### Scenario: 查询模型版本与当前启用模型

- **WHEN** `admin` 请求 `GET /api/v1/models` 与 `GET /api/v1/models/active`
- **THEN** `/models` HTTP 200 返回 2 条：`general/coco-v1` 与 `special/v1.0`，后者 `classes` 为 `["cloud","fall","fire","flame","smoke"]`；`/models/active` HTTP 200 返回 `general` 与 `special` 各一条且 `isActive` 为 1

#### Scenario: 权限边界

- **WHEN** `post-lab` 请求 `GET /api/v1/models` 或 `GET /api/v1/models/active`，以及不带 token 请求
- **THEN** `post-lab` HTTP 403 且 `code` 为 40301；不带 token HTTP 401 且 `code` 为 40101

### Requirement: 配置变更写操作日志

区域、摄像头、检测区域与规则的每次成功变更 MUST 写入 `system_log`：`module='camera'`、`success=1`、`user_id` 为操作账号、`target_type` 分别为 `area`/`camera`/`detection_region`/`detection_rule`、`target_id` 为对象 id 字符串、`detail` 含对象名称或编号；失败请求（400/403/404/409）MUST NOT 写成功日志。`GET /logs` 对这些动作 MUST 返回中文 `actionLabel`。

#### Scenario: 新增区域、启停摄像头、新增规则均写日志

- **WHEN** `admin` 依次成功执行新增区域、启停摄像头、新增规则
- **THEN** `system_log` 新增对应行，`module` 均为 `camera`，动作分别为 `area.create`、`camera.toggle`、`rule.create`，`user_id` 为 admin 账号 id，`target_id` 为新对象 id；`GET /api/v1/logs?module=camera&size=100` 返回的动作中文名分别为「新增区域」「启停分析」「新增规则」，未知动作不影响既有回退行为

#### Scenario: 失败请求不写成功日志

- **WHEN** `admin` 请求 `POST /api/v1/areas` 触发 40001 或 40902，或 `post-lab` 请求被 40301 拒绝
- **THEN** `system_log` 中不新增对应的 `camera` 模块成功日志行（既有日志计数不变）

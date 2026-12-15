# Proposal

## Why

认证、前端骨架、事件复核、区域派发与任务闭环、统计与日志六个变更已归档，业务主链路已能演示；但设备与规则配置仍是占位：`/areas`、`/cameras`、`/rules` 还是“该页面将在后续切片实现”，docs/04 §4 的区域、摄像头、检测范围、规则与模型接口都没有实现。管理员无法在界面维护摄像头档案、无法看到哪些区域“配不出人”（`assignable=false`）、无法在画面上配置检测多边形，也无法调整 `detection_rule` 的阈值、确认帧、时长、冷却与生效时段——docs/05 §4 明确“调参直接改检测规则，代码里不写死”，UC-13/UC-14 也把这部分列为系统管理员职责。本切片把配置域补齐，让设备、检测范围与规则参数可在页面上调整并能被演示，为后续检测服务按规则读取配置做准备。

## What Changes

**后端 `server/`**

- 责任区域接口（docs/04 §4，`camera:view` / `camera:manage`）：
  - `GET /api/v1/areas`：返回区域数组，项含 `id`、`code`、`name`、`description`、`enabled`、`postAccountId`、`postAccountName`、`staffCount`、`cameraCount`、`assignable`。`postAccount` 取该区域启用且未删除的岗位账号（`account_type='post'`，多个时取 id 最小）；`staffCount` 为该区域启用人员数；`cameraCount` 为该区域摄像头数；`assignable` 为“区域启用 且 有摄像头 且 有启用岗位账号”三者同时成立。
  - `POST /api/v1/areas`、`PUT /api/v1/areas/{id}`：请求体 `{code,name,description?,enabled?}`；`code` 唯一（重复 40902）、`code`/`name` 必填且长度校验、`enabled` 取 0/1；`PUT` 不存在 40401。
  - `DELETE /api/v1/areas/{id}`：区域下还有摄像头时拒绝（40901，`message` 说明“该区域下仍有摄像头，无法删除”）；不存在 40401；删除成功写日志（人员/岗位账号的 `area_id` 由外键 `ON DELETE SET NULL` 自动置空）。
- 摄像头接口（docs/04 §4）：
  - `GET /api/v1/cameras`（`camera:view`）：返回摄像头数组，项含 `id`、`code`、`name`、`areaId`、`areaName`、`areaAssignable`、`scene`、`sourceType`、`sourcePath`、`detectPath`、`fpsOriginal`、`status`、`lastHeartbeat`、`thumbPath`、`enabled`；按 `id` 升序。
  - `POST /api/v1/cameras`、`PUT /api/v1/cameras/{id}`（`camera:manage`）：请求体 `{code,name,areaId?,scene?,sourceType?,sourcePath?,detectPath?,fpsOriginal?}`；`code` 唯一（重复 40902）、`code`/`name` 必填；`areaId` 可空（未归属区域），非空时必须存在（否则 40001）；`sourceType` 为 1 或 2（默认 1），`fpsOriginal` 1–120（默认 25）。响应在摄像头字段外附加 `dispatchWarning`：为 `null`，或当所属区域为空/不可派发时为字符串“该摄像头事件将无法自动派发”。
  - `PATCH /api/v1/cameras/{id}/status`（`camera:manage`）：请求体 `{enabled: 0|1}`，启停该路“分析”开关（写 `camera.enabled`），**不修改**在线状态 `status` 与 `lastHeartbeat`（在线状态只由心跳更新，不允许手工伪造，UC-13 业务规则 4）。响应返回更新后的摄像头项。
  - 无删除摄像头端点（docs/04 §4 未定义）。
- 检测区域接口（`camera:view` / `camera:manage`，对应界面名称“检测范围”）：
  - `GET /api/v1/cameras/{id}/regions`：摄像头不存在 40401；返回该摄像头检测区域数组，项含 `id`、`cameraId`、`name`、`regionType`、`points`、`bufferPx`、`enabled`。
  - `POST /api/v1/regions`：请求体 `{cameraId,name,regionType,points,bufferPx?,enabled?}`；`regionType` 取 `forbidden`/`parking`/`fire_lane`/`monitor`；`points` 为归一化坐标 `[[x,y],...]`，至少 3 个顶点、每个坐标 0–1；`bufferPx` 0–200（默认 8）；`cameraId` 不存在返回 40001。
  - `PUT /api/v1/regions/{id}`、`DELETE /api/v1/regions/{id}`：修改/删除检测区域，不存在 40401；删除后引用它的规则 `region_id` 由外键 `ON DELETE SET NULL` 自动解绑，事件 `region_id` 同样自动置空。
- 规则接口（`rule:view` / `rule:manage`）：
  - `GET /api/v1/rules`（`rule:view`）：可选 `cameraId`、`eventType` 过滤；返回规则数组（不配分页），项含 `id`、`cameraId`、`cameraName`、`regionId`、`regionName`、`eventType`、`eventLabel`、`modelType`、`classNames`、`confThreshold`、`confirmFrames`、`minDurationSec`、`maxGapFrames`、`stationaryThresholdPx`、`cooldownSec`、`activeStart`、`activeEnd`、`levelRules`、`enabled`、`updatedAt`。
  - `POST /api/v1/rules`、`PUT /api/v1/rules/{id}`：请求体 `{cameraId,regionId?,eventType,modelType?,classNames,confThreshold,confirmFrames,minDurationSec,maxGapFrames,stationaryThresholdPx,cooldownSec,activeStart?,activeEnd?,levelRules?,enabled?}`。校验：摄像头存在；`eventType` 六种之一；`modelType` 由事件类型推导（`fire/smoke/fall`→`special`，`intrusion/illegal_park/fire_lane`→`general`），传入时必须一致；`classNames` 非空、去重、且都属于该类型启用模型 `classes`（`special` 排除遗留类 `cloud`）；`confThreshold` 0–1 且最多 3 位小数；`confirmFrames`/`minDurationSec`/`maxGapFrames`/`stationaryThresholdPx`/`cooldownSec` 为非负整数（上限依次 100/3600/100/200/86400）；两套确认机制互斥：火烟跌倒 `confirmFrames>0` 且 `stationaryThresholdPx=0`，入侵/违停/通道占用 `confirmFrames=0` 且 `illegal_park`/`fire_lane` 要求 `stationaryThresholdPx>0`（`intrusion` 允许 0，与 seed 与 docs/05 §4 一致）；`regionId` 非空时必须属于同一摄像头；`activeStart`/`activeEnd` 同时为空（全天）或同时填写且 `start < end`；`levelRules.default` 取 `high`/`mid`/`low`（缺省按事件类型默认等级）；`enabled` 取 0/1。失败统一 40001 并在 `message` 指出字段；规则不存在 40401。
  - `DELETE /api/v1/rules/{id}`（`rule:manage`）：删除规则；历史事件 `rule_id` 由外键 `ON DELETE SET NULL` 自动解绑，不删除历史事件。
- 模型接口：`GET /api/v1/models` 与 `GET /api/v1/models/active`（`rule:view`，只读）；`/models` 返回全部模型版本数组（含 `id`、`name`、`modelType`、`version`、`weightsPath`、`classes`、`imgsz`、`map50`、`map50_95`、`isActive`、`trainedAt`、`createdAt`）；`/models/active` 返回 `{general: {...}|null, special: {...}|null}`。
- 操作日志：区域/摄像头/检测区域/规则的增删改与启停写 `system_log`（`module='camera'`，动作 `area.create/update/delete`、`camera.create/update/toggle`、`region.create/update/delete`、`rule.create/update/delete`，`target_type` 分别为 `area`/`camera`/`detection_region`/`detection_rule`，`success=1`）；`app/services/logs.py` 的 `ACTION_LABELS` 补齐这些动作中文名。
- 新增 `server/scripts/seed_demo_cameras.py`：为 6 个摄像头各生成一张占位缩略图 SVG（`static/thumbs/CAM-01.svg` … `CAM-06.svg`），仅当 `camera.thumb_path` 为空时写入对应路径并生成文件，幂等、不改其他字段。
- 新增模块：`app/schemas/config.py`（如需）、`app/services/{areas,cameras,rules}.py`、`app/routers/{areas,cameras,rules}.py`，并在 `app/main.py` 注册；不新增第三方依赖。

**前端 `web/`**

- 新增 `api/config.js`（areas/cameras/regions/rules/models 的请求函数）；`utils/dict.js` 补事件类型、区域/检测区域类型、模型类型、预警等级、日志动作字典。
- `/areas` 由占位视图替换为真实“责任区域管理”页：表格展示区域编码、名称、描述、启用状态、岗位账号、人员数、摄像头数、派发状态；`assignable=false` 的行标红并显示“不可派发”（鼠标提示或文字说明原因：未启用/无摄像头/无启用岗位账号）；`camera:manage` 才显示“新增区域”“编辑”“删除”；新增/编辑弹窗（编码、名称、描述、启用开关）提交后刷新；删除前确认，40901 时显示后端 `message`；空态与加载失败提示。
- `/cameras` 由占位视图替换为真实“摄像头管理”页：表格展示缩略图（无则占位灰块）、编号、名称、所属区域（未归属标红“未归属区域”）、场景、原始/检测素材路径、在线状态与最近心跳、分析开关、操作；`camera:manage` 才可切换分析开关（调 `PATCH /cameras/{id}/status`，失败回滚并提示）及“新增摄像头”“编辑”；新增/编辑弹窗含编号、名称、所属区域下拉（含“未归属区域”）、场景、素材来源（本地视频/RTSP）、原始素材路径、检测版素材路径、原始帧率；保存成功时若响应带 `dispatchWarning` 则用 warning 提示；编号重复 40902 显示 `message`；每行有“检测范围”按钮打开检测区域弹窗。
- 新增 `components/RegionDialog.vue`（检测范围弹窗）：列出所选摄像头的检测区域（名称、类型、顶点数、缓冲像素、启用、编辑/删除）；新增/编辑表单含名称、类型（禁入区/禁停区/消防通道/监控区）、缓冲像素、启用与多边形编辑器——在 16:9 画布上点击添加顶点（归一化坐标 0–1，保留 4 位小数）、撤销上一点、清空，实时绘制多边形与顶点；至少 3 个点才可保存；删除确认；无 `camera:manage` 时只读。
- `/rules` 由占位视图替换为真实“检测规则配置”页（仅 `rule:view`，当前即 admin）：摄像头与事件类型筛选、查询/重置；表格展示摄像头、检测区域（空显示“全画面”）、事件类型、模型类型、命中类别（标签）、置信度、确认帧/最短持续/容忍中断/静止阈值、冷却、生效时段（空显示“全天”）、启用状态、操作；顶部“新增规则”；新增/编辑弹窗：事件类型选择后自动带出模型类型（只读）与命中类别多选项（来自 `GET /models`，排除 `cloud`）、切换事件类型时若未手动改过参数则填入推荐默认值；按两套机制禁用/置零互斥字段（火烟跌倒：连续确认帧可填、静止阈值固定 0；入侵/违停/通道占用：连续确认帧固定 0、静止阈值可填/必填）；置信度 0–1、各数值非负、命中类别至少 1 个、生效时段成对且起早于止、默认分级高/中/低；前端校验通过才发请求，后端 `message` 原样展示；删除确认；无 `rule:manage` 时不显示新增/编辑/删除。
- `router/index.js`：`VIEW_BY_NAME` 增加 `areas: AreasView`、`cameras: CamerasView`、`rules: RulesView`；`MENU_ROUTES` 与侧栏计数不变（admin 11 项、guard 7 项、viewer 4 项）。guard 有 `camera:view` 可只读查看 `/areas`、`/cameras`，无 `rule:view` 访问 `/rules` 被守卫拦回 `/dashboard`。

**不在本切片**

- 账号、人员与区域岗位账号绑定管理（`/accounts`、`/staff`、`admin01`、40904 等留在账号管理切片）；区域列表只展示岗位账号与派发标记，不在本切片修改岗位账号归属。
- `/history` 历史事件查询页；模型版本维护与模型训练；算法服务读取规则与热加载（检测服务切片）；WebSocket 推送；PDF 导出。

## Capabilities

### New Capabilities

- `camera-config`: 责任区域、摄像头、检测区域（检测范围）、检测规则与模型版本查询的后端可验证行为（含权限、校验、错误码与操作日志）。
- `web-camera-config`: 责任区域管理页、摄像头管理页、检测范围弹窗与检测规则配置页的前端可验证行为（含只读权限、表单校验与提示）。

### Modified Capabilities

（无。`web-shell` 的菜单/守卫/侧栏计数不变；`statistics-logs` 的日志查询行为不变，仅新增动作代码在 `ACTION_LABELS` 中的中文映射；`event-review`、`task-dispatch` 的接口与状态机不变。）

## Impact

- 代码：`server/app/schemas/config.py`、`app/services/{areas,cameras,rules}.py`、`app/routers/{areas,cameras,rules}.py`（新增）、`app/services/logs.py`（`ACTION_LABELS` 追加）、`app/main.py`（注册新路由）、`scripts/seed_demo_cameras.py`（新增）、`static/thumbs/*.svg`（seed 生成）；`web/src/api/config.js`（新增）、`web/src/utils/dict.js`（追加字典）、`web/src/components/RegionDialog.vue`（新增）、`web/src/views/{AreasView,CamerasView,RulesView}.vue`（新增）、`web/src/router/index.js`。
- 接口：实现 docs/04 §4 的 19 个端点（areas 4、cameras 4、regions 4、rules 4、models 2 中含 `/models/active` 共 20 个路径动作）；docs/04 §4 只有表与两个示例，其余请求/响应字段与校验规则由 design 定义，apply 收尾回填 docs/04 §4 示例、错误约定（40901/40902/40001 字段提示）与规则校验说明。
- 数据库：**不改表结构**，`schema.sql`、`docs/03`、`docs/05` 无需同步；使用现有 `area`、`camera`、`detection_region`、`detection_rule`、`model_version`、`user`、`staff`、`system_log`。`camera.area_id` 可空、删除区域 `ON DELETE SET NULL`、检测区域删除 `region_id` 自动解绑、规则删除 `event.rule_id` 自动解绑，均由现有外键保证。
- 文档：`docs/04 §4` 回填；`docs/06` 页面清单与 UC-13/UC-14 对应关系不变；`docs/07` 更新进度与下一步。
- 用例规约：覆盖 UC-13（摄像头管理）、UC-14（检测规则配置）。冲突一处：UC-14 业务规则 1 写“入侵、违停、通道占用……静止阈值大于 0”，但 `schema.sql` 种子中 `CAM-02` 的 `intrusion` 规则 `stationary_threshold_px=0`、docs/05 §4 表中入侵的静止阈值为“—”。本切片按 docs/05 与现有种子处理：`intrusion` 允许 0（仅按停留时长判定），`illegal_park`/`fire_lane` 要求 >0；不改历史种子数据。如组内要求严格按 UC-14，可后续统一调整种子与 docs/05，或在用例文本中把“静止阈值大于 0”限定为违停/通道占用。
- **待 review 确认的假设**：
  1. `PATCH /cameras/{id}/status` 的请求体为 `{enabled: 0|1}`，改的是分析开关 `camera.enabled`，不改在线状态 `status`（在线状态只读，由心跳/检测服务更新）。
  2. 摄像头 `areaId` 允许为空（未归属区域）；表单下拉包含“未归属区域”，保存时若所属区域无摄像头/无启用岗位账号/未启用，响应带 `dispatchWarning` 提示但**不阻止保存**（UC-13 异常流 5.1）。
  3. 删除区域仅按 docs/04 规定在“区域内还有摄像头”时返回 40901；有人员或岗位账号时允许删除，其 `area_id` 由外键置空。删除检测区域与删除规则直接允许，由外键 `ON DELETE SET NULL` 解绑规则/事件引用，不删历史事件。
  4. 检测规则按两套机制互斥校验（火烟跌倒：`confirmFrames>0`、`stationaryPx=0`；入侵/违停/通道占用：`confirmFrames=0`；违停/通道占用要求 `stationaryPx>0`，入侵允许 0）；`modelType` 由 `eventType` 强制推导；`classNames` 必须属于对应模型启用版本的 `classes` 且排除 `cloud`；`levelRules` 只接受 `{default: high|mid|low}`（缺省按事件类型默认等级）；`activeStart`/`activeEnd` 同时为空或同时填且 `start < end`。
  5. 规则列表与模型列表返回数组（不配分页）；区域、摄像头列表也返回数组（数据量小，docs/04 未要求分页）。
  6. 前端检测范围编辑用 16:9 画布点击添加顶点的方式生成归一化多边形坐标，不引入图形库或加载真实摄像头图片；摄像头缩略图用 `seed_demo_cameras.py` 生成的占位 SVG。
  7. 新增日志动作写 `module='camera'`；`logs.py` 的 `ACTION_LABELS` 与前端字典同步补中文名；不改既有日志写入逻辑。

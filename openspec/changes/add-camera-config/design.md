# Design

## Context

- 后端已有 `app/core`（Session、统一响应/异常、JWT、`require_permissions`）、18 表 ORM（含 `Area`、`Camera`、`DetectionRegion`、`DetectionRule`、`ModelVersion`）、认证/事件/任务/统计/日志接口、`/static` 挂载；`system_log` 现有 `module`：`auth`/`event`/`task`，`app/services/logs.py` 的 `ACTION_LABELS` 尚无 `camera` 模块的动作中文名。
- 前端已有 `MENU_ROUTES` 含 `/areas`（`camera:view`）、`/cameras`（`camera:view`）、`/rules`（`rule:view`），均指向 `PlaceholderView`；`utils/dict.js` 已有 `EVENT_TYPE_LABELS`/`EVENT_LEVEL_LABELS` 等字典；`api/request.js` 默认解包 `{code:0,data}`、错误抛 `ApiError`（带 code/message/data）；`auth.hasPermission()` 用于菜单过滤与按钮控制；`vite.config.js` 已代理 `/api`、`/static`。
- 角色权限（`schema.sql`）：`admin` 全部；`guard` 有 `camera:view`、无 `camera:manage`/`rule:view`；`viewer` 两者都无。菜单计数：admin 11、guard 7（含 `/areas`、`/cameras`）、viewer 4。
- 数据：`area` 6 行、`camera` 6 行（`thumb_path` 全为 `NULL`、`status` 全为 0）、`detection_region` 3 行、`detection_rule` 13 行（6 种 `event_type`）、`model_version` 2 行（`general/coco-v1`、`special/v1.0`，均 `is_active=1`）；区域 1–6 均有启用岗位账号；`staff` 8 人启用；`static/thumbs/` 尚未创建。
- 外键行为（`schema.sql`）：`camera.area_id` / `staff.area_id` / `user.area_id` `ON DELETE SET NULL`；`detection_rule.region_id`、`event.region_id`、`event.rule_id` `ON DELETE SET NULL`；`event.camera_id` `ON DELETE RESTRICT`；`detection_rule.camera_id`、`detection_region.camera_id` `ON DELETE CASCADE`。
- 行为契约见 `specs/camera-config`、`specs/web-camera-config`；接口清单见 docs/04 §4，规则默认值见 docs/05 §4，权限见 docs/05 §7。

## Goals / Non-Goals

**Goals**
- 补齐 docs/04 §4 的区域、摄像头、检测区域、规则、模型接口，权限正确、校验有具体字段提示、删除按外键与业务约束处理、变更写 `system_log`。
- 前端将 `/areas`、`/cameras`、`/rules` 从占位换成真实页面，含检测范围画布弹窗与规则表单联动；`guard` 对区域/摄像头只读；菜单、侧栏计数与守卫不变。
- 演示数据可开箱：`seed_demo_cameras.py` 为 6 个摄像头生成占位缩略图并回填 `thumb_path`；不破坏既有事件/任务/统计演示。

**Non-Goals**
- 账号、人员、区域岗位账号管理（`/accounts`、`/staff`、`admin01`）；删除摄像头（docs/04 §4 无端点）；模型版本维护/切换；算法服务读取规则与热加载；WebSocket；PDF 导出；`/history` 页面。

## Decisions

### D1 后端模块与路由权限

- 新增 `app/schemas/config.py`（`AreaIn`、`CameraIn`、`CameraStatusIn`、`RegionIn`、`RegionUpdateIn`、`RuleIn`，Pydantic v2 + `alias_generator`/`Field(alias=...)` 接受 camelCase）；请求体类型错误与缺字段由 pydantic 触发统一 40001。
- 新增 `app/services/areas.py`（`list_areas/create_area/update_area/delete_area`）、`app/services/cameras.py`（`list_cameras/create_camera/update_camera/toggle_camera/update_camera_status/list_regions/create_region/update_region/delete_region`）、`app/services/rules.py`（`list_rules/create_rule/update_rule/delete_rule/list_models/active_models`）。
- 新增 `app/routers/areas.py`（`/areas` 4 端点）、`app/routers/cameras.py`（`/cameras` 3 端点 + `/cameras/{id}/regions` + `/regions` 3 端点）、`app/routers/rules.py`（`/rules` 4 端点 + `/models`、`/models/active`），在 `app/main.py` 注册。
- 权限：`GET /areas`、`GET /cameras`、`GET /cameras/{id}/regions` → `camera:view`；其余区域/摄像头/检测区域写操作 → `camera:manage`；`GET /rules`、`/models`、`/models/active` → `rule:view`；`POST/PUT/DELETE /rules` → `rule:manage`。路由薄，逻辑与事务在 service；`ip` 从 `Request.client.host` 取（同 `routers/events.py`）。

### D2 区域与摄像头序列化

- 区域列表查询顺序：`Area` 全量按 `id` 升序；一次查 `Camera.area_id, COUNT(*) GROUP BY area_id`、`Staff.area_id, COUNT(*) WHERE enabled=1 GROUP BY area_id`、启用未删除岗位账号 `User WHERE account_type='post' AND status=1 AND deleted_at IS NULL ORDER BY id`（每个 `area_id` 取第一条为 `postAccountId`/`postAccountName`）。`assignable = bool(area.enabled == 1 and camera_count > 0 and post is not None)`。响应字段：`id/code/name/description/enabled/postAccountId/postAccountName/staffCount/cameraCount/assignable`。
- 区域写校验：`code`/`name` 空白 strip 后必填；`len(code)<=32`、`len(name)<=64`、`len(description)<=255`；`enabled` 只能 0/1（默认 1）；`code` 唯一冲突 40902（`message` “区域编码已存在”）；`PUT` id 不存在 40401。`POST` 返回新建区域序列化项；`PUT` 返回更新后的项（含重算的 `assignable`）。`DELETE`：先判 `Camera` 是否存在 `area_id==id`，存在则 40901（“该区域下仍有摄像头，无法删除”）；否则先写日志再 `db.delete(area)` 提交。
- 摄像头列表：一次查 `Area` map（id→(name, assignable)）与 `Camera` 全量按 `id` 升序；项字段 `id/code/name/areaId/areaName/areaAssignable/scene/sourceType/sourcePath/detectPath/fpsOriginal/status/lastHeartbeat/thumbPath/thumbUrl/enabled`；`areaName` 为区域名或 `null`；`areaAssignable = bool(area and area.assignable)`；`lastHeartbeat` 用 `to_local_iso`；`thumbUrl = f"/static/{thumb_path}" if thumb_path else None`。
- 摄像头写校验：`code`/`name` 必填（≤32/≤64）；`scene` ≤32；`sourcePath`/`detectPath` ≤255；`sourceType` ∈ {1,2}（默认 1）；`fpsOriginal` 1–120（默认 25）；`areaId` 可空，非空时 `Area` 必须存在否则 40001（“参数校验失败：所属区域不存在”）；`code` 唯一冲突 40902（“摄像头编号已存在”）；`PUT` 不存在 40401。`POST` 新建 `status=0`、`enabled=1`。`PUT` 不修改 `enabled`/`status`/`lastHeartbeat`/`thumbPath`。响应 = 摄像头项 + `dispatchWarning`：`None` 当所属区域可派发，否则 `"该摄像头事件将无法自动派发"`（`areaId` 为空或区域 `assignable=false`）。
- `PATCH /cameras/{id}/status`：`CameraStatusIn.enabled` 为 int 且仅 0/1（其他 → 40001）；不存在 40401；只写 `camera.enabled`，返回摄像头项（无 `dispatchWarning`，前端列表自行判断）。

### D3 检测区域校验

- `RegionIn`：`cameraId`、`name`、`regionType`、`points`、`bufferPx`（默认 8）、`enabled`（默认 1）。`RegionUpdateIn`：`name`、`regionType`、`points`、`bufferPx`、`enabled`（不含 `cameraId`，不迁移摄像头）。
- 校验：`name` 必填且 ≤64；`regionType ∈ {forbidden, parking, fire_lane, monitor}`（否则 40001 “参数校验失败：检测范围类型不合法”）；`points` 为 list 且长度 ≥3（“至少需要 3 个顶点”），每点长度为 2 的数值列表且 `0 <= x,y <= 1`（“顶点坐标必须在 0–1 之间”），入库前四舍五入到 4 位小数；`bufferPx` 0–200；`enabled` 0/1；`POST` 时 `cameraId` 必须存在否则 40001（“参数校验失败：摄像头不存在”）；`PUT/DELETE` 区域不存在 40401。
- `GET /cameras/{id}/regions`：摄像头不存在 40401；按 `id` 升序返回数组，项字段 `id/cameraId/name/regionType/points/bufferPx/enabled`。

### D4 规则校验与序列化

- 常量：`EVENT_TYPE_MODEL = {fire: special, smoke: special, fall: special, intrusion: general, illegal_park: general, fire_lane: general}`；`PRESENCE_TYPES = {fire, smoke, fall}`；`STATE_TYPES = {intrusion, illegal_park, fire_lane}`；`DEFAULT_LEVEL = {fire: high, smoke: high, fall: mid, intrusion: high, illegal_park: mid, fire_lane: high}`；事件中文名复用 `services.events.EVENT_LABELS`。
- 校验顺序（全部抛 `AppError(40001, "参数校验失败：<具体原因>", 400)`）：
  1. `cameraId` 存在（不存在：“摄像头不存在”）；`eventType` ∈ 六类（否则“事件类型不合法”）。
  2. `modelType` 请求可省略；传了必须等于 `EVENT_TYPE_MODEL[eventType]`（否则“模型类型与事件类型不匹配”）；最终入库值用推导值。
  3. 取对应类型启用模型：`select(ModelVersion).where(model_type==推导值, is_active==1).order_by(id.desc()).first()`；无则报“未找到启用的模型版本”。允许类别集合 = `set(model.classes) - {"cloud"}`。
  4. `classNames`：list[str] 且去空白后至少 1 个（“命中类别不能为空”）；含 `cloud` → “命中类别不能包含 cloud”；任一项不在允许集合 → “命中类别不属于该模型”；服务端按原顺序去重后存储（重复项不报错）。
  5. `confThreshold`：数值 0–1（含）且最多 3 位小数（`Decimal(str(v)).as_tuple().exponent >= -3` 或 `round(v,3)==v`；否则“置信度阈值需在 0–1 之间且最多 3 位小数”）；入库 `Decimal(str(round(v,3)))`。
  6. 整数范围：`confirmFrames` 0–100；`minDurationSec` 0–3600；`maxGapFrames` 0–100；`stationaryThresholdPx` 0–200；`cooldownSec` 0–86400（pydantic `ge/le` 直接拦截）。
  7. 机制互斥：`eventType in PRESENCE_TYPES` 时必须 `confirmFrames > 0`（“火烟跌倒规则需设置连续确认帧数”）且 `stationaryThresholdPx == 0`（“火烟跌倒规则的静止阈值必须为 0”）；`eventType in STATE_TYPES` 时必须 `confirmFrames == 0`（“跟踪类事件的连续确认帧数必须为 0”）；`illegal_park`/`fire_lane` 要求 `stationaryThresholdPx > 0`（“违停/通道占用规则的静止阈值必须大于 0”）；`intrusion` 允许 0（与 `schema.sql` 种子及 docs/05 §4 一致）。
  8. `regionId` 非空时必须存在且 `region.camera_id == cameraId`（“检测范围不属于该摄像头”或“检测范围不存在”）。
  9. 生效时段：`activeStart`/`activeEnd` 同时为 null 或同时非 null（“生效开始与结束时间必须同时填写”）；都非 null 时 `activeStart < activeEnd`（“生效开始时间需早于结束时间”）；入参接受 `HH:MM` 或 `HH:MM:SS`，响应统一 `strftime("%H:%M")` 或 `None`。
  10. `levelRules`：省略为 `{"default": DEFAULT_LEVEL[eventType]}`；提供时必须为 dict 且只含 `default` 键、值 ∈ {high, mid, low}（否则“默认分级不合法”）。
  11. `enabled` 取 0/1（默认 1）。
- 序列化项：`id/cameraId/cameraName/regionId/regionName/eventType/eventLabel/modelType/classNames/confThreshold(float)/confirmFrames/minDurationSec/maxGapFrames/stationaryThresholdPx/cooldownSec/activeStart/activeEnd/levelRules/enabled/updatedAt`；`regionName` 为 `null` 当 `regionId` 为 null；列表按 `id` 升序；过滤 `cameraId`/`eventType` 为等值条件。
- `PUT /rules/{id}` 全量替换（同 POST 校验），不存在 40401；`DELETE /rules/{id}` 不存在 40401，直接 `db.delete(rule)`，`event.rule_id` 由外键置空。
- `GET /models`：全部按 `id` 升序，字段 `id/name/modelType/version/weightsPath/classes/imgsz/map50/map50_95/isActive/trainedAt/createdAt`（`map50`/`map50_95` 转 float 或 null；时间用 `to_local_iso`）。`GET /models/active`：分别取 `general`、`special` 中 `is_active=1` 且 `id` 最大者，返回 `{"general": item|null, "special": item|null}`。

### D5 删除行为、日志与事务

- 事务模式：每个写接口在 service 内完成校验、状态修改、`SystemLog` 插入后一次 `db.commit()`；异常由统一处理器回滚（FastAPI 依赖 `get_db` 在异常时关闭/回滚）。写日志仅放在成功路径（校验失败在写日志前抛出）。
- 日志字段：`user_id=current_user.id`、`module="camera"`、`success=1`、`ip`、`detail` JSON 为简对象：
  - `area.create`/`area.update`/`area.delete`：`{"code","name"}`，`target_type="area"`，`target_id=str(area.id)`；
  - `camera.create`/`camera.update`：`{"code","name"}`，`camera.toggle`：`{"code","enabled"}`，`target_type="camera"`；
  - `region.create`/`region.update`/`region.delete`：`{"cameraId","name"}`，`target_type="detection_region"`；
  - `rule.create`/`rule.update`/`rule.delete`：`{"cameraId","eventType"}`，`target_type="detection_rule"`。
- `app/services/logs.py` 的 `ACTION_LABELS` 追加：`area.create` 新增区域、`area.update` 修改区域、`area.delete` 删除区域、`camera.create` 新增摄像头、`camera.update` 修改摄像头、`camera.toggle` 启停分析、`region.create` 新增检测范围、`region.update` 修改检测范围、`region.delete` 删除检测范围、`rule.create` 新增规则、`rule.update` 修改规则、`rule.delete` 删除规则。
- 删除区域：区域下有摄像头（不论启用与否）→ 40901；无摄像头则删除（staff/user 的 `area_id` 由外键置空）。删除检测区域：`detection_rule.region_id`、`event.region_id` 由外键 SET NULL。删除规则：`event.rule_id` 由外键 SET NULL，历史事件保留。无摄像头删除端点。

### D6 演示缩略图脚本 `seed_demo_cameras.py`

- 结构同 `seed_demo_events.py`：`sys.path.insert(0, parents[1])`、`SessionLocal`、`select(Camera)`；`THUMB_DIR = Path(__file__).resolve().parents[2] / "static" / "thumbs"`（`server/scripts` 的上两级是项目根，`static/thumbs`）；`mkdir(parents=True, exist_ok=True)`。
- SVG：320×180 占位图（深蓝底 `#0f2744`、边框、摄像头编号大字、名称小字、“演示占位缩略图 · 非真实监控画面”），HTML 转义（`xml.sax.saxutils.escape`）。
- 幂等：遍历摄像头，若 `camera.thumb_path` 非空则记跳过；否则写文件 `thumbs/{code}.svg`（已存在也重写无害）并 `camera.thumb_path = f"thumbs/{code}.svg"`，提交；打印新增/跳过数量。不改 `thumb_path` 以外的任何摄像头字段；重复运行第二次全部跳过。
- API 返回 `thumbUrl = "/static/" + thumb_path`，前端直接用作 `<img src>`（Vite 已代理 `/static`）。

### D7 前端结构与页面

- `web/src/api/config.js` 导出：`listAreas/createArea/updateArea/deleteArea`、`listCameras/createCamera/updateCamera/toggleCameraStatus(id, enabled)`（`PATCH /cameras/{id}/status` body `{enabled}`）、`listCameraRegions/createRegion/updateRegion/deleteRegion`、`listRules/createRule/updateRule/deleteRule`、`listModels/getActiveModels`。
- `web/src/utils/dict.js` 追加：`REGION_TYPE_LABELS = {forbidden:'禁入区', parking:'禁停区', fire_lane:'消防通道', monitor:'监控区'}`、`REGION_TYPE_OPTIONS`、`MODEL_TYPE_LABELS = {general:'通用', special:'专项'}`，并扩充 `LOG_ACTION_LABELS`（与后端一致的 12 个动作中文名）；`EVENT_TYPE_LABELS` 与 `EVENT_LEVEL_LABELS` 复用现有导出（如名称不同以现有为准）。
- `AreasView.vue`：页头 `.page-head`（标题 + “新增区域”按钮，仅 `auth.hasPermission('camera:manage')` 显示）；`el-table` 列：编码、名称、描述、启用（标签）、岗位账号（空显示“—”，标红）、人员数、摄像头数、派发状态（`assignable` 为 true 显示绿色“可派发”标签，否则红色“不可派发”标签且该行加 `row-danger` 类）；操作列（仅 `camera:manage`）：“编辑”“删除”。弹窗 `el-dialog` + `el-form`（`code`、`name`、`description`、`enabled` 开关）；保存前 `validate()`，失败不发请求；提交失败在弹窗内 `el-alert` 显示 `ApiError.message`；成功 `ElMessage.success` + 关闭 + 重载；删除 `ElMessageBox.confirm`，确认后调用接口，失败 `ElMessage.error(message)`；列表加载失败显示 `el-alert` + 重试按钮；空数组显示“暂无区域”。
- `CamerasView.vue`：页头 + “新增摄像头”（仅 `camera:manage`）；`el-table` 列：缩略图（`thumbUrl` 存在用 `<el-image>`，否则 `.thumb-placeholder` 灰块并写“暂无缩略图”）、编号、名称、所属区域（`areaName || '未归属区域'`，后者红色文字）、场景、素材路径（`sourcePath` 与 `detectPath` 两行小字或 tooltip）、在线状态（`status===1` 绿色“在线”否则灰“离线” + `lastHeartbeat` 格式化或“—”）、分析开关（`el-switch`，`:disabled="!canManage || togglingId===row.id"`，`@change` 调 `toggleCameraStatus(row.id, val)`，失败用 `ElMessage.error` 并将 `row.enabled` 回滚为原值）、操作（“检测范围”所有有 `camera:view` 者可见；“编辑”仅 `camera:manage`）。新增/编辑弹窗 `el-form`：编号、名称、所属区域下拉（`listAreas()` 生成选项，含 `{value:null,label:'未归属区域'}`；区域列表加载失败时仍保留未归属选项并提示错误）、场景、素材来源下拉（1 本地视频 / 2 RTSP）、原始素材路径、检测版素材路径、原始帧率（`el-input-number` 1–120）；保存后若响应 `dispatchWarning` 非空 `ElMessage.warning(dispatchWarning)` 否则 `ElMessage.success`，关闭并重载；提交失败弹窗内 `el-alert` 显示后端 message（如编号重复 40902）；取消不发请求。空态“暂无摄像头”。
- `RegionDialog.vue`：`props: { modelValue: Boolean, camera: Object|null, canManage: Boolean }`，`emit('update:modelValue')`；打开时 `listCameraRegions(camera.id)` 加载，表格列：名称、类型（`REGION_TYPE_LABELS`）、顶点数（`points.length`）、缓冲像素、启用（标签）、操作（`canManage` 时“编辑”“删除”）。表单与画布放在弹窗内下半部分（标题“新增检测范围/编辑检测范围”或“新增检测范围”按钮展开）；字段：名称、类型下拉（4 项）、缓冲像素（`el-input-number` 0–200 默认 8）、启用开关、多边形画布。
- 画布交互（D8）：`.polygon-canvas` 宽 100%、`aspect-ratio: 16 / 9`、背景浅色网格；内部绝对定位 `<svg viewBox="0 0 100 100" preserveAspectRatio="none">` 画闭合多边形（`<polygon points="x*100,y*100 ...">`，填充 `rgba(31,94,255,.15)`，描边 `#1f5eff`）与每个顶点 `<circle>`；`@click` 计算 `x=(clientX-rect.left)/rect.width`、`y=(clientY-rect.top)/rect.height`，clamp 0–1，`Number(x.toFixed(4))`；仅 `canManage && editingFormVisible` 时响应点击；按钮“撤销上一点”（pop）、“清空”（`points=[]`）；顶点提示“已选 n 个顶点（至少 3 个，点选顺序即多边形顶点顺序）”；保存按钮 `:disabled="points.length < 3 || !name.trim()"`，提交时 `points` 为当前数组；编辑已有区域时把 `points` 深拷贝入编辑器；`PUT` 不带 `cameraId`。保存成功 `ElMessage.success`、刷新列表、重置编辑区；失败 `el-alert` 显示 message；删除用确认框调 `deleteRegion`，失败提示。只读（`!canManage`）隐藏新增/编辑/删除且画布点击无效并显示提示文字“仅可查看”。
- `RulesView.vue`：页头 + “新增规则”（仅 `rule:manage`，admin 才有 `rule:view` 也即 admin 有）；筛选表单：摄像头下拉（全部 + `listCameras()` 名称）、事件类型下拉（全部 + 6 类 `EVENT_TYPE_LABELS`）、“查询”“重置”（重置清空筛选并重查）；表格列：摄像头（`cameraName`）、检测区域（`regionName || '全画面'`）、事件类型（`eventLabel`）、模型类型（`MODEL_TYPE_LABELS[modelType]`）、命中类别（`el-tag` 列表）、置信度（保留 3 位小数）、确认帧、最短持续（秒）、容忍中断、静止阈值、冷却（秒）、生效时段（两空显示“全天”，否则 `activeStart-activeEnd`）、启用（标签）、更新时间（`formatDateTime`）、操作（仅 `rule:manage`：“编辑”“删除”）。加载 `listModels()` 获取模型类别（失败 `ElMessage.error` 且表单类别选项为空）；区域列表不单独加载，弹窗内按所选摄像头调用 `listCameraRegions(cameraId)`（切摄像头时清空 `regionId` 并重新加载；加载失败仍可选“全画面”）。
- 规则弹窗表单与联动：字段：摄像头（必选）、检测区域（`全画面(null)` + 该摄像头检测区域）、事件类型（6 项，必选）、模型类型（只读展示由事件类型推导：`fire/smoke/fall` 专项、其余通用）、命中类别（`el-checkbox-group`，选项 = `models` 中 `modelType` 匹配且 `isActive` 的 `classes` 过滤掉 `cloud`）、置信度（`el-input-number` 0–1 step 0.01 precision 3）、连续确认帧（0–100）、最短持续秒数（0–3600）、容忍中断帧数（0–100）、静止阈值（0–200）、冷却时间（0–86400）、生效时段（两个 `el-time-picker`，`format="HH:mm" value-format="HH:mm"` 可清空）、默认分级（`el-select` high/mid/low）、启用开关。`onEventTypeChange`：推导 `modelType`；仅在 `paramsTouched === false` 时按元数据表填默认参数（`confThreshold/confirmFrames/minDurationSec/maxGapFrames/stationaryThresholdPx/cooldownSec/levelRules/classNames` 取该类型首个推荐类别）；用户修改任一数值或类别后 `paramsTouched = true`；编辑载入时初始化后 `paramsTouched = true`，避免切换类型覆盖已有配置。互斥字段：`eventType in ['fire','smoke','fall']` 时静止阈值输入禁用并强制 0；`eventType in ['intrusion','illegal_park','fire_lane']` 时连续确认帧禁用并强制 0。前端校验（`el-form` rules + 自定义）：命中类别至少 1；置信度 0–1；数值非负且范围；`illegal_park`/`fire_lane` 静止阈值 >0；生效时段两者成对且 `start < end`（空允许）；不通过不发请求。提交成功关闭弹窗、`ElMessage.success`、重载列表；失败弹窗内 `el-alert` 展示 `ApiError.message`。删除 `ElMessageBox.confirm` 后调接口，失败 `ElMessage.error(message)`。空列表显示“暂无规则”，加载失败显示错误提示。
- 路由：`router/index.js` 增加 `import AreasView/CamerasView/RulesView` 并在 `VIEW_BY_NAME` 注册 `areas`、`cameras`、`rules`；`MENU_ROUTES` 不动（计数与权限不变）。`/rules` 权限点 `rule:view` 已由菜单生成，守卫沿用现有逻辑。

### D8 画布坐标与只读规则

- 坐标归一化以画布渲染矩形为参考，与 docs/04 §4 示例口径一致（`[[0.38,0.30],...]`，取值 0–1）；后端只存不校验多边形凹凸/自交（留给算法侧），前端只保证顶点数与坐标范围。
- 画布背景不依赖真实图片（素材目录暂无真实视频帧）；后续接入真实缩略图时可把画布背景换为 `thumbUrl`，坐标体系不变。
- 只读判定统一用 `auth.hasPermission('camera:manage')` / `auth.hasPermission('rule:manage')`；`guard` 的 `camera:view` 只用于列表/弹窗查看。

### D9 验证方式

- 后端：起服务后按 spec 逐条 curl（区域列表/新增/修改/重复 40902/删除 40901/删除成功；摄像头列表/新增 `dispatchWarning`/重复/区域不存在/修改/启停不改 `status`；检测区域列表/新增/非法类型点数/修改/删除解绑；规则列表/过滤/新增/两套机制与类别类别校验/区域不属/时段/默认值/修改/删除事件保留；模型与 active；guard/viewer/无 token 权限；日志 `GET /logs?module=camera` 中文标签与失败不写日志）。验证用临时区域、临时摄像头（CAM-99 等）、临时检测区域与规则，结束后 SQL 清理：删除临时规则/进度/事件/检测区域/摄像头/区域、恢复 `camera.thumb_path` 与 `sensor` 字段（用事务或按 id 精确删除），并重跑三份 seed 保持 6 条待复核 + 9007 + 4 任务 + 12 日志基线；`seed_demo_cameras.py` 验证两次运行（首次新增 6、二次跳过 6）并检查 `/static/thumbs/CAM-01.svg` 200。
- 前端：`npm run build`；无头 Edge 脚本（Temp/cg-pw 下 `check_config.cjs`，复用既有 `playwright-core`）覆盖本切片 Web spec：区域页（admin 列表/标红/新增/编辑/重复/删除确认取消、post-lab 只读）、摄像头页（列表/未归属标红/缩略图/开关成功与 500 回滚/只读/新增 `dispatchWarning`/编辑/取消）、检测范围弹窗（列表/画布 4 点保存/2 点禁用修改撤销清空/编辑/删除/只读）、规则页（列表字段/筛选重置/guard 拦回/空态/新增切换联动/前端校验不发请求/后端错误 message/删除取消）。测试数据用临时对象，结束后清理并重跑 seed。回归：`check_password.cjs`（侧栏 11/7/4 与登录改密）与 `check_statistics.cjs`（统计页不受影响）。
- 文档：apply 收尾回填 `docs/04` §4（各端点请求/响应示例、`dispatchWarning`、`PATCH status` 体、40901/40902 约定、规则校验说明）；`docs/03`、`schema.sql`、`docs/05` 不改。

## Risks / Trade-offs

- 删除区域仅拦“有摄像头”，允许删除仍有人员/岗位账号的区域（`area_id` 会被外键置空）；这是 docs/04 的明文口径，管理员需先清摄像头。若 review 认为应同时拦截岗位账号，再加 40901 分支（仅两行代码）。
- 规则 `intrusion` 的静止阈值允许 0 与 UC-14 的“静止阈值大于 0”表述不一致，本切片按 docs/05 §4 与现有种子；答辩口径需说明入侵按停留时长判定。
- 检测范围画布是“点选多边形”的简化编辑，不支持拖拽顶点或真实监控画面底图；演示足够，后续接真实缩略图时复用坐标。
- `classNames` 只校验“属于模型类别集合”，不限定必须包含事件对应的推荐类别（如 intrusion 可选 car）；与“命中哪些类别才算数”的字段语义一致，仍由管理员配。
- 规则/摄像头修改无并发版本号，两个管理员同时改同一规则会后写覆盖；课程演示可接受，不在本切片引入乐观锁。
- 无真实摄像头心跳，`status` 保持 0；缩略图为占位 SVG。

## Migration Plan

- 不改数据库结构、不加迁移；现有 `schema.sql` 与数据可直接使用。
- 部署顺序：更新后端代码并重启 8000 → 运行 `seed_demo_cameras.py`（幂等，仅回填空 `thumb_path`）→ 前端构建/热更新。回滚：还原代码文件并删除 `static/thumbs/CAM-0*.svg` 与 `camera.thumb_path` 回填即可，无数据破坏。
- `docs/04` §4 在 apply 收尾回填；`docs/07-进度.md` 更新。

## Open Questions

- 无阻塞问题。待 review 确认 proposal 中 7 条假设（`PATCH status` 语义、区域删除仅拦摄像头、检测范围画布交互、规则校验细则、日志动作命名等）；如无异议按 tasks 实施。

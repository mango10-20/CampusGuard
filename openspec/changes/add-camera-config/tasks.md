# Tasks

## 1. 后端接口

- [x] 1.1 新增 `app/schemas/config.py`、`app/services/areas.py`、`app/routers/areas.py`，在 `app/main.py` 注册 `/areas` 路由（`camera:view` / `camera:manage`）：
  - `GET /api/v1/areas` 按 id 升序返回区域数组，含 `postAccountId`、`postAccountName`、`staffCount`、`cameraCount`、`assignable`；
  - `POST /api/v1/areas`、`PUT /api/v1/areas/{id}`（`code`/`name`/`description`/`enabled`，`code` 唯一 40902，不存在 40401）；
  - `DELETE /api/v1/areas/{id}`（下有摄像头 40901，成功删除并写日志）。
  - 验证：`cd server && D:/software/Anaconda3/envs/cg-api/python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000` 后 curl（admin token）：`GET /areas` → 6 项、实验楼 `postAccountName=实验楼保安亭`、`staffCount=2`、`cameraCount=1`、`assignable=true`；`POST /areas` 新建 `AREA-TMP` → 200，重复 → 409 40902，空 code → 400 40001；`PUT /areas/{id}` 改名成功；`DELETE /areas/2` → 409 40901；`DELETE /areas/{tmp}` → 200 后再删 → 404 40401；`post-lab` POST → 403 40301；无 token → 401 40101。
- [x] 1.2 新增 `app/services/cameras.py`、`app/routers/cameras.py`，注册 `/cameras`、`/cameras/{id}/regions`、`/regions`：
  - `GET /api/v1/cameras` 含 `areaId/areaName/areaAssignable/status/lastHeartbeat/thumbPath/thumbUrl/enabled` 等字段；`POST/PUT /api/v1/cameras` 校验编号唯一 40902、区域存在 40001、frame/source 范围，响应带 `dispatchWarning`；
  - `PATCH /api/v1/cameras/{id}/status` 请求体 `{enabled}` 仅改 `camera.enabled`，不改 `status`/`last_heartbeat`；
  - `GET /api/v1/cameras/{id}/regions`、`POST/PUT/DELETE /api/v1/regions`（类型枚举、points ≥3 且 0–1、bufferPx 0–200、40401，删除后规则/事件 `region_id` 置空）。
  - 验证：`GET /cameras` 6 项 `CAM-02` 区域正确；`POST /cameras` 新 `CAM-99` 指向无岗位账号区域 → 200 且 `dispatchWarning=该摄像头事件将无法自动派发`，重复 `CAM-01` → 409 40902，`areaId=999999` → 400 40001；`PUT /cameras/{id}` 改 areaId=null → `dispatchWarning` 非空；`PATCH /cameras/{CAM-01}/status {"enabled":0}` → 200，SQL 查 `enabled=0` 且 `status`/`last_heartbeat` 不变；`{"enabled":2}` → 400 40001；`GET /cameras/{CAM-02}/regions` 返回 1 条；POST 临时 region（4 点）→ 200，2 点/坐标 1.2/类型 corridor → 400 40001；PUT 修改 → 200；DELETE 临时 region 被临时 rule 引用后查规则 `region_id` 为空、事件保留；
  - 权限：`post-lab` POST/DELETE → 403 40301；`viewer_tmp`（临时创建）GET `/cameras/{id}/regions` → 403；无 token → 401 40101。
- [x] 1.3 新增 `app/services/rules.py`、`app/routers/rules.py`，注册 `/rules`、`/models`、`/models/active`；`app/services/logs.py` 的 `ACTION_LABELS` 追加 12 个 `camera` 模块动作中文名：
  - `GET /api/v1/rules`（`rule:view`，`cameraId`/`eventType` 过滤，数组 13 条基线）；`POST/PUT /api/v1/rules`（`rule:manage`）按 design D4 校验；`DELETE /api/v1/rules/{id}`（事件 `rule_id` 置空）；
  - `GET /api/v1/models`、`GET /api/v1/models/active`（`rule:view`，返回 `{general,special}`）；
  - 各写操作写 `system_log`（`module='camera'`，动作 `area.*`/`camera.*`/`region.*`/`rule.*`），失败不写成功日志。
  - 验证：`GET /rules` 13 条；`?cameraId=<CAM-02>&eventType=smoke` 1 条；`?eventType=fire_lane` 1 条且 `regionName` 正确；`?cameraId=1&eventType=fire_lane` → `[]`；POST 合法 `fall` 规则（CAM-01）→ 200 默认 `modelType=special`、`levelRules={"default":"mid"}`、`eventLabel=跌倒`；非法分支逐条 400 40001（fire confirmFrames=0、fire stationary=5、illegal_park confirmFrames=3、illegal_park stationary=0、conf=1.2、cooldown=-1、eventType=bad、modelType 不匹配、smoke classNames=["person"]、[]、["cloud"]、regionId 跨摄像头、activeStart 单独填、start>end、levelRules.default=urgent）并核对规则数不变；`intrusion` + `classNames=["person"]` → 200；PUT 修改成功 / 999999 → 404 40401；DELETE 被临时事件引用规则 → 200 且事件 `ruleId` null；`post-lab` GET/POST → 403、无 token → 401；`GET /models` 2 条、`/models/active` general/special 各一；SQL 查 `system_log` 对应动作与失败无残留；`GET /logs?module=camera&size=100` 显示「新增区域」「启停分析」「新增规则」等中文动作名。

## 2. 演示缩略图与文档回填

- [x] 2.1 新增 `server/scripts/seed_demo_cameras.py`：为 6 个摄像头生成 `static/thumbs/{code}.svg` 占位图并仅在 `thumb_path` 为空时回填 `thumbs/{code}.svg`，幂等。
  - 验证：首次运行输出新增 6、跳过 0，第二次运行新增 0、跳过 6；SQL 查 6 个摄像头 `thumb_path='thumbs/CAM-0x.svg'`；`curl -o /dev/null -w "%{http_code}" http://127.0.0.1:8000/static/thumbs/CAM-01.svg` → 200；`GET /api/v1/cameras` 对应项 `thumbUrl` 非空。
- [x] 2.2 在 `docs/04-接口契约.md` §4 回填：各端点请求/响应示例、`dispatchWarning` 语义、`PATCH /cameras/{id}/status` 请求体 `{enabled}` 与“不改在线状态”、40901/40902 约定、规则参数校验与两套确认机制、`/models/active` 结构；`docs/03`、`schema.sql`、`docs/05` 不改。

## 3. 前端页面

- [x] 3.1 新增 `web/src/api/config.js`（areas/cameras/regions/rules/models 请求函数）；`web/src/utils/dict.js` 追加 `REGION_TYPE_LABELS`/`REGION_TYPE_OPTIONS`、`MODEL_TYPE_LABELS`、日志动作中文名（与后端 12 个动作一致），复用现有 `EVENT_TYPE_LABELS`/`EVENT_LEVEL_LABELS`。
  - 验证：`node -e`/构建时模块可解析；`dict.js` 导出被页面引用无重复命名。
- [x] 3.2 新增 `web/src/views/AreasView.vue`（责任区域管理：列表、岗位账号/人数/摄像头数、`assignable=false` 标红“不可派发”、新增/编辑弹窗、删除确认、`camera:manage` 才显示操作、弹窗内 `el-alert` 展示 40902/40901 等错误、空态/失败提示）；`web/src/router/index.js` 的 `VIEW_BY_NAME` 增加 `areas`。
- [x] 3.3 新增 `web/src/views/CamerasView.vue`（摄像头管理：缩略图/占位、未归属区域标红、在线状态与心跳、分析开关调 `PATCH /cameras/{id}/status` 成功更新/失败回滚、新增/编辑弹窗含区域下拉含“未归属区域”、保存 `dispatchWarning` 用 warning 提示、40902 展示 message、`camera:manage` 才显示操作、检测范围入口）；router 增加 `cameras`。
- [x] 3.4 新增 `web/src/components/RegionDialog.vue`（检测范围弹窗：列表、新增/编辑表单、16:9 画布点击加顶点/撤销/清空/多边形预览、顶点 <3 禁用保存并提示、编辑回填 points、删除确认、只读模式）；在 `CamerasView.vue` 中挂载。
- [x] 3.5 新增 `web/src/views/RulesView.vue`（检测规则配置：摄像头/事件类型筛选与重置、表格各列含全画面/全天文案、新增/编辑弹窗联动（模型类型只读、类别选项来自 `/models` 且排除 cloud、切换类型填默认参数、两套机制互斥字段禁用/置零）、前端校验不发请求、后端 message 展示、删除确认、无 `rule:manage` 隐藏操作、空态/失败提示）；router 增加 `rules`；`MENU_ROUTES` 与侧栏计数不变。
  - 验证（3.2–3.5）：`cd web && npm run build` 退出码 0（无模板语法错误）；页面上逐项人工检查无控制台报错。
- [x] 3.6 `web/src/router/index.js` 最终核对：`areas`/`cameras`/`rules` 指向真实视图，`/rules` 仍由 `rule:view` 守卫，`MENU_ROUTES` 未改。
  - 验证：`npm run build` 成功；在无头脚本中核对 admin 侧栏 11 项、post-lab 7 项且无“检测规则配置”、viewer_tmp 4 项。

## 4. 页面验收与回归

- [x] 4.1 编写并运行无头 Edge 脚本（Temp/cg-pw 下 `check_config.cjs`，复用 `playwright-core` + 本机 Edge），按 `specs/web-camera-config` 逐条验证：
  - 区域页：admin 列表 6 行无占位、实验楼可派发、打开“新增区域”→ 必填校验 0 请求 → 保存新区域刷新 → 编辑改名 → 取消 0 请求 → 删除确认取消/确认 → 40902/40901 message 展示（可用真实重复与临时区域）；post-lab 只读无按钮；mock 空数组显示“暂无区域”、mock 500 显示错误；
  - 摄像头页：列表 6 行、缩略图 img src 为 `/static/thumbs/...`、未归属标红（用临时 areaId=null 摄像头）、分析开关请求体 `{"enabled":0}` 与恢复、500 时回滚、post-lab 只读、新增 `CAM-TMP` 指向无岗位账号区域出现 warning、重复 `CAM-01` 显示 message、编辑区域置空、取消 0 请求；
  - 检测范围弹窗：打开 CAM-02 显示「实验室核心操作区」；新增点 4 下画布（断言 polygon 顶点数与请求 `points` 坐标 0–1 四位小数）保存成功；只点 2 点保存禁用/提示且 0 请求；撤销/清空状态；编辑改 bufferPx 10 保存 PUT；删除确认取消/确认；post-lab 只读；
  - 规则页：admin 列表 13 行含字段、筛选请求参数与行数、重置、post-lab 访问 `/rules` 被拦回 `/dashboard` 且侧栏无菜单、mock 空数组/500；新增弹窗选择“明火”与“违停”断言模型类型/类别选项不含 cloud/默认参数/字段禁用状态；前端校验四类 0 请求；提交合法规则成功刷新并删除确认；mock 40001 显示 message；取消 0 请求。
  - 期望：全部 PASS（贴 TOTAL 计数）。
- [x] 4.2 回归：重置数据为基线（删除临时账号 viewer_tmp 与临时配置对象后重跑三份 seed）后运行 `check_password.cjs`（登录、退出、改密、侧栏 11/7/4）与 `check_statistics.cjs`（统计/概览/日志页），均 100% PASS；重启后端/前端服务可用（8000 `/docs` 200、5173 200）。

## 5. 收尾

- [x] 5.1 清理临时测试账号（`viewer_tmp` 等）与临时区域/摄像头/检测区域/规则/事件，恢复 `camera.area_id`/`enabled`/`thumb_path`、`area.enabled`、`detection_region` 初始状态；核对 `git status` 交付文件清单（新增/修改文件列表）；`openspec validate add-camera-config --strict` 通过；更新 `docs/07-进度.md`（摄像头与规则配置行=完成待归档、当前阶段、下一步、最近变更）并追加项目日志。
- [ ] 5.2 用户 review 后归档：`/openspec-archive-change add-camera-config`，同步 delta 生成 `openspec/specs/camera-config/spec.md` 与 `openspec/specs/web-camera-config/spec.md`，`openspec validate --specs` 通过，变更移入 `archive/YYYY-MM-DD-add-camera-config/`，更新 `docs/07-进度.md`。

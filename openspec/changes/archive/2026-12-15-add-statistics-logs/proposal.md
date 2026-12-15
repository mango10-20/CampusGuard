# Proposal

## Why

认证、事件复核、区域派发与任务闭环都已归档，主链路已经能从「疑似事件 → 复核 → 接单 → 反馈 → 复查归档」走通；但结果目前看不见、也查不了：`/statistics`、`/logs` 仍是占位页，`/dashboard` 的“安全态势概览”还写着“总览指标卡、事件趋势与类型分布将在统计切片接入”。docs/06 把统计与收尾列为最后一块必需功能（UC-05：四个指标卡、趋势、类型分布、区域分布、xlsx 导出、日志页按模块与时间筛选看到复核/派发/归档完整记录），先做这一块能让答辩演示形成完整闭环，也把概览页的占位补齐。

## What Changes

**后端 `server/`**

- 统计接口（docs/04 §7、docs/05 §6，均不改表结构）：
  - `GET /api/v1/statistics/overview`（`stat:view`）：总览四项指标——事件总数、复核有效率、闭环率、平均处置时长（分钟）；同时返回 `reviewedEvents`/`validEvents`/`archivedEvents`/`doneTaskCount` 支撑前端口径说明。口径：全部按事件 `start_time` 落入可选 `startDate`/`endDate` 本地日期区间统计（含首尾日，未传即全部）；复核有效率 = 初始复核有效的 `event_review` 事件数 ÷ 有初始复核记录的事件数；闭环率 = `status='archived'` 事件数 ÷ 复核有效事件数；平均处置时长 = `status='done'` 任务 `finished_at - created_at` 的分钟均值；比率为 0–1 小数保留 4 位、分母为 0 返回 `null`，无已完成任务时均值返回 `null`。
  - `GET /api/v1/statistics/trend`（`stat:view`）：按日趋势，可选 `startDate`/`endDate`（未传默认最近 7 天含今天，`startDate` 晚于 `endDate` 或区间超 366 天返回 40001）；返回 `{startDate,endDate,items:[{date,total,valid,archived}]}`，缺失日期补 0，按日期升序。
  - `GET /api/v1/statistics/by-type`（`stat:view`）：按事件类型分布，返回 `{totalEvents,items:[{eventType,eventLabel,count,ratio}]}`，只含 `count>0` 的类型，按数量倒序、类型码升序。
  - `GET /api/v1/statistics/by-area`（`stat:view`）：按区域分布（事件→摄像头 `area_id`→责任区域名），返回 `{totalEvents,items:[{areaId,areaName,count,ratio}]}`，摄像头未归属区域或区域缺失归入 `areaId=null`、`areaName="未归属区域"`，按数量倒序、`areaId` 升序且未归属最后。
  - `GET /api/v1/statistics/export`（`stat:export`）：导出 xlsx 文件流（`format=xlsx`，默认 xlsx；`format=pdf` 返回 40001 提示暂不支持；文件名 `statistics_<YYYYMMDD>_<YYYYMMDD>.xlsx`，未传日期时为 `statistics_all.xlsx`）；工作簿含四张工作表：总览、按日趋势（未传日期按默认最近 7 天）、按类型分布、按区域分布。
- 操作日志接口 `GET /api/v1/logs`（`log:view`）：按 `module`/`userId`/`start`/`end` 过滤 + 分页（`page` 从 1 起，`size` 默认 20、上限 100），按 `created_at` 倒序；返回 `{items,total,page,size}`，项含 `id`、`userId`、`userName`、`module`、`moduleLabel`、`action`、`actionLabel`、`targetType`、`targetId`、`detail`、`ip`、`success`、`createdAt`（`moduleLabel`/`actionLabel` 给中文名，未知动作回退原码）。
- 新增模块：`app/schemas/statistics.py`（如需要）、`app/services/statistics.py`、`app/routers/statistics.py`、`app/services/logs.py`、`app/routers/logs.py`，在 `app/main.py` 注册。新增依赖 `openpyxl` 生成 xlsx，安装后刷新 `server/requirements.txt`。
- 演示日志脚本 `server/scripts/seed_demo_logs.py`（在 `seed_demo_events.py`、`seed_demo_tasks.py` 之后运行）：幂等为演示事件/任务补写 `event.review`（复核有效/待派发）、`task.accept`、`task.progress`、`task.feedback`、`task.recheck` 等日志，使日志页首次打开就能看到复核 → 派发 → 接单 → 反馈 → 复查归档的完整记录；按 `(module, action, target_id)` 判重，不重复插入。

**前端 `web/`**

- 新增 ECharts 5 依赖（docs/01 基线，按需引入折线/饼图/柱状图以控制打包体积），`package.json` 与 `package-lock.json` 更新。
- 请求层 `api/request.js` 支持导出下载：`rawResponse: true` 时直接返回完整 axios 响应（不解包 `data`），并对 `responseType=blob` 的错误响应解析 JSON 文本以显示后端 `message`。
- 新增 `api/statistics.js`（overview/trend/byType/byArea/export）与 `api/logs.js`（listLogs）；`utils/dict.js` 补日志模块中文名与动作中文名字典；新增 `utils/charts.js`（趋势折线、类型饼图、区域柱状图的 ECharts 初始化，供统计页与概览页复用）与 `components/MetricCards.vue`（四张指标卡组件）。
- `/statistics` 由占位视图替换为真实统计报表页：默认日期范围最近 7 天（含今天），`el-date-picker` 修改后点“查询”重新拉取四个接口；四张指标卡（空值显示 `-`，比率显示 1 位小数百分比，均值显示 1 位小数 + 分钟）；事件趋势折线（事件总数、已归档两条线）、事件类型分布饼图、区域分布柱状图，各有空态文案；加载失败提示“统计数据加载失败，请稍后重试”；具备 `stat:export` 的账号显示“导出报表”按钮，点击后带当前日期范围下载 xlsx（浏览器下载，失败提示后端 `message`）。
- `/logs` 由占位视图替换为真实系统日志页：筛选项为模块（全部 + 中文模块名）、操作人（`GET /users?size=100` 填充，加载失败不阻塞列表）、时间范围（datetimerange），查询重置页码、重置清空筛选；分页表格展示时间、操作人、模块、动作（中文名 + 动作码）、对象（`targetType#targetId`）、IP、结果（成功/失败）、展开行（格式化 JSON 详情）；空态“暂无日志”、失败提示“日志列表加载失败，请稍后重试”、分页默认 20。
- `DashboardView.vue` 接入“安全态势概览”：替换原占位说明，展示四张指标卡、事件趋势折线、事件类型分布饼图（默认最近 7 天），有加载失败提示与空态，保留欢迎与登录信息卡，提供“查看完整统计”跳转 `/statistics`。
- `router/index.js` 将 `statistics`、`logs` 指向真实视图；`MENU_ROUTES` 与侧栏计数不变（admin 11 项、guard 7 项、viewer 4 项）；`/logs` 仅 admin 可见可访问（`log:view`），`/statistics` 三种角色均有 `stat:view`。

**不在本切片**

- PDF 导出（`format=pdf` 返回 40001，前端不提供 PDF 按钮；docs/06 标注 PDF 可选）。
- 历史事件查询页 `/history`、账号/区域/摄像头/规则管理页、WebSocket 推送、反馈附件上传、检测服务与方案 C 合成序列。
- 日志写入改造（登录/失败登录等新增埋点不在本切片；沿用现有 `system_log` 的 auth/event/task 写入）。

## Capabilities

### New Capabilities

- `statistics-logs`: 统计总览口径、按日趋势、类型与区域分布、xlsx 导出、操作日志查询的后端可验证行为。
- `web-statistics`: 统计报表页、安全态势概览页接入与系统日志页的前端可验证行为。

### Modified Capabilities

（无。`web-shell` 的菜单/守卫、`user-auth`、`event-review`、`task-dispatch` 等行为不变；`/dashboard` 不再显示“将在统计切片接入”占位文案，作为新增行为归入 `web-statistics`；侧栏计数保持不变。）

## Impact

- 代码：`server/app/services/{statistics,logs}.py`、`app/routers/{statistics,logs}.py`（新增）、`app/schemas/statistics.py`（如需）、`app/main.py`（注册新路由）、`scripts/seed_demo_logs.py`（新增）、`requirements.txt`（新增 openpyxl）；`web/src/api/{statistics,logs}.js`（新增）、`web/src/api/request.js`（rawResponse/blob 错误解析）、`web/src/utils/{dict,charts}.js`（charts 新增、dict 追加）、`web/src/components/MetricCards.vue`（新增）、`web/src/views/{StatisticsView,LogsView}.vue`（新增）、`web/src/views/DashboardView.vue`、`web/src/router/index.js`、`web/package.json`/`package-lock.json`（echarts 5）。
- 接口：新增 docs/04 §7 的 5 个统计端点与 `GET /logs`；请求/响应字段与区间口径在 docs/04 无示例，由 design 定义，apply 收尾回填 docs/04 §7 示例与口径说明。
- 数据库：**不改表结构**，`schema.sql`、docs/03、docs/05 无需同步；统计只读 `event`、`event_review`、`disposal_task`、`camera`、`area`；日志读 `system_log` 并关联 `user`。
- 文档：`docs/04 §7` 回填示例与口径（含 PDF 暂不支持说明）；`docs/05 §6` 实现遵循、不改；`docs/06 §3.5` 统计与导出/日志页验收目标达成；`docs/07` 更新进度。
- 用例规约：覆盖 UC-05（统计报表与日志）；`/logs` 对应 docs/06 7.9 可延后页面。
- **待 review 确认的假设**：
  1. 区间口径统一以事件 `start_time` 落入本地日期区间为准（含首尾日）；未传日期时 overview/by-type/by-area 统计全部数据，trend 默认最近 7 天（含今天）。所有带日期的统计端点 `startDate` 晚于 `endDate` 返回 40001，trend（含导出工作簿的按日趋势表）区间超过 366 天返回 40001；比率为 0–1 小数保留 4 位、分母为 0 返回 `null`；平均处置时长保留 1 位小数、无已完成任务返回 `null`。
  2. 本切片只做 xlsx 导出：`format=pdf` 返回 40001（“PDF 导出暂未支持，请使用 xlsx”），前端只提供 xlsx 按钮；xlsx 用 openpyxl 生成四张工作表（总览、按日趋势、按类型分布、按区域分布），不导出事件明细清单。
  3. 日志接口分页默认 20、上限 100，按 `created_at` 倒序；日志页操作人下拉复用只读 `GET /users?size=100`（加载失败只影响该下拉，不影响日志查询）；`moduleLabel`/`actionLabel` 由后端返回，前端保留本地字典兜底。
  4. 概览页 `/dashboard` 接入四张指标卡 + 趋势折线 + 类型饼图（默认最近 7 天）并保留欢迎/登录信息卡；三账号均有 `stat:view`，不新增权限点、菜单项或侧栏计数变化。
  5. 新增 `seed_demo_logs.py` 仅补演示日志（按 `(module, action, target_id)` 判重，可重复运行），不改 `seed_demo_events.py`/`seed_demo_tasks.py`；登录成功/失败等新埋点不在本切片。

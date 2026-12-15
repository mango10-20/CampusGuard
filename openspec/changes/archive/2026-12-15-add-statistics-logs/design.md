# Design

## Context

- 后端已有：`app/core`（Session、统一响应/异常、JWT、`get_current_user`/`require_permissions`）、18 表 ORM、认证/事件/任务/只读账号接口、`/static`；`system_log` 已有 auth（`auth.logout`/`auth.password_change`）、event（`event.review`）、task（`task.assign`/`task.accept`/`task.progress`/`task.feedback`/`task.recheck`）写入；**尚未安装 openpyxl**（导出 xlsx 需新增该依赖）。
- 前端已有：请求拦截器默认把 `{code:0,data}` 解包返回 `data`、`code!==0` 抛 `ApiError`（对 `responseType=blob` 不适用，需扩展）；`MENU_ROUTES` 已含 `/statistics`（`stat:view`）与 `/logs`（`log:view`），但都指向 `PlaceholderView`；`DashboardView.vue` 的概览区块仍是“将在统计切片接入”占位；**未安装 ECharts**；`el-date-picker` 已有使用经验（EventsView）。
- 角色权限（`schema.sql`）：`admin` 全部；`guard` 有 `stat:view` 无 `stat:export`、无 `log:view`；`viewer` 有 `stat:view`、无 `stat:export`、无 `log:view`。三账号均有 `stat:view`，`/statistics` 均可访问，`/logs` 仅 admin。
- 演示数据（apply 验证与最终状态）：`seed_demo_events.py` 生成 `AL-{当日}-9001..9006`（pending）；`seed_demo_tasks.py` 生成 `AL-{当日}-9007`（pending_dispatch）与 `AL-9001..9104`（pending_accept/processing/pending_recheck/archived）及 `TK-9001..9004`；合计 11 条事件、5 条初始有效复核、1 条 archived、1 条 done 任务（时长 60 分钟）。
- 行为契约见 `specs/statistics-logs`、`specs/web-statistics`；指标口径见 docs/05 §6、接口清单见 docs/04 §7。

## Goals / Non-Goals

**Goals**
- 用现有表结构完成后端 5 个统计端点 + `GET /logs`，口径唯一、日期区间语义统一、xlsx 能打开且内容正确。
- 前端把 `/statistics`、`/logs` 换成真实页面并把 `/dashboard` 概览接上，三页有加载/空态/错误处理；导出按权限显示且真正触发下载；日志页能按模块/操作人/时间筛选并展开看完整 JSON。

**Non-Goals**
- PDF 导出（`format=pdf` 拒绝）、事件明细清单导出、历史事件页 `/history`、账号/摄像头/规则管理、WebSocket、登录新埋点、检测服务。

## Decisions

### D1 后端模块划分与总览口径

- 新增 `app/services/statistics.py`、`app/routers/statistics.py`、`app/services/logs.py`、`app/routers/logs.py`，在 `main.py` 注册；不新增 ORM 模型，不改表。路由薄、`require_permissions` 控制权限：统计 4 查询 `stat:view`、导出 `stat:export`、日志 `log:view`。
- 区间解析辅助函数 `resolve_range(start_date: date | None, end_date: date | None, *, require_order=True) -> tuple[datetime|None, datetime|None]`：`start = datetime.combine(startDate, time.min)`，`end_exclusive = datetime.combine(endDate + 1 day, time.min)`（用 `start_time >= start`、`start_time < end_exclusive` 实现含首尾日）；都未传返回 `(None, None)`；若起止都传且 `startDate > endDate` → `AppError(40001, "参数校验失败：startDate 不能晚于 endDate", 400)`。FastAPI 用 `date | None = Query(None, alias="startDate")`，非法格式由 pydantic → 40001。
- 总览 `overview(db, start_date, end_date)`，全部按事件 `start_time` 落入区间统计（同一范围子查询 `scoped_events` = `select(Event.id, Event.status, ...).where(start_time...)`）：
  - `totalEvents` = 区间事件数；
  - `reviewedEvents` = 区间事件中 `EXISTS (event_review WHERE event_id=event.id AND review_type='initial')` 的数量；
  - `validEvents` = 同上且 `result='valid'`；
  - `archivedEvents` = 区间事件中 `status='archived'` 的数量；
  - `doneTaskCount` = 区间事件关联的 `disposal_task` 中 `status='done'` 的数量（`join event` 按事件 `start_time` 过滤）；
  - `reviewValidRate = round(validEvents / reviewedEvents, 4)`（分母 0 → `None`）；`closedRate = round(archivedEvents / validEvents, 4)`（分母 0 → `None`）；`avgDisposalMinutes = round(avg(timestampdiff(MICROSECOND, created_at, finished_at)/60_000_000), 1)`（用 SQLAlchemy `func.timestampdiff` 或取出 `finished_at`/`created_at` 在 Python 计算平均秒数再 `/60` 保留 1 位；无 done 任务 → `None`）。
  - 用 `exists()` 子查询避免 event_review 多行导致重复计数（SQLAlchemy `select(EventReview.id).where(...).exists()`，同 `users.py` 的写法，注意 `EventReview.id` 存在）。
- 时间输出字段不走接口（stats 只有日期字符串与数字）；日期字符串用 `date.isoformat()`。

### D2 按日趋势 `GET /statistics/trend`

- 区间规则：都未传 → `endDate = date.today()`、`startDate = endDate - 6 days`；仅传 startDate → endDate 默认今天，若 startDate > today 则 40001；仅传 endDate → startDate = endDate - 6 days。校验顺序：先确定有效起止 → `start > end` → 40001；天数 `(end - start).days + 1 > 366` → `AppError(40001, "参数校验失败：日期范围不能超过 366 天", 400)`。
- 查询：按 `date(Event.start_time)` 分组（MySQL `func.date(Event.start_time)`）得每天 total；valid 用 `EXISTS initial valid` 条件计数；archived 用 `Event.status='archived'` 计数；在 Python 生成完整日期序列（`start + timedelta(days=i)`）逐日填 0。
- 返回 `{"startDate": start.isoformat(), "endDate": end.isoformat(), "items": [{"date": "YYYY-MM-DD", "total": n, "valid": n, "archived": n}, ...]}`。

### D3 类型与区域分布

- `by_type(db, start_date, end_date)`：区间事件 `GROUP BY Event.event_type` 计数；`items` 仅含 count>0，按 `(-count, event_type)` 排序；每项 `{eventType, eventLabel: EVENT_LABELS.get(type, type), count, ratio: round(count/total,4)}`（`total` 为区间事件总数，为 0 时返回 `items: []`、`totalEvents: 0`）。label 映射复用 `services.events.EVENT_LABELS`。
- `by_area(db, start_date, end_date)`：区间事件 `join camera on camera.id=event.camera_id` `left join area on area.id=camera.area_id`，按 `(camera.area_id, area.name)` 分组计数；`area_id` 为空或区域缺失归并到 `areaId=None, areaName="未归属区域"`；排序：count 降序，同 count 时 `area_id` 升序且 `None` 最后（Python 排序键 `(-count, area_id is None, area_id or 0)`）；ratio 同上。

### D4 xlsx 导出 `GET /statistics/export`

- 权限 `stat:export`。Query：`format: str = "xlsx"`、`startDate`/`endDate`（校验规则同总览）。`format != "xlsx"`：`pdf` → `AppError(40001, "参数校验失败：PDF 导出暂未支持，请使用 xlsx", 400)`；其他 → `AppError(40001, "参数校验失败：format 仅支持 xlsx", 400)`。
- 生成：`openpyxl.Workbook()`；四张表顺序「总览」「按日趋势」「按类型分布」「按区域分布」：
  - 总览：两列表头 `指标`/`数值`；行：统计区间（`startDate ~ endDate` 或 `全部`）、事件总数、已复核事件数、复核有效事件数、已归档事件数、复核有效率（`f"{rate*100:.1f}%"`，None → `-`）、闭环率（同格式）、已完成任务数、平均处置时长（分钟）（数值 `float`，None → `-`）；
  - 按日趋势：取 `trend(db, start_date, end_date)`（未传日期按默认最近 7 天），表头 `日期`/`事件总数`/`复核有效`/`已归档`；
  - 按类型分布：表头 `事件类型`/`事件类型码`/`事件数`/`占比`，占比写作 `f"{ratio*100:.1f}%"`；
  - 按区域分布：表头 `责任区域`/`区域ID`/`事件数`/`占比`（未归属区域 ID 写空或 `-`）。
- 响应：`Workbook.save(BytesIO)` → `bytes`；`Response(content=..., media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", headers={"Content-Disposition": f'attachment; filename={filename}'})`；文件名规则：起止日期都未传时为 `statistics_all.xlsx`，否则 `statistics_<YYYYMMDD>_<YYYYMMDD>.xlsx`（缺一端用 `all` 占位）。不经过 `{code,data}` 包裹；错误仍走统一异常处理返回 JSON。
- 依赖：`pip install openpyxl`（网络不通时加 `HTTPS_PROXY=http://127.0.0.1:54970`），安装后 `python -m pip freeze > server/requirements.txt` 更新锁定。

### D5 操作日志 `GET /logs`

- 权限 `log:view`；Query：`module`（str）、`userId`（int）、`start`/`end`（`datetime | None`，用 `to_local_naive` 转本地 naive；`created_at >= start`、`created_at <= end` 闭区间）、`page`（`ge=1`，默认 1）、`size`（默认 20，钳制 100）。
- 查询 `system_log` `left join user` 取 `user.real_name`，条件 `module`/`user_id`/时间，`count` 后 `order_by(created_at desc, id desc)` 分页。
- 标签常量：`MODULE_LABELS = {"auth":"登录认证","account":"账号管理","event":"事件复核","task":"处置任务","camera":"摄像头与规则","system":"系统"}`；`ACTION_LABELS = {"auth.login":"登录","auth.logout":"退出登录","auth.password_change":"修改密码","event.review":"事件复核","task.assign":"人工指派","task.accept":"接单","task.progress":"追加进度","task.feedback":"提交处置反馈","task.recheck":"复查"}`；未知值回退原码。`moduleLabel = MODULE_LABELS.get(module, module)`、`actionLabel = ACTION_LABELS.get(action, action)`。
- 项字段：`id, userId, userName, module, moduleLabel, action, actionLabel, targetType, targetId, detail, ip, success, createdAt`（`createdAt` 用 `to_local_iso`；`detail` 原样 JSON/null；`userName` 为关联 user 的 `real_name`，无则 `null`）。

### D6 演示日志脚本 `seed_demo_logs.py`

- 在 `seed_demo_events.py`、`seed_demo_tasks.py` 之后运行；按 `event_no`/`task_no` 尾号查演示事件/任务 id（当日日期前缀）；找不到时提示先跑前两个 seed 并退出。
- 固定写入以下 `system_log` 行（`user_id=admin.id`，`ip="127.0.0.1"`，`success=1`，`created_at` 取对应事件/任务时间附近）：
  - 5 条 `event.review`：针对 9007（detail `fromStatus=pending,toStatus=pending_dispatch,result=valid`）与 9101–9104（`toStatus=pending_accept,result=valid,dispatch:{taskNo,assigneeId}`）；
  - 9102/9103/9104 各 1 条 `task.accept`；9102 再 1 条 `task.progress`；9103/9104 各 1 条 `task.feedback`；9104 再 1 条 `task.recheck`（`result=pass`，`toStatus=done,eventToStatus=archived`）。
- 幂等：逐行按 `(module, action, target_type, target_id, detail 的唯一键如 taskNo)` 查是否已存在，存在跳过；重复执行不新增。`target_type='task'` 时 `target_id=task.id`，`target_type='event'` 时 `target_id=event.id`。

### D7 前端依赖、请求层与图表工具

- 安装 ECharts 5：`npm install echarts@5`（带 `HTTPS_PROXY=http://127.0.0.1:54970` 或 `--registry=https://registry.npmmirror.com`，实测版本记入交付说明），锁定到 `package.json` 的 `dependencies`（`echarts: "^5.x"`），更新 `package-lock.json`。
- `utils/charts.js`：按需引入 `echarts/core` + `LineChart`、`PieChart`、`BarChart` + `GridComponent`、`TooltipComponent`、`LegendComponent`、`CanvasRenderer`，`echarts.use([...])`；导出三个工厂 `initTrendChart(el, items)`（x 轴日期 `MM-DD`，两条线：事件总数 `#1f5eff`、已归档 `#22a06b`，tooltip trigger axis，y 轴整数最小 0）、`initTypeChart(el, items)`（饼图，`name=eventLabel`、`value=count`，tooltip 带数量与百分比，legend 底部）、`initAreaChart(el, items)`（柱状图，x 轴 `areaName`，y 轴数量，柱顶显示数值）；返回 ECharts 实例，由调用方负责 `resize` 与 `dispose`。
- `api/request.js`：响应成功拦截器增加 `if (response.config?.rawResponse === true) return response`（放在 `body.code===0` 判断之前，返回完整 axios 响应）；错误拦截器改为 `async (error) => { ... }`：当 `error.config?.rawResponse` 且 `response.data instanceof Blob` 时尝试 `await response.data.text()` 解析 JSON 得到 `{code,message}`，再走 `toApiError`，保证导出失败（40001/40301）前端能显示后端 `message`；其余逻辑不变。
- `api/statistics.js`：`getOverview(params)`、`getTrend(params)`、`getByType(params)`、`getByArea(params)`（GET，params `{startDate,endDate}`）、`exportStatistics(params)`（`request({ url: '/statistics/export', method: 'get', params: { format: 'xlsx', ...params }, responseType: 'blob', rawResponse: true })` 返回完整响应）。`api/logs.js`：`listLogs(params)`。
- `utils/dict.js` 追加：`LOG_MODULE_LABELS`（auth 登录认证 / account 账号管理 / event 事件复核 / task 处置任务 / camera 摄像头与规则 / system 系统）、`LOG_ACTION_LABELS` 同后端动作映射。前端页面标签优先用接口返回的 `moduleLabel`/`actionLabel`，本地字典用于筛选项与兜底。

### D8 前端页面结构

- `components/MetricCards.vue`：props `overview`（Object，可为空）；计算四张卡：事件总数（`totalEvents`，副文案“全部事件”或不加）、复核有效率（`reviewValidRate` 为 null 显示 `-`，否则 `(rate*100).toFixed(1)+'%'`，副文案 `复核有效 ${validEvents} / 已复核 ${reviewedEvents}`）、闭环率（`closedRate` 同上，副文案 `已归档 ${archivedEvents} / 复核有效 ${validEvents}`）、平均处置时长（`avgDisposalMinutes` 为 null 显示 `-`，否则 `Number(...).toFixed(1)+' 分钟'`，副文案 `已完成任务 ${doneTaskCount} 条`）；样式沿用蓝白面板（白底、浅蓝边框、蓝色数字）。
- `views/StatisticsView.vue`：顶部面板为筛选行：`开始日期`（`el-date-picker type="date" value-format="YYYY-MM-DD" :clearable="false"`）、`结束日期`（同左）、“查询”按钮、“导出报表”按钮（`v-if="auth.hasPermission('stat:export')"`，`:loading="exporting"`）。默认日期：`endDate=today`，`startDate=today-6`（本地时间 `YYYY-MM-DD` 拼接）。`loadData()` 并行 `Promise.all([getOverview(p), getTrend(p), getByType(p), getByArea(p)])`，params 始终带 `startDate`/`endDate`；`handleSearch` 先校验 `startDate > endDate` → `ElMessage.warning('开始日期不能晚于结束日期')` 且不请求，否则加载。状态：`loading`、`errorText`、`overview`、`trendItems`、`typeItems`、`areaItems`。图表区域：三个 `panel` 各含 `.chart-box` 容器和空态 div：趋势在 `trendItems` 总和为 0 时显示“暂无趋势数据”，否则 `nextTick` 后 `initTrendChart`；类型/区域在 `items.length===0` 时显示“暂无事件数据”，否则初始化对应图。`watch` 数据变化或每次加载完成后重建：先 `dispose` 旧实例，再 `nextTick` 初始化；`mounted` 注册 `window resize` → 对非空实例 `resize()`，`onBeforeUnmount` 移除监听并 `dispose`。导出：`exportStatistics({ startDate, endDate })` 得到 axios 响应，`const blob = new Blob([resp.data])`，从 `resp.headers['content-disposition']` 用 `filename=([^;]+)` 提取文件名（去掉引号），解析失败用 `statistics_${start.replace(/-/g,'')}_${end.replace(/-/g,'')}.xlsx`；`URL.createObjectURL` + 隐藏 `<a download>` 点击 + `revokeObjectURL`；成功 `ElMessage.success('报表已导出')`，失败 `ElMessage.error(e?.message || '导出失败，请稍后重试')`。加载失败 `errorText='统计数据加载失败，请稍后重试'`，保留筛选行可用。
- `views/DashboardView.vue`：保留原欢迎面板与登录信息 `el-descriptions`，把原 `placeholder-panel` 替换为“安全态势概览”区块：`onMounted` 以默认最近 7 天并行请求 `overview`、`trend`、`by-type`；顶部标题 + 右侧“查看完整统计”按钮（`router.push('/statistics')`）；错误 `el-alert`“概览数据加载失败，请稍后重试”；有数据时 `<MetricCards :overview="overview" />` + 两个图表面板（事件趋势折线、事件类型分布饼图，空态“暂无趋势数据”/“暂无事件数据”）；图表初始化/销毁同统计页。欢迎面板与指标区顺序：概览在上还是欢迎在上？保留现有自上而下顺序不容易迷失：欢迎面板在上、概览区块在下（与原占位位置一致），保证欢迎与登录信息卡仍正常显示。
- `views/LogsView.vue`：`onMounted` 并行 `loadLogs()` 与 `loadUsers()`（`listUsers({ size: 100 })`，失败时 `users=[]` 且不报错阻断）；筛选：`模块`（`el-select`，全部 + `LOG_MODULE_LABELS` 选项，value=module code）、`操作人`（`el-select` filterable，选项 label `${realName}（${username}）`，value=id，加载失败时为空但可选“全部”）、`开始日期`/`结束日期`（`el-date-picker type="date"` 绑定 `startDate`/`endDate` 字符串，可清空）、“查询”“重置”按钮。`buildParams()`：`page,size:20`；`module`/`userId` 非空才带；`start` 有 `startDate` 时 `${startDate}T00:00:00`、`end` 有 `endDate` 时 `${endDate}T23:59:59`。`handleSearch` 重置 `page=1`；`handleReset` 清空 `module/userId/startDate/endDate` 并 `page=1` 重新加载。表格：`el-table :data="items"` 首列 `type="expand"` 插槽显示 `<pre class="log-detail">{{ formatDetail(row.detail) }}</pre>`（`detail` 为 null 显示“无详情”，否则 `JSON.stringify(detail, null, 2)`）；列：时间（`formatDateTime(createdAt)`）、操作人（`userName || '-'`）、模块（`moduleLabel || LOG_MODULE_LABELS[module] || module`）、动作（两行：`actionLabel || LOG_ACTION_LABELS[action] || action` + 小号灰字 `action`）、对象（`targetType ? `${targetType}#${targetId ?? ''}` : '-'`）、IP、结果（`el-tag type=success/danger` 成功/失败）、空态“暂无日志”。分页 `el-pagination`（total/current-page/page-size=20）。错误 `el-alert`“日志列表加载失败，请稍后重试”。
- `router/index.js`：`VIEW_BY_NAME` 增加 `statistics: StatisticsView`、`logs: LogsView`；`MENU_ROUTES`、守卫、隐藏路由均不变。`MainLayout` 无需改动。

### D9 验证方式

- 后端：安装 openpyxl 并重启 uvicorn；按 `specs/statistics-logs` 全部 Scenario 用 curl + SQL 断言（overview/trend/by-type/by-area/export/logs 含日期边界、补零、排序、未归属区域、pdf 40001、403/401/40001、`openpyxl.load_workbook(BytesIO)` 校验工作表名与总览/类型/区域/趋势关键值；临时无 `stat:view` 账号用临时 role 创建测 403 后删除；测试改动的 camera area_id 恢复）；跑 `seed_demo_logs.py` 两次验证幂等与日志内容。
- 前端：`npm run build` 退出码 0；无头 Edge 脚本按 `specs/web-statistics` 验证统计页默认数据/改日期查询/空态/导出下载（`page.waitForEvent('download')` 与请求参数）/失败 mock、概览页数据与跳转、日志页默认查询/筛选/重置/时间参数/展开详情/分页/空态失败 mock/角色权限；回归既有登录改密（27）、事件（28+3）、任务（46）脚本；结束后清理临时账号/日志/改动并重置重跑三份 seed（`seed_demo_events.py` → `seed_demo_tasks.py` → `seed_demo_logs.py`），临时脚本不入库。

## Risks / Trade-offs

- [PDF 不可用] 不实现 PDF，`format=pdf` 明确 40001；文档回填说明，前端不暴露入口 → 与 docs/04 列表不完全一致但在 docs/06“pdf 可选”范围内，review 时确认。
- [新依赖安装] openpyxl 与 echarts@5 需网络（npm 可能需代理 `127.0.0.1:54970` 或 npmmirror）→ 安装后锁定 `requirements.txt` 与 `package-lock.json`；若 echarts 装不上先停下说明，不手写 SVG。
- [ECharts 生命周期] v-if 空态与图表容器切换、重复查询重建、路由离开导致实例泄漏 → 统一 `dispose` + `nextTick` + `window resize` 监听与 `onBeforeUnmount` 清理。
- [blob 导出与拦截器] 全局响应拦截器原本按 JSON 解包，`responseType=blob` 会误判 → 用 `rawResponse` 标记绕过解包，错误分支解析 Blob 文本还原 `{code,message}`，不影响其他请求路径。
- [日期区间边界] 本地日期与 DATETIME 混用、跨日边界（23:59:59.999）→ 区间用 `[start 00:00, end+1d 00:00)`；趋势按 `func.date(start_time)` 聚合；前端与后端都校验 `startDate<=endDate`。
- [日志操作人下拉权限] `/users` 需 `account:view`；只有 admin 有 `log:view` 且 admin 也有 `account:view`，仍做失败兜底（下拉为空但日志可查）。
- [演示日志重复] `seed_demo_logs.py` 重复执行会翻倍 → 按 `(module, action, target_type, target_id, detail 关键值)` 判重跳过。
- [统计口径争议] “平均处置时长”按事件 `start_time` 归属区间、只统计 `status='done'` 任务 → 与 docs/05 §6 一致并在 docs/04 §7 回填口径；答辩可按此口径解释。
- [既有回归] 改动 `DashboardView.vue` 与 `router/index.js`、`request.js` → 回归登录/改密/事件/任务各脚本与侧栏 11/7/4 计数。

## Migration Plan

1. 后端：`pip install openpyxl` 并刷新 `requirements.txt` → `services/statistics.py`、`routers/statistics.py`、`services/logs.py`、`routers/logs.py`、`main.py` → 重启 uvicorn，逐端点 curl 验证（对照 specs 勾选 tasks）。
2. 演示数据：`scripts/seed_demo_logs.py`（依赖前两份 seed） → 跑两次验证幂等并入最终 seed 顺序。
3. 前端：`npm install echarts@5`（必要时带代理/镜像） → `request.js`/`dict.js`/`api` → `utils/charts.js`、`components/MetricCards.vue` → `StatisticsView.vue` → `DashboardView.vue` → `LogsView.vue` → `router/index.js` → `npm run build` 与无头 Edge 验收。
4. 回填 `docs/04-接口契约.md` §7：五个统计端点与 `/logs` 的查询参数、响应示例、区间与指标口径（含“未传日期”“366 天上限”“比率 0–1 保留 4 位”“PDF 暂不支持”）。
5. 清理测试改动（临时角色/账号、临时日志、被改 camera），重置并重跑三份 seed，核对最终演示状态与 `git status` 交付物。

## Open Questions

- 无阻塞问题。proposal 列出的 5 项假设（统计区间与比率口径、仅 xlsx/PDF 暂不支持、日志分页与操作人下拉复用只读 `/users`、概览页接入且菜单计数不变、新增 `seed_demo_logs.py` 仅补演示日志）在 review 时一并确认；不改变架构与任务拆分。

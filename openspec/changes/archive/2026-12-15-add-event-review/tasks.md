# Tasks

## 1. 后端模型、静态挂载与演示数据

- [x] 1.1 在 `server/app/models/` 新增 `camera.py`、`detection_region.py`、`event.py`、`event_media.py`、`event_review.py`、`disposal_task.py`、`task_progress.py`、`disposal_feedback.py`（列与 `schema.sql` 一致）并在 `models/__init__.py` 导出。验证：`python -c` 对比 `information_schema.columns` 与各模型 `__table__.columns` 列集合全部一致；`session.query(Event).count()` 为 0。
- [x] 1.2 `app/main.py` 创建 `static/` 目录并 `app.mount("/static", StaticFiles(directory=...))`（不鉴权）；仓库新增 `static/.gitkeep`。验证：重启 uvicorn 后 `curl -s -o /dev/null -w "%{http_code}" http://127.0.0.1:8000/static/.gitkeep` 为 200（不带 token）；`curl -s -o /dev/null -w "%{http_code}" http://127.0.0.1:8000/static/snapshots/not-exists.svg` 为 404。
- [x] 1.3 写 `server/scripts/seed_demo_events.py` 并运行：生成 6 条待复核样例事件（6 类各一）与占位 SVG 截图到 `static/snapshots/`，按 `event_no` 幂等。验证：首次输出新增 6 跳过 0，第二次新增 0 跳过 6；`SELECT event_no,status,event_type,camera_id,event_level,snapshot_path FROM event ORDER BY id` 为 6 行、均 `pending`、覆盖 6 类事件且 `rule_id/model_version_id` 非空；`ls static/snapshots/AL-*.svg` 6 个文件，`curl -s -o /dev/null -w "%{http_code}" http://127.0.0.1:8000/static/snapshots/<文件名>` 为 200。

## 2. 事件查询接口

- [x] 2.1 实现 `GET /api/v1/events`（`services/events.py` 查询装配 + `routers/events.py` + 输出模型）：筛选、分页、标签、岗位账号区域过滤。验证：`admin` token `GET /events?status=pending&eventType=smoke` 返回 200 `code=0`，`items` 均 smoke/pending 且含 `cameraName`、`eventLabel`、`statusLabel`、`snapshotUrl` 等字段；`GET /events` 默认 `size=20` 且按 `startTime` 倒序，`size=200` 返回 `size=100`；`page=0` → 400 `40001`；无 token → 401 `40101`；`post-lab` 只看到 `cameraId=2` 的事件而 `admin` 可见多区域。
- [x] 2.2 实现 `GET /api/v1/events/{id}` 与 `GET /api/v1/events/{id}/timeline`（含岗位账号跨区 40301 校验）。验证：详情返回 `media:[]`、`reviews:[]`（种子未复核）；`/events/999999` → 404 `40401`；`post-lab` 请求 CAM-01 区域事件 → 403 `40301`；`pending` 事件时间线 `data.items=[]`；不存在事件时间线 → 404。seed 事件 1 条被复核/派发后（3.3 完成后）时间线同时含 `type=review` 与 `type=task` 且时间升序。

## 3. 复核、自动派发与回填文档

- [x] 3.1 实现 `GET /api/v1/staff`（`services/staff.py` + `routers/staff.py`）：登录即可、`areaId` 过滤、仅 `enabled=1`、按 id 升序。验证：已登录请求 `/api/v1/staff?areaId=2` → `data=[{"id":2,"name":"陈明"}]`；`UPDATE staff SET enabled=0 WHERE id=4` 后 `/staff?areaId=4` → `[]`（测完恢复 `enabled=1`）；无 token → 401 `40101`。
- [x] 3.2 实现 `POST /api/v1/events/{id}/review` 的校验与 `invalid` 分支（参数/权限/选人解析、条件更新、`event_review`、`system_log`、40901）。验证：`admin` 对一条 `pending` 事件提交 `{"result":"invalid","note":"蒸汽误报"}` → 200 `status=false_alarm`、`dispatch=null`，`event_review` 1 行 `invalid`，无 `disposal_task`，`system_log` 新增 `module=event/action=event.review` 且 detail 含 from/to；对同一事件再提交 → 409 `40901` 且 `data.status=false_alarm`；`post-lab` 不带 `staffId` 提交 → 400 `40001` 且该事件仍 `pending`、无复核/任务记录；`post-lab` 传 `staffId=1` 或 `9999` → 400 `40001`；`result="ok"` → 400 `40001`；临时 `viewer` 账号提交 → 403 `40301`；无 token → 401 `40101`；不存在事件 → 404 `40401`。
- [x] 3.3 实现 `valid` 分支：自动派发（`disposal_task` + `task_progress(create)` + `event_review` + `system_log`）、`pending_dispatch` 三分支、已有未完成任务 40901。验证：对 CAM-02 烟雾事件 `admin` 提交 `{"result":"valid"}` → 200 `status=pending_accept`、`dispatch.dispatched=true`、`assigneeName=实验楼保安亭`、`areaName=实验楼`、`deadline≈+30min`；库中任务 `title=实验楼 B204 化学实验室 烟雾核查`、`priority=high`、`assigner_id=1`、`assignee_id=post-lab id`、`status=pending_accept`，`task_progress` 有 `create` 行；对 CAM-03 跌倒事件 `valid` → `priority=mid`、`deadline≈+2h`；两并发 curl 对同一 `pending` 事件（一 valid 一 invalid）→ 一个 200、一个 409 `40901`，`event_review` 仅 1 行；SQL 预置未完成任务再复核 → 409 且事件保持 `pending`；`post-gate` 置 `status=0` 后复核 CAM-06 事件 → `pending_dispatch`/`no_post_account`（恢复 `status=1`）；CAM-05 `area_id=NULL` → `no_area`（恢复 5）；区域 2 `enabled=0` → `area_disabled`（恢复 1）；所有临时改动 SQL 还原，测试后清理测试产生的事件/任务/日志或重新 seed 待复核种子。
- [x] 3.4 回填 `docs/04-接口契约.md`：§3 补 `GET /staff` 响应示例；§5 补 `GET /events/{id}`（含 `media`、`reviews` 字段）与 `/timeline`（`items` 项结构）示例，只补示例不改既有约定。验证：`grep -n "media\|timeline\|/staff" docs/04-接口契约.md` 命中新增示例；其他章节无改动。

## 4. 前端事件列表、详情与复核

- [x] 4.1 前端基础：`web/src/utils/dict.js` 补事件类型/状态/等级/派发原因字典，新增 `utils/format.js`（`formatDateTime`）；新增 `api/events.js`（list/get/timeline/review）与 `api/staff.js`；`router/index.js` 将 `events` 指向 `EventsView` 并挂隐藏路由 `events/:id`（`meta.permission='event:view'`）；`MainLayout` 在 `/events/*` 时高亮"事件列表"。验证：`npm run build` 退出码 0；`MENU_ROUTES` 未改，`web-events` 场景（4.3/4.4）中侧栏仍 11/7/4 项。
- [x] 4.2 新增 `web/src/components/StaffSelectDialog.vue`（按 `areaId` 拉 `/staff`、单选、未选禁用确认、空态文案、确认回传 `{id,name}`、取消不发请求）。验证：4.4 岗位账号复核流程中弹窗列出"陈明"且未选时确认禁用；`areaId=4` 人员全停用时显示"本区域暂无在岗人员，请联系管理员"且确认禁用；取消后无复核请求。
- [x] 4.3 新增 `web/src/views/EventsView.vue`：筛选（状态默认 `pending` + 全部、类型、等级、关键字、日期范围）、表格（编号/摄像头/类型/等级/开始时间/持续时长/状态/复核人/缩略图/查看）、分页 20、空态"暂无符合条件的告警"、错误提示、点击进详情。验证：`admin` 登录点"事件列表" → `/events` 显示种子待复核事件且无"后续切片实现"；切类型=烟雾、状态=全部查询 → 请求带 `eventType=smoke` 不带 `status`；无匹配筛选显示空态；mock 500 显示错误提示且筛选可用。
- [x] 4.4 新增 `web/src/views/EventDetailView.vue`：信息/截图/媒体/复核记录/时间线/返回；复核区（pending + `event:review`）、个人直接提交与岗位弹窗选人、成功结果提示（派发/待派发原因/误报）、40901/40001 提示并刷新、404 页面与 403 回列表。验证（无头 Edge + 页面操作）：`admin` 复核 CAM-02 待复核事件有效 → 不弹弹窗，提示含任务编号与"实验楼保安亭"，状态"待接收"，复核区消失，时间线出现新记录；`post-lab` 对本区域事件点"复核无效" → 弹窗选"陈明"提交 `staffId=2` → 提示误报归档、状态"误报归档"；待派发场景显示"待派发"与原因文案；对已复核事件/被他人复核返回 409 时显示"该事件已被他人复核"并刷新；临时 `viewer` 账号打开详情不显示复核区；访问 `/events/999999` 显示"资源不存在"；`post-lab` 访问区域 1 事件地址提示无权限并回 `/events`。

## 5. 集成验收与收尾

- [x] 5.1 全量回归与交付核对：`cd web && npm run build` 退出码 0；先清库事件相关表并重新 `python scripts/seed_demo_events.py`，再按 `specs/event-review` 与 `specs/web-events` 全部 Scenario 跑一遍（后端 curl + 无头 Edge 页面脚本）记录实际输出；回归既有登录/退出/改密与侧栏 11/7/4 项；`git status --short --untracked-files=all` 仅包含预期新增/修改（`server/` 新模型与服务路由、`server/scripts/seed_demo_events.py`、`static/.gitkeep`、`web/src/api/{events,staff}.js`、`web/src/components/StaffSelectDialog.vue`、`web/src/views/{EventsView,EventDetailView}.vue`、`web/src/utils/{dict,format}.js`、`web/src/router/index.js`、`web/src/layouts/MainLayout.vue`、`docs/04-接口契约.md`）；清理测试临时账号，恢复被测试改过的 `staff`/`camera`/`area`/`user` 状态；库中保留 6 条种子事件为 `pending`、无残留复核/任务记录（若验收后故意保留部分演示记录需在交付说明里列明）。

## Workflow follow-up

- 验收通过并经 review 后归档变更（`/openspec-archive-change`），确认 `openspec/specs/event-review/spec.md` 与 `openspec/specs/web-events/spec.md` 生成。
- 更新 `docs/07-进度.md` 中「事件列表与复核」行与「下一步」（接着是 `add-task-dispatch`）。

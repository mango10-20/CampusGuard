# Proposal

## Why

责任区域列表显示“人员数”“摄像头数”，但看不到具体是哪些人、哪几路摄像头，配置核对要在“人员档案”和“摄像头管理”两个页面之间来回对照。区域是自动派发的路由依据，管理员需要一处就能看清区域的完整构成；岗位账号用户只读查看时也有同样需求。

## What Changes

- 在 `/areas` 表格的操作列增加“详情”按钮，所有具备 `camera:view` 的账号可见可点，与 `camera:manage` 无关；不改动整行点击行为，避免误触编辑/删除。
- 点击后打开只读详情弹窗，分两块展示：该区域在岗人员（姓名，具备 `account:view` 时另显示电话与在职状态）和该区域摄像头（编号、名称、场景、启用状态、在线状态）。弹窗内不提供任何新增、编辑、删除入口。
- 人员数据来源按权限降级：有 `account:view` 时用 `GET /staff?areaId={id}&includeDisabled=true` 取完整档案并区分在职状态；无 `account:view` 时用 `GET /staff?areaId={id}` 只取在岗 `{id,name}`，避免岗位账号拿到电话和离职人员信息。摄像头数据统一用 `GET /cameras` 按 `areaId` 前端过滤。
- 详情弹窗加载失败显示错误提示并允许重试；数据与列表数字保持一致（人员数按在岗计，摄像头数按全部计）。
- 不新增后端接口、不改表结构、不改派发规则，不改变列表页既有列与增改删行为。

## Capabilities

### New Capabilities

无。

### Modified Capabilities

- `web-camera-config`：新增“责任区域详情弹窗”需求，定义详情按钮可见性、弹窗内容、人员数据的权限降级、加载失败与只读边界；现有“责任区域管理页”需求的操作按钮描述相应补充“详情”。

## Impact

- 代码：`web/src/views/AreasView.vue`（详情按钮、弹窗与加载逻辑）、`web/src/api/accounts.js`（新增默认在岗人员列表封装，现有 `listStaffManage` 不改）、`web/src/api/config.js` 无需改动（已封装 `listCameras`、`listAreas`）。
- 测试：新增 UI 用例验证管理员与岗位账号两种权限下的弹窗内容；`tests/CASES.md` 增一行；`run_all.cmd` 无需改动（按目录自动发现）。
- 文档：`docs/07-进度.md` 增最近变更与验证证据；`docs/10-演示与答辩准备.md` 主演示动线不变，不改；`docs/04-接口契约.md` 与 `schema.sql` 不涉及（无新接口、无表结构或数据变更）。
- 小组《用例规约表》UC-09 只定义区域列表与增删改，本变更是 UC-09 的只读查看细化，不扩展用例边界、无冲突，课程文档不随之修改。

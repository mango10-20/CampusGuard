# Proposal

## Why

统计报表目前只能导出 xlsx，`format=pdf` 由后端返回 40001。课程答辩需要展示 PDF 报表，但引入 reportlab 之类的后端库会增加依赖、中文字体嵌入和版式维护成本。用浏览器原生打印"另存为 PDF"可以在零依赖的前提下交付一份可读的 PDF 报表，同时不改动后端导出契约。

## What Changes

- 在 `/statistics` 统计页新增"打印报表"按钮，仅具备 `stat:export` 权限的账号可见，与现有"导出报表"按钮并列。
- 点击后调用浏览器打印，打印视图只呈现报表内容：标题、统计区间、四张指标、按日趋势表、按类型分布表、按区域分布表；页面导航、筛选栏、图表、操作按钮不进入打印结果。
- 打印视图复用当前已加载的统计数据和日期范围，不新增后端接口，不发起新的数据请求；日期区间倒置或数据未加载完成时不允许打印。
- 后端 `GET /statistics/export` 保持不变，仍只支持 xlsx，`format=pdf` 继续返回 40001；PDF 由浏览器"另存为"产生，文件名由浏览器决定。
- 不新增 npm/pip 依赖、不改表结构、不改 `schema.sql`。

## Capabilities

### New Capabilities

- `web-statistics-print`: 统计报表页的浏览器打印入口、打印视图内容与隔离、打印前置校验的可验证行为。

### Modified Capabilities

无。现有 `web-statistics` 的 xlsx 导出行为与 `statistics-logs` 的导出契约均不变，打印作为独立能力添加。

## Impact

- 代码：`web/src/views/StatisticsView.vue`（打印按钮与打印视图）、`web/src/styles/index.css`（打印样式，隐藏布局壳与交互区）。后端 `server/` 无改动。
- 依赖：无新增，使用浏览器原生 `window.print()`。
- 文档：`docs/04-接口契约.md` §7 补一句 PDF 获取方式说明（后端仍返回 40001，PDF 走浏览器打印）；`docs/06-开发计划与缺口.md` 导出项标注 PDF 已实现（浏览器打印）；`docs/07-进度.md` 更新台账；`docs/course/用例规约表.md` 不改，`docs/course/测试用例表.md` 的 TC-05-05 需对齐（见下）。无需同步 `schema.sql`。
- 用例规约表口径：UC-05 第 5～6 步的"选择导出格式→生成报表文件"指 xlsx，与本方案不冲突——PDF 不经后端生成、不占导出格式选项，是页面上的另一个动作。课程文档原件 `docs/course/用例规约表.md` 不改；只在 `docs/course/测试用例表.md` 的 TC-05-05 补一条打印另存的验证用例。

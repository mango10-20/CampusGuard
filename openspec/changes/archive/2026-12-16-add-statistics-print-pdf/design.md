# Design

## Context

统计页 `web/src/views/StatisticsView.vue` 已通过四个接口加载 `overview`/`trendItems`/`typeItems`/`areaItems`，xlsx 导出走 `GET /statistics/export?format=xlsx`。布局壳在 `web/src/layouts/MainLayout.vue`（侧栏 `.layout-aside`、顶栏 `.layout-header`、内容区 `.layout-main`），全局样式在 `web/src/styles/index.css`。后端业务环境没有任何 PDF 库，系统装有中文字体但引入后端 PDF 生成需要新增 pip 依赖并处理字体嵌入。用户选定浏览器打印另存 PDF，零依赖。

## Goals / Non-Goals

**Goals:**
- 具备 `stat:export` 的账号在统计页一键打印当前报表，浏览器另存为 PDF。
- 打印内容只含报表：标题、区间、四项指标、三张数据表；导航与图表不进打印结果。
- 复用已加载数据，不新增请求、不改后端、不加依赖。

**Non-Goals:**
- 不引入 reportlab/fpdf2/jsPDF 等任何 PDF 生成库。
- 不改 `GET /statistics/export` 的契约，`format=pdf` 仍返回 40001。
- 不新增打印配置页、不保存打印历史、不自动命名 PDF 文件。
- 不改 `docs/course/用例规约表.md` 原件。

## Decisions

1. **浏览器打印而非后端生成**：用 `window.print()` + `@media print`。理由：零依赖、无字体嵌入问题、实现量小；代价是 PDF 文件名与保存位置由浏览器/用户决定，打印样式需按 A4 收敛。
2. **打印视图内嵌在统计页**：新增一个 `print-only` 区块，屏幕上 `display:none`，打印时显示。复用组件内已有的 `overview`/`trendItems`/`typeItems`/`areaItems` 和当前日期范围，不拆新路由、不新增 store。
3. **打印样式隔离**：在 `index.css` 的 `@media print` 中隐藏 `.layout-aside`、`.layout-header` 与统计页的筛选栏、图表区、错误提示、操作按钮，仅显示 `.print-report`；设置 `@page { size: A4; margin: 12mm }`。打印区块用表格而非 ECharts 画布，避免 canvas 在打印预览里空白或失真。
4. **入口与权限**：按钮复用 `auth.hasPermission('stat:export')`，与"导出报表"同条件；日期倒置或 `loading=true`/`errorText` 非空时禁用点击并沿用现有提示。
5. **数据口径**：打印表列名与 xlsx 四张工作表一致（总览的指标行、按日趋势、按类型分布、按区域分布），比率用 `_format_rate` 同款格式（一位小数百分比），平均时长无数据显示"-"。
6. **文档回填范围**：`docs/04` §7 加一句 PDF 获取方式说明（后端仍 40001）；`docs/06` 导出项标注浏览器打印已实现；`docs/07` 台账与最近变更；`docs/course/测试用例表.md` 的 TC-05-05 补打印场景；课程用例规约表原件不动。

## Risks / Trade-offs

- 浏览器打印对话框由用户操作，无法在服务端自动化产出 PDF 文件；答辩演示需手动选"另存为 PDF"。这是选定方案的固有取舍。
- 不同浏览器打印样式有细微差异，按无头 Edge 验证；A4 纵向分页由浏览器控制，长趋势表可能跨页。
- 打印区块与屏幕视图共用数据，若打印期间用户改筛选未查询，打印的是"已加载数据"，与筛选框当前值可能不一致——按"打印当前已加载报表"口径处理，不额外请求。

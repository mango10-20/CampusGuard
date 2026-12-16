# Tasks

## 1. 前端打印能力

- [x] 1.1 `web/src/views/StatisticsView.vue` 增加"打印报表"按钮（复用 `stat:export` 权限，与"导出报表"并列），日期倒置或加载中/加载失败时禁用；验证：管理员可见、`post-lab`/viewer 不可见，无头 Edge 检查按钮存在性与点击前置条件
- [x] 1.2 `StatisticsView.vue` 增加 `print-only` 报表区块：标题、统计区间、四项指标、按日趋势/按类型/按区域三张数据表，复用已加载数据与当前日期范围，空数据显示空态；验证：无头 Edge 检查打印区块 DOM 内容与 xlsx 列名一致，不触发额外统计/导出请求
- [x] 1.3 点击按钮调用 `window.print()`（监听拦截以在验收中确认调用，不实际弹窗）；验证：无头 Edge mock `window.print`，检查调用次数与前置校验拦截时 0 调用

## 2. 打印样式与隔离

- [x] 2.1 `web/src/styles/index.css` 增加 `@media print`：隐藏 `.layout-aside`、`.layout-header`、筛选栏、图表区、错误提示与操作按钮，仅显示 `.print-report`，设置 `@page { size: A4; margin: 12mm }`；验证：无头 Edge 模拟 print media，断言导航/图表/按钮不可见、报表可见

## 3. 文档回填

- [x] 3.1 `docs/04-接口契约.md` §7 补 PDF 获取方式说明（后端 `format=pdf` 仍 40001，PDF 由浏览器打印另存）；验证：grep 契约段落含两种获取方式且不改 40001 约定
- [x] 3.2 `docs/06-开发计划与缺口.md` 导出项标注 PDF 已实现（浏览器打印）；`docs/07-进度.md` 加模块行、下一步与最近变更；`docs/course/测试用例表.md` TC-05-05 对齐为"后端 40001 + 浏览器打印可另存"；验证：三处文档均已更新且口径一致

## 4. 回归与验收

- [x] 4.1 无头 Edge 端到端验收：权限入口、前置校验、打印内容、样式隔离、无新增请求、无 pageerror；`npm run build` exit 0；验证：脚本输出全通过
- [x] 4.2 回归 `check_statistics.cjs` 与 `check_password.cjs`；验证：分别 25/25、27/27，演示基线不变

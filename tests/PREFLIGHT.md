# PREFLIGHT — 第零步地基检查

日期：2026-12-16 23:34（GMT+8）
项目：F:\校园巡检系统\CampusGuard

## 1. 服务状态

| 检查项 | 命令 | 结果 |
|---|---|---|
| 后端 docs | `curl -s -o /dev/null -w "%{http_code}" http://127.0.0.1:8000/docs` | 200 |
| 前端首页 | `curl -s -o /dev/null -w "%{http_code}" http://localhost:5173/` | 200 |
| MySQL80 | `mysql -h 127.0.0.1 -u root -p campusguard` 查询成功 | 服务在跑 |

说明：检查开始时 8000 / 5173 未监听（curl 返回 000），已用 `cg-api` 启动 `uvicorn app.main:app --port 8000` 与 `web` 目录 `npm run dev`，等待后复测均为 200。

## 2. 数据库基线

命令（mysql 客户端 `D:\software\mysql-8.0.45-winx64\bin\mysql.exe`）：

```sql
SELECT 'event',COUNT(*) FROM event
UNION ALL SELECT 'disposal_task',COUNT(*) FROM disposal_task
UNION ALL SELECT 'disposal_feedback',COUNT(*) FROM disposal_feedback
UNION ALL SELECT 'event_review',COUNT(*) FROM event_review
UNION ALL SELECT 'user',COUNT(*) FROM user
UNION ALL SELECT 'staff',COUNT(*) FROM staff
UNION ALL SELECT 'area',COUNT(*) FROM area
UNION ALL SELECT 'camera',COUNT(*) FROM camera
UNION ALL SELECT 'detection_rule',COUNT(*) FROM detection_rule
UNION ALL SELECT 'system_log',COUNT(*) FROM system_log;
```

实际输出：

| 表 | 基线要求 | 实际 |
|---|---|---|
| event | 13 | 13 |
| disposal_task | 5 | 5 |
| disposal_feedback | 3 | 3 |
| event_review | 9 | 9 |
| user | 8 | 8 |
| staff | 9 | 9 |
| area | 6 | 6 |
| camera | 6 | 6 |
| detection_rule | 13 | 13 |
| system_log | 126 | 126 |

结论：10 张表全部与要求一致，无需停下询问。

补充基线（TC-04-01 目标对象）：
- 待复核事件 6 条：170 fire/CAM-01/教学楼、171 smoke/CAM-02/实验楼(high)、172 fall/CAM-03/宿舍区、173 intrusion/CAM-02/实验楼、174 illegal_park/CAM-06/校门、175 fire_lane/CAM-05/消防通道。
- 岗位账号：post-lab id=3，area_id=2，real_name=实验楼保安亭，status=1。
- admin id=1，account_type=personal，staff_id=1（王强）。
- 区域 2 名称：实验楼，enabled=1。

## 3. 数据库备份

命令：

```bash
mkdir -p tests/api tests/ui tests/unit tests/reports
mysqldump -h 127.0.0.1 -u root -p --single-transaction --routines --triggers campusguard > tests/reports/baseline_20261216_233401.sql
```

实际输出：

```
tests/reports/baseline_20261216_233401.sql  56600 bytes
-- Dump completed on 2026-12-16 23:34:01
```

## 4. 测试依赖（cg-api 环境）

命令：`D:\software\Anaconda3\envs\cg-api\python.exe -m pip install pytest httpx`

实际输出：

```
Successfully installed certifi-2026.11.20 colorama-0.4.6 httpcore-1.0.9 httpx-0.29.0 iniconfig-2.3.1 pluggy-1.7.0 pygments-2.21.0 pytest-9.2.0
```

未安装 torch / ultralytics，未改动 torch241_cu124 环境。

## 5. 测试目录骨架

- `tests/api/`：接口测试脚本
- `tests/ui/`：界面测试脚本（本轮未执行）
- `tests/unit/`：单元测试包装，直接调用 `vision/tools/test_rules.py` 与 `vision/tools/test_reporter.py`，不重写
- `tests/reports/`：执行报告与数据库备份
- `tests/CASES.md`：用例断言台账
- `tests/BUGS.md`：缺陷台账（表头：编号 | 来源用例 | 严重度 | 复现步骤 | 实际/预期 | 归属层 | 状态 | 关联 change）
- `tests/run_all.cmd`：统一入口（跑前、跑后各恢复一次基线）

## 6. 基线恢复接入与 unit 引用

- `tests/unit/test_vision_refs.py` docstring 改为 raw string（`r"""..."""`）；两个包装用例统一用 `D:\software\Anaconda3\envs\torch241_cu124\python.exe` 运行原始脚本（`test_rules.py` 依赖 cv2，cg-api 环境无 cv2），不改写原用例。
- 命令：`D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\unit -q`
- 输出：`2 passed in 4.44s`（`test_rules.py`、`test_reporter.py` 原脚本均 exit 0 且无 FAIL）。
- `tests/run_all.cmd` 固定使用备份 `tests/reports/baseline_20261216_233401.sql`：测试前执行一次 `mysql ... campusguard < baseline`，API 与 unit 跑完后再次执行恢复；任一恢复失败或测试失败均返回非 0。恢复命令：
  `"D:\software\mysql-8.0.45-winx64\bin\mysql.exe" -h 127.0.0.1 -u root -pcampusguard campusguard < tests\reports\baseline_20261216_233401.sql`
- 2026-12-17 增补：API 段与 UI 段之间再恢复一次基线（`[baseline] restore before UI tests`）。原因：API 用例会推进事件状态（复核/误报归档）与账号状态，TC-03-01 UI 按 baseline 断言待复核列表 6 条，顺序执行时只剩 1 条而失败；API 段自身仍从干净基线开始，UI 段也从同一基线开始，跑后恢复不变。
- 实测 `cmd /c tests\run_all.cmd` 输出：`[baseline] restore before tests` → API `2 passed in 1.13s` → unit `2 passed in 4.45s` → `[baseline] restore after tests` → `ALL PASS`（exit 0）。跑完后复测基线：13 事件/5 任务/3 反馈/9 复核/8 账号/9 人员/6 区/6 摄像头/13 规则/126 日志，post-gate 回到 status=1，事件 171/174 回到 pending，任务 134 不存在。

@echo off
setlocal
cd /d "%~dp0.."

set "PY=D:\software\Anaconda3\envs\torch241_cu124\python.exe"
set "MYSQL=D:\software\mysql-8.0.45-winx64\bin\mysql.exe"
set "BASE=tests\reports\baseline_20261216_233401.sql"

echo ============================================================
echo  现场演示：用 media/cam01.mp4 火灾 与 media/cam04.mp4 摔倒 跑检测
echo  注意：第 1 步会把数据库恢复到基线，当前库里的事件/任务会清空。
echo  前置：后端 8000、前端 5173、MySQL 3306 已启动。
echo ============================================================
echo.

echo [1/4] 恢复基线数据库...
"%MYSQL%" -h 127.0.0.1 -u root -pcampusguard campusguard < "%BASE%"
if errorlevel 1 goto :fail

echo [2/4] 清理上一轮演示产生的快照和片段...
for %%F in (
  static\snapshots\cam-01-1-*.jpg
  static\snapshots\cam-04-13-*.jpg
  static\clips\cam-01-1-*.mp4
  static\clips\cam-04-13-*.mp4
) do if exist "%%F" del /q "%%F"

echo [3/4] 复用官方检测版并生成临时配置...
"%PY%" vision\tools\prepare_custom_demo.py
if errorlevel 1 goto :fail

echo [4/4] 运行检测（两路，约 15 秒）... 会弹出实时检测窗口，请观看
"%PY%" vision\infer.py --config vision\config_custom_videos.yaml --once --no-sync-config --show --show-fps 5 --show-classes fire,flame,fall,person
if errorlevel 1 goto :fail

echo.
echo 完成。本次新增事件：
"%MYSQL%" -h 127.0.0.1 -u root -pcampusguard campusguard -e "SELECT e.event_no, c.code AS camera, e.event_type, e.confidence, e.duration_sec FROM event e JOIN camera c ON c.id=e.camera_id ORDER BY e.id DESC LIMIT 2;"

echo.
echo 前端打开 http://localhost:5173/events
echo 新事件为 pending，详情页「媒体证据」可播放 10 秒片段。
echo 检测窗口：青框=通用模型，红框=专项模型，只画 火/摔倒/人 三类框，底部横幅=事件触发/结束。
echo.
pause
endlocal
exit /b 0

:fail
echo.
echo 演示脚本失败，请检查上面的报错。
pause
endlocal
exit /b 1

@echo off
setlocal
cd /d "%~dp0.."
set "PY=D:\software\Anaconda3\envs\torch241_cu124\python.exe"

echo ============================================
echo  CampusGuard 检测算法层（常驻第三终端）
echo ============================================
echo.
echo  启动前请确认：MySQL 与业务后端(:8000)、前端(:5173) 已启动。
echo  本窗口空闲时只轮询任务、不读视频、不推理。
echo.
echo  [1] 有头启动（演示用，任务期间弹检测窗口）
echo  [2] 无头启动（日常常驻，不弹窗）
echo  [3] 退出
echo.
set /p MODE=请选择 1/2/3: 

if "%MODE%"=="1" goto head
if "%MODE%"=="2" goto headless
if "%MODE%"=="3" goto end
echo 输入无效，默认无头启动。
goto headless

:head
echo.
echo 启动有头检测服务... Ctrl+C 退出。
"%PY%" vision\infer.py --service --no-sync-config --show --show-fps 5 --show-classes fire,flame,fall,person
goto done

:headless
echo.
echo 启动无头检测服务... Ctrl+C 退出。
"%PY%" vision\infer.py --service --no-sync-config
goto done

:done
echo.
echo 检测服务已退出。
pause
endlocal
goto :eof

:end
endlocal

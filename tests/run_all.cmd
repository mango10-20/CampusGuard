@echo off
setlocal
set PY=D:\software\Anaconda3\envs\cg-api\python.exe
set MYSQL=D:\software\mysql-8.0.45-winx64\bin\mysql.exe
set BASELINE=%~dp0reports\baseline_20261216_233401.sql
cd /d "%~dp0.."

if not exist "%BASELINE%" (
    echo [baseline] missing: %BASELINE%
    exit /b 1
)

echo [baseline] restore before tests
"%MYSQL%" -h 127.0.0.1 -u root -pcampusguard campusguard < "%BASELINE%"
if errorlevel 1 (
    echo [baseline] restore before tests failed
    exit /b 1
)

set RC=0
echo [1/3] API tests
%PY% -m pytest tests\api -q
if errorlevel 1 set RC=1

echo [baseline] restore before UI tests
"%MYSQL%" -h 127.0.0.1 -u root -pcampusguard campusguard < "%BASELINE%"
if errorlevel 1 (
    echo [baseline] restore before UI tests failed
    exit /b 1
)

echo [2/3] UI tests
if exist tests\ui (
    for %%f in (tests\ui\test_*.mjs) do (
        echo - running %%f
        node "%%f"
        if errorlevel 1 set RC=1
    )
)

echo [3/3] Unit tests (vision/tools references)
%PY% -m pytest tests\unit -q
if errorlevel 1 set RC=1

echo [baseline] restore after tests
"%MYSQL%" -h 127.0.0.1 -u root -pcampusguard campusguard < "%BASELINE%"
if errorlevel 1 (
    echo [baseline] restore after tests failed
    set RC=1
)

if "%RC%"=="0" echo ALL PASS
exit /b %RC%

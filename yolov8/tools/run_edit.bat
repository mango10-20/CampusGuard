@echo off
chcp 65001 >nul
cd /d "%~dp0"
"D:\software\Anaconda3\envs\torch241_cu124\python.exe" edit_dataset.py
if errorlevel 1 pause

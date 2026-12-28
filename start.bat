@echo off
rem Double-click to install and start. See start.py
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONUTF8=1
where py >nul 2>nul
if errorlevel 1 (
  echo Python launcher ^(py^) not found. Install Python 3.12 from https://www.python.org/downloads/ and run this again.
  pause
  exit /b 1
)
py -3 start.py
if errorlevel 1 pause

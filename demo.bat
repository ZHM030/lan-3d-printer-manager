@echo off
rem Preview the dashboard with simulated data (no printer needed, port 8080)
cd /d "%~dp0"
set "PY="
python -c "import sys" >nul 2>nul && set "PY=python"
if not defined PY (
  py -3 -c "import sys" >nul 2>nul && set "PY=py -3"
)
if not defined PY (
  echo [ERROR] Python 3.9+ not found. See start.bat instructions.
  pause
  exit /b 1
)
%PY% -c "import paho.mqtt" >nul 2>nul
if errorlevel 1 %PY% -m pip install -r requirements.txt
%PY% app.py --demo %*
echo.
pause

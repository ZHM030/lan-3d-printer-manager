@echo off
setlocal
cd /d "%~dp0"
title Bambu A1 Thermo

set "PY="
python -c "import sys" >nul 2>nul && set "PY=python"
if not defined PY (
  py -3 -c "import sys" >nul 2>nul && set "PY=py -3"
)
if not defined PY goto nopython

%PY% -c "import paho.mqtt" >nul 2>nul
if errorlevel 1 (
  echo [Setup] Installing dependency paho-mqtt ...
  %PY% -m pip install -r requirements.txt
  if errorlevel 1 goto pipfail
)

%PY% app.py %*
set "RC=%ERRORLEVEL%"
echo.
if not "%RC%"=="0" echo [Exit] app.py returned code %RC%.
echo Press any key to close this window...
pause >nul
exit /b %RC%

:nopython
echo [ERROR] Python 3.9+ was not found on this computer.
echo         1. Install it from https://www.python.org/downloads/
echo         2. Tick "Add python.exe to PATH" during setup
echo         3. Then double-click start.bat again
echo.
echo Press any key to close this window...
pause >nul
exit /b 1

:pipfail
echo.
echo [ERROR] Failed to install paho-mqtt. Check the network and try again.
echo Press any key to close this window...
pause >nul
exit /b 1

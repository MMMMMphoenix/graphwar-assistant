@echo off
chcp 65001 >nul
setlocal EnableExtensions
title Graphwar - one click start

REM This launcher lives in the project root (next to botmain\ and game\).
set "PROJROOT=%~dp0"
set "BOTMAIN=%PROJROOT%botmain"
set "GAMEJAR=%PROJROOT%game\graphwar.jar"
set "PY=%BOTMAIN%\.venv\Scripts\python.exe"

if not exist "%GAMEJAR%" goto :nojar
if not exist "%PY%" goto :nopy

echo ============================================================
echo   1/2   Game client
echo ============================================================
tasklist /fi "imagename eq javaw.exe" 2>nul | find /i "javaw.exe" >nul
if errorlevel 1 (
    echo   starting client: %GAMEJAR%
    start "" "%GAMEJAR%"
    echo   waiting for the Java window...
    ping 127.0.0.1 -n 6 >nul
) else (
    echo   client already running - skipped
)

echo.
echo ============================================================
echo   2/2   Bot overlay  (read-only, never presses Fire)
echo ============================================================
cd /d "%BOTMAIN%"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
"%PY%" scripts\overlay.py %*

set "RC=%ERRORLEVEL%"
echo.
if not "%RC%"=="0" (
    echo   [ERROR] overlay exited with code %RC%. Scroll up for the reason.
    pause
)
exit /b %RC%

:nopy
echo   [ERROR] virtualenv python not found:
echo           %PY%
pause
exit /b 1

:nojar
echo   [ERROR] game client not found:
echo           %GAMEJAR%
pause
exit /b 1

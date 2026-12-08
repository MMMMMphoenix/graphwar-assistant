@echo off
chcp 65001 >nul
setlocal EnableExtensions
title Graphwar Bot - read-only overlay

REM This launcher lives in the project root (next to botmain\ and game\).
set "PROJROOT=%~dp0"
set "BOTMAIN=%PROJROOT%botmain"

if not exist "%BOTMAIN%\scripts\overlay.py" goto :nobot

cd /d "%BOTMAIN%"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"

set "PY=%BOTMAIN%\.venv\Scripts\python.exe"
if not exist "%PY%" goto :nopy

echo.
echo   Graphwar bot overlay (read-only, never presses Fire)
echo   ---------------------------------------------------
echo   project : %PROJROOT%
echo   python  : %PY%
echo.

tasklist /fi "imagename eq javaw.exe" 2>nul | find /i "javaw.exe" >nul
if errorlevel 1 echo   [WARN] Graphwar client not detected. Start the game first, or use the one-click launcher.
echo.

"%PY%" scripts\overlay.py %*
set "RC=%ERRORLEVEL%"
echo.
if not "%RC%"=="0" (
    echo   [ERROR] overlay exited with code %RC%. Scroll up for the reason.
    pause
    exit /b %RC%
)
exit /b 0

:nopy
echo   [ERROR] virtualenv python not found:
echo           %PY%
echo   Create it with:  py -3 -m venv "%BOTMAIN%\.venv"
echo   Then install:    "%BOTMAIN%\.venv\Scripts\python.exe" -m pip install -r "%BOTMAIN%\requirements-perception.txt"
pause
exit /b 1

:nobot
echo   [ERROR] botmain folder not found next to this file:
echo           %BOTMAIN%
echo   Keep this launcher in the project root (the folder containing botmain\ and game\).
pause
exit /b 1

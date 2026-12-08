@echo off
rem Portable launcher for the local knowledge base.
rem
rem   kb.cmd brief
rem   kb.cmd plan "change MLP inference"
rem   kb.cmd                (no args -> MCP stdio server)
rem
rem Finds Python 3.10+: KB_PYTHON, py -3, python3, DSH bundled runtime, python.
rem Runs from the repository root so "python -m kb" resolves.

setlocal EnableExtensions
set "ROOT=%~dp0"
cd /d "%ROOT%"

if defined KB_PYTHON (
    "%KB_PYTHON%" -c "import sys;raise SystemExit(0 if sys.version_info>=(3,10) else 1)" >nul 2>nul
    if errorlevel 1 goto python_bad
    set "PYCMD=%KB_PYTHON%"
    goto run
)

py -3 -c "import sys;raise SystemExit(0 if sys.version_info>=(3,10) else 1)" >nul 2>nul
if not errorlevel 1 (
    set "PYCMD=py -3"
    goto run
)

python3 -c "import sys;raise SystemExit(0 if sys.version_info>=(3,10) else 1)" >nul 2>nul
if not errorlevel 1 (
    set "PYCMD=python3"
    goto run
)

for /d %%R in ("%USERPROFILE%\.dsh\dsh-runtimes\*") do (
    if exist "%%~R\dependencies\python\python.exe" (
        "%%~R\dependencies\python\python.exe" -c "import sys;raise SystemExit(0 if sys.version_info>=(3,10) else 1)" >nul 2>nul
        if not errorlevel 1 (
            set "PYCMD=%%~R\dependencies\python\python.exe"
            goto run
        )
    )
)

python -c "import sys;raise SystemExit(0 if sys.version_info>=(3,10) else 1)" >nul 2>nul
if not errorlevel 1 (
    set "PYCMD=python"
    goto run
)

:python_bad
echo kb: Python 3.10+ not found. Install Python or set KB_PYTHON to the interpreter path. 1>&2
exit /b 2

:run
if "%~1"=="" (
    %PYCMD% -m kb serve
) else (
    %PYCMD% -m kb %*
)
exit /b %errorlevel%

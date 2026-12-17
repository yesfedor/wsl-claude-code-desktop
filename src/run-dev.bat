@echo off
setlocal
set "SRC=%~dp0"
if "%SRC:~-1%"=="\" set "SRC=%SRC:~0,-1%"
for %%I in ("%SRC%\..") do set "ROOT=%%~fI"
cd /d "%ROOT%"
set "PATH=%USERPROFILE%\.local\bin;%USERPROFILE%\.cargo\bin;%PATH%"

where uv >nul 2>&1
if errorlevel 1 (
    echo [!] uv not found, installing uv...
    powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://astral.sh/uv/install.ps1 | iex"
)

where uvw >nul 2>&1
if not errorlevel 1 (
    start "" uvw run --gui-script "%SRC%\setup.py"
    exit /b 0
)

start "" uv run --gui-script "%SRC%\setup.py"

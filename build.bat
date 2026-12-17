@echo off
setlocal
set "DIR=%~dp0"
if "%DIR:~-1%"=="\" set "DIR=%DIR:~0,-1%"
cd /d "%DIR%"

where pwsh >nul 2>&1
if not errorlevel 1 (
    pwsh -NoProfile -ExecutionPolicy Bypass -File "%DIR%\src\build-exe.ps1"
) else (
    powershell -NoProfile -ExecutionPolicy Bypass -File "%DIR%\src\build-exe.ps1"
)

if errorlevel 1 (
    echo.
    echo [!] Build failed. Press any key to close...
    pause >nul
)

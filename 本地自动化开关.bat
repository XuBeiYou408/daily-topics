@echo off
chcp 65001 >nul
setlocal
set "SCRIPT_DIR=%~dp0"
if "%~1"=="" (
    powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%SCRIPT_DIR%scripts\manage_windows_tasks.ps1" -Action menu
) else (
    powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%SCRIPT_DIR%scripts\manage_windows_tasks.ps1" -Action %*
)
endlocal
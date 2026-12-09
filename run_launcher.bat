@echo off
setlocal
cd /d "%~dp0"
if exist "dist\SafeGuardVision.exe" (
    start "" "dist\SafeGuardVision.exe"
    exit /b
)
if exist "SafeGuardVision.exe" (
    start "" "SafeGuardVision.exe"
    exit /b
)
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" launcher.py
) else (
    python launcher.py
)

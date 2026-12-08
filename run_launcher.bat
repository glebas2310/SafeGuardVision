@echo off
chcp 65001 > nul
cd /d "%~dp0"
echo ========================================================
echo                 Safe Guard Vision
echo ========================================================
if exist "SafeGuardVision.exe" (
    echo Запуск автономного SafeGuardVision.exe...
    start "" "SafeGuardVision.exe"
) else (
    echo Запуск через Python...
    python launcher.py
)

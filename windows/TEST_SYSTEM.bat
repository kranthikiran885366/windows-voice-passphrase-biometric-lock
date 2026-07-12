@echo off
REM SIVAJI Security System - System Diagnostics

setlocal enabledelayedexpansion

cd /d "%~dp0.."

echo.
echo ╔════════════════════════════════════════════════════════════════╗
echo ║                                                                ║
echo ║   SIVAJI SECURITY SYSTEM - DIAGNOSTICS                        ║
echo ║   System Health Check                                         ║
echo ║                                                                ║
echo ╚════════════════════════════════════════════════════════════════╝
echo.

REM Check Python
echo Checking Python installation...
python --version
if errorlevel 1 (
    echo ERROR: Python not found
    pause
    exit /b 1
)
echo ✓ Python OK
echo.

REM Run system test
echo Running system diagnostics...
echo.

python main.py --mode test

if errorlevel 0 (
    echo.
    echo ✓ All diagnostics passed!
    echo.
    echo System is ready for use.
    echo Run SETUP.bat to configure new user
    echo.
) else (
    echo.
    echo ✗ Diagnostics failed
    echo Check logs/security_main.log for details
    echo.
)

pause

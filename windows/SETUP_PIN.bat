@echo off
REM SIVAJI Security System - PIN Setup

setlocal enabledelayedexpansion

cd /d "%~dp0.."

echo.
echo ╔════════════════════════════════════════════════════════════════╗
echo ║                                                                ║
echo ║   SIVAJI SECURITY SYSTEM - PIN SETUP                          ║
echo ║   Configure Fallback Authentication                           ║
echo ║                                                                ║
echo ╚════════════════════════════════════════════════════════════════╝
echo.

REM Check Python
python --version >nul 2>&1
if errorlevel 1 (
    echo ERROR: Python not found
    pause
    exit /b 1
)

REM Get username
set /p username="Enter username: "

if "!username!"=="" (
    echo ERROR: Username required
    pause
    exit /b 1
)

echo.
echo Enter PIN code for user: !username!
echo PIN must be 6-12 digits
echo.

REM Run PIN setup
python main.py --mode setup-pin --username !username!

if errorlevel 0 (
    echo.
    echo ✓ PIN setup completed
    echo.
) else (
    echo.
    echo ✗ PIN setup failed
    echo.
)

pause

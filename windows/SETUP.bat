@echo off
REM SIVAJI Security System - Windows Setup
REM This script runs the interactive setup wizard

setlocal enabledelayedexpansion

cd /d "%~dp0.."

echo.
echo ╔════════════════════════════════════════════════════════════════╗
echo ║                                                                ║
echo ║   SIVAJI SECURITY SYSTEM - SETUP WIZARD                       ║
echo ║   Enterprise Voice Biometric Authentication                   ║
echo ║                                                                ║
echo ╚════════════════════════════════════════════════════════════════╝
echo.

REM Check if Python is installed
python --version >nul 2>&1
if errorlevel 1 (
    echo ERROR: Python is not installed or not in PATH
    echo.
    echo Please install Python 3.9+ from https://www.python.org/
    echo Make sure to check "Add Python to PATH" during installation
    echo.
    pause
    exit /b 1
)

REM Check if requirements are installed
echo Checking dependencies...
pip show cryptography >nul 2>&1
if errorlevel 1 (
    echo.
    echo Installing required dependencies...
    echo This may take a few minutes...
    echo.
    pip install -r requirements.txt
    if errorlevel 1 (
        echo ERROR: Failed to install dependencies
        pause
        exit /b 1
    )
)

REM Run setup wizard
echo.
echo Starting Setup Wizard...
echo.

python windows/setup_wizard.py

if errorlevel 1 (
    echo.
    echo Setup wizard exited with error
    pause
    exit /b 1
)

echo.
echo ✓ Setup completed successfully!
echo.
echo Next: Lock your computer (Windows + L) to test the system
echo.
pause

@echo off
REM SIVAJI Security System - Quick Unlock
REM Manual authentication without locking system

setlocal enabledelayedexpansion

cd /d "%~dp0.."

echo.
echo ╔════════════════════════════════════════════════════════════════╗
echo ║                                                                ║
echo ║   SIVAJI SECURITY SYSTEM - AUTHENTICATION                     ║
echo ║   Voice Biometric or PIN Code                                 ║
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

REM Run authentication
echo Initializing authentication...
echo.

python main.py --mode auth

if errorlevel 0 (
    echo.
    echo ✓ Authentication successful!
    echo.
    timeout /t 2
) else (
    echo.
    echo ✗ Authentication failed
    echo.
    pause
)

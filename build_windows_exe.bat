@echo off
REM Build the VoxLock desktop application with PyInstaller.
REM Run from the project root: build_windows_exe.bat

setlocal
python -m pip install -r requirements-dev.txt || goto :error
python -m PyInstaller --noconfirm --clean voxlock.spec || goto :error

set "ISCC=C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
if exist "%ISCC%" (
    "%ISCC%" installer\VoxLock.iss || goto :error
    echo Installer: dist\installer\VoxLock-1.0.0-setup.exe
) else (
    echo Inno Setup 6 not found; skipping installer build.
    echo Install it from https://jrsoftware.org/isinfo.php and re-run.
)

echo.
echo Build complete: dist\VoxLock\VoxLock.exe
echo Enroll first with:  python main.py enroll --user ^<name^>
echo Then install autostart from the app folder or with:
echo   python main.py install-autostart
exit /b 0

:error
echo Build failed.
exit /b 1

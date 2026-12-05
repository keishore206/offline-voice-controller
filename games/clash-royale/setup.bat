@echo off
cd /d %~dp0
where python >nul 2>nul
if errorlevel 1 (
  echo Python is not installed. Install Python 3.10+ from https://www.python.org/downloads/
  echo IMPORTANT: tick "Add python.exe to PATH" during install, then run setup.bat again.
  pause
  exit /b
)
if not exist tools\scrcpy-win64-v5.0.1\scrcpy.exe (
  echo Downloading scrcpy + adb...
  powershell -NoProfile -ExecutionPolicy Bypass -File get_tools.ps1
)
echo Installing Python packages...
python -m pip install --quiet -r requirements.txt
python check.py
pause

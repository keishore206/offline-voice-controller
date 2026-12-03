@echo off
rem Double-click to open the Offline Voice Assistant window.
rem Add --dry-run after --gui to try it without touching anything on the PC.
cd /d "%~dp0"
".venv\Scripts\python.exe" -m voice_controller --gui %*
if errorlevel 1 pause

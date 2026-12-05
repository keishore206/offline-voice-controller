@echo off
cd /d %~dp0
if "%1"=="cal" ( python calibrate.py points & pause & goto :eof )
if "%1"=="learn" ( python calibrate.py learn & pause & goto :eof )
if "%1"=="test" ( python calibrate.py test & pause & goto :eof )
if "%1"=="pair" ( python wireless.py & pause & goto :eof )
if "%1"=="usb" ( python wireless.py usb & pause & goto :eof )
echo Starting CR Voice Controller... (keep this window open)
if "%1"=="wifi" ( python main.py --wifi ) else ( python main.py %* )
if errorlevel 1 (
  echo.
  echo Something went wrong - read the message above, or send crash_log.txt
  pause
)

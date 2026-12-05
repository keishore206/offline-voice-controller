@echo off
rem Installs the CR Voice phone app over USB (or Wi-Fi if run.bat pair was used).
setlocal
set ADB=%~dp0..\tools\scrcpy-win64-v5.0.1\adb.exe
if not exist "%ADB%" for /r "%~dp0..\tools" %%f in (adb.exe) do set ADB=%%f
set APK=%~dp0CRVoice.apk
if not exist "%APK%" set APK=%~dp0app\build\outputs\apk\debug\app-debug.apk
"%ADB%" devices
echo Installing %APK% ...
"%ADB%" install -r "%APK%"
if errorlevel 1 (
  echo.
  echo Install failed. Plug in the phone, unlock it, allow USB debugging, then run this again.
  echo Or copy CRVoice.apk to the phone and open it there.
) else (
  echo Installed. Open "CR Voice" on the phone.
  "%ADB%" shell monkey -p com.crvoice.app 1 >nul 2>&1
)
pause

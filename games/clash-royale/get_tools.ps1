# Downloads scrcpy v5.0.1 (includes adb) into .\tools  -  run once:  powershell -ExecutionPolicy Bypass -File get_tools.ps1
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$tools = Join-Path $here "tools"
New-Item -ItemType Directory -Force $tools | Out-Null
$zip = Join-Path $tools "scrcpy.zip"
Write-Host "Downloading scrcpy v5.0.1 ..."
Invoke-WebRequest "https://github.com/Genymobile/scrcpy/releases/download/v5.0.1/scrcpy-win64-v5.0.1.zip" -OutFile $zip -UseBasicParsing
Expand-Archive $zip -DestinationPath $tools -Force
Remove-Item $zip
Write-Host "Done: $tools\scrcpy-win64-v5.0.1"

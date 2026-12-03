# Packages the assistant as a standalone Windows app in dist\VoiceController\
# Usage:  .\build.ps1        (run inside the project's virtual environment)
$ErrorActionPreference = "Stop"

python -m PyInstaller --noconfirm --clean --name VoiceController `
    --collect-all rapidocr_onnxruntime `
    --collect-all faster_whisper `
    --collect-all vosk `
    --collect-all kokoro_onnx `
    --collect-all espeakng_loader `
    --collect-all pycaw `
    --hidden-import websocket `
    --hidden-import send2trash `
    --icon assets\assistant.ico `
    --hidden-import pyttsx3.drivers.sapi5 `
    --console voice_controller\__main__.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }

$dist = "dist\VoiceController"
Copy-Item config.toml, contacts.json, README.md $dist -Force
if (Test-Path models) { Copy-Item models $dist -Recurse -Force }
if (Test-Path assets) { Copy-Item assets $dist -Recurse -Force }
New-Item -ItemType Directory -Force "$dist\drafts" | Out-Null

Compress-Archive -Path "$dist\*" -DestinationPath "dist\VoiceController-win64.zip" -Force
Write-Host "Built $dist\VoiceController.exe and dist\VoiceController-win64.zip"

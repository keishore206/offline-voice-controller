# One-click demo launcher.   Usage:  .\demo.ps1          (voice)
#                                    .\demo.ps1 --text   (type instead of speaking)
Set-Location $PSScriptRoot
$py = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"

Write-Host "1/3  Refreshing demo files (keeps 'yesterday's lab report' correct)..." -ForegroundColor Yellow
& $py scripts\make_demo_data.py | Out-Null

Write-Host "2/3  Loading the local AI model into memory (avoids a 17 s pause on camera)..." -ForegroundColor Yellow
& $py -c @'
import time
from voice_controller.config import load_config
from voice_controller.llm import LocalLLM
try:
    llm = LocalLLM(load_config())
    if not llm.available():
        raise RuntimeError("model not available")
    t = time.time()
    llm.rewrite("pull up my chemistry notes")   # loads the model AND caches the instruction prompt
    t2 = time.time()
    llm.rewrite("open my maths folder")
    print(f"     model ready (first call {t2 - t:.0f} s, now {time.time() - t2:.1f} s per command)")
except Exception as e:
    print("     Ollama not reachable - start the Ollama app; built-in commands still work.", e)
'@

Write-Host "3/3  Starting the assistant`n" -ForegroundColor Yellow
& $py -m voice_controller @args

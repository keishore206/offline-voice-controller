# Downloads what the demo-video tools need (only for recording/editing the demo, not for playing):
#   Kokoro TTS model (ONNX, ~330 MB) + voices, and the caption fonts (SIL Open Font License).
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$models = Join-Path $here "models"; $fonts = Join-Path $here "fonts"
New-Item -ItemType Directory -Force $models, $fonts | Out-Null
$base = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0"
foreach ($f in "voices-v1.0.bin", "kokoro-v1.0.onnx") {
    Write-Host "Downloading $f ..."
    Invoke-WebRequest "$base/$f" -OutFile (Join-Path $models $f) -UseBasicParsing
}
foreach ($u in "https://github.com/google/fonts/raw/main/ofl/poppins/Poppins-Black.ttf",
               "https://github.com/google/fonts/raw/main/ofl/poppins/Poppins-ExtraBold.ttf",
               "https://github.com/google/fonts/raw/main/ofl/bebasneue/BebasNeue-Regular.ttf") {
    Invoke-WebRequest $u -OutFile (Join-Path $fonts ($u.Split('/')[-1])) -UseBasicParsing
}
Write-Host "Done. Also run:  pip install kokoro-onnx soundfile   (and have ffmpeg on PATH)"

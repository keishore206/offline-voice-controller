# Installs shortcuts for the Offline Voice Assistant (no console window, with its own icon).
#
#   .\install.ps1              Start-menu + Desktop shortcuts
#   .\install.ps1 -Startup     ... and start it automatically when you sign in to Windows
#   .\install.ps1 -Uninstall   remove all shortcuts (your files and settings stay)
#
# Search "Offline Voice Assistant" in the Start menu, or right-click the running app's taskbar
# button -> "Pin to taskbar".
param([switch]$Startup, [switch]$Uninstall)
$ErrorActionPreference = "Stop"

$root = $PSScriptRoot
$name = "Offline Voice Assistant"
$pythonw = Join-Path $root ".venv\Scripts\pythonw.exe"
$icon = Join-Path $root "assets\assistant.ico"
$places = @{
    "Start menu" = Join-Path ([Environment]::GetFolderPath("Programs")) "$name.lnk"
    "Desktop"    = Join-Path ([Environment]::GetFolderPath("Desktop")) "$name.lnk"
    "Startup"    = Join-Path ([Environment]::GetFolderPath("Startup")) "$name.lnk"
}

if ($Uninstall) {
    foreach ($p in $places.GetEnumerator()) {
        if (Test-Path $p.Value) { Remove-Item $p.Value -Confirm:$false; Write-Host "removed $($p.Key) shortcut" }
    }
    return
}

if (-not (Test-Path $pythonw)) { throw "Python environment not found at $pythonw - set it up first (see README)." }
if (-not (Test-Path $icon)) { & (Join-Path $root ".venv\Scripts\python.exe") (Join-Path $root "scripts\make_icon.py") }

$shell = New-Object -ComObject WScript.Shell
$targets = @("Start menu", "Desktop")
if ($Startup) { $targets += "Startup" }
foreach ($where in $targets) {
    $lnk = $shell.CreateShortcut($places[$where])
    $lnk.TargetPath = $pythonw
    $lnk.Arguments = "-m voice_controller --gui"
    $lnk.WorkingDirectory = $root
    $lnk.IconLocation = "$icon,0"
    $lnk.Description = "Talk or type a task; it shows the workflow and asks before doing it"
    $lnk.Save()
    Write-Host "created $where shortcut: $($places[$where])"
}
if (-not $Startup -and (Test-Path $places["Startup"])) {
    Remove-Item $places["Startup"] -Confirm:$false
    Write-Host "removed the start-with-Windows shortcut"
}
Write-Host "`nDone. Open '$name' from the Start menu or the Desktop. Logs: $root\logs\assistant.log"

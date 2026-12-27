# Locomo Agent OS v12.5 -- Windows PowerShell Installer & Updater Launcher
$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$SetupPy = Join-Path $ScriptDir "scripts\setup_os.py"

if (Get-Command python -ErrorAction SilentlyContinue) {
    & python $SetupPy @args
    exit $LASTEXITCODE
} elseif (Get-Command py -ErrorAction SilentlyContinue) {
    & py -3 $SetupPy @args
    exit $LASTEXITCODE
} else {
    Write-Error "[locomo-setup][ERROR] Python 3.8+ tidak ditemukan di PATH. Install Python 3 terlebih dahulu."
    exit 1
}

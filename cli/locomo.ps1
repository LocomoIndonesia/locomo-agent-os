# Locomo Agent OS v12.5 -- Windows PowerShell CLI Wrapper (Mirror Bridge -> WSL2 SSoT)
param(
    [Parameter(ValueFromRemainingArguments=$true)]
    $RemainingArgs
)

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$pythonScript = Join-Path $scriptDir "locomo.py"
$bridgeConfig = Join-Path (Split-Path -Parent $scriptDir) "mirror-bridge.json"

if (Get-Command python -ErrorAction SilentlyContinue) {
    & python $pythonScript @RemainingArgs
    exit $LASTEXITCODE
}

if (Test-Path $bridgeConfig) {
    try {
        $cfg = Get-Content $bridgeConfig -Raw | ConvertFrom-Json
        $distro = if ($cfg.wsl_distro) { $cfg.wsl_distro } else { "Ubuntu" }
        $wslCli = if ($cfg.wsl_home) { "$($cfg.wsl_home)/cli/locomo" } else { "~/.locomo.agent/cli/locomo" }
        & wsl -d $distro -- $wslCli @RemainingArgs
        exit $LASTEXITCODE
    } catch {
        # fall through to default WSL fallback
    }
}

& wsl -d Ubuntu -- bash -lc 'python3 "$HOME/.locomo.agent/cli/locomo.py" "$@"' -- @RemainingArgs
exit $LASTEXITCODE

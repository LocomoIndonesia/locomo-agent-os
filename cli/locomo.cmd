@echo off
REM Locomo Agent OS v12.5 -- Windows CLI Wrapper (local Python or dynamic WSL2 SSoT fallback)
setlocal enabledelayedexpansion
where python >nul 2>&1
if %ERRORLEVEL%==0 (
    python "%~dp0locomo.py" %*
    exit /b %ERRORLEVEL%
)
set "WSL_DISTRO=Ubuntu"
if exist "%~dp0..\mirror-bridge.json" (
    for /f "usebackq delims=" %%D in (`powershell -NoProfile -Command "(Get-Content '%~dp0..\mirror-bridge.json' -Raw | ConvertFrom-Json).wsl_distro"`) do (
        if not "%%D"=="" set "WSL_DISTRO=%%D"
    )
)
wsl -d "!WSL_DISTRO!" -- bash -lc "python3 \"$HOME/.locomo.agent/cli/locomo.py\" %*"

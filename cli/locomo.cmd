@echo off
REM Locomo Agent OS v12.5 -- Windows CLI Wrapper (local Python or WSL2 SSoT fallback)
where python >nul 2>&1
if %ERRORLEVEL%==0 (
    python "%~dp0locomo.py" %*
    exit /b %ERRORLEVEL%
)
wsl -d Ubuntu -- bash -lc "python3 \"$HOME/.locomo.agent/cli/locomo.py\" %*"

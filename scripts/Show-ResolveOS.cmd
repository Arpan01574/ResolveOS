@echo off
setlocal
cd /d "%~dp0.." || exit /b 1
if not exist ".venv\Scripts\python.exe" (
    echo Set up ResolveOS first. See docs\guides\INSTALLATION.md.
    pause
    exit /b 1
)
echo Opening the synthetic Studio in a private Chrome window...
echo Keep this window open until you finish presenting.
set PYTHONDONTWRITEBYTECODE=1
".venv\Scripts\python.exe" -u -m evaluation_fixtures.ui.showcase
if errorlevel 1 (
    echo Check Docker Desktop, the existing Studio database and Google Chrome.
    echo For setup instructions see docs\guides\INSTALLATION.md.
    pause
    exit /b 1
)

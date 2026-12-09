@echo off
rem Run from source on Windows (browser UI, no desktop shell): creates .venv,
rem installs dependencies and opens the management page. On first run the page
rem asks where to keep environment data and the browser kernel.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  py -3 -m venv .venv 2>nul || python -m venv .venv
)
fc /b requirements.txt ".venv\.deps-installed" >nul 2>&1
if errorlevel 1 (
  ".venv\Scripts\python.exe" -m pip install -q --upgrade pip
  ".venv\Scripts\python.exe" -m pip install -q -r requirements.txt || goto :error
  copy /y requirements.txt ".venv\.deps-installed" >nul
)
".venv\Scripts\python.exe" -m fbrowser %*
goto :eof
:error
echo Failed to install dependencies. Check your network and Python version (3.10+ required).
pause

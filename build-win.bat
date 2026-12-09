@echo off
rem Build the Windows desktop app: installer (NSIS) and portable zip.
rem Needs Python 3.12 and Node.js 18+ on this machine. Output: desktop\dist\
setlocal
cd /d "%~dp0"

where npm >nul 2>&1 || (echo Node.js is required: https://nodejs.org & goto :error)

echo [1/4] Python environment
if not exist ".venv\Scripts\python.exe" (
  py -3.12 -m venv .venv 2>nul || python -m venv .venv || goto :error
)
".venv\Scripts\python.exe" -m pip install -q --upgrade pip || goto :error
".venv\Scripts\python.exe" -m pip install -q -r requirements.txt || goto :error
copy /y requirements.txt ".venv\.deps-installed" >nul

echo [2/4] Management UI
pushd web
call npm install --no-audit --no-fund || (popd & goto :error)
call npm run build || (popd & goto :error)
popd

echo [3/4] Private Python runtime
".venv\Scripts\python.exe" desktop\scripts\build_runtime.py --target win-x64 || goto :error

echo [4/4] Desktop app
pushd desktop
call npm install --no-audit --no-fund || (popd & goto :error)
call npx electron-builder --win --x64 || (popd & goto :error)
popd

echo.
echo Done. Installer and portable zip are in desktop\dist\
explorer desktop\dist
goto :eof

:error
echo.
echo Build failed, see the messages above.
pause
exit /b 1

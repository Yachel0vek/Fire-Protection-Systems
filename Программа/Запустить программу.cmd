@echo off
setlocal
pushd "%~dp0" || exit /b 1

if not exist ".venv\Scripts\python.exe" (
    echo Python environment is missing. See README.md for setup.
    pause
    popd
    exit /b 1
)

".venv\Scripts\python.exe" "main.py"
set "result=%errorlevel%"
if not "%result%"=="0" (
    echo Application exited with code %result%.
    pause
)
popd
exit /b %result%

@echo off
setlocal
pushd "%~dp0" || exit /b 1
if not exist ".venv\Scripts\python.exe" (
  py -3.12 -m venv .venv || goto failed
)
".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto failed
if not exist config.ini copy /-y config.example.ini config.ini || goto failed
echo Ready. Set MySQL credentials in config.ini.
pause
popd
exit /b 0
:failed
echo Setup failed. Check Python 3.12 and network access.
pause
popd
exit /b 1

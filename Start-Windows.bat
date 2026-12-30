@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" goto install
where py >nul 2>nul
if errorlevel 1 goto pythononly
py -3.12 -m venv .venv
if not errorlevel 1 goto install
py -3 -m venv .venv
if not errorlevel 1 goto install
:pythononly
python -m venv .venv
if errorlevel 1 goto fail
:install
if exist ".venv\ready" goto start
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto fail
echo Installed>".venv\ready"
:start
if exist ".env" goto run
".venv\Scripts\python.exe" setup_local.py
if errorlevel 1 goto fail
start "" notepad.exe "%CD%\.env"
:run
echo Open http://127.0.0.1:5000 and sign in with DASHBOARD_PASSWORD from .env
".venv\Scripts\python.exe" app.py
if errorlevel 1 goto fail
exit /b
:fail
echo Setup or startup failed. Check the error above. Use 64-bit Python 3.12.
pause

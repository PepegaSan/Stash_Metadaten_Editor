@echo off
setlocal
cd /d "%~dp0"

echo [1/4] Checking Python...
python --version >nul 2>&1
if errorlevel 1 (
  echo Python was not found. Please install Python 3.
  pause
  exit /b 1
)

set "USE_VENV="
echo.
set /p USE_VENV=Do you want to use a virtual environment (.venv)? [Y/N]: 
if /I "%USE_VENV%"=="Y" goto use_venv
if /I "%USE_VENV%"=="N" goto no_venv
echo Invalid choice. Please run install.bat again and enter Y or N.
pause
exit /b 1

:use_venv
if not exist ".venv" (
  echo [2/4] Creating virtual environment...
  python -m venv .venv
)
call ".venv\Scripts\activate.bat"
goto pip_prompt

:no_venv
echo [2/4] Using global Python environment.

:pip_prompt
set "UPGRADE_PIP="
echo.
set /p UPGRADE_PIP=Do you want to upgrade pip before installing requirements? [Y/N]: 
if /I "%UPGRADE_PIP%"=="Y" goto install_step
if /I "%UPGRADE_PIP%"=="N" goto install_step
echo Invalid choice. Please run install.bat again and enter Y or N.
pause
exit /b 1

:install_step
echo [3/4] Installing dependencies...
if /I "%UPGRADE_PIP%"=="Y" (
  python -m pip install --upgrade pip
)
pip install -r requirements.txt

:install_done
echo.
echo [4/4] Setup finished.
echo Start the app with start.bat
pause

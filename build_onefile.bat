@echo off
setlocal
cd /d "%~dp0"

echo [1/5] Checking Python...
python --version >nul 2>&1
if errorlevel 1 (
  echo Python not found. Please install Python 3 first.
  pause
  exit /b 1
)

set "PY=python"
if exist ".venv\Scripts\python.exe" (
  set "PY=.venv\Scripts\python.exe"
)

echo [2/5] Installing/Updating PyInstaller...
"%PY%" -m pip install --upgrade pyinstaller
if errorlevel 1 (
  echo Failed to install PyInstaller.
  pause
  exit /b 1
)

echo [3/5] Cleaning old build output...
if exist "build" rmdir /s /q "build"
if exist "dist" rmdir /s /q "dist"
if exist "stash_scene_marker_editor.spec" del /q "stash_scene_marker_editor.spec"

echo [4/5] Building onefile executable...
"%PY%" -m PyInstaller --noconfirm --onefile --windowed --name "stash_scene_marker_editor" app.py
if errorlevel 1 (
  echo Build failed.
  pause
  exit /b 1
)

echo [5/5] Copying helper scripts next to EXE...
if exist "backup_stash.bat" copy /y "backup_stash.bat" "dist\backup_stash.bat" >nul

echo.
echo Build completed.
echo EXE: dist\stash_scene_marker_editor.exe
echo Backup helper: dist\backup_stash.bat
echo.
echo Note: Keep backup_stash.bat next to the EXE so the in-app backup button works.
pause
exit /b 0

@echo off
setlocal EnableExtensions
cd /d "%~dp0"

echo [1/6] Resolving Python...
set "PY_EXE="
set "PY_ARGS="

if exist ".venv\Scripts\python.exe" (
  set "PY_EXE=%CD%\.venv\Scripts\python.exe"
  goto have_python
)

where python >nul 2>&1
if not errorlevel 1 (
  set "PY_EXE=python"
  goto have_python
)

where py >nul 2>&1
if not errorlevel 1 (
  set "PY_EXE=py"
  set "PY_ARGS=-3"
  goto have_python
)

echo No Python found. Install Python 3.10+ or create .venv (run install.bat).
pause
exit /b 1

:have_python
echo Using: "%PY_EXE%" %PY_ARGS%
echo.

echo [2/6] Installing dependencies from requirements.txt...
"%PY_EXE%" %PY_ARGS% -m pip install -q -r requirements.txt
if errorlevel 1 (
  echo pip install -r requirements.txt failed.
  pause
  exit /b 1
)

echo [3/6] PyInstaller...
"%PY_EXE%" %PY_ARGS% -m pip install -q --upgrade pyinstaller
if errorlevel 1 (
  echo Failed to install PyInstaller.
  pause
  exit /b 1
)

echo [4/6] Cleaning old build output...
if exist "build" rmdir /s /q "build"
if exist "dist" rmdir /s /q "dist"

echo [5/6] Building onefile executable (windowed, spec in packages\)...
"%PY_EXE%" %PY_ARGS% -m PyInstaller --noconfirm "packages\stash_scene_marker_editor_onefile.spec"
if errorlevel 1 (
  echo Build failed.
  pause
  exit /b 1
)

echo [6/6] Copying helper scripts next to EXE...
if exist "backup_stash.bat" copy /y "backup_stash.bat" "dist\backup_stash.bat" >nul

echo.
echo Build completed.
echo EXE: dist\stash_scene_marker_editor.exe
echo Spec: packages\stash_scene_marker_editor_onefile.spec
echo Backup helper: dist\backup_stash.bat
echo.
echo Note: Keep backup_stash.bat next to the EXE so the in-app backup button works.
pause
exit /b 0

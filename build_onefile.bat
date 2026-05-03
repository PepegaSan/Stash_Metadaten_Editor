@echo off
setlocal EnableExtensions EnableDelayedExpansion
cd /d "%~dp0"
title Build stash_scene_marker_editor (one-file)

set "PY=python"
"%PY%" --version >nul 2>&1
if errorlevel 1 (
  set "PY=py"
  "%PY%" -3 --version >nul 2>&1
  if errorlevel 1 (
    echo ERROR: Python not found. Install Python 3.10+ or use install.bat first.
    pause
    exit /b 1
  )
  set "PY_ARGS=-3"
) else (
  set "PY_ARGS="
)

echo [1/3] Dependencies + PyInstaller...
"%PY%" %PY_ARGS% -m pip install -q -r requirements.txt
if errorlevel 1 exit /b 1
"%PY%" %PY_ARGS% -m pip install -q -U pyinstaller
if errorlevel 1 exit /b 1

echo [2/3] Clean build/dist...
if exist build rmdir /s /q build
if exist dist rmdir /s /q dist

echo [3/3] PyInstaller...
"%PY%" %PY_ARGS% -m PyInstaller packages\stash_scene_marker_editor_onefile.spec
if errorlevel 1 (
  echo Build failed.
  pause
  exit /b 1
)

if exist dist\stash_scene_marker_editor.exe (
  echo OK: dist\stash_scene_marker_editor.exe
  if exist backup_stash.bat copy /y backup_stash.bat dist\backup_stash.bat >nul
) else (
  echo WARNING: Expected exe not found under dist\
)

pause
exit /b 0

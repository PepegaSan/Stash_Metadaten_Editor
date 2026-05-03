@echo off
setlocal EnableExtensions EnableDelayedExpansion
cd /d "%~dp0"
title Build stash_scene_marker_editor (one-file)

echo Build uses packages\pyinstaller_launch.py — skips PE timestamp/checksum on Windows so
echo Defender is less likely to lock the exe during the build. To use stock PyInstaller instead:
echo   set PYINSTALLER_SKIP_WIN_PE_FIX=0
echo.
echo PyInstaller writes the finished EXE under %%TEMP%% first, then copies into dist\.
echo If copy/scan steps fail, see README ^(AV exclusions, quarantine^).
echo.

rem Release locks from a previous run / Explorer / AV
taskkill /F /IM stash_scene_marker_editor.exe >nul 2>&1
timeout /t 3 /nobreak >nul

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

echo [2/3] Clean local output...
if exist build rmdir /s /q build
if exist dist rmdir /s /q dist
mkdir build 2>nul
mkdir dist 2>nul

set "EXE_NAME=stash_scene_marker_editor.exe"
set "PYI_DIST=%TEMP%\pyi_stash_marker_dist_%RANDOM%"
mkdir "!PYI_DIST!" 2>nul
set "BUILT_EXE=!PYI_DIST!\!EXE_NAME!"
set "FINAL_EXE=%~dp0dist\!EXE_NAME!"

echo [3/3] PyInstaller — dist under %%TEMP%% ^(!PYI_DIST!^), work build\...
"%PY%" %PY_ARGS% packages\pyinstaller_launch.py --noconfirm --workpath "%~dp0build" --distpath "!PYI_DIST!" packages\stash_scene_marker_editor_onefile.spec
if errorlevel 1 (
  echo Build failed.
  rmdir /s /q "!PYI_DIST!" 2>nul
  pause
  exit /b 1
)

if not exist "!BUILT_EXE!" (
  echo ERROR: Expected exe not found in temp dist:
  echo !BUILT_EXE!
  rmdir /s /q "!PYI_DIST!" 2>nul
  pause
  exit /b 1
)

rem Prepare local dist\ (Explorer / indexer sometimes keep a handle on a previous exe)
attrib -r "!FINAL_EXE!" >nul 2>&1
del /f /q "!FINAL_EXE!" >nul 2>&1
timeout /t 2 /nobreak >nul

robocopy "!PYI_DIST!" "%~dp0dist" "!EXE_NAME!" /IS /IT /R:15 /W:2 /NFL /NDL /NJH /NJS /NP
set "RC=!ERRORLEVEL!"
if !RC! GEQ 8 (
  echo ERROR: Could not copy exe into dist\ ^(robocopy exit !RC!^).
  echo Source:  !BUILT_EXE!
  echo Target:  !FINAL_EXE!
  echo If your AV quarantined files, restore them or add exclusions — see README.
  echo Temp folder kept: !PYI_DIST!
  pause
  exit /b 1
)
if not exist "!FINAL_EXE!" (
  echo ERROR: dist\!EXE_NAME! missing after copy ^(robocopy reported !RC!^).
  echo Temp folder kept: !PYI_DIST!
  pause
  exit /b 1
)

del /f /q "!BUILT_EXE!" >nul 2>&1
rmdir /s /q "!PYI_DIST!" 2>nul

echo OK: dist\!EXE_NAME!
if exist backup_stash.bat copy /y backup_stash.bat dist\backup_stash.bat >nul

pause
exit /b 0

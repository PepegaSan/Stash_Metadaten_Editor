@echo off
setlocal EnableExtensions EnableDelayedExpansion
cd /d "%~dp0"

rem Timestamp without nested quotes (avoids cmd / for /f parse errors)
for /f "delims=" %%I in ('powershell -NoProfile -ExecutionPolicy Bypass -Command "(Get-Date).ToString('yyyy-MM-dd_HH-mm-ss')"') do set "TS=%%I"
if not defined TS (
  echo ERROR: Could not build timestamp. Is PowerShell available?
  pause
  exit /b 1
)

set "BACKUP_ROOT=%~dp0backups"
set "WORK_DIR=%BACKUP_ROOT%\stash_backup_%TS%"
set "ZIP_FILE=%BACKUP_ROOT%\stash_backup_%TS%.zip"
set "LAST_PATH_FILE=%~dp0backup_stash_last_path.txt"

if not exist "%BACKUP_ROOT%" mkdir "%BACKUP_ROOT%"

echo.
echo ==== Stash Backup Tool ====
echo This script creates a timestamped ZIP in:
echo %BACKUP_ROOT%
echo.

set "DEFAULT_STASH_DIR="
if exist "%LAST_PATH_FILE%" (
  for /f "usebackq delims=" %%A in ("%LAST_PATH_FILE%") do set "DEFAULT_STASH_DIR=%%A"
)

if defined DEFAULT_STASH_DIR (
  echo Last used path: !DEFAULT_STASH_DIR!
  set /p "STASH_DIR_INPUT=Stash data directory - press Enter to reuse last path, or type a new one: "
  if "!STASH_DIR_INPUT!"=="" (
    set "STASH_DIR=!DEFAULT_STASH_DIR!"
  ) else (
    set "STASH_DIR=!STASH_DIR_INPUT!"
  )
) else (
  set /p "STASH_DIR=Enter Stash data directory e.g. C:\Users\YOU\.stash: "
)

if "!STASH_DIR!"=="" (
  echo No path entered. Aborting.
  pause
  exit /b 1
)

if not exist "!STASH_DIR!" (
  echo Directory not found:
  echo !STASH_DIR!
  pause
  exit /b 1
)

>"%LAST_PATH_FILE%" echo !STASH_DIR!

set "DB_FILE="
if exist "!STASH_DIR!\stash-go.sqlite" set "DB_FILE=!STASH_DIR!\stash-go.sqlite"
if not defined DB_FILE (
  for %%F in ("!STASH_DIR!\*.sqlite") do (
    if not defined DB_FILE set "DB_FILE=%%~fF"
  )
)

if not defined DB_FILE (
  echo No SQLite file found. Please verify the path.
  pause
  exit /b 1
)

echo.
echo Found DB:
echo !DB_FILE!
echo.
rem Do not use double quotes inside set /p prompt text (breaks cmd parsing)
set /p "INCLUDE_GENERATED=Include generated folder in backup? [Y/N]: "
if /I "!INCLUDE_GENERATED!"=="Y" goto include_ok
if /I "!INCLUDE_GENERATED!"=="N" goto include_ok
echo Invalid input. Please rerun and enter Y or N.
pause
exit /b 1

:include_ok
echo.
echo Important: stop Stash first for a consistent backup.
set /p "CONTINUE=Continue with backup? [Y/N]: "
if /I "!CONTINUE!"=="Y" goto start_backup
echo Cancelled.
pause
exit /b 0

:start_backup
if exist "%WORK_DIR%" rmdir /s /q "%WORK_DIR%"
mkdir "%WORK_DIR%" 2>nul
if not exist "%WORK_DIR%" (
  echo ERROR: Could not create work folder:
  echo %WORK_DIR%
  pause
  exit /b 1
)

echo [1/4] Copying database...
for %%N in ("!DB_FILE!") do set "DB_BASENAME=%%~nxN"
copy /y "!DB_FILE!" "%WORK_DIR%\" >nul
if errorlevel 1 (
  echo ERROR: Failed to copy database.
  pause
  exit /b 1
)
if not exist "!WORK_DIR!\!DB_BASENAME!" (
  echo ERROR: Database file is not in the work folder after copy:
  echo   expected: !WORK_DIR!\!DB_BASENAME!
  echo   source was: !DB_FILE!
  echo Close Stash if the database is locked, then retry.
  pause
  exit /b 1
)

if exist "!STASH_DIR!\blobs" (
  echo [2/4] Copying blobs...
  robocopy "!STASH_DIR!\blobs" "%WORK_DIR%\blobs" /E /NFL /NDL /NJH /NJS /NC /NS >nul
)

if exist "!STASH_DIR!\metadata" (
  echo [3/4] Copying metadata...
  robocopy "!STASH_DIR!\metadata" "%WORK_DIR%\metadata" /E /NFL /NDL /NJH /NJS /NC /NS >nul
) else (
  echo [3/4] metadata not found - skipped.
)

if /I "!INCLUDE_GENERATED!"=="Y" (
  if exist "!STASH_DIR!\generated" (
    echo [4/4] Copying generated...
    robocopy "!STASH_DIR!\generated" "%WORK_DIR%\generated" /E /NFL /NDL /NJH /NJS /NC /NS >nul
  ) else (
    echo [4/4] generated not found - skipped.
  )
) else (
  echo [4/4] generated skipped.
)

echo.
echo Creating ZIP...
set "PS_WORK=%WORK_DIR%"
set "PS_ZIP=%ZIP_FILE%"
powershell -NoProfile -ExecutionPolicy Bypass -Command "& { $ErrorActionPreference='Stop'; $work=[IO.Path]::GetFullPath($env:PS_WORK); $zip=[IO.Path]::GetFullPath($env:PS_ZIP); if(-not(Test-Path -LiteralPath $work)){ Write-Host 'Work folder missing:' $work; exit 1 }; Add-Type -AssemblyName System.IO.Compression.FileSystem; if(Test-Path -LiteralPath $zip){ Remove-Item -LiteralPath $zip -Force }; try { [System.IO.Compression.ZipFile]::CreateFromDirectory($work,$zip,[System.IO.Compression.CompressionLevel]::Optimal,$false) } catch { Write-Host $_.Exception.Message; exit 1 }; if(-not(Test-Path -LiteralPath $zip)){ Write-Host 'ZIP not created.'; exit 1 }; $len=(Get-Item -LiteralPath $zip).Length; if($len -lt 64){ Write-Host 'ZIP too small, archive likely failed.'; exit 1 }; exit 0 }"
if errorlevel 1 (
  echo.
  echo ERROR: Creating the ZIP failed ^(see PowerShell message above^).
  echo Work folder was NOT removed so you can inspect:
  echo !WORK_DIR!
  pause
  exit /b 1
)
if not exist "!ZIP_FILE!" (
  echo ERROR: ZIP file missing after PowerShell step.
  pause
  exit /b 1
)

echo Cleaning temporary files...
rmdir /s /q "!WORK_DIR!" 2>nul

echo.
echo Backup created successfully:
echo !ZIP_FILE!
echo.
pause
exit /b 0

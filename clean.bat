@echo off
setlocal EnableExtensions

cd /d "%~dp0"

echo ============================================
echo   LoomCode - Clean Workspace
echo ============================================
echo.

if exist "%~dp0build" (
  echo Removing build\...
  rmdir /s /q "%~dp0build"
)

if exist "%~dp0loomcode.exe" (
  echo Removing loomcode.exe...
  del /f /q "%~dp0loomcode.exe"
  if exist "%~dp0loomcode.exe" (
    echo [WARN] Could not remove loomcode.exe ^(close running loomcode.exe first^).
  )
)

if exist "%~dp0.certs" (
  echo Removing .certs\...
  rmdir /s /q "%~dp0.certs"
)

if exist "%~dp0tmp" (
  echo Removing tmp\...
  rmdir /s /q "%~dp0tmp"
)

for /d /r "%~dp0" %%d in (__pycache__) do (
  if exist "%%d" rmdir /s /q "%%d"
)

del /q "%~dp0*.log" 2>nul
del /q "%~dp0*.tmp" 2>nul

set "CLEAN_ALL=n"
if /i "%~1"=="--all" set "CLEAN_ALL=y"
if /i "%~1"=="-a" set "CLEAN_ALL=y"

if /i not "%CLEAN_ALL%"=="y" (
  set /p "CLEAN_ALL=Also remove .venv? (y/N): "
)

if /i "%CLEAN_ALL%"=="y" (
  if exist "%~dp0.venv" (
    echo Removing .venv\...
    rmdir /s /q "%~dp0.venv"
  )
)

echo.
echo Clean complete.

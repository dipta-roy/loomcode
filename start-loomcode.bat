@echo off
setlocal EnableExtensions

cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
  echo [ERROR] Python 3 is not installed or not in PATH.
  pause
  exit /b 1
)

if not exist "%~dp0.venv\Scripts\activate.bat" (
  echo Creating Python virtual environment in "%~dp0.venv"...
  python -m venv "%~dp0.venv"
  if errorlevel 1 (
    echo [ERROR] Failed to create .venv.
    pause
    exit /b 1
  )
)

call "%~dp0.venv\Scripts\activate.bat"
if errorlevel 1 (
  echo [ERROR] Failed to activate .venv.
  pause
  exit /b 1
)

python -c "import fastapi, uvicorn, watchdog, cryptography, winpty" >nul 2>nul
if errorlevel 1 (
  echo Installing Python dependencies from requirements.txt...
  pip install -r "%~dp0requirements.txt"
  if errorlevel 1 (
    echo [ERROR] pip install failed.
    pause
    exit /b 1
  )
)

if "%~1"=="" (
  python "%~dp0loomcode_cli.py" --ui
) else (
  python "%~dp0loomcode_cli.py" %*
)

if errorlevel 1 (
  echo.
  echo Server exited with an error.
  pause
)

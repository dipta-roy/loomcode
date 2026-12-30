@echo off
setlocal EnableExtensions
cd /d "%~dp0"

if not exist "%~dp0.venv\Scripts\activate.bat" (
  echo Creating Python virtual environment in "%~dp0.venv"...
  python -m venv "%~dp0.venv"
  if errorlevel 1 exit /b 1
)

call "%~dp0.venv\Scripts\activate.bat"
python -c "import fastapi, uvicorn, watchdog, cryptography, winpty" >nul 2>nul
if errorlevel 1 pip install -r "%~dp0requirements.txt"

python "%~dp0build_dist.py"
if errorlevel 1 (
  echo [ERROR] Build failed.
  pause
  exit /b 1
)
pause

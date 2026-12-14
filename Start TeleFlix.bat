@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\uvicorn.exe" (
    echo Virtual environment not found. Running installer...
    powershell -ExecutionPolicy Bypass -File "%~dp0install.ps1"
    exit /b
)
start "" http://127.0.0.1:8000
".venv\Scripts\uvicorn.exe" app.main:app --host 0.0.0.0 --port 8000

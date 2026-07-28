@echo off
REM Convenience launcher for the Twilio + Gemini calling agent (Windows).
REM Activates the venv and runs the main script.

cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] .venv not found. Run:  python -m venv .venv ^&^& .venv\Scripts\activate ^&^& pip install -r requirements.txt
    exit /b 1
)
call ".venv\Scripts\activate.bat"
python twilio_caller.py %*

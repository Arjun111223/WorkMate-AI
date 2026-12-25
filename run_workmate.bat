@echo off
rem Starts WorkMate AI using the project's virtual environment (no console window).
cd /d "%~dp0"
if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" Ai1.py
) else (
    echo Virtual environment not found. Create it with:
    echo     python -m venv .venv
    echo     .venv\Scripts\python.exe -m pip install -r requirements.txt
    pause
)

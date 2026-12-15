@echo off
title Inscrona - Autonomous Academic Grading Workstation
color 0F
cls
echo ======================================================================
echo           INSCRONA AUTONOMOUS ACADEMIC GRADING WORKSTATION
echo ======================================================================
echo.
echo  [1/3] Checking Python virtual environment...
if exist ".\.venv\Scripts\python.exe" (
    set "PYTHON_EXE=.\.venv\Scripts\python.exe"
    echo        Found local virtualenv (.venv)
) else (
    set "PYTHON_EXE=python"
    echo        Using system Python
)

echo.
echo  [2/3] Initializing Inscrona Server on http://localhost:8000 ...
echo        (Press Ctrl+C in this window to stop the server when finished)
echo.

start "" http://localhost:8000

echo  [3/3] Launching Web Browser Workstation...
"%PYTHON_EXE%" -m uvicorn main:app --host 0.0.0.0 --port 8000
pause

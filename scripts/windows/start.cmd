@echo off
rem Start SyncScreen on this PC. The first run creates a Python environment
rem next to this script and installs SyncScreen in it.
setlocal
set "ROOT=%~dp0..\.."
set "VENV=%ROOT%\.venv"

if not exist "%VENV%\Scripts\python.exe" (
    echo Creating the Python environment, this happens only once.
    py -3.11 -m venv "%VENV%" 2>nul || python -m venv "%VENV%"
    if errorlevel 1 (
        echo Python 3.10 or later is needed: https://www.python.org/downloads/
        pause
        exit /b 1
    )
    "%VENV%\Scripts\python.exe" -m pip install --upgrade pip
    "%VENV%\Scripts\python.exe" -m pip install -e "%ROOT%[ffmpeg,lsl]"
)

"%VENV%\Scripts\python.exe" -m syncscreen %*
if errorlevel 1 pause
endlocal

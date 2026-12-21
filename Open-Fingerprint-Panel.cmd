@echo off
setlocal
set "fingerprint_python=%~dp0.venv\Scripts\pythonw.exe"
if not exist "%fingerprint_python%" (
    echo The fingerprint tool environment is missing. See README.md.
    pause
    exit /b 1
)
start "" "%fingerprint_python%" "%~dp0fingerprint_panel.py"

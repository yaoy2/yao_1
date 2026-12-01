@echo off
setlocal
set "finderData=%DRIVE_FINDER_DATA_DIR%"
if not defined finderData set "finderData=%~dp0..\..\outputs\drive-finder"
set "finderPython=%finderData%\.venv\Scripts\pythonw.exe"
if exist "%finderPython%" goto launch
where pythonw.exe >nul 2>&1
if errorlevel 1 (
  echo Python for Windows is required. See the Drive Finder README.
  pause
  exit /b 1
)
set "finderPython=pythonw.exe"
:launch
start "" "%finderPython%" "%~dp0drive_finder_ui.py" %*

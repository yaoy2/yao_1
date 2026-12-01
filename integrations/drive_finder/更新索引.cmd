@echo off
setlocal
chcp 65001 >nul
set "finderData=%DRIVE_FINDER_DATA_DIR%"
if not defined finderData set "finderData=%~dp0..\..\outputs\drive-finder"
set "finderPython=%finderData%\.venv\Scripts\python.exe"
if not exist "%finderPython%" set "finderPython=python.exe"
if defined DRIVE_FINDER_ROOT goto refresh
if exist "%finderData%\index.db" goto refresh
if not "%~1"=="" goto refresh
set /p "DRIVE_FINDER_ROOT=请输入需要索引的原件目录，然后按 Enter。 "
:refresh
"%finderPython%" -X utf8 -u "%~dp0drive_finder.py" refresh %*
if errorlevel 1 (
    echo 更新未完成。上方保留了出错位置，可以再次运行以接续。
) else (
    echo 索引已更新，可以关闭此窗口。
)
pause

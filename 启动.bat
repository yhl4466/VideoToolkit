@echo off
setlocal
cd /d "%~dp0"
if exist "%~dp0FrameFlow\FrameFlow.exe" (
    start "" "%~dp0FrameFlow\FrameFlow.exe" %*
    exit /b 0
)
if exist "%~dp0FrameFlow.exe" (
    start "" "%~dp0FrameFlow.exe" %*
    exit /b 0
)
where pythonw >nul 2>nul
if errorlevel 1 (
    echo FrameFlow was not found. Please keep the FrameFlow folder next to this file,
    echo or install Python 3.10+ and add it to PATH.
    pause
    exit /b 1
)
start "" pythonw "%~dp0app.py" %*
endlocal

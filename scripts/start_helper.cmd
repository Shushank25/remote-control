@echo off
rem Start the wake helper with the saved pairing.
rem Run this through helper_hidden.vbs so no window appears.
setlocal
set "ROOT=%~dp0.."
if not exist "%LOCALAPPDATA%\RemoteControl" mkdir "%LOCALAPPDATA%\RemoteControl"
set "HLOG=%LOCALAPPDATA%\RemoteControl\helper.log"
if not exist "%ROOT%\.venv\Scripts\python.exe" exit /b 1
cd /d "%ROOT%\agent"
"%ROOT%\.venv\Scripts\python.exe" -u -m remotecontrol helper >> "%HLOG%" 2>&1

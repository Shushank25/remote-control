@echo off
rem Start the remote-control host with the saved pairing (v0.5.0+).
rem Run this through host_hidden.vbs so no window appears.
rem Since 0.7.0 this also starts the wake helper, unless setup turned it off
rem (helper_disabled.flag in %LOCALAPPDATA%\RemoteControl).
setlocal
set "ROOT=%~dp0.."
if not exist "%LOCALAPPDATA%\RemoteControl" mkdir "%LOCALAPPDATA%\RemoteControl"
set "LOG=%LOCALAPPDATA%\RemoteControl\host.log"
set "HLOG=%LOCALAPPDATA%\RemoteControl\helper.log"
set "HELPER_OFF=%LOCALAPPDATA%\RemoteControl\helper_disabled.flag"
rem Optional: screen to share, 0 = main (default).
rem Change the line below, or set RC_MONITOR in the environment.
set "MONITOR=0"
if defined RC_MONITOR set "MONITOR=%RC_MONITOR%"
rem Rotate the logs when they grow past 5 MB (one old file kept).
if exist "%LOG%" (
  for %%A in ("%LOG%") do if %%~zA GTR 5242880 move /Y "%LOG%" "%LOG%.1" >nul
)
if exist "%HLOG%" (
  for %%A in ("%HLOG%") do if %%~zA GTR 5242880 move /Y "%HLOG%" "%HLOG%.1" >nul
)

if not exist "%ROOT%\.venv\Scripts\python.exe" (
  echo [start_host] Python environment missing at "%ROOT%\.venv". Run scripts\setup_windows.ps1 first. >> "%LOG%"
  exit /b 1
)

cd /d "%ROOT%\agent"
set "HELPER_FLAG="
if exist "%HELPER_OFF%" set "HELPER_FLAG=--no-helper"

rem Wake helper on UDP 47822: a normal user process, no window, no admin.
rem It starts in its own hidden process, so it stays up when the host exits.
if not exist "%HELPER_OFF%" start "" /b wscript //nologo "%ROOT%\scripts\helper_hidden.vbs"

rem Use --capture auto: DXGI (dxcam) first, mss when DXGI is not available.
"%ROOT%\.venv\Scripts\python.exe" -u -m remotecontrol host --bind 0.0.0.0 --port 47800 --fps 60 --capture auto --injector win --monitor %MONITOR% %HELPER_FLAG% >> "%LOG%" 2>&1

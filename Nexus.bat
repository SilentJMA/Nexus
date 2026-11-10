@echo off
rem Nexus for Windows - double-click to install and start.
rem Runs setup.ps1 next to this file; anything missing is listed with its fix.
rem Usage from a terminal:  Nexus.bat [doctor^|status^|update^|stop]
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup.ps1" %*
set NEXUS_EXIT=%ERRORLEVEL%
echo.
pause
exit /b %NEXUS_EXIT%

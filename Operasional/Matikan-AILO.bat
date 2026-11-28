@echo off
setlocal
echo Mematikan AILO Rostering...
echo.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0..\deploy\windows\stop.ps1"
echo.
pause

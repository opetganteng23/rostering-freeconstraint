@echo off
setlocal
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0..\deploy\windows\status.ps1"
echo.
pause

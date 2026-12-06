@echo off
setlocal
rem Butuh hak Administrator untuk mendaftarkan tugas Windows tanpa login. Meminta sendiri bila belum.
net session >nul 2>&1
if %errorlevel% neq 0 (
  echo Meminta hak Administrator... pilih Yes pada jendela yang muncul.
  powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
  exit /b
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0..\deploy\windows\uninstall-autostart.ps1"
echo.
pause

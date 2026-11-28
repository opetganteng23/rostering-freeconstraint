@echo off
setlocal
echo Membangun ulang frontend untuk Vercel (folder web dan vercel.json)...
echo.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0..\deploy\windows\build-web.ps1"
echo.
echo Setelah itu commit dan push perubahan agar Vercel memperbarui situs.
pause

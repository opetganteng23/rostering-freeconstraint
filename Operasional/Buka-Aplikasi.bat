@echo off
setlocal
set "URL="
set "PORT=5000"
for /f "tokens=1,* delims==" %%a in ('findstr /r /b /c:"ROSTER_PUBLIC_URL=" /c:"ROSTER_PORT=" "%~dp0..\.env" 2^>nul') do (
  if "%%a"=="ROSTER_PUBLIC_URL" set "URL=%%b"
  if "%%a"=="ROSTER_PORT" set "PORT=%%b"
)
if not defined URL set "URL=http://127.0.0.1:%PORT%"
start "" "%URL%"

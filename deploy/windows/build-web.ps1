# Membangun ulang frontend statis (folder web/ dan vercel.json) untuk Vercel.
$ErrorActionPreference = 'Stop'
. "$PSScriptRoot\common.ps1"
$py = Get-Python; if (-not (Test-Path $py)) { 'Jalankan Nyalakan-AILO.bat sekali dulu untuk menyiapkan Python.'; exit 1 }
Push-Location $script:Root
try { & $py build_web.py } finally { Pop-Location }

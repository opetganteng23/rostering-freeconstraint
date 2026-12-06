# Menyalakan backend AILO Rostering di PC ini dan tunnel agar bisa dijangkau Vercel. Aman dijalankan berulang.
# Pengaturan di .env:  ROSTER_PORT (default 5000), ROSTER_TUNNEL=tailscale | none, ROSTER_FUNNEL_PORT (default 8443)
# 'Continue', bukan 'Stop': di Windows PowerShell 5.1, pesan stderr dari python/pip/tailscale
# yang dialihkan akan menghentikan skrip bila 'Stop'. Hasil tiap langkah diperiksa sendiri.
$ErrorActionPreference = 'Continue'
. "$PSScriptRoot\common.ps1"
$port = Get-Port; $mode = Get-TunnelMode; $py = Get-Python
$logs = Join-Path $script:Root 'logs'; New-Item -ItemType Directory -Force $logs | Out-Null

# Satu penyalaan pada satu waktu: tugas saat boot dan pemantau bisa berjalan bersamaan.
$mutex = New-Object System.Threading.Mutex($false, 'Global\AILO-Rostering-Start')
$got = $false
try { $got = $mutex.WaitOne(100000) } catch [System.Threading.AbandonedMutexException] { $got = $true }
if (-not $got) { 'start    : penyalaan lain sedang berjalan, dilewati'; exit 0 }
# Catat hasil tiap langkah agar tugas tanpa jendela tetap bisa diperiksa (logs\start.log).
Write-Log 'start.log' ('mulai (pengguna ' + $env:USERNAME + ')')

# 1. Lingkungan Python (sekali saja)
if (-not (Test-Path $py)) {
  'python   : menyiapkan .venv (sekali saja, butuh internet)...'
  # Path penuh: tugas tanpa login tidak punya PATH sesi pengguna.
  $cands = @("$env:SystemRoot\py.exe", "$env:LOCALAPPDATA\Programs\Python\Launcher\py.exe") | Where-Object { Test-Path $_ }
  foreach ($c in $cands) { if (-not (Test-Path $py)) { & $c -3 -m venv (Join-Path $script:Root '.venv') 2>&1 | Out-Null } }
  if (-not (Test-Path $py)) { & python -m venv (Join-Path $script:Root '.venv') 2>&1 | Out-Null }
  if (-not (Test-Path $py)) { 'python   : GAGAL membuat .venv. Pasang Python 3 dari python.org lalu coba lagi.'; exit 1 }
}
& $py -c "import flask, waitress, psycopg, anthropic, numpy, dotenv" 2>$null
if ($LASTEXITCODE -ne 0) {
  'python   : memasang dependensi dari requirements.txt...'
  & $py -m pip install -q -r (Join-Path $script:Root 'requirements.txt') 2>&1 | Select-Object -Last 3 | ForEach-Object { "python   : $_" }
  if ($LASTEXITCODE -ne 0) { 'python   : GAGAL memasang dependensi.'; exit 1 }
}

# 2. Backend
if (Get-Health $port) { "backend  : sudah berjalan (port $port)" }
elseif (Test-Listening $port) { "backend  : port $port dipakai program lain. Ganti ROSTER_PORT di .env." }
else {
  Start-Process $py -ArgumentList 'serve.py', '--port', $port -WorkingDirectory $script:Root -WindowStyle Hidden `
    -RedirectStandardOutput (Join-Path $logs 'backend.out.log') -RedirectStandardError (Join-Path $logs 'backend.err.log')
  1..30 | ForEach-Object { if (-not (Get-Health $port)) { Start-Sleep 1 } }
  "backend  : " + $(if (Get-Health $port) { "hidup di http://127.0.0.1:$port" } else { 'GAGAL, lihat logs\backend.err.log' })
}

# 3. Tunnel. Setelah boot, Tailscale butuh waktu tersambung dan memulihkan funnel yang tersimpan;
#    tunggu dulu supaya tidak menimpa pengaturan yang sebentar lagi pulih sendiri.
if ($mode -eq 'tailscale' -and (Get-TailscaleExe)) {
  $svc = Get-Service Tailscale -ErrorAction SilentlyContinue
  if ($svc -and $svc.Status -ne 'Running') { Start-Service Tailscale -ErrorAction SilentlyContinue }
  1..60 | ForEach-Object { if ((Get-TailscaleState) -ne 'Running' -or -not (Test-TunnelUp)) { if ($_ -lt 60) { Start-Sleep 1 } } }
}
if (Test-TunnelUp) { "tunnel   : sudah berjalan (tailscale funnel :$(Get-FunnelPort))" }
else {
  switch ($mode) {
    'tailscale' {
      $ts = Get-TailscaleExe; if (-not $ts) { 'tunnel   : DILEWATI (Tailscale belum terpasang)'; break }
      if ((Get-TailscaleState) -ne 'Running') { "tunnel   : DILEWATI (Tailscale belum tersambung: $(Get-TailscaleState))"; break }
      & $ts funnel --bg --https=$(Get-FunnelPort) $port 2>&1 | ForEach-Object { "tunnel   : $_" }
    }
    default { 'tunnel   : tidak dipakai (ROSTER_TUNNEL=none); situs Vercel tidak bisa menjangkau backend ini' }
  }
}
Write-Log 'start.log' ('selesai. backend=' + [bool](Get-Health $port) + ' tunnel=' + (Test-TunnelUp))
$mutex.ReleaseMutex()

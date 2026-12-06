# Pemantau AILO Rostering: dijalankan tugas Windows setiap 2 menit, tanpa perlu login.
# Menyalakan ulang backend atau funnel milik AILO bila mati. Setiap tindakan dicatat di logs\pemantau.log.
# Saat semuanya sehat skrip keluar tanpa menulis apa pun dan tanpa mengubah apa pun.
#
# Aturan keselamatan:
#   - Funnel hanya disentuh pada ROSTER_FUNNEL_PORT (milik AILO). Funnel proyek lain tidak pernah dimatikan.
#   - Internet putus: tidak ada tindakan sama sekali.
#   - Tailscale terputus: hanya dicatat; konfigurasi tidak dirusak.
$ErrorActionPreference = 'Continue'
. "$PSScriptRoot\common.ps1"
$log = { param($m) Write-Log 'pemantau.log' $m }
$port = Get-Port; $fp = Get-FunnelPort; $api = (Get-EnvValue 'ROSTER_API_ORIGIN').TrimEnd('/')

# 1. Backend lokal
if (-not (Get-Health $port)) {
  & $log "backend lokal tidak sehat (127.0.0.1:$port); menjalankan start.ps1"
  $out = & (Join-Path $PSScriptRoot 'start.ps1') 2>&1 | ForEach-Object { "$_".Trim() } | Where-Object { $_ }
  $out | ForEach-Object { & $log "  start.ps1> $_" }
  & $log ('hasil: backend ' + $(if (Get-Health $port) { 'hidup' } else { 'MASIH MATI, lihat logs\backend.err.log' }))
  exit 0   # pengecekan publik dilakukan pada putaran 2 menit berikutnya
}

# 2. Alamat publik (hanya bila tunnel Tailscale dipakai dan alamatnya diisi)
if ((Get-TunnelMode) -ne 'tailscale' -or -not $api) { exit 0 }
$h = Test-Health $api 10
if ($h.Ok) { exit 0 }
Start-Sleep 20
$h = Test-Health $api 10
if ($h.Ok) { exit 0 }   # gangguan sesaat, tidak perlu tindakan

& $log "API publik gagal dua kali ($api, kode $($h.Code)): $($h.Detail)"
if (-not (Test-Internet)) { & $log 'internet putus; tidak ada tindakan, menunggu sambungan kembali'; exit 0 }

$state = Get-TailscaleState
if ($state -and $state -ne 'Running') {
  & $log "Tailscale tidak tersambung (status: $state); dicatat saja, konfigurasi tidak diubah. Buka aplikasi Tailscale lalu masuk/Connect."
  exit 0
}
$ts = Get-TailscaleExe
if (-not $ts) { & $log 'tailscale.exe tidak ditemukan; tidak ada tindakan'; exit 0 }

# 3. Nyalakan ulang funnel di port AILO saja
& $log "menyalakan ulang funnel di port $fp (hanya milik AILO)"
& $ts funnel --https=$fp off 2>&1 | ForEach-Object { & $log "  funnel off> $_" }
Start-Sleep 3
& $ts funnel --bg --https=$fp $port 2>&1 | ForEach-Object { & $log "  funnel on> $_" }
Start-Sleep 10
$h = Test-Health $api 10
if ($h.Ok) { & $log 'hasil: API publik pulih' }
else { & $log "hasil: API publik MASIH GAGAL (kode $($h.Code): $($h.Detail)). Status Tailscale: $(Get-TailscaleState)" }

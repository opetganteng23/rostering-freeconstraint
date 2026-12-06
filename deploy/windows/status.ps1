# Memeriksa komponen AILO Rostering di PC ini dan alamat publik (hanya membaca).
. "$PSScriptRoot\common.ps1"
$line = { param($name, $ok, $detail) '{0,-10}: {1}  {2}' -f $name, $(if ($ok) { 'HIDUP ' } else { 'MATI  ' }), $detail }
$port = Get-Port
$health = Get-Health $port
& $line 'Backend' ([bool]$health) $(if ($health) { "http://127.0.0.1:$port  $health" } else { "127.0.0.1:$port tidak menjawab (nyalakan: Nyalakan-AILO.bat)" })
$mode = Get-TunnelMode
$tun = Test-TunnelUp
& $line 'Tunnel' $tun $(if ($tun) { "tailscale funnel :$(Get-FunnelPort) aktif" } else { "tidak berjalan (ROSTER_TUNNEL=$mode); situs publik tidak dapat menjangkau backend" })
$api = (Get-EnvValue 'ROSTER_API_ORIGIN').TrimEnd('/')
if ($api) { $r = Test-Health $api 8; & $line 'API publik' $r.Ok $(if ($r.Ok) { "$api/api/health -> 200" } else { "$api/api/health gagal (kode $($r.Code)): $($r.Detail)" }) }
$site = (Get-EnvValue 'ROSTER_PUBLIC_URL').TrimEnd('/')
if ($site) { $pub = $null; try { $pub = (Invoke-WebRequest -UseBasicParsing "$site/api/health" -TimeoutSec 10).Content } catch { }; & $line 'Situs' ([bool]$pub) $(if ($pub) { "$site" } else { "$site/api/health tidak menjawab (cek Vercel dan tunnel)" }) }
else { '{0,-10}: {1}' -f 'Situs', 'ROSTER_PUBLIC_URL belum diisi di .env (alamat Vercel)' }
$key = Get-EnvValue 'ANTHROPIC_API_KEY'
'{0,-10}: {1}' -f 'Free text', $(if ($key) { 'kunci Anthropic terisi' } else { 'kunci belum diisi; aturan tambahan free text tidak bisa diproses' })
$ts = Get-TailscaleState
$svc = Get-Service Tailscale -ErrorAction SilentlyContinue
& $line 'Tailscale' ($ts -eq 'Running') $(if ($svc) { "status $ts, layanan $($svc.Status) / $($svc.StartType)" + $(if ($svc.StartType -ne 'Automatic') { '  (harusnya Automatic; jalankan Aktifkan-Otomatis.bat)' }) } else { 'layanan Tailscale tidak ditemukan' })
foreach ($n in @(@($script:TaskName, 'Nyalakan'), @($script:MonitorTaskName, 'Pemantau'))) {
  $task = Get-ScheduledTask -TaskName $n[0] -ErrorAction SilentlyContinue
  if ($task) {
    $i = $task | Get-ScheduledTaskInfo
    $next = if ($i.NextRunTime -and $i.NextRunTime.Year -gt 2000) { $i.NextRunTime.ToString('dd/MM HH:mm:ss') } else { 'saat Windows menyala' }
    $last = if ($i.LastRunTime.Year -lt 2000) { 'belum pernah jalan' } else { $i.LastRunTime.ToString('dd/MM HH:mm:ss') + ' (hasil ' + $i.LastTaskResult + $(if ($i.LastTaskResult -eq 267011) { ' = belum pernah jalan, bukan error' } elseif ($i.LastTaskResult -eq 0) { ' = sukses' }) + ')' }
    & $line $n[1] $true "terdaftar ($($task.Principal.LogonType)); terakhir $last; berikutnya $next"
  } else { & $line $n[1] $false 'belum terdaftar (pasang keduanya: Aktifkan-Otomatis.bat)' }
}
$plog = Join-Path $script:Root 'logs\pemantau.log'
if (Test-Path $plog) { '{0,-10}: {1}' -f 'Log pantau', ((Get-Content $plog -Tail 1) -replace '^\uFEFF', '') }

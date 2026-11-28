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
if ($api) { $pub = $null; try { $pub = (Invoke-WebRequest -UseBasicParsing "$api/api/health" -TimeoutSec 8).Content } catch { }; & $line 'API publik' ([bool]$pub) $(if ($pub) { "$api" } else { "$api/api/health tidak menjawab" }) }
$site = (Get-EnvValue 'ROSTER_PUBLIC_URL').TrimEnd('/')
if ($site) { $pub = $null; try { $pub = (Invoke-WebRequest -UseBasicParsing "$site/api/health" -TimeoutSec 10).Content } catch { }; & $line 'Situs' ([bool]$pub) $(if ($pub) { "$site" } else { "$site/api/health tidak menjawab (cek Vercel dan tunnel)" }) }
else { '{0,-10}: {1}' -f 'Situs', 'ROSTER_PUBLIC_URL belum diisi di .env (alamat Vercel)' }
$key = Get-EnvValue 'ANTHROPIC_API_KEY'
'{0,-10}: {1}' -f 'Free text', $(if ($key) { 'kunci Anthropic terisi' } else { 'kunci belum diisi; aturan tambahan free text tidak bisa diproses' })
$auto = [bool](Get-ScheduledTask -TaskName $script:TaskName -ErrorAction SilentlyContinue)
& $line 'Otomatis' $auto $(if ($auto) { 'menyala sendiri saat masuk Windows (batalkan: Batalkan-Otomatis.bat)' } else { 'belum aktif (aktifkan: Aktifkan-Otomatis.bat)' })

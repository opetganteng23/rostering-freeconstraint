# Menghentikan backend dan tunnel AILO Rostering di PC ini.
# Hanya funnel di port milik AILO (ROSTER_FUNNEL_PORT) yang dimatikan, funnel proyek lain tidak tersentuh.
. "$PSScriptRoot\common.ps1"
$tun = $false
if ((Get-TunnelMode) -eq 'tailscale' -and (Test-TunnelUp)) {
  $ts = Get-TailscaleExe; & $ts funnel --https=$(Get-FunnelPort) off 2>&1 | Out-Null; $tun = $true
}
"tunnel   : $(if ($tun) { 'dihentikan' } else { 'tidak berjalan' })"
$be = Get-BackendProcs (Get-Port)
foreach ($p in $be) { Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue }
"backend  : $(if ($be.Count) { 'dihentikan' } else { 'tidak berjalan' })"

# Fungsi bersama skrip operasional AILO Rostering. Dipanggil dengan: . "$PSScriptRoot\common.ps1"
$script:Root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$script:TaskName = 'AILO Rostering - Nyalakan layanan'
function Get-EnvValue([string]$Name, [string]$Default = '') {
  $v = [Environment]::GetEnvironmentVariable($Name); if ($v) { return $v }
  $f = Join-Path $script:Root '.env'
  if (Test-Path $f) { $m = Select-String -Path $f -Pattern ("^\s*" + [regex]::Escape($Name) + "\s*=\s*(.+?)\s*(#.*)?$") | Select-Object -First 1; if ($m -and $m.Matches[0].Groups[1].Value) { return $m.Matches[0].Groups[1].Value.Trim('"', "'") } }
  return $Default
}
function Get-Port { [int](Get-EnvValue 'ROSTER_PORT' '5000') }
function Get-FunnelPort { [int](Get-EnvValue 'ROSTER_FUNNEL_PORT' '8443') }
function Get-TunnelMode { (Get-EnvValue 'ROSTER_TUNNEL' 'tailscale').ToLower() }
function Get-Python { Join-Path $script:Root '.venv\Scripts\python.exe' }
function Test-Listening([int]$Port) { [bool](Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue) }
function Get-Health([int]$Port) { try { return (Invoke-WebRequest -UseBasicParsing "http://127.0.0.1:$Port/api/health" -TimeoutSec 4).Content } catch { return $null } }
function Get-BackendProcs([int]$Port) {
  @(Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue | ForEach-Object { Get-Process -Id $_.OwningProcess -ErrorAction SilentlyContinue } | Where-Object { $_.ProcessName -match '^python' } | Sort-Object Id -Unique)
}
function Get-TailscaleExe { $g = Get-Command tailscale -ErrorAction SilentlyContinue; if ($g) { return $g.Source }; $p = 'C:\Program Files\Tailscale\tailscale.exe'; if (Test-Path $p) { return $p }; return $null }
function Test-TunnelUp {
  if ((Get-TunnelMode) -ne 'tailscale') { return $false }
  $ts = Get-TailscaleExe; if (-not $ts) { return $false }
  $fp = Get-FunnelPort
  return ((& $ts funnel status 2>&1 | Out-String) -match (":$fp" + '\s*\(Funnel on\)'))
}

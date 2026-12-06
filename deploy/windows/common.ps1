# Fungsi bersama skrip operasional AILO Rostering. Dipanggil dengan: . "$PSScriptRoot\common.ps1"
$script:Root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$script:TaskName = 'AILO Rostering - Nyalakan layanan'
$script:MonitorTaskName = 'AILO Rostering - Pemantau'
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
function Get-TailscaleExe {
  # Path penuh dulu: tugas tanpa login tidak punya PATH sesi pengguna.
  foreach ($p in @("$env:ProgramFiles\Tailscale\tailscale.exe", 'C:\Program Files\Tailscale\tailscale.exe')) { if ($p -and (Test-Path $p)) { return $p } }
  $g = Get-Command tailscale -ErrorAction SilentlyContinue; if ($g) { return $g.Source }
  return $null
}
function Test-TunnelUp {
  if ((Get-TunnelMode) -ne 'tailscale') { return $false }
  $ts = Get-TailscaleExe; if (-not $ts) { return $false }
  $fp = Get-FunnelPort
  return ((& $ts funnel status 2>&1 | Out-String) -match (":$fp" + '\s*\(Funnel on\)'))
}

# Catatan berputar: file dipindah ke .1 bila lebih dari 1 MB.
function Write-Log([string]$Name, [string]$Message) {
  $dir = Join-Path $script:Root 'logs'; New-Item -ItemType Directory -Force $dir | Out-Null
  $f = Join-Path $dir $Name
  if ((Test-Path $f) -and (Get-Item $f).Length -gt 1MB) { Move-Item $f "$f.1" -Force -ErrorAction SilentlyContinue }
  Add-Content -Path $f -Value ('{0:yyyy-MM-dd HH:mm:ss}  {1}' -f (Get-Date), $Message) -Encoding UTF8
}
# Ada internet bila salah satu alamat publik menerima koneksi TCP 443.
function Test-Internet {
  foreach ($h in '1.1.1.1', '8.8.8.8', '9.9.9.9') {
    try {
      $c = New-Object System.Net.Sockets.TcpClient
      $ar = $c.BeginConnect($h, 443, $null, $null)
      $ok = $ar.AsyncWaitHandle.WaitOne(3000) -and $c.Connected
      $c.Close(); if ($ok) { return $true }
    } catch { }
  }
  return $false
}
# Memanggil <alamat>/api/health sungguhan. Mengembalikan @{ Ok; Code; Detail }.
function Test-Health([string]$Origin, [int]$TimeoutSec = 10) {
  if (-not $Origin) { return @{ Ok = $false; Code = 0; Detail = 'alamat kosong' } }
  try {
    $r = Invoke-WebRequest -UseBasicParsing ($Origin.TrimEnd('/') + '/api/health') -TimeoutSec $TimeoutSec
    return @{ Ok = ($r.StatusCode -eq 200 -and $r.Content -match 'ailo-rostering'); Code = [int]$r.StatusCode; Detail = ($r.Content -replace '\s+', ' ') }
  } catch {
    $code = 0; if ($_.Exception.Response) { $code = [int]$_.Exception.Response.StatusCode }
    return @{ Ok = $false; Code = $code; Detail = $_.Exception.Message }
  }
}
# Status koneksi Tailscale: Running, Stopped, NeedsLogin, dan lainnya; $null bila tidak terbaca.
function Get-TailscaleState {
  $ts = Get-TailscaleExe; if (-not $ts) { return $null }
  try { return ((& $ts status --json 2>$null | Out-String) | ConvertFrom-Json).BackendState } catch { return $null }
}

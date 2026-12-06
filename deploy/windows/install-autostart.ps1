# Memasang dua tugas Windows agar AILO Rostering hidup tanpa ada yang login:
#   1) "Nyalakan layanan": saat Windows menyala (jeda 60 detik), menjalankan start.ps1
#   2) "Pemantau": tiap 2 menit dan 1 menit setelah PC bangun dari sleep, memeriksa dan menyalakan ulang backend/funnel yang mati
# Tugas berjalan sebagai akun Anda dengan LogonType S4U (tanpa menyimpan password, tanpa hak admin).
# Skrip ini sendiri BUTUH hak Administrator; jalankan lewat Operasional\Aktifkan-Otomatis.bat.
$ErrorActionPreference = 'Continue'
. "$PSScriptRoot\common.ps1"
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) { 'GAGAL: butuh hak Administrator. Jalankan Operasional\Aktifkan-Otomatis.bat (klik kanan > Run as administrator).'; exit 1 }

$who = [Security.Principal.WindowsIdentity]::GetCurrent().Name   # DOMAIN\pengguna
$psExe = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
$arg = { param($f) "-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$(Join-Path $PSScriptRoot $f)`"" }
$principal = New-ScheduledTaskPrincipal -UserId $who -LogonType S4U -RunLevel Limited

# 1. Tugas penyalaan saat boot
$startTrig = New-ScheduledTaskTrigger -AtStartup; $startTrig.Delay = 'PT60S'
$startSet = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
  -MultipleInstances IgnoreNew -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit (New-TimeSpan -Minutes 15)
Register-ScheduledTask -TaskName $script:TaskName -Principal $principal -Settings $startSet -Trigger $startTrig `
  -Action (New-ScheduledTaskAction -Execute $psExe -Argument (& $arg 'start.ps1') -WorkingDirectory $script:Root) `
  -Description 'Menyalakan backend dan tunnel AILO Rostering saat Windows menyala, tanpa perlu login' -Force | Out-Null

# 2. Tugas pemantau tiap 2 menit
$monTrig = New-ScheduledTaskTrigger -Once -At (Get-Date).Date -RepetitionInterval (New-TimeSpan -Minutes 2) -RepetitionDuration (New-TimeSpan -Days 3650)
# Juga 1 menit setelah PC bangun dari sleep (event Power-Troubleshooter 1): jadwal 2 menitan bisa terlewat saat bangun.
$cls = Get-CimClass -ClassName MSFT_TaskEventTrigger -Namespace Root/Microsoft/Windows/TaskScheduler
$wakeTrig = New-CimInstance -CimClass $cls -ClientOnly
$wakeTrig.Enabled = $true
$wakeTrig.Delay = 'PT1M'
$wakeTrig.Subscription = '<QueryList><Query Id="0" Path="System"><Select Path="System">*[System[Provider[@Name=''Microsoft-Windows-Power-Troubleshooter''] and EventID=1]]</Select></Query></QueryList>'
$monSet = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
  -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 3)
Register-ScheduledTask -TaskName $script:MonitorTaskName -Principal $principal -Settings $monSet -Trigger @($monTrig, $wakeTrig) `
  -Action (New-ScheduledTaskAction -Execute $psExe -Argument (& $arg 'pemantau.ps1') -WorkingDirectory $script:Root) `
  -Description 'Memeriksa tiap 2 menit; menyalakan ulang backend atau funnel AILO bila mati' -Force | Out-Null

# 3. Tailscale siap sebelum login: layanan Otomatis + mode unattended
$ts = Get-TailscaleExe
Set-Service -Name Tailscale -StartupType Automatic -ErrorAction SilentlyContinue
$svc = Get-Service Tailscale -ErrorAction SilentlyContinue
if ($svc -and $svc.Status -ne 'Running') { Start-Service Tailscale -ErrorAction SilentlyContinue }
if ($ts) { & $ts set --unattended 2>&1 | ForEach-Object { "tailscale : $_" } }

# 4. PC tidak tidur/hibernasi saat tersambung listrik
powercfg /change standby-timeout-ac 0 | Out-Null
powercfg /change hibernate-timeout-ac 0 | Out-Null

''
foreach ($n in $script:TaskName, $script:MonitorTaskName) {
  $t = Get-ScheduledTask -TaskName $n -ErrorAction SilentlyContinue
  if ($t) { $i = $t | Get-ScheduledTaskInfo; 'Terdaftar : {0}  (akun {1}, {2})' -f $n, $t.Principal.UserId, $t.Principal.LogonType }
  else { 'GAGAL     : ' + $n + ' tidak terdaftar' }
}
''
'Aktif: AILO Rostering menyala sendiri saat Windows menyala (tanpa login) dan dipantau tiap 2 menit.'
'Tidur/hibernasi di listrik PLN dimatikan. Cek hasilnya dengan Status-AILO.bat.'
'Catatan: agar PC menyala sendiri setelah listrik padam, atur BIOS "Restore on AC Power Loss" = Power On.'

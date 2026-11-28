# Mendaftarkan tugas terjadwal: AILO Rostering menyala sendiri saat Anda masuk ke Windows. Tidak butuh hak admin.
$ErrorActionPreference = 'Stop'
. "$PSScriptRoot\common.ps1"
$script = Join-Path $PSScriptRoot 'start.ps1'
$action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$script`""
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Hours 1)
Register-ScheduledTask -TaskName $script:TaskName -Action $action -Trigger $trigger -Settings $settings -Description 'Menyalakan backend dan tunnel AILO Rostering saat masuk Windows' -Force | Out-Null
'Aktif: AILO Rostering akan menyala sendiri setiap kali Anda masuk ke Windows.'
'Pastikan Windows tidak otomatis Sleep (Pengaturan > Daya) agar situs tetap terjangkau.'

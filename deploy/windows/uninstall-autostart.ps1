. "$PSScriptRoot\common.ps1"
Unregister-ScheduledTask -TaskName $script:TaskName -Confirm:$false -ErrorAction SilentlyContinue
'Dibatalkan: AILO Rostering tidak lagi menyala otomatis saat masuk Windows.'

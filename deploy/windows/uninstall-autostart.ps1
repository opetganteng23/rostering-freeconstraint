# Menghapus tugas penyalaan dan pemantau. Butuh hak Administrator (jalankan lewat Operasional\Batalkan-Otomatis.bat).
. "$PSScriptRoot\common.ps1"
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) { 'GAGAL: butuh hak Administrator. Jalankan Operasional\Batalkan-Otomatis.bat.'; exit 1 }
foreach ($n in $script:TaskName, $script:MonitorTaskName) {
  if (Get-ScheduledTask -TaskName $n -ErrorAction SilentlyContinue) { Unregister-ScheduledTask -TaskName $n -Confirm:$false -ErrorAction SilentlyContinue; "Dihapus   : $n" }
  else { "Tidak ada : $n" }
}
'Dibatalkan: AILO Rostering tidak lagi menyala otomatis dan tidak dipantau. Backend yang sedang hidup tidak dimatikan (pakai Matikan-AILO.bat).'

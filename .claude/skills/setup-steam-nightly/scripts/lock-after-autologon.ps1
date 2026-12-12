<#
  自動ログオン直後に画面をロックする。
  ログオン時のタスクから呼ばれます。手でログオンしたときにロックされないよう、
  起動から $MaxUptimeMinutes 分以内のときだけロックします。

  起動時刻は Win32_OperatingSystem.LastBootUpTime だけでは足りません。高速スタートアップが有効だと、
  シャットダウンして電源を入れ直しても LastBootUpTime が更新されないためです。
  そこでシステムログの Kernel-Boot イベント 27(起動のたびに記録される)と比べて、新しいほうを使います。
#>
param([int]$MaxUptimeMinutes = 10)
$boot = (Get-CimInstance Win32_OperatingSystem).LastBootUpTime
try {
    $ev = Get-WinEvent -FilterHashtable @{ LogName = 'System'; ProviderName = 'Microsoft-Windows-Kernel-Boot'; Id = 27 } -MaxEvents 1 -ErrorAction Stop
    if ($ev -and $ev.TimeCreated -gt $boot) { $boot = $ev.TimeCreated }
} catch { }
if (((Get-Date) - $boot).TotalMinutes -lt $MaxUptimeMinutes) {
    rundll32.exe user32.dll,LockWorkStation
}

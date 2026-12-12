<#
  自動ログオン直後に画面をロックする。
  ログオン時のタスクから呼ばれます。手でログオンしたときにロックされないよう、
  起動から $MaxUptimeMinutes 分以内のときだけロックします。
#>
param([int]$MaxUptimeMinutes = 10)
$boot = (Get-CimInstance Win32_OperatingSystem).LastBootUpTime
if (((Get-Date) - $boot).TotalMinutes -lt $MaxUptimeMinutes) {
    rundll32.exe user32.dll,LockWorkStation
}

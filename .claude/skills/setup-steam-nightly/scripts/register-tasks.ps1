<#
.SYNOPSIS
  nightly.ps1 を毎日決まった時刻に動かすタスクを登録する。
.DESCRIPTION
  「ユーザーがログオンしているときのみ実行」で登録するので、Windows のパスワードは要りません。
  そのかわり PC はそのユーザーでログオンしている(ロック中でよい)必要があります。
  -LockAfterAutoLogon を付けると、自動ログオン直後に画面をロックするタスクも登録します。
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File register-tasks.ps1 -Config C:\local\cicd\itomon-survivors\config.json -Name itomon-survivors -Time 05:00 -LockAfterAutoLogon
#>
param(
    [Parameter(Mandatory = $true)][string]$Config,
    [Parameter(Mandatory = $true)][string]$Name,
    [string]$Time = '05:00',
    [switch]$LockAfterAutoLogon,
    [string]$TaskFolder = '\CICD\'
)
$ErrorActionPreference = 'Stop'
$Config = (Resolve-Path $Config).Path
$nightly = Join-Path $PSScriptRoot 'nightly.ps1'
$user = "$env:USERDOMAIN\$env:USERNAME"

$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited

# 毎日のビルド
$action = New-ScheduledTaskAction -Execute 'powershell.exe' `
    -Argument ("-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"{0}`" -Config `"{1}`"" -f $nightly, $Config) `
    -WorkingDirectory (Split-Path $Config -Parent)
$trigger = New-ScheduledTaskTrigger -Daily -At $Time
# タスクの実行時間の上限は、nightly.ps1 の中のタイムアウト(Unity + steamcmd)より長くする。
# タスクスケジューラに先に止められると、失敗の記録(last_error.txt)が残らないため。
$cfg = Get-Content -Raw -Encoding UTF8 $Config | ConvertFrom-Json
$unityMin = 180; $steamMin = 60
if ($cfg.PSObject.Properties.Name -contains 'unity_timeout_minutes' -and $cfg.unity_timeout_minutes) { $unityMin = [int]$cfg.unity_timeout_minutes }
if ($cfg.PSObject.Properties.Name -contains 'steam_timeout_minutes' -and $cfg.steam_timeout_minutes) { $steamMin = [int]$cfg.steam_timeout_minutes }
$limit = New-TimeSpan -Minutes ($unityMin + $steamMin + 60)
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -WakeToRun `
    -ExecutionTimeLimit $limit -MultipleInstances IgnoreNew `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskPath $TaskFolder -TaskName "$Name nightly" -Action $action -Trigger $trigger `
    -Settings $settings -Principal $principal -Description "Unity build + Steam upload ($Config)" -Force | Out-Null
Write-Host ("registered: {0}{1} nightly ({2}, limit {3:N0} min)" -f $TaskFolder, $Name, $Time, $limit.TotalMinutes)

if ($LockAfterAutoLogon) {
    $lock = Join-Path $PSScriptRoot 'lock-after-autologon.ps1'
    $lockAction = New-ScheduledTaskAction -Execute 'powershell.exe' `
        -Argument ("-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"{0}`"" -f $lock)
    $lockTrigger = New-ScheduledTaskTrigger -AtLogOn -User $user
    $lockTrigger.Delay = 'PT15S'
    $lockSettings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
        -ExecutionTimeLimit (New-TimeSpan -Minutes 5)
    Register-ScheduledTask -TaskPath $TaskFolder -TaskName 'Lock after auto logon' -Action $lockAction -Trigger $lockTrigger `
        -Settings $lockSettings -Principal $principal -Description 'Lock the screen right after auto logon' -Force | Out-Null
    Write-Host "registered: ${TaskFolder}Lock after auto logon"
}

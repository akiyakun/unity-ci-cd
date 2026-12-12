<#
.SYNOPSIS
  steamcmd に一度だけ手動でログインして、ログイン情報をキャッシュする。
.DESCRIPTION
  パスワードと Steam Guard コードを聞かれたら入力してください。
  「Steam>」が出たらログイン成功なので quit と入力して閉じます。
  以後は nightly.ps1 がパスワードなしでログインできます。
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File steam-login.ps1 -Config C:\local\cicd\itomon-survivors\config.json
#>
param([Parameter(Mandatory = $true)][string]$Config)
$cfg = Get-Content -Raw -Encoding UTF8 $Config | ConvertFrom-Json
Write-Host "steamcmd: $($cfg.steam.steamcmd_path)"
Write-Host "account : $($cfg.steam.account)"
Write-Host 'パスワードと Steam Guard コードを入力してください。Steam> が出たら quit で終わります。'
& $cfg.steam.steamcmd_path '+login' $cfg.steam.account
Write-Host ''
Read-Host 'Enter で閉じます'

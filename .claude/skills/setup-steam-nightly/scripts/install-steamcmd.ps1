<#
.SYNOPSIS
  steamcmd を用意する。
.DESCRIPTION
  -From に既存の steamcmd.exe を渡すとそれをコピーし、無ければ Valve の公式 zip をダウンロードします。
  初回起動で steamcmd 自身が更新ファイルを取りに行きます。
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File install-steamcmd.ps1 -Dest C:\local\cicd\tools\steamcmd
#>
param(
    [Parameter(Mandatory = $true)][string]$Dest,
    [string]$From
)
$ErrorActionPreference = 'Stop'
New-Item -ItemType Directory -Force -Path $Dest | Out-Null
$exe = Join-Path $Dest 'steamcmd.exe'
if (-not (Test-Path $exe)) {
    if ($From) {
        Copy-Item $From $exe
    } else {
        $zip = Join-Path $env:TEMP 'steamcmd.zip'
        Invoke-WebRequest -UseBasicParsing 'https://steamcdn-a.akamaihd.net/client/installer/steamcmd.zip' -OutFile $zip
        Expand-Archive -Force $zip $Dest
        Remove-Item $zip
    }
}
# 初回は自己更新してから終わる(終了コード 7 などが返ることがあるので無視する)
& $exe '+quit' | Out-Host
Write-Host "steamcmd: $exe"

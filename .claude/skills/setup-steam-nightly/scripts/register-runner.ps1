<#
.SYNOPSIS
  GitHub の画面から nightly.ps1 を手動で動かせるように、この PC に GitHub Actions の self-hosted runner を入れる。
.DESCRIPTION
  1. actions/runner の最新版を GitHub から取ってきて展開する(SHA256 を確かめる)
  2. gh CLI のログインで登録トークンを取り、リポジトリの runner として登録する
     (既定のラベル self-hosted / Windows / X64 は付けない。リポジトリの既存のワークフローに拾われないようにするため)
  3. ログオン時に runner を起動するタスクを登録して、すぐに起動する

  タスクは「ユーザーがログオンしているときのみ実行」なので Windows のパスワードは要りません。
  runner はこのユーザーとして動くので、ジョブから起動した nightly.ps1 も毎日のタスクと同じように
  gh のログインと steamcmd のログイン情報を使えます。
  リポジトリには templates\steam-build.yml をもとにしたワークフローを入れてください。
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File register-runner.ps1 -Repo akiyakun/Itomon-Survivors -Name itomon-survivors
#>
param(
    [Parameter(Mandatory = $true)][string]$Repo,      # owner/name
    [Parameter(Mandatory = $true)][string]$Name,      # プロジェクト名(フォルダ名とタスク名に使う)
    [string]$Root = 'C:\local\cicd',
    [string]$Label = 'steam-nightly',
    [string]$TaskFolder = '\CICD\'
)
$ErrorActionPreference = 'Stop'

if ($Repo -notmatch '^[\w.-]+/[\w.-]+$') { throw "Repo は owner/name の形で指定してください: $Repo" }
$dir = Join-Path $Root "actions-runner\$Name"
$runnerName = "$env:COMPUTERNAME-$Name"

function Invoke-Gh([string[]]$a) {
    $out = & gh @a
    if ($LASTEXITCODE -ne 0) { throw "gh $($a -join ' ') failed (exit $LASTEXITCODE)" }
    return $out
}

# ---------------------------------------------------------------- 1. 取得と展開
if (-not (Test-Path (Join-Path $dir 'config.cmd'))) {
    $rel = Invoke-Gh @('api', 'repos/actions/runner/releases/latest') | ConvertFrom-Json
    $asset = $rel.assets | Where-Object { $_.name -match '^actions-runner-win-x64-[\d.]+\.zip$' } | Select-Object -First 1
    if (-not $asset) { throw "win-x64 の runner が見つかりません ($($rel.tag_name))" }
    New-Item -ItemType Directory -Force $dir | Out-Null
    $zip = Join-Path $dir $asset.name
    Write-Host "download: $($asset.browser_download_url)"
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    Invoke-WebRequest -UseBasicParsing -Uri $asset.browser_download_url -OutFile $zip
    if ($asset.PSObject.Properties.Name -contains 'digest' -and "$($asset.digest)" -match '^sha256:(\w+)$') {
        $expected = $Matches[1]
        $actual = (Get-FileHash -Algorithm SHA256 $zip).Hash
        if ($actual -ne $expected) { Remove-Item $zip -Force; throw "SHA256 が一致しません: $actual (期待値 $expected)" }
        Write-Host "sha256 ok: $actual"
    } else {
        Write-Warning 'リリースに SHA256 が無いので確かめていません'
    }
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [IO.Compression.ZipFile]::ExtractToDirectory($zip, $dir)
    Remove-Item $zip -Force
}

# ---------------------------------------------------------------- 2. 登録
if (-not (Test-Path (Join-Path $dir '.runner'))) {
    $token = (Invoke-Gh @('api', '-X', 'POST', "repos/$Repo/actions/runners/registration-token", '--jq', '.token'))
    Push-Location $dir
    try {
        & .\config.cmd --unattended --url "https://github.com/$Repo" --token $token `
            --name $runnerName --labels $Label --no-default-labels --work _work --replace
        if ($LASTEXITCODE -ne 0) { throw "config.cmd failed (exit $LASTEXITCODE)" }
    } finally { Pop-Location }
} else {
    Write-Host "登録済みです: $dir (登録し直すときは config.cmd remove をしてからもう一度実行)"
}

# ---------------------------------------------------------------- 3. ログオン時に起動するタスク
$user = "$env:USERDOMAIN\$env:USERNAME"
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
$run = Join-Path $dir 'run.cmd'
$action = New-ScheduledTaskAction -Execute 'powershell.exe' `
    -Argument ("-NoProfile -WindowStyle Hidden -Command `"& '{0}'`"" -f $run) -WorkingDirectory $dir
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
# runner は動き続けるので時間の上限は付けない。落ちたら 1 分おきに起動し直す
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew `
    -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
$taskName = "$Name runner"
Register-ScheduledTask -TaskPath $TaskFolder -TaskName $taskName -Action $action -Trigger $trigger `
    -Settings $settings -Principal $principal -Description "GitHub Actions runner for $Repo ($dir)" -Force | Out-Null
Write-Host "registered: $TaskFolder$taskName"

Start-ScheduledTask -TaskPath $TaskFolder -TaskName $taskName
Write-Host "started. runner: $runnerName  label: $Label"
Write-Host "確認: gh api repos/$Repo/actions/runners --jq '.runners[] | [.name, .status] | @tsv'"

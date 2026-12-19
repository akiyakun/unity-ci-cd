<#
.SYNOPSIS
  Unity プロジェクトを定期ビルドして Steam にアップロードする。

.DESCRIPTION
  config.json の内容にしたがって次を行います。
    1. リポジトリを取得(無ければ clone)し、対象ブランチの最新コミットを調べる
    2. 前回アップロードしたコミットと同じなら何もしないで終わる(-Force で強制実行)
    3. Unity をバッチモードで起動し、-executeMethod でビルドする
    4. steamcmd でビルド結果を Steam にアップロードする
    5. アップロードしたコミットを state\last_uploaded.txt に記録する

  ログは logs\ に日時ごとに残ります(Unity のログも同じ場所)。

.PARAMETER Config
  config.json のパス。省略時はこのスクリプトと同じフォルダ、無ければカレントの config.json。
.PARAMETER Force
  変更が無くてもビルドする。
.PARAMETER SkipUpload
  ビルドだけ行い、Steam にはアップロードしない(記録も更新しない)。
.PARAMETER Preview
  steamcmd のプレビュービルドにする(Steam には何も送らない。VDF と手順の確認用)。
.PARAMETER Branch
  config.json の branch のかわりにこのブランチをビルドする(手動で別のブランチを試すとき用)。
  アップロード先(set_live)は同じなので、次の定期実行では config.json のブランチがビルドし直されます。

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File nightly.ps1 -Config C:\local\cicd\itomon-survivors\config.json -Force -SkipUpload
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File nightly.ps1 -Config C:\local\cicd\itomon-survivors\config.json -Branch develop -Force
#>
[CmdletBinding()]
param(
    [string]$Config,
    [switch]$Force,
    [switch]$SkipUpload,
    [switch]$Preview,
    [string]$Branch
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version 2.0
# git の出力(コミットのメッセージなど)を UTF-8 として読む。GitHub Actions から動かしたときのログもこれで化けない
try { [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false) } catch {}

# ---------------------------------------------------------------- 設定の読み込み
if (-not $Config) {
    $Config = Join-Path $PSScriptRoot 'config.json'
    if (-not (Test-Path $Config)) { $Config = Join-Path (Get-Location) 'config.json' }
}
$Config = (Resolve-Path $Config).Path
$cfg = Get-Content -Raw -Encoding UTF8 $Config | ConvertFrom-Json

function Get-Opt($obj, [string]$name, $default) {
    if ($null -ne $obj -and $obj.PSObject.Properties.Name -contains $name) {
        $v = $obj.$name
        # 未設定とみなすのは null と空文字だけ(空の配列 [] は「何も無し」という指定として通す)
        if ($null -ne $v -and -not ($v -is [string] -and $v -eq '')) { return , $v }
    }
    return , $default
}

# 作業フォルダ(既定は config.json のあるフォルダ)
$WorkRoot   = Get-Opt $cfg 'work_root' (Split-Path $Config -Parent)
$RepoDir    = Join-Path $WorkRoot 'repo'
$LogDir     = Join-Path $WorkRoot 'logs'
$StateDir   = Join-Path $WorkRoot 'state'
$SteamDir   = Join-Path $WorkRoot 'steam'
foreach ($d in @($LogDir, $StateDir, $SteamDir)) { New-Item -ItemType Directory -Force -Path $d | Out-Null }

if (-not $Branch) { $Branch = Get-Opt $cfg 'branch' 'main' }
# 外(GitHub Actions の入力など)から渡されるので、ブランチ名として普通の文字だけを通す
if ($Branch -notmatch '^[A-Za-z0-9][A-Za-z0-9._/-]*$' -or $Branch -match '\.\.|//|\.lock$|/$') {
    throw "ブランチ名が正しくありません: $Branch"
}
$ProjectSubdir = Get-Opt $cfg 'project_subdir' '.'
$ExecuteMethod = Get-Opt $cfg 'execute_method' 'CI.Build'
[string[]]$BuildArgs    = Get-Opt $cfg 'build_args' @()
$BuildOutput   = Get-Opt $cfg 'build_output' ''
$TimeoutMin    = [int](Get-Opt $cfg 'unity_timeout_minutes' 180)
$SteamTimeoutMin = [int](Get-Opt $cfg 'steam_timeout_minutes' 60)
$KeepLogs      = [int](Get-Opt $cfg 'keep_logs' 30)
[string[]]$CleanExclude = Get-Opt $cfg 'clean_exclude' @('Library/')

$Stamp   = Get-Date -Format 'yyyyMMdd-HHmmss'
$LogFile = Join-Path $LogDir "$Stamp.log"
$UnityLog = Join-Path $LogDir "$Stamp-unity.log"

# 古いログの掃除
Get-ChildItem $LogDir -Filter '*.log' | Sort-Object LastWriteTime -Descending |
    Select-Object -Skip ($KeepLogs * 3) | Remove-Item -Force -ErrorAction SilentlyContinue

Start-Transcript -Path $LogFile -Append | Out-Null

function Write-Step([string]$msg) { Write-Host ("[{0}] {1}" -f (Get-Date -Format 'HH:mm:ss'), $msg) }

# git などの外部コマンドを実行し、失敗したら止める
function Invoke-Native {
    param([string]$Exe, [string[]]$Arguments, [string]$WorkDir)
    Write-Step ("> {0} {1}" -f $Exe, ($Arguments -join ' '))
    if ($WorkDir) { Push-Location $WorkDir }
    try {
        $prev = $ErrorActionPreference
        $ErrorActionPreference = 'Continue'   # stderr への出力でエラー扱いにしない
        & $Exe @Arguments 2>&1 | ForEach-Object { "$_" } | Write-Host
        $code = $LASTEXITCODE
        $ErrorActionPreference = $prev
    } finally {
        if ($WorkDir) { Pop-Location }
    }
    if ($code -ne 0) { throw "$Exe failed (exit $code)" }
}

function Get-NativeOutput {
    param([string]$Exe, [string[]]$Arguments, [string]$WorkDir)
    if ($WorkDir) { Push-Location $WorkDir }
    try {
        $prev = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
        $out = & $Exe @Arguments 2>$null
        $code = $LASTEXITCODE
        $ErrorActionPreference = $prev
    } finally { if ($WorkDir) { Pop-Location } }
    if ($code -ne 0) { throw "$Exe $($Arguments -join ' ') failed (exit $code)" }
    return ("$out").Trim()
}

# Start-Process に渡す引数を、空白を含むものだけ "" で囲んで 1 本の文字列にする
function Join-ProcessArgs([string[]]$list) {
    ($list | ForEach-Object {
        if ($_ -match '[\s"]') { '"' + ($_ -replace '"', '\"') + '"' } else { $_ }
    }) -join ' '
}

# 同時実行を防ぐ
$LockFile = Join-Path $StateDir 'running.lock'
$lockStream = $null
$exitCode = 0
$ErrorFile = Join-Path $StateDir 'last_error.txt'
$recordError = $true
try {
    try {
        $lockStream = [System.IO.File]::Open($LockFile, 'OpenOrCreate', 'ReadWrite', 'None')
    } catch {
        $recordError = $false   # 動いている側の結果を消さないよう、last_error.txt には書かない
        throw "別の実行が動いています($LockFile)"
    }

    Write-Step "config: $Config"
    Write-Step "branch: $Branch  force: $Force  skipUpload: $SkipUpload  preview: $Preview"

    # ------------------------------------------------------------ 1. リポジトリ
    # 無人で動くので、認証のダイアログやプロンプトは出さずに失敗させる
    $env:GIT_TERMINAL_PROMPT = '0'
    $env:GCM_INTERACTIVE = 'Never'
    # git_credential が "gh" なら、GitHub への認証に gh CLI のログインを使う(git lfs も含む)
    # (空の helper で既定の Git Credential Manager を外してから gh を使う)
    $useGh = (Get-Opt $cfg 'git_credential' '') -eq 'gh'
    if (-not (Test-Path (Join-Path $RepoDir '.git'))) {
        Write-Step 'リポジトリが無いので clone します'
        $cloneArgs = @()
        if ($useGh) {
            $cloneArgs = @('-c', 'credential.https://github.com.helper=', '-c', 'credential.https://github.com.helper=!gh auth git-credential')
        }
        Invoke-Native git ($cloneArgs + @('clone', '--quiet', '--branch', $Branch, $cfg.repo_url, $RepoDir))
    }
    if ($useGh) {
        # 以後の fetch / checkout / lfs でも使うよう、リポジトリの .git/config に書いておく
        $gitConfig = Join-Path $RepoDir '.git\config'
        if (-not (Select-String -Path $gitConfig -Pattern 'gh auth git-credential' -SimpleMatch -Quiet)) {
            Add-Content -Path $gitConfig -Encoding ASCII -Value "[credential `"https://github.com`"]`n`thelper =`n`thelper = !gh auth git-credential"
        }
    }
    Invoke-Native git @('fetch', '--quiet', '--prune', 'origin', "+refs/heads/${Branch}:refs/remotes/origin/$Branch") $RepoDir
    $remoteSha = Get-NativeOutput git @('rev-parse', "origin/$Branch") $RepoDir
    $shortSha  = $remoteSha.Substring(0, 8)
    $subject   = Get-NativeOutput git @('log', '-1', '--format=%s', "origin/$Branch") $RepoDir
    Write-Step "origin/$Branch = $shortSha $subject"

    $lastFile = Join-Path $StateDir 'last_uploaded.txt'
    $lastSha = if (Test-Path $lastFile) { "$(Get-Content $lastFile -Raw)".Trim() } else { '' }
    if (-not $Force -and $lastSha -eq $remoteSha) {
        Write-Step '前回アップロードから変更がないので終わります'
        Remove-Item $ErrorFile -Force -ErrorAction SilentlyContinue
        return
    }

    # package_links: "<リンク>|<リンク先>" を並べたファイル(例 etc/symlinks.txt)。
    # Packages/ に libs/ のパッケージへのリンクを張るプロジェクト用。git clean がリンク先まで
    # 消さないよう先にリンクだけ外し、checkout のあとでジャンクション(管理者権限が要らない)として張り直す。
    $linksFile = Get-Opt $cfg 'package_links' ''
    function Get-PackageLinks {
        $path = Join-Path $RepoDir $linksFile
        if (-not (Test-Path $path)) { throw "package_links のファイルがありません: $path" }
        foreach ($line in Get-Content -Encoding UTF8 $path) {
            $l = $line.Trim()
            if (-not $l -or $l.StartsWith('#')) { continue }
            $parts = $l.Split('|')
            if ($parts.Count -ne 2) { throw "package_links の書式が違います: $l" }
            $src = $parts[1] -replace '/', '\'
            if (-not ($src -match '^[A-Za-z]:' -or $src.StartsWith('\\'))) { $src = Join-Path $RepoDir $src }
            [pscustomobject]@{ Link = (Join-Path $RepoDir ($parts[0] -replace '/', '\')); Source = $src }
        }
    }
    function Remove-Link([string]$path) {
        $item = Get-Item -LiteralPath $path -Force -ErrorAction SilentlyContinue
        if ($item -and ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            [IO.Directory]::Delete($path)   # リンクだけを消す(リンク先は消さない)
        }
    }
    if ($linksFile -and (Test-Path (Join-Path $RepoDir $linksFile))) {
        foreach ($pl in Get-PackageLinks) { Remove-Link $pl.Link }
    }

    # 作業ツリーを origin/<branch> にそろえる(Library はビルド時間短縮のため残す)
    Invoke-Native git @('checkout', '--quiet', '--force', '-B', $Branch, "origin/$Branch") $RepoDir
    Invoke-Native git @('reset', '--quiet', '--hard', "origin/$Branch") $RepoDir
    $cleanArgs = @('clean', '-ffdxq')
    foreach ($e in $CleanExclude) { $cleanArgs += @('-e', $e) }
    Invoke-Native git $cleanArgs $RepoDir
    Invoke-Native git @('lfs', 'pull') $RepoDir

    if ($linksFile) {
        foreach ($pl in Get-PackageLinks) {
            if (Test-Path -LiteralPath $pl.Link) {
                Remove-Link $pl.Link
                if (Test-Path -LiteralPath $pl.Link) { throw "リンクを作る場所に別のものがあります: $($pl.Link)" }
            }
            if (-not (Test-Path -LiteralPath $pl.Source)) { throw "リンク先がありません: $($pl.Source)" }
            Write-Step "link: $($pl.Link) -> $($pl.Source)"
            New-Item -ItemType Junction -Path $pl.Link -Target $pl.Source | Out-Null
        }
    }

    $ProjectDir = (Resolve-Path (Join-Path $RepoDir $ProjectSubdir)).Path

    # ------------------------------------------------------------ 2. Unity でビルド
    $unityPath = Get-Opt $cfg 'unity_path' ''
    if (-not $unityPath) {
        # ProjectVersion.txt のバージョンの Editor を Unity Hub の既定の場所から探す
        $verFile = Join-Path $ProjectDir 'ProjectSettings\ProjectVersion.txt'
        $verLine = $null
        if (Test-Path $verFile) {
            $verLine = Select-String -Path $verFile -Pattern '^m_EditorVersion:\s*(\S+)' | Select-Object -First 1
        }
        if (-not $verLine) { throw "Unity のバージョンを読めません: $verFile (project_subdir を確かめてください)" }
        $ver = $verLine.Matches[0].Groups[1].Value
        $hubRoot = Get-Opt $cfg 'unity_hub_editor_root' 'C:\Program Files\Unity\Hub\Editor'
        $unityPath = Join-Path $hubRoot "$ver\Editor\Unity.exe"
        Write-Step "Unity $ver ($unityPath)"
    }
    if (-not (Test-Path $unityPath)) { throw "Unity が見つかりません: $unityPath (Unity Hub でこのバージョンを入れてください)" }

    if ($BuildOutput) {
        # 相対パスは Unity プロジェクトからの相対。絶対パスはそのまま使う
        $outDir = if ([IO.Path]::IsPathRooted($BuildOutput)) { $BuildOutput } else { Join-Path $ProjectDir $BuildOutput }
        if (Test-Path $outDir) { Remove-Item -Recurse -Force $outDir }
    }

    $unityArgs = @('-batchmode', '-quit', '-silent-crashes',
        '-projectPath', $ProjectDir,
        '-executeMethod', $ExecuteMethod,
        '-logFile', $UnityLog) + $BuildArgs
    Write-Step ("> Unity {0}" -f (Join-ProcessArgs $unityArgs))
    $sw = [Diagnostics.Stopwatch]::StartNew()
    $proc = Start-Process -FilePath $unityPath -ArgumentList (Join-ProcessArgs $unityArgs) -PassThru -WindowStyle Hidden
    $null = $proc.Handle   # 先にハンドルを取っておかないと、終了後に ExitCode が読めないことがある
    if (-not $proc.WaitForExit($TimeoutMin * 60 * 1000)) {
        Write-Step "Unity が $TimeoutMin 分で終わらないので止めます"
        & taskkill /PID $proc.Id /T /F | Out-Null
        throw 'Unity build timed out'
    }
    $proc.WaitForExit()
    Write-Step ("Unity exit {0} ({1:N1} 分)" -f $proc.ExitCode, $sw.Elapsed.TotalMinutes)
    if (Test-Path $UnityLog) {
        Get-Content $UnityLog -Tail 40 | ForEach-Object { "  | $_" } | Write-Host
    }
    if ($proc.ExitCode -ne 0) { throw "Unity build failed (exit $($proc.ExitCode)). ログ: $UnityLog" }

    if ($BuildOutput) {
        if (-not (Test-Path $outDir) -or -not (Get-ChildItem $outDir -Filter '*.exe' -ErrorAction SilentlyContinue)) {
            throw "ビルド結果が見つかりません: $outDir"
        }
        Write-Step "build output: $outDir"
    }

    # ------------------------------------------------------------ 3. Steam へアップロード
    $steam = Get-Opt $cfg 'steam' $null
    if ($SkipUpload -or $null -eq $steam -or -not (Get-Opt $steam 'enabled' $true)) {
        Write-Step 'Steam へのアップロードはしません'
        Remove-Item $ErrorFile -Force -ErrorAction SilentlyContinue
        return
    }
    if (-not $BuildOutput) { throw 'steam を使うときは build_output を設定してください' }

    $steamcmd = $steam.steamcmd_path
    if (-not (Test-Path $steamcmd)) { throw "steamcmd が見つかりません: $steamcmd" }

    $desc = "{0} {1} {2} {3}" -f (Get-Opt $steam 'description_prefix' 'nightly'), $Branch, $shortSha, (Get-Date -Format 'yyyy-MM-dd HH:mm')
    [string[]]$excludeList = Get-Opt $steam 'exclude' @('*.pdb')
    $exclusions = ($excludeList | ForEach-Object { "`t`t`t`"FileExclusion`" `"$_`"" }) -join "`r`n"
    $setLive = Get-Opt $steam 'set_live' ''
    $vdf = @"
"AppBuild"
{
	"AppID" "$($steam.app_id)"
	"Desc" "$desc"
	"ContentRoot" "$outDir"
	"BuildOutput" "$(Join-Path $SteamDir 'output')"
	"SetLive" "$setLive"
	"Preview" "$(if ($Preview) { 1 } else { 0 })"
	"Depots"
	{
		"$($steam.depot_id)"
		{
			"FileMapping"
			{
				"LocalPath" "*"
				"DepotPath" "."
				"recursive" "1"
			}
$exclusions
		}
	}
}
"@
    $vdfPath = Join-Path $SteamDir "app_build_$($steam.app_id).vdf"
    [System.IO.File]::WriteAllText($vdfPath, $vdf, (New-Object System.Text.UTF8Encoding($false)))
    Write-Step "vdf: $vdfPath"

    # キャッシュ済みのログイン情報を使う(初回は steam-login.ps1 で手動ログインしておく)。
    # ログイン情報が切れていると steamcmd はパスワードを聞いてくるので、入力待ちで止まらないよう
    # 標準入力を空にして起動し、時間がかかりすぎたら止める。
    $steamOut = Join-Path $LogDir "$Stamp-steamcmd.log"
    $steamErr = Join-Path $LogDir "$Stamp-steamcmd-err.log"
    $steamIn  = Join-Path $SteamDir 'empty-stdin.txt'
    Set-Content -Path $steamIn -Value $null
    $steamArgs = @('+login', $steam.account, '+run_app_build', $vdfPath, '+quit')
    Write-Step ("> steamcmd {0}" -f (Join-ProcessArgs $steamArgs))
    $sproc = Start-Process -FilePath $steamcmd -ArgumentList (Join-ProcessArgs $steamArgs) -PassThru -WindowStyle Hidden `
        -RedirectStandardInput $steamIn -RedirectStandardOutput $steamOut -RedirectStandardError $steamErr
    $null = $sproc.Handle   # 先にハンドルを取っておかないと、終了後に ExitCode が読めないことがある
    $steamTimedOut = -not $sproc.WaitForExit($SteamTimeoutMin * 60 * 1000)
    if ($steamTimedOut) {
        Write-Step "steamcmd が $SteamTimeoutMin 分で終わらないので止めます"
        & taskkill /PID $sproc.Id /T /F | Out-Null
    }
    $sproc.WaitForExit()
    $steamCode = $sproc.ExitCode
    $steamText = "$(Get-Content $steamOut -Raw -ErrorAction SilentlyContinue)"
    $steamText -split "`r?`n" | ForEach-Object { "  | $_" } | Write-Host
    if ($steamText -match 'Cached credentials not found|password:|Invalid Password|Steam Guard') {
        throw 'steamcmd にログインできませんでした。steam-login.ps1 で手動ログインし直してください'
    }
    if ($steamTimedOut) { throw "steamcmd timed out. ログ: $steamOut" }
    if ($steamCode -ne 0 -or $steamText -notmatch 'Successfully finished App(ID)? \d+ build') {
        throw "steamcmd failed (exit $steamCode). ログ: $steamOut"
    }

    if (-not $Preview) {
        Set-Content -Path $lastFile -Value $remoteSha -Encoding ASCII
        Write-Step "Steam にアップロードしました ($shortSha → $setLive)"
    } else {
        Write-Step 'プレビュービルドが通りました(何も送っていません)'
    }
    Remove-Item $ErrorFile -Force -ErrorAction SilentlyContinue
}
catch {
    $exitCode = 1
    Write-Host "ERROR: $($_.Exception.Message)" -ForegroundColor Red
    if ($recordError) {
        Set-Content -Path $ErrorFile -Value ("{0} {1}" -f (Get-Date -Format s), $_.Exception.Message) -Encoding UTF8
    }
}
finally {
    if ($lockStream) { $lockStream.Dispose() }
    Write-Step "done (exit $exitCode)"
    Stop-Transcript | Out-Null
}
exit $exitCode

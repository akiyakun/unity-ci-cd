<#
.SYNOPSIS
  Unity プロジェクトの生成物フォルダを、Microsoft Defender のリアルタイムスキャンから
  除外する(登録・更新 / 削除 / 確認)。ビルドを速くするためのもの。
.DESCRIPTION
  指定した Unity プロジェクトごとに、次のものを除外に登録します。
    Library の中身(PackageCache を除く) / Temp / obj / build
  Library\PackageCache には外部パッケージのコードが入るので、スキャンの対象に残します。

  Defender の除外は「そのフォルダ以下すべて」で、中の一部だけを対象に戻すことができません。
  そのため Library は丸ごとではなく、PackageCache 以外の子を 1 つずつ登録します。
    1. $PredefinedLibraryChildren(Unity 6 が作る主なもの)を、今は無くても登録する
    2. いま Library にあるフォルダ・ファイルも登録する
  Defender は存在しないパスも除外に登録できるので、1 はビルド前でも効きます。

  -Mode Register : 登録(更新)。足りないものを追加し、Library の下にある登録のうち
                   今回の登録対象に入らないもの(消えたファイル、手で足した深いパスなど)を外す
  -Mode Remove   : 削除。プロジェクトのフォルダ以下にある除外の登録を、すべて外す
                  (このスクリプトが登録したものかどうかは問わない。入れ子のプロジェクトの分も外れる)
  -Mode Show     : 確認。Defender に登録されている除外のうち、プロジェクトのフォルダ以下のものを表示する
  -ProjectPath と -Mode を省略して対話的に実行すると、フォルダ → どれにするか の順に聞きます。

  Defender の登録一覧は管理者でないと読み書きできないので、どのモードも管理者が必要です。
  管理者でなければ UAC で昇格し直し、昇格した側の出力をこのウィンドウに表示します。

  パスは ';' 区切りで渡すので、';' を含むフォルダ名は使えません。
  コマンドラインでは -ProjectPath を最後に置き、末尾に \ を付けないでください("D:\a\" の \" は引用符のエスケープになります)。
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File defender-exclusions.ps1 -Mode Show -ProjectPath D:\work\MyGame
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File defender-exclusions.ps1 -Mode Register -ProjectPath "D:\work\MyGame;D:\work\Other"
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File defender-exclusions.ps1 -Mode Remove -ProjectPath D:\work\MyGame
#>
[CmdletBinding()]
param(
    [ValidateSet('', 'Show', 'Register', 'Remove')][string]$Mode = '',
    # Unity プロジェクトのフォルダ(Assets と ProjectSettings があるところ)。';' 区切りで複数可
    [string[]]$ProjectPath = @(),
    # プロジェクトからの相対パスで、追加で除外するフォルダ・ファイル。';' 区切り
    [string[]]$ExtraPath = @(),
    # 昇格した側の出力を書くファイル(内部用。これがあるときは昇格して実行し直された側)
    [string]$LogPath = ''
)
$ErrorActionPreference = 'Stop'
$script:lines = New-Object System.Collections.Generic.List[string]

# エラーで止まったときも、昇格した側の出力を元のウィンドウに返す
trap {
    $m = "エラー: $($_.Exception.Message)"
    Write-Host $m -ForegroundColor Red
    if ($LogPath) { $script:lines.Add($m); [IO.File]::WriteAllLines($LogPath, [string[]]$script:lines, (New-Object Text.UTF8Encoding $true)) }
    exit 1
}

# Library の中で、スキャンの対象に残すもの
$KeepScanned = @('PackageCache')
# 今は無くても先に登録しておく Library の子(Unity 6 がインポート・ビルド中に作る主なもの)
$PredefinedLibraryChildren = @(
    'APIUpdater', 'ArtifactDB', 'ArtifactDB-lock', 'Artifacts', 'Bee', 'BuildCache', 'BuildInstructions',
    'BuildPlayerData', 'BuildProfiles', 'BurstCache', 'Il2cppBuildCache', 'PlayerDataCache',
    'PlayerScriptAssemblies', 'ScriptAssemblies', 'Search', 'ShaderCache', 'ShaderCache.db',
    'SourceAssetDB', 'SourceAssetDB-lock', 'SplashScreenCache', 'StateCache', 'TempArtifacts', 'UIElements'
)
# Library 以外に登録する、プロジェクト直下のもの(今は無くても登録する)
$ProjectChildren = @('Temp', 'obj', 'build')

# --- パスの扱い -------------------------------------------------------------
# -File で実行し直すと配列が 1 つの文字列で届くので、';' 区切りを配列に戻す
function Split-List([string[]]$list) { @($list | ForEach-Object { $_ -split ';' } | ForEach-Object { $_.Trim().Trim('"') } | Where-Object { $_ }) }
# 末尾の \ を落とす(ドライブのルート D:\ はそのまま)
function Remove-TrailingSlash([string]$p) { if ($p.Length -gt 3) { $p.TrimEnd('\') } else { $p } }
# PowerShell のカレント($PWD)基準で絶対パスにする
function Resolve-FullPath([string]$p) { Remove-TrailingSlash $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($p) }
# Defender の登録を比べるための形(環境変数を展開し、末尾の \ を落とす)
function Get-Normalized([string]$p) { Remove-TrailingSlash ([Environment]::ExpandEnvironmentVariables($p)) }
# path が base そのもの、またはその下にあるか(大文字・小文字は区別しない)
function Test-Under([string]$path, [string]$base) {
    $p = Get-Normalized $path; $b = Get-Normalized $base
    return ($p -ieq $b) -or $p.StartsWith($b.TrimEnd('\') + '\', [StringComparison]::OrdinalIgnoreCase)
}
function Test-Wildcard([string]$p) { $p.IndexOfAny([char[]]'*?') -ge 0 }

$ProjectPath = Split-List $ProjectPath
$ExtraPath = Split-List $ExtraPath

function Test-Admin {
    $id = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
    return $id.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}
function Test-Interactive { [Environment]::UserInteractive -and -not [Console]::IsInputRedirected }

# --- 対話で足りない引数を聞く ---------------------------------------------
if (-not $ProjectPath.Count) {
    if (-not (Test-Interactive)) { Write-Error '-ProjectPath に Unity プロジェクトのフォルダを指定してください。' }
    $ProjectPath = Split-List (Read-Host 'Unity プロジェクトのフォルダ(複数なら ; 区切り)')
    if (-not $ProjectPath.Count) { Write-Error 'フォルダが指定されませんでした。' }
}
if (-not $Mode) {
    if (-not (Test-Interactive)) { Write-Error '-Mode に Register・Remove・Show のどれかを指定してください。' }
    Write-Host ''
    Write-Host '  1) 登録(更新)'
    Write-Host '  2) 削除'
    Write-Host '  3) 確認(登録されている一覧を表示)'
    switch (Read-Host '番号を選んでください') {
        '1' { $Mode = 'Register' }
        '2' { $Mode = 'Remove' }
        '3' { $Mode = 'Show' }
        default { Write-Error '1・2・3 のどれかを選んでください。' }
    }
}

# --- プロジェクトと -ExtraPath の確認 ---------------------------------------
$projects = @($ProjectPath | ForEach-Object { Resolve-FullPath $_ } | Sort-Object -Unique)
# 昇格した側では確認しない(元の側で確認済み。ネットワークドライブは昇格した側から見えないことがある)
if (-not $LogPath) {
    foreach ($proj in $projects) {
        if (Test-Path -LiteralPath (Join-Path $proj 'ProjectSettings\ProjectVersion.txt')) { continue }
        # 登録はプロジェクトでなければ止める。削除・確認は、消したプロジェクトの登録を片付けられるように続ける
        if ($Mode -eq 'Register') { Write-Error "Unity プロジェクトのフォルダではありません(ProjectSettings\ProjectVersion.txt がない): $proj" }
        Write-Warning "Unity プロジェクトのフォルダではありません(ProjectSettings\ProjectVersion.txt がない)。このフォルダ以下の登録を扱います: $proj"
    }
    foreach ($e in $ExtraPath) {
        if ([IO.Path]::IsPathRooted($e)) { Write-Error "-ExtraPath はプロジェクトからの相対パスで指定してください: $e" }
        foreach ($proj in $projects) {
            $full = Resolve-FullPath (Join-Path $proj $e)
            $lib = Join-Path $proj 'Library'
            $bad = (-not (Test-Under $full $proj)) -or ($full -ieq $proj) -or ($full -ieq $lib)
            foreach ($k in $KeepScanned) {
                $keep = Join-Path $lib $k
                if ((Test-Under $full $keep) -or (Test-Under $keep $full)) { $bad = $true }
            }
            if ($bad) { Write-Error "-ExtraPath に指定できないパスです(プロジェクトの外、プロジェクトや Library そのもの、PackageCache を含むもの): $e" }
        }
    }
}

# --- 昇格 -------------------------------------------------------------------
if (-not (Test-Admin)) {
    Write-Host '管理者権限が必要なので、UAC で昇格して実行し直します。'
    $log = Join-Path $env:TEMP ("defender-exclusions-{0}.log" -f [guid]::NewGuid().ToString('N'))
    # 末尾に ; を付けて、最後のパスが \ で終わっても " をエスケープしないようにする
    $argList = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', "`"$PSCommandPath`"", '-Mode', $Mode,
        '-LogPath', "`"$log`"", '-ProjectPath', "`"$(($projects -join ';') + ';')`"")
    if ($ExtraPath.Count) { $argList += @('-ExtraPath', "`"$(($ExtraPath -join ';') + ';')`"") }
    try {
        $proc = Start-Process powershell.exe -Verb RunAs -ArgumentList $argList -Wait -PassThru -WindowStyle Hidden
    }
    catch {
        Write-Error 'UAC で昇格できませんでした(「いいえ」が選ばれた可能性があります)。'
    }
    if (Test-Path -LiteralPath $log) {
        Get-Content -LiteralPath $log -Encoding UTF8 | Write-Host
        Remove-Item -LiteralPath $log -ErrorAction SilentlyContinue
    }
    elseif ($proc.ExitCode -ne 0) {
        Write-Host "エラー: 昇格した側が出力を残さずに終了しました(終了コード $($proc.ExitCode))。" -ForegroundColor Red
    }
    exit $proc.ExitCode
}

# --- 出力(昇格した側はファイルにも書く) ---------------------------------
function Out-Line([string]$s = '') { Write-Host $s; $script:lines.Add($s) }
function Save-Log { if ($LogPath) { [IO.File]::WriteAllLines($LogPath, [string[]]$script:lines, (New-Object Text.UTF8Encoding $true)) } }

# --- 登録する項目を組み立てる -----------------------------------------------
function Get-Plan([string]$proj) {
    $lib = Join-Path $proj 'Library'
    $names = @($PredefinedLibraryChildren)
    if (Test-Path -LiteralPath $lib) { $names += @(Get-ChildItem -LiteralPath $lib -Force | ForEach-Object { $_.Name }) }
    $items = @($names | Sort-Object -Unique | Where-Object { $KeepScanned -notcontains $_ } | ForEach-Object { Join-Path $lib $_ })
    $items += @($ProjectChildren | ForEach-Object { Join-Path $proj $_ })
    $items += @($ExtraPath | ForEach-Object { Resolve-FullPath (Join-Path $proj $_) })
    return @($items | Sort-Object -Unique)
}
# Register で「このスクリプトが管理している」とみなす登録か
# (Library の下で PackageCache ではないもの、Temp・obj・build・-ExtraPath)
function Test-Managed([string]$path, [string]$proj) {
    $lib = Join-Path $proj 'Library'
    if ((Test-Under $path $lib) -and -not ((Get-Normalized $path) -ieq $lib)) {
        foreach ($k in $KeepScanned) { if (Test-Under $path (Join-Path $lib $k)) { return $false } }
        return $true
    }
    foreach ($n in $ProjectChildren) { if ((Get-Normalized $path) -ieq (Join-Path $proj $n)) { return $true } }
    foreach ($e in $ExtraPath) { if ((Get-Normalized $path) -ieq (Resolve-FullPath (Join-Path $proj $e))) { return $true } }
    return $false
}
# 登録済みかどうか(表記の違い: 末尾の \・環境変数・大文字小文字 を吸収する)
function Test-Registered([string]$item, [string[]]$current) {
    foreach ($c in $current) { if ((Get-Normalized $c) -ieq $item) { return $true } }
    return $false
}

function Get-Current {
    $pref = Get-MpPreference
    [pscustomobject]@{
        Paths     = @($pref.ExclusionPath | Where-Object { $_ })
        Processes = @($pref.ExclusionProcess | Where-Object { $_ })
        Hidden    = (@($pref.ExclusionPath) -match '^N/A').Count -gt 0
    }
}

# ここに来るのは管理者だけ
$current = Get-Current
if ($current.Hidden) { Write-Error 'この PC では、管理者でも Defender の除外の一覧を読めない設定になっています(組織のポリシー)。' }
$code = 0
foreach ($proj in $projects) {
    $lib = Join-Path $proj 'Library'
    $pkg = Join-Path $lib 'PackageCache'
    Out-Line ''
    Out-Line "== $proj"

    switch ($Mode) {
        'Show' {
            $paths = @($current.Paths | Where-Object { Test-Under $_ $proj } | Sort-Object)
            $procs = @($current.Processes | Where-Object { Test-Under $_ $proj } | Sort-Object)
            Out-Line "[Defender に登録されている除外(このフォルダ以下)] $($paths.Count + $procs.Count) 件"
            $paths | ForEach-Object { Out-Line "  $_" }
            $procs | ForEach-Object { Out-Line "  (プロセス) $_" }
            $plan = Get-Plan $proj
            $notYet = @($plan | Where-Object { -not (Test-Registered $_ $current.Paths) })
            if ($notYet.Count) {
                Out-Line "[まだ登録されていない項目(登録(更新)で追加されます)] $($notYet.Count) 件"
                $notYet | ForEach-Object { Out-Line "  $_" }
            }
            $stale = @($paths | Where-Object { (Test-Managed $_ $proj) -and ($plan -notcontains (Get-Normalized $_)) })
            if ($stale.Count) {
                Out-Line "[登録(更新)で外される項目] $($stale.Count) 件"
                $stale | ForEach-Object { Out-Line "  $_" }
            }
        }
        'Register' {
            $plan = Get-Plan $proj
            $add = @($plan | Where-Object { -not (Test-Registered $_ $current.Paths) })
            $del = @($current.Paths | Where-Object { (Test-Managed $_ $proj) -and ($plan -notcontains (Get-Normalized $_)) })
            if ($add.Count) { Add-MpPreference -ExclusionPath $add }
            if ($del.Count) { Remove-MpPreference -ExclusionPath $del }
            $current = Get-Current
            $missing = @($plan | Where-Object { -not (Test-Registered $_ $current.Paths) })
            Out-Line "追加 $($add.Count) 件 / 外した $($del.Count) 件 / 登録済み $($plan.Count - $missing.Count) / $($plan.Count) 件"
            $add | ForEach-Object { Out-Line "  + $_" }
            $del | ForEach-Object { Out-Line "  - $_" }
            if ($missing.Count) {
                Out-Line "警告: 登録されなかった項目が $($missing.Count) 件あります(組織のポリシーで管理されている可能性があります)"
                $missing | ForEach-Object { Out-Line "  ! $_" }
                $code = 1
            }
        }
        'Remove' {
            $paths = @($current.Paths | Where-Object { Test-Under $_ $proj } | Sort-Object)
            $procs = @($current.Processes | Where-Object { Test-Under $_ $proj } | Sort-Object)
            if ($paths.Count) { Remove-MpPreference -ExclusionPath $paths }
            if ($procs.Count) { Remove-MpPreference -ExclusionProcess $procs }
            $current = Get-Current
            $left = @(@($current.Paths) + @($current.Processes) | Where-Object { Test-Under $_ $proj })
            Out-Line "外した $($paths.Count + $procs.Count - $left.Count) 件"
            $paths | ForEach-Object { Out-Line "  - $_" }
            $procs | ForEach-Object { Out-Line "  - (プロセス) $_" }
            if ($left.Count) {
                Out-Line "警告: 外せなかった項目が $($left.Count) 件あります(組織のポリシーで管理されている可能性があります)"
                $left | ForEach-Object { Out-Line "  ! $_" }
                $code = 1
            }
        }
    }

    # PackageCache がスキャンされなくなる除外がないかを確かめる
    $plain = @($current.Paths | Where-Object { -not (Test-Wildcard $_) })
    $above = @($plain | Where-Object { -not (Test-Under $_ $proj) -and (Test-Under $proj $_) })
    $inside = @($plain | Where-Object { (Test-Under $_ $proj) -and ((Test-Under $pkg $_) -or (Test-Under $_ $pkg)) })
    $wild = @($current.Paths | Where-Object { Test-Wildcard $_ })
    if ($above.Count) { Out-Line "警告: プロジェクトを丸ごと含む除外があり、PackageCache もスキャンされません(このフォルダより上なので触りません): $($above -join ', ')" }
    if ($inside.Count) { Out-Line "警告: PackageCache(の一部)がスキャンされなくなる除外があります(削除で外せます): $($inside -join ', ')" }
    if ($wild.Count) { Out-Line "注意: ワイルドカードを含む除外があり、PackageCache に当たるかどうかは判定できません: $($wild -join ', ')" }
    if (-not ($above.Count + $inside.Count)) { Out-Line "PackageCache を除外する登録は見つかりませんでした: $pkg" }
}

# PackageCache のスキャンに関わる、パス以外の設定
if ($Mode -eq 'Show') {
    if ($current.Processes.Count) {
        Out-Line ''
        Out-Line "注意: プロセスの除外が $($current.Processes.Count) 件あります。そのプロセスが開くファイルは、PackageCache の中でもスキャンされません:"
        $current.Processes | ForEach-Object { Out-Line "  (プロセス) $_" }
    }
    if (-not (Get-MpComputerStatus).RealTimeProtectionEnabled) {
        Out-Line ''
        Out-Line '注意: Defender のリアルタイム保護がオフになっています。'
    }
}

Save-Log
exit $code

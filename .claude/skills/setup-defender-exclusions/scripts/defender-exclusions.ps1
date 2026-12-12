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
    1. $PredefinedLibraryChildren(Unity が作る主なもの)を、今は無くても登録する
    2. いま Library にあるフォルダ・ファイルも登録する
  Defender は存在しないパスも除外に登録できるので、1 はビルド前でも効きます。

  -Mode Register : 登録(更新)。足りないものを追加し、そのプロジェクトの Library の下で
                   もう要らなくなった登録(消えたファイルなど)を外す
  -Mode Remove   : 削除。プロジェクトのフォルダ以下にある除外の登録を、すべて外す
                  (このスクリプトが登録したものかどうかは問わない)
  -Mode Show     : 確認。Defender に登録されている除外のうち、プロジェクトのフォルダ以下のものを表示する
  -ProjectPath と -Mode を省略して対話的に実行すると、フォルダ → どれにするか の順に聞きます。

  Defender の登録一覧は管理者でないと読み書きできないので、どのモードも管理者が必要です。
  管理者でなければ UAC で昇格し直し、昇格した側の出力をこのウィンドウに表示します。
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File defender-exclusions.ps1 -ProjectPath D:\work\MyGame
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
    # 昇格した側の出力を書くファイル(内部用)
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

# -File で実行し直すと配列が 1 つの文字列で届くので、';' 区切りを配列に戻す
#(末尾の \ は昇格時の引数で " をエスケープしてしまうので落とす)
function Split-List([string[]]$list) { @($list | ForEach-Object { $_ -split ';' } | ForEach-Object { $_.Trim().Trim('"').TrimEnd('\') } | Where-Object { $_ }) }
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
    else {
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
}

# --- プロジェクトの確認 -----------------------------------------------------
$projects = @()
foreach ($p in $ProjectPath) {
    $full = [IO.Path]::GetFullPath($p).TrimEnd('\')
    if (-not (Test-Path (Join-Path $full 'ProjectSettings\ProjectVersion.txt'))) {
        Write-Error "Unity プロジェクトのフォルダではありません(ProjectSettings\ProjectVersion.txt がない): $full"
    }
    $projects += $full
}
$projects = @($projects | Sort-Object -Unique)

# --- 昇格 -------------------------------------------------------------------
if (-not (Test-Admin)) {
    Write-Host '管理者権限が必要なので、UAC で昇格して実行し直します。'
    $log = Join-Path $env:TEMP ("defender-exclusions-{0}.log" -f [guid]::NewGuid().ToString('N'))
    $argList = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', "`"$PSCommandPath`"", '-Mode', $Mode,
        '-ProjectPath', "`"$($projects -join ';')`"", '-LogPath', "`"$log`"")
    if ($ExtraPath.Count) { $argList += @('-ExtraPath', "`"$($ExtraPath -join ';')`"") }
    try {
        $proc = Start-Process powershell.exe -Verb RunAs -ArgumentList $argList -Wait -PassThru -WindowStyle Hidden
    }
    catch {
        Write-Error 'UAC で昇格できませんでした(「いいえ」が選ばれた可能性があります)。'
    }
    if (Test-Path $log) { Get-Content -Encoding UTF8 $log | Write-Host; Remove-Item $log -ErrorAction SilentlyContinue }
    exit $proc.ExitCode
}

# --- 出力(昇格した側はファイルにも書く) ---------------------------------
function Out-Line([string]$s = '') { Write-Host $s; $script:lines.Add($s) }
function Save-Log { if ($LogPath) { [IO.File]::WriteAllLines($LogPath, $script:lines, (New-Object Text.UTF8Encoding $true)) } }

# --- 登録する項目を組み立てる -----------------------------------------------
function Get-Plan([string]$proj) {
    $lib = Join-Path $proj 'Library'
    $names = @($PredefinedLibraryChildren)
    if (Test-Path $lib) { $names += @(Get-ChildItem $lib -Force | ForEach-Object { $_.Name }) }
    $items = @($names | Sort-Object -Unique | Where-Object { $KeepScanned -notcontains $_ } | ForEach-Object { Join-Path $lib $_ })
    $items += @($ProjectChildren | ForEach-Object { Join-Path $proj $_ })
    $items += @($ExtraPath | ForEach-Object { Join-Path $proj $_ })
    return @($items | Sort-Object -Unique)
}
# このスクリプトがそのプロジェクトについて管理する登録か
function Test-Managed([string]$path, [string]$proj) {
    $lib = (Join-Path $proj 'Library') + '\'
    if ($path.StartsWith($lib, [StringComparison]::OrdinalIgnoreCase) -and
        -not ($KeepScanned | Where-Object { $path -ieq (Join-Path $proj "Library\$_") })) { return $true }
    foreach ($n in @($ProjectChildren) + @($ExtraPath)) {
        if ($path -ieq (Join-Path $proj $n)) { return $true }
    }
    return $false
}

# プロジェクトのフォルダそのもの、またはその下にあるパスか
function Test-Under([string]$path, [string]$proj) {
    $p = $path.TrimEnd('\')
    return ($p -ieq $proj) -or $p.StartsWith($proj + '\', [StringComparison]::OrdinalIgnoreCase)
}
function Get-Current {
    $pref = Get-MpPreference
    [pscustomobject]@{
        Paths     = @($pref.ExclusionPath | Where-Object { $_ })
        Processes = @($pref.ExclusionProcess | Where-Object { $_ })
    }
}

# ここに来るのは管理者だけ
$current = Get-Current
$code = 0
foreach ($proj in $projects) {
    $pkg = Join-Path $proj 'Library\PackageCache'
    Out-Line ''
    Out-Line "== $proj"

    switch ($Mode) {
        'Show' {
            $paths = @($current.Paths | Where-Object { Test-Under $_ $proj } | Sort-Object)
            $procs = @($current.Processes | Where-Object { Test-Under $_ $proj } | Sort-Object)
            Out-Line "[Defender に登録されている除外(このフォルダ以下)] $($paths.Count + $procs.Count) 件"
            $paths | ForEach-Object { Out-Line "  $_" }
            $procs | ForEach-Object { Out-Line "  (プロセス) $_" }
            $notYet = @(Get-Plan $proj | Where-Object { $current.Paths -notcontains $_ })
            if ($notYet.Count) {
                Out-Line "[まだ登録されていない項目(登録(更新)で追加されます)] $($notYet.Count) 件"
                $notYet | ForEach-Object { Out-Line "  $_" }
            }
        }
        'Register' {
            $plan = Get-Plan $proj
            $managed = @($current.Paths | Where-Object { Test-Managed $_ $proj })
            $add = @($plan | Where-Object { $current.Paths -notcontains $_ })
            $del = @($managed | Where-Object { $plan -notcontains $_ })
            if ($add.Count) { Add-MpPreference -ExclusionPath $add }
            if ($del.Count) { Remove-MpPreference -ExclusionPath $del }
            $current = Get-Current
            $missing = @($plan | Where-Object { $current.Paths -notcontains $_ })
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
            $left = @($current.Paths + $current.Processes | Where-Object { Test-Under $_ $proj })
            Out-Line "外した $($paths.Count + $procs.Count) 件"
            $paths | ForEach-Object { Out-Line "  - $_" }
            $procs | ForEach-Object { Out-Line "  - (プロセス) $_" }
            if ($left.Count) {
                Out-Line "警告: 外せなかった項目が $($left.Count) 件あります(組織のポリシーで管理されている可能性があります)"
                $left | ForEach-Object { Out-Line "  ! $_" }
                $code = 1
            }
        }
    }

    # プロジェクトより上のフォルダの除外(親フォルダ丸ごとなど)は、PackageCache もスキャンされなくなる
    $cover = @($current.Paths | Where-Object { -not (Test-Under $_ $proj) -and (Test-Under $proj $_.TrimEnd('\')) })
    $libAll = @($current.Paths | Where-Object { $_.TrimEnd('\') -ieq (Join-Path $proj 'Library') -or (Test-Under $pkg $_.TrimEnd('\')) -and (Test-Under $_ $proj) })
    if ($cover.Count) { Out-Line "警告: プロジェクトを丸ごと含む除外があり、PackageCache もスキャンされません(このフォルダより上なので触りません): $($cover -join ', ')" }
    elseif ($libAll.Count -and $Mode -ne 'Remove') { Out-Line "警告: PackageCache もスキャンされなくなる除外があります: $($libAll -join ', ')(削除で外せます)" }
    else { Out-Line "スキャンの対象: $pkg" }
}

Save-Log
exit $code
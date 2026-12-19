---
name: setup-steam-nightly
description: Windows の PC に、Unity プロジェクトを毎日決まった時刻にビルドして Steam へアップロードする環境を作る。「Steam に毎日自動アップロード」「夜間ビルドを Steam に上げたい」「このPCを CI にして Steam に出す」などのときに使う。unitycicd パッケージ(CI.Build)を入れた Unity プロジェクトが対象。
---

# Steam 夜間ビルドのセットアップ

Windows のタスクスケジューラで `scripts/nightly.ps1` を毎日動かし、
対象ブランチに新しいコミットがあれば Unity でビルドして steamcmd で Steam にアップロードします。
GitHub Actions などの runner は使わず、この PC だけで完結します。

## できあがる構成

```
<CICD_ROOT>\                       例: C:\local\cicd
  tools\steam-nightly\             scripts\ の中身をコピーしたもの(全プロジェクト共通)
  tools\steamcmd\steamcmd.exe      steamcmd(ログイン情報もここにキャッシュされる)
  actions-runner\<name>\           GitHub Actions の runner(手順 7 を行ったときだけ)
  <name>\                          プロジェクトごとのフォルダ 例: itomon-survivors
    config.json                    設定
    repo\                          clone したリポジトリ(Library は残してビルドを速くする)
    logs\                          実行ログ・Unity ログ・steamcmd ログ
    state\last_uploaded.txt        最後にアップロードしたコミット
    state\last_error.txt           最後に失敗した理由
    steam\                         生成した app_build_*.vdf と steamcmd の出力
```

タスクスケジューラには `\CICD\<name> nightly`(毎日)と `\CICD\Lock after auto logon`(自動ログオン後にロック)が入ります。

## 手順

ユーザーの文章は日本語で書く。パスワードや Steam Guard コードは Claude が入力してはいけないので、その部分はユーザーにコマンドを渡して実行してもらう。

### 1. 現状を調べる
- `git`、`git lfs`、`gh auth status`(private リポジトリなら clone できるか)
- Unity Hub の Editor(`C:\Program Files\Unity\Hub\Editor\<ver>`)と、対象ブランチの `ProjectSettings/ProjectVersion.txt` のバージョンが合っているか。IL2CPP なら Visual Studio の C++ ワークロード(`vswhere -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64`)
- 既存の steamcmd や ContentBuilder の `scripts\*.vdf`(AppID / DepotID / SetLive の手がかり)
- プロジェクトの `Packages/manifest.json` に `com.akiyakun.unitycicd` が入っているか(`-executeMethod CI.Build` を使う)
- 電源設定(スリープ)と自動ログオンの状態

### 2. ユーザーに確認する(分からないものだけ)
- リポジトリ URL、対象ブランチ(既定 main)、Unity プロジェクトのサブフォルダ
- ビルドの種類: `build_args`(例 `--platform StandaloneWindows64 --buildmode Debug --inappdebug`)と出力先 `build_output`(Debug + IL2CPP なら `build/debug/Win_IL2CPP`)
- Steam: ビルド用アカウント名、AppID、DepotID、SetLive するブランチ(default ブランチには SetLive できないので beta ブランチ名)
- 実行時刻(既定 05:00)
- 自動ログオン+ロックにするか(タスクは「ログオン中のみ実行」で登録するので、PC はそのユーザーでログオンしている必要がある)

### 3. ファイルを置く
```powershell
$root = 'C:\local\cicd'
New-Item -ItemType Directory -Force "$root\tools\steam-nightly", "$root\<name>" | Out-Null
Copy-Item '<このスキル>\scripts\*.ps1' "$root\tools\steam-nightly" -Force
```
`scripts/config.sample.json` をもとに `<root>\<name>\config.json` を作る(UTF-8、BOM なし)。
`unity_path` を空にすると、毎回 ProjectVersion.txt のバージョンを Hub のフォルダから探す。
`build_output` は Unity プロジェクトからの相対パス(絶対パスも書ける)。
`unity_timeout_minutes`(既定 180)と `steam_timeout_minutes`(既定 60)を過ぎると Unity / steamcmd を止めて失敗にする。変えたら `register-tasks.ps1` を実行し直す(タスクの実行時間の上限をこの2つから決めているため)。
Packages/ に libs/ などへのリンクを張ってから開くプロジェクト(etc/setup.bat と etc/symlinks.txt を使う形)は、
`"package_links": "etc/symlinks.txt"` にする。nightly.ps1 が checkout のあとに同じリンクをジャンクションで張る
(setup.bat は管理者に昇格するので無人では使えない。リンクが無いと埋め込みパッケージにならず、テスト用アセンブリが外れてコンパイルエラーになることがある)。
private な GitHub リポジトリは `"git_credential": "gh"` にして、`gh auth login` 済みのログインで clone・fetch・git lfs を通す
(Git Credential Manager は無人実行だとダイアログを出そうとして失敗するため。nightly.ps1 は `GCM_INTERACTIVE=Never` でダイアログを止めている)。

### 4. steamcmd
```powershell
powershell -ExecutionPolicy Bypass -File $root\tools\steam-nightly\install-steamcmd.ps1 -Dest $root\tools\steamcmd [-From <既存の steamcmd.exe>]
```
`-From` が無いと Valve の公式 zip をダウンロードするので、その前にユーザーに確認する。
続けてユーザーに次を実行してもらい、パスワードと Steam Guard コードを入れてもらう(`Steam>` が出たら `quit`)。
```powershell
powershell -ExecutionPolicy Bypass -File C:\local\cicd\tools\steam-nightly\steam-login.ps1 -Config C:\local\cicd\<name>\config.json
```

### 5. 動作確認
1. ビルドだけ: `nightly.ps1 -Config <config> -Force -SkipUpload`(初回は Library の作成で時間がかかる)
2. Steam のプレビュー: `nightly.ps1 -Config <config> -Force -Preview`(何も送らずに VDF とログインを確かめる)
3. 本番: `nightly.ps1 -Config <config> -Force`。Steamworks のビルド一覧に `nightly <branch> <sha>` が出て、SetLive したブランチに入っていることを確かめてもらう。

結果は `logs\<日時>.log` と `state\last_error.txt` で確認する。`last_error.txt` は失敗したときだけ作られ、次に成功(変更なしで終わる場合も含む)すると消える。

### 6. タスクを登録する
```powershell
powershell -ExecutionPolicy Bypass -File $root\tools\steam-nightly\register-tasks.ps1 -Config $root\<name>\config.json -Name <name> -Time 05:00 [-LockAfterAutoLogon]
```
- 自動ログオンはユーザーにしてもらう: `netplwiz` で「ユーザーがこのコンピューターを使うには…」のチェックを外し、パスワードを入力(チェックが無いときは 設定 > アカウント > サインイン オプション の「Windows Hello サインインのみを許可する」をオフにする)。
- スリープしないようにする(ユーザーの了承を得てから): `powercfg /change standby-timeout-ac 0`
- `Start-ScheduledTask -TaskPath '\CICD\' -TaskName '<name> nightly'` で一度動かし、変更がなければ「変更がないので終わります」になることを確かめる。

### 7. GitHub から手動で動かせるようにする(任意)
PC の外(Mac やスマホ)から、Actions タブの「Run workflow」で nightly.ps1 を動かせるようにします。
CICD の PC から GitHub へ外向きにつなぐだけなので、ポート開放や VPN は要りません。GitHub のリポジトリが対象です。

1. runner を入れる(actions/runner の最新版を GitHub から取ってくるので、その前にユーザーに確認する):
   ```powershell
   powershell -ExecutionPolicy Bypass -File $root\tools\steam-nightly\register-runner.ps1 -Repo <owner/name> -Name <name>
   ```
   `<root>\actions-runner\<name>` に入り、ラベル `steam-nightly` だけで登録されます(既定のラベル self-hosted / Windows / X64 は付けないので、
   `runs-on: [self-hosted, Windows]` の既存のワークフローには拾われません)。タスクスケジューラの `\CICD\<name> runner` がログオン時に起動します。
2. `templates/steam-build.yml` を対象リポジトリの `.github/workflows/steam-build.yml` に置き、`env` のパスと `inputs.branch` の選択肢を合わせて、
   既定のブランチに入れてもらう(workflow_dispatch は既定のブランチにあるワークフローしか実行できない)。PR を作るのがよい。
3. 実行は Actions タブ > Steam build (manual) > Run workflow、または `gh workflow run steam-build.yml -R <owner/name> -f branch=develop -f mode=upload`。

選べるもの: ビルドするブランチ(`nightly.ps1 -Branch`)、upload / build-only / preview、force(既定オン)。
config.json と違うブランチを上げても set_live の先は同じなので、次の毎日のタスクで config.json のブランチがビルドし直されます。
毎日のタスクと重なったときは、あとから動いた方が「別の実行が動いています」で失敗します。

## 注意
- steamcmd のログイン情報が切れると `nightly.ps1` は「ログインできませんでした」で止まる(標準入力を空にして起動するので、パスワードの入力待ちにはならない)。`steam-login.ps1` でログインし直してもらう。
- 同じ PC で複数プロジェクトを動かすときは、時刻をずらして `register-tasks.ps1` を `-Name` を変えて実行する。同時実行は `state\running.lock` で防いでいる(プロジェクト単位)。
- 自動ログオン後のロックは「起動から10分以内のログオン」のときだけ掛かる。起動時刻はシステムログの Kernel-Boot イベント 27 でも見ているので、高速スタートアップが有効でも動く。
- パスワードを .bat や config.json に書かない。

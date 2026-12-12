---
name: setup-defender-exclusions
description: 指定した Unity プロジェクトの Library・Temp・obj・build を、Microsoft Defender のリアルタイムスキャンの除外に登録(更新)・削除して、ビルドを速くする。Library\PackageCache はスキャンの対象に残す。「Defender の除外」「ウイルス対策でビルドが遅い」「Unity プロジェクトをスキャン除外」などのときに使う。CI の PC にも開発用の PC にも使える。
---

# Defender の除外設定(Unity プロジェクト)

`scripts/defender-exclusions.ps1` で、指定した Unity プロジェクトの生成物を
Defender のリアルタイムスキャンの除外に登録・削除します。

## 登録するもの

プロジェクトごとに、次のものを登録します。

| 場所 | 登録のしかた |
|---|---|
| `Temp`、`obj`、`build` | フォルダごと(今は無くても登録する) |
| `Library` の中(`PackageCache` 以外) | 子を 1 つずつ。次の 2 つを合わせたもの |
| | (1) 事前に決めた一覧 `$PredefinedLibraryChildren`(Artifacts、Bee、ScriptAssemblies、ShaderCache、ArtifactDB など。今は無くても登録する) |
| | (2) いま `Library` にあるフォルダとファイル |
| `-ExtraPath` で指定したもの | プロジェクトからの相対パス(任意) |

- `Library\PackageCache` は外部パッケージのコードが入るので登録しない(スキャンの対象に残す)。
- Defender の除外は「そのフォルダ以下すべて」で、中の一部だけを対象に戻せないため、`Library` は丸ごと登録せず、子を 1 つずつ登録する。
- Defender は存在しないパスも登録できるので、(1) はビルド前のプロジェクトでも効く。
- 事前の一覧を変えたいときは、スクリプト先頭の `$PredefinedLibraryChildren` を編集する。

## モード

| モード | すること |
|---|---|
| `Register` | 登録(更新)。足りないものを追加し、そのプロジェクトの `Library` の下で要らなくなった登録(消えたファイルなど)を外す |
| `Remove` | 削除。プロジェクトのフォルダ以下にある除外の登録(フォルダ・ファイル・プロセス)を、このスクリプトが登録したものかどうかを問わず、すべて外す |
| `Show` | 確認。Defender に登録されている除外のうち、プロジェクトのフォルダ以下のものを表示する。まだ登録されていない予定の項目も表示する |

Defender の登録一覧は管理者でないと読み書きできないので、どのモードも UAC で昇格する。
人が直接実行して `-ProjectPath` と `-Mode` を省略すると、フォルダ → 番号のメニューの順に聞く。

## 手順

ユーザーの文章は日本語で書く。スキルを実行するたびに、次の順で聞く。それまでの会話から推測して省かない。

1. 対象の Unity プロジェクトのフォルダを聞く(`Assets` と `ProjectSettings` があるフォルダ。複数なら `;` 区切り)。
   ユーザーが同じ依頼の中でフォルダを書いていれば、聞かずにそれを使う。
2. 3 択を出す(AskUserQuestion などの選択の UI があれば使う。無ければ番号付きで出して返事を待つ)。
   1) 登録(更新)  2) 削除  3) 確認(登録されている一覧を表示)
   ユーザーが同じ依頼の中でモードをはっきり書いていれば、聞かずにそれを使う。
3. 選んだモードで実行する。UAC の確認が出るので、ユーザーに「はい」を押してもらう(Claude は押さない)。
   昇格した側の出力は、元のウィンドウ(Claude のシェル)に表示される。
   ```powershell
   powershell -ExecutionPolicy Bypass -File <このスキル>\scripts\defender-exclusions.ps1 -Mode <Register|Remove|Show> -ProjectPath "<フォルダ>"
   ```
4. 結果をユーザーに伝える。`Register` は「追加 / 外した / 登録済み」の件数を出す。登録・削除できなかった項目があると終了コード 1 で警告を出す(組織のポリシーで Defender が管理されているときなど)。

ビルド PC で毎回スキル置き場から実行しにくいときは、`scripts\defender-exclusions.ps1` を好きな場所(例 `C:\local\cicd\tools\defender-exclusions\`)にコピーして使ってよい。

## 注意

- Unity を上げたり初回ビルドをしたりすると `Library` に新しい子ができることがある。そのときはもう一度 `Register` する(事前の一覧にあるものは最初から登録済み)。
- どのモードでも、PackageCache までスキャンされなくなる除外(`Library` 丸ごと、プロジェクトより上のフォルダ丸ごとなど)があれば警告する。プロジェクトより上のフォルダの除外は削除でも触らないので、外すのはユーザーに任せる。
- 改ざん防止(Tamper Protection)がオンでも、組織に管理されていない PC なら管理者は除外を追加できる。
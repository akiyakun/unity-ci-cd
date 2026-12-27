# UnityCICD

# 導入手順
Packageを導入しUnityを起動します。

プロジェクトルートに`cicd_config.json`ファイルが存在するのを確認します。
存在しない場合はパッケージ側にある `Packages/com.akiyakun.unitycicd/External~/cicd_config.json` ファイルを手動でコピーしてください。

Player設定でシンボル`__USE_UNICICD_BUILDMENU__`を追加します。

`Assets/Editor`フォルダにProjectウィンドウの右クリックメニューから`Create > App > CICD > CICDBuildSettings`を選択し、ビルド設定ファイルを作成します。

# 更新手順(既存プロジェクト)
パッケージを更新したら以下を行います。
1. プロジェクト直下の`cicd_config.json`の`"version"`をパッケージのバージョン(`CICDConfig.CurrentVersion`)に書き換えます。書き換えるまではUnity起動時にエラーログが出ます。
2. `tools/`フォルダはUnity Editor起動時に自動で上書きコピーされます(`tools/cicd/cicd_version`がパッケージのバージョンより古い場合)。プロジェクト側で変更したファイルは上書きされるので注意してください。`tools/` の方が新しいとき(古い unity-ci-cd を使っている PC)はコピーせず、警告を出します。
3. `cicd_config.json`の`runners > unity_path`を現在使っているUnityのパスに合わせます。

## 1.2.10
* `run_tests.py` : 最後に、テストの結果(`Logs/tests_results.xml`)から件数と、落ちたテストの名前・メッセージ・スタックトレースを表示するようにした(ログの末尾400行だけでは、どのテストが落ちたか分からないことがあるため)。クラス全体の準備(`OneTimeSetUp` など)で落ちたときは、クラスの名前を 1 件だけ出す(件数の `failed` には、中のテストの数が入る)。前回の結果を表示しないように、Unity を起動する前に古い結果のファイルを消す
* `run_tests.py` : 制限時間の既定値を、環境変数 `CICD_IMPORT_TIMEOUT`・`CICD_TEST_TIMEOUT`(分)で変えられるようにした(`run_tests.bat` からは引数で渡せないため)。無ければ今までと同じ 30 分・20 分。長くするときは、CI のジョブのタイムアウトも合わせて長くする

## 1.2.9
* `tools/unity_yaml_diff` : Animator Controller(`.controller`)の差分を読めるようにした(一覧と textconv)。ステートは `Base Layer/idle`、遷移は `Base Layer/idle → walk` のように Animator ウィンドウでの呼び方で出し、遷移の順番と条件(`条件[0] = alert If`)、パラメーター(`パラメーター[alert] = Trigger`)を読める形にする。Animator ウィンドウでの位置は、標準のルール `animator-layout` で件数だけにする。`.unity`・`.prefab` の出力は前と同じ。プロジェクトの `.gitattributes` に `*.controller diff=unityyaml` を足すと、git diff・Fork でも読める形で出る(詳しくは `tools/unity_yaml_diff/README.md` の「Animator Controller」)
* `tools/unity_yaml_diff` : プロジェクトのルール(`unity_yaml_diff_rules.json`)に `list_names` を書くと、配列の要素を、要素の中の項目の値で名前を付けて出せるようにした(`items[3].count` → `items[sword].count`。入れ子の配列も)。要素は名前で合わせるので、並べ替えただけなら差分は出ない。一覧と textconv。書かなければ出力は前と同じ(詳しくは `tools/unity_yaml_diff/README.md` の「配列の要素に名前を付ける」)
* `UnityYamlDiffPackageTable` のコメントと 1.2.8 の説明を直した(Unity が裏にあっても `EditorApplication.update` は 1 秒に 10 回ほど呼ばれるので、表の書き出しは裏のままでも進む。前に出すまで呼ばれないのは `delayCall` だけ)

## 1.2.8
* Unity を開いたとき・パッケージが変わったときに、`Library/PackageCache` のアセットの guid とパスの表を `.git` の中(`unity_yaml_diff_packages_unity.json`)に書き出すようにした(`Editor/UnityYamlDiffPackageTable.cs`)。guid は AssetDatabase から聞き、`Samples~` など Unity が読まないフォルダの中だけ `.meta` を読む。重いところは別のスレッドで動かし、AssetDatabase に聞くのは 1 フレームに少しずつにして、Unity の起動を止めない。今ある表の鍵(PackageCache の中の名前)が同じなら、フォルダを辿らずに終わる。読めないフォルダ・`.meta` があったときは書かない。batchmode では何もしない
* 表の書き出しと textconv の登録(`UnityYamlDiffGitSetup`)を、`delayCall` を待たずに、`CICDSetup` が `tools/` をコピーした直後から別のスレッドで始めるようにした(1.2.7 では、Unity のウィンドウが裏にある間は `delayCall` が呼ばれず、前に出すまで登録されなかった)。表のうち AssetDatabase に聞くところは、メインのスレッドの `EditorApplication.update` で進める(Unity が裏にあっても 1 秒に 10 回ほど呼ばれるので、裏のままでも進む)
* `tools/unity_yaml_diff` : Unity が書いた表が今の `Library/PackageCache` のものなら、それを使うようにした(`.meta` を読まないので、Fork などで最初に差分を出すときが速くなる)。表が無い・合わない・壊れているときは今までどおり `.meta` を読む。出力は前と同じ

## 1.2.7
* Unity を開いたときに、`tools/unity_yaml_diff` を git の textconv(`diff.unityyaml.textconv`・`diff.unityyaml.cachetextconv`)に自動で登録するようにした(`Editor/UnityYamlDiffGitSetup.cs`。1 回の起動につき 1 回、batchmode では何もしない)。Python はフルパスで書き、textconv のキャッシュを作り直す鍵(`--key`。tools の版とプロジェクトの表の中身のハッシュ)を付ける。自分で入れた別の textconv は上書きしない。入れたくない PC は `git config --bool unityyaml.autosetup false`。詳しくは `tools/unity_yaml_diff/README.md` の「設定」
* `tools/unity_yaml_diff` : `--key` を受け取って読み捨てるようにした(git の textconv のキャッシュを作り直す合図)
* `tools/` のコピーは、パッケージのバージョンの方が新しいときだけにした。`tools/` の方が新しいとき(古い unity-ci-cd 本体を使っている PC)はコピーせず、「unity-ci-cd 本体を pull してください」と警告を出す

## 1.2.6
* `tools/unity_yaml_diff` : Unity やパッケージが自動で書き直す項目のルールを、コードから JSON に分けた(標準 `noise_rules.json`、プロジェクト `unity_yaml_diff_rules.json`。足す・同じ id で置き換える・`disable` で止める)。一覧の最後の行に、ルールごとの件数を出す。`--check-rules` で読めたルールと警告を確かめられる
* 標準のルール: 今までの `m_LocalAABB`・`m_SpriteTilingProperty`・`m_ShapeTexture` に、`m_EditorClassIdentifier` を足した。MeshFilter の `m_Mesh`(なし ↔ プレハブの値)は、同じ GameObject に Spine か 3D の TextMeshPro があるときだけにした

## 1.2.5
* `tools/unity_yaml_diff` : 作業ツリーを読むとき(一覧で作業ツリーと比べるとき、git・Fork の差分の作業ツリーの側)は、表に無い guid があれば、まだ git add していない .meta からも探すようにした(新しいスクリプトや、Unity の中で移動しただけのアセットの名前が出る)。探すのは見つからないときに 1 回だけで、git が一時フォルダのファイルを渡すコミットの側では探さない

## 1.2.4
* `tools/unity_yaml_diff` を追加した。Unity のシーン・プレハブ(.unity / .prefab)の git の差分を、階層パス・コンポーネント・値の変化の一覧にして出す Python のツール(標準ライブラリだけ、Python 3.9 以上)。git・Fork の差分の表示に使う `--textconv` もある。使い方は `tools/unity_yaml_diff/README.md`

## 1.2.3
* `run_tests.py` : Unity の起動に制限時間を付けた(`--importTimeout` 既定30分、`--testTimeout` 既定20分、0で無制限)。過ぎたら Unity を子プロセスごと終了させ、終了コード`124`で終わる。CI のジョブのタイムアウトで打ち切られると Unity が残り、次のジョブが起動直後に失敗するため
* `run_tests.py` : CI(環境変数`CI`がある)の Windows では、起動前に同じプロジェクトを開いたまま残っている Unity を終了させる
* `run_tests.py` : インポート段階で失敗したときに、その旨を一行表示するようにした

## 1.2.2
* `run_tests.py` : テストの前に `-batchmode -quit` でインポートだけ行う起動を挟むようにした(ログは`Logs/unity_import.log`)。`Library/`が空の初回に「Scene(s) Have Been Modified」のダイアログでテストが止まる(終了コード3)のを防ぐため。`--skipImport`で省略できる

## 1.2.1
* `run_tests.py` : Unityのログを`Logs/unity_tests.log`に出力して末尾を表示、Unityの終了コードをそのまま返す、`unity_path`が無い場合に案内を表示、引数のカンマ抜けを修正
* `run_tests.bat` / `run_tests.py` : テストアセンブリを複数指定できるようにした(`run_tests.bat PlayMode A.Tests;B.Tests`)
* GitLab CI 用のテンプレート`Templates~/GitLab CI/gitlab-ci.yml`を追加


## 対応
Unity 6(6000.0)以上。PlayerSettings は NamedBuildTarget を受け取るメソッドを使っています(BuildTargetGroup を受け取るメソッドは Unity 6 で古い扱いになり、警告が出るため)。

* Android
* iOS
* Windows
* macOS

## Testについて
テストジョブは用意していますが、テスト用のライブラリやアセットはこのプロジェクトでは扱いません。

## CIテンプレート
`Templates~` フォルダにCI設定のテンプレートがあります(Unity上では表示されないのでエクスプローラで直接開いてください)。
* `Templates~/GitHub Actions` : GitHub Actions 用（詳細は `doc/GitHub Actions.md`）
* `Templates~/GitLab CI/gitlab-ci.yml` : GitLab CI/CD 用（Windows の shell Runner で PlayMode テストを実行。リポジトリ直下に `.gitlab-ci.yml` としてコピーして使う）

# ビルド情報を実行中に読む(BuildInfo)
パッケージ 1.1.0 から、ビルドのときに書き出すビルド情報(`StreamingAssets/build_info.txt`。ビルドの日時と Git のコミット情報)を、実行中に読めるようにしました(`Runtime/BuildInfo.cs`、アセンブリ `UnityCICD.Runtime`、namespace `UnityCICD`)。
```csharp
var text = await UnityCICD.BuildInfo.LoadTextAsync(cancellationToken);
```
* UnityWebRequest で読むので、Android(`jar:file://`)・WebGL(`http://`)の StreamingAssets も読めます。戻り値は Unity の `Awaitable<string>` です(UniTask などには依存しません)
* ファイルが無いとき・読めないとき・キャンセルしたときは空文字を返します(例外もログも出しません)。Publish のビルドではファイルを書かないので、空文字になります
* Editor でファイルが無いときは、今の Git の情報(`Git.GetCommitInfo()`)を返します(`Editor/BuildInfoEditorTextProvider.cs` が渡します)。日時は Play した時刻です。git を何度も起動しないよう、Play を始めるたびに 1 回だけ取ります
* git のコマンドが使えない PC と、Git 管理外のプロジェクトでは空文字です(`git rev-parse --is-inside-work-tree` で確かめます。`Git.GetCommitInfo()` が `Debug.LogError` を出して Play が止まったり、中身の無い行を返したりするのを防ぐため)
* 実行中(Play 中・ビルド)に使います。フレームを待ちながら読むので、Play していない Editor から呼ぶと、Editor が裏にあるときに終わらないことがあります
* `LoadFileTextAsync()` に渡すパスは、絶対パスか URI(`jar:file://`、`http://`)にします。相対パスや空文字は空文字を返します
* 読むのは初期値の場所だけです。BuildSettings の `BuildInfoTextPath` を変えると読めなくなります
* 使うアセンブリの `references` に `UnityCICD.Runtime` を足します(`autoReferenced` は false)。UnityWebRequest を使うので、パッケージの依存に `com.unity.modules.unitywebrequest` を入れています
* afl(0.4.0 以上)の `UIBuildInfoView`(画面の隅に出すプレハブ)とデバッグメニューは、これで読んで表示します(afl の `docs~/BuildInfo/_Index_BuildInfo.md`)

# 「Development Build」の文字
パッケージ 1.7.0 から、Development Build のとき画面の右下に出る「Development Build」の文字を、既定で出さないようにしました(`Runtime/DevelopmentWatermark.cs`)。文字の表示だけを変えるので、スクリプトのデバッグなど Development Build の機能はそのまま使えます。

* 出すときは、ビルドメニューの `Show Watermark` をオンにします(`Development Build` がオンのときだけ選べます。設定はプロジェクトの `Library/` に、プラットフォームごとに覚えます)
* コマンドラインでは、Unity に渡す引数(`CI.Build` の引数)に `--options ShowDevelopmentWatermark` を付けます(`tools/build/unity.py` からは渡せません)
* ビルドメニューを使わずに Unity の Build Profiles からビルドしたときも、文字は出ません。出すときは、Player Settings の Scripting Define Symbols に `__SHOW_DEVELOPMENT_WATERMARK__` を足します

# シンボル
__DEBUG__
デバッグビルド(Debug)のときに定義される。

__RELEASE__
リリースビルド(Release)とパブリッシュビルド(Publish)のときに定義される。

__PUBLISH__
本番用(Publish)のときに定義される。Publish では `__DEBUG__`・`__TESTS__`・`__INAPPDEBUG__` は定義されない(InAppDebug オプションを指定しても外される)。

__INAPPDEBUG__
InAppDebug オプションを付けてビルドしたときに定義される(Debug・Release のみ)。

__SHOW_DEVELOPMENT_WATERMARK__
ShowDevelopmentWatermark オプションを付けてビルドしたときに定義される(上の「「Development Build」の文字」)。

__TESTS__
テスト用。Debug・Release・Publish のビルドでは外される。

__USE_UNICICD_BUILDMENU__
本ライブラリで用意しているビルドメニューを使用する。



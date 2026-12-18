# unity_yaml_diff

Unity のシーン・プレハブ・Animator Controller（.unity / .prefab / .controller）の git の差分を、人が読める形にするツールです。
fileID を GameObject の階層パス・コンポーネント名（.controller はステート・遷移の名前。下の「Animator Controller」）に、guid をアセットのパスに引き直します。Unity は使いません。

必要なもの: Python 3.9 以上と git（ほかのパッケージは要りません）。下の例の `python` は、Mac などで `python3` という名前のときは読み替えます。

## 一覧を出す

リポジトリの中で実行します。

```
python tools/unity_yaml_diff/unity_yaml_diff.py                 # HEAD と作業ツリー
python tools/unity_yaml_diff/unity_yaml_diff.py --cached        # HEAD とステージ
python tools/unity_yaml_diff/unity_yaml_diff.py develop..HEAD   # 2 つのコミット（git と同じく、A.. は A と HEAD、..B は HEAD と B）
python tools/unity_yaml_diff/unity_yaml_diff.py A B -- path/to/X.unity
python tools/unity_yaml_diff/unity_yaml_diff.py --json ...      # JSON で出す（CI 用）
python tools/unity_yaml_diff/unity_yaml_diff.py --check-rules   # 自動で変わる項目のルールを確かめる
```

- 同じ変更が 3 個以上の物に並ぶときは 1 行にまとめます。
- Unity が自動で書き直す項目（m_LocalAABB など）は、ルールごとの件数だけを最後に出します（下の「自動で変わる項目をまとめる・出さないルール」）。
- 名前の後ろの `#1` `#2` は、同じ親の下に同じ名前が複数あるときの、ヒエラルキーの上からの順番です。
- `A...B`（3 つの点）は使えません。
- 作業ツリーと比べるときは、表に無い guid（新しいスクリプトや、Unity の中で移動しただけのアセット）を、まだ git add していない .meta からも探します。

## git diff・Fork の差分を読める形にする（textconv）

`--textconv ファイル` は、1 つのファイルを「階層パス (コンポーネント).項目 = 値」の行にして出します。
git の textconv に登録すると、`git diff`・`git log -p`・Fork の差分が YAML の代わりにこの行で出ます。

### 設定（Unity を開くと自動で入ります）

unity-ci-cd 1.2.7 からは、Unity を開いたとき（1 回の起動につき 1 回）に、リポジトリの git の設定（自分の PC の .git/config。worktree も共通）へ次の 2 つを自動で入れます（`Editor/UnityYamlDiffGitSetup.cs`）。

```
diff.unityyaml.textconv      = "C:/Path/To/python.exe" -B tools/unity_yaml_diff/unity_yaml_diff.py --key 1.2.7-a1b2c3d4 --textconv
diff.unityyaml.cachetextconv = true
```

- Python はフルパスで書きます（Fork などのアプリから git を動かしたときに、PATH の違いで別の Python や Microsoft Store の仮の python が動かないように）。
  Windows は `py -3`、無ければ `python`、Mac は `python3` を実際に動かして、Python 3.9 以上で、Microsoft Store の仮の python（`WindowsApps` の中）でないものを使います。
  見つからないときは設定を入れず、Console に警告を 1 行出します（textconv が動かないと Fork が固まって見えるため）。前に自動で入れた設定の Python が無くなっていたときは、その設定を外します。
- git は textconv をリポジトリのいちばん上のフォルダから動かすので、ツールのパスはそこからの相対です。Unity プロジェクトがリポジトリの下のフォルダ（例 `MyGame/`）にあるときは `MyGame/tools/unity_yaml_diff/unity_yaml_diff.py` になります。
- `-B` で `__pycache__` を作りません。
- 今の値と同じなら書きません。今の値が空か、`unity_yaml_diff.py` を含むときだけ書き換えます。自分で別の textconv を入れているときは、そのままにします。
- 自動で入れたくない PC では `git config --bool unityyaml.autosetup false` にします（何もしなくなります）。
- git が無い・リポジトリの外のときは、Console に警告を 1 行出して何もしません。batchmode（CI など）でも何もしません。
- 同じリポジトリの worktree は git の設定とキャッシュを共有するので、鍵は最後に Unity を開いた worktree のものになります。worktree ごとに tools の版やプロジェクトの表が違うと、開くたびにキャッシュが作り直され、ほかの worktree の差分が違うルールで残ることもあります（そのときは下の `git update-ref -d …` で消します）。
- 1.2.7 より前の `unity_yaml_diff.py` は `--key` を知らずに失敗します。`.gitattributes` に `diff=unityyaml` を足すのは、tools が 1.2.7 以上になってからにします（.gitattributes は作業ツリーのものを使うので、`diff=unityyaml` を足す前のブランチでは textconv は動かず、困りません）。
- 手で入れるときは、上の形（Python のパスは自分の PC のもの）で `git config diff.unityyaml.textconv "…"` と `git config diff.unityyaml.cachetextconv true` を実行します。

### キャッシュと --key

- `cachetextconv true` にすると、変換した結果を git が残すので、同じコミットの 2 回目からはほぼ一瞬で出ます（作業ツリーの変更は毎回変換します）。
- `--key` は git の textconv のキャッシュを作り直す合図です。ツールは値を読み捨てます（一覧でも textconv でも。`--textconv` の前後どちらに書いても構いません）。
  git はキャッシュ（`refs/notes/textconv/unityyaml`）を textconv のコマンドの文字列で見分け、違えば捨てて作り直します（git の notes-cache.c）。
- 自動の設定では、鍵を「unity-ci-cd の版（`tools/cicd/cicd_version`）- プロジェクトの表（リポジトリのいちばん上と Unity プロジェクトのいちばん上の `unity_yaml_diff_rules.json`・`unity_yaml_diff_names.json`）の中身の短いハッシュ」にします。ツールの版やプロジェクトの表が変わると、次に Unity を開いたときに鍵が変わり、前のコミットの差分も新しいルールで作り直されます。
- git が残すのは「そのコミットのファイルを変換した結果」です。元のプレハブ・スクリプト（`[DisplayName]`）・アセットの名前や場所が変わったときは鍵が変わらないので、前のコミットの名前が古いままに見えたら、`git update-ref -d refs/notes/textconv/unityyaml` で残っている結果を消します。
- ツールも `.git` の中に次のキャッシュを残して使い回します。どれも消して構いません（次に作り直します）。
  - `unity_yaml_diff_guids/` : `.meta` の guid の表。版ごとに 1 ファイル、新しい 6 件
  - `unity_yaml_diff_prefabs/` : 元のプレハブを読んだ結果。中身ごとに 1 ファイル、全体で 200 MB まで（古いものから消す）。鍵はプレハブの中身なので、プレハブを直せば読み直します
  - `unity_yaml_diff_packages.json` : git で管理していないパッケージ（`Library/PackageCache`）の guid の表。パッケージの版が変わったら作り直します
  - `unity_yaml_diff_packages_unity.json` : 上と同じ表を、Unity が開いたとき・パッケージが変わったときに書いたもの（unity-ci-cd 1.2.8 から。`Editor/UnityYamlDiffPackageTable.cs`）。今の `Library/PackageCache` のものなら、ツールはこちらを使って `.meta` を読みません（冷えたディスクでは、全部読むのに数十秒〜数分かかるため）。Unity を開いていない PC や CI、`Library/PackageCache` のある Unity プロジェクトがリポジトリに 2 つ以上あるときは、今までどおり `.meta` を読みます

### 対象のファイル（.gitattributes）

上の設定だけでは効きません。.gitattributes（または .git/info/attributes）に次を足します。

```
*.unity      diff=unityyaml
*.prefab     diff=unityyaml
*.controller diff=unityyaml
```

- `*.controller` は unity-ci-cd 1.2.9 から読めます。それより前の tools では、ステート・遷移の名前が付かず「(このファイル) (AnimatorState)」のような行になります（失敗はしません）。

- 元の YAML を見たいときは `git diff --no-textconv` を使います。
- 読めないファイルは、元の中身をそのまま出します（失敗で止まりません）。
- 古い版を表示するときも、アセットの名前は今の作業ツリーの .meta から引きます。
- git が作業ツリーのファイルをそのまま渡したとき（作業ツリーの側。ステージや HEAD と中身が同じときはコミットの側でも渡されることがあります）だけ、まだ git add していない .meta からも名前を探します。
- Unity の中で移動しただけで git add していないアセットは、作業ツリーの側だけ新しい場所の名前になり、コミットの側と名前が違って、変わっていない行まで差分に出ることがあります。git add すればそろいます。

## Animator Controller（.controller）

.controller には GameObject の階層が無いので、物の名前を Animator ウィンドウでの呼び方で付けます（`core/animator.py`）。

| 物 | 名前の例 |
| --- | --- |
| ステートマシン | `Base Layer`（レイヤーの名前）、サブステートマシンは `Base Layer/Event` |
| ステート | `Base Layer/idle` |
| 遷移 | `Base Layer/idle → walk`、`Base Layer/Any State → dead`、`Base Layer/Entry → idle`、`Base Layer/attack → Exit`。遷移先は遷移元と同じステートマシンからの名前（`Base Layer/idle → Event/EV_01_01`）。外のステートマシンの物なら全部の名前（`Base Layer/Event/EV_01_01 → Base Layer/idle`） |
| BlendTree | ステートの下（`Base Layer/move/Blend Tree`） |
| StateMachineBehaviour | 付け先の名前（`Base Layer/idle (MyBehaviour)`） |
| ファイルの中の AnimationClip など | 自分の名前 |
| コントローラー | 自分の名前（`Player_Controller (AnimatorController)`） |

- 遷移には「順番」（遷移元の一覧の何番目か。Unity はこの順に調べます）と「条件」（`条件[0] = alert If`、`条件[1] = speed Greater 0.5`）を出します。遷移先を変えると、一覧では「遷移先」の変更として出ます。
- コントローラーのパラメーターとレイヤーは名前ごとに出します（`パラメーター[alert] = Trigger`、`パラメーター[speed] = Float 0`、`レイヤー[Base Layer].m_DefaultWeight = 0`）。レイヤーは並び順に意味があるので「順番」も出します（`レイヤー[Base Layer].順番 = 1`）。一覧では、パラメーター・レイヤーを足す・消すと「追加」「削除」で出ます。
- 遷移に名前（`m_Name`）を付けているときは「名前」も出します。
- ステートの一覧（`m_ChildStates`）の並び順と、ファイルの中の物の並び順は見ません（並べ替えだけなら差分は出ません）。
- Animator ウィンドウでの位置（`m_ChildStates`・`m_ChildStateMachines`・`m_AnyStatePosition`・`m_EntryPosition`・`m_ExitPosition`・`m_ParentStateMachinePosition`・ステートの `m_Position`）は、標準のルール `animator-layout` で件数だけにします。
- 同じ名前の物が複数あるときは `#1` `#2` を付けます。遷移（同じ遷移元・遷移先が 2 本以上）は遷移元の一覧の順、BlendTree は親の一覧の順、ほか（同じ名前のクリップなど）は fileID の順です。
- 「順番」は遷移元の一覧の何番目かなので、前に 1 本足す・消すと、後ろの遷移の「順番」も変わったと出ます（Unity が調べる順が変わったことを表します）。
- どこからも引かれていない遷移（Unity が消し忘れたもの）は `? → idle` のように出ます。

## インスペクターでの名前（[…]）

一覧と textconv では、項目の後ろにインスペクターでの名前を添えます（例 `.m_LocalPosition.x [Position X]`、`.m_SortingOrder [Order in Layer]`）。元の名前と同じになるとき（`memo` と `Memo` など）は付けません。

名前は次の順に決めます。

1. 表（下）。項目のいちばん長く一致した所までを表の名前にし、残りは 2・3 で作って「 > 」でつなぎます（`Main > Start Lifetime`）。
2. 自分たちのスクリプトは、.cs の `[DisplayName("…")]`（`LabelText`・`InspectorName` も）。
3. Unity と同じ規則（`m_`・`_` を取って単語に分け、頭を大文字）。

### 表の書き方と置き場所

- ツールに入っている表: `inspector_names.json`（Unity の標準のコンポーネント。unity-ci-cd から配るので、プロジェクトでは書き換えない）
- プロジェクトの表: `unity_yaml_diff_names.json`（無くてもよい）。リポジトリのいちばん上か、Unity プロジェクトのいちばん上（`tools/` と同じ所）に置きます。こちらが優先です。カスタムエディターで見た目を変えている項目や、表に無い標準の項目はここに足します。

```json
{
  "Transform": { "m_LocalPosition": "Position" },
  "ParticleSystem": { "InitialModule": "Main", "InitialModule.startLifetime": "Start Lifetime" },
  "MyComponent": { "speedCurve": "速さのカーブ" },
  "*": { "m_SortingOrder": "Order in Layer" }
}
```

- 型名はコンポーネントの名前（一覧の `(Transform)` の中）。`"*"` はどの型にも効きます。
- 項目は `.` 区切りで書き、`[0]` などの番号は書きません。x・y・z・w は書かなくても「Position X」のように付きます。

## 自動で変わる項目をまとめる・出さないルール

Unity やパッケージが勝手に書き直す項目は、ルールで「件数だけ出す」か「出さない」にします。

- ツールに入っているルール: `noise_rules.json`（unity-ci-cd から配るので、プロジェクトでは書き換えない）
- プロジェクトのルール: `unity_yaml_diff_rules.json`（無くてもよい。配列の要素に名前を付ける `list_names` も同じファイルに書きます。下の「配列の要素に名前を付ける」）。置き場所は名前の表と同じです（リポジトリのいちばん上と、Unity プロジェクトのいちばん上。両方にあれば両方読み、後の Unity プロジェクトの方が同じ id を上書きします）。標準のルールに足されます。

一覧では、まとめた件数をルールの `label` ごとに、ファイルの最後の行に出します（例 `（Unity が自動で作る項目の変更 3 件は省略: m_LocalAABB 2 件, m_ShapeTexture 1 件）`）。
textconv では、当たった行を出しません（件数も出ません）。

標準のルール:

| id | 対象 |
| --- | --- |
| `auto-local-aabb` / `auto-sprite-tiling` / `auto-shape-texture` | `m_LocalAABB`・`m_SpriteTilingProperty`・`m_ShapeTexture`（形やスプライトから計算される） |
| `runtime-mesh` | MeshFilter のメッシュが「なし」とプレハブの値の間で変わっただけで、同じ GameObject に Spine（SkeletonAnimation など）か 3D の TextMeshPro があるとき |
| `animator-layout` | Animator Controller のステート・ステートマシンの、Animator ウィンドウでの位置（上の「Animator Controller」） |
| `editor-class-identifier` | `m_EditorClassIdentifier`（スクリプトの名前・場所を変えると Unity が書き直す） |

### 書き方

```json
{
  "disable": ["標準のルールの id"],
  "rules": [ { "id": "…", "action": "collapse", "label": "…", "property": "…" } ]
}
```

| キー | 意味 |
| --- | --- |
| `id` | ルールの名前（必須。半角の英数字と `_` `.` `-`）。標準と同じ id を書くと、標準のルールを置き換えます |
| `action` | `collapse`（件数だけ出す）か `ignore`（出さない・数えない）（必須） |
| `label` | 最後の行と `--json` の `auto_changed` に出す名前（`collapse` では必須） |
| `property` | 項目（必須）。`.` 区切りで先頭から書き、`[0]` などの番号は書きません。その下の項目にも効きます |
| `component` | コンポーネントの名前（一覧の `( )` の中。スクリプトは .cs のファイル名）。省略するとどれにも効きます |
| `values` | 古い値と新しい値が両方この中のときだけ効きます（片方の版に項目が無いときは、ある側だけで見ます）。`none`＝なし（参照なし・空の値）、`prefab`＝プレハブの値（上書きなし）。ほかは一覧に出る値の文字そのもの（数も `"0"` のように文字で書く） |
| `same_object_has` | 同じ GameObject に、このどれかのコンポーネントがあるときだけ効きます。プレハブの中の物は元のプレハブ（入れ子・バリアントも）まで見ます。`guid:…` でスクリプトの guid も書けます（パッケージが手元に無くて名前を引けないとき用） |
| `object` | 階層パス（一覧に出る形）。例 `*/Editor` |
| `prefab` | その物が入っているプレハブのパス。置いたインスタンス・入れ子・バリアントでも効きます。例 `*/Prefabs/Enemies/*.prefab` |
| `file` | 差分を取るシーン・プレハブのパス（textconv では元のパスが分からないので、このキーのあるルールは効きません） |
| `note` | 説明（読みません） |

- `property` から `file` までは、文字列か、文字列の配列（どれか 1 つに合えば合う）で書きます。`values` 以外は `*`（何文字でも）と `?`（1 文字）が使えます。
- 書いた条件を全部満たしたときに効きます。上から順に見て、先に当たったルールを使います（プロジェクトで足したルールが先）。
- パスはリポジトリのいちばん上からのパスと比べるので、`*/Prefabs/Enemies/*.prefab` のように先頭を `*` にします。
- `values` の値は表示の文字で比べます。上書きの行は x・y・z が別の行なので `"(0, 0, 0)"` は上書きには合いません。長い文字列や `-0` は一覧と textconv で表示が違うので、両方に同じように効かせたいときは使わないでください。
- 効くのは「~ 変更」の行と、新しく置いたプレハブの「設定」の行です。物・コンポーネントの追加や削除は、いつも出ます。
- 書き方を間違えたルール（知らないキーがあるルールも）は使いません。一覧のときに警告を出します。textconv は警告を出さず、そのルールなしで動きます。
- `python tools/unity_yaml_diff/unity_yaml_diff.py --check-rules` で、読んだファイル・使うルール・警告を確かめられます（警告があれば終了コード 1）。
- textconv では、プレハブのファイルそのものを開いたときは、そのファイルのパスが分からないので、`prefab` はそのファイルの中に直接ある物には当たりません（一覧では当たります）。
- `same_object_has` は、その物が書かれているプレハブ（か、今のファイル）の中のコンポーネントを見ます。プレハブの物に、外側のプレハブやシーンで後から足したコンポーネントは見ません。
- プロジェクトのルールを変えたときは、次に Unity を開くと前のコミットの差分も作り直されます（上の「キャッシュと --key」）。Unity を開かずに確かめるときや、自動の設定を使っていないときは、`git update-ref -d refs/notes/textconv/unityyaml` で残っている結果を消します。

### 例

標準のルール（実行時にメッシュを作るもの。guid の行は省略）:

```json
{
  "id": "runtime-mesh",
  "action": "collapse",
  "label": "m_Mesh（MeshFilter）",
  "component": "MeshFilter",
  "property": "m_Mesh",
  "values": ["none", "prefab"],
  "same_object_has": ["SkeletonAnimation", "SkeletonMecanim", "SkeletonRenderer", "SkeletonPartsRenderer", "TextMeshPro", "TMP_SubMesh"]
}
```

プロジェクトのルール（`unity_yaml_diff_rules.json`）。敵のプレハブの中で、エディタの表示用に自動で入れ替える子（`EditorPreview`）の絵を件数だけにし、標準のルールを 1 つ止める（`m_EditorClassIdentifier` の行も出す）:

```json
{
  "disable": ["editor-class-identifier"],
  "rules": [
    {
      "id": "enemy-editor-preview",
      "action": "collapse",
      "label": "エディタ用の表示",
      "component": "SpriteRenderer",
      "property": ["m_Sprite", "m_FlipX"],
      "object": "*/EditorPreview",
      "prefab": "*/Prefabs/Enemies/*.prefab"
    }
  ]
}
```

Spine を継承した自分たちのクラスを `runtime-mesh` に足すときは、同じ id でルールを書き直します（`same_object_has` に自分のクラス名を足す。標準の中身は `noise_rules.json` から写す）。

## 配列の要素に名前を付ける（list_names）

配列の要素は、ふつう `items[3].count` のように番号で出ます。要素の中に名前の項目があれば、プロジェクトのルール（`unity_yaml_diff_rules.json`）の `list_names` に書くと、その値で出せます（`items[sword].count`）。
要素は名前で合わせるので、並べ替えただけなら差分は出ず、途中に足しても後ろの要素がずれて見えません。一覧と textconv の両方に効きます。

```json
{
  "list_names": [
    { "id": "inventory-items", "component": "Inventory", "property": "items", "key": "itemName" },
    { "id": "inventory-effects", "component": "Inventory", "property": "items.effects", "key": "effectId" }
  ]
}
```

| キー | 意味 |
| --- | --- |
| `id` | 名前（必須。書き方は上のルールと同じ。同じ id で標準を置き換え、`disable` で止められる） |
| `component` | コンポーネントの名前（必須。一覧の `( )` の中。スクリプトは .cs のファイル名）。文字列か文字列の配列。`*` `?` が使える |
| `property` | 配列の項目（必須）。`.` 区切りで先頭から書き、`[0]` などの番号は書きません。入れ子の配列は `items.effects`（`items[sword].effects[burn]` になる）。文字列か文字列の配列。`*` `?` が使える |
| `key` | 名前に使う、要素の中の項目（必須） |
| `note` | 説明（読みません） |

- 同じ名前の要素が 2 つ以上あれば、並び順に `#1` `#2` を付けます（その要素どうしを入れ替えると、番号が入れ替わって差分に出ます）。
- 名前を付けられない要素（`key` が無い・値が空など）が 1 つでもある配列は、今までどおり番号で出します。一覧では、どちらかの版で名前を付けられなければ番号で合わせます。
- 要素の並び順そのものに意味がある配列（先にあるものを優先する一覧など）には使わないでください。並べ替えが差分に出なくなります。
- プレハブのインスタンスの上書き（`m_Modifications`）の行は、今までどおり番号で出ます（上書きには要素の中身が無いため）。
- `--check-rules` で、読んだ `list_names` と書き間違いの警告が出ます。

## ファイルの構成

- `unity_yaml_diff.py` 入口
- `core/` 中身（git・guid・YAML の読み込み・索引・値・差分・プレハブの上書き・出力・textconv・インスペクターでの名前・自動で変わる項目のルール・Animator Controller の名前）
- `inspector_names.json` インスペクターでの名前の表（標準）
- `noise_rules.json` 自動で変わる項目のルール（標準）

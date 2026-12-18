# unity_yaml_diff

Unity のシーン・プレハブ（.unity / .prefab）の git の差分を、人が読める形にするツールです。
fileID を GameObject の階層パス・コンポーネント名に、guid をアセットのパスに引き直します。Unity は使いません。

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

リポジトリで 1 回だけ設定します（設定は自分の PC の .git/config に入ります）。

```
git config diff.unityyaml.textconv "python tools/unity_yaml_diff/unity_yaml_diff.py --textconv"
git config diff.unityyaml.cachetextconv true
```

- git は textconv をリポジトリのいちばん上のフォルダから動かします。パスはそこからの相対で書きます。
  Unity プロジェクトがリポジトリの下のフォルダ（例 `MyGame/`）にあるときは `python MyGame/tools/unity_yaml_diff/unity_yaml_diff.py --textconv` にします。
- `python -B` にすると `__pycache__` を作りません。
- `cachetextconv true` にすると、変換した結果を git が残すので、同じコミットの 2 回目からはほぼ一瞬で出ます（作業ツリーの変更は毎回変換します）。
- git が残すのは「そのコミットのファイルを変換した結果」です。ツールや名前の表（`inspector_names.json`・`unity_yaml_diff_names.json`）・ルール（`noise_rules.json`・`unity_yaml_diff_rules.json`）を新しくしたときや、元のプレハブ・スクリプト・アセットの名前や場所が変わった後に、前のコミットの名前が古いままに見えたら、`git update-ref -d refs/notes/textconv/unityyaml` で残っている結果を消します。
- ツールも `.git` の中に次のキャッシュを残して使い回します。どれも消して構いません（次に作り直します）。
  - `unity_yaml_diff_guids/` : `.meta` の guid の表。版ごとに 1 ファイル、新しい 6 件
  - `unity_yaml_diff_prefabs/` : 元のプレハブを読んだ結果。中身ごとに 1 ファイル、全体で 200 MB まで（古いものから消す）。鍵はプレハブの中身なので、プレハブを直せば読み直します
  - `unity_yaml_diff_packages.json` : git で管理していないパッケージ（`Library/PackageCache`）の guid の表。パッケージの版が変わったら作り直します

.gitattributes（または .git/info/attributes）に次を足します。

```
*.unity  diff=unityyaml
*.prefab diff=unityyaml
```

- 元の YAML を見たいときは `git diff --no-textconv` を使います。
- 読めないファイルは、元の中身をそのまま出します（失敗で止まりません）。
- 古い版を表示するときも、アセットの名前は今の作業ツリーの .meta から引きます。
- git が作業ツリーのファイルをそのまま渡したとき（作業ツリーの側。ステージや HEAD と中身が同じときはコミットの側でも渡されることがあります）だけ、まだ git add していない .meta からも名前を探します。
- Unity の中で移動しただけで git add していないアセットは、作業ツリーの側だけ新しい場所の名前になり、コミットの側と名前が違って、変わっていない行まで差分に出ることがあります。git add すればそろいます。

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
- プロジェクトのルール: `unity_yaml_diff_rules.json`（無くてもよい）。置き場所は名前の表と同じです（リポジトリのいちばん上と、Unity プロジェクトのいちばん上。両方にあれば両方読み、後の Unity プロジェクトの方が同じ id を上書きします）。標準のルールに足されます。

一覧では、まとめた件数をルールの `label` ごとに、ファイルの最後の行に出します（例 `（Unity が自動で作る項目の変更 3 件は省略: m_LocalAABB 2 件, m_ShapeTexture 1 件）`）。
textconv では、当たった行を出しません（件数も出ません）。

標準のルール:

| id | 対象 |
| --- | --- |
| `auto-local-aabb` / `auto-sprite-tiling` / `auto-shape-texture` | `m_LocalAABB`・`m_SpriteTilingProperty`・`m_ShapeTexture`（形やスプライトから計算される） |
| `runtime-mesh` | MeshFilter のメッシュが「なし」とプレハブの値の間で変わっただけで、同じ GameObject に Spine（SkeletonAnimation など）か 3D の TextMeshPro があるとき |
| `editor-class-identifier` | `m_EditorClassIdentifier`（スクリプトの名前・場所を変えると Unity が書き直す） |
| `sorting-layer-index` | レンダラー・SortingGroup の `m_SortingLayer`（Sorting Layer の並び順の番号。Sorting Layer を変えたときは `m_SortingLayerID` の行が出る） |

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
- ルールを変えた後、前のコミットの差分が古いままに見えたら、`git update-ref -d refs/notes/textconv/unityyaml` で消します。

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

プロジェクトのルール（`unity_yaml_diff_rules.json`）。敵のプレハブの中で、エディタの表示用に自動で入れ替える子（`EditorPreview`）の絵を件数だけにし、標準のルールを 1 つ止める:

```json
{
  "disable": ["sorting-layer-index"],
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

## ファイルの構成

- `unity_yaml_diff.py` 入口
- `core/` 中身（git・guid・YAML の読み込み・索引・値・差分・プレハブの上書き・出力・textconv・インスペクターでの名前・自動で変わる項目のルール）
- `inspector_names.json` インスペクターでの名前の表（標準）
- `noise_rules.json` 自動で変わる項目のルール（標準）

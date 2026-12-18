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
```

- 同じ変更が 3 個以上の物に並ぶときは 1 行にまとめます。
- Unity が自動で書き直す項目（m_LocalAABB など）は、件数だけを最後に出します。
- 名前の後ろの `#1` `#2` は、同じ親の下に同じ名前が複数あるときの、ヒエラルキーの上からの順番です。
- `A...B`（3 つの点）は使えません。
- 作業ツリーと比べるときは、表に無い guid（新しいスクリプトや、Unity の中で移動しただけのアセット）を、まだ git add していない .meta からも探します。
- MeshFilter のメッシュが「なし」とプレハブの値の間で変わっただけのときは、実行時にメッシュを作るもの（Spine など）の書き換えとして、自動の項目に入れます。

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
- git が残すのは「そのコミットのファイルを変換した結果」です。ツールや名前の表（`inspector_names.json`・`unity_yaml_diff_names.json`）を新しくしたときや、元のプレハブ・スクリプト・アセットの名前や場所が変わった後に、前のコミットの名前が古いままに見えたら、`git update-ref -d refs/notes/textconv/unityyaml` で残っている結果を消します。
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

## ファイルの構成

- `unity_yaml_diff.py` 入口
- `core/` 中身（git・guid・YAML の読み込み・索引・値・差分・プレハブの上書き・出力・textconv・インスペクターでの名前）
- `inspector_names.json` インスペクターでの名前の表（標準）

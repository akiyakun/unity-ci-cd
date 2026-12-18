#!/usr/bin/env python3
"""Unity のシーン・プレハブ・Animator Controller の差分を、人が読める一覧にして出す。

git の 2 つの版の .unity / .prefab / .controller を比べ、fileID を GameObject の階層パス・コンポーネント名
（.controller はステート・遷移の名前）に引き直して「何が追加・削除・変更されたか」を出します。Unity は使いません。

使い方（リポジトリのどこからでも）:
  python unity_yaml_diff.py                     # HEAD と作業ツリー
  python unity_yaml_diff.py --cached            # HEAD とステージ
  python unity_yaml_diff.py develop..HEAD       # 2 つのコミット
  python unity_yaml_diff.py A B -- path/to/X.unity
  python unity_yaml_diff.py --json ...          # JSON で出す（CI 用）
  python unity_yaml_diff.py --check-rules       # 自動で変わる項目のルールを確かめる

必要なもの: Python 3.9 以上（ほかのパッケージは要りません）
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from core.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())

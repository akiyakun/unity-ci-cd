"""定数（表示の決まり・比べない項目など）。"""
from __future__ import annotations

import re


TARGET_EXTS = (".unity", ".prefab", ".controller")
HEADER_RE = re.compile(r"^--- !u!(\d+) &(-?\d+)( stripped)?[ \t]*\r?$", re.M)  # \r? は改行が CRLF のファイルのため
MASK63 = 0x7FFFFFFFFFFFFFFF
FLOAT_EPS = 1e-5
MAX_VALUE_LEN = 80
COLLAPSE = 8  # 1 つの配列でこれより多く変わったら 1 行にまとめる
SAME_GROUP = 3  # 同じ変更がこれ以上の数のオブジェクトにあれば 1 行にまとめる
MAX_LISTED = 20
SAME_SHOWN = 6  # まとめた行で名前を出す数
# Unity・パッケージが自動で書く項目（件数だけ出す・出さない）は noise_rules.json のルールで決める（core/noise_rules.py）
MAX_RENAMES = 20

# 比べない項目（ほかの行で表すもの・意味の無いもの）
IGNORE_KEYS = {
    "serializedVersion",
    "m_ObjectHideFlags",
    "m_CorrespondingSourceObject",
    "m_PrefabInstance",
    "m_PrefabAsset",
    "m_Component",  # GameObject のコンポーネント一覧 → 追加・削除で出す
    "m_Children",  # Transform の子の一覧 → 追加・削除・移動で出す
    "m_GameObject",
}

NONE_REF = "（なし）"
NO_ITEM = "（項目なし）"
EMPTY = "（なし）"

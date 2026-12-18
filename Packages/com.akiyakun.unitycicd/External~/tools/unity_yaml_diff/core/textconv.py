"""1 つのファイルを「階層パス (コンポーネント).項目 = 値」の行にして出す（git の textconv 用）。
Animator Controller（.controller）は「Base Layer/idle (AnimatorState).項目 = 値」の形（core/animator.py）。

git は 2 つの版をそれぞれこの形に直してから比べるので、Fork や git diff の差分が
YAML の代わりに読める行で出ます。行は階層パスの順に並べるので、Unity がファイルの中の
並びを変えただけなら差分は出ません。
"""
from __future__ import annotations

import hashlib
import os
import re
import sys

from .git_repo import Git, git_root
from .index import Context, Index, join_where
from .inspector_names import label_detail, set_root
from .prefab import instance_mods, show_mod
from . import noise_rules
from .settings import IGNORE_KEYS
from .values import is_vec, pretty_prop
from .yaml_reader import ref_of

# 行にしない項目（階層パス・型名ですでに表しているもの、並び順だけのもの）。
# 自動で変わる項目は、ルール（noise_rules）に当たった行を出さない（件数だけ出すルールも、出さないルールも同じ）
SKIP_KEYS = IGNORE_KEYS | {"m_Name", "m_Father", "m_RootOrder", "m_Script"}  # m_EditorClassIdentifier はルール（止めれば出る）
LONG = 60
NEG_ZERO_RE = re.compile(r"-0(\.0*)?")


def _scalar(v) -> str:
    if v is None:
        return "（なし）"
    s = str(v)
    if s.startswith("-0") and NEG_ZERO_RE.fullmatch(s):  # Unity は 0 と -0 を気まぐれに書き分けるので、同じ 0 にそろえる
        s = s[1:]
    if "\n" in s or len(s) > LONG:
        h = hashlib.sha1(s.encode("utf-8")).hexdigest()[:8]
        one = s.replace("\n", "⏎")
        return f"「{one[:LONG]}…」({len(s)} 文字, #{h})"
    return s if s != "" else "（なし）"


def _flatten(idx: Index, v, prop: str, out: list[tuple[str, str]], keys=None):
    """keys: その型の配列に名前を付ける決まり（noise_rules.ListKeys。無ければ None）。"""
    if isinstance(v, str):  # ほとんどの値は文字列なので先に見る
        out.append((prop, _scalar(v)))
        return
    r = ref_of(v)
    if r is not None:
        out.append((prop, idx.describe_ref(r)))
    elif is_vec(v):
        out.append((prop, "(" + ", ".join(_scalar(v[k]) for k in v) + ")"))
    elif isinstance(v, dict):
        if not v:
            out.append((prop, "{}"))
        for k, x in v.items():
            if k in SKIP_KEYS:
                continue
            _flatten(idx, x, f"{prop}.{k}" if prop else str(k), out, keys)
    elif isinstance(v, list):
        out.append((f"{prop} の要素数", str(len(v))))
        key = keys(prop) if keys is not None else None
        names = noise_rules.element_names(v, key) if key else None
        for i, x in enumerate(v):
            _flatten(idx, x, f"{prop}[{names[i] if names else i}]", out, keys)
    else:
        out.append((prop, _scalar(v)))


def entries_of(idx: Index) -> list[tuple[str, str]]:
    """(どこ, 続き) の組。どこ＝「階層パス (型)」、続き＝「.項目 = 値」や「 （プレハブ …）」、物そのものは ""。"""
    lines: list[tuple[str, str]] = []
    rules = noise_rules.get(textconv=True)
    anim = idx.anim
    for d in idx.docs.values():
        if d.stripped:
            continue
        if d.type_name == "PrefabInstance":
            base = idx.instance_path(d.file_id)
            src = ref_of(d.props.get("m_SourcePrefab"))
            lines.append((base, f" （プレハブ {idx.describe_ref(src) if src else '?'}）"))
            for (t, pp), val in instance_mods(idx, d).items():
                target = {"fileID": str(t[0]), "guid": t[1]} if t else None
                rel, typ = idx.describe_target(target) if t else ("?", "")
                if pp == "m_Name" and rel == "":
                    continue  # ルートの名前は base に出ている
                shown = show_mod(idx, val)
                if NEG_ZERO_RE.fullmatch(shown):  # 上書きの値も -0 を 0 にそろえる
                    shown = shown[1:]
                tr = rules.for_type(typ)
                cands = tr.for_prop(noise_rules.clean_mod_prop(pp)) if tr is not None else ()
                if cands and rules.hides_line(cands, shown, noise_rules.Probe(idx, None, f"{base}/{rel}" if rel else base, target=t)):
                    continue
                lines.append((join_where(base, rel, typ), f".{pretty_prop(pp)} = {shown}"))
            mod = d.props.get("m_Modification") or {}
            for name, label in (("m_RemovedComponents", "プレハブのコンポーネントを外した"),
                                ("m_RemovedGameObjects", "プレハブの GameObject を外した")):
                for x in mod.get(name) or []:
                    rel, typ = idx.describe_target(x) if ref_of(x) else ("?", "")
                    lines.append((join_where(base, rel, typ), f" （{label}）"))
            continue
        path, typ = idx.resolve(d.file_id)
        where = idx.describe(d.file_id) if d.type_name != "GameObject" else f"{path or '?'} (GameObject)"
        if d.type_name == "GameObject":
            lines.append((path or "?", ""))
        props: list[tuple[str, str]] = []
        src = d.props if anim is None else anim.view(d)  # Animator Controller は名前で合わせた形（core/animator.py）
        tr = rules.for_type(typ)
        keys = rules.list_keys(typ)
        if tr is None:
            _flatten(idx, src, "", props, keys)
        else:
            # 条件の無いルールは先頭の階層のキーを飛ばすだけ。条件のあるルールは、当たる型の物だけ 1 行ずつ調べる
            skip = tr.top_skip
            _flatten(idx, {k: v for k, v in src.items() if k not in skip} if skip else src, "", props, keys)
            if tr.rest:
                probe = noise_rules.Probe(idx, None, path or "?", fid=d.file_id)
                kept = []
                for prop, val in props:
                    cands = tr.for_prop(noise_rules.clean_prop(prop))
                    if not (cands and rules.hides_line(cands, val, probe)):
                        kept.append((prop, val))
                props = kept
        for prop, val in props:
            lines.append((where, f".{prop} = {val}"))
    return lines


def lines_of(idx: Index) -> list[str]:
    """1 行に階層パスまで全部書く形。項目の後ろにインスペクターでの名前を「 [名前]」で添える（並びは添える前で決める）。"""
    # 同じ「どこ」・同じ「続き」が何度も出るので、桁をそろえた形は 1 回ずつ作って覚えておく
    padded: dict[str, str] = {}

    def key(wt: tuple[str, str]) -> str:
        w, t = wt
        if t and t[0] not in ". ":  # 数字で始まる続きは「どこ」の末尾の数字とつながるので、つないでからそろえる（今は無い）
            return _natural(w + t)
        kw = padded.get(w)
        if kw is None:
            kw = padded[w] = _natural(w)
        kt = padded.get(t)
        if kt is None:
            kt = padded[t] = _natural(t)
        return kw + kt

    rows = sorted(entries_of(idx), key=key)
    return [w + (label_detail(w, t) if t.startswith(".") else t) for w, t in rows]


DIGITS_RE = re.compile(r"\d+")


def _pad(m: re.Match) -> str:
    return m.group(0).rjust(12, "0")


def _natural(s: str) -> str:
    """[2] が [10] より前に来るように、数字を桁をそろえて比べる（並べ替えのキー）。"""
    return DIGITS_RE.sub(_pad, s)


def _inside(path: str, folder: str) -> bool:
    """path が folder の中にあるか（大文字・小文字と区切りの違いは無視）。"""
    p = os.path.normcase(os.path.abspath(path))
    d = os.path.normcase(os.path.abspath(folder))
    try:
        return os.path.commonpath([p, d]) == d
    except ValueError:  # ドライブが違う
        return False


def textconv(path: str) -> int:
    with open(path, "rb") as f:
        raw = f.read()
    text = raw.decode("utf-8", "replace")
    try:
        root = git_root()
    except SystemExit:  # git の外でも、名前を引けないだけで動かす
        root = os.getcwd()
    set_root(root)
    # git は、作業ツリーの版は作業ツリーのファイルを、コミットの版はふつう一時フォルダのファイルを渡す。
    # 作業ツリーのファイルを渡されたときだけ、まだ git add していない .meta も見る（コミットを開くときに git を余分に呼ばない）。
    # ただし、ステージや HEAD と中身が同じファイルは、コミットの版でも作業ツリーのファイルが渡されることがある（そのときも見る）
    ctx = Context(Git(root), [None], untracked=_inside(path, root))
    # Fork・git は版ごとに名前の違う一時ファイルを渡すので、ファイル名は名前に使わない
    idx = Index(ctx, None, "(このファイル)", text)
    if not idx.docs:  # Unity の YAML でなければ、元のバイトのまま出す
        sys.stdout.flush()
        sys.stdout.buffer.write(raw)
        return 0
    lines = lines_of(idx)
    if lines:  # 1 行ずつ print すると遅いので、まとめて書く
        sys.stdout.write("\n".join(lines) + "\n")
    return 0

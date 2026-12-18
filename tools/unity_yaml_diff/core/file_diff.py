"""ファイルの差分とまとめ方。"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from .settings import NO_ITEM, SAME_GROUP
from .yaml_reader import ref_of, to_int
from .index import Index, join_where
from .animator import DEST_KEYS, TRANSITIONS
from .changes import Change, RANK, canon, diff_value, mk, rows_to_changes
from .prefab import instance_mods, mod_rows
from . import noise_rules


@dataclass
class FileResult:
    path: str
    status: str  # A / D / M / R
    old_path: str = ""
    changes: list = field(default_factory=list)
    note: str = ""
    auto: dict = field(default_factory=dict)  # 件数だけ出すルールの label → 件数


TYPE_SUFFIX_RE = re.compile(r"^(.*?)( \([^()]*\))?$")


SIB_RE = re.compile(r"[^\s/]#\d+(?=[/ ]|$)", re.M)
IDX_RE = re.compile(r"\[(\d+)\]")
SIZE_SUFFIX = " の要素数"


def common_parent(paths: list[str]) -> tuple[str, list[str]]:
    """パスの共通の親と、そこからの相対名（各対象に名前が残るように）。"""
    parts = [p.split("/") for p in paths]
    common = []
    for segs in zip(*parts):
        if all(x == segs[0] for x in segs):
            common.append(segs[0])
        else:
            break
    common = common[: min(len(x) for x in parts) - 1]
    return "/".join(common), ["/".join(x[len(common):]) or x[-1] for x in parts]


def finish(fr: FileResult) -> None:
    """ルールで件数だけにする項目（auto。detail はルールの label）を数にし、同じ変更・同じ追加が並ぶものを 1 行にまとめる。"""
    rest = []
    for c in fr.changes:
        if c.kind == "auto":
            fr.auto[c.detail] = fr.auto.get(c.detail, 0) + 1
        else:
            rest.append(c)
    # 要素を足した行があるときは、増えただけの「要素数」の行を出さない
    grown = {(c.where, c.detail[: c.detail.rindex("[")]) for c in rest
             if c.kind == "added" and re.search(r"\[\d+\]$", c.detail)}
    rest = [c for c in rest if not (c.kind == "changed" and c.detail.endswith(SIZE_SUFFIX)
                                    and (c.where, c.detail[: -len(SIZE_SUFFIX)]) in grown
                                    and to_int(c.old, 0) < to_int(c.new, 0))]
    # 新しく置いた物の設定でも、要素の行があれば「要素数」の行は出さない
    set_arrays = {(c.where, c.detail[: c.detail.index("[")]) for c in rest if c.kind == "set" and "[" in c.detail}
    rest = [c for c in rest if not (c.kind == "set" and c.detail.endswith(SIZE_SUFFIX)
                                    and (c.where, c.detail[: -len(SIZE_SUFFIX)]) in set_arrays)]
    anchors: dict[str, int] = {}
    for c in rest:
        anchors[c.anchor] = anchors.get(c.anchor, 0) + 1
    groups: dict[tuple, list[int]] = {}
    for i, c in enumerate(rest):
        m = TYPE_SUFFIX_RE.match(c.where)
        typ = m.group(2) or ""
        if c.kind == "changed":
            groups.setdefault(("same", c.detail, c.old, c.new, typ), []).append(i)
        elif c.kind == "added" and c.detail.startswith("."):
            groups.setdefault(("addsame", IDX_RE.sub("[]", c.detail), "", c.new, typ), []).append(i)
        elif c.kind == "added" and anchors.get(c.anchor) == 1 and "/" in c.where and not fr.path.endswith(".controller"):
            # 中身の設定行を持たない GameObject の追加は、同じ親・同じ中身ごとにまとめる（Animator Controller の物は親を名前から取れないのでまとめない）
            groups.setdefault(("addgo", c.where.rsplit("/", 1)[0], c.detail), []).append(i)
    drop: set[int] = set()
    first: dict[int, Change] = {}
    for key, ids in groups.items():
        if len(ids) < SAME_GROUP:
            continue
        if key[0] == "addgo":
            names = [rest[i].where.rsplit("/", 1)[1] for i in ids]
            detail = key[2].replace("（子: ", "（それぞれの子: ").replace(" / 子: ", " / それぞれの子: ")
            g = Change("addsame", f"{key[1]} の下に {len(ids)} 個", detail, "", "", rest[ids[0]].anchor, RANK["added"], names)
        elif key[0] == "addsame" and len({rest[i].where for i in ids}) == 1:
            # 1 つの物の配列に要素をいくつも足した
            g = Change("addsame", rest[ids[0]].where, f"{IDX_RE.sub('', key[1]).replace('[]', '')} に {len(ids)} 個", "", key[3],
                       rest[ids[0]].anchor, RANK["added"], [])
        else:
            kind, detail, old, new, typ = key
            pre, rels = common_parent([TYPE_SUFFIX_RE.match(rest[i].where).group(1) for i in ids])
            if kind == "addsame":
                rels = [r + "".join(f"[{n}]" for n in IDX_RE.findall(rest[i].detail)) for r, i in zip(rels, ids)]
            where = (pre + "/…" if pre else "…") + f" の {len(ids)} 個{typ}"
            g = Change(kind, where, detail, old, new, rest[ids[0]].anchor, RANK["added" if kind == "addsame" else "same"], sorted(rels))
        first[ids[0]] = g
        drop.update(ids)
    out = []
    for i, c in enumerate(rest):
        if i in first:
            out.append(first[i])
        elif i not in drop:
            out.append(c)
    fr.changes = out


def child_names(idx: Index, go: int, limit: int = 5) -> list[str]:
    t = idx.transform_of_go(go)
    d = idx.doc(t) if t is not None else None
    names = []
    for c in (d.props.get("m_Children") if d else None) or []:
        r = ref_of(c)
        if r:
            p, _ = idx.resolve(r[0])
            names.append((p or "?").split("/")[-1])
    if len(names) > limit:
        return names[:limit] + [f"ほか {len(names) - limit} 個"]
    return names


def components_of(idx: Index, go: int) -> list[str]:
    d = idx.doc(go)
    names = []
    for c in (d.props.get("m_Component", []) if d else []) or []:
        r = ref_of(c.get("component")) if isinstance(c, dict) else None
        if r and idx.doc(r[0]) and idx.doc(r[0]).type_name not in ("Transform", "RectTransform"):
            names.append(idx.type_label(r[0]))
    return names


def added_go_detail(idx: Index, go: int) -> str:
    parts = []
    comps = components_of(idx, go)
    if comps:
        parts.append(", ".join(comps))
    kids = child_names(idx, go)
    if kids:
        parts.append("子: " + ", ".join(kids))
    return f"（{' / '.join(parts)}）" if parts else ""


def top_only(idx: Index, fids: set[int]) -> list[int]:
    res = []
    for f in fids:
        t = idx.transform_of_go(f)
        td = idx.doc(t) if t is not None else None
        father = ref_of(td.props.get("m_Father")) if td else None
        if father and father[0] and idx.go_of(father[0]) in fids:
            continue
        res.append(f)
    return res


def diff_indexes(old: Index, new: Index) -> list[Change]:
    ch: list[Change] = []
    o, n = old.docs, new.docs
    rules = noise_rules.get()
    is_go = lambda d: d.type_name == "GameObject" and not d.stripped
    is_pi = lambda d: d.type_name == "PrefabInstance"
    is_comp = lambda d: (not d.stripped) and d.type_name not in ("GameObject", "PrefabInstance") and "m_GameObject" in d.props

    def kset(docs, pred):
        return {f for f, d in docs.items() if pred(d)}

    added_go = kset(n, is_go) - kset(o, is_go)
    removed_go = kset(o, is_go) - kset(n, is_go)
    for f in top_only(new, added_go):
        p = new.resolve(f)[0] or "?"
        ch.append(mk("added", p, added_go_detail(new, f)))
    for f in top_only(old, removed_go):
        ch.append(mk("removed", old.resolve(f)[0] or "?"))

    for f in kset(n, is_pi) - kset(o, is_pi):
        src = ref_of(n[f].props.get("m_SourcePrefab"))
        base = new.instance_path(f)
        ch.append(mk("added", base, f"（プレハブ {new.describe_ref(src) if src else '?'}）"))
        ch.extend(mod_rows(None, new, {}, instance_mods(new, n[f]), base, True))
    for f in kset(o, is_pi) - kset(n, is_pi):
        ch.append(mk("removed", old.instance_path(f), "（プレハブ）"))

    for f in kset(n, is_comp) - kset(o, is_comp):
        if new.go_of(f) in added_go or n[f].type_name in ("Transform", "RectTransform"):
            continue
        ch.append(mk("added", new.describe(f), anchor=new.resolve(f)[0] or ""))
    for f in kset(o, is_comp) - kset(n, is_comp):
        if old.go_of(f) in removed_go or o[f].type_name in ("Transform", "RectTransform"):
            continue
        ch.append(mk("removed", old.describe(f), anchor=old.resolve(f)[0] or ""))

    if new.anim is not None or old.anim is not None:
        # Animator Controller のステート・遷移など（GameObject にもコンポーネントにも入らない物）
        is_obj = lambda d: (not d.stripped) and d.type_name not in ("GameObject", "PrefabInstance") and "m_GameObject" not in d.props
        for f in kset(n, is_obj) - kset(o, is_obj):
            ch.append(mk("added", new.describe(f), new.anim.added_detail(n[f]) if new.anim else "", anchor=new.resolve(f)[0] or ""))
        for f in kset(o, is_obj) - kset(n, is_obj):
            ch.append(mk("removed", old.describe(f), anchor=old.resolve(f)[0] or ""))

    anim = old.anim is not None and new.anim is not None
    for f in set(o) & set(n):
        od, nd = o[f], n[f]
        if od.stripped or nd.stripped:
            continue
        # 遷移の順番は、ほかの物（遷移元のステート）の項目で決まるので、Animator Controller は直した形で比べる
        if od.props == nd.props and not (anim and od.type_name in TRANSITIONS and old.anim.view(od) != new.anim.view(nd)):
            continue
        if is_pi(od):
            ch.extend(diff_prefab_instance(old, new, f))
            continue
        p, t = new.resolve(f)
        where = join_where(p or "?", "", t)
        rows: list = []
        a = {k: v for k, v in od.props.items() if k not in ("m_Name", "m_Father")} if is_go(nd) or nd.type_name in ("Transform", "RectTransform") else od.props
        b = {k: v for k, v in nd.props.items() if k not in ("m_Name", "m_Father")} if is_go(nd) or nd.type_name in ("Transform", "RectTransform") else nd.props
        if anim:  # 名前で合わせた形で比べる（core/animator.py）
            a, b = old.anim.view(od), new.anim.view(nd)
            # 遷移先を変えたときだけ「遷移先」を出す（遷移先のステートの名前を変えただけなら、そのステートの行に出る）
            if nd.type_name in TRANSITIONS and any(od.props.get(k) != nd.props.get(k) for k in DEST_KEYS):
                a, b = {"遷移先": old.anim.dest(f), **a}, {"遷移先": new.anim.dest(f), **b}
        diff_value(old, new, a, b, "", rows, rules.for_doc(old, new, f, t, p or "?"), rules.list_keys(t))
        if anim:  # 名前ごとにした項目（パラメーター・レイヤーなど）が片方の版に無いときは、変更でなく追加・削除にする
            rows = [("ins", r[1], "", r[3]) if r[0] == "chg" and r[2] == NO_ITEM else
                    ("del", r[1], r[2], "") if r[0] == "chg" and r[3] == NO_ITEM else r for r in rows]
        ch.extend(rows_to_changes(rows, where, p or ""))
        if is_go(nd) and str(od.props.get("m_Name")) != str(nd.props.get("m_Name")):
            ch.append(mk("renamed", old.resolve(f)[0] or "?", "", str(od.props.get("m_Name")), str(nd.props.get("m_Name")), p or ""))
        if nd.type_name in ("Transform", "RectTransform"):
            fa, fb = ref_of(od.props.get("m_Father")), ref_of(nd.props.get("m_Father"))
            if fa != fb:
                oa = (old.resolve(fa[0])[0] or "?") if fa and fa[0] else "（いちばん上）"
                nb = (new.resolve(fb[0])[0] or "?") if fb and fb[0] else "（いちばん上）"
                ch.append(mk("moved", p or "?", "の親", oa, nb))
    return sort_changes(ch)


def diff_prefab_instance(old: Index, new: Index, f: int) -> list[Change]:
    ch = []
    od, nd = old.docs[f], new.docs[f]
    base = new.instance_path(f)
    old_base = old.instance_path(f)
    variant_root = new.pi_parent(f) == 0 and new.path.endswith(".prefab")
    label = "（バリアントのルート）" if variant_root else "（プレハブ）"
    if old_base != base:
        if old_base.rsplit("/", 1)[0] == base.rsplit("/", 1)[0] or ("/" not in base and "/" not in old_base):
            ch.append(mk("renamed", old_base, label, old_base.rsplit("/", 1)[-1], base.rsplit("/", 1)[-1], base))
        else:
            ch.append(mk("moved", base, label, old_base, base))
    os_, ns_ = ref_of(od.props.get("m_SourcePrefab")), ref_of(nd.props.get("m_SourcePrefab"))
    if os_ != ns_:
        ch.append(mk("changed", base, "の元のプレハブ", old.describe_ref(os_) if os_ else "?", new.describe_ref(ns_) if ns_ else "?"))
    a, b = instance_mods(old, od), instance_mods(new, nd)
    rows = mod_rows(old, new, a, b, base, False, skip_root_name=True)
    ch.extend(rows)
    om = od.props.get("m_Modification") or {}
    nm = nd.props.get("m_Modification") or {}
    for name, label in (("m_RemovedComponents", "プレハブのコンポーネントを外した"), ("m_RemovedGameObjects", "プレハブの GameObject を外した")):
        ol = {canon(x) for x in (om.get(name) or [])}
        nl = {canon(x) for x in (nm.get(name) or [])}
        for x in sorted(nl - ol):
            r = ref_of(json.loads(x))
            rel, typ = new.describe_target(json.loads(x)) if r else ("?", "")
            ch.append(mk("removed", join_where(base, rel, typ), f"（{label}）", anchor=base))
        for x in sorted(ol - nl):
            r = ref_of(json.loads(x))
            rel, typ = new.describe_target(json.loads(x)) if r else ("?", "")
            ch.append(mk("added", join_where(base, rel, typ), f"（{label}のを取り消し）", anchor=base))
    return ch


def sort_changes(ch: list[Change]) -> list[Change]:
    return [c for _, c in sorted(enumerate(ch), key=lambda ic: (ic[1].anchor, ic[1].rank, ic[0]))]


def describe_new_file(idx: Index) -> list[Change]:
    """新しいファイル: ルートと中身の数。バリアントなら元のプレハブと足した物。Animator Controller は中身の数。"""
    ch = []
    if idx.anim is not None:
        for d in idx.docs.values():
            if d.type_name == "AnimatorController":
                ch.append(mk("added", idx.describe(d.file_id), idx.anim.summary()))
        return ch
    gos = [d for d in idx.docs.values() if d.type_name == "GameObject" and not d.stripped]
    for d in idx.docs.values():
        if d.type_name in ("Transform", "RectTransform") and not d.stripped:
            f = ref_of(d.props.get("m_Father"))
            if f and f[0] == 0:
                go = idx.go_of(d.file_id)
                ch.append(mk("added", idx.transform_path(d.file_id), (added_go_detail(idx, go) if go else "") + f"（GameObject {len(gos)} 個）"))
    for d in idx.docs.values():
        if d.type_name == "PrefabInstance" and idx.pi_parent(d.file_id) == 0:
            src = ref_of(d.props.get("m_SourcePrefab"))
            base = idx.instance_path(d.file_id)
            ch.append(mk("added", base, f"（プレハブ {idx.describe_ref(src) if src else '?'} のバリアント）"))
            ch.extend(mod_rows(None, idx, {}, instance_mods(idx, d), base, True))
            added = {g.file_id for g in gos}
            for g in top_only(idx, added):
                ch.append(mk("added", idx.resolve(g)[0] or "?", added_go_detail(idx, g)))
    return sort_changes(ch)

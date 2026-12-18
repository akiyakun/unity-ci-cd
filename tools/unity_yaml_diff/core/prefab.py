"""プレハブのインスタンスの上書きの比べ方。"""
from __future__ import annotations

import re

from .settings import AUTO_KEYS, COLLAPSE
from .yaml_reader import Doc, ref_of, to_int
from .index import Index, join_where
from .values import fmt_scalar, pretty_prop, scalar_eq
from .changes import Change, mk


ARRAY_DATA_RE = re.compile(r"\.Array\.data\[(\d+)\]")
VEC_COMP_RE = re.compile(r"^(.*)\.([xyzw]|[rgba])$")
SKIP_ON_NEW_INSTANCE = {"m_Name", "m_RootOrder", "m_LocalRotation", "m_LocalEulerAnglesHint"}


def instance_mods(idx: Index, pi: Doc) -> dict:
    """(上書き先 fileID, guid, propertyPath) → 表示用の値。要素数より後ろに残っている古い上書きは捨てる。"""
    mods = [m for m in ((pi.props.get("m_Modification") or {}).get("m_Modifications") or []) if isinstance(m, dict)]
    sizes: dict[tuple, int] = {}
    for m in mods:
        pp = str(m.get("propertyPath", ""))
        if pp.endswith(".Array.size"):
            t = ref_of(m.get("target"))
            sizes[(t, pp[: -len(".Array.size")])] = to_int(m.get("value"), 1 << 30)
    res = {}
    for m in mods:
        pp = str(m.get("propertyPath", ""))
        t = ref_of(m.get("target"))
        dead = False
        if sizes and ".Array.data[" in pp:  # 要素数の上書きがあるときだけ調べる
            for mm in ARRAY_DATA_RE.finditer(pp):
                size = sizes.get((t, pp[: mm.start()]))
                if size is not None and int(mm.group(1)) >= size:
                    dead = True
                    break
        if dead:
            continue
        obj = ref_of(m.get("objectReference"))
        if obj and obj[0] != 0:
            val = ("ref", obj)
        else:
            val = ("val", m.get("value"))
        res[(t, pp)] = val
    return res


def show_mod(idx: Index, v) -> str:
    if v is None:
        return "（プレハブの値）"
    return idx.describe_ref(v[1]) if v[0] == "ref" else fmt_scalar(v[1])


def array_sizes(m: dict) -> dict[tuple, int]:
    res = {}
    for (t, pp), v in m.items():
        if pp.endswith(".Array.size") and v[0] == "val":
            res[(t, pp[: -len(".Array.size")])] = to_int(v[1], -1)
    return res


def beyond_old_size(t, pp: str, sizes: dict) -> bool:
    """古い版では要素数の外だった（＝新しく足した要素）か。"""
    for mm in ARRAY_DATA_RE.finditer(pp):
        size = sizes.get((t, pp[: mm.start()]))
        if size is not None and size >= 0 and int(mm.group(1)) >= size:
            return True
    return False


def mod_rows(old: Index | None, new: Index, a: dict, b: dict, base: str, only_new: bool, skip_root_name: bool = False) -> list[Change]:
    """上書きの違いを行にする。x/y/z などはまとめ、配列でたくさん変わったものは 1 行にする。"""
    keys = [k for k in b if only_new or k not in a or not same_mod(a[k], b[k])]
    if not only_new:
        keys += [k for k in a if k not in b]
    old_sizes = array_sizes(a)
    # 上書き先ごと・項目ごとにまとめる
    groups: dict[tuple, list] = {}
    auto_done = set()
    out = []
    for t, pp in keys:
        if only_new and (pp.split(".")[0] in SKIP_ON_NEW_INSTANCE):
            continue
        if pp.split(".")[0] in AUTO_KEYS:
            if (t, pp.split(".")[0]) not in auto_done:
                auto_done.add((t, pp.split(".")[0]))
                target = {"fileID": str(t[0]), "guid": t[1]} if t else None
                rel, typ = new.describe_target(target) if t else ("?", "")
                out.append(mk("auto", join_where(base, rel, typ), pp.split(".")[0], anchor=base))
            continue
        if skip_root_name and pp == "m_Name":
            target = {"fileID": str(t[0]), "guid": t[1]} if t else None
            rel, _ = new.describe_target(target) if t else ("?", "")
            if rel == "":
                continue
        am = ARRAY_DATA_RE.search(pp)
        if am:
            gkey = (t, "arr", pp[: am.start()])
        else:
            vm = VEC_COMP_RE.match(pp)
            gkey = (t, "vec", vm.group(1)) if vm else (t, "one", pp)
        groups.setdefault(gkey, []).append((t, pp))
    for (t, kind, prop), members in groups.items():
        target = {"fileID": str(t[0]), "guid": t[1]} if t else None
        rel, typ = new.describe_target(target) if t else ("?", "")
        where = join_where(base, rel, typ)
        if kind == "vec" and len(members) > 1:
            comps = sorted(members, key=lambda k: "xyzwrgba".index(k[1][-1]))
            def tup(idx, m):
                vals = [m.get(k) for k in comps]
                if idx is None or all(v is None for v in vals):
                    return "（プレハブの値に戻した）" if idx is new and not only_new else "（プレハブの値）"
                return "(" + ", ".join("-" if v is None else show_mod(idx, v) for v in vals) + ")"
            ov, nv = tup(old, a), tup(new, b)
            label = "." + pretty_prop(prop) + "." + "".join(k[1][-1] for k in comps)
            out.append(mk("set", where, label, "", nv, base) if only_new else mk("changed", where, label, ov, nv, base))
        elif kind == "arr" and len(members) > COLLAPSE:
            out.append(mk("summary", where, f".{pretty_prop(prop)} の中身がまとめて変わった", "", f"{len(members)} か所", base))
        else:
            for k in sorted(members, key=lambda k: k[1]):
                label = "." + pretty_prop(k[1])
                if only_new:
                    out.append(mk("set", where, label, "", show_mod(new, b.get(k)), base))
                elif k not in a and beyond_old_size(k[0], k[1], old_sizes):
                    out.append(mk("added", where, label, "", show_mod(new, b.get(k)), base))
                else:
                    out.append(mk("changed", where, label, show_mod(old, a.get(k)), show_mod(new, b.get(k)) if k in b else "（プレハブの値に戻した）", base))
    return out


def same_mod(x, y) -> bool:
    if x[0] != y[0]:
        return False
    return x[1] == y[1] if x[0] == "ref" else scalar_eq(x[1], y[1])

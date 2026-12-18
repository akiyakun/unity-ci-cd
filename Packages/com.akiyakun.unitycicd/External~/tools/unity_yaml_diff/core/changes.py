"""差分の 1 行（Change）と、値の差分（配列は並びを合わせる）。"""
from __future__ import annotations

import json
from dataclasses import dataclass, field

from .settings import COLLAPSE, IGNORE_KEYS, NO_ITEM, SAME_SHOWN
from .yaml_reader import ref_of
from .index import Index
from .inspector_names import label_detail
from .noise_rules import MISSING, element_names
from .values import deep_eq, fmt_value, is_vec


@dataclass
class Change:
    kind: str  # added / removed / changed / moved / renamed / set / summary
    where: str
    detail: str = ""
    old: str = ""
    new: str = ""
    anchor: str = ""  # 並べ替えの基準（同じ物に関する行をまとめる）
    rank: int = 5
    items: list = field(default_factory=list)  # same: まとめた対象のパス

    def text(self) -> str:
        mark = {"added": "+ 追加", "removed": "- 削除", "changed": "~ 変更", "moved": "> 移動", "renamed": "~ 名前",
                "set": "    設定", "summary": "~ 変更", "same": "~ 変更", "auto": "  自動", "addsame": "+ 追加"}[self.kind]
        s = f"  {mark}  {self.where}"
        if self.detail:
            detail = label_detail(self.where, self.detail)  # 「.項目 [インスペクターでの名前]」
            s += detail if detail.startswith(".") else f" {detail}"
        if self.kind == "set" or (self.kind in ("added", "removed", "addsame") and (self.new or self.old)):
            s += f" = {self.new or self.old}"
        elif self.kind in ("changed", "moved", "renamed", "same"):
            s += f"\n            {self.old} → {self.new}"
        if self.kind in ("same", "addsame") and self.items:
            names = ", ".join(self.items[:SAME_SHOWN])
            more = f" ほか {len(self.items) - SAME_SHOWN} 個" if len(self.items) > SAME_SHOWN else ""
            s += f"\n            対象: {names}{more}"
        elif self.kind == "summary" and (self.old or self.new):
            s += f"（{self.old} → {self.new}）" if self.old != self.new else f"（{self.new}）"
        return s


RANK = {"addsame": 1, "removed": 0, "added": 1, "renamed": 2, "moved": 3, "set": 4, "changed": 5, "summary": 5, "auto": 9, "same": 5}


def mk(kind: str, where: str, detail: str = "", old: str = "", new: str = "", anchor: str | None = None) -> Change:
    return Change(kind, where, detail, old, new, anchor if anchor is not None else where, RANK[kind])


# ---------------------------------------------------------------- 値の差分（配列は並びを合わせる）


def canon(v) -> str:
    return json.dumps(v, sort_keys=True, ensure_ascii=False)


def diff_value(old: Index, new: Index, a, b, path: str, rows: list, rules=None, keys=None):
    """rows に (種類, 項目, 古い表示, 新しい表示) を足す。種類は chg / ins / del / sum / auto。
    rules（noise_rules.DocRules）があれば、ルールに当たった項目は、件数だけの行（auto）にするか、出さない。
    keys（noise_rules.ListKeys）があれば、当たる配列は要素の中の項目の値（名前）で合わせる。"""
    if isinstance(a, dict) and isinstance(b, dict) and ref_of(a) is None and ref_of(b) is None and not (is_vec(a) and is_vec(b)):
        for k in list(a.keys()) + [k for k in b.keys() if k not in a]:
            if k in IGNORE_KEYS:
                continue
            p = f"{path}.{k}" if path else k
            if rules is not None:
                rule = rules.check(old, new, p, a.get(k, MISSING), b.get(k, MISSING))
                if rule is not None:
                    if rule.collapse and not deep_eq(a.get(k), b.get(k)):
                        rows.append(("auto", rule.label, _top(p), ""))
                    continue
            if k not in b:
                rows.append(("chg", p, fmt_value(old, a[k]), NO_ITEM))
            elif k not in a:
                rows.append(("chg", p, NO_ITEM, fmt_value(new, b[k])))
            else:
                diff_value(old, new, a[k], b[k], p, rows, rules, keys)
        return
    if isinstance(a, list) and isinstance(b, list):
        diff_list(old, new, a, b, path, rows, rules, keys)
        return
    if deep_eq(a, b):
        return
    if rules is not None and path.endswith("]"):  # 配列の要素（値・参照がじかに並ぶもの）もルールで見る
        rule = rules.check(old, new, path, a, b)
        if rule is not None:
            if rule.collapse:
                rows.append(("auto", rule.label, _top(path), ""))
            return
    sa, sb = fmt_value(old, a), fmt_value(new, b)
    ra, rb = ref_of(a), ref_of(b)
    if sa == sb:
        if ra and rb and ra != rb:  # 同じアセットの中の別の物（名前が .meta に無いとき）
            sa, sb = f"{sa} の中の物 #{ra[0]}", f"{sb} の中の別の物 #{rb[0]}"
        else:
            return
    rows.append(("chg", path, sa, sb))


def diff_list(old: Index, new: Index, a: list, b: list, path: str, rows: list, rules=None, keys=None):
    if len(a) == len(b) and all(deep_eq(x, y) for x, y in zip(a, b)):
        return
    # 名前を付ける配列（list_names）は名前で合わせる。どちらかの版で名前を付けられなければ、今までどおり並びで合わせる
    key = keys(path) if keys is not None else None
    na = element_names(a, key) if key else None
    nb = element_names(b, key) if key and na is not None else None
    if na is not None and nb is not None:
        ma, mb = dict(zip(na, a)), dict(zip(nb, b))
        local: list = []
        for name in na + [n for n in nb if n not in ma]:
            p = f"{path}[{name}]"
            if name not in mb:
                if not _by_rule(old, new, p, ma[name], MISSING, local, rules):
                    local.append(("del", p, fmt_value(old, ma[name]), ""))
            elif name not in ma:
                if not _by_rule(old, new, p, MISSING, mb[name], local, rules):
                    local.append(("ins", p, "", fmt_value(new, mb[name])))
            else:
                diff_value(old, new, ma[name], mb[name], p, local, rules, keys)
        _finish_list(a, b, path, rows, local)
        return
    # [SerializeReference] の RefIds は rid で合わせる
    if all(isinstance(x, dict) and "rid" in x for x in a + b) and (a or b):
        ma = {str(x["rid"]): x for x in a}
        mb = {str(x["rid"]): x for x in b}
        for rid in list(ma) + [r for r in mb if r not in ma]:
            p = f"{path}[rid={rid}]"
            if rid not in mb:
                rows.append(("del", p, fmt_value(old, ma[rid].get("type")), ""))
            elif rid not in ma:
                rows.append(("ins", p, "", fmt_value(new, mb[rid].get("type"))))
            else:
                diff_value(old, new, ma[rid], mb[rid], p, rows, rules, keys)
        return
    import difflib  # 配列が変わったときだけ使う（読み込みに時間がかかるので、ここで読む）

    local: list = []
    ka, kb = [canon(x) for x in a], [canon(x) for x in b]
    sm = difflib.SequenceMatcher(None, ka, kb, autojunk=False)
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            continue
        n = min(i2 - i1, j2 - j1) if op == "replace" else 0
        for k in range(n):
            diff_value(old, new, a[i1 + k], b[j1 + k], f"{path}[{j1 + k}]", local, rules, keys)
        for k in range(i1 + n, i2):
            if not _by_rule(old, new, f"{path}[{k}]", a[k], MISSING, local, rules):
                local.append(("del", f"{path}[{k}]", fmt_value(old, a[k]), ""))
        for k in range(j1 + n, j2):
            if not _by_rule(old, new, f"{path}[{k}]", MISSING, b[k], local, rules):
                local.append(("ins", f"{path}[{k}]", "", fmt_value(new, b[k])))
    _finish_list(a, b, path, rows, local)


def _finish_list(a: list, b: list, path: str, rows: list, local: list):
    # ルールで件数だけにした行は、「まとめて変わった」の数に入れず、そのまま件数に回す
    autos = [r for r in local if r[0] == "auto"]
    local = [r for r in local if r[0] != "auto"]
    if len(local) > COLLAPSE:
        rows.append(("sum", path, f"{len(a)} 個", f"{len(b)} 個 / {len(local)} か所"))
    else:
        rows.extend(local)
    rows.extend(autos)


def _top(prop: str) -> str:
    """項目の先頭（a[2].b → a）。件数は「物 1 つ・ルール・先頭の項目」ごとに 1 件にする。"""
    return prop.split(".", 1)[0].split("[", 1)[0]


def _by_rule(old: Index, new: Index, path: str, a, b, rows: list, rules) -> bool:
    """配列に足された・消えた要素がルールに当たれば、件数だけの行にする（出さないルールなら何も足さない）。当たったら True。"""
    if rules is None:
        return False
    rule = rules.check(old, new, path, a, b)
    if rule is None:
        return False
    if rule.collapse:
        rows.append(("auto", rule.label, _top(path), ""))
    return True


def rows_to_changes(rows: list, where: str, anchor: str) -> list[Change]:
    out = []
    seen_auto: set[tuple[str, str]] = set()
    for kind, prop, sa, sb in rows:
        if kind == "auto":  # 同じルール・同じ先頭の項目は 1 件
            if (prop, sa) in seen_auto:
                continue
            seen_auto.add((prop, sa))
        if kind == "chg":
            out.append(mk("changed", where, "." + prop, sa, sb, anchor))
        elif kind == "ins":
            out.append(mk("added", where, f".{prop}", "", sb, anchor))
        elif kind == "del":
            out.append(mk("removed", where, f".{prop}", sa, "", anchor))
        elif kind == "auto":
            out.append(mk("auto", where, prop, anchor=anchor))
        else:
            out.append(mk("summary", where, f".{prop} の中身がまとめて変わった", sa, sb, anchor))
    return out

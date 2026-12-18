"""自動で変わる項目のルール（件数だけ出す・出さない）。

Unity やパッケージが勝手に書き直す項目を、データ（JSON）で決める。
  標準のルール: ツールの noise_rules.json
  プロジェクトのルール: unity_yaml_diff_rules.json（あれば。名前の表と同じ場所から探す）
プロジェクトのルールは標準に足す。同じ id は標準を置き換え、"disable" の id は止める。

ルール 1 つの形（書き方は README）:
  id・action（collapse＝件数だけ / ignore＝出さない）・label・component・property・values・
  same_object_has・object・prefab・file・note
書き方を間違えたルール（知らないキーも）は、広く効かせずに、そのルールごと使わない。

同じファイルの "list_names" には、配列の要素に、要素の中の項目の値で名前を付ける決まりを書く
（id・component・property・key・note。stateInfoList[3] → stateInfoList[idle]。使うのは textconv と changes の diff_list）。
読めないファイルがあっても例外は出さず、warnings に理由を入れる（textconv を止めないため）。
"""
from __future__ import annotations

import json
import os
import re

from .inspector_names import TOOL_DIR, project_files
from .settings import NO_ITEM, NONE_REF
from .values import fmt_value, is_vec
from .yaml_reader import ref_of

STD_RULES = os.path.join(TOOL_DIR, "noise_rules.json")
PROJECT_RULES = "unity_yaml_diff_rules.json"

RULE_KEYS = {"id", "action", "label", "component", "property", "values", "same_object_has", "object", "prefab", "file", "note"}
LIST_NAME_KEYS = {"id", "component", "property", "key", "note"}  # list_names（配列の要素に名前を付ける）の 1 つ
LIST_KEYS = ("component", "property", "values", "same_object_has", "object", "prefab", "file")
ID_RE = re.compile(r"^[A-Za-z0-9_.\-]+$")
INDEX_RE = re.compile(r"\[[^\]]*\]")  # [3]・[rid=12]
MOD_ARRAY_RE = re.compile(r"\.Array\.(?:data\[\d+\]|size)")
SIZE_SUFFIX = " の要素数"
SIMPLE_RE = re.compile(r"^\w+$")  # 1 段だけで * の無い項目
# values に書く言葉 → 一覧・textconv に出る値
VALUE_WORDS = {"none": (NONE_REF, ""), "prefab": ("（プレハブの値）", "（プレハブの値に戻した）")}
MISSING = object()  # その項目が無い


class _Glob:
    """* と ? だけが使える形。正規表現にすると * が多いときに極端に遅くなる（textconv が固まって見える）ので、
    戻る所を 1 か所だけ覚える比べ方にする。below なら、その下の項目（a.b に対する a.b.c）にも合う。"""

    def __init__(self, pat: str, below: bool = False):
        self.pat, self.below = pat, below

    def fullmatch(self, s: str) -> bool:
        if _glob_match(self.pat, s):
            return True
        if self.below:
            i = s.find(".")
            while i >= 0:
                if _glob_match(self.pat, s[:i]):
                    return True
                i = s.find(".", i + 1)
        return False


def _glob_match(p: str, s: str) -> bool:
    i = j = 0
    star, mark = -1, 0
    while j < len(s):
        if i < len(p) and (p[i] == "?" or (p[i] != "*" and p[i] == s[j])):
            i += 1
            j += 1
        elif i < len(p) and p[i] == "*":
            star, mark = i, j
            i += 1
        elif star >= 0:
            i, mark = star + 1, mark + 1
            j = mark
        else:
            return False
    while i < len(p) and p[i] == "*":
        i += 1
    return i == len(p)


def _glob(pat: str, below: bool = False) -> _Glob:
    return _Glob(pat, below)


def clean_prop(p: str) -> str:
    """一覧・textconv の項目（a[2].b、a の要素数）→ ルールと比べる形（a.b、a）。"""
    if p.endswith(SIZE_SUFFIX):
        p = p[: -len(SIZE_SUFFIX)]
    return INDEX_RE.sub("", p) if "[" in p else p


def clean_mod_prop(pp: str) -> str:
    """PrefabInstance の propertyPath（a.Array.data[2].b、a.Array.size）→ ルールと比べる形（a.b、a）。"""
    return MOD_ARRAY_RE.sub("", pp) if ".Array." in pp else pp


class Rule:
    def __init__(self, raw: dict, source: str):
        self.id: str = raw["id"]
        self.source = source  # どのファイルのルールか（--check-rules 用）
        self.collapse: bool = raw["action"] == "collapse"
        self.label: str = raw.get("label") or self.id
        lists = {k: ([raw[k]] if isinstance(raw[k], str) else list(raw[k])) for k in LIST_KEYS if k in raw}
        self.component_text = lists.get("component")
        self.props_text: list[str] = lists["property"]
        self._components = [_glob(x) for x in lists["component"]] if "component" in lists else None
        self._props = [_glob(x, below=True) for x in self.props_text]
        self.values: frozenset | None = None
        if "values" in lists:
            self.values = frozenset(w for x in lists["values"] for w in VALUE_WORDS.get(x, (x,)))
        has = lists.get("same_object_has")
        self._has_guids = {x[5:].strip().lower() for x in has if x.startswith("guid:")} if has else set()
        self._has_names = [_glob(x) for x in has if not x.startswith("guid:")] if has else []
        self.has = bool(has)
        self._objects = [_glob(x) for x in lists["object"]] if "object" in lists else None
        self._prefabs = [_glob(x) for x in lists["prefab"]] if "prefab" in lists else None
        self._files = [_glob(x) for x in lists["file"]] if "file" in lists else None
        self.uses_file = self._files is not None
        self.conditional = bool(self.has or self._objects or self._prefabs or self._files)
        # 条件も値の決まりも無い（項目が 1 段の名前だけかは TypeRules が見る）→ textconv で、先頭の階層のキーを飛ばすだけで済む
        self.plain = not self.conditional and self.values is None

    def component_ok(self, type_name: str) -> bool:
        return self._components is None or any(r.fullmatch(type_name) for r in self._components)

    def prop_ok(self, prop: str) -> bool:
        return any(r.fullmatch(prop) for r in self._props)

    def conds_ok(self, probe: "Probe") -> bool:
        """component・property・values のほかの条件。必要になったものだけ probe が引く。"""
        if self._objects is not None and not any(r.fullmatch(probe.path) for r in self._objects):
            return False
        if self._files is not None and not (probe.file and any(r.fullmatch(probe.file) for r in self._files)):
            return False
        if self.has:
            for name, guid in probe.components():
                if (guid and guid in self._has_guids) or any(r.fullmatch(name) for r in self._has_names):
                    break
            else:
                return False
        if self._prefabs is not None and not any(r.fullmatch(p) for p in probe.prefabs() for r in self._prefabs):
            return False
        return True


class Probe:
    """ルールの条件に使う、その物の情報（階層パス・同じ GameObject のコンポーネント・入っているプレハブ）。
    コンポーネントとプレハブは、条件に書いてあるルールが当たったときに初めて引く。"""

    def __init__(self, new, old, path: str, fid: int | None = None, target: tuple | None = None, file: str | None = None):
        self.new, self.old = new, old
        self.path = path
        self.fid, self.target = fid, target  # このファイルの中の物 / PrefabInstance の上書き先 (fileID, guid)
        self.file = file  # 差分を取っているファイル（textconv では分からないので None）
        self._loc: tuple | None | bool = False
        self._components: list | None = None

    def _locate(self):
        if self._loc is False:
            loc = None
            for idx in (self.new, self.old):  # 新しい版で引けない（消えた）ときは古い版で引く
                if idx is None:
                    continue
                if self.target is not None:
                    loc = idx.locate(self.target[0], self.target[1]) if self.target[1] else None
                elif self.fid is not None:
                    loc = (idx, self.fid, [])
                    go = idx.go_of(self.fid)
                    inner = idx.locate(go) if go else None  # プレハブの中の GameObject に足したコンポーネント
                    if inner:
                        loc = (idx, self.fid, inner[2])
                if loc:
                    break
            self._loc = loc
        return self._loc

    def components(self) -> list:
        if self._components is None:
            loc = self._locate()
            self._components = loc[0].components_on(loc[1]) if loc else []
        return self._components

    def prefabs(self) -> list[str]:
        loc = self._locate()
        own = [self.file] if self.file and self.file.endswith(".prefab") else []
        return own + (loc[2] if loc else [])


class ListName:
    """配列の要素に、要素の中の項目（key）の値で名前を付ける（stateInfoList[3] → stateInfoList[idle]）。"""

    def __init__(self, raw: dict, source: str):
        self.id: str = raw["id"]
        self.source = source
        self.key: str = raw["key"]
        self.component_text = [raw["component"]] if isinstance(raw["component"], str) else list(raw["component"])
        self.props_text = [raw["property"]] if isinstance(raw["property"], str) else list(raw["property"])
        self._components = [_glob(x) for x in self.component_text]
        self._props = [_glob(x) for x in self.props_text]

    def component_ok(self, type_name: str) -> bool:
        return any(r.fullmatch(type_name) for r in self._components)

    def prop_ok(self, prop: str) -> bool:
        return any(r.fullmatch(prop) for r in self._props)


class ListKeys:
    """1 つの型の list_names。配列の項目（番号を取った形）→ 名前に使う要素の中の項目。"""

    def __init__(self, items: list[ListName]):
        self.items = items
        self._by_prop: dict[str, str | None] = {}

    def __call__(self, path: str) -> str | None:
        prop = clean_prop(path)
        if prop not in self._by_prop:
            self._by_prop[prop] = next((x.key for x in self.items if x.prop_ok(prop)), None)
        return self._by_prop[prop]


def element_names(items: list, key: str) -> list[str] | None:
    """配列の要素の名前（要素の中の項目 key の値。同じ名前が 2 つ以上なら #1 #2）。
    名前を付けられない要素（{…} でない・key が無い・値が空や {…}・項目のパスに使う [ ] . = や改行などを含む）が 1 つでもあるか、
    番号を付けても名前が重なる（a・a・a#1）ときは None（今までどおり番号で出す）。"""
    names = []
    for x in items:
        v = x.get(key) if isinstance(x, dict) else None
        if v is None or isinstance(v, (dict, list)):
            return None
        n = str(v)
        if n == "" or any(c in "[].=" or c < " " for c in n):
            return None
        names.append(n)
    count: dict[str, int] = {}
    for n in names:
        count[n] = count.get(n, 0) + 1
    seen: dict[str, int] = {}
    res = []
    for n in names:
        if count[n] > 1:
            seen[n] = seen.get(n, 0) + 1
            n = f"{n}#{seen[n]}"
        res.append(n)
    return res if len(set(res)) == len(res) else None


class TypeRules:
    """1 つの型（コンポーネント）に当たるルール。項目 → 当たるルール を覚えておく。"""

    def __init__(self, rules: list[Rule]):
        self.rules = rules
        self._by_prop: dict[str, tuple] = {}
        # textconv 用: 先頭の階層で飛ばすキーと、行ごとに調べるルール
        self.top_skip = frozenset(p for r in rules if r.plain for p in r.props_text if SIMPLE_RE.match(p))
        self.rest = [r for r in rules if not r.plain or any(not SIMPLE_RE.match(p) for p in r.props_text)]

    def for_prop(self, prop: str) -> tuple:
        res = self._by_prop.get(prop)
        if res is None:
            res = self._by_prop[prop] = tuple(r for r in self.rules if r.prop_ok(prop))
        return res


class DocRules:
    """一覧で、このファイルの中の 1 つの物を比べるときのルール（diff_value に渡す）。"""

    def __init__(self, tr: TypeRules, probe: Probe):
        self.tr, self.probe = tr, probe

    def check(self, old, new, prop: str, a, b) -> Rule | None:
        """項目 prop の古い値 a・新しい値 b に当たるルール。無ければ None。値の条件があるルールは、葉（中身を持たない値）で見る。"""
        cands = self.tr.for_prop(clean_prop(prop))
        for r in cands:
            if r.values is not None:
                if _container(a) or _container(b):
                    continue
                # 片方の版に項目が無いときは、ある側の値だけで見る（textconv が片側の値で見るのとそろえる）
                if (a is not MISSING and _shown(old, a) not in r.values) or (b is not MISSING and _shown(new, b) not in r.values):
                    continue
            if r.conditional and not r.conds_ok(self.probe):
                continue
            return r
        return None


def _container(v) -> bool:
    return isinstance(v, list) or (isinstance(v, dict) and ref_of(v) is None and not is_vec(v))


def _shown(idx, v) -> str:
    return NO_ITEM if v is MISSING else fmt_value(idx, v)


class RuleSet:
    def __init__(self, rules: list[Rule], warnings: list[str], disabled: list[str], files: list[str], textconv: bool,
                 list_names: list[ListName] | None = None):
        self.all = rules  # --check-rules 用（textconv で効かないものも入っている）
        self.list_names = list_names or []
        self._keys: dict[str, ListKeys | None] = {}
        self.textconv = textconv
        # file の条件は、textconv では元のパスが分からないので効かせない（行は見える）
        self.rules = [r for r in rules if not (textconv and r.uses_file)]
        self.warnings = warnings
        self.disabled = disabled
        self.files = files
        self._types: dict[str, TypeRules | None] = {}

    def for_type(self, type_name: str) -> TypeRules | None:
        """その型に当たるルール。1 つも無ければ None（呼ぶ側は今までどおりの速い道を通る）。"""
        if type_name not in self._types:
            rules = [r for r in self.rules if r.component_ok(type_name)]
            self._types[type_name] = TypeRules(rules) if rules else None
        return self._types[type_name]

    def list_keys(self, type_name: str) -> ListKeys | None:
        """その型の配列に名前を付ける決まり（list_names）。1 つも無ければ None（今までどおり番号）。"""
        if type_name not in self._keys:
            items = [x for x in self.list_names if x.component_ok(type_name)]
            self._keys[type_name] = ListKeys(items) if items else None
        return self._keys[type_name]

    def for_doc(self, old, new, fid: int, type_name: str, path: str) -> DocRules | None:
        tr = self.for_type(type_name)
        return DocRules(tr, Probe(new, old, path, fid=fid, file=new.path)) if tr else None

    def check_mod(self, cands: tuple, sa: str, sb: str, probe: Probe) -> Rule | None:
        """PrefabInstance の上書き 1 つ（古い表示 sa・新しい表示 sb）に当たるルール。"""
        for r in cands:
            if r.values is not None and (sa not in r.values or sb not in r.values):
                continue
            if r.conditional and not r.conds_ok(probe):
                continue
            return r
        return None

    def hides_line(self, cands: tuple, shown: str, probe: Probe) -> bool:
        """textconv の 1 行（片方の版の値 shown）を出さないか。値の条件は、この側の値が中にあるかで見る
        （両方の版で中にあれば差分は出ず、片方だけ本物の値なら、その行が出る＝一覧と同じ結果になる）。"""
        for r in cands:
            if r.values is not None and shown not in r.values:
                continue
            if r.conditional and not r.conds_ok(probe):
                continue
            return True
        return False


# ---------------------------------------------------------------- 読み込み


def _check_rule(raw) -> str:
    """書き方の間違い（無ければ ""）。"""
    if not isinstance(raw, dict):
        return "ルールが {…} の形でない"
    unknown = sorted(k for k in raw if k not in RULE_KEYS)
    if unknown:
        return f"知らないキー: {', '.join(map(str, unknown))}"
    if not isinstance(raw.get("id"), str) or not ID_RE.fullmatch(raw["id"]):
        return "id が無い（半角の英数字と _ . - で書く）"
    if raw.get("action") not in ("collapse", "ignore"):
        return "action は collapse か ignore"
    if raw["action"] == "collapse" and not (isinstance(raw.get("label"), str) and raw["label"]):
        return "collapse には label が要る"
    if "label" in raw and not isinstance(raw["label"], str):
        return "label は文字列"
    if "property" not in raw:
        return "property が無い"
    for k in LIST_KEYS:
        if k not in raw:
            continue
        v = raw[k]
        if not (isinstance(v, str) and (v or k == "values")) and not (
                isinstance(v, list) and v and all(isinstance(x, str) and (x or k == "values") for x in v)):
            return f"{k} は文字列か、文字列の配列"
    return ""


def _check_list_name(raw) -> str:
    """list_names の 1 つの書き方の間違い（無ければ ""）。"""
    if not isinstance(raw, dict):
        return "{…} の形でない"
    unknown = sorted(k for k in raw if k not in LIST_NAME_KEYS)
    if unknown:
        return f"知らないキー: {', '.join(map(str, unknown))}"
    if not isinstance(raw.get("id"), str) or not ID_RE.fullmatch(raw["id"]):
        return "id が無い（半角の英数字と _ . - で書く）"
    for k in ("component", "property"):
        if k not in raw:
            return f"{k} が無い"
        v = raw[k]
        if not (isinstance(v, str) and v) and not (isinstance(v, list) and v and all(isinstance(x, str) and x for x in v)):
            return f"{k} は文字列か、文字列の配列"
    if not (isinstance(raw.get("key"), str) and raw["key"]):
        return "key（名前に使う、要素の中の項目）が無い"
    if "." in raw["key"] or "[" in raw["key"]:
        return "key は要素のすぐ下の項目の名前だけ（. や [ ] は書けない）"
    return ""


def _read(path: str, source: str, warnings: list[str], must: bool) -> tuple[list[Rule], list[str], list[ListName]] | None:
    """1 つのファイル → (ルール, disable の id, list_names)。無い・読めないときは None。"""
    try:
        with open(path, encoding="utf-8-sig") as f:
            data = json.load(f)
    except FileNotFoundError:
        if must:
            warnings.append(f"{source}: ファイルがありません")
        return None
    except (OSError, ValueError, RecursionError) as e:  # RecursionError: 入れ子が深すぎる JSON
        warnings.append(f"{source}: 読めないので使いません（{type(e).__name__}）" if isinstance(e, RecursionError) else f"{source}: 読めないので使いません（{e}）")
        return None
    if not isinstance(data, dict):
        warnings.append(f"{source}: いちばん外が {{…}} の形でないので使いません")
        return None
    for k in data:
        if k not in ("rules", "disable", "list_names") and not str(k).startswith("_"):
            warnings.append(f"{source}: 知らないキー {k} は読みません")
    rules: list[Rule] = []
    raws = data.get("rules", [])
    if not isinstance(raws, list):
        warnings.append(f"{source}: rules が配列でないので読みません")
        raws = []
    seen: set[str] = set()
    for n, raw in enumerate(raws):
        name = raw.get("id") if isinstance(raw, dict) and isinstance(raw.get("id"), str) else f"{n + 1} 番目"
        problem = _check_rule(raw)
        if not problem and raw["id"] in seen:
            problem = "同じ id が前にある"
        if problem:
            warnings.append(f"{source}: ルール {name} は使いません（{problem}）")
            continue
        seen.add(raw["id"])
        rules.append(Rule(raw, source))
    names: list[ListName] = []
    raws = data.get("list_names", [])
    if not isinstance(raws, list):
        warnings.append(f"{source}: list_names が配列でないので読みません")
        raws = []
    for n, raw in enumerate(raws):
        name = raw.get("id") if isinstance(raw, dict) and isinstance(raw.get("id"), str) else f"{n + 1} 番目"
        problem = _check_list_name(raw)
        if not problem and (raw["id"] in seen):
            problem = "同じ id が前にある"
        if problem:
            warnings.append(f"{source}: list_names の {name} は使いません（{problem}）")
            continue
        seen.add(raw["id"])
        names.append(ListName(raw, source))
    disable = data.get("disable", [])
    if not isinstance(disable, list) or not all(isinstance(x, str) for x in disable):
        warnings.append(f"{source}: disable が文字列の配列でないので読みません")
        disable = []
    return rules, disable, names


def load(textconv: bool = False) -> RuleSet:
    """標準のルールにプロジェクトのルールを重ねる。プロジェクトのルールを先に見る（同じ項目に当たったら、プロジェクトのルールが勝つ）。"""
    warnings: list[str] = []
    files: list[str] = []
    std = _read(STD_RULES, os.path.basename(STD_RULES), warnings, must=True)
    rules: dict[str, Rule] = {r.id: r for r in std[0]} if std else {}
    names: dict[str, ListName] = {x.id: x for x in std[2]} if std else {}
    if std:
        files.append(STD_RULES)
    added: dict[str, Rule] = {}
    added_names: dict[str, ListName] = {}
    disabled: list[str] = []
    for path in project_files(PROJECT_RULES):
        got = _read(path, PROJECT_RULES, warnings, must=False)
        if got is None:
            continue
        files.append(path)
        for r in got[0]:
            if r.id in rules:
                rules[r.id] = r  # 標準を置き換える（場所はそのまま）
            else:
                added[r.id] = r
        for x in got[2]:
            if x.id in names:
                names[x.id] = x
            else:
                added_names[x.id] = x
        for i in got[1]:
            if i not in rules and i not in added and i not in names and i not in added_names:
                warnings.append(f"{PROJECT_RULES}: disable の {i} というルールはありません")
            elif i not in disabled:
                disabled.append(i)
    merged = [r for r in list(added.values()) + list(rules.values()) if r.id not in disabled]
    merged_names = [x for x in list(added_names.values()) + list(names.values()) if x.id not in disabled]
    return RuleSet(merged, warnings, disabled, files, textconv, merged_names)


_sets: dict[bool, RuleSet] = {}


def get(textconv: bool = False) -> RuleSet:
    """ルール（1 回の実行で 1 回だけ読む）。どんなファイルでも例外は出さない。"""
    if textconv not in _sets:
        try:
            _sets[textconv] = load(textconv)
        except Exception as e:  # noqa: BLE001  ルールのせいで差分が出せなくなるより、ルールなしで出す
            _sets[textconv] = RuleSet([], [f"ルールを読めなかったので、ルールなしで動きます（{e!r}）"], [], [], textconv)
    return _sets[textconv]


def describe(rs: RuleSet) -> list[str]:
    """--check-rules で出す行。"""
    out = ["読んだファイル:"] + [f"  {p}" for p in rs.files] if rs.files else ["読んだファイル: なし"]
    out.append(f"使うルール: {len(rs.all)} 個（上から順に見て、先に当たったものを使う）")
    for r in rs.all:
        conds = [f"component={','.join(r.component_text)}"] if r.component_text else []
        conds.append(f"property={','.join(r.props_text)}")
        if r.values is not None:
            conds.append("values あり")
        conds += [name for name, on in (("same_object_has", r.has), ("object", r._objects), ("prefab", r._prefabs), ("file", r._files)) if on]
        note = "（textconv では効かない）" if r.uses_file else ""
        label = f" 「{r.label}」" if r.collapse else ""
        out.append(f"  {r.id}: {'collapse' if r.collapse else 'ignore'}{label} [{r.source}] {' / '.join(conds)}{note}")
    if rs.list_names:
        out.append(f"配列の要素に名前を付ける決まり（list_names）: {len(rs.list_names)} 個")
        for x in rs.list_names:
            out.append(f"  {x.id}: [{x.source}] component={','.join(x.component_text)} / property={','.join(x.props_text)} / key={x.key}")
    if rs.disabled:
        out.append(f"止めたルール: {', '.join(rs.disabled)}")
    out.append(f"警告: {len(rs.warnings)} 件")
    out += [f"  {w}" for w in rs.warnings]
    return out

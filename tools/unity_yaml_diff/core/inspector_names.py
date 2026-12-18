"""シリアライズ名（m_LocalPosition など）に、インスペクターでの名前（Position など）を添える。

名前の決め方（先に見つかった物を使う）:
  1. 表: ツールの inspector_names.json と、プロジェクトの unity_yaml_diff_names.json（あれば。こちらが優先）
     {"型名": {"項目": "名前"}}。項目は . 区切りで [n] は書かない。いちばん長く一致した所までを表の名前にする。
     "*" はどの型にも効く。
  2. 自分たちのスクリプト: .cs の [DisplayName("…")]（LabelText・InspectorName も拾う）
  3. Unity の NicifyVariableName と同じ規則（m_・_・k+大文字を取り、単語に分け、頭を大文字）
表で決まらなかった残りの部分は 2・3 で作り、「Main > Start Lifetime」のように「 > 」でつなぐ。
x・y・z・w・r・g・b・a は「Position X」のように空白でつなぐ。
規則で作った名前が元の名前と同じ（m_・_・空白・大小を無視して一致）なら、名前は添えない。
"""
from __future__ import annotations

import json
import os
import re

TOOL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STD_TABLE = os.path.join(TOOL_DIR, "inspector_names.json")
PROJECT_TABLE = "unity_yaml_diff_names.json"

VEC_ONE = set("xyzwrgba")
VEC_MULTI = {"xy", "xyz", "xyzw", "rgb", "rgba"}  # まとめて出した x・y… の組
SKIP_SEGS = {"scalar"}  # ParticleSystem の MinMaxCurve の値など、インスペクターでは名前の出ない段
# [3] と、list_names で名前を付けた要素の [sword]。名前は数字・- で始まらないものだけ（[rid=12]・[-4520…] は今までどおり入れない）
INDEX_RE = re.compile(r"\[(\d+|(?!-?\d)[^\]=\[]+)\]")
NUM_RE = re.compile(r"\[(\d+)\]")
PROP_RE = re.compile(r"^\.([A-Za-z_](?:\[(?!-?\d)[^\]=\[]+\]|[\w\[\]\.])*)")  # [ ] の中は、list_names の名前（空白・# を含む）も 1 つの項目にする
TYPE_RE = re.compile(r"\(([^()]+)\)\s*$")
ATTR_RE = re.compile(r'\b(?:DisplayName|LabelText|InspectorName)\s*\(\s*"((?:[^"\\]|\\.)*)"')
ATTR_BLOCK_RE = re.compile(r"\[[^\[\]]*(?:\([^()]*\))?[^\[\]]*\]")
FIELD_RE = re.compile(r"(?<![\w(])([A-Za-z_]\w*)\s*(?:=[^;]*)?;\s*(?://.*)?$")

_tables: dict[str, dict[str, str]] | None = None
_roots: list[str] = []
_scripts: dict[str, str] = {}  # 型名 → .cs のパス
_script_names: dict[str, dict[str, str]] = {}  # .cs のパス → {項目: 名前}


def set_root(root: str) -> None:
    """プロジェクトの表を探す場所（リポジトリのいちばん上）を覚える。"""
    if root and root not in _roots:
        _roots.append(root)


def note_script(type_name: str, cs_path: str) -> None:
    if type_name and cs_path.endswith(".cs"):
        _scripts.setdefault(type_name, cs_path)


def _load(path: str, into: dict) -> None:
    try:
        with open(path, encoding="utf-8-sig") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return
    if not isinstance(data, dict):
        return
    for typ, m in data.items():
        if isinstance(m, dict):
            into.setdefault(typ, {}).update({k: v for k, v in m.items() if isinstance(v, str)})


def project_files(name: str) -> list[str]:
    """プロジェクトが置くファイル（名前の表・ルール）の候補。リポジトリのいちばん上、Unity プロジェクトのいちばん上（tools/ の 1 つ上）。"""
    cands = [os.path.join(r, name) for r in _roots]
    cands.append(os.path.join(os.path.dirname(os.path.dirname(TOOL_DIR)), name))
    res: list[str] = []
    for p in cands:
        p = os.path.normcase(os.path.abspath(p))
        if p not in res:
            res.append(p)
    return res


def _table() -> dict[str, dict[str, str]]:
    global _tables
    if _tables is None:
        t: dict[str, dict[str, str]] = {}
        _load(STD_TABLE, t)
        for p in project_files(PROJECT_TABLE):
            _load(p, t)
        _tables = t
    return _tables


def nicify(name: str) -> str:
    """Unity の ObjectNames.NicifyVariableName と同じ考え方で、変数名を見出しの形にする。"""
    s = name
    if s.startswith("m_"):
        s = s[2:]
    elif len(s) > 1 and s[0] == "k" and s[1].isupper():
        s = s[1:]
    s = s.lstrip("_")
    s = re.sub(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])|(?<=[A-Za-z])(?=[0-9])", " ", s)
    s = s.replace("_", " ").strip()
    return s[:1].upper() + s[1:] if s else name


def _script_table(type_name: str) -> dict[str, str]:
    path = _scripts.get(type_name)
    if not path:
        return {}
    if path not in _script_names:
        names: dict[str, str] = {}
        try:
            with open(path, encoding="utf-8-sig", errors="replace") as f:
                lines = f.read().splitlines()
        except OSError:
            lines = []
        pending = None
        for line in lines:
            code = line.split("//", 1)[0] if '"' not in line else line
            m = ATTR_RE.search(code)
            if m:
                pending = m.group(1)
                rest = code[code.find("]", m.end()) + 1:] if "]" in code[m.end():] else ""
                code = rest
            decl = ATTR_BLOCK_RE.sub(" ", code).strip()  # [Min(0)][SerializeField] などの属性を外す
            if pending is None or not decl:
                continue  # 属性だけの行・空行は、次の行の項目に付ける
            f_ = FIELD_RE.search(decl) if decl.endswith(";") and "(" not in decl.split("=", 1)[0] and "{" not in decl else None
            if f_:
                names.setdefault(f_.group(1), pending)
            pending = None  # 項目の宣言でない行（enum の値・クラス・メソッド・プロパティなど）に付いた名前は捨てる
        _script_names[path] = names
    return _script_names[path]


def _norm(s: str) -> str:
    s = NUM_RE.sub("", s).replace("[]", "").replace(MARK, "")
    s = re.sub(r"(^|[.\s>/])m_", r"\1", s)
    return re.sub(r"[\s_.>/()]", "", s).lower()


_label_memo: dict[tuple[str, str], str] = {}
MARK = "\x00"  # 覚えた名前の中の [n] の置き場所


def label(type_name: str, prop: str) -> str:
    """型名と項目（m_LocalPosition.x など）から、インスペクターでの名前。元の名前と同じなら ""。
    [n] を外した形で覚えておき、番号だけ後から戻す（同じ項目を何万回も引くため）。"""
    if not type_name or not prop:
        return ""
    generic = INDEX_RE.sub("[]", prop)
    key = (type_name, generic)
    text = _label_memo.get(key)
    if text is None:
        text = _label_generic(type_name, generic)
        _label_memo[key] = text
    if not text or MARK not in text:
        return text
    nums = iter(INDEX_RE.findall(prop))
    return "".join(f"[{next(nums, '?')}]" if ch == MARK else ch for ch in text)


def _label_generic(type_name: str, prop: str) -> str:
    """label の中身。prop の番号は [] に、名前の番号の所は MARK にしてある。"""
    segs = prop.split(".")
    clean = [s.replace("[]", "") for s in segs]
    tab = _table()
    typed, anyt = tab.get(type_name, {}), tab.get("*", {})
    parts: list[str] = []
    start = 0
    for k in range(len(clean), 0, -1):
        key = ".".join(clean[:k])
        if typed.get(key) or anyt.get(key):
            # 表で決まる所まで。途中の段も表にあれば表の名前、無ければ規則の名前（「Main > Start Lifetime」）
            for j in range(1, k + 1):
                sub = ".".join(clean[:j])
                name = typed.get(sub) or anyt.get(sub) or nicify(clean[j - 1])
                parts.append(name + MARK * segs[j - 1].count("[]"))
            start = k
            break
    scripted = _script_table(type_name)
    rest = list(zip(segs[start:], clean[start:]))
    last = max((n for n, (_, c) in enumerate(rest) if c not in SKIP_SEGS), default=-1)
    for n, (seg, c) in enumerate(rest):
        if c in SKIP_SEGS or c in VEC_MULTI:
            continue
        if c in VEC_ONE and n == last:  # 最後の x・y… は「Position X」のように空白でつなぐ
            if parts:
                parts[-1] += " " + c.upper()
            else:
                parts.append(c.upper())
            continue
        idx = MARK * seg.count("[]")
        if c in VEC_ONE:
            parts.append(c.upper() + idx)
        elif c in scripted:
            parts.append(scripted[c] + idx)
        else:
            parts.append(nicify(c) + idx)
    if not parts:
        return ""
    text = " > ".join(parts)
    return "" if _norm(text) == _norm(prop) else text


_where_types: dict[str, str] = {}  # 「どこ」→ 末尾の (型名)。無ければ ""
_detail_memo: dict[tuple[str, str], str] = {}


def label_detail(where: str, detail: str) -> str:
    """一覧の detail（「.項目 …」）の、先頭の .項目 の直後に「 [名前]」を入れる。
    同じ型・同じ detail は何度も出るので、結果を覚えておく。"""
    if not where or not detail:
        return detail
    typ = _where_types.get(where)
    if typ is None:
        t = TYPE_RE.search(where)
        typ = _where_types[where] = t.group(1) if t else ""
    if not typ:
        return detail
    key = (typ, detail)
    res = _detail_memo.get(key)
    if res is None:
        res = _detail_memo[key] = _label_detail(typ, detail)
    return res


def _label_detail(type_name: str, detail: str) -> str:
    m = PROP_RE.match(detail)
    if not m:
        return detail
    prop = m.group(1).rstrip(".")
    name = label(type_name, prop)
    if not name:
        return detail
    end = m.start(1) + len(prop)
    return f"{detail[:end]} [{name}]{detail[end:]}"

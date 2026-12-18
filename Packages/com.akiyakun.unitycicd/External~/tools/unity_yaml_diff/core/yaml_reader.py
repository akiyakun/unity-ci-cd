"""Unity の YAML の読み込み（PyYAML を使わない）。"""
from __future__ import annotations

import re
import sys
from dataclasses import dataclass

from .settings import HEADER_RE


# Unity が書く YAML だけを読む小さな読み込み。値はすべて文字列のまま（PyYAML の BaseLoader と同じ）。

_KEY_RE = re.compile(r'^((?:"(?:[^"\\]|\\.)*")|(?:\'(?:[^\']|\'\')*\')|(?:[^\s\'"{\[#\-][^:]*)|(?:-[^\s:][^:]*)):(?: |$)')


class _Lines:
    def __init__(self, text: str):
        raws = text.split("\n")
        if "\r" in text:
            raws = [raw.rstrip("\r") for raw in raws]
        # (字下げの数, 字下げを取った中身)
        self.items: list[tuple[int, str]] = [(len(raw) - len(txt), txt) for raw, txt in zip(raws, [raw.lstrip(" ") for raw in raws])]
        self.i = 0

    def peek(self):
        """空の行（空白だけの行も）を飛ばして、今の行を返す。"""
        items = self.items
        i = self.i
        while i < len(items):
            cur = items[i]
            if cur[1] and not cur[1].isspace():
                self.i = i
                return cur
            i += 1
        self.i = i
        return None


def _unescape_double(s: str) -> str:
    out = []
    i = 0
    simple = {"n": "\n", "t": "\t", "r": "\r", "0": "\0", "\\": "\\", '"': '"', "/": "/", " ": " ", "a": "\a", "b": "\b",
              "e": "\x1b", "f": "\f", "v": "\v", "N": "\x85", "_": "\xa0", "L": " ", "P": " ", "\t": "\t"}
    while i < len(s):
        c = s[i]
        if c == "\\" and i + 1 < len(s):
            n = s[i + 1]
            if n in simple:
                out.append(simple[n]); i += 2; continue
            width = {"x": 2, "u": 4, "U": 8}.get(n)
            if width:
                try:
                    out.append(chr(int(s[i + 2 : i + 2 + width], 16))); i += 2 + width; continue
                except ValueError:
                    pass
        out.append(c)
        i += 1
    return "".join(out)


def _fold(parts: list[str], double: bool) -> str:
    """複数行の引用符付き文字列をつなぐ（改行 1 つ → 空白、空行 → 改行、行末の \\ → そのままつなぐ）。"""
    res = parts[0].rstrip(" \t") if len(parts) > 1 else parts[0]
    pending_newlines = 0
    for k, p in enumerate(parts[1:], 1):
        last = k == len(parts) - 1
        q = p.strip(" \t") if not last else p.lstrip(" \t")
        if q == "" and not last:
            pending_newlines += 1
            continue
        if pending_newlines:
            res += "\n" * pending_newlines
            pending_newlines = 0
        elif double and res.endswith("\\") and not res.endswith("\\\\"):
            res = res[:-1]
        else:
            res += " "
        res += q
    return res


def _closing_quote(s: str, q: str) -> int:
    """1 行の中の閉じる引用符の位置。無ければ -1（'' と \\x は閉じる引用符ではない）。"""
    j = 0
    if q == "'":
        while True:
            j = s.find("'", j)
            if j < 0:
                return -1
            if j + 1 < len(s) and s[j + 1] == "'":
                j += 2
                continue
            return j
    while j < len(s):
        c = s[j]
        if c == "\\":
            j += 2  # 行末の \\ は改行ごと飛ばすので、次の行は先頭から見る
            continue
        if c == '"':
            return j
        j += 1
    return -1


def _read_quoted(lines: _Lines, first: str) -> str:
    """first は引用符で始まる。閉じるまで次の行も読む（新しく足した行だけを見る。長い文字列でも遅くならないように）。"""
    q = first[0]
    parts = [first[1:]]
    while True:
        j = _closing_quote(parts[-1], q)
        if j >= 0:
            parts[-1] = parts[-1][:j]
            if q == "'":
                return _fold(parts, False).replace("''", "'")
            return _unescape_double(_fold(parts, True))
        lines.i += 1
        if lines.i >= len(lines.items):
            return "\n".join(parts)
        parts.append(lines.items[lines.i][1] if lines.items[lines.i][1] else "")


def _parse_flow(s: str, pos: int = 0):
    """{a: b, c: [d]} / [a, b] を読む。(値, 次の位置)"""
    def skip(p):
        while p < len(s) and s[p] in " \t\n":
            p += 1
        return p

    def scalar(p, stops):
        p = skip(p)
        if p < len(s) and s[p] in "'\"":
            q = s[p]; p += 1; buf = []
            while p < len(s):
                if q == "'" and s[p] == "'" and p + 1 < len(s) and s[p + 1] == "'":
                    buf.append("'"); p += 2; continue
                if q == '"' and s[p] == "\\" and p + 1 < len(s):
                    buf.append(s[p : p + 2]); p += 2; continue
                if s[p] == q:
                    p += 1; break
                buf.append(s[p]); p += 1
            v = "".join(buf)
            return (_unescape_double(v) if q == '"' else v), p
        start = p
        while p < len(s) and s[p] not in stops:
            if s[p] == ":" and "}" in stops and (p + 1 >= len(s) or s[p + 1] in " ,}"):
                break
            p += 1
        return s[start:p].strip(), p

    def value(p):
        p = skip(p)
        if p < len(s) and s[p] == "{":
            return mapping(p)
        if p < len(s) and s[p] == "[":
            return seq(p)
        return scalar(p, ",}]")

    def stuck(p, before):
        # 1 回まわっても位置が変わらなければ、次も同じになって止まらない（[a: b] や { の中の ] など）
        if p == before:
            raise ValueError(f"{{…}} / […] を読めません（{p + 1} 文字目）: {s[:80]}")

    def mapping(p):
        p += 1; d = {}
        while True:
            before = p
            p = skip(p)
            if p >= len(s) or s[p] == "}":
                return d, p + 1
            k, p = scalar(p, ":,}")
            p = skip(p)
            if p < len(s) and s[p] == ":":
                v, p = value(p + 1)
            else:
                v = ""
            d[k] = v
            p = skip(p)
            if p < len(s) and s[p] == ",":
                p += 1
            stuck(p, before)

    def seq(p):
        p += 1; lst = []
        while True:
            before = p
            p = skip(p)
            if p >= len(s) or s[p] == "]":
                return lst, p + 1
            v, p = value(p)
            lst.append(v)
            p = skip(p)
            if p < len(s) and s[p] == ",":
                p += 1
            stuck(p, before)

    return value(pos)


# {fileID: 0} や {x: 0, y: 0, z: 0} のような、1 行で引用符も入れ子も無い形（Unity の出すものはほとんどこれ）
_SIMPLE_FLOW_RE = re.compile(r"\{(\w+: [^\s,:{}\[\]'\"]+(?:, \w+: [^\s,:{}\[\]'\"]+)*)\}")


def _read_flow(lines: _Lines, first: str):
    m = _SIMPLE_FLOW_RE.fullmatch(first)
    if m:  # 速い道。下の 1 文字ずつ読む読み方と同じ結果になる形だけ
        return dict([kv.split(": ") for kv in m.group(1).split(", ")])
    buf = first
    depth = 0
    while True:
        depth = 0; inq = None; esc = False
        for ch in buf:
            if inq:
                if esc: esc = False
                elif ch == "\\" and inq == '"': esc = True
                elif ch == inq: inq = None
            elif ch in "'\"": inq = ch
            elif ch in "{[": depth += 1
            elif ch in "}]": depth -= 1
        if depth <= 0 or lines.i + 1 >= len(lines.items):
            break
        lines.i += 1
        buf += " " + lines.items[lines.i][1]
    return _parse_flow(buf)[0]


_BLOCK_MARKS = frozenset(("|", "|-", "|+", ">", ">-", ">+"))
_SPECIAL_START = "'\"{[|>"  # 値の 1 文字目がこれなら、引用符・{…}・[…]・| > かもしれない


def _scalar_value(lines: _Lines, rest: str, indent: int):
    """key: の後ろ（または - の後ろ）の値。lines.i は今の行を指している。読み終えたら次の行へ進める。"""
    c = rest[:1]
    if c == "'" or c == '"':
        v = _read_quoted(lines, rest)
        lines.i += 1
        return v
    if c == "{" or c == "[":
        v = _read_flow(lines, rest)
        lines.i += 1
        return v
    items = lines.items
    i = lines.i + 1
    if rest not in _BLOCK_MARKS and (i >= len(items) or items[i][1] == "" or items[i][0] <= indent):
        lines.i = i  # 1 行だけの素の文字列（ほとんどの値はこれ）
        return rest.strip()
    if rest in _BLOCK_MARKS:
        lines.i += 1
        body = []
        block_indent = None
        while lines.i < len(lines.items):
            ind, txt = lines.items[lines.i]
            if txt == "":
                body.append(""); lines.i += 1; continue
            if ind <= indent:
                break
            if block_indent is None:
                block_indent = ind
            body.append(" " * (ind - block_indent) + txt)
            lines.i += 1
        while body and body[-1] == "":
            body.pop()
        text = "\n".join(body) if rest[0] == "|" else " ".join(body)
        return text + ("\n" if rest in ("|", ">") and body else "")
    # 素の文字列（次の行が深ければ続き）
    parts = [rest]
    lines.i += 1
    while lines.i < len(lines.items):
        ind, txt = lines.items[lines.i]
        if txt == "" or ind <= indent:
            break
        parts.append(txt)
        lines.i += 1
    return " ".join(p.strip() for p in parts).strip()


def _parse_node(lines: _Lines, indent: int):
    top = lines.peek()
    if top is None:
        return ""
    ind, txt = top
    if txt == "-" or txt.startswith("- "):
        return _parse_seq(lines, ind)
    if _KEY_RE.match(txt):
        return _parse_map(lines, ind)
    return _scalar_value(lines, txt, ind - 1)


def _key_text(k: str) -> str:
    if k.startswith('"'):
        return _unescape_double(k[1:-1])
    if k.startswith("'"):
        return k[1:-1].replace("''", "'")
    return k.strip()


def _value_below_key(lines: _Lines, ind: int):
    """key: の後ろに何も無いとき。次の行からが値（深い行か、同じ深さの - ）。無ければ ""。"""
    lines.i += 1
    nxt = lines.peek()
    if nxt is not None and (nxt[0] > ind or (nxt[0] == ind and (nxt[1] == "-" or nxt[1].startswith("- ")))):
        return _parse_node(lines, ind)
    return ""


def _parse_map(lines: _Lines, ind: int) -> dict:
    d: dict = {}
    items = lines.items
    last = len(items) - 1
    while True:
        cur = lines.peek()
        if cur is None or cur[0] != ind:
            break
        txt = cur[1]
        m = _KEY_RE.match(txt)
        if not m:
            break
        k = m.group(1)
        key = _key_text(k) if k[0] in "\"'" else k.strip()
        rest = txt[m.end():].strip()
        if not rest:
            d[key] = _value_below_key(lines, ind)
            continue
        i = lines.i
        if rest[0] not in _SPECIAL_START and (i == last or items[i + 1][0] <= ind or items[i + 1][1] == ""):
            # 1 行だけの素の文字列（ほとんどの行はこれ）。_scalar_value の最後の読み方と同じ結果
            lines.i = i + 1
            d[key] = rest
        else:
            d[key] = _scalar_value(lines, rest, ind)
    return d


def _parse_seq(lines: _Lines, ind: int) -> list:
    lst = []
    while True:
        cur = lines.peek()
        if cur is None or cur[0] != ind or not (cur[1] == "-" or cur[1].startswith("- ")):
            break
        item = cur[1][1:].lstrip(" ")
        item_ind = ind + (len(cur[1]) - len(item))
        if item == "":
            lines.i += 1
            nxt = lines.peek()
            lst.append(_parse_node(lines, ind) if nxt is not None and nxt[0] > ind else "")
            continue
        # 行の中身を「深い行」として読み直す
        lines.items[lines.i] = (item_ind, item)
        if item == "-" or item.startswith("- "):
            lst.append(_parse_seq(lines, item_ind))
        elif _KEY_RE.match(item):
            lst.append(_parse_map(lines, item_ind))
        else:
            lst.append(_scalar_value(lines, item, ind))
    return lst


def load_unity_doc(body: str):
    lines = _Lines(body)
    return _parse_node(lines, -1)



warnings = 0  # 読めないかたまりの数（parse_cache が、警告の出た結果を残さないために見る）


@dataclass
class Doc:
    file_id: int
    class_id: int
    type_name: str
    props: dict
    stripped: bool


# かたまりの中身 → 読んだ結果。比べる 2 つの版はほとんどのかたまりが同じ文字列なので、同じものは 1 回だけ読む。
# 読んだ結果（props）は版をまたいで同じ物を指すので、使う側で書き換えないこと。
_doc_memo: dict[str, object] = {}


def parse_unity_yaml(text: str) -> dict[int, Doc]:
    docs: dict[int, Doc] = {}
    matches = list(HEADER_RE.finditer(text))
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        body = text[m.end() : end]
        try:
            data = _doc_memo.get(body)
            if data is None:
                data = _doc_memo[body] = load_unity_doc(body)
        except Exception as e:  # noqa: BLE001  読めないかたまりは飛ばして続ける
            global warnings
            warnings += 1
            print(f"警告: YAML を読めないかたまりがありました（fileID {m.group(2)}）: {e}", file=sys.stderr)
            continue
        if not isinstance(data, dict) or not data:
            continue
        type_name, props = next(iter(data.items()))
        fid = int(m.group(2))
        docs[fid] = Doc(fid, int(m.group(1)), type_name, props if isinstance(props, dict) else {}, bool(m.group(3)))
    return docs


def ref_of(v) -> tuple[int, str | None] | None:
    """{fileID: x, guid: y, type: z} を (fileID, guid) にする。参照でなければ None。"""
    if isinstance(v, dict) and "fileID" in v and set(v.keys()) <= {"fileID", "guid", "type"}:
        try:
            return int(v["fileID"]), (v.get("guid") or None)
        except (TypeError, ValueError):
            return None
    return None


def to_int(v, default: int = 0) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return default

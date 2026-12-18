"""値の表示と比較。"""
from __future__ import annotations

import re

from .settings import EMPTY, FLOAT_EPS, MAX_VALUE_LEN
from .yaml_reader import ref_of
from .index import Index


VEC_KEYS = [set("xy"), set("xyz"), set("xyzw"), set("rgba")]


def is_vec(v) -> bool:
    return isinstance(v, dict) and set(v.keys()) in VEC_KEYS and all(not isinstance(x, (dict, list)) for x in v.values())


def scalar_eq(a, b) -> bool:
    if a == b:
        return True
    try:
        fa, fb = float(a), float(b)
    except (TypeError, ValueError):
        return False
    return abs(fa - fb) <= FLOAT_EPS * max(1.0, abs(fa), abs(fb))


def deep_eq(a, b) -> bool:
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(deep_eq(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(deep_eq(x, y) for x, y in zip(a, b))
    if isinstance(a, (dict, list)) or isinstance(b, (dict, list)):
        return False
    return scalar_eq(a, b)


def fmt_scalar(v) -> str:
    if v is None:
        return EMPTY
    s = str(v)
    if "\n" in s or len(s) > MAX_VALUE_LEN:
        one = s.replace("\n", "⏎")
        return f"「{one[:MAX_VALUE_LEN]}…」({len(s)} 文字)"
    return s if s != "" else EMPTY


def fmt_value(idx: Index, v) -> str:
    r = ref_of(v)
    if r is not None:
        return idx.describe_ref(r)
    if is_vec(v):
        return "(" + ", ".join(fmt_scalar(v[k]) for k in v) + ")"
    if isinstance(v, list):
        return f"[{len(v)} 個]" if v else "[]"
    if isinstance(v, dict):
        return "{" + ", ".join(f"{k}: {fmt_value(idx, x)}" for k, x in list(v.items())[:4]) + (", …}" if len(v) > 4 else "}")
    return fmt_scalar(v)


def pretty_prop(p: str) -> str:
    """Unity の propertyPath（a.Array.data[2].b）を a[2].b にそろえる。"""
    if ".Array." not in p:  # 配列でない項目（ほとんど）はそのまま
        return p
    p = re.sub(r"\.Array\.data\[(\d+)\]", r"[\1]", p)
    p = re.sub(r"\.Array\.size$", " の要素数", p)
    return p

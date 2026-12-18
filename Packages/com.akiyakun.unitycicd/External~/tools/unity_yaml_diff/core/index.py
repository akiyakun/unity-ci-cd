"""1 つのファイルの索引（fileID → 階層パス・コンポーネント名）。"""
from __future__ import annotations

import os

from .settings import MASK63, NONE_REF
from .git_repo import Git, short_asset
from .animator import AnimatorNames, is_animator
from .guids import GuidMap
from .inspector_names import note_script
from .parse_cache import parse_cached
from .yaml_reader import Doc, parse_unity_yaml, ref_of


class Index:
    """1 つのシーン・プレハブ・Animator Controller。fileID から階層パス・型名を引く。"""

    def __init__(self, ctx: "Context", rev, path: str, text: str, depth: int = 0):
        self.ctx = ctx
        self.rev = rev
        self.path = path
        self.depth = depth
        # 元のプレハブ（depth > 0）は多くのシーンで同じものを読むので、結果を .git の中に残して使い回す
        self.docs = parse_cached(ctx.guids.git_dir(), text) if depth > 0 else parse_unity_yaml(text)
        self._tpath: dict[int, str] = {}
        self._resolved: dict[int, tuple] = {}
        self._root: int | None | bool = False
        self._sib: dict | None = None
        self._by_go: dict[int, list[int]] | None = None
        self._comps: dict[int, list] = {}
        self._anim: AnimatorNames | None | bool = False

    @property
    def anim(self) -> AnimatorNames | None:
        """Animator Controller のファイルなら、物の名前（AnimatorNames）。シーン・プレハブなら None。"""
        if self._anim is False:
            self._anim = AnimatorNames(self.docs) if is_animator(self.docs) else None
        return self._anim  # type: ignore[return-value]

    def doc(self, fid: int) -> Doc | None:
        return self.docs.get(fid)

    def source_index(self, guid: str | None) -> "Index | None":
        if not guid or self.depth > 6:
            return None
        p = self.ctx.guids.path(guid, self.rev)  # 移動・名前の変更をまたいでも、この版でのパスで読む
        if not p or not p.endswith(".prefab"):
            return None
        return self.ctx.load(self.rev, p, self.depth + 1)

    def pi_source(self, pi_fid: int) -> "Index | None":
        d = self.doc(pi_fid)
        src = ref_of(d.props.get("m_SourcePrefab")) if d else None
        return self.source_index(src[1]) if src else None

    def pi_parent(self, pi_fid: int) -> int:
        d = self.doc(pi_fid)
        tp = ref_of((d.props.get("m_Modification") or {}).get("m_TransformParent")) if d else None
        return tp[0] if tp else 0

    def root_transform(self) -> int | None:
        """プレハブのルートの Transform（ルートがインスタンス＝バリアントなら、その stripped の Transform）。"""
        if self._root is not False:
            return self._root  # type: ignore[return-value]
        res = None
        for d in self.docs.values():
            if d.type_name in ("Transform", "RectTransform") and not d.stripped:
                f = ref_of(d.props.get("m_Father"))
                if f and f[0] == 0:
                    res = d.file_id
                    break
        if res is None:
            for d in self.docs.values():
                if d.type_name == "PrefabInstance" and self.pi_parent(d.file_id) == 0:
                    si = self.pi_source(d.file_id)
                    srt = si.root_transform() if si else None
                    for s in self.docs.values():
                        if s.stripped and s.type_name in ("Transform", "RectTransform"):
                            pi = ref_of(s.props.get("m_PrefabInstance"))
                            src = ref_of(s.props.get("m_CorrespondingSourceObject"))
                            if pi and pi[0] == d.file_id and src and (srt is None or src[0] == srt):
                                res = s.file_id
                                break
                    break
        self._root = res
        return res

    # --- 型名
    def type_label(self, fid: int) -> str:
        d = self.doc(fid)
        if d is None:
            return ""
        if d.type_name == "MonoBehaviour":
            s = ref_of(d.props.get("m_Script"))
            if s and s[1]:
                p = self.ctx.guids.path(s[1])
                if p:
                    name = os.path.basename(p)
                    if name.endswith(".cs"):
                        note_script(name[:-3], os.path.join(self.ctx.git.root, p))  # [DisplayName] を読むため
                    return name[:-3] if name.endswith(".cs") else f"{name}#{s[0]}"
                return f"スクリプト不明 guid:{s[1][:8]}"
            if d.stripped:
                src = ref_of(d.props.get("m_CorrespondingSourceObject"))
                si = self.source_index(src[1]) if src else None
                if si and src:
                    t = si.resolve(src[0])[1]
                    if t:
                        return t
            return "MonoBehaviour"
        return d.type_name

    # --- 階層パス
    def go_of(self, fid: int) -> int | None:
        d = self.doc(fid)
        if d is None:
            return None
        if d.type_name == "GameObject":
            return fid
        g = ref_of(d.props.get("m_GameObject"))
        return g[0] if g else None

    def transform_of_go(self, go: int) -> int | None:
        d = self.doc(go)
        if d is None:
            return None
        for c in d.props.get("m_Component", []) or []:
            r = ref_of(c.get("component")) if isinstance(c, dict) else None
            if r:
                cd = self.doc(r[0])
                if cd and cd.type_name in ("Transform", "RectTransform"):
                    return r[0]
        return None

    def instance_root_name(self, pi_fid: int) -> str:
        """プレハブのインスタンスの名前（ルートの m_Name の上書きか、プレハブのルートの名前）。"""
        pi = self.doc(pi_fid)
        if pi is None:
            return "?"
        mods = [m for m in ((pi.props.get("m_Modification") or {}).get("m_Modifications") or []) if isinstance(m, dict)]
        names = [m for m in mods if m.get("propertyPath") == "m_Name"]
        if len(names) == 1:
            return str(names[0].get("value"))
        si = self.pi_source(pi_fid)
        if si is not None:
            rt = si.root_transform()
            root_go = si.go_of(rt) if rt is not None else None
            for m in names:
                t = ref_of(m.get("target"))
                if t and root_go is not None and t[0] == root_go:
                    return str(m.get("value"))
            if rt is not None:
                return si.transform_path(rt).split("/")[-1]
        src = ref_of(pi.props.get("m_SourcePrefab"))
        if src and src[1]:
            p = self.ctx.guids.path(src[1])
            if p:
                return os.path.splitext(os.path.basename(p))[0]
        return "?"

    def instance_path(self, pi_fid: int) -> str:
        parent = self.pi_parent(pi_fid)
        name = self.instance_root_name(pi_fid) + self.sibling_suffix(parent, ("pi", pi_fid))
        return f"{self.transform_path(parent)}/{name}" if parent else name

    def sibling_suffix(self, father: int, key: tuple) -> str:
        """同じ親の下に同じ名前の物が複数あるとき、並び順で #1, #2 … を返す（1 つだけなら ''）。"""
        if self._sib is None:
            self._sib = self._build_kids()
            self._sib_done: dict[int, dict] = {}
        if father not in self._sib_done:  # 名前は聞かれた親の分だけ引く（プレハブを読むことがあるため）
            names: dict[str, list] = {}
            for k in self._sib.get(father, []):
                names.setdefault(self._own_name(k), []).append(k)
            self._sib_done[father] = {k: f"#{i}" for same in names.values() if len(same) > 1 for i, k in enumerate(same, 1)}
        return self._sib_done[father].get(key, "")

    def _build_kids(self) -> dict:
        kids: dict[int, list] = {}
        seen: set = set()
        # 親の m_Children の並び順を優先
        for d in self.docs.values():
            if d.type_name not in ("Transform", "RectTransform") or d.stripped:
                continue
            for c in d.props.get("m_Children") or []:
                r = ref_of(c)
                cd = self.doc(r[0]) if r else None
                if cd is None:
                    continue
                if cd.stripped:
                    pi = ref_of(cd.props.get("m_PrefabInstance"))
                    key = ("pi", pi[0]) if pi else None
                else:
                    key = ("t", cd.file_id)
                if key and key not in seen:
                    seen.add(key)
                    kids.setdefault(d.file_id, []).append(key)
        # 親がプレハブの中の物（stripped）のときはファイルの並び順
        for d in self.docs.values():
            if d.type_name in ("Transform", "RectTransform") and not d.stripped:
                f = ref_of(d.props.get("m_Father"))
                key = ("t", d.file_id)
                if f and f[0] and key not in seen:
                    seen.add(key)
                    kids.setdefault(f[0], []).append(key)
            elif d.type_name == "PrefabInstance":
                f = self.pi_parent(d.file_id)
                key = ("pi", d.file_id)
                if f and key not in seen:
                    seen.add(key)
                    kids.setdefault(f, []).append(key)
        return kids

    def _own_name(self, key: tuple) -> str:
        if key[0] == "pi":
            return self.instance_root_name(key[1])
        d = self.doc(key[1])
        g = ref_of(d.props.get("m_GameObject")) if d else None
        gd = self.doc(g[0]) if g else None
        if gd is not None and gd.stripped:
            return self.stripped_path(gd).split("/")[-1]
        return str(gd.props.get("m_Name", "?")) if gd else "?"

    def inner(self, si: "Index", fid: int) -> tuple[str | None, str]:
        """プレハブ si の中の fileID → (ルートより下の相対パス, 型名)。引けなければ (None, '')。"""
        p, t = si.resolve(fid)
        if p is None:
            return None, t
        parts = p.split("/", 1)
        return (parts[1] if len(parts) > 1 else ""), t

    def stripped_path(self, d: Doc) -> str:
        pi = ref_of(d.props.get("m_PrefabInstance"))
        src = ref_of(d.props.get("m_CorrespondingSourceObject"))
        base = self.instance_path(pi[0]) if pi else "?"
        si = self.pi_source(pi[0]) if pi else None
        if si and src:
            rel, _ = self.inner(si, src[0])
            if rel is None:
                return f"{base}/?"
            return f"{base}/{rel}" if rel else base
        return f"{base}/?"

    def transform_path(self, t: int) -> str:
        if t in self._tpath:
            return self._tpath[t]
        self._tpath[t] = "…"  # 循環よけ
        d = self.doc(t)
        if d is None:
            p, _ = self.resolve(t)
            res = p or f"?({t})"
        elif d.stripped:
            res = self.stripped_path(d)
        else:
            g = ref_of(d.props.get("m_GameObject"))
            gd = self.doc(g[0]) if g else None
            if gd is not None and gd.stripped:
                name = self.stripped_path(gd).split("/")[-1]
            else:
                name = str(gd.props.get("m_Name", "?")) if gd else "?"
            f = ref_of(d.props.get("m_Father"))
            if f and f[0] != 0:
                name += self.sibling_suffix(f[0], ("t", t))
            res = f"{self.transform_path(f[0])}/{name}" if f and f[0] != 0 else name
        self._tpath[t] = res
        return res

    def resolve(self, fid: int) -> tuple[str | None, str]:
        """fileID → (階層パス, 型名)。型名は GameObject・PrefabInstance では '' 以外の決まった値。"""
        if fid in self._resolved:
            return self._resolved[fid]
        self._resolved[fid] = (None, "")  # 循環よけ
        d = self.doc(fid)
        if d is None:
            res = self._nested(fid)
        elif d.type_name == "PrefabInstance":
            res = (self.instance_path(fid), "PrefabInstance")
        elif d.stripped:
            t = self.type_label(fid) if d.type_name != "GameObject" else "GameObject"
            res = (self.stripped_path(d), t)
        elif d.type_name == "GameObject":
            t = self.transform_of_go(fid)
            res = (self.transform_path(t) if t is not None else str(d.props.get("m_Name", "?")), "GameObject")
        elif d.type_name in ("Transform", "RectTransform"):
            res = (self.transform_path(fid), d.type_name)
        elif self.anim is not None and fid in self.anim.names:
            res = (self.anim.names[fid], self.type_label(fid))
        else:
            go = self.go_of(fid)
            gd = self.doc(go) if go is not None else None
            if gd is None:
                res = (None, self.type_label(fid)) if go else (os.path.splitext(os.path.basename(self.path))[0], self.type_label(fid))
            elif gd.stripped:
                res = (self.stripped_path(gd), self.type_label(fid))
            else:
                res = (self.resolve(go)[0], self.type_label(fid))
        self._resolved[fid] = res
        return res

    def _nested(self, fid: int) -> tuple[str | None, str]:
        """このファイルに書かれていない、入れ子のプレハブの中の物。fileID = (インスタンス ^ 元) & MASK63 で探す。"""
        for d in self.docs.values():
            if d.type_name != "PrefabInstance":
                continue
            inner_id = (fid ^ d.file_id) & MASK63
            si = self.pi_source(d.file_id)
            if si is None:
                continue
            rel, t = self.inner(si, inner_id)
            if rel is not None:
                base = self.instance_path(d.file_id)
                return (f"{base}/{rel}" if rel else base), t
        return None, ""

    # --- ルールの条件（同じ GameObject のコンポーネント・入っているプレハブ）
    def locate(self, fid: int, guid: str | None = None) -> "tuple[Index, int, list[str]] | None":
        """その物が本当に書かれているファイルまでたどる → (Index, fileID, 通った元のプレハブのパス)。引けなければ None。
        guid があれば、そのプレハブの中の fileID として引く（PrefabInstance の上書き先）。"""
        idx: Index | None = self.source_index(guid) if guid else self
        start = None if guid else self  # 出発点のファイル（差分を取っているファイル）は「通ったプレハブ」に入れない
        paths: list[str] = []
        for _ in range(8):  # 入れ子・バリアントの深さの上限（循環よけ）
            if idx is None:
                return None
            # depth では見ない（同じプレハブが差分を取るファイルとしても読まれていると depth 0 のまま使い回されるため）
            if idx is not start and idx.path not in paths:
                paths.append(idx.path)
            d = idx.doc(fid)
            if d is not None and not d.stripped:
                return idx, fid, paths
            if d is not None:  # stripped → 元のプレハブの中の物
                src = ref_of(d.props.get("m_CorrespondingSourceObject"))
                if not src or not src[1]:
                    return None
                idx, fid = idx.source_index(src[1]), src[0]
                continue
            # このファイルに書かれていない、入れ子のプレハブの中の物（_nested と同じ引き方）
            for pi in idx.docs.values():
                if pi.type_name != "PrefabInstance":
                    continue
                inner_id = (fid ^ pi.file_id) & MASK63
                si = idx.pi_source(pi.file_id)
                if si is not None and si.resolve(inner_id)[0] is not None:
                    idx, fid = si, inner_id
                    break
            else:
                return None
        return None

    def _comp_id(self, fid: int) -> tuple[str, str]:
        """コンポーネント → (型名, スクリプトの guid)。スクリプトでなければ guid は ""。"""
        d = self.doc(fid)
        s = ref_of(d.props.get("m_Script")) if d is not None and d.type_name == "MonoBehaviour" else None
        return self.type_label(fid), (s[1] or "") if s else ""

    def components_on(self, fid: int) -> list[tuple[str, str]]:
        """fid（GameObject かコンポーネント）と同じ GameObject に付いているコンポーネントの (型名, スクリプトの guid)。
        GameObject がプレハブの中の物（stripped）なら、このファイルで足した分と、元のプレハブの分を合わせる。"""
        go = self.go_of(fid)
        if go is None:
            return []
        if go in self._comps:
            return self._comps[go]
        self._comps[go] = res = []  # 循環よけ
        gd = self.doc(go)
        if gd is not None and not gd.stripped:
            for c in gd.props.get("m_Component") or []:
                r = ref_of(c.get("component")) if isinstance(c, dict) else None
                if not r:
                    continue
                if self.doc(r[0]) is not None:
                    res.append(self._comp_id(r[0]))
                else:
                    loc = self.locate(r[0])
                    if loc:
                        res.append(loc[0]._comp_id(loc[1]))
            return res
        if self._by_go is None:  # このファイルに書いてあるコンポーネントを、付け先ごとに分けておく
            self._by_go = {}
            for d in self.docs.values():
                if d.stripped or d.type_name in ("GameObject", "PrefabInstance"):
                    continue
                g = ref_of(d.props.get("m_GameObject"))
                if g and g[0]:
                    self._by_go.setdefault(g[0], []).append(d.file_id)
        res.extend(self._comp_id(f) for f in self._by_go.get(go, []))
        loc = self.locate(go)
        if loc and (loc[0] is not self or loc[1] != go):
            res.extend(loc[0].components_on(loc[1]))
        return res

    def describe(self, fid: int) -> str:
        p, t = self.resolve(fid)
        if p is None:
            return f"?(fileID {fid})"
        if t in ("", "PrefabInstance"):
            return p
        return f"{p} ({t})"

    def describe_target(self, target) -> tuple[str, str]:
        """PrefabInstance の上書き先 {fileID, guid} → (ルートより下の相対パス, 型名)。"""
        t = ref_of(target)
        if not t:
            return "?", ""
        si = self.source_index(t[1])
        if si is None:
            return f"?(fileID {t[0]})", ""
        rel, typ = self.inner(si, t[0])
        return (rel if rel is not None else f"?(fileID {t[0]})"), typ

    # --- 参照の表示
    def describe_ref(self, r: tuple[int, str | None]) -> str:
        fid, guid = r
        if fid == 0:
            return NONE_REF
        if not guid:
            return self.describe(fid)
        p = self.ctx.guids.path(guid)
        if p is None:
            if guid.startswith("0000000000000000"):
                return f"Unity 内蔵 #{fid}"
            return f"（見つからないアセット guid:{guid[:8]}…）"
        name = self.ctx.guids.sub_name(guid, fid)
        s = short_asset(p)
        if name and name != os.path.splitext(os.path.basename(p))[0]:
            s += f" : {name}"
        return s


def join_where(base: str, rel: str, typ: str) -> str:
    p = f"{base}/{rel}" if rel else base
    if typ and typ not in ("GameObject", "PrefabInstance"):
        p += f" ({typ})"
    elif typ == "GameObject":
        p += " (GameObject)"
    return p


class Context:
    def __init__(self, git: Git, revs: list, untracked: bool = False):
        self.git = git
        self.guids = GuidMap(git, revs, untracked)
        self._cache: dict[tuple, Index | None] = {}

    def load(self, rev, path: str, depth: int = 0) -> Index | None:
        key = (rev, path)
        if key not in self._cache:
            self._cache[key] = None  # 循環よけ
            text = self.git.read(rev, path)
            self._cache[key] = Index(self, rev, path, text, depth) if text is not None else None
        return self._cache[key]

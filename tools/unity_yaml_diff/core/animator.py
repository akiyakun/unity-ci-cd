"""Animator Controller（.controller）の名前と、比べる・行にする形。

.controller には GameObject の階層が無いので、物の名前を Animator ウィンドウでの呼び方で付ける。
  ステートマシン: レイヤー名（サブステートマシンは「Base Layer/Sub」）
  ステート: 「Base Layer/idle」
  遷移: 「Base Layer/idle → walk」（Any State・Entry・Exit も同じ形。同じ組が 2 本以上なら「walk#1」「walk#2」）
  BlendTree: ステートの下（「Base Layer/move/Blend Tree」）
  StateMachineBehaviour: 付け先の名前（型はスクリプトの名前）
  ファイルの中の AnimationClip: クリップの名前

比べる・行にするときは、物の項目を次のように直す（view）。
  遷移は、遷移先（名前に入っている）を除き、「順番」（遷移元の一覧の何番目か。Unity はこの順に調べる）と
  「条件」（「alert If」「speed Greater 0.5」）を足す。
  ほかの物の一覧に入っている遷移・ステート・Behaviour の参照は、その物の行で表すので除く。
  コントローラーのパラメーター・レイヤーは、名前ごとにする（「パラメーター[alert] = Trigger」）。
"""
from __future__ import annotations

from .yaml_reader import ref_of, to_int

TRANSITIONS = ("AnimatorStateTransition", "AnimatorTransition")
DEST_KEYS = ("m_DstState", "m_DstStateMachine", "m_IsExit")  # 遷移先を決める項目（名前に入れるので、項目としては出さない）
PARAM_TYPES = {1: "Float", 3: "Int", 4: "Bool", 9: "Trigger"}
CONDITION_MODES = {1: "If", 2: "IfNot", 3: "Greater", 4: "Less", 6: "Equals", 7: "NotEqual"}
ANY_STATE = "Any State"
ENTRY = "Entry"
EXIT = "Exit"


def is_animator(docs: dict) -> bool:
    """Animator Controller のファイルか（シーン・プレハブには AnimatorController は入らない）。"""
    return any(d.type_name == "AnimatorController" for d in docs.values())


def _refs(v) -> list[int]:
    res = []
    for x in v or []:
        r = ref_of(x)
        if r and r[0] and not r[1]:
            res.append(r[0])
    return res


def _ref(v) -> int:
    r = ref_of(v)
    return r[0] if r and not r[1] else 0


def _num(v) -> str:
    s = str(v)
    return s[1:] if s in ("-0", "-0.0") else s


class AnimatorNames:
    """fileID → 名前。物の項目の直し方（view）も持つ。"""

    def __init__(self, docs: dict):
        self.docs = docs
        self.names: dict[int, str] = {}
        self.order: dict[int, int] = {}  # 遷移 → 遷移元の一覧の何番目か（1 から）
        self._machine_of: dict[int, str] = {}  # ステート → 入っているステートマシンの名前
        self._context: dict[int, str] = {}  # 遷移 → 遷移先の名前を短くする基準のステートマシン
        self._build()

    def _doc(self, fid: int):
        return self.docs.get(fid)

    def _set(self, fid: int, name: str) -> bool:
        if fid in self.names or self._doc(fid) is None:
            return False
        self.names[fid] = name
        return True

    def _build(self) -> None:
        for c in self.docs.values():
            if c.type_name != "AnimatorController":
                continue
            self._set(c.file_id, str(c.props.get("m_Name") or "") or "(コントローラー)")
            for layer in c.props.get("m_AnimatorLayers") or []:
                if isinstance(layer, dict):
                    sm = _ref(layer.get("m_StateMachine"))
                    if sm:
                        self._machine(sm, str(layer.get("m_Name") or "?"))
        # どこからも引かれていないステートマシン（壊れたファイルなど）
        for d in self.docs.values():
            if d.type_name == "AnimatorStateMachine" and d.file_id not in self.names:
                self._machine(d.file_id, str(d.props.get("m_Name") or "?"))
        self._transitions()
        self._motions()
        self._behaviours()
        self._rest()

    def _machine(self, fid: int, path: str) -> None:
        if not self._set(fid, path):
            return
        p = self._doc(fid).props
        names: dict[str, list[int]] = {}
        for x in p.get("m_ChildStates") or []:
            s = _ref(x.get("m_State")) if isinstance(x, dict) else 0
            if s and self._doc(s) is not None:
                names.setdefault(str(self._doc(s).props.get("m_Name") or "?"), []).append(s)
        for name, fids in names.items():
            for i, s in enumerate(fids, 1):
                if self._set(s, f"{path}/{name}" + (f"#{i}" if len(fids) > 1 else "")):
                    self._machine_of[s] = path
        subs: dict[str, list[int]] = {}
        for x in p.get("m_ChildStateMachines") or []:
            s = _ref(x.get("m_StateMachine")) if isinstance(x, dict) else 0
            if s and self._doc(s) is not None:
                subs.setdefault(str(self._doc(s).props.get("m_Name") or "?"), []).append(s)
        for name, fids in subs.items():
            for i, s in enumerate(fids, 1):
                self._machine(s, f"{path}/{name}" + (f"#{i}" if len(fids) > 1 else ""))

    def _transitions(self) -> None:
        lists: list[tuple[str, str, list[int]]] = []  # (遷移元の名前, 基準のステートマシン, 遷移)
        for d in self._named_docs():
            if d.type_name == "AnimatorState" and d.file_id in self.names:
                lists.append((self.names[d.file_id], self._machine_of.get(d.file_id, ""), _refs(d.props.get("m_Transitions"))))
            elif d.type_name == "AnimatorStateMachine" and d.file_id in self.names:
                path = self.names[d.file_id]
                lists.append((f"{path}/{ANY_STATE}", path, _refs(d.props.get("m_AnyStateTransitions"))))
                lists.append((f"{path}/{ENTRY}", path, _refs(d.props.get("m_EntryTransitions"))))
                for x in d.props.get("m_StateMachineTransitions") or []:
                    if isinstance(x, dict):
                        src = _ref(x.get("first"))
                        lists.append((self.names.get(src, "?"), path, _refs(x.get("second"))))
        named: dict[str, list[int]] = {}
        for src, context, fids in sorted(lists, key=lambda x: x[0]):
            for i, t in enumerate(fids, 1):
                d = self._doc(t)
                if d is None or d.type_name not in TRANSITIONS or t in self.order:
                    continue
                self.order[t] = i
                self._context[t] = context
                named.setdefault(f"{src} → {self._dest(t)}", []).append(t)
        # どこからも引かれていない遷移（Unity が消し忘れたもの）。番号はファイルの中の並びでなく fileID の順（並びが変わっても同じ名前にする）
        for d in sorted(self.docs.values(), key=lambda d: d.file_id):
            if d.type_name in TRANSITIONS and d.file_id not in self.order:
                named.setdefault(f"? → {self._dest(d.file_id)}", []).append(d.file_id)
        for name, fids in named.items():
            for i, t in enumerate(fids, 1):
                self._set(t, name + (f"#{i}" if len(fids) > 1 else ""))

    def _dest(self, t: int) -> str:
        p = self._doc(t).props
        if str(p.get("m_IsExit")) == "1":
            return EXIT
        dst = _ref(p.get("m_DstState")) or _ref(p.get("m_DstStateMachine"))
        if not dst:
            return "?"
        name = self.names.get(dst, "?")
        context = self._context.get(t, "")
        if context and name.startswith(context + "/"):
            return name[len(context) + 1 :]
        return name

    def _motions(self) -> None:
        def trees(owner: str, fids: list[int]) -> None:
            """owner の下の BlendTree（同じ名前が 2 つ以上なら #1 #2）と、その中の BlendTree。"""
            same: dict[str, list[int]] = {}
            seen: set[int] = set()
            for f in fids:
                d = self._doc(f)
                if d is not None and d.type_name == "BlendTree" and f not in self.names and f not in seen:
                    seen.add(f)
                    same.setdefault(str(d.props.get("m_Name") or "Blend Tree"), []).append(f)
            for base, group in same.items():
                for i, f in enumerate(group, 1):
                    name = f"{owner}/{base}" + (f"#{i}" if len(group) > 1 else "")
                    if self._set(f, name):
                        trees(name, [_ref(c.get("m_Motion")) for c in self._doc(f).props.get("m_Childs") or [] if isinstance(c, dict)])

        # 2 つのステートが同じ BlendTree を使うときは、名前の順で先のステートの下にする（ファイルの中の並びで変わらないように）
        for d in self._named_docs():
            if d.type_name == "AnimatorState":
                trees(self.names[d.file_id], [_ref(d.props.get("m_Motion"))])

    def _named_docs(self) -> list:
        """名前の付いた物を、名前の順に（同じ名前なら fileID の順）。"""
        return sorted((d for d in self.docs.values() if d.file_id in self.names), key=lambda d: (self.names[d.file_id], d.file_id))

    def _behaviours(self) -> None:
        for d in self._named_docs():
            if d.type_name not in ("AnimatorState", "AnimatorStateMachine") or d.file_id not in self.names:
                continue
            # 型名（スクリプトの名前）は Index が名前の後ろに付けるので、同じ所に同じスクリプトが 2 つ以上あるときだけ番号を付ける
            same: dict[str, list[int]] = {}
            for f in _refs(d.props.get("m_StateMachineBehaviours")):
                if self._doc(f) is not None:
                    script = ref_of(self._doc(f).props.get("m_Script"))
                    same.setdefault((script[1] or "") if script else "", []).append(f)
            for fids in same.values():
                for i, f in enumerate(fids, 1):
                    self._set(f, self.names[d.file_id] + (f"#{i}" if len(fids) > 1 else ""))

    def _rest(self) -> None:
        """AnimationClip など、ここまでで名前の付かなかった物は、自分の名前（同じ型・同じ名前が 2 つ以上なら番号）。
        番号はファイルの中の並びでなく fileID の順（並びが変わっても同じ名前にする）。"""
        named: dict[tuple, list[int]] = {}
        for d in sorted(self.docs.values(), key=lambda d: d.file_id):
            if d.file_id in self.names or d.type_name in ("GameObject", "PrefabInstance") or d.stripped:
                continue
            named.setdefault((d.type_name, str(d.props.get("m_Name") or "") or f"({d.type_name})"), []).append(d.file_id)
        for (_, name), fids in named.items():
            for i, f in enumerate(fids, 1):
                self._set(f, name + (f"#{i}" if len(fids) > 1 else ""))

    # --- 比べる・行にする形

    def view(self, d) -> dict:
        """物の項目を、比べる・行にする形に直したもの（元の props は変えない）。"""
        p = d.props
        t = d.type_name
        if t in TRANSITIONS:
            out: dict = {}
            if d.file_id in self.order:
                out["順番"] = str(self.order[d.file_id])
            out["条件"] = [condition(c) for c in p.get("m_Conditions") or [] if isinstance(c, dict)]
            if str(p.get("m_Name") or ""):  # 遷移の名前は行の名前に入っていないので項目にする（m_Name は行にしない決まりのため）
                out["名前"] = str(p.get("m_Name"))
            for k, v in p.items():
                if k not in ("m_Conditions", "m_Name") and k not in DEST_KEYS:
                    out[k] = v
            return out
        if t == "AnimatorState":
            return {k: v for k, v in p.items() if k not in ("m_Transitions", "m_StateMachineBehaviours")}
        if t == "AnimatorStateMachine":
            out = {}
            for k, v in p.items():
                if k in ("m_AnyStateTransitions", "m_EntryTransitions", "m_StateMachineTransitions", "m_StateMachineBehaviours"):
                    continue
                if k in ("m_ChildStates", "m_ChildStateMachines"):
                    # 中の物の名前ごとの位置（並び順は意味が無いので名前で合わせる）
                    key = "m_State" if k == "m_ChildStates" else "m_StateMachine"
                    prefix = self.names.get(d.file_id, "") + "/"
                    child: dict = {}
                    for x in v or []:
                        if isinstance(x, dict):
                            name = self.names.get(_ref(x.get(key)), "?")
                            name = name[len(prefix):] if name.startswith(prefix) else name  # ステートの名前に / が入ることがある
                            child[name] = {kk: vv for kk, vv in x.items() if kk not in (key, "serializedVersion")}
                    out[k] = child
                    continue
                out[k] = v
            return out
        if t == "AnimatorController":
            out = {}
            for k, v in p.items():
                if k == "m_AnimatorParameters":
                    items = [x for x in v or [] if isinstance(x, dict)]
                    for name, x in zip(_unique([str(x.get("m_Name")) for x in items]), items):
                        out[f"パラメーター[{name}]"] = parameter(x)
                elif k == "m_AnimatorLayers":
                    # レイヤーは並び順に意味がある（下のレイヤーが上書きする・スクリプトは番号で指す）ので「順番」も出す
                    items = [x for x in v or [] if isinstance(x, dict)]
                    for i, (name, x) in enumerate(zip(_unique([str(x.get("m_Name")) for x in items]), items), 1):
                        out[f"レイヤー[{name}]"] = {"順番": str(i), **{kk: vv for kk, vv in x.items() if kk not in ("m_Name", "m_Controller")}}
                else:
                    out[k] = v
            return out
        return p

    def dest(self, fid: int) -> str:
        """遷移の遷移先の名前（一覧で、遷移先を変えたことを出すため）。"""
        return self._dest(fid)

    def summary(self) -> str:
        """新しいファイルの中身の数。"""
        count = lambda *types: sum(1 for d in self.docs.values() if d.type_name in types)
        params = sum(len(d.props.get("m_AnimatorParameters") or []) for d in self.docs.values() if d.type_name == "AnimatorController")
        return f"（ステート {count('AnimatorState')} 個 / 遷移 {count(*TRANSITIONS)} 個 / パラメーター {params} 個）"

    def added_detail(self, d) -> str:
        """一覧で遷移を足したときに添える中身（条件と Exit Time）。ほかの物は ""。"""
        if d.type_name in TRANSITIONS:
            conds = [condition(c) for c in d.props.get("m_Conditions") or [] if isinstance(c, dict)]
            parts = [f"条件: {', '.join(conds)}" if conds else "条件なし"]
            if str(d.props.get("m_HasExitTime")) == "1":
                parts.append(f"Exit Time {_num(d.props.get('m_ExitTime'))}")
            return f"（{' / '.join(parts)}）"
        return ""


def _unique(names: list[str]) -> list[str]:
    """同じ名前が 2 つ以上あれば #1 #2 を付ける（ふつうは Unity が重ならないようにしている）。"""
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
    return res


def condition(c: dict) -> str:
    mode = to_int(c.get("m_ConditionMode"), 0)
    name = CONDITION_MODES.get(mode, f"Mode{mode}")
    s = f"{c.get('m_ConditionEvent')} {name}"
    if mode not in (1, 2):  # If・IfNot はしきい値を使わない
        s += f" {_num(c.get('m_EventTreshold'))}"
    return s


def parameter(x: dict) -> str:
    t = to_int(x.get("m_Type"), 0)
    name = PARAM_TYPES.get(t, f"Type{t}")
    if t == 1:
        return f"{name} {_num(x.get('m_DefaultFloat'))}"
    if t == 3:
        return f"{name} {x.get('m_DefaultInt')}"
    if t == 4:
        return f"{name} {'true' if str(x.get('m_DefaultBool')) == '1' else 'false'}"
    return name

"""guid → アセットのパス（.meta）、パッケージのキャッシュ。"""
from __future__ import annotations

import os
import re

from .cache_files import cache_files, read_json, remove_quietly, touch, write_json
from .git_repo import Git


GUID_CACHE_DIR = "unity_yaml_diff_guids"  # <git-dir> の下。鍵ごとに 1 ファイル
GUID_CACHE_KEEP = 6  # 残すファイルの数（更新時刻の新しい順）
GUID_CACHE_VERSION = "2"  # 引き方や残す形を変えたら上げる（古い結果を使わないように、鍵に入れる）
PKG_CACHE = "unity_yaml_diff_packages.json"
# Unity が開いたとき・パッケージが変わったときに書く同じ表（unity-ci-cd の Editor/UnityYamlDiffPackageTable.cs）。
# 形を変えたら、C# の Format と一緒に UNITY_TABLE_FORMAT を上げる
PKG_CACHE_UNITY = "unity_yaml_diff_packages_unity.json"
UNITY_TABLE_FORMAT = 1
# 利用者の git の設定（grep.lineNumber など）で出力の形が変わらないように、毎回決めて渡す
GREP_CONFIG = ("-c", "core.quotePath=false", "-c", "grep.lineNumber=false", "-c", "grep.column=false",
               "-c", "grep.patternType=basic", "-c", "grep.fullName=false", "-c", "grep.fallbackToNoIndex=false")
HEX40 = re.compile(r"^[0-9a-f]{40}$")
BUILTIN_GUID_PREFIX = "0000000000000000"  # Unity に入っているもの（.meta が無い）
META_GUID_RE = re.compile(r"^guid: ([0-9a-f]{32})", re.M)


class GuidMap:
    """.meta の guid → アセットのパス。比べる 2 つの版の .meta を git grep で引く（新しい版を優先）。
    見つからなければ Library/PackageCache（git 管理外のパッケージ）も見る。"""

    def __init__(self, git: Git, revs: list, untracked: bool = False):
        """untracked: 作業ツリーを読むときに、見つからない guid を、まだ git add していない .meta からも探す。"""
        self.git = git
        self.revs = revs
        self._untracked_ok = untracked and None in revs
        self._untracked: dict[str, tuple] | None = None
        self._wt_found: dict[str, tuple | None] = {}
        self._maps: list[dict[str, tuple]] | None = None
        self._pkg: dict[str, tuple] | None = None
        self._names: dict[tuple, dict[int, str]] = {}

    # --- .git の中に結果を残して使い回す（.meta の git grep は毎回 0.7 秒ほどかかるため）
    def git_dir(self) -> str | None:
        return self.git.git_dir()

    def _cache_key(self, rev) -> str | None:
        """作業ツリー・ステージは index ファイルの更新時刻とサイズ、コミットはハッシュ。"""
        if rev is None or rev == ":":
            d = self.git_dir()
            try:
                st = os.stat(os.path.join(d, "index")) if d else None
            except OSError:
                return None
            return f"v{GUID_CACHE_VERSION}:{'wt' if rev is None else 'idx'}:{st.st_mtime_ns}:{st.st_size}" if st else None
        h = rev if HEX40.match(rev) else self.git.commit_hash(rev)  # cat-file の 1 本を使い回す（git rev-parse を起動しない）
        return f"v{GUID_CACHE_VERSION}:rev:{h}" if h and HEX40.match(h) else None

    def _cache_dir(self) -> str | None:
        d = self.git_dir()
        return os.path.join(d, GUID_CACHE_DIR) if d else None

    def _grep_cached(self, rev) -> dict[str, tuple]:
        """結果を鍵ごとに 1 ファイル（<git-dir>/unity_yaml_diff_guids/<鍵>.json）に残す。新しい順に GUID_CACHE_KEEP 件。"""
        key = self._cache_key(rev)
        cdir = self._cache_dir() if key else None
        if not key or not cdir:
            return self._grep(rev)
        path = os.path.join(cdir, re.sub(r"[^0-9A-Za-z_.-]", "_", key) + ".json")
        data = read_json(path)  # 無い・壊れている → 作り直す
        if isinstance(data, dict) and data.get("key") == key and isinstance(data.get("map"), dict):
            touch(path)
            return {g: (p, rev) for g, p in data["map"].items() if isinstance(p, str)}
        m, ok = self._grep_ok(rev)
        if ok and write_json(path, {"key": key, "map": {g: v[0] for g, v in m.items()}}):
            files = sorted(cache_files(cdir), reverse=True)
            for _, _, old in files[GUID_CACHE_KEEP:]:
                remove_quietly(old)
        return m

    def _grep(self, rev) -> dict[str, tuple]:
        return self._grep_ok(rev)[0]

    def _grep_ok(self, rev) -> tuple[dict[str, tuple], bool]:
        """(guid → (パス, 版), うまく引けたか)。うまく引けなかった結果はキャッシュに残さない。"""
        args = [*GREP_CONFIG, "grep", "-z", "-I", "--no-color", "-e", "^guid: "]
        if rev == ":":
            args.append("--cached")
        elif rev is not None:
            args.append(rev)
        args += ["--", "*.meta"]
        code, out = self.git.run_code(*args)
        m: dict[str, tuple] = {}
        prefix = f"{rev}:" if rev not in (None, ":") else ""
        # -z なので「パス\0guid: xxx」。パスに引用符や \ の書き換えが付かない
        for line in out.decode("utf-8", "replace").split("\n"):
            meta, sep, rest = line.partition("\0")
            if not sep or not rest.startswith("guid: "):
                continue
            if prefix and meta.startswith(prefix):
                meta = meta[len(prefix) :]
            if meta.endswith(".meta"):
                m.setdefault(rest[6:].strip(), (meta[: -len(".meta")], rev))
        return m, code in (0, 1)  # 1 は「見つからない」

    def _pkg_map(self) -> dict[str, tuple]:
        if self._pkg is None:
            self._pkg = self._pkg_cached()
        return self._pkg

    def _pkg_cached(self) -> dict[str, tuple]:
        """PackageCache を全部見るのは遅いので、結果を .git の中に保存して使い回す（パッケージの版が変わったら作り直す）。
        Unity が書いた表が今の PackageCache のものなら、それを使う（.meta を 1 つも読まない）。"""
        tops = [top for top in os.listdir(self.git.root) if os.path.isdir(os.path.join(self.git.root, top, "Library", "PackageCache"))]
        if not tops:
            return {}
        caches = [os.path.join(self.git.root, top, "Library", "PackageCache") for top in tops]
        names = [os.listdir(c) for c in caches]
        gitdir = self.git_dir()  # git を何度も起動しない
        if gitdir:
            unity_key = sorted(f"{top}/Library/PackageCache|{d}" for top, ns in zip(tops, names) for d in ns)
            m = unity_table(os.path.join(gitdir, PKG_CACHE_UNITY), unity_key)
            if m is not None:
                return m
        key = sorted(f"{c}|{d}" for c, ns in zip(caches, names) for d in ns)
        cache_file = os.path.join(gitdir, PKG_CACHE) if gitdir else None
        key = [f"v{GUID_CACHE_VERSION}"] + key
        data = read_json(cache_file) if cache_file else None
        if isinstance(data, dict) and data.get("key") == key and isinstance(data.get("map"), dict):
            return {g: (p, None) for g, p in data["map"].items() if isinstance(p, str)}
        m = self._pkg_scan()
        if cache_file:
            write_json(cache_file, {"key": key, "map": {g: v[0] for g, v in m.items()}})
        return m

    def _pkg_scan(self) -> dict[str, tuple]:
        m: dict[str, tuple] = {}
        for top in os.listdir(self.git.root):
            cache = os.path.join(self.git.root, top, "Library", "PackageCache")
            if not os.path.isdir(cache):
                continue
            for d, _, files in os.walk(cache):
                for fn in files:
                    if not fn.endswith(".meta"):
                        continue
                    full = os.path.join(d, fn)
                    guid = meta_guid(full)
                    if guid:
                        rel = os.path.relpath(full, self.git.root).replace(os.sep, "/")
                        m.setdefault(guid, (rel[: -len(".meta")], None))
        return m

    def lookup(self, guid: str, prefer=False) -> tuple | None:
        """(パス, 見つかった版)。prefer に版を渡すと、その版の .meta を先に見る（無ければ新しい版から）。"""
        if self._maps is None:
            self._maps = [self._grep_cached(r) for r in self.revs]
        if prefer is not False and prefer is not None and prefer in self.revs:
            r = self._maps[self.revs.index(prefer)].get(guid)
            if r is not None:
                return r
        if self._untracked_ok:
            r = self._lookup_worktree(guid)
            if r is not None:
                return r
        for m in self._maps:
            if guid in m:
                return m[guid]
        return self._pkg_map().get(guid)

    def _lookup_worktree(self, guid: str) -> tuple | None:
        """作業ツリーを読むとき。作業ツリーの表（その .meta が今もあるものだけ）→ パッケージ → まだ git add していない .meta の順。
        Unity の中で移動しただけ（git add 前）のアセットは、作業ツリーの表や古い版の表に元の場所が残っているので、今ある場所を先に探す。"""
        if guid in self._wt_found:
            return self._wt_found[guid]
        r = self._maps[self.revs.index(None)].get(guid)  # type: ignore[index]
        if r is not None and not os.path.isfile(os.path.join(self.git.root, r[0] + ".meta")):
            r = None
        if r is None:
            r = self._pkg_map().get(guid)
        if r is None and not guid.startswith(BUILTIN_GUID_PREFIX):
            r = self._untracked_map().get(guid)
        self._wt_found[guid] = r
        return r

    def _untracked_map(self) -> dict[str, tuple]:
        """まだ git add していない .meta（新しいスクリプト、Unity の中で移動しただけのアセットなど）。
        見つからない guid があったときに 1 回だけ探す（いつも探すと git を 1 回多く呼ぶため）。キャッシュには残さない。"""
        if self._untracked is None:
            self._untracked = {}
            code, out = self.git.run_code("ls-files", "-o", "--exclude-standard", "-z", "--", "*.meta")
            for meta in out.decode("utf-8", "replace").split("\0") if code == 0 else []:
                if meta.endswith(".meta"):
                    guid = meta_guid(os.path.join(self.git.root, meta))
                    if guid:
                        self._untracked.setdefault(guid, (meta[: -len(".meta")], None))
        return self._untracked

    def path(self, guid: str, prefer=False) -> str | None:
        r = self.lookup(guid, prefer)
        return r[0] if r else None

    def sub_name(self, guid: str, fid: int) -> str | None:
        """fbx のメッシュ・テクスチャのスプライトなど、アセットの中の物の名前（.meta から）。"""
        r = self.lookup(guid)
        if not r:
            return None
        if r not in self._names:
            text = self.git.read(r[1], r[0] + ".meta") or ""
            self._names[r] = parse_meta_names(text)
        return self._names[r].get(fid)


def unity_table(path: str, key: list) -> dict[str, tuple] | None:
    """Unity が書いた表。無い・壊れている・別の PackageCache のもの（鍵が違う）なら None。
    鍵は PackageCache の中の名前の一覧（「<プロジェクト>/Library/PackageCache|<名前>」）。並びは問わない。"""
    data = read_json(path)
    if not isinstance(data, dict) or data.get("format") != UNITY_TABLE_FORMAT:
        return None
    k, m = data.get("key"), data.get("map")
    if not isinstance(k, list) or not all(isinstance(x, str) for x in k) or sorted(k) != key or not isinstance(m, dict):
        return None
    return {g: (p, None) for g, p in m.items() if isinstance(p, str)}


def meta_guid(full_path: str) -> str | None:
    """.meta の先頭から guid を読む（guid は 2 行目にあるので、先頭だけ読めば足りる）。"""
    try:
        with open(full_path, "rb") as f:
            head = f.read(256).decode("utf-8", "replace")
    except OSError:
        return None
    mm = META_GUID_RE.search(head)
    return mm.group(1) if mm else None


def parse_meta_names(text: str) -> dict[int, str]:
    names: dict[int, str] = {}
    # internalIDToNameTable（新しい形式）
    for m in re.finditer(r"- first:\s*\n\s*-?\d+: (-?\d+)\s*\n\s*second: (.*)", text):
        names[int(m.group(1))] = m.group(2).strip()
    # fileIDToRecycleName（古い形式）
    m = re.search(r"^(\s*)fileIDToRecycleName:\s*\n((?:\1\s+-?\d+: .*\n)+)", text, re.M)
    if m:
        for mm in re.finditer(r"(-?\d+): (.*)", m.group(2)):
            names[int(mm.group(1))] = mm.group(2).strip()
    # スプライト（spriteSheet の name と internalID の組）
    last_name = None
    in_sprites = False
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("sprites:"):
            in_sprites = True
            continue
        if not in_sprites:
            continue
        if s.startswith("name: "):
            last_name = s[6:].strip()
        elif s.startswith("internalID: ") and last_name is not None:
            try:
                names.setdefault(int(s[12:]), last_name)
            except ValueError:
                pass
            last_name = None
        elif s and not line.startswith(" "):
            in_sprites = False
    return names

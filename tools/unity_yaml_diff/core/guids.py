"""guid → アセットのパス（.meta）、パッケージのキャッシュ。"""
from __future__ import annotations

import json
import os
import re

from .git_repo import Git


GUID_CACHE_DIR = "unity_yaml_diff_guids"  # <git-dir> の下。鍵ごとに 1 ファイル
GUID_CACHE_OLD = "unity_yaml_diff_guids.json"  # 前の形（1 ファイル）
GUID_CACHE_KEEP = 6  # 残すファイルの数（更新時刻の新しい順）
HEX40 = re.compile(r"^[0-9a-f]{40}$")


class GuidMap:
    """.meta の guid → アセットのパス。比べる 2 つの版の .meta を git grep で引く（新しい版を優先）。
    見つからなければ Library/PackageCache（git 管理外のパッケージ）も見る。"""

    def __init__(self, git: Git, revs: list):
        self.git = git
        self.revs = revs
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
            return f"{'wt' if rev is None else 'idx'}:{st.st_mtime_ns}:{st.st_size}" if st else None
        if HEX40.match(rev):
            return f"rev:{rev}"
        h = self.git.commit_hash(rev)  # cat-file の 1 本を使い回す（git rev-parse を起動しない）
        return f"rev:{h}" if h and HEX40.match(h) else None

    def _cache_dir(self) -> str | None:
        d = self.git_dir()
        if not d:
            return None
        old = os.path.join(d, GUID_CACHE_OLD)  # 前の 1 ファイルの形は使わないので消す
        if os.path.exists(old):
            try:
                os.remove(old)
            except OSError:
                pass
        return os.path.join(d, GUID_CACHE_DIR)

    def _grep_cached(self, rev) -> dict[str, tuple]:
        """結果を鍵ごとに 1 ファイル（<git-dir>/unity_yaml_diff_guids/<鍵>.json）に残す。新しい順に GUID_CACHE_KEEP 件。"""
        key = self._cache_key(rev)
        cdir = self._cache_dir() if key else None
        if not key or not cdir:
            return self._grep(rev)
        path = os.path.join(cdir, re.sub(r"[^0-9A-Za-z_.-]", "_", key) + ".json")
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and data.get("key") == key and isinstance(data.get("map"), dict):
                try:
                    os.utime(path)  # 使ったものを新しい扱いにする
                except OSError:
                    pass
                return {g: (p, rev) for g, p in data["map"].items() if isinstance(p, str)}
        except (OSError, ValueError):
            pass  # 無い・壊れている → 作り直す
        m = self._grep(rev)
        tmp = None
        try:
            import tempfile  # 残すときだけ使う（読み込みに時間がかかるので、ここで読む）

            data = json.dumps({"key": key, "map": {g: v[0] for g, v in m.items()}}, ensure_ascii=False)
            os.makedirs(cdir, exist_ok=True)
            fd, tmp = tempfile.mkstemp(prefix=".tmp.", suffix=".json", dir=cdir)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(data)
            os.replace(tmp, path)  # 同時に動いても、読む側は古いか新しいかのどちらかを見る
            tmp = None
            files = sorted((os.path.join(cdir, n) for n in os.listdir(cdir) if n.endswith(".json") and not n.startswith(".tmp.")),
                           key=lambda x: os.path.getmtime(x), reverse=True)
            for old in files[GUID_CACHE_KEEP:]:
                os.remove(old)
        except OSError:
            pass
        finally:
            if tmp:
                try:
                    os.remove(tmp)
                except OSError:
                    pass
        return m

    def _grep(self, rev) -> dict[str, tuple]:
        args = ["grep", "-I", "--no-color", "-e", "^guid: "]
        if rev == ":":
            args.append("--cached")
        elif rev is not None:
            args.append(rev)
        args += ["--", "*.meta"]
        out = self.git.run(*args, check=False).decode("utf-8", "replace")
        m: dict[str, tuple] = {}
        prefix = f"{rev}:" if rev not in (None, ":") else ""
        for line in out.splitlines():
            if prefix and line.startswith(prefix):
                line = line[len(prefix) :]
            k = line.rfind(":guid: ")
            if k < 0:
                continue
            guid = line[k + 7 :].strip()
            meta = line[:k]
            m.setdefault(guid, (meta[: -len(".meta")], rev))
        return m

    def _pkg_map(self) -> dict[str, tuple]:
        if self._pkg is None:
            self._pkg = self._pkg_cached()
        return self._pkg

    def _pkg_cached(self) -> dict[str, tuple]:
        """PackageCache を全部見るのは遅いので、結果を .git の中に保存して使い回す（パッケージの版が変わったら作り直す）。"""
        caches = [os.path.join(self.git.root, top, "Library", "PackageCache") for top in os.listdir(self.git.root)]
        caches = [c for c in caches if os.path.isdir(c)]
        if not caches:
            return {}
        key = sorted(f"{c}|{d}" for c in caches for d in os.listdir(c))
        gitdir = self.git_dir()  # git を何度も起動しない
        cache_file = os.path.join(gitdir, "unity_yaml_diff_packages.json") if gitdir else None
        if cache_file and os.path.isfile(cache_file):
            try:
                with open(cache_file, encoding="utf-8") as f:
                    data = json.load(f)
                if data.get("key") == key:
                    return {g: (p, None) for g, p in data["map"].items()}
            except (OSError, ValueError, KeyError):
                pass
        m = self._pkg_scan()
        if cache_file:
            try:
                with open(cache_file, "w", encoding="utf-8") as f:
                    f.write(json.dumps({"key": key, "map": {g: v[0] for g, v in m.items()}}))
            except OSError:
                pass
        return m

    def _pkg_scan(self) -> dict[str, tuple]:
        if True:
            self._pkg = {}
            for top in os.listdir(self.git.root):
                cache = os.path.join(self.git.root, top, "Library", "PackageCache")
                if not os.path.isdir(cache):
                    continue
                for d, _, files in os.walk(cache):
                    for fn in files:
                        if not fn.endswith(".meta"):
                            continue
                        full = os.path.join(d, fn)
                        try:
                            with open(full, "rb") as f:
                                head = f.read(200).decode("utf-8", "replace")
                        except OSError:
                            continue
                        mm = re.search(r"^guid: ([0-9a-f]{32})", head, re.M)
                        if mm:
                            rel = os.path.relpath(full, self.git.root).replace(os.sep, "/")
                            self._pkg.setdefault(mm.group(1), (rel[: -len(".meta")], None))
        return self._pkg  # type: ignore[return-value]

    def lookup(self, guid: str) -> tuple | None:
        if self._maps is None:
            self._maps = [self._grep_cached(r) for r in self.revs]
        for m in self._maps:
            if guid in m:
                return m[guid]
        return self._pkg_map().get(guid)

    def path(self, guid: str) -> str | None:
        r = self.lookup(guid)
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

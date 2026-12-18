"""git から読む。"""
from __future__ import annotations

import os
import subprocess
import sys


# リポジトリのいちばん上 → .git の場所。git_root がついでに調べて覚える（git を起動する回数を減らす）
_git_dirs: dict[str, str] = {}


class Git:
    def __init__(self, root: str):
        self.root = root
        self._cat = None
        self._git_dir: str | None = None

    def run(self, *args: str, check: bool = True) -> bytes:
        p = subprocess.run(["git", *args], cwd=self.root, capture_output=True)
        if check and p.returncode != 0:
            raise RuntimeError(f"git {' '.join(args)} が失敗しました: {p.stderr.decode('utf-8', 'replace')}")
        return p.stdout

    def run_code(self, *args: str) -> tuple[int, bytes]:
        """(終了コード, 出力)。失敗しても例外にしない。"""
        p = subprocess.run(["git", *args], cwd=self.root, capture_output=True)
        return p.returncode, p.stdout

    def git_dir(self) -> str | None:
        """.git の場所（ワークツリーなら、そのワークツリーの分）。分からなければ None。"""
        if self._git_dir is None:
            d = _git_dirs.get(self.root)
            if d is None:
                try:
                    d = self.run("rev-parse", "--git-dir").decode().strip()
                except RuntimeError:
                    return None
                d = d if os.path.isabs(d) else os.path.join(self.root, d)
            self._git_dir = d
        return self._git_dir

    def commit_hash(self, rev: str) -> str | None:
        """版の名前（HEAD~1・ブランチ名など）→ コミットのハッシュ。コミットでなければ None。"""
        found = self._cat_object(f"{rev}^{{commit}}")
        return found[0] if found and found[1] == "commit" else None

    def _cat_file(self, spec: str) -> bytes | None:
        found = self._cat_object(spec)
        return found[2] if found and found[1] == "blob" else None

    def _cat_object(self, spec: str) -> tuple[str, str, bytes] | None:
        """git cat-file --batch を 1 本だけ立てて使い回す（git show を何百回も起動しない）。(ハッシュ, 種類, 中身)。無ければ None。"""
        if self._cat is None:
            self._cat = subprocess.Popen(["git", "cat-file", "--batch"], cwd=self.root,
                                         stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self._cat.stdin.write(spec.encode("utf-8") + b"\n")
        self._cat.stdin.flush()
        header = self._cat.stdout.readline().decode("utf-8", "replace").rstrip("\n")
        if header.endswith(" missing") or header.endswith(" ambiguous") or not header:
            return None
        parts = header.split(" ")
        size = int(parts[-1])
        data = self._cat.stdout.read(size)
        self._cat.stdout.read(1)  # 末尾の改行
        return parts[0], parts[1], data

    def read_bytes(self, rev: str | None, path: str) -> bytes | None:
        """rev=None は作業ツリー、rev=':' はステージ。無ければ None。"""
        if rev is None:
            full = os.path.join(self.root, path)
            if not os.path.isfile(full):
                return None
            with open(full, "rb") as f:
                return f.read()
        return self._cat_file(f":{path}" if rev == ":" else f"{rev}:{path}")

    def read(self, rev: str | None, path: str) -> str | None:
        b = self.read_bytes(rev, path)
        return b.decode("utf-8", "replace") if b is not None else None


def git_root() -> str:
    # .git の場所も同じ 1 回で聞いておく（Git.git_dir が使う）
    p = subprocess.run(["git", "rev-parse", "--show-toplevel", "--git-dir"], capture_output=True, text=True)
    if p.returncode != 0:
        sys.exit("git のリポジトリの中で実行してください。")
    top, _, git_dir = p.stdout.partition("\n")
    root = top.strip()
    git_dir = git_dir.strip()
    if git_dir:
        _git_dirs[root] = os.path.abspath(git_dir)  # 相対（.git）で返るのは、今いる場所がいちばん上のとき
    return root


def short_asset(path: str) -> str:
    """表示用に Assets/ より後ろだけにする。"""
    i = path.find("/PackageCache/")
    if i >= 0:
        rest = path[i + len("/PackageCache/") :]
        head, _, tail = rest.partition("/")
        return "Packages/" + head.split("@", 1)[0] + ("/" + tail if tail else "")
    i = path.find("/Assets/")
    if i >= 0:
        return path[i + 1 :]
    return path

"""元のプレハブを読んだ結果を .git の中に残して使い回す（シーンを開くたびに同じプレハブを YAML から読むと遅いため）。"""
from __future__ import annotations

import hashlib
import json
import os

from . import yaml_reader
from .yaml_reader import Doc, parse_unity_yaml

CACHE_DIR = "unity_yaml_diff_prefabs"  # <git-dir> の下。中身ごとに 1 ファイル
CACHE_LIMIT = 200 * 1024 * 1024  # 全体の上限（超えたら更新時刻の古いものから消す）
CACHE_VERSION = "1"  # 読み方・残す形を変えたら上げる（YAML を読むコードの中身も鍵に入れている）

_version: str | None = None


def _tool_version() -> str:
    """読み方が変わったら別の鍵になるように、YAML を読むコードの中身も鍵に入れる。"""
    global _version
    if _version is None:
        h = hashlib.sha1(CACHE_VERSION.encode())
        try:
            with open(yaml_reader.__file__, "rb") as f:
                h.update(f.read())
        except OSError:
            pass
        _version = h.hexdigest()[:12]
    return _version


def parse_cached(git_dir: str | None, text: str) -> dict[int, Doc]:
    if not git_dir:
        return parse_unity_yaml(text)
    cdir = os.path.join(git_dir, CACHE_DIR)
    key = hashlib.sha1((_tool_version() + "\0" + text).encode("utf-8", "surrogatepass")).hexdigest()
    path = os.path.join(cdir, key + ".json")
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict) and data.get("key") == key and isinstance(data.get("docs"), list):
            docs = {int(d[0]): Doc(int(d[0]), int(d[1]), str(d[2]), d[3], bool(d[4])) for d in data["docs"]}
            if not all(isinstance(d.props, dict) for d in docs.values()):
                raise ValueError("props")
            try:
                os.utime(path)  # 使ったものを新しい扱いにする
            except OSError:
                pass
            return docs
    except (OSError, ValueError, TypeError, IndexError, KeyError):
        pass  # 無い・壊れている → 読み直す
    warned = yaml_reader.warnings
    docs = parse_unity_yaml(text)
    if yaml_reader.warnings != warned:
        return docs  # 読めないかたまりがあったときは残さない（次も警告を出すため）
    tmp = None
    try:
        import tempfile  # 残すときだけ使う（読み込みに時間がかかるので、ここで読む）

        # json.dump は少しずつ書くので遅い。先に全部を文字列にしてから書く（中身は同じ）
        data = json.dumps({"key": key, "docs": [[d.file_id, d.class_id, d.type_name, d.props, d.stripped] for d in docs.values()]}, ensure_ascii=False)
        os.makedirs(cdir, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".tmp.", suffix=".json", dir=cdir)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(data)
        os.replace(tmp, path)  # 同時に動いても、読む側は古いか新しいかのどちらかを見る
        tmp = None
        _prune(cdir)
    except (OSError, ValueError, TypeError):
        pass
    finally:
        if tmp:
            try:
                os.remove(tmp)
            except OSError:
                pass
    return docs


def _prune(cdir: str) -> None:
    files = []
    for n in os.listdir(cdir):
        if n.endswith(".json") and not n.startswith(".tmp."):
            try:
                st = os.stat(os.path.join(cdir, n))
            except OSError:
                continue
            files.append((st.st_mtime, st.st_size, n))
    total = sum(s for _, s, _ in files)
    for _, size, n in sorted(files):
        if total <= CACHE_LIMIT:
            break
        try:
            os.remove(os.path.join(cdir, n))
        except OSError:
            pass
        total -= size

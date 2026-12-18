"""元のプレハブを読んだ結果を .git の中に残して使い回す（シーンを開くたびに同じプレハブを YAML から読むと遅いため）。"""
from __future__ import annotations

import hashlib
import os

from . import settings, yaml_reader
from .cache_files import cache_files, read_json, remove_quietly, touch, write_json
from .yaml_reader import Doc, parse_unity_yaml

CACHE_DIR = "unity_yaml_diff_prefabs"  # <git-dir> の下。中身ごとに 1 ファイル
CACHE_LIMIT = 200 * 1024 * 1024  # 全体の上限（超えたら更新時刻の古いものから消す）
CACHE_VERSION = "2"  # 読み方・残す形を変えたら上げる（YAML を読むコードの中身も鍵に入れている）

_version: str | None = None
_pruned = False


def _tool_version() -> str:
    """読み方が変わったら別の鍵になるように、YAML を読むコード（かたまりの見出しの決まりも）の中身も鍵に入れる。"""
    global _version
    if _version is None:
        h = hashlib.sha1(CACHE_VERSION.encode())
        for mod in (yaml_reader, settings):
            try:
                with open(mod.__file__, "rb") as f:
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
    data = read_json(path)  # 無い・壊れている → 読み直す
    if isinstance(data, dict) and data.get("key") == key and isinstance(data.get("docs"), list):
        try:
            docs = {int(d[0]): Doc(int(d[0]), int(d[1]), str(d[2]), d[3], bool(d[4])) for d in data["docs"]}
        except (TypeError, ValueError, IndexError, KeyError):
            docs = None
        if docs is not None and all(isinstance(d.props, dict) for d in docs.values()):
            touch(path)
            return docs
    warned = yaml_reader.warnings
    docs = parse_unity_yaml(text)
    if yaml_reader.warnings != warned:
        return docs  # 読めないかたまりがあったときは残さない（次も警告を出すため）
    if write_json(path, {"key": key, "docs": [[d.file_id, d.class_id, d.type_name, d.props, d.stripped] for d in docs.values()]}):
        _prune_once(cdir)
    return docs


def _prune_once(cdir: str) -> None:
    """全体が上限を超えていたら、更新時刻の古いものから消す。全部のファイルを見るので、1 回の実行で 1 回だけ。"""
    global _pruned
    if _pruned:
        return
    _pruned = True
    files = cache_files(cdir)
    total = sum(s for _, s, _ in files)
    for _, size, path in sorted(files):
        if total <= CACHE_LIMIT:
            break
        remove_quietly(path)
        total -= size

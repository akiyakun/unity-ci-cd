""".git の中に残すキャッシュのファイルを読み書きする（同時に動いても・壊れていても大丈夫なように）。"""
from __future__ import annotations

import json
import os


def read_json(path: str):
    """読めない・壊れているときは None（呼ぶ側は作り直す）。"""
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def write_json(path: str, data) -> bool:
    """同じフォルダの一時ファイルに書いてから置き換える。同時に動いても、読む側は古いか新しいかのどちらかを見る。"""
    import tempfile  # 書くときだけ使う（読み込みに時間がかかるので、ここで読む）

    tmp = None
    try:
        text = json.dumps(data, ensure_ascii=False)  # json.dump は少しずつ書くので遅い。先に全部を文字列にする
        d = os.path.dirname(path)
        os.makedirs(d, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".tmp.", suffix=".json", dir=d)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)
        tmp = None
        return True
    except (OSError, ValueError, TypeError):
        return False
    finally:
        if tmp:
            try:
                os.remove(tmp)
            except OSError:
                pass


def touch(path: str) -> None:
    """使ったものを新しい扱いにする（古いものから消すときのため）。"""
    try:
        os.utime(path)
    except OSError:
        pass


def cache_files(d: str) -> list[tuple[float, int, str]]:
    """フォルダの中のキャッシュ（一時ファイルを除く）。(更新時刻, 大きさ, パス)。"""
    res = []
    try:
        names = os.listdir(d)
    except OSError:
        return res
    for n in names:
        if n.endswith(".json") and not n.startswith(".tmp."):
            p = os.path.join(d, n)
            try:
                st = os.stat(p)
            except OSError:
                continue
            res.append((st.st_mtime, st.st_size, p))
    return res


def remove_quietly(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass

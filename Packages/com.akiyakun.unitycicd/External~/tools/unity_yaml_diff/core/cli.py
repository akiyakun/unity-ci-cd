"""入口（引数・変わったファイルの一覧・出力）。"""
from __future__ import annotations

import argparse
import json
import os
import sys

from .settings import MAX_LISTED, MAX_RENAMES, TARGET_EXTS
from .git_repo import Git, git_root, short_asset
from .yaml_reader import to_int
from .index import Context
from .inspector_names import set_root
from .file_diff import FileResult, SIB_RE, describe_new_file, diff_indexes, finish
from . import noise_rules


def changed_files(git: Git, a: str | None, b: str | None, cached: bool, paths: list[str]) -> list[tuple[str, int, str, str]]:
    if paths:
        return _changed_files(git, a, b, cached, paths)
    # 名前の変更（-M）の組み方は、git に渡す対象で変わることがあるので、.unity・.prefab は今までと同じ対象で 1 回、
    # .controller は別に 1 回聞く（拡張子をまたいだ名前の変更は無い）
    return (_changed_files(git, a, b, cached, ["*.unity", "*.prefab"])
            + _changed_files(git, a, b, cached, [f"*{e}" for e in TARGET_EXTS if e not in (".unity", ".prefab")]))


def _changed_files(git: Git, a: str | None, b: str | None, cached: bool, paths: list[str]) -> list[tuple[str, int, str, str]]:
    args = ["diff", "--name-status", "-M", "-z"]
    if cached:
        args.append("--cached")
    args.append("--end-of-options")  # - で始まる版を git のオプションとして読まない
    if a:
        args.append(a)
    if b:
        args.append(b)
    args.append("--")
    args += paths
    out = git.run(*args).decode("utf-8", "replace").split("\0")
    res = []
    i = 0
    while i < len(out) and out[i]:
        st = out[i]
        if st[0] in "RC":
            res.append((st[0], to_int(st[1:], 0), out[i + 1], out[i + 2]))
            i += 3
        else:
            res.append((st[0], 100, out[i + 1], out[i + 1]))
            i += 2
    return [r for r in res if r[3].endswith(TARGET_EXTS) or r[2].endswith(TARGET_EXTS)]


def _drop_key(argv: list[str]) -> list[str]:
    """--key（値ごと）を取り除く。--textconv の前後どちらに書いても、--textconv がファイルの代わりに --key を取らないように。"""
    res: list[str] = []
    skip = False
    for x in argv:
        if skip:
            skip = False
            if not x.startswith("-"):  # --key の値（--key --textconv のように値が無いときは、次の引数を取らない）
                continue
        if x == "--key":
            skip = True
        elif not x.startswith("--key="):
            res.append(x)
    return res


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        # textconv は Windows でも改行を \n のまま出す（\r\n だと git diff の行末に ^M が出て、Mac と結果も変わる）
        sys.stdout.reconfigure(encoding="utf-8", errors="replace", newline="\n" if any(x.startswith("--textconv") for x in sys.argv[1:]) else None)
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="Unity のシーン・プレハブ・Animator Controller の差分を一覧にする")
    ap.add_argument("revs", nargs="*", help="比べる版（A..B、A B、A だけなら A と作業ツリー）")
    ap.add_argument("--cached", action="store_true", help="HEAD とステージを比べる")
    ap.add_argument("--json", action="store_true", help="JSON で出す")
    ap.add_argument("--textconv", metavar="FILE", help="1 つのファイルを読める行にして出す（git の textconv 用）")
    ap.add_argument("--check-rules", action="store_true", help="自動で変わる項目のルール（noise_rules.json・unity_yaml_diff_rules.json）を読んで、使うルールと警告を出す")
    # git は textconv の結果のキャッシュを textconv のコマンドの文字列で見分けるので、鍵を変えるとキャッシュを作り直す（値は使わない）
    ap.add_argument("--key", metavar="KEY", help="読み捨てる（git の textconv のキャッシュを作り直す合図）")
    argv = sys.argv[1:]
    paths: list[str] = []
    if "--" in argv:
        k = argv.index("--")
        argv, paths = argv[:k], argv[k + 1 :]
    ns = ap.parse_args(_drop_key(argv))
    if ns.textconv:
        # Fork などは textconv が失敗すると固まって見えるので、読めないときは元の中身を出して必ず 0 で終わる
        from .textconv import textconv

        try:
            return textconv(ns.textconv)
        except Exception as e:  # noqa: BLE001
            print(f"（unity_yaml_diff で読めなかったので元の中身を出します: {e!r}）")
            try:
                with open(ns.textconv, "rb") as f:
                    raw = f.read()
                sys.stdout.flush()
                sys.stdout.buffer.write(raw)
            except OSError:
                pass
            return 0

    if ns.check_rules:
        try:
            set_root(git_root())
        except SystemExit:  # git の外でも、ツールのルールだけは確かめられる
            pass
        rs = noise_rules.get()
        print("\n".join(noise_rules.describe(rs)))
        return 1 if rs.warnings else 0

    revs = list(ns.revs)
    if len(revs) == 1 and "..." in revs[0]:
        ap.error("A...B は使えません。A..B（A と B を比べる）で指定してください")
    if len(revs) == 1 and ".." in revs[0]:
        # git と同じく、空の側は HEAD（A.. は A と HEAD、..B は HEAD と B）
        revs = [r or "HEAD" for r in revs[0].split("..", 1)]
    if len(revs) > 2:
        ap.error("版は 2 つまでです")
    a = revs[0] if revs else None
    b = revs[1] if len(revs) > 1 else None
    try:
        return _list(ns, a, b, paths)
    except RuntimeError as e:  # git が失敗したとき（無い版など）は、トレースバックでなく 1 行で伝える
        print(f"エラー: {str(e).strip()}", file=sys.stderr)
        return 1


def _list(ns, a: str | None, b: str | None, paths: list[str]) -> int:

    root = git_root()
    set_root(root)
    git = Git(root)
    old_rev = a or "HEAD"
    new_rev = b if b else (":" if ns.cached else None)
    ctx = Context(git, [new_rev, old_rev], untracked=new_rev is None)  # 作業ツリーと比べるときだけ、未追跡の .meta も見る
    for w in noise_rules.get().warnings:  # ルールの書き方の間違いは、1 回だけ知らせる（そのルールは使わない）
        print(f"警告: {w}", file=sys.stderr)

    results: list[FileResult] = []
    renames: list[tuple[str, str]] = []
    deleted: list[str] = []
    rel_paths = [os.path.relpath(os.path.abspath(p), root).replace(os.sep, "/") for p in paths]
    for st, score, opath, npath in changed_files(git, a, b, ns.cached, rel_paths):
        if st == "R" and score == 100:
            renames.append((opath, npath))
            continue
        fr = FileResult(npath, st, opath)
        if st == "A":
            fr.note = "新しいファイル"
            idx = ctx.load(new_rev, npath)
            if idx:
                fr.changes = describe_new_file(idx)
        elif st == "D":
            deleted.append(opath)
            continue
        else:
            old_idx = ctx.load(old_rev, opath)
            new_idx = ctx.load(new_rev, npath)
            if opath != npath:
                fr.note = f"{short_asset(opath)} から名前を変更"
            if old_idx and new_idx:
                fr.changes = diff_indexes(old_idx, new_idx)
        finish(fr)
        results.append(fr)

    if ns.json:
        print(json.dumps({
            "files": [{"path": r.path, "status": r.status, "old_path": r.old_path, "note": r.note,
                       "changes": [{k: v for k, v in c.__dict__.items() if k not in ("anchor", "rank") and (k != "items" or v)} for c in r.changes],
                       "auto_changed": r.auto} for r in results],
            "renamed_only": [{"old_path": o, "path": p} for o, p in renames],
            "deleted": deleted,
        }, ensure_ascii=False, indent=2))
        return 0
    if not results and not renames and not deleted:
        print("シーン・プレハブ・Animator Controller の変更はありません。")
        return 0
    sib_note = anim_note = False
    for r in results:
        head = short_asset(r.path)
        if r.note:
            head += f"（{r.note}）"
        print(head)
        if not r.changes and not r.auto and r.status in ("M", "R"):
            print("  （中身の変更なし。並び順・小数の誤差など）")
        for c in r.changes:
            t = c.text()
            if r.path.endswith(".controller"):
                anim_note = anim_note or bool(SIB_RE.search(t))
            else:
                sib_note = sib_note or bool(SIB_RE.search(t))
            print(t)
        if r.auto:
            n = sum(r.auto.values())
            each = ", ".join(f"{label} {r.auto[label]} 件" for label in sorted(r.auto))  # ルールの label ごとの件数
            print(f"  （Unity が自動で作る項目の変更 {n} 件は省略: {each}）")
        print()
    if sib_note:
        print("※ 名前の後ろの #1, #2 … は、同じ親の下に同じ名前が複数あるときの、ヒエラルキーの上からの順番です。")
        print()
    if anim_note:
        print("※ Animator Controller の名前の後ろの #1, #2 … は、同じ名前の物が複数あるときの番号です（遷移は遷移元の一覧の順、クリップなどは fileID の順）。")
        print()
    if deleted:
        print(f"削除されたファイル: {len(deleted)} 件")
        for o in deleted[:MAX_LISTED]:
            print(f"  {short_asset(o)}")
        if len(deleted) > MAX_LISTED:
            print(f"  ほか {len(deleted) - MAX_LISTED} 件（--json で全部出ます）")
        print()
    if renames:
        print(f"名前・場所の変更だけ（中身は同じ）: {len(renames)} 件")
        for o, p in renames[:MAX_RENAMES]:
            print(f"  {short_asset(o)} → {short_asset(p)}")
        if len(renames) > MAX_RENAMES:
            print(f"  ほか {len(renames) - MAX_RENAMES} 件（--json で全部出ます）")
    return 0

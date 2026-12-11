"""開發過夜不擋排程 drain：把主樹裡沒做完的改動收進本機旁支，主樹回到乾淨；回來再放回（Phase 9E Step 9E.7）。

事發（2026-12-07）：前一晚的 session 中斷、48 個已追蹤檔沒 commit，隔天排程 drain 看到 working tree 不乾淨、
整輪跳過——擋是對的（寫到一半的程式不能被另一個 writer 疊上去），但那一輪研究白丟。要過夜的半成品，
該做的是讓它離開主樹，而不是讓 drain 學會繞過它。

用法（**互動專用**——排程 drain 的身分 `STOCKBOT_WRITER_OWNER=scheduled_drain` 一律拒絕；不進任何無人值守面）：
    python scripts/wip_shelf.py park      # 收：主樹的改動與新檔 → 旁支 `wip/<時刻>` 上的一個 commit；主樹回到乾淨
    python scripts/wip_shelf.py resume [<旁支>]   # 放回：那個 commit 的內容回到主樹成為未 commit 的改動；刪掉旁支
    python scripts/wip_shelf.py list      # 列出還沒放回的旁支

規矩：
- **不 push、不用 stash**（行程被殺時 stash 不留痕跡；旁支是一般的 ref，`git branch` 看得到）。
- **原位元組來回**：存的是工作目錄裡的原始位元組（`hash-object --no-filters`），放回時原樣寫回——這個 repo 同時有
  LF 與 CRLF 的檔，經過 git 的換行轉換再放回會出現整檔的假改動（plan 9E.7 L11-6 ④）。旁支只是收納，不拿來合併。
- `library/raw/` 底下的**新檔不收**：可能是還沒補排除行的逐字稿全文，留在主樹（排程 drain 的停放規則本來就容得下閒置的新節錄）。
- `git ls-files library/private` 非空就拒絕（私有區被追蹤是另一個要先修的錯）。
- 暫存區的狀態不保留：放回後全部是未暫存的改動，`git add` 過的新檔放回後是未追蹤。
- 持鎖下做：外層 session 已經持有互動鎖就沿用、不動它的 TTL；沒有就自己取、做完放（`engine_b.writer_lock.hold`）。
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

BRANCH_PREFIX = "wip/"
#: 這個前綴底下的**新檔**不收（已追蹤檔在這底下的改動照收）。
KEEP_NEW_PREFIX = "library/raw/"
OWNER_ENV = "STOCKBOT_WRITER_OWNER"


class ShelfError(RuntimeError):
    """收或放回不能做；訊息寫給人看。"""


# ---------------------------------------------------------------------------
# git
# ---------------------------------------------------------------------------

def _run(root: Path, *args: str, env: dict | None = None, check: bool = True) -> bytes:
    done = subprocess.run(["git", *args], cwd=root, capture_output=True,
                          env={**os.environ, **env} if env else None)
    if check and done.returncode != 0:
        raise ShelfError(f"git {' '.join(args[:3])} 失敗：{done.stderr.decode('utf-8', 'replace').strip()}")
    return done.stdout


def _text(root: Path, *args: str, env: dict | None = None, check: bool = True) -> str:
    return _run(root, *args, env=env, check=check).decode("utf-8").rstrip("\r\n")


def _status(root: Path) -> list[tuple[str, str]]:
    """(兩碼狀態, 路徑)；`--no-renames`：改名拆成刪＋新，兩邊都收得到。"""
    raw = _run(root, "status", "--porcelain=v1", "-z", "-uall", "--no-renames").decode("utf-8")
    return [(field[:2], field[3:]) for field in raw.split("\0") if len(field) >= 4]


def _blob(root: Path, rev: str, path: str) -> str | None:
    """`rev:path` 的 blob id；不存在回 None。"""
    out = _text(root, "rev-parse", "-q", "--verify", f"{rev}:{path}", check=False)
    return out or None


def _mode(root: Path, rev: str, path: str) -> str:
    line = _text(root, "ls-tree", rev, "--", path, check=False)
    return line.split(" ", 1)[0] if line else "100644"


def _guard_private(root: Path) -> None:
    if _text(root, "ls-files", "library/private"):
        raise ShelfError("`git ls-files library/private` 非空——私有區被追蹤是另一個要先修的錯，不收")


# ---------------------------------------------------------------------------
# park／resume／list
# ---------------------------------------------------------------------------

def park(root: Path = ROOT, *, now: datetime | None = None) -> dict:
    """收進旁支。回傳 {branch, commit, files, kept}；沒有要收的回 {branch: None, ...}。"""
    root = Path(root)
    _guard_private(root)
    head = _text(root, "rev-parse", "--verify", "HEAD")
    entries = _status(root)
    if any("U" in code or code in ("DD", "AA") for code, _path in entries):
        raise ShelfError("有合併衝突沒解完——先解完再收")
    kept = [path for code, path in entries if code == "??" and path.startswith(KEEP_NEW_PREFIX)]
    shelved = [(code, path) for code, path in entries if not (code == "??" and path in kept)]
    if not shelved:
        return {"branch": None, "commit": None, "files": [], "kept": kept}

    index = Path(_text(root, "rev-parse", "--git-path", "wip_shelf_index"))
    index = index if index.is_absolute() else root / index
    env = {"GIT_INDEX_FILE": str(index)}
    try:
        _run(root, "read-tree", "HEAD", env=env)
        for _code, path in shelved:
            if (root / path).is_file():
                sha = _text(root, "hash-object", "-w", "--no-filters", "--", path)
                _run(root, "update-index", "--add", "--cacheinfo", f"{_mode(root, 'HEAD', path)},{sha},{path}", env=env)
            else:
                _run(root, "update-index", "--force-remove", "--", path, env=env)
        tree = _text(root, "write-tree", env=env)
    finally:
        index.unlink(missing_ok=True)
    stamp = (now or datetime.now()).strftime("%Y%m%d-%H%M%S")
    branch = f"{BRANCH_PREFIX}{stamp}"
    message = (f"wip-shelf：{len(shelved)} 個檔（{stamp} 收；`python scripts/wip_shelf.py resume {branch}` 放回）\n\n"
               + "\n".join(f"{code} {path}" for code, path in shelved))
    commit = _text(root, "commit-tree", tree, "-p", head, "-m", message)
    _run(root, "update-ref", f"refs/heads/{branch}", commit, "")   # 舊值寫空＝只准新建，不蓋掉同名旁支

    # 動主樹之前先核：旁支裡每一個還在的檔，位元組與主樹相同。
    for _code, path in shelved:
        if (root / path).is_file() and _run(root, "cat-file", "blob", f"{commit}:{path}") != (root / path).read_bytes():
            raise ShelfError(f"旁支 {branch} 已建，但 {path} 的內容核不上——主樹沒動，請手動檢查")

    for code, path in shelved:
        if code == "??":
            (root / path).unlink(missing_ok=True)
        elif _blob(root, "HEAD", path) is not None:
            _run(root, "checkout", "HEAD", "--", path)
        else:                                  # git add 過、HEAD 沒有的新檔
            _run(root, "rm", "--cached", "-q", "--", path)
            (root / path).unlink(missing_ok=True)
    left = [f"{code} {path}" for code, path in _status(root) if path not in kept]
    if left:
        raise ShelfError(f"旁支 {branch} 已建、內容都在，但主樹還剩 {len(left)} 個沒收乾淨（例 {left[0]}）")
    return {"branch": branch, "commit": commit, "files": [f"{code} {path}" for code, path in shelved], "kept": kept}


def _changes(root: Path, commit: str) -> list[tuple[str, str, str]]:
    """旁支 commit 對它的 parent：(狀態 A/M/D/T, 新 blob, 路徑)。"""
    raw = _run(root, "diff-tree", "-r", "-z", "--no-renames", "--raw", f"{commit}^", commit).decode("utf-8")
    fields = raw.split("\0")
    out = []
    for meta, path in zip(fields[0::2], fields[1::2]):
        if not meta.startswith(":"):
            continue
        _old_mode, _new_mode, _old_sha, new_sha, status = meta[1:].split(" ")
        out.append((status[0], new_sha, path))
    return out


def shelves(root: Path = ROOT) -> list[dict]:
    raw = _text(root, "for-each-ref", f"refs/heads/{BRANCH_PREFIX}",
                "--format=%(refname:short)%00%(objectname)%00%(creatordate:iso-strict)")
    out = []
    for line in raw.splitlines():
        name, commit, when = line.split("\0")
        out.append({"branch": name, "commit": commit, "at": when, "files": len(_changes(root, commit))})
    return out


def resume(root: Path = ROOT, branch: str | None = None) -> dict:
    """放回主樹、刪旁支。沒指名時只准剛好一條旁支。主樹上同一個路徑若已經改了、或 HEAD 的版本與收的時候不同，整個拒絕。"""
    root = Path(root)
    _guard_private(root)
    if branch is None:
        found = shelves(root)
        if len(found) != 1:
            raise ShelfError(f"有 {len(found)} 條旁支，請指名：" + "、".join(s["branch"] for s in found))
        branch = found[0]["branch"]
    if not branch.startswith(BRANCH_PREFIX):
        raise ShelfError(f"{branch} 不是 {BRANCH_PREFIX} 旁支")
    commit = _text(root, "rev-parse", "--verify", f"refs/heads/{branch}")
    changes = _changes(root, commit)
    dirty = {path for _code, path in _status(root)}
    conflicts = [path for _s, _sha, path in changes
                 if path in dirty or _blob(root, "HEAD", path) != _blob(root, f"{commit}^", path)]
    if conflicts:
        raise ShelfError(f"主樹上 {len(conflicts)} 個路徑和收的時候不同（例 {conflicts[0]}）——不覆蓋，請先處理")
    for status, sha, path in changes:
        target = root / path
        if status == "D":
            target.unlink(missing_ok=True)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(_run(root, "cat-file", "blob", sha))
    for status, sha, path in changes:
        if status != "D" and (root / path).read_bytes() != _run(root, "cat-file", "blob", sha):
            raise ShelfError(f"{path} 寫回後核不上——旁支 {branch} 保留，請手動檢查")
    _run(root, "update-ref", "-d", f"refs/heads/{branch}", commit)
    return {"branch": branch, "commit": commit, "files": [f"{s} {p}" for s, _sha, p in changes]}


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _interactive_only() -> None:
    owner = os.environ.get(OWNER_ENV) or "interactive"
    if owner != "interactive":
        raise ShelfError(f"{OWNER_ENV}={owner!r}：這是互動專用入口，無人值守的身分一律不收不放")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("park", help="收進旁支，主樹回到乾淨")
    res = sub.add_parser("resume", help="放回主樹、刪旁支")
    res.add_argument("branch", nargs="?")
    sub.add_parser("list", help="列出還沒放回的旁支")
    args = parser.parse_args(argv)
    try:
        if args.command == "list":
            print(json.dumps(shelves(ROOT), ensure_ascii=False, indent=2))
            return 0
        _interactive_only()
        from engine_b.writer_lock import INTERACTIVE_OWNER, WriterLockHeld, hold

        try:
            with hold(INTERACTIVE_OWNER, ttl_minutes=10, purpose=f"wip_shelf {args.command}"):
                result = park(ROOT) if args.command == "park" else resume(ROOT, args.branch)
        except WriterLockHeld as exc:
            raise ShelfError(f"writer lock 在 {exc.holder.get('owner')!r} 手上——它寫完再收") from exc
    except ShelfError as exc:
        print(f"wip_shelf：{exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if args.command == "park" and result["branch"]:
        print(f"\n已收進 {result['branch']}（{len(result['files'])} 個檔），主樹乾淨；"
              f"回來時跑：python scripts/wip_shelf.py resume {result['branch']}", file=sys.stderr)
    elif args.command == "park":
        print("\n沒有要收的（主樹乾淨，或只剩 library/raw/ 底下的新檔）", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())

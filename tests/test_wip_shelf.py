"""開發過夜收進旁支（Phase 9E Step 9E.7）：用真的 git 開暫存 repo 驗。

最先壞掉的是換行（plan 9E.7 L11-6 ④）：這個 repo 同時有 LF 與 CRLF 的檔、`core.autocrlf=true`——收進 commit 再放回
若經過 git 的換行轉換，會出現整檔的假改動。驗收寫成「放回之後每個檔的位元組、`git diff --stat`、`git status` 與收之前相同」。
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from scripts import wip_shelf


def _git(root: Path, *args: str) -> str:
    done = subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)
    return done.stdout.decode("utf-8")


def _write(root: Path, rel: str, data: bytes) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


COMMITTED = {
    "crlf.md": b"one\r\ntwo\r\n",
    "lf.py": b"x = 1\n",
    "gone.txt": b"bye\n",
    "library/raw/old_excerpt.txt": b"old\n",
}
#: 半成品：CRLF 檔改一行、LF 檔改一行、刪一個、範圍外新檔、已追蹤節錄的改動（照收）、新節錄（不收）
WORK = {
    "crlf.md": b"one\r\ntwo changed\r\n",
    "lf.py": b"x = 2\n",
    "docs/draft.md": b"draft\r\nline two\n",
    "library/raw/old_excerpt.txt": b"old2\n",
}
NEW_EXCERPT = "library/raw/new_excerpt.txt"


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    _git(tmp_path, "init", "-q", "-b", "master")
    _git(tmp_path, "config", "user.name", "t")
    _git(tmp_path, "config", "user.email", "t@example.invalid")
    _git(tmp_path, "config", "core.autocrlf", "true")
    for rel, data in COMMITTED.items():
        _write(tmp_path, rel, data)
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-q", "-m", "init")
    return tmp_path


def _half_done(root: Path) -> dict[str, bytes | None]:
    for rel, data in WORK.items():
        _write(root, rel, data)
    (root / "gone.txt").unlink()
    _write(root, NEW_EXCERPT, b"excerpt\n")
    return {**WORK, "gone.txt": None, NEW_EXCERPT: b"excerpt\n"}


def _snapshot(root: Path, paths) -> dict[str, bytes | None]:
    return {p: (root / p).read_bytes() if (root / p).exists() else None for p in paths}


def test_park_then_resume_round_trips_bytes_diff_and_status(repo: Path) -> None:
    expected = _half_done(repo)
    before = (_snapshot(repo, expected), _git(repo, "diff", "--stat"), _git(repo, "status", "--porcelain", "-uall"))
    head = _git(repo, "rev-parse", "HEAD")

    shelf = wip_shelf.park(repo)

    assert shelf["branch"].startswith("wip/") and len(shelf["files"]) == 5
    assert shelf["kept"] == [NEW_EXCERPT], "library/raw/ 底下的新檔不收（可能是還沒補排除行的逐字稿）"
    assert _git(repo, "status", "--porcelain", "-uall") == f"?? {NEW_EXCERPT}\n", "主樹只剩不收的新節錄"
    assert (repo / NEW_EXCERPT).read_bytes() == b"excerpt\n"
    assert _git(repo, "rev-parse", "HEAD") == head and _git(repo, "branch", "--show-current").strip() == "master"
    assert [s["branch"] for s in wip_shelf.shelves(repo)] == [shelf["branch"]]

    back = wip_shelf.resume(repo)

    assert back["branch"] == shelf["branch"] and wip_shelf.shelves(repo) == []
    assert (_snapshot(repo, expected), _git(repo, "diff", "--stat"),
            _git(repo, "status", "--porcelain", "-uall")) == before, "放回之後與收之前逐位元相同"


def test_nothing_to_shelve_when_only_new_excerpts_are_left(repo: Path) -> None:
    _write(repo, NEW_EXCERPT, b"excerpt\n")
    assert wip_shelf.park(repo) == {"branch": None, "commit": None, "files": [], "kept": [NEW_EXCERPT]}
    assert wip_shelf.shelves(repo) == []


def test_staged_new_file_comes_back_as_untracked(repo: Path) -> None:
    """暫存區的狀態不保留（docstring 寫明）：內容回來，`git add` 要重做。"""
    _write(repo, "docs/staged.md", b"staged\n")
    _git(repo, "add", "docs/staged.md")
    wip_shelf.park(repo)
    assert not (repo / "docs/staged.md").exists() and _git(repo, "status", "--porcelain", "-uall") == ""
    wip_shelf.resume(repo)
    assert (repo / "docs/staged.md").read_bytes() == b"staged\n"
    assert _git(repo, "status", "--porcelain", "-uall") == "?? docs/staged.md\n"


def test_refuses_when_private_files_are_tracked(repo: Path) -> None:
    _write(repo, "library/private/secret.json", b"{}\n")
    _git(repo, "add", "-f", "library/private/secret.json")
    _git(repo, "commit", "-q", "-m", "oops")
    _half_done(repo)
    before = _git(repo, "status", "--porcelain", "-uall")
    with pytest.raises(wip_shelf.ShelfError, match="library/private"):
        wip_shelf.park(repo)
    assert _git(repo, "status", "--porcelain", "-uall") == before and wip_shelf.shelves(repo) == []


def test_resume_refuses_to_overwrite_a_path_that_moved_on(repo: Path) -> None:
    _half_done(repo)
    shelf = wip_shelf.park(repo)
    _write(repo, "lf.py", b"x = 3\n")
    _git(repo, "commit", "-q", "-am", "moved on")
    with pytest.raises(wip_shelf.ShelfError, match="lf.py"):
        wip_shelf.resume(repo, shelf["branch"])
    assert (repo / "lf.py").read_bytes() == b"x = 3\n" and wip_shelf.shelves(repo)[0]["branch"] == shelf["branch"]
    assert not (repo / "docs/draft.md").exists(), "整個拒絕：其他檔也沒放回"


def test_resume_refuses_a_path_that_is_dirty_again(repo: Path) -> None:
    _half_done(repo)
    wip_shelf.park(repo)
    _write(repo, "docs/draft.md", b"someone else\n")
    with pytest.raises(wip_shelf.ShelfError, match="docs/draft.md"):
        wip_shelf.resume(repo)
    assert (repo / "docs/draft.md").read_bytes() == b"someone else\n"


def test_cli_refuses_the_scheduled_drain_identity(monkeypatch, capsys) -> None:
    """互動專用：排程 drain 的行程帶著 `scheduled_drain` 身分，不收不放（也不碰鎖）。"""
    monkeypatch.setenv(wip_shelf.OWNER_ENV, "scheduled_drain")
    monkeypatch.setattr(wip_shelf, "park", lambda *a, **k: pytest.fail("不該走到 park"))
    assert wip_shelf.main(["park"]) == 2
    assert "互動專用" in capsys.readouterr().err


def test_never_pushes_or_stashes() -> None:
    source = Path(wip_shelf.__file__).read_text(encoding="utf-8")
    calls = [line for line in source.splitlines() if "_run(" in line or "_text(" in line]
    assert not any('"push"' in line or '"stash"' in line for line in calls)

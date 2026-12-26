"""Shared pytest fixtures for StockBotv2."""

from __future__ import annotations

import getpass
import os
import subprocess
import tempfile
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent
_FALLBACK_TEMPROOT = _REPO_ROOT / ".pytest_tmp" / "temproot"


@pytest.fixture
def set_watch_time(monkeypatch):
    """只固定指定歷史案例的等待登記時間。明傳的時間仍依排程時區換日。"""
    from engine_b import event_watch as ew

    local_day = ew._today

    def set_time(moment):
        monkeypatch.setattr(ew, "_today", lambda now=None: local_day(moment if now is None else now))
        monkeypatch.setattr(ew, "_now", moment.isoformat)

    return set_time


@pytest.fixture
def isolated_graph_writer(tmp_path_factory, monkeypatch):
    """在獨立主樹持有真正的測試鎖。只容許測試自行提供的圖替身。"""
    from engine_b import writer_lock as wl
    from intake import application
    import neo4j

    def offline():
        raise ConnectionError("隔離測試使用離線 prepare")

    monkeypatch.setattr(application, "_driver", offline)
    root = tmp_path_factory.mktemp("writer")
    (root / ".git").mkdir()
    for name in ("_PRIMARY", "_ROOT"):
        monkeypatch.setattr(wl, name, root)
    monkeypatch.setattr(wl, "LOCK_PATH", root / "library/leads/.writer_lock.json")
    monkeypatch.setattr(neo4j.GraphDatabase, "driver", lambda *a, **kw: pytest.fail("禁止連接正式 Neo4j"))
    for name in (wl.OWNER_ENV, wl.BORROW_ENV, wl.FINALIZE_ENV):
        monkeypatch.delenv(name, raising=False)
    with wl.hold(wl.INTERACTIVE_OWNER):
        yield


def _default_temproot_is_usable() -> bool:
    """預設的 pytest temp root 能不能真的列出內容。

    pytest 在 `getbasetemp()` 會對 `<tempdir>/pytest-of-<user>` 做 `os.scandir`。
    該目錄若存在但當前使用者無權限，scandir 直接 PermissionError，於是**所有**用到
    `tmp_path` 的測試都在 setup 階段 error——本機實測 361 個（約全套四成）。

    只探測、不修復：`mkdir(exist_ok=True)` 會成功，所以「目錄能不能建」不是有效訊號，
    必須驗真正會被執行的那個動作（L13：驗產出，不驗回傳）。
    """
    root = Path(tempfile.gettempdir()) / f"pytest-of-{getpass.getuser() or 'unknown'}"
    if not root.exists():
        return True
    try:
        with os.scandir(root) as entries:
            next(iter(entries), None)
    except OSError:
        return False
    return True


def _ensure_usable_temproot() -> None:
    """預設 temp root 不可用時改道到 ignored 的 repo 內目錄。

    刻意寫成「偵測到不可用才改道」而不是無條件重導：本機那個目錄是被某次較高權限的
    行程建立的，帳號非系統管理員時無法刪除或改 ACL。之後若以系統管理員清掉它，
    這裡會自動回到 pytest 預設行為，不留下永久的隱性設定。
    """
    if os.environ.get("PYTEST_DEBUG_TEMPROOT") or _default_temproot_is_usable():
        return
    _FALLBACK_TEMPROOT.mkdir(parents=True, exist_ok=True)
    os.environ["PYTEST_DEBUG_TEMPROOT"] = str(_FALLBACK_TEMPROOT)


_ensure_usable_temproot()


@pytest.fixture(autouse=True)
def _isolate_event_watch_registry(tmp_path_factory, monkeypatch):
    """把 Event Watch registry 導向暫存檔。

    [321] 起 `leads.advance(..., "parked")` 會自動建立 watch（park 的當下就給它
    到期日，否則新線索又變回沒人管的等待）。那條路徑寫的是固定的
    `library/leads/event_watches.json`——若不隔離，任何 park 相關測試都會污染
    真實 registry。autouse 是刻意的：忘記隔離不會有錯誤訊息，只會靜默寫進真檔。
    """
    from engine_b import event_watch as ew

    target = tmp_path_factory.mktemp("event_watch") / "event_watches.json"
    monkeypatch.setattr(ew, "WATCHES_PATH", target)
    return target


@pytest.fixture(autouse=True)
def _isolate_new_listing_history(monkeypatch):
    """名冊寫入完成後的新台股歷史回補（批次二 E1）會打 MOPS、寫正式 Engine C——測試一律換成記錄器。
    與上面同一個理由用 autouse：忘記隔離不會有錯誤訊息，只會靜默打網路、寫真庫。呼叫紀錄放在 `calls`。"""
    from engine_b import todo

    calls: list[dict] = []

    def record(tickers, *, reason):
        calls.append({"tickers": None if tickers is None else list(tickers), "reason": reason})
        return {"outcome": "isolated_in_tests", "reason": reason}

    record.calls = calls
    monkeypatch.setattr(todo, "_new_listing_history", record)
    return record


@pytest.fixture(autouse=True)
def _isolate_layer_note_ledger(tmp_path_factory, monkeypatch):
    """把層說明 ledger（2026-10-07 個股頁 S4a）導向空的暫存目錄。

    心跳、audit、反證計數預設都會讀現行層說明；主樹一有真實層說明，沒隔離的測試就會讀到私有資料、
    計數跟著真資料變（S4a R2 F9）。與上面同一個理由用 autouse：忘記隔離不會有錯誤訊息。
    """
    from alpha.providers import layer_notes

    target = tmp_path_factory.mktemp("layer_notes")
    monkeypatch.setattr(layer_notes, "LAYER_NOTE_DIR", target)
    return target


@pytest.fixture(autouse=True)
def _isolate_brief_ledger(tmp_path_factory, monkeypatch):
    """把敘事 ledger 導向空的暫存目錄（2026-11-13 failure log #108 第 2 次）。

    候選板「比它讀的事件舊」會讀敘事 ledger 每一列的寫入時間；沒隔離的測試就拿 fixture 板子的產生時間去比真實
    敘事，短版多一行、行號跟著真資料移。要測的測試自己 monkeypatch `BRIEF_DIR`（照舊）。與上面同一個理由用 autouse。
    """
    from alpha.providers import briefs

    target = tmp_path_factory.mktemp("briefs")
    monkeypatch.setattr(briefs, "BRIEF_DIR", target)
    return target


@pytest.fixture(autouse=True)
def _isolate_company_assertions(monkeypatch):
    """候選板 context 會讀圖上每家公司的 assertion 寫入紀錄（敘事 stale ③，2026-10-29）——測試一律換成空索引
    （查過了、沒有新邊），不連真的 Neo4j。要測 ③ 的測試往回傳的 dict 填列（鍵＝公司 id）。與上面同一個理由用 autouse：
    忘記隔離不會有錯誤訊息，只會讓計數跟著真圖變（或在沒有密碼的機器上變成「沒算」）。"""
    from query import company_assertions

    index: dict[str, list[dict]] = {}
    monkeypatch.setattr(company_assertions, "load_company_assertions", lambda: index)
    return index


@pytest.fixture
def tmp_git_repo(tmp_path: Path) -> Path:
    """Create an isolated Git repository with a deterministic identity."""

    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(
        ["git", "init", "--initial-branch=master"],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    )
    subprocess.run(
        ["git", "config", "user.name", "StockBotv2 Tests"],
        cwd=repo,
        check=True,
    )
    subprocess.run(
        ["git", "config", "user.email", "tests@stockbot.invalid"],
        cwd=repo,
        check=True,
    )
    return repo

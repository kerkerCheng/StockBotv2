"""Phase 9A Step 9A.3 測試：效能止血（Engine C quick_check 指紋快取、共用連線）、退役三大空轉與 --active-pages。"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from engine_c import db as ec_db
from webapp import __main__ as web_main
from webapp.contracts import STATE_KINDS
from webapp.materialize import materialize_view
from webapp.store import ArtifactStore

from test_webapp_materialize import fake_view


def test_state_kinds_and_flags_stay_in_sync_after_phase9a_retirements() -> None:
    assert set(STATE_KINDS) == set(web_main._STATE_FLAGS)
    assert "watches" not in STATE_KINDS
    assert "account_scorecard" not in STATE_KINDS
    # 2026-12-09 Phase 9C Step 9C.4：多 buyer_health（首頁健康度條）；2026-12-12 Phase 9D Step 9D.3：多 discovery_map
    assert len(STATE_KINDS) == 10


def test_sqlite_quick_check_cache_hits_unchanged_db_and_fails_closed_on_corruption(tmp_path: Path, monkeypatch) -> None:
    """未變動檔案重用已驗證指紋（連呼 2 次僅跑 1 次 PRAGMA quick_check）；檔案寫壞後必重跑並 fail closed 且清掉快取鍵。"""
    repo = tmp_path / "repo"
    private = repo / "library" / "private"
    db_file = private / "engine_c" / "test.db"
    db_file.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_file)
    conn.execute("CREATE TABLE t (x INT)")
    conn.execute("INSERT INTO t VALUES (1)")
    conn.commit()
    conn.close()
    (private / "runtime_pointer.json").write_text(json.dumps({"engine_c": "engine_c/test.db"}), encoding="utf-8")

    # 測試路徑在 tmp_path，替換 ACL 檢查以專測 sqlite_path() 的 quick_check 快取與損毀 fail-closed
    monkeypatch.setattr(ec_db, "initialize_private_root", lambda p, **_kw: Path(p).resolve())
    monkeypatch.setattr(ec_db, "validate_private_destination", lambda d, **_kw: Path(d).resolve())
    monkeypatch.setattr(ec_db, "_VERIFIED_SQLITE_FINGERPRINTS", {})

    quick_checks = 0
    real_connect = sqlite3.connect

    class _CountingConn:
        def __init__(self, inner: sqlite3.Connection) -> None:
            self._inner = inner

        def execute(self, sql: str, *args, **kwargs):
            nonlocal quick_checks
            if "quick_check" in sql.lower():
                quick_checks += 1
            return self._inner.execute(sql, *args, **kwargs)

        def close(self) -> None:
            self._inner.close()

    monkeypatch.setattr(ec_db.sqlite3, "connect", lambda *a, **kw: _CountingConn(real_connect(*a, **kw)))

    p1 = ec_db.sqlite_path(repo_root=repo, private_root=private)
    p2 = ec_db.sqlite_path(repo_root=repo, private_root=private)
    assert p1 == p2 == db_file.resolve()
    assert quick_checks == 1, "未變動檔案連呼兩次應只執行 1 次 PRAGMA quick_check"
    assert db_file.resolve() in ec_db._VERIFIED_SQLITE_FINGERPRINTS

    # 檔案寫壞後再呼：指紋必變 → 重跑 quick_check → fail closed 且快取鍵已清除
    db_file.write_bytes(b"corrupted-not-a-sqlite-file" * 100)
    with pytest.raises((sqlite3.DatabaseError, RuntimeError)):
        ec_db.sqlite_path(repo_root=repo, private_root=private)
    assert quick_checks == 2
    assert db_file.resolve() not in ec_db._VERIFIED_SQLITE_FINGERPRINTS


def test_prune_inactive_removes_only_non_target_caches_and_prints_full_list(tmp_path: Path, monkeypatch, capsys) -> None:
    """--prune-inactive 只清非目標 derived cache，且必須印出完整清單（INV-3：不得靜默丟棄）。"""
    store = ArtifactStore(tmp_path)
    store.write(materialize_view(fake_view("COHR")))
    store.write(materialize_view(fake_view("IDLE1")))
    store.write(materialize_view(fake_view("IDLE2")))

    called_with: list[list[str]] = []

    def fake_materialize_many(tickers, **_kw):
        called_with.append(list(tickers))
        return [(t, store.path_for(t), None) for t in tickers]

    monkeypatch.setattr("webapp.materialize.materialize_many", fake_materialize_many)
    monkeypatch.setattr("webapp.materialize.write_vocabularies", lambda s, **_k: tmp_path / ".meta.json")
    monkeypatch.setattr(web_main, "_active_page_tickers", lambda: (["COHR"], []))

    rc = web_main.main(["materialize", "--active-pages", "--prune-inactive", "--dir", str(tmp_path)])
    assert rc == 0
    assert called_with == [["COHR"]]
    assert store.tickers() == ["COHR"]
    out = capsys.readouterr().out
    assert "清理非活躍個股快取 2 檔" in out and "IDLE1" in out and "IDLE2" in out


def test_prune_inactive_skips_fail_safe_when_active_source_unavailable(tmp_path: Path, monkeypatch, capsys) -> None:
    """任一活躍頁來源讀取失敗時，--prune-inactive 必跳過清理並回報 stderr 警告（INV-3：防殘缺宇宙誤刪快取）。"""
    store = ArtifactStore(tmp_path)
    store.write(materialize_view(fake_view("COHR")))
    store.write(materialize_view(fake_view("HELD_ONLY")))

    monkeypatch.setattr("webapp.materialize.materialize_many",
                        lambda tickers, **_kw: [(t, store.path_for(t), None) for t in tickers])
    monkeypatch.setattr("webapp.materialize.write_vocabularies", lambda s, **_k: tmp_path / ".meta.json")
    monkeypatch.setattr(web_main, "_active_page_tickers", lambda: (["COHR"], ["持股 Sheet 讀不到（ConnectionError）"]))

    rc = web_main.main(["materialize", "--active-pages", "--prune-inactive", "--dir", str(tmp_path)])
    assert rc == 0
    assert store.tickers() == ["COHR", "HELD_ONLY"]
    err = capsys.readouterr().err
    assert "跳過 --prune-inactive" in err and "持股 Sheet 讀不到" in err


def test_active_page_tickers_flags_story_page_parse_errors_to_protect_prune(tmp_path: Path, monkeypatch, capsys) -> None:
    """C5 回歸測試：故事頁帳有壞行時 _active_page_tickers 必回 warning（INV-3），使 --prune-inactive fail-safe 跳過清理。"""
    from alpha.providers import story_pages
    from engine_b import disproof
    from fetchers import gsheets

    monkeypatch.setattr(disproof, "current_briefs", lambda: [])
    monkeypatch.setattr(story_pages, "current_pages", lambda: ({"co:coherent": {}}, ["story_pages.jsonl:9: bad json"]))
    monkeypatch.setattr(gsheets, "fetch_portfolio", lambda **_kw: [])

    tickers, warnings = web_main._active_page_tickers()
    assert "COHR" in tickers
    assert any("故事頁帳有壞行 1 行" in w for w in warnings)

    store = ArtifactStore(tmp_path)
    store.write(materialize_view(fake_view("COHR")))
    store.write(materialize_view(fake_view("PROTECTED")))
    monkeypatch.setattr("webapp.materialize.materialize_many",
                        lambda ts, **_kw: [(t, store.path_for(t), None) for t in ts])
    monkeypatch.setattr("webapp.materialize.write_vocabularies", lambda s, **_k: tmp_path / ".meta.json")

    rc = web_main.main(["materialize", "--active-pages", "--prune-inactive", "--dir", str(tmp_path)])
    assert rc == 0
    assert store.tickers() == ["COHR", "PROTECTED"]
    assert "跳過 --prune-inactive" in capsys.readouterr().err

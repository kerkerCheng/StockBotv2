"""寫完自動重算（Phase 9C 修訂 A11 Step 9C.3e；使用者 2026-12-09「都ok 做完吧」）。

守的事：
①測試中、關掉、目錄被覆寫 → 不登記、不起，給手動命令；
②登記會合併、同時只起一個（工作鎖活著就不再起）、工作鎖心跳過期就接手；
③背景行程一輪一輪取清單、跑的期間新登記的跑完再補、清單空了放鎖；
④daily 在寫就讓：清單留著、記「讓給 daily」；
⑤失敗不沉默：last.json 記失敗與錯誤尾巴，下一次寫入的回報開頭先說；status 一行印得出來；
⑥五種寫入命令寫成功的那一段都接上（敘事、短故事、故事頁 add／rebind、三條線卡、讀圖）；物化命令帶候選板、讀圖多帶讀圖那一份。
"""
from __future__ import annotations

import ast
import inspect
import json
from datetime import datetime, timedelta, timezone

import pytest

from webapp import refresh


@pytest.fixture()
def live(monkeypatch, tmp_path):
    """解除「測試中」的抑制，目錄改到 tmp。"""
    monkeypatch.setattr(refresh, "suppressed_reason", lambda: None)
    monkeypatch.setattr(refresh, "REFRESH_DIR", tmp_path)
    monkeypatch.setattr(refresh, "_daily_writing", lambda: False)
    return tmp_path


def test_suppressed_in_tests_gives_the_manual_command_and_writes_nothing(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(refresh, "REFRESH_DIR", tmp_path)
    spawned = []
    lines = refresh.request_refresh(["AXTI"], source="brief", spawn=lambda: spawned.append(1))
    assert spawned == [] and not (tmp_path / "dirty.json").exists()
    assert "測試中" in lines[0] and "python -m webapp materialize AXTI --candidates" in lines[0]
    monkeypatch.setenv("STOCKBOT_APP_STATE_DIR", str(tmp_path))
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.setattr(refresh.sys, "modules", {k: v for k, v in refresh.sys.modules.items() if k != "pytest"})
    assert "STOCKBOT_APP_STATE_DIR" in (refresh.suppressed_reason() or "")


def test_marks_merge_and_only_one_worker_is_started(live) -> None:
    spawned = []
    first = refresh.request_refresh(["AXTI"], source="brief", spawn=lambda: spawned.append(1))
    assert spawned == [1] and "背景重算已起" in first[-1] and "AXTI＋候選板" in first[-1]
    (live / "worker.json").write_text(json.dumps({"beat_at": datetime.now(timezone.utc).isoformat()}), encoding="utf-8")
    second = refresh.request_refresh(["COHR"], readings=True, source="reading", spawn=lambda: spawned.append(2))
    assert spawned == [1] and "跑完接著補" in second[-1]
    dirty = json.loads((live / "dirty.json").read_text(encoding="utf-8"))
    assert sorted(dirty["tickers"]) == ["AXTI", "COHR"] and dirty["readings"] is True and dirty["board"] is True
    assert dirty["tickers"]["AXTI"]["source"] == "brief"


def test_a_stale_worker_lock_is_taken_over(live) -> None:
    old = (datetime.now(timezone.utc) - timedelta(minutes=refresh.STALE_MINUTES + 1)).isoformat()
    (live / "worker.json").write_text(json.dumps({"beat_at": old}), encoding="utf-8")
    assert refresh.worker_alive() is False
    spawned = []
    refresh.request_refresh(["AXTI"], source="brief", spawn=lambda: spawned.append(1))
    assert spawned == [1]


def test_a_batch_left_by_a_dead_worker_goes_back_on_the_list(live) -> None:
    """背景行程被收掉（排程收工把它一起收了）：手上那一批不丟，接手的人先放回清單再跑；status 也說得出來。"""
    old = (datetime.now(timezone.utc) - timedelta(minutes=refresh.STALE_MINUTES + 1)).isoformat()
    (live / "worker.json").write_text(json.dumps({"beat_at": old, "job": {
        "tickers": {"AXTI": {"source": "brief"}}, "readings": True}}), encoding="utf-8")
    assert "沒跑完就停了（AXTI" in refresh.status_line()
    refresh.mark_dirty(["COHR"], source="stories")
    jobs = []
    refresh.run_worker(runner=lambda job, p: jobs.append((sorted(job["tickers"]), job["readings"]))
                       or {"status": "ok", "tickers": sorted(job["tickers"])})
    assert jobs == [(["AXTI", "COHR"], True)]
    assert not (live / "worker.json").exists() and "沒跑完" not in refresh.status_line()


def test_worker_runs_rounds_until_empty_and_picks_up_marks_made_while_running(live) -> None:
    refresh.mark_dirty(["AXTI"], source="brief")
    jobs = []

    def runner(job, _p):
        jobs.append(sorted(job["tickers"]))
        assert refresh.worker_alive()                                  # 跑的時候工作鎖在
        if len(jobs) == 1:
            refresh.mark_dirty(["COHR"], source="story_page")           # 跑的期間有人寫
        return {"status": "ok", "tickers": sorted(job["tickers"])}

    assert refresh.run_worker(runner=runner) == 0
    assert jobs == [["AXTI"], ["COHR"]]
    assert not (live / "worker.json").exists() and not (live / "dirty.json").exists()
    last = json.loads((live / "last.json").read_text(encoding="utf-8"))
    assert last["status"] == "ok" and last["day"]["runs"] == 2 and last["day"]["failed"] == 0


def test_worker_yields_to_daily_and_keeps_the_list(live, monkeypatch) -> None:
    monkeypatch.setattr(refresh, "_daily_writing", lambda: True)
    refresh.mark_dirty(["AXTI"], source="brief")
    ran = []
    refresh.run_worker(runner=lambda job, p: ran.append(job) or {"status": "ok", "tickers": []})
    assert ran == [] and (live / "dirty.json").exists() and not (live / "worker.json").exists()
    last = json.loads((live / "last.json").read_text(encoding="utf-8"))
    assert last["status"] == "deferred_to_daily" and last["tickers"] == ["AXTI"] and last["day"]["deferred"] == 1
    assert "讓給 daily" in refresh.status_line() and "待重算 1 檔＋候選板" in refresh.status_line()


def test_a_failed_round_is_said_on_the_next_write_and_in_status(live) -> None:
    refresh.mark_dirty(["AXTI"], source="brief")
    refresh.run_worker(runner=lambda job, p: {"status": "failed", "returncode": 1, "tickers": ["AXTI"],
                                              "error_tail": ["✗ AXTI：KeyError: 'x'"]})
    assert "失敗" in refresh.status_line() and "失敗 1" in refresh.status_line()
    lines = refresh.request_refresh(["COHR"], source="brief", spawn=lambda: None)
    assert lines[0].startswith("  ⚠ 上一輪背景重算失敗") and "KeyError" in lines[0]


def test_background_worker_never_inherits_writer_handle(monkeypatch):
    captured = {}
    for name in ("STOCKBOT_WRITER_FINALIZE", "STOCKBOT_WRITER_BORROW", "STOCKBOT_WRITER_SESSION",
                 "CODEX_THREAD_ID", "CODEX_SESSION_ID"):
        monkeypatch.setenv(name, "fixture-secret")
    monkeypatch.setattr(refresh.subprocess, "Popen", lambda *a, **kw: captured.update(kw))
    refresh.spawn_worker()
    assert "fixture-secret" not in captured["env"].values()


def test_materialize_command_always_carries_the_board_and_readings_when_asked() -> None:
    cmd = refresh.materialize_command({"tickers": {"COHR": {}, "AXTI": {}}, "readings": False})
    assert cmd[-4:] == ["materialize", "AXTI", "COHR", "--candidates"]
    cmd = refresh.materialize_command({"tickers": {}, "readings": True})
    assert cmd[-3:] == ["materialize", "--candidates", "--structure-readings"]


#: 寫成功的那一段要呼叫 `_refresh_after_write`——五種寫入命令（plan 9C.3e「接在敘事、故事頁、三條線卡、讀圖」＋短故事）
WRITE_SITES = {"cmd_brief": "brief", "cmd_stories": "stories", "cmd_story_page": "story_page",
               "_three_lines_card": "three_lines", "cmd_structure_reading": "reading"}


def test_every_write_command_hooks_the_refresh() -> None:
    from alpha import cli

    for name, source in WRITE_SITES.items():
        calls = [n for n in ast.walk(ast.parse(inspect.getsource(getattr(cli, name))))
                 if isinstance(n, ast.Call) and getattr(n.func, "id", None) == "_refresh_after_write"]
        assert calls, f"{name} 寫成功後沒接自動重算"
        sources = {kw.value.value for c in calls for kw in c.keywords if kw.arg == "source"}
        assert source in sources, f"{name} 的來源標記不是 {source}：{sources}"
    story_page_calls = inspect.getsource(cli.cmd_story_page).count("_refresh_after_write(")
    assert story_page_calls >= 2                                         # add 與 rebind 兩段都接

"""Phase 9C Step 9C.5 第 1 點：短版 ③ 的「可開待你選」只印檔數與較昨天的變動。

前置（plan §0 第 5 條「先讀得到，才能不印」）：APP 首頁已印得出每一檔「這一版還沒選」（9C.4，同一支 `split_open_choice`）。
守四件事：
1. 比得到上一份名單：標題一行檔數與變動、只逐檔列今天新進的（照舊格式）、離開的列名字、一句完整名單在 APP 首頁。
2. 沒有變動也印那一行（不是消失）；0 檔而且沒有離開＝不印（與舊行為相同）。
3. 比不到（沒有上一份、那一份沒存名單）：照舊逐檔列，標題寫明為什麼——不靜默少印。
4. 快照存今天的名單（不進計數器、不進較昨變動那一行），隔天讀得回來。
"""
from __future__ import annotations

import json
from datetime import date, datetime, timezone

from crons import daily_brief as db
from crons import heartbeat as hb


def _rows(*tickers: str) -> list[dict]:
    return [{"ticker": t, "company_id": f"co:{t.lower()}"} for t in tickers]


def test_changes_are_new_today_and_gone_since_yesterday() -> None:
    new, gone = db.open_choice_changes(_rows("AAA", "BBB", "CCC"), _rows("BBB", "DDD"))
    assert [r["ticker"] for r in new] == ["AAA", "CCC"] and [r["ticker"] for r in gone] == ["DDD"]


def test_with_changes_only_new_rows_are_listed_and_the_app_holds_the_rest() -> None:
    block = db.open_choice_block(["- 甲：可開 1 天"], None, total=3, departed=["丁"], since="昨天")
    assert block[0].startswith("**可開 3 檔待你選**（較昨天新進 1、離開 1")
    assert db.OPEN_CHOICE_APP_LINE in block[0]
    assert block[1] == "- 甲：可開 1 天" and block[2] == "- 離開：丁" and block[-1] == db.OPEN_CHOICE_ANSWER_LINE
    assert len(block) == 4                                       # 其餘兩檔不逐行印——在 APP 首頁


def test_no_change_still_prints_the_count_line() -> None:
    block = db.open_choice_block([], None, total=7, departed=[], since="昨天")
    assert block[0].startswith("**可開 7 檔待你選**（較昨天沒有變動")
    assert block[-1] == db.OPEN_CHOICE_ANSWER_LINE and len(block) == 2
    assert db.open_choice_block([], None, total=0, departed=[], since="昨天") == []   # 0 檔、沒有離開：與舊行為相同
    gone_only = db.open_choice_block([], None, total=0, departed=["丁"], since="昨天")
    assert gone_only[0].startswith("**可開 0 檔待你選**") and "- 離開：丁" in gone_only


def test_without_yesterday_the_full_list_comes_back_and_says_why() -> None:
    lines = ["- 甲：可開 1 天", "- 乙：可開 3 天"]
    block = db.open_choice_block(lines, None, full_reason="拿不到上一份名單（2026-12-08 的快照沒存名單）")
    assert "拿不到上一份名單（2026-12-08 的快照沒存名單），這一次逐檔列" in block[0]
    assert block[1:3] == lines and block[-1] == db.OPEN_CHOICE_ANSWER_LINE
    # 舊呼叫法（沒給任何比對參數）照舊
    assert db.open_choice_block(lines, None)[0].startswith("**可開 2 檔待你選**（起始門都過")


def test_the_decisions_header_counts_the_whole_list_not_just_the_new_rows() -> None:
    class Todo:
        @staticmethod
        def go_plain(_t):
            return ("", "")

    lines, _batch = db.decisions_block(actionable=[], problem=None, todo_mod=Todo, open_choice=["- 甲"],
                                       open_total=7, open_departed=[], open_since="昨天")
    assert lines[0] == "### ③ 待你決定（0＋可開待你選 7）"


def test_the_snapshot_keeps_todays_list_outside_the_counters(tmp_path) -> None:
    now = datetime(2026, 12, 9, tzinfo=timezone.utc)
    hb.write_snapshot(tmp_path, today=date(2026, 12, 9), now=now, values={"x": 1}, open_choice=_rows("AAA"))
    saved = json.loads((tmp_path / "2026-12-09.json").read_text(encoding="utf-8"))
    assert saved["open_choice"] == [{"ticker": "AAA", "company_id": "co:aaa"}] and "open_choice" not in saved["values"]
    got, day, why = hb.load_previous_open_choice(tmp_path, today=date(2026, 12, 10))
    assert got == [{"ticker": "AAA", "company_id": "co:aaa"}] and day == "2026-12-09" and why is None


def test_the_previous_list_says_why_it_is_missing(tmp_path) -> None:
    assert hb.load_previous_open_choice(tmp_path, today=date(2026, 12, 10)) == (None, None, "沒有上一份快照")
    now = datetime(2026, 12, 8, tzinfo=timezone.utc)
    hb.write_snapshot(tmp_path, today=date(2026, 12, 8), now=now, values={})          # 9C.5 之前的快照：沒存名單
    got, day, why = hb.load_previous_open_choice(tmp_path, today=date(2026, 12, 10))
    assert got is None and day == "2026-12-08" and why == "2026-12-08 的快照沒存名單"
    # 今天自己的那一份不算「上一份」
    hb.write_snapshot(tmp_path, today=date(2026, 12, 10), now=now, values={}, open_choice=_rows("AAA"))
    assert hb.load_previous_open_choice(tmp_path, today=date(2026, 12, 10))[1] == "2026-12-08"


def _compose(monkeypatch, tmp_path, rows) -> str:
    """整則短版走一次（候選板、待辦池、配額換成假的）：③ 是不是真的接上上一份快照。"""
    from engine_b import todo

    monkeypatch.setattr(hb, "open_choice_rows", lambda state_dir, **kw: (rows, None))
    monkeypatch.setattr(hb, "open_choice_waiting", lambda state_dir, **kw: ([], None))
    monkeypatch.setattr(todo, "load", lambda *a, **k: todo.empty_pool())
    monkeypatch.setattr(hb, "quota_entries", lambda rows, now: [])
    leads = tmp_path / "pending_leads.json"
    leads.write_text(json.dumps({"leads": {}, "harvest_log": []}), encoding="utf-8")
    return db.compose_brief(now=datetime(2026, 12, 10, 1, 0, tzinfo=timezone.utc), summary="Daily", snapshot={},
                            run_record_path=tmp_path / "missing.json", leads_path=leads, heartbeat_dir=tmp_path,
                            state_dir=tmp_path)


def test_the_whole_brief_reads_yesterdays_snapshot_and_falls_back_without_it(monkeypatch, tmp_path) -> None:
    rows = _rows("AAA", "BBB")
    snaps = tmp_path / "snapshots"
    hb.write_snapshot(snaps, today=date(2026, 12, 9), now=datetime(2026, 12, 9, tzinfo=timezone.utc), values={},
                      open_choice=_rows("BBB", "CCC"))
    text = _compose(monkeypatch, tmp_path, rows)
    assert "**可開 2 檔待你選**（較昨天新進 1、離開 1" in text and "- 離開：" in text
    assert "AAA：可開" in text and "BBB：可開" not in text           # 昨天就在的那一檔不逐行印
    # 上一份沒存名單：照舊逐檔列、標題說為什麼
    hb.write_snapshot(snaps, today=date(2026, 12, 9), now=datetime(2026, 12, 9, tzinfo=timezone.utc), values={})
    text = _compose(monkeypatch, tmp_path, rows)
    assert "拿不到上一份名單（2026-12-09 的快照沒存名單），這一次逐檔列" in text
    assert "AAA：可開" in text and "BBB：可開" in text

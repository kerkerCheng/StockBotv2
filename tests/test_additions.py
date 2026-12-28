"""Phase 9E Step 9E.2：短版頂端「今天多了什麼」三格＋候選狀態移動（`crons/additions.py`）。

三個數都從帳上數（零 LLM）；期間＝上一則**真的寄出**之後；敘事換版只數有新依據的（新版引用了上一版沒有的來源）；
候選狀態移動只數敘事宣告的改判（起始門由不過變過不算）。
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from crons import additions as ad

TPE = timezone(timedelta(hours=8))
SINCE = datetime(2026, 12, 10, 7, 26, tzinfo=TPE)
UNTIL = datetime(2026, 12, 11, 6, 57, tzinfo=TPE)


def _send(dir_: Path, day: str, status: str, finished: str) -> None:
    (dir_ / f"brief_send_{day}.json").write_text(
        json.dumps({"date": day, "status": status, "finished_at": finished}), encoding="utf-8")


def test_the_period_starts_at_the_last_brief_that_was_really_sent(tmp_path: Path) -> None:
    now = datetime(2026, 12, 12, 7, 30, tzinfo=TPE)
    _send(tmp_path, "2026-12-12", "sent", "2026-12-12T07:00:00+08:00")      # 今天自己那一則不算上一則
    _send(tmp_path, "2026-12-11", "failed", "2026-12-11T07:00:00+08:00")    # 沒寄出去的往前找
    _send(tmp_path, "2026-12-10", "sent", "2026-12-10T06:57:48+08:00")
    since, note = ad.period_start(today=date(2026, 12, 12), now=now, send_dir=tmp_path)
    assert since == datetime(2026, 12, 10, 6, 57, 48, tzinfo=TPE) and note is None
    # 一筆都沒有：照實說、期間取 24 小時（不猜）
    since, note = ad.period_start(today=date(2026, 12, 12), now=now, send_dir=tmp_path / "none")
    assert since == now - timedelta(hours=ad.FALLBACK_HOURS) and "沒記到" in note


def test_admission_activity_is_not_an_approval_request() -> None:
    base = dict(type="ra_admission", added_at="2026-12-10T13:21:00+08:00")
    items = [dict(base, n=1084, title="Marvell 供應 Lumentum", resolution="go",
                  resolved_at="2026-12-10T06:12:00Z"),
             dict(base, n=1085, title="另一案", resolution="drop", resolved_at=UNTIL.isoformat()),
             dict(base, n=1086, title="隔日才核", resolved_at=(UNTIL + timedelta(seconds=1)).isoformat()),
             dict(base, n=1087, title="未結案"),
             dict(base, n=1088, title="日期不明", resolved_at="bad"),
             dict(base, n=1089, title="時間顛倒", resolved_at=SINCE.isoformat())]
    batch = ad.Additions(SINCE, UNTIL, admissions=ad.admissions_in(items, SINCE, UNTIL))
    head, detail = ad.lines(batch, company_details=False)[:2]
    assert "新建入圖包 6" in head
    assert "待你決定" in detail and "[1084] 已結案 · Marvell 供應 Lumentum" in detail
    assert "[1085] 已結案 · 另一案" in detail and detail.count("已結案") == 2
    assert "[1086] 隔日才核" in detail and "[1087] 未結案" in detail
    assert "已入圖" not in detail and " go" not in detail


def test_admissions_and_touched_count_only_inside_the_period() -> None:
    items = [{"n": 1034, "type": "ra_admission", "added_at": "2026-12-11T06:30:00+08:00", "title": "耦合設備層"},
             {"n": 1033, "type": "ra_admission", "added_at": "2026-12-10T07:00:00+08:00", "title": "期間外"},
             {"n": 1032, "type": "manual", "added_at": "2026-12-11T06:00:00+08:00", "title": "不是入圖包"}]
    assert ad.admissions_in(items, SINCE, UNTIL) == [(1034, "耦合設備層")]
    watches = [
        {"watch_id": "ew_1", "judgment": {"at": "2026-12-10T09:00:00+08:00", "touches": "yes", "note": "月營收破門檻"},
         "judgments": [{"at": "2026-12-10T10:00:00+08:00", "touches": "no"}]},
        {"watch_id": "ew_2", "wake_judgments": [{"at": "2026-12-11T01:00:00+08:00", "touches": "yes", "note": "買方點名"},
                                                {"at": "2026-12-11T08:00:00+08:00", "touches": "yes"}]},   # 期間後
        {"watch_id": "ew_3", "judgments": [{"at": "2026-12-10T09:00:00+08:00", "touches": "no"}]}]
    assert ad.touched_in(watches, SINCE, UNTIL) == [("ew_1", "月營收破門檻"), ("ew_2", "買方點名")]


def _brief(bid: str, at: str, refs=(), state: str | None = "open", retracted: bool = False):
    cs = SimpleNamespace(effective=state) if state else None
    return SimpleNamespace(brief_id=bid, created_at=at, retracted=retracted, evidence_refs=tuple(refs), candidate_state=cs)


def test_only_rewrites_that_cite_something_new_count_and_moves_are_declared_changes() -> None:
    before = "2026-12-01T00:00:00+08:00"
    inside = "2026-12-10T12:00:00+08:00"
    by_ticker = {
        "NEW": [_brief("ib_a", before, ["r1"]), _brief("ib_b", inside, ["r1", "r2"])],          # 新引一份
        "FMT": [_brief("ib_c", before, ["r1"]), _brief("ib_d", inside, ["r1"])],                # 只補分軌／格式
        "TURN": [_brief("ib_e", before, ["r1"], "open"), _brief("ib_f", inside, ["r1"], "pass")],  # 改判
        "QUIET": [_brief("ib_g", before, ["r1"])],                                              # 期間內沒動
        "GONE": [_brief("ib_h", before, ["r1"]), _brief("ib_i", inside, [], retracted=True)],     # 撤回
        "FIRST": [_brief("ib_j", inside, ["r9"], "missing")],                                    # 第一版
    }
    rewrites, format_only, moves = ad.narrative_changes(by_ticker, SINCE, UNTIL)
    assert rewrites == [("FIRST", 1), ("NEW", 1)]
    assert format_only == ["FMT", "TURN"]
    assert moves == [("FIRST", None, "missing"), ("GONE", "open", None), ("TURN", "open", "pass")]


def test_the_lines_say_nothing_new_when_all_three_are_zero_and_never_add_a_heading() -> None:
    empty = ad.Additions(since=SINCE, until=UNTIL)
    out = ad.lines(empty)
    assert out == ["今天沒有新增（12-10 07:26 之後：入圖包、敘事換版、等待觸及都是 0）｜期間曾改判（含分軌）0 檔｜期末狀態不同 0 檔"]
    full = ad.Additions(since=SINCE, until=UNTIL, admissions=[(1034, "光互連高精度耦合／對準設備層（新節點）：羅博特科供給邊")],
                        rewrites=[("COHR", 2)], format_only=["AAA"], touched=[("ew_1", "月營收破門檻")],
                        moves=[("COHR", "open", "pass")], since_note="上一則寄出時刻沒記到")
    text = "\n".join(ad.lines(full))
    assert text.splitlines()[0] == "今天多了什麼（12-10 07:26 之後）：新建入圖包 1｜敘事換版 1｜等待觸及 1｜期間曾改判（含分軌）1 檔｜期末狀態不同 1 檔"
    assert "建包紀錄" in text and "[1034] 光互連" in text and "-# 敘事換版：COHR（新引 2 份）" in text
    assert "-# 等待觸及：ew_1 月營收破門檻" in text and "-# 期末狀態不同：COHR 可開→不要" in text
    assert "未新增引用的換版 1 檔不算進敘事換版" in text and "上一則寄出時刻沒記到" in text
    assert "### " not in text                     # publisher 依 `### ` 切訊息：頂端不得多一則
    # 一本帳讀不到：那一格印「未讀到」，不印成 0、也不說「今天沒有新增」（INV-3）
    broken = ad.Additions(since=SINCE, until=UNTIL, unread=["敘事換版與候選狀態移動（敘事帳 OSError）"])
    first = ad.lines(broken)[0]
    assert "敘事換版 未讀到" in first and "期間改判與期末異動 未讀到" in first and "今天沒有新增" not in first


def test_the_top_of_the_brief_carries_the_additions_and_survives_when_they_break(monkeypatch) -> None:
    import crons.scheduled_drain as sd
    from crons import daily_brief as db

    from crons import research_delivery
    monkeypatch.setattr(research_delivery, "collect", lambda delta, **_: ["這次的研究變化"])
    monkeypatch.setattr(sd, "status_line", lambda **kw: "排程 drain：今天 06:01–06:57 跑完")
    monkeypatch.setattr(ad, "collect", lambda **kw: ad.Additions(since=SINCE, until=UNTIL))
    head = db.drain_head_line(today=date(2026, 12, 11), now=UNTIL)
    assert head[0] == "排程 drain：今天 06:01–06:57 跑完" and head[1] == "這次的研究變化" and head[2].startswith("今天沒有新增")

    def broken(**kw):
        raise OSError("disk")

    monkeypatch.setattr(ad, "collect", broken)
    head = db.drain_head_line(today=date(2026, 12, 11), now=UNTIL)
    assert head == ["排程 drain：今天 06:01–06:57 跑完", "今天多了什麼：這一行組不出來（OSError）"]

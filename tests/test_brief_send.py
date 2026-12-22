"""短版一天只寄一次：drain 跑完就寄、最晚照寄時刻照寄（Phase 9C Step 9C.5 讀②修正，2026-12-10）。

使用者 12-10：「我要怎麼知道 drain 完沒？」「5 是開工前的數字？…很不直覺」→「改吧 還是daily也提早一點 這樣我早上才能看到」，
選「07:30 前」。這裡釘住的是寄送的形狀：誰先走到誰寄、寄過的不再寄、寄出去的那一份才寫快照、讓給 drain 的那天寄沒寄得出去
開 session 時說得出來。真的叫子行程的地方全用假 runner——不碰 Discord、不寫真的快照。
"""
from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from crons import brief_send as bs
from crons import scheduled_drain as sd

TPE = ZoneInfo("Asia/Taipei")
DAY = date(2026, 12, 11)


class FakeRunner:
    """記下每一次子行程；publish 回 publisher 的回執（最後一行 JSON）。"""

    def __init__(self, receipt: dict | None = None, fail: set[str] | None = None) -> None:
        self.calls: list[list[str]] = []
        self.receipt = receipt if receipt is not None else {"status": "sent", "brief_digest": "x"}
        self.fail = fail or set()

    @staticmethod
    def kind(argv) -> str:
        text = " ".join(argv)
        if "crons.heartbeat" in text:
            return "recompose"
        if "webapp" in text and "--daily" in text:
            return "materialize"
        if "publish_daily_brief.py" in text:
            return "publish"
        return "?"

    def __call__(self, argv, timeout_minutes):
        self.calls.append(list(argv))
        kind = self.kind(argv)
        if kind in self.fail:
            return 1, "", f"{kind} boom"
        if kind == "publish":
            return 0, "log line\n" + json.dumps(self.receipt), ""
        return 0, "", ""

    def kinds(self) -> list[str]:
        return [self.kind(c) for c in self.calls]


def _clock():
    return datetime(2026, 12, 11, 7, 12, tzinfo=TPE)


@pytest.mark.parametrize("same_text", [True, False])
def test_late_app_refresh_preserves_only_the_verified_delivery(tmp_path, same_text):
    """實際 12/16 的先照寄、再收尾。字一樣時也不能套用第二批明細。"""
    from crons import early_cards as ec
    from scripts.phase10_daily import render

    text = "## 上午短版\n**本輪查核**\n第一版的標示"
    path = bs.brief_paths(DAY, tmp_path)["short"]

    def write(body, headline):
        path.write_text(body, encoding="utf8")
        mark = ec._digest("第一版的標示")
        research = dict(since="2026-12-10T06:15:00+08:00", until="2026-12-11T07:10:00+08:00",
                        rows={}, groups=[], shown=[], sources=[dict(title=headline, url="https://example.org/live",
                                                                      published=str(DAY))])
        ec.freeze(path, DAY, body, dict(cards=[], research=research,
                                       focus_delivery={"XYZ": {"line": mark, "which": headline}}))

    write(text, "第一批查核")
    runner = FakeRunner(dict(status="sent", total_parts=2, sent_parts=2, brief_digest=ec._digest(text)))
    assert bs.deadline_entry(DAY, out_dir=tmp_path, runner=runner, clock=_clock)["status"] == "sent"
    before = render(tmp_path, str(DAY))
    assert "第一批查核" in before
    later = text if same_text else text.replace("上午短版", "收尾補版")

    def refresh(argv, timeout_minutes):
        if runner.kind(argv) == "recompose":
            write(later, "收尾才有的消息")
        return runner(argv, timeout_minutes)

    result = bs.after_drain(DAY, out_dir=tmp_path, runner=refresh, clock=_clock, sleep=lambda _: None)
    assert result["status"] == "app_refreshed" and runner.kinds().count("publish") == 1
    assert ec.read(tmp_path, DAY, later)["sources"][0]["title"] == "收尾才有的消息"
    assert render(tmp_path, str(DAY)) == before
    send = bs.load(DAY, tmp_path)[0]
    assert ec.sent_focus(tmp_path, DAY, send)["XYZ"]["which"] == "第一批查核"
    (tmp_path / "sent" / f"early_cards_{DAY}.json").write_bytes(b"{}")
    assert "第一批查核" not in render(tmp_path, str(DAY))
    assert "收尾才有的消息" not in render(tmp_path, str(DAY))
    assert ec.sent_focus(tmp_path, DAY, send) == {}
    send["receipt"]["sent_parts"] = 1
    bs.record_path(DAY, tmp_path).write_text(json.dumps(send), encoding="utf8")
    with pytest.raises(ValueError):
        render(tmp_path, str(DAY))


def test_late_refresh_never_overwrites_an_inflight_delivery(tmp_path):
    bs.claim(DAY, by="deadline", at=_clock(), out_dir=tmp_path)
    runner = FakeRunner()
    result = bs.after_drain(DAY, out_dir=tmp_path, runner=runner, clock=_clock, sleep=lambda _: None)
    assert "仍在寄送" in result["problem"] and not runner.calls
    assert bs.load(DAY, tmp_path)[0]["status"] == "sending"


def _put_trigger(out: Path, status: str) -> None:
    sd.record_path("trigger", DAY, out).write_text(json.dumps({"status": status}), encoding="utf-8")


def _put_daily(out: Path, status: str) -> None:
    (out / f"daily_run_{DAY.isoformat()}.json").write_text(json.dumps({"status": status}), encoding="utf-8")


# ---------------------------------------------------------------------------
# 一天只寄一次
# ---------------------------------------------------------------------------

def test_whoever_claims_first_sends_and_the_other_sees_already(tmp_path: Path) -> None:
    runner = FakeRunner()
    first = bs.send(DAY, by="drain_end", recompose_first=True, out_dir=tmp_path, runner=runner, clock=_clock)
    second = bs.send(DAY, by="deadline", recompose_first=True, out_dir=tmp_path, runner=runner, clock=_clock)
    assert first["status"] == "sent" and second == {"status": "already", "by": "drain_end", "sent_status": "sent",
                                                    "problem": None}
    assert runner.kinds() == ["recompose", "materialize", "publish"]
    record, _ = bs.load(DAY, tmp_path)
    assert record["by"] == "drain_end" and record["status"] == "sent" and record["receipt"]["status"] == "sent"


def test_the_sent_one_writes_the_snapshot(tmp_path: Path) -> None:
    """明天的「較昨天」比的是你收到的那一份：寄出去的那一次重組才帶 --write-snapshot。"""
    runner = FakeRunner()
    bs.send(DAY, by="drain_end", recompose_first=True, out_dir=tmp_path, runner=runner, clock=_clock)
    recompose = runner.calls[0]
    assert "--write-snapshot" in recompose and "--brief-out" in recompose
    assert str(tmp_path / f"brief_{DAY.isoformat()}.md") in recompose


def test_force_resends_for_manual_use_only(tmp_path: Path) -> None:
    runner = FakeRunner()
    bs.send(DAY, by="daily", recompose_first=False, out_dir=tmp_path, runner=runner, clock=_clock)
    again = bs.send(DAY, by="manual", recompose_first=False, out_dir=tmp_path, runner=runner, clock=_clock, force=True)
    assert again["status"] == "sent" and runner.kinds() == ["publish", "publish"]
    assert bs.load(DAY, tmp_path)[0]["forced"] is True


@pytest.mark.parametrize("receipt, fail", [
    ({"status": "delivery_failed", "error_code": "http_500"}, set()),   # publisher 失敗時 exit 0，只有回執說得出來
    (None, {"publish"}),
])
def test_a_failed_publish_is_recorded_as_failed(tmp_path: Path, receipt, fail) -> None:
    runner = FakeRunner(receipt=receipt, fail=fail)
    out = bs.send(DAY, by="daily", recompose_first=False, out_dir=tmp_path, runner=runner, clock=_clock)
    assert out["status"] == "failed" and bs.load(DAY, tmp_path)[0]["status"] == "failed"


def test_publish_goes_through_the_one_outbound_script_with_the_summary_line(tmp_path: Path) -> None:
    (tmp_path / f"heartbeat_{DAY.isoformat()}.summary.txt").write_text("Daily 2026-12-11｜球在你 3\n第二行\n",
                                                                      encoding="utf-8")
    runner = FakeRunner()
    bs.send(DAY, by="daily", recompose_first=False, out_dir=tmp_path, runner=runner, clock=_clock)
    argv = runner.calls[0]
    assert argv[3].endswith("publish_daily_brief.py")
    assert argv[argv.index("--summary") + 1] == "Daily 2026-12-11｜球在你 3"


# ---------------------------------------------------------------------------
# 三個入口
# ---------------------------------------------------------------------------

def test_daily_defers_to_the_drain_when_it_was_triggered(tmp_path: Path) -> None:
    _put_trigger(tmp_path, "triggered")
    runner = FakeRunner()
    out = bs.daily_entry(DAY, out_dir=tmp_path, runner=runner, clock=_clock)
    assert out["status"] == "deferred" and "照寄" in out["reason"]
    assert runner.calls == [] and bs.load(DAY, tmp_path) == (None, None)


@pytest.mark.parametrize("trigger", [None, "not_triggered", "failed"])
def test_daily_sends_what_it_just_composed_when_no_drain_runs(tmp_path: Path, trigger) -> None:
    if trigger:
        _put_trigger(tmp_path, trigger)
    runner = FakeRunner()
    out = bs.daily_entry(DAY, out_dir=tmp_path, runner=runner, clock=_clock)
    assert out["status"] == "sent" and runner.kinds() == ["publish"], "⑱／⑱b 剛做過，不重組"


def test_daily_does_not_send_twice(tmp_path: Path) -> None:
    runner = FakeRunner()
    bs.send(DAY, by="drain_end", recompose_first=False, out_dir=tmp_path, runner=runner, clock=_clock)
    assert bs.daily_entry(DAY, out_dir=tmp_path, runner=runner, clock=_clock)["status"] == "already"
    assert runner.kinds() == ["publish"]


def test_drain_end_after_the_deadline_only_refreshes_the_app(tmp_path: Path) -> None:
    """照寄那一則先走了：drain 收尾只重組（不寫快照）＋重物化每日頁，Discord 不寄第二則。"""
    runner = FakeRunner()
    bs.send(DAY, by="deadline", recompose_first=True, out_dir=tmp_path, runner=runner, clock=_clock)
    out = bs.after_drain(DAY, out_dir=tmp_path, runner=runner, clock=_clock, sleep=lambda _s: None)
    assert out["status"] == "app_refreshed" and out["sent_by"] == "deadline"
    assert runner.kinds() == ["recompose", "materialize", "publish", "recompose", "materialize"]
    assert "--write-snapshot" not in runner.calls[3]
    assert bs.load(DAY, tmp_path)[0]["refreshed"][0]["by"] == "drain_end"


def test_drain_end_waits_for_daily_to_finish_before_composing(tmp_path: Path) -> None:
    """drain 一開跑就被 guard 擋下的那天，daily 的 ⑱ 可能還在組——兩邊同時寫同一份短版，寄出去的可能是半份。"""
    _put_daily(tmp_path, "running")
    naps: list[float] = []

    def sleep(seconds):
        naps.append(seconds)
        if len(naps) == 3:
            _put_daily(tmp_path, "completed")

    runner = FakeRunner()
    out = bs.after_drain(DAY, out_dir=tmp_path, runner=runner, clock=_clock, sleep=sleep)
    assert len(naps) == 3 and out["status"] == "sent"


def test_deadline_yields_to_a_daily_that_is_still_running(tmp_path: Path) -> None:
    """開機晚了、daily 補跑的那天：照寄先搶到「一天一次」，寄出去的會是半份，⑲ 又不再寄真的那一份。"""
    _put_daily(tmp_path, "running")
    runner = FakeRunner()
    assert bs.deadline_entry(DAY, out_dir=tmp_path, runner=runner, clock=_clock)["status"] == "yielded"
    assert runner.calls == []
    _put_daily(tmp_path, "completed")
    assert bs.deadline_entry(DAY, out_dir=tmp_path, runner=runner, clock=_clock)["status"] == "sent"
    assert runner.kinds() == ["recompose", "materialize", "publish"]


def test_a_failed_recompose_still_sends_what_is_on_hand(tmp_path: Path) -> None:
    runner = FakeRunner(fail={"recompose"})
    out = bs.deadline_entry(DAY, out_dir=tmp_path, runner=runner, clock=_clock)
    assert out["status"] == "sent" and runner.kinds() == ["recompose", "materialize", "publish"]
    assert bs.load(DAY, tmp_path)[0]["steps"][0]["ok"] is False


# ---------------------------------------------------------------------------
# 開 session 時說得出來
# ---------------------------------------------------------------------------

def _cfg_deadline(monkeypatch) -> None:
    from engine_b import routine_config

    real = routine_config.load_drain()
    monkeypatch.setattr(routine_config, "load_drain",
                        lambda *a, **k: {**real, "brief_deadline": (7, 30),
                                         "brief_deadline_task_name": "StockBotv2-BriefDeadline"})


def test_no_record_is_only_a_problem_after_the_deadline(tmp_path: Path, monkeypatch) -> None:
    _cfg_deadline(monkeypatch)
    early = datetime(2026, 12, 11, 7, 40, tzinfo=TPE)
    late = datetime(2026, 12, 11, 7, 55, tzinfo=TPE)
    assert bs.problem_line(DAY, now=early, out_dir=tmp_path) is None
    line = bs.problem_line(DAY, now=late, out_dir=tmp_path)
    assert "還沒寄" in line and "StockBotv2-BriefDeadline" in line


def test_failed_and_stuck_sends_are_said(tmp_path: Path) -> None:
    now = datetime(2026, 12, 11, 9, 0, tzinfo=TPE)
    bs.send(DAY, by="drain_end", recompose_first=False, out_dir=tmp_path,
            runner=FakeRunner(receipt={"status": "delivery_failed", "error_code": "http_500"}), clock=_clock)
    assert "沒寄出去" in bs.problem_line(DAY, now=now, out_dir=tmp_path)
    other = tmp_path / "other"
    bs.claim(DAY, by="deadline", at=_clock(), out_dir=other)
    assert "寄送中" in bs.problem_line(DAY, now=now, out_dir=other)


def test_session_hint_reads_the_send_record_on_a_deferred_day(tmp_path: Path, monkeypatch) -> None:
    """讓給 drain 的那天，daily 紀錄裡 ⑲ 是 ok／deferred——寄沒寄出去只在寄送紀錄裡，開 session 時要讀得到。"""
    from crons.routine_hint import daily_problem

    _cfg_deadline(monkeypatch)
    config = tmp_path / "daily_routine.json"
    config.write_text(json.dumps({"schedule": {"timezone": "Asia/Taipei", "daily_local_time": "05:10",
                                               "expected_duration_minutes": 80, "task_name": "StockBotv2-Daily"}}),
                      encoding="utf-8")
    (tmp_path / f"daily_run_{DAY.isoformat()}.json").write_text(json.dumps(
        {"status": "completed", "integrity_violation": None,
         "steps": [{"key": "18_heartbeat", "status": "ok"},
                   {"key": "19_publish", "status": "ok", "receipt": {"status": "deferred", "reason": "x"}}]}),
        encoding="utf-8")
    late = datetime(2026, 12, 11, 8, 30, tzinfo=TPE)
    assert "還沒寄" in daily_problem(now=late, config_path=config, run_dir=tmp_path)
    bs.send(DAY, by="drain_end", recompose_first=False, out_dir=tmp_path, runner=FakeRunner(), clock=_clock)
    assert daily_problem(now=late, config_path=config, run_dir=tmp_path) is None

"""10F 舊計時不改義，分拆工具間隔，核到實際命令和排程收據。"""
from datetime import date

import pytest

from crons import codex_drain_executor as executor, scheduled_drain as sd


DAY = date(2026, 12, 25)


def fixture_activity():
    now = 0
    timer = executor.Activity(lambda: now)

    def tool(at, start, kind, key, **extra):
        nonlocal now
        now = at
        timer.observe(dict(type="item.started" if start else "item.completed",
                           item=dict(type=kind, id=key, **extra)))

    now = 2
    timer.observe({"type": "turn.started"})
    tool(5, True, "tool_call", "x", tool="exec")
    tool(7, True, "command_execution", "c", command="python -m crons.focus edges CONFIDENTIAL")
    tool(8, True, "web_search", "w", query="CONFIDENTIAL")
    tool(9, False, "web_search", "w")
    tool(11, False, "command_execution", "c", exit_code=1, command="python -m crons.focus edges CONFIDENTIAL")
    tool(12, False, "tool_call", "x", tool="exec")
    tool(14, False, "agent_message", "a", text="CONFIDENTIAL")
    tool(17, True, "tool_call", "x2", tool="exec")
    tool(18, True, "tool_call", "o", tool="CONFIDENTIAL")
    tool(19, False, "tool_call", "x2", tool="exec")
    tool(20, False, "tool_call", "o", tool="CONFIDENTIAL")
    for i, suffix in enumerate(("OTHER", "CONFIDENTIAL", "CONFIDENTIAL")):
        cmd = f"python -m crons.focus edges {suffix}"
        tool(21 + i*2, True, "command_execution", str(i), command=cmd)
        tool(22 + i*2, False, "command_execution", str(i), command=cmd, exit_code=0)
    now = 28
    timer.observe({"type": "turn.completed"})
    now = 29
    return timer.report()


def test_nested_intervals_and_exact_retry(tmp_path):
    a = fixture_activity()
    assert a["seconds"] == {"unattributed": 22, "command": 6, "overlap": 1}
    assert a["gap_seconds"] == {"startup": 2, "shutdown": 1, "exec": 4,
                                "other_tool": 1, "outer_overlap": 1, "between": 13}
    assert sum(r["seconds"] for r in a["between_events"].values()) == 13
    assert a["between_events"]["exec(crons.focus edges) → agent_message"]["seconds"] == 2
    assert a["operations"]["crons.focus edges"] == {
        "seconds": 7, "count": 4, "failed": 1, "repeat_after_failure": 1}
    assert a["operations"]["web_search"]["seconds"] == 1
    assert "CONFIDENTIAL" not in str(a) and "OTHER" not in str(a)
    sd._save(sd.record_path("run", DAY, tmp_path), {"date": str(DAY), "activity": a})
    report = sd.timing_report(DAY, out_dir=tmp_path)
    assert "執行器內 4.0 秒" in report and "失敗 1，重試 1" in report


@pytest.mark.parametrize("broken", ["outer", "gap", "pair", "parts", "legacy", "day",
                                    "stream", "nan", "negative", "no_ops"])
def test_timing_no_guesses(tmp_path, broken):
    a = fixture_activity()
    if broken == "outer":
        a["outer_unmatched"] = 1
    elif broken == "gap":
        a["gap_seconds"]["exec"] += 1
    elif broken == "pair":
        a["between_events"].clear()
    elif broken == "parts":
        a["seconds"]["overlap"] = float("nan")
    elif broken == "nan":
        next(iter(a["between_events"].values()))["seconds"] = float("nan")
    elif broken == "negative":
        next(iter(a["operations"].values()))["seconds"] = -1
    elif broken == "no_ops":
        a["operations"].clear()
    elif broken == "legacy":
        a = {k: a[k] for k in ("seconds", "unmatched", "elapsed")}
    sd._save(sd.record_path("run", DAY, tmp_path), {"date": "other" if broken == "day" else str(DAY),
             "stream_issue": "invalid_json" if broken == "stream" else None, "activity": a})
    if broken == "legacy":
        assert "舊收據無分段" in sd.timing_report(DAY, out_dir=tmp_path)
    else:
        with pytest.raises(ValueError):
            sd.timing_report(DAY, out_dir=tmp_path)


def test_overlapping_search_cannot_disappear_from_breakdown(tmp_path):
    a = fixture_activity()
    run = dict(date=str(DAY), activity=a, searches=1, commands=[{}] * 4)
    path = sd.record_path("run", DAY, tmp_path)
    sd._save(path, run)
    assert "web_search" in sd.timing_report(DAY, out_dir=tmp_path)
    a["operations"].pop("web_search")
    sd._save(path, run)
    with pytest.raises(ValueError, match="網搜"):
        sd.timing_report(DAY, out_dir=tmp_path)


def test_open_or_unknown_wrapper_never_counts_as_successful_timing():
    ticks = iter([0, 1, 2, 3])
    a = executor.Activity(lambda: next(ticks))
    a.observe({"type": "item.started", "item": {"type": "tool_call", "tool": "exec", "id": "a"}})
    a.observe({"type": "item.completed", "item": {"type": "tool_call", "tool": "exec", "id": "b"}})
    result = a.report()
    assert result["outer_unmatched"] == 2 and result["unmatched"] == 0
    assert result["seconds"] == {"unattributed": 3}


def test_completion_alone_never_borrows_time_from_adjacent_events(tmp_path):
    ticks = iter([0, 2, 4, 5, 7])
    a = executor.Activity(lambda: next(ticks))
    a.observe({"type": "turn.started"})
    a.observe({"type": "item.completed", "item": {"type": "tool_call", "tool": "private", "id": "z"}})
    a.observe({"type": "turn.completed"})
    result = a.report()
    assert result["gap_seconds"] == {"startup": 2, "between": 3, "shutdown": 2}
    assert "private" not in str(result)
    sd._save(sd.record_path("run", DAY, tmp_path), {"date": str(DAY), "activity": result})
    assert "1 次外層工具只見完成" in sd.timing_report(DAY, out_dir=tmp_path)


def test_parallel_call_started_before_failure_is_not_a_retry():
    timer = executor.Activity(iter(range(10)).__next__)
    for key, code in (("a", None), ("b", None), ("a", 1), ("b", 0)):
        timer.observe({"type": "item.started" if code is None else "item.completed",
                       "item": {"type": "command_execution", "command": "python -m crons.focus edges X",
                                "id": key, "exit_code": code}})
    op = timer.report()["operations"]["crons.focus edges"]
    assert op["failed"] == 1 and op["repeat_after_failure"] == 0

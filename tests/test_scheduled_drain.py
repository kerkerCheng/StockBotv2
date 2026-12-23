"""排程 drain（B 試跑，2026-12-06 使用者同意）：daily ⑳ 觸發 → Windows 工作 → `claude -p`（auto）→ 心跳一行。

事發（2026-12-06）：A 試跑的排程是互動 session 裡的 CronCreate，只活在那個 Claude 行程的記憶體裡；行程結束、Windows
更新重開機後無聲消失——「跳過」與「沒觸發」都不推播，兩者同形（L13），使用者問了才知道。

驗收寫成「每一種失敗都有自己的一句話、權限面不寬於互動視窗」，不是「函式回得出 dict」。
"""
from __future__ import annotations

import json
import sys
import time
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from crons import scheduled_drain as sd
from engine_b import routine_config
from engine_b.writer_lock import DRAIN_OWNER, INTERACTIVE_OWNER, acquire, holder

TPE = ZoneInfo("Asia/Taipei")


def _cfg(**overrides):
    cfg = {"configured": True, "enabled": True, "task_name": "StockBotv2-Drain", "cutoff": (9, 0),
           "trial_from_date": date(2026, 12, 7), "trial_until_date": date(2026, 12, 13),
           "claude_path_resolved": Path("C:/x/claude.exe"), "claude_model": "opus", "claude_effort": "xhigh",
           "timeout_minutes": 300}
    cfg.update(overrides)
    return cfg


@pytest.fixture(autouse=True)
def _no_real_ledger(monkeypatch):
    """收尾那一刻的結帳要當場組待做清單（讀真的帳、約 11 秒）——本檔一律換成假的（Phase 9E Step 9E.1）。"""
    from engine_b import todo_ledger as tl

    rows = [tl.LedgerCount(r.key, r.label, 2 if r.key == "todo.semantic" else 0) for r in tl.LEDGER]
    monkeypatch.setattr(sd, "collect_round_ledger", lambda moment: rows)
    return rows


# ---------------------------------------------------------------------------
# 權限面：不寬於互動視窗
# ---------------------------------------------------------------------------

def test_argv_is_auto_mode_and_has_no_forbidden_flag() -> None:
    argv = sd.claude_argv(_cfg())
    assert argv[1:] == ["-p", "--permission-mode", "auto", "--model", "opus", "--effort", "xhigh",
                        "--output-format", "stream-json", "--verbose"]
    for bad in sd.FORBIDDEN_ARGS:
        assert bad not in argv, bad
    assert sd.PROMPT not in argv, "prompt 走 stdin，不進 argv"


def test_child_env_marks_owner_and_drops_claude_session_vars() -> None:
    env = sd.child_env({"PATH": "p", "EDINET_API_KEY": "k", "CLAUDECODE": "1", "CLAUDE_PID": "9",
                        "CLAUDE_CODE_SESSION_ID": "s", "CLAUDE_CODE_MESSAGING_TOKEN": "t"})
    assert env == {"PATH": "p", "EDINET_API_KEY": "k", sd.OWNER_ENV: DRAIN_OWNER}


def test_owner_env_name_is_the_one_writer_guard_reads() -> None:
    from scripts import writer_guard

    assert sd.OWNER_ENV == writer_guard.OWNER_ENV
    assert DRAIN_OWNER in writer_guard.SESSION_OWNERS


# ---------------------------------------------------------------------------
# config
# ---------------------------------------------------------------------------

def _write_config(tmp_path: Path, drain) -> Path:
    payload = json.loads((routine_config.DEFAULT_CONFIG).read_text(encoding="utf-8"))
    if drain is None:
        payload.pop("drain", None)
    else:
        payload["drain"] = drain
    path = tmp_path / "daily_routine.json"
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


GOOD = {"enabled": True, "task_name": "StockBotv2-Drain", "trigger_cutoff_local": "09:00",
        "trial_from": "2026-12-07", "trial_until": "2026-12-13", "claude_path": None, "claude_model": "opus",
        "claude_effort": "xhigh", "timeout_minutes": 300, "execution_time_limit_minutes": 330,
        "wrap_up_local": "07:20", "brief_deadline_local": "07:30", "brief_deadline_task_name": "StockBotv2-BriefDeadline"}


def test_missing_section_means_off(tmp_path: Path) -> None:
    assert routine_config.load_drain(_write_config(tmp_path, None)) == {"configured": False, "enabled": False}


@pytest.mark.parametrize("bad", [
    {"enabled": "yes"}, {"task_name": " "}, {"trigger_cutoff_local": "9:00"}, {"trial_until": None},
    {"trial_from": "2026-12-14"}, {"claude_effort": None}, {"timeout_minutes": 10}, {"timeout_minutes": 300.5},
    {"execution_time_limit_minutes": 305}, {"claude_path": ""},
    # 短版跟著 drain 走（2026-12-10）：三欄成組必填，收工要早於照寄，照寄的工作不得和 drain 同名
    {"wrap_up_local": None}, {"brief_deadline_local": "7:30"}, {"wrap_up_local": "07:30"},
    {"brief_deadline_task_name": ""}, {"brief_deadline_task_name": "StockBotv2-Drain"},
])
def test_bad_values_fail_closed(tmp_path: Path, bad) -> None:
    with pytest.raises(ValueError):
        routine_config.load_drain(_write_config(tmp_path, {**GOOD, **bad}))


def test_real_config_is_a_bounded_trial() -> None:
    cfg = routine_config.load_drain()
    assert cfg["configured"] is True
    assert cfg["trial_until_date"] >= cfg["trial_from_date"]
    assert cfg["execution_time_limit_minutes"] >= cfg["timeout_minutes"] + 10


PARK = {"enabled": True, "globs": ["library/raw/*.txt"], "idle_minutes": 60}


def test_real_config_parks_only_new_excerpts() -> None:
    """停放放寬的是一道 guard，範圍只到資料支持的那一格：12-08 擋掉整輪的是 `library/raw/` 底下四個新節錄。
    要加範圍就要同時改這一條——那是一次 sandbox impact review，不是順手多寫一列。"""
    assert routine_config.load_drain()["park_untracked"] == PARK


def test_park_section_is_optional_and_off_when_missing(tmp_path: Path) -> None:
    assert routine_config.load_drain(_write_config(tmp_path, GOOD)).get("park_untracked") is None
    cfg = routine_config.load_drain(_write_config(tmp_path, {**GOOD, "park_untracked": PARK}))
    assert cfg["park_untracked"] == PARK


@pytest.mark.parametrize("bad", [
    [], {"enabled": "yes"}, {"globs": []}, {"globs": "library/raw/*.txt"}, {"idle_minutes": 5},
    {"idle_minutes": 60.0}, {"idle_minutes": True},
    {"globs": ["scripts/*.py"]}, {"globs": ["config/*.json"]},      # 程式與設定不停放
    {"globs": ["*.txt"]}, {"globs": ["library/*/x.txt"]},           # 要有字面目錄；目錄不收萬用字元
    {"globs": ["library/raw/**/*.txt"]}, {"globs": ["../x/*.txt"]}, {"globs": ["/abs/*.txt"]},
    {"globs": ["library\\raw\\*.txt"]}, {"globs": ["library/raw/a.txt"]},
])
def test_bad_park_values_fail_closed(tmp_path: Path, bad) -> None:
    park = bad if isinstance(bad, list) else {**PARK, **bad}
    with pytest.raises(ValueError):
        routine_config.load_drain(_write_config(tmp_path, {**GOOD, "park_untracked": park}))


# ---------------------------------------------------------------------------
# trigger（daily ⑳）
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("cfg, moment, words", [
    (_cfg(configured=False, enabled=False), datetime(2026, 12, 8, 6, 50, tzinfo=TPE), "關閉"),
    (_cfg(enabled=False), datetime(2026, 12, 8, 6, 50, tzinfo=TPE), "enabled=false"),
    (_cfg(), datetime(2026, 12, 6, 6, 50, tzinfo=TPE), "還沒開始"),
    (_cfg(), datetime(2026, 12, 14, 6, 50, tzinfo=TPE), "試跑已到期"),
    (_cfg(), datetime(2026, 12, 8, 9, 0, tzinfo=TPE), "截止 09:00"),
])
def test_trigger_writes_why_it_did_not_start(tmp_path: Path, cfg, moment, words) -> None:
    calls = []
    record = sd.trigger(now=moment, out_dir=tmp_path, load=lambda: cfg,
                        run_task=lambda name: calls.append(name) or (True, ""))
    assert calls == []
    assert record["status"] == "not_triggered" and words in record["reason"]
    saved = json.loads(sd.record_path("trigger", moment.date(), tmp_path).read_text(encoding="utf-8"))
    assert saved == record


def test_trigger_starts_the_task_inside_the_window(tmp_path: Path) -> None:
    calls = []
    record = sd.trigger(now=datetime(2026, 12, 8, 6, 52, tzinfo=TPE), out_dir=tmp_path, load=_cfg,
                        run_task=lambda name: calls.append(name) or (True, "SUCCESS"))
    assert calls == ["StockBotv2-Drain"]
    assert record["status"] == "triggered" and record["reason"] is None


def test_trigger_failure_is_recorded(tmp_path: Path) -> None:
    record = sd.trigger(now=datetime(2026, 12, 8, 6, 52, tzinfo=TPE), out_dir=tmp_path, load=_cfg,
                        run_task=lambda name: (False, "ERROR: The system cannot find the file specified."))
    assert record["status"] == "failed" and "schtasks /Run 失敗" in record["reason"]


def test_trigger_runs_exactly_schtasks_run(monkeypatch) -> None:
    """⑳ 的程式唯一的外部動作：`schtasks /Run /TN <task>`（daily 的禁用檢查只為這一條豁免）。"""
    seen = []

    class _Done:
        returncode, stdout, stderr = 0, "SUCCESS", ""

    monkeypatch.setattr(sd.subprocess, "run", lambda argv, **kw: seen.append(argv) or _Done())
    assert sd._schtasks_run("StockBotv2-Drain") == (True, "SUCCESS")
    assert seen == [["schtasks", "/Run", "/TN", "StockBotv2-Drain"]]


# ---------------------------------------------------------------------------
# run（Windows 工作的入口）
# ---------------------------------------------------------------------------

DONE_TEXT = "……收尾摘要……\n\n**drain 完成：待你決定 2（本輪新 1）｜`1030 go`**"


def _outcome(text: str = DONE_TEXT, **extra):
    return {"exit": 0, "timed_out": False, "violation": None, "events": 42,
            "init": {"session_id": "s1", "model": "opus", "permissionMode": "auto", "cwd": "C:/repo"},
            "result": {"type": "result", "subtype": "success", "is_error": False, "result": text, "num_turns": 77,
                       "total_cost_usd": 12.3}, **extra}


def _fake_git(heads):
    it = iter(heads)

    def git(*args):
        if args[0] == "rev-parse":
            return next(it)
        if args[0] == "rev-list":
            return "3"
        return ""
    return git


def _clock(*moments):
    it = iter(moments)
    last = [None]

    def now():
        last[0] = next(it, last[0])
        return last[0]
    return now


def test_run_skips_without_calling_the_model_when_the_guard_says_no(tmp_path: Path) -> None:
    lock = tmp_path / "lock.json"
    called = []
    record = sd.run(out_dir=tmp_path, now=_clock(datetime(2026, 12, 8, 6, 52, tzinfo=TPE)), load=_cfg,
                    guard=lambda minutes, env: {"safe": False, "reasons": ["writer lock 由 'interactive' 持有中"]},
                    runner=lambda *a, **k: called.append(1), git=_fake_git(["a"]), lock_path=lock)
    assert called == []
    assert record["status"] == "skipped" and "interactive" in record["reason"]
    assert not lock.exists()
    assert record["executor"] == "claude" and record["usage"] is None
    assert record["model"] is record["session_id"] is record["error"] is None


@pytest.mark.parametrize("failure", ["none", "timeout", "git"])
def test_drain_receipt_survives_failure_without_inventing_usage(tmp_path, failure):
    outcome = _outcome(timed_out=failure == "timeout")
    outcome["result"]["usage"] = {"input_tokens": 0, "output_tokens": 7, "cache_read_input_tokens": 12,
                                  "cache_creation_input_tokens": False, "extra": "private"}
    sd.run(out_dir=tmp_path, now=_clock(datetime(2026, 12, 8, 6, 52, tzinfo=TPE)), load=_cfg,
           guard=lambda *a: {"safe": True}, runner=lambda *a, **k: outcome,
           git=_fake_git(["a"] if failure == "git" else ["a", "b"]), lock_path=tmp_path / "lock")
    saved = json.loads(sd.record_path("run", date(2026, 12, 8), tmp_path).read_text(encoding="utf8"))
    assert saved["executor"] == "claude" and saved["configured_effort"] == "xhigh"
    assert saved["configured_model"] == "opus" and saved["model"] == saved["init"]["model"]
    assert saved["session_id"] == "s1" and saved["cost_usd"] == 12.3
    assert saved["usage"] == {"input_tokens": 0, "output_tokens": 7, "cache_read_input_tokens": 12}
    assert bool(saved["error"]) == (failure != "none")
    assert saved["status"] == {"none": "ok", "git": "failed", "timeout": "timeout"}[failure]


def test_run_ok_records_the_closing_line_and_releases_the_lock(tmp_path: Path, monkeypatch) -> None:
    lock = tmp_path / "lock.json"
    seen = {}
    collect = sd.collect_round_ledger

    def checked_collect(moment):
        seen["closing_lease"] = holder(lock)["lease_id"]
        return collect(moment)

    monkeypatch.setattr(sd, "collect_round_ledger", checked_collect)

    def runner(argv, *, prompt, env, stderr_path, timeout_minutes):
        seen["lock_owner"] = holder(lock)["owner"]
        seen["running_lease"] = holder(lock)["lease_id"]
        seen["env_owner"] = env[sd.OWNER_ENV]
        seen["argv"] = argv
        return _outcome(stream_turns=80, tool_calls=211)

    record = sd.run(out_dir=tmp_path, now=_clock(datetime(2026, 12, 8, 6, 52, tzinfo=TPE),
                                                 datetime(2026, 12, 8, 9, 31, tzinfo=TPE)),
                    load=_cfg, guard=lambda minutes, env: {"safe": True, "reasons": [], "owner": DRAIN_OWNER},
                    runner=runner, git=_fake_git(["a", "b"]), lock_path=lock)
    assert seen["lock_owner"] == DRAIN_OWNER, "跑模型的那段時間，鎖在排程 drain 的身分手上"
    assert seen["env_owner"] == DRAIN_OWNER
    assert record["status"] == "ok"
    assert record["done_line"] == "drain 完成：待你決定 2（本輪新 1）｜`1030 go`", "粗體剝掉、行內碼照留"
    assert record["commits"] == 3 and record["init"]["session_id"] == "s1"
    assert not lock.exists(), "跑完放鎖"
    saved = json.loads(sd.record_path("run", date(2026, 12, 8), tmp_path).read_text(encoding="utf-8"))
    assert saved["status"] == "ok"
    assert seen["running_lease"] == seen["closing_lease"] == saved["writer_lock"]["lease_id"]
    assert saved["writer_lock"]["released"] is True and saved["error"] is None
    assert (saved["stream_turns"], saved["tool_calls"]) == (80, 211)        # 9E.2 第 5 點：只記
    # 一輪的結帳（Phase 9E Step 9E.1）：收尾那一刻還沒到終局的格；沒有收工時刻設定、沒逾時＝原因沒記到（不猜）
    assert saved["by"] == "scheduled" and saved["stopped_why"] is None
    assert saved["round_left"] == [{"key": "todo.semantic", "label": "未檢", "count": 2, "oldest_days": None}]


@pytest.mark.parametrize("status,reason,hour,why", [
    ("ok", None, 7, "time"),                    # 過了收工時刻（07:00）才收尾
    ("ok", None, 6, None),                      # 沒到收工時刻：原因沒記到，不猜
    ("timeout", "超過 300 分鐘", 6, "time"),
    ("failed", "error_during_execution：Claude AI usage limit reached", 6, "quota"),
    ("failed", "沒有 result 事件（exit 1）", 6, "error"),
    ("capability_violation", "init permissionMode=default", 6, "error"),
])
def test_stop_reason_comes_from_the_run_status(status, reason, hour, why) -> None:
    moment = datetime(2026, 12, 11, hour, 20, tzinfo=TPE)
    assert sd.stop_reason(status, reason, finished=moment, cfg=_cfg(wrap_up=(7, 0))) == why


@pytest.mark.parametrize("line,parsed", [
    ("停下原因：time", "time"),
    ("**停下原因：`quota`**", "quota"),
    ("停下原因：額度用完（舊版）", "quota"),
    ("停下原因：用量限制或研究品質下降，收尾紀錄未區分", "quota"),
    ("停下原因：收工時刻到", "time"),
    ("停下原因：時間到（07:20 到了，七檔重寫留給下一輪）", "time"),   # 12-11 那一輪實際寫的白話
    ("停下原因：清完", "clear"),
    ("停下原因：timeout", "timeout"),                                   # 認不得：照記原文、不猜成 time
    ("停下的原因：時間到，不是做完。", None),                             # 不是那一行（12-11 的散文）
])
def test_the_round_reports_why_it_stopped_on_its_own_line(line, parsed) -> None:
    """Phase 9E Step 9E.3：12-11 那一輪收尾寫「時間到」卻早於收工時刻（06:57 < 07:20），入口推不出來——改由它自報一行。"""
    assert sd.reported_stop(f"……摘要……\n{line}\ndrain 完成：待你決定 0（本輪新 0）｜沒有要你批的") == parsed


@pytest.mark.parametrize("reported,hour,why", [
    ("time", 6, "early"),         # 06:57 收尾卻自報收工時刻到＝自己預測做不完而停（12-15 改；不再印成收工時刻到）
    ("time", 7, "time"),          # 07:57 過了收工時刻：自報照收
    ("quota", 6, "quota"),
    ("clear", 7, None),           # 自報清完：結帳不空時照樣「原因沒記到」，不推成收工時刻
    ("timeout", 7, "time"),       # 認不得的自報不採用，照舊推
    (None, 6, None),
])
def test_a_finished_round_takes_its_own_reported_reason_first(reported, hour, why) -> None:
    moment = datetime(2026, 12, 11, hour, 57, tzinfo=TPE)
    assert sd.stop_reason("ok", None, finished=moment, cfg=_cfg(wrap_up=(7, 20)), reported=reported) == why


def test_a_failed_run_keeps_its_status_reason_whatever_it_reported() -> None:
    moment = datetime(2026, 12, 11, 6, 57, tzinfo=TPE)
    assert sd.stop_reason("timeout", "x", finished=moment, cfg=_cfg(), reported="clear") == "time"
    assert sd.stop_reason("failed", "沒有 result 事件", finished=moment, cfg=_cfg(), reported="time") == "error"


def test_run_records_the_reported_reason_and_uses_it(tmp_path: Path) -> None:
    lock = tmp_path / "lock.json"
    text = "……收尾摘要……\n停下原因：time\n**drain 完成：待你決定 2（本輪新 1）｜`1030 go`**"
    sd.run(out_dir=tmp_path, now=_clock(datetime(2026, 12, 11, 6, 1, tzinfo=TPE), datetime(2026, 12, 11, 6, 57, tzinfo=TPE)),
           load=_cfg, guard=lambda minutes, env: {"safe": True, "reasons": [], "owner": DRAIN_OWNER},
           runner=lambda *a, **k: _outcome(text), git=_fake_git(["a", "b"]), lock_path=lock)
    saved = json.loads(sd.record_path("run", date(2026, 12, 11), tmp_path).read_text(encoding="utf-8"))
    assert saved["stop_reported"] == "time" and saved["stopped_why"] == "time"
    assert saved["done_line"].startswith("drain 完成"), "最後一行的格式不變，入口照舊解析它"


def test_focus_report_precedes_closing_lines_and_survives_tail_truncation(tmp_path):
    lines = ["關注批次｜run｜1", "關注｜AXTI｜未完成｜-｜-｜-｜缺原文｜供應未核｜查買方", "觀察已檢｜A"]
    answer = "\n".join([*lines, "其他工作" * 500, "停下原因：time", DONE_TEXT.splitlines()[-1]])
    assert "crons.focus packet" in sd.PROMPT and "skills/detective/SKILL.md" in sd.PROMPT
    record = sd.run(out_dir=tmp_path, now=_clock(datetime(2026, 12, 8, 6, 52, tzinfo=TPE)), load=_cfg,
                    guard=lambda *a: {"safe": True}, runner=lambda *a, **k: _outcome(answer),
                    git=_fake_git(["a", "b"]), lock_path=tmp_path / "lock")
    assert record["status"] == "ok" and record["stop_reported"] == "time"
    assert record["focus"] == lines and "AXTI" not in record["result_tail"]


def test_the_prompt_asks_for_the_stop_line_before_the_last_line() -> None:
    assert sd.STOP_PREFIX in sd.PROMPT and "close-round" in sd.PROMPT
    assert sd.PROMPT.index(sd.STOP_PREFIX) < sd.PROMPT.index("回覆的最後一行單獨寫")


def test_round_fields_never_writes_a_fake_clean_round(monkeypatch) -> None:
    """待做清單組不出來：記 round_left=None 與原因，不寫一份假的「清完了」（INV-3）。"""
    moment = datetime(2026, 12, 11, 7, 20, tzinfo=TPE)
    monkeypatch.setattr(sd, "collect_round_ledger", lambda m: None)
    assert sd.round_fields("ok", None, finished=moment, cfg=_cfg()) == {
        "by": "scheduled", "stopped_why": None, "round_left": None, "round_problem": "待做清單組不出來"}

    def boom(m):
        raise RuntimeError("neo4j down")
    monkeypatch.setattr(sd, "collect_round_ledger", boom)
    assert sd.round_fields("timeout", "x", finished=moment, cfg=_cfg())["round_problem"].startswith("RuntimeError")


def _run_rec(tmp_path: Path, day: date, **payload) -> None:
    sd._save(sd.record_path("run", day, tmp_path), {"date": day.isoformat(), **payload})


def test_round_inputs_says_today_did_not_run_and_two_days_without_a_finished_round(tmp_path: Path) -> None:
    cfg = lambda: _cfg(brief_deadline=(7, 30))  # noqa: E731
    _run_rec(tmp_path, date(2026, 12, 9), status="ok", started_at="2026-12-09T05:30:00+08:00",
             finished_at="2026-12-09T07:00:00+08:00", round_left=[{"label": "未檢", "count": 2}])
    _run_rec(tmp_path, date(2026, 12, 10), status="skipped", started_at="2026-12-10T05:52:00+08:00",
             finished_at="2026-12-10T05:52:00+08:00", reason="working tree 不乾淨",
             guard={"reason_codes": ["dirty"], "dirty": [" M x.py"]})
    got = sd.round_inputs(today=date(2026, 12, 10), now=datetime(2026, 12, 10, 9, 0, tzinfo=TPE), out_dir=tmp_path, load=cfg)
    assert got["missed_today"].startswith("跳過") and got["missed_two_days"] is True
    assert got["record"]["finished_at"].startswith("2026-12-09")
    # 清晨還沒到照寄時刻：今天不算、不叫人；只看昨天與前天
    early = sd.round_inputs(today=date(2026, 12, 11), now=datetime(2026, 12, 11, 3, 0, tzinfo=TPE), out_dir=tmp_path,
                            load=cfg)
    assert early["missed_today"] is None and early["missed_two_days"] is True
    # 照寄時刻過了、今天一份紀錄都沒有＝說出來
    late = sd.round_inputs(today=date(2026, 12, 12), now=datetime(2026, 12, 12, 8, 0, tzinfo=TPE), out_dir=tmp_path,
                           load=cfg)
    assert "還沒有排程 drain 的紀錄" in late["missed_today"]
    # 跑完而且清完的那一天就不是「連兩天沒跑完」；舊格式（沒記沒清完的）照算跑完
    _run_rec(tmp_path, date(2026, 12, 11), status="ok", started_at="2026-12-11T05:30:00+08:00",
             finished_at="2026-12-11T07:10:00+08:00")
    assert sd.round_inputs(today=date(2026, 12, 11), now=datetime(2026, 12, 11, 9, 0, tzinfo=TPE), out_dir=tmp_path,
                           load=cfg)["missed_two_days"] is False
    off = sd.round_inputs(today=date(2026, 12, 10), out_dir=tmp_path, load=lambda: _cfg(enabled=False))
    assert off["missed_today"] is None and off["missed_two_days"] is False


def test_run_steps_aside_when_another_writer_took_the_lock(tmp_path: Path) -> None:
    lock = tmp_path / "lock.json"
    acquire(INTERACTIVE_OWNER, ttl_minutes=30, purpose="你在別的視窗", path=lock)
    record = sd.run(out_dir=tmp_path, now=_clock(datetime(2026, 12, 8, 6, 52, tzinfo=TPE)), load=_cfg,
                    guard=lambda minutes, env: {"safe": True, "reasons": []},
                    runner=lambda *a, **k: pytest.fail("不得叫模型"), git=_fake_git(["a"]), lock_path=lock)
    assert record["status"] == "skipped" and "interactive" in record["reason"]
    assert holder(lock)["owner"] == INTERACTIVE_OWNER, "別人的鎖不動"


def test_run_records_an_exception_and_still_releases_the_lock(tmp_path: Path) -> None:
    lock = tmp_path / "lock.json"

    def boom(*a, **k):
        raise sd.RunnerNotStarted("claude.exe 不見了")

    record = sd.run(out_dir=tmp_path, now=_clock(datetime(2026, 12, 8, 6, 52, tzinfo=TPE)), load=_cfg,
                    guard=lambda minutes, env: {"safe": True, "reasons": []}, runner=boom,
                    git=_fake_git(["a"]), lock_path=lock)
    assert record["status"] == "failed" and "claude.exe 不見了" in record["reason"]
    assert not lock.exists()


def test_release_failure_preserves_the_model_receipt_and_records_an_error(tmp_path, monkeypatch):
    from engine_b import writer_lock as wl
    monkeypatch.setattr(wl, "release", lambda *a, **kw: False)
    sd.run(out_dir=tmp_path, now=_clock(datetime(2026, 12, 8, 6, 52, tzinfo=TPE)), load=_cfg,
           guard=lambda *a: {"safe": True}, runner=lambda *a, **kw: _outcome(),
           git=_fake_git(["a", "b"]), lock_path=tmp_path / "lock.json")
    saved = json.loads(sd.record_path("run", date(2026, 12, 8), tmp_path).read_text(encoding="utf-8"))
    assert saved["status"] == "failed" and saved["writer_lock"]["released"] is False
    assert saved["session_id"] == "s1" and saved["error"] == saved["reason"] and saved["error"]


def test_missing_termination_tool_after_launch_does_not_unlock(tmp_path, monkeypatch):
    import io
    import subprocess
    lock = tmp_path / "lock.json"

    class Alive:
        pid = 123
        stdout = io.BytesIO()
        stdin = io.BytesIO()
        killed = False

        def kill(self):
            self.killed = True  # 只能終止 CLI，子程序狀態未知。

        def wait(self, timeout):
            if self.killed:
                return 1
            raise subprocess.TimeoutExpired("fixture", timeout)

    def missing(pid):
        assert pid == Alive.pid
        raise FileNotFoundError("taskkill.exe")
    monkeypatch.setattr(sd.subprocess, "Popen", lambda *a, **kw: Alive())
    record = sd.run(out_dir=tmp_path, now=_clock(datetime(2026, 12, 8, 6, 52, tzinfo=TPE)), load=_cfg,
                    guard=lambda minutes, env: {"safe": True},
                    runner=lambda *a, **kw: sd.stream_claude(*a, kill=missing, **kw),
                    git=_fake_git(["a", "b"]), lock_path=lock)
    assert "taskkill.exe" in record["reason"]
    assert record["writer_lock"]["released"] is False and holder(lock)["quarantined"]


@pytest.mark.parametrize("extra", [{"exit": None}, {"stream_open": True}, {"tree_kill_failed": True, "timed_out": True}])
def test_uncertain_child_exit_quarantines_until_recovery(tmp_path, extra):
    from engine_b import writer_lock as wl
    lock = tmp_path / "lock.json"
    record = sd.run(out_dir=tmp_path, now=_clock(datetime(2026, 12, 8, 6, 52, tzinfo=TPE)), load=_cfg,
                    guard=lambda minutes, env: {"safe": True, "reasons": []},
                    runner=lambda *a, **k: _outcome(**extra), git=_fake_git(["a"]), lock_path=lock)
    assert record["status"] == "failed" and record["writer_lock"]["recovery_required"]
    saved = json.loads(sd.record_path("run", date(2026, 12, 8), tmp_path).read_text(encoding="utf-8"))
    assert saved["session_id"] == "s1" and saved["error"] == record["reason"]
    assert saved["writer_lock"]["released"] is False
    assert wl.holder(lock)["quarantined"] == "child_exit_unknown"
    with pytest.raises(wl.WriterLockHeld):
        wl.acquire("interactive", path=lock)


# --- 停放的新檔（2026-12-09）：guard 放行的是「不碰它們照跑」，入口負責說清楚與事後核對 ---

PARKED = "library/raw/a_excerpt.txt"
DIRTY_GUARD = {"safe": False, "owner": DRAIN_OWNER, "reason_codes": ["dirty_tree"],
               "reasons": ["working tree 不乾淨——另一個 writer 可能正在進行中，或上一輪沒收乾淨"], "parked": [],
               "dirty": {"count": 55, "tracked": 48, "untracked": 7, "newest_change": "2026-12-06T23:40:11+08:00",
                         "sample": [" M AGENTS.md", " M webapp/app.js"]},
               "park_refused": "有 48 個已追蹤的檔被改動（例 AGENTS.md），寫到一半的程式或文件不能繞過"}


def _parked_git(*, status: str = "", tracked: str = "", log: str = ""):
    heads = iter(["a", "b"])

    def git(*args):
        if args[0] == "rev-parse":
            return next(heads)
        if args[0] == "rev-list":
            return "1"
        if args[0] == "status":
            assert "-uall" in args, "停放的檔要一個一個比，沒被追蹤的目錄不能收成一列"
            return status
        if args[0] == "ls-files":
            return tracked
        if args[0] == "log":
            assert args[2] == "a..b" and args[-1] == PARKED
            return log
        return ""
    return git


def _run_parked(tmp_path: Path, *, runner, git):
    (tmp_path / "library" / "raw").mkdir(parents=True)
    (tmp_path / PARKED).write_text("原文節錄\n", encoding="utf-8")
    return sd.run(out_dir=tmp_path / "out", now=_clock(datetime(2026, 12, 8, 6, 12, tzinfo=TPE)), load=_cfg,
                  guard=lambda minutes, env: {"safe": True, "reasons": [], "reason_codes": [], "owner": DRAIN_OWNER,
                                              "parked": [PARKED], "dirty": {"count": 1}, "park_refused": None},
                  runner=runner, git=git, lock_path=tmp_path / "lock.json", root=tmp_path)


def test_skip_record_keeps_which_files_were_uncommitted(tmp_path: Path) -> None:
    """事發（12-07、12-08）：兩次跳過的紀錄只有「working tree 不乾淨」一句，回頭只能從逐字稿拼出是哪些檔。"""
    record = sd.run(out_dir=tmp_path, now=_clock(datetime(2026, 12, 7, 6, 17, tzinfo=TPE)), load=_cfg,
                    guard=lambda minutes, env: dict(DIRTY_GUARD),
                    runner=lambda *a, **k: pytest.fail("不得叫模型"), git=_fake_git(["a"]),
                    lock_path=tmp_path / "lock.json")
    assert record["status"] == "skipped"
    assert record["guard"]["dirty"]["tracked"] == 48 and record["guard"]["reason_codes"] == ["dirty_tree"]
    line = sd.describe_day(date(2026, 12, 7), out_dir=tmp_path)
    assert line == ("跳過（06:17）：55 個檔沒 commit（最後改動 12-06 23:40）——"
                    "有 48 個已追蹤的檔被改動（例 AGENTS.md），寫到一半的程式或文件不能繞過")


def test_run_without_parked_files_sends_the_plain_prompt(tmp_path: Path) -> None:
    seen = {}

    def runner(argv, *, prompt, env, stderr_path, timeout_minutes):
        seen["prompt"] = prompt
        return _outcome()

    record = sd.run(out_dir=tmp_path, now=_clock(datetime(2026, 12, 8, 6, 52, tzinfo=TPE)), load=_cfg,
                    guard=lambda minutes, env: {"safe": True, "reasons": []}, runner=runner,
                    git=_fake_git(["a", "b"]), lock_path=tmp_path / "lock.json")
    assert seen["prompt"] == sd.PROMPT and record["parked"] is None


def test_parked_files_are_named_in_the_prompt_and_left_alone(tmp_path: Path) -> None:
    """12-08 那一種：只有上一個 session 留下的新節錄——照跑、不碰；它們還在 status 裡，但不算這一輪沒收乾淨。"""
    seen = {}

    def runner(argv, *, prompt, env, stderr_path, timeout_minutes):
        seen["prompt"] = prompt
        return _outcome()

    record = _run_parked(tmp_path, runner=runner,
                         git=_parked_git(status=f"?? {PARKED}\n M docs/research-log.md"))
    assert seen["prompt"].startswith(sd.PROMPT) and PARKED in seen["prompt"]
    for words in ("不改", "不刪", "不 `git add`", "不 commit", "git add -A"):
        assert words in seen["prompt"], words
    assert record["status"] == "ok"
    assert record["parked"] == {"paths": [PARKED], "changed": [], "tracked": [], "commits": []}
    assert record["dirty_after"] == [" M docs/research-log.md"], "停放的檔不算沒收乾淨；這一輪自己留下的照算"
    line = sd.describe_day(date(2026, 12, 8), out_dir=tmp_path / "out")
    assert "上一個 session 停放的 1 個新檔沒碰" in line and "工作目錄沒收乾淨" in line


@pytest.mark.parametrize("touch", ["rewrite", "delete"])
def test_a_changed_parked_file_is_said_out_loud(tmp_path: Path, touch) -> None:
    """放行與收緊同時發生：prompt 那一句靠模型遵守，所以跑完由程式核對內容雜湊。"""
    def runner(argv, *, prompt, env, stderr_path, timeout_minutes):
        if touch == "rewrite":
            (tmp_path / PARKED).write_text("被改過\n", encoding="utf-8")
        else:
            (tmp_path / PARKED).unlink()
        return _outcome()

    record = _run_parked(tmp_path, runner=runner, git=_parked_git())
    assert record["parked"]["changed"] == [PARKED] and record["parked"]["tracked"] == []
    assert "**上一個 session 停放的檔被改或被刪**（1 個" in sd.describe_day(date(2026, 12, 8), out_dir=tmp_path / "out")


@pytest.mark.parametrize("log, words", [
    # 12-08 真的發生過的順序：你 07:09 回來續工，那個 session 07:11 自己把節錄 commit 了——drain 若那時正在跑，
    # 程式分不出是誰收的（同一個 git 使用者），所以印收它們的那個 commit，不替任何一邊下結論。
    ("8666a312 做深 1815.TWO（外勤）：富喬財報四份節錄\n", "被收進 git（8666a312 做深 1815.TWO（外勤）：富喬財報四份節錄）"),
    ("", "被收進 git（只 git add、還沒 commit）"),
])
def test_a_parked_file_that_got_committed_names_the_commit(tmp_path: Path, log, words) -> None:
    record = _run_parked(tmp_path, runner=lambda *a, **k: _outcome(),
                         git=_parked_git(tracked=PARKED + "\0", log=log))
    assert record["parked"]["tracked"] == [PARKED] and record["parked"]["changed"] == []
    line = sd.describe_day(date(2026, 12, 8), out_dir=tmp_path / "out")
    assert words in line and "是你那邊的 session 收的就沒事" in line and "沒碰" not in line


def test_park_note_caps_the_list() -> None:
    paths = [f"library/raw/f{n:02d}.txt" for n in range(sd.PARK_NOTE_MAX + 3)]
    note = sd.park_note(paths)
    assert paths[sd.PARK_NOTE_MAX - 1] in note and paths[sd.PARK_NOTE_MAX] not in note
    assert f"等共 {len(paths)} 個" in note


@pytest.mark.parametrize("outcome, status, words", [
    (_outcome("……\n排程喚醒跳過：working tree 不乾淨"), "skipped", "working tree 不乾淨"),
    (_outcome("做完了但忘了收尾那一行"), "ok", "沒有「drain 完成」"),
    ({**_outcome(), "result": {"subtype": "error_max_turns", "is_error": True, "result": "x"}}, "failed",
     "error_max_turns"),
    ({**_outcome(), "result": None, "exit": 1}, "failed", "沒有 result 事件"),
    ({**_outcome(), "timed_out": True}, "timeout", "超過 300 分鐘"),
    ({**_outcome(), "violation": "init 的 permissionMode 是 'bypassPermissions'"}, "capability_violation",
     "bypassPermissions"),
])
def test_classify_gives_each_failure_its_own_words(outcome, status, words) -> None:
    verdict = sd.classify(outcome, timeout_minutes=300)
    assert verdict["status"] == status
    assert words in (verdict.get("reason") or "")


# ---------------------------------------------------------------------------
# stream_claude：真的開一個行程（假的 claude），證明 prompt 送得到、權限模式不對會被殺
# ---------------------------------------------------------------------------

FAKE_CLAUDE = r'''
import json, sys, time
mode = sys.argv[1]
prompt = sys.stdin.buffer.read().decode("utf-8")
print(json.dumps({"type": "system", "subtype": "init", "session_id": "fake", "model": "opus",
                  "permissionMode": mode, "cwd": "."}), flush=True)
if mode != "auto":
    time.sleep(60)
# 9E.2：兩個回合（m1 分兩個事件送）、三次工具呼叫（t1 在兩個事件裡重複出現）
for msg in ({"id": "m1", "content": [{"type": "text", "text": "a"}, {"type": "tool_use", "id": "t1"}]},
            {"id": "m1", "content": [{"type": "tool_use", "id": "t1"}, {"type": "tool_use", "id": "t2"}]},
            {"id": "m2", "content": [{"type": "tool_use", "id": "t3"}]}):
    print(json.dumps({"type": "assistant", "message": msg}), flush=True)
print(json.dumps({"type": "result", "subtype": "success", "is_error": False,
                  "result": "收到 " + str(len(prompt)) + " 字\ndrain 完成：待你決定 0（本輪新 0）｜沒有要你批的"}), flush=True)
'''


def _fake(tmp_path: Path) -> Path:
    script = tmp_path / "fake_claude.py"
    script.write_text(FAKE_CLAUDE, encoding="utf-8")
    return script


def test_stream_delivers_the_prompt_and_reads_the_result(tmp_path: Path) -> None:
    out = sd.stream_claude([sys.executable, str(_fake(tmp_path)), "auto"], prompt=sd.PROMPT, env=sd.child_env(),
                           stderr_path=tmp_path / "err.txt", timeout_minutes=1, cwd=tmp_path)
    assert out["violation"] is None and out["timed_out"] is False and out["exit"] == 0
    assert f"收到 {len(sd.PROMPT)} 字" in out["result"]["result"], "中文 prompt 由 stdin 完整送到"
    assert sd.classify(out, timeout_minutes=1)["status"] == "ok"
    # 9E.2 第 5 點：回合數與工具呼叫次數照 id 去重（同一則訊息分兩個事件送不重算）
    assert (out["stream_turns"], out["tool_calls"]) == (2, 3)


def test_denied_taskkill_still_stops_own_cli_and_reports_unconfirmed_children(tmp_path):
    started = time.monotonic()
    out = sd.stream_claude([sys.executable, str(_fake(tmp_path)), "wrong"], prompt="x",
                           env=sd.child_env(), stderr_path=tmp_path / "err.txt", timeout_minutes=1,
                           cwd=tmp_path, kill=lambda pid: False)
    assert time.monotonic() - started < 30 and out["exit"] != 0 and not out["result"]
    verdict = sd.classify(out, timeout_minutes=1)
    assert verdict["status"] == "capability_violation" and "無法確認" in verdict["reason"]


def test_stream_kills_a_run_whose_permission_mode_is_not_auto(tmp_path: Path) -> None:
    started = time.monotonic()
    out = sd.stream_claude([sys.executable, str(_fake(tmp_path)), "bypassPermissions"], prompt="x",
                           env=sd.child_env(), stderr_path=tmp_path / "err.txt", timeout_minutes=1, cwd=tmp_path)
    assert time.monotonic() - started < 30, "看到 init 就殺，不等它跑完"
    assert "bypassPermissions" in out["violation"]
    assert out["result"] is None
    assert sd.classify(out, timeout_minutes=1)["status"] == "capability_violation"


# ---------------------------------------------------------------------------
# 心跳那一行
# ---------------------------------------------------------------------------

def _put(tmp_path: Path, kind: str, day: date, payload) -> None:
    path = sd.record_path(kind, day, tmp_path)
    path.write_text(payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False),
                    encoding="utf-8")


TODAY = date(2026, 12, 9)
YESTERDAY = date(2026, 12, 8)
#: 短版組的時刻：drain 收尾或照寄（2026-12-10 起短版跟著 drain 走，那一行講**今天**這一輪）
NOW = datetime(2026, 12, 9, 7, 31, tzinfo=TPE)


@pytest.mark.parametrize("kind, payload, now, words", [
    ("run", {"status": "ok", "started_at": "2026-12-09T05:56:00+08:00", "finished_at": "2026-12-09T07:12:00+08:00",
             "stopped_why": "error", "done_line": "drain 完成：待你決定 1（本輪新 0）"},
     NOW, "今天 **研究出錯，未完成** 05:56–07:12"),
    # 收尾那一行只取「待你決定」那一截（批次行就是短版最後一行，同一件事只印一次），後面接花費
    ("run", {"status": "ok", "started_at": "2026-12-09T05:56:00+08:00", "finished_at": "2026-12-09T07:12:00+08:00",
             "commits": 3, "done_line": "drain 完成：待你決定 2（本輪新 1）｜`1030 go`", "cost_usd": 22.7},
     NOW, "今天 跑完 05:56–07:12（3 個 commit）：待你決定 2（本輪新 1）｜23 美元"),
    ("run", {"status": "ok", "started_at": "2026-12-09T05:56:00+08:00", "finished_at": "2026-12-09T07:12:00+08:00",
             "done_line": None, "dirty_after": [" M a.py"]}, NOW, "工作目錄沒收乾淨"),
    ("run", {"status": "skipped", "started_at": "2026-12-09T05:56:00+08:00", "reason": "working tree 不乾淨"},
     NOW, "今天 跳過（05:56）：working tree 不乾淨"),
    # 12-08 那一種在停放關著時：四個新檔、沒有已追蹤的改動——印理由；沒有理由（舊版 guard）就舉一個檔
    ("run", {"status": "skipped", "started_at": "2026-12-09T05:56:00+08:00", "reason": "working tree 不乾淨",
             "guard": {"reason_codes": ["dirty_tree"], "reasons": ["working tree 不乾淨"],
                       "dirty": {"count": 4, "tracked": 0, "untracked": 4,
                                 "newest_change": "2026-12-07T21:12:05+08:00",
                                 "sample": ["?? library/raw/mops_1815_excerpt.txt"]},
                       "park_refused": "停放沒開（config 的 drain.park_untracked）"}},
     NOW, "今天 跳過（05:56）：4 個檔沒 commit（最後改動 12-07 21:12）——停放沒開"),
    ("run", {"status": "skipped", "started_at": "2026-12-09T05:56:00+08:00", "reason": "x",
             "guard": {"reason_codes": ["dirty_tree", "lock_held"], "reasons": ["working tree 不乾淨", "鎖在別人手上"],
                       "dirty": {"count": 2, "sample": [" M a.py", "?? b.txt"]}, "park_refused": None}},
     NOW, "今天 跳過（05:56）：2 個檔沒 commit，例 a.py；鎖在別人手上"),
    # 照寄時刻 drain 還在時限內：照實寫還在跑；過了時限（300＋15 分）還停在 running＝行程沒了
    ("run", {"status": "running", "started_at": "2026-12-09T05:56:00+08:00"}, NOW,
     "今天 05:56 開跑、**還在跑**（跑完 APP 每日頁會更新；Discord 不再寄第二則）"),
    ("run", {"status": "running", "started_at": "2026-12-09T05:56:00+08:00"},
     datetime(2026, 12, 9, 11, 12, tzinfo=TPE), "**沒收尾**"),
    ("run", {"status": "timeout", "started_at": "2026-12-09T05:56:00+08:00", "reason": "超過 300 分鐘"}, NOW,
     "**逾時**"),
    ("run", "{壞掉", NOW, "執行紀錄讀不到"),
    ("trigger", {"status": "not_triggered", "reason": "daily 09:12 才走到這一步"}, NOW, "今天 沒觸發：daily 09:12"),
    # 觸發後幾分鐘內（daily ⑱ 緊接在 ⑰b 之後組短版）還沒有執行紀錄是正常的；過了才是 Windows 工作沒起來
    ("trigger", {"status": "triggered", "task_name": "StockBotv2-Drain", "at": "2026-12-09T05:55:30+08:00"},
     datetime(2026, 12, 9, 5, 58, tzinfo=TPE), "今天 05:55 觸發了、還沒開跑"),
    ("trigger", {"status": "triggered", "task_name": "StockBotv2-Drain", "at": "2026-12-09T05:55:30+08:00"}, NOW,
     "觸發了但沒有執行紀錄"),
    ("trigger", {"status": "failed", "reason": "schtasks /Run 失敗：x"}, NOW, "觸發失敗"),
])
def test_status_line_says_what_happened_today(tmp_path: Path, kind, payload, now, words) -> None:
    _put(tmp_path, kind, TODAY, payload)
    line = sd.status_line(today=TODAY, out_dir=tmp_path, load=_cfg, now=now)
    assert line.startswith("排程 drain（試跑到 12-13）｜今天 ")
    assert words in line


def test_yesterday_is_named_as_the_last_run_not_as_today(tmp_path: Path) -> None:
    """讀②（2026-12-10）：06:15 組的短版印「昨天 跑完 06:15–08:39」，使用者 07:00 讀成今天的。今天還沒有紀錄時，
    上一輪要寫出是哪一天、而且先說今天還沒有。"""
    _put(tmp_path, "run", YESTERDAY, {"status": "ok", "started_at": "2026-12-08T06:15:00+08:00",
                                      "finished_at": "2026-12-08T08:39:00+08:00", "done_line": "drain 完成：待你決定 3"})
    line = sd.status_line(today=TODAY, out_dir=tmp_path, load=_cfg, now=NOW)
    assert "｜今天還沒有紀錄｜上一輪（12-08）跑完 06:15–08:39：待你決定 3" in line


def test_trial_span_is_only_printed_near_its_end(tmp_path: Path) -> None:
    """每天都一樣的字不印在人讀的那一面：試跑期只在到期前一週內出現。"""
    _put(tmp_path, "trigger", TODAY, {"status": "not_triggered", "reason": "x"})
    far = sd.status_line(today=TODAY, out_dir=tmp_path, load=lambda: _cfg(trial_until_date=date(2027, 1, 10)), now=NOW)
    assert far.startswith("排程 drain｜今天 沒觸發")


def test_no_record_at_all_is_a_warning_inside_the_trial(tmp_path: Path) -> None:
    assert "**今天和前 2 天都沒有紀錄**" in sd.status_line(today=TODAY, out_dir=tmp_path, load=_cfg, now=NOW)


def test_no_record_on_the_first_day_or_before_the_trial_is_not_a_warning(tmp_path: Path) -> None:
    first = sd.status_line(today=date(2026, 12, 7), out_dir=tmp_path, load=_cfg, now=NOW)
    assert "試跑今天開始，今天還沒有紀錄" in first and "**" not in first
    before = sd.status_line(today=date(2026, 12, 6), out_dir=tmp_path, load=_cfg, now=NOW)
    assert "試跑還沒開始" in before and "**" not in before


def test_wrap_up_time_is_told_to_the_drain_and_only_when_configured() -> None:
    """收工時刻只是告知（不殺行程）；config 沒有那兩格就不加這一段。"""
    note = sd.wrap_up_note(_cfg(wrap_up=(7, 20), brief_deadline=(7, 30)))
    assert "收工時刻 07:20" in note and "最晚 07:30 照寄" in note and "now_local" in note
    assert "收工時刻之前不以「剩的時間做不完下一項」停" in note        # 12-15：skill 有這句、prompt 沒帶，第二次提早停
    assert sd.wrap_up_note(_cfg()) == ""


def test_a_self_reported_time_before_wrap_up_is_recorded_as_early() -> None:
    """2026-12-15 實例：06:44 自判「佳宸、辛耘做不完」停開新項、06:53 收尾，自報 time；收工時刻 07:20。"""
    moment = datetime(2026, 12, 15, 6, 53, tzinfo=TPE)
    assert sd.stop_reason("ok", None, finished=moment, cfg=_cfg(wrap_up=(7, 20)), reported="time") == "early"
    assert sd.stop_reason("ok", None, finished=moment, cfg=_cfg(), reported="time") == "time"   # 沒設收工時刻：照收
    assert sd.reported_stop("停下原因：early\ndrain 完成：待你決定 0（本輪新 0）｜沒有要你批的") == "early"


def test_run_hands_every_outcome_to_the_brief_sender(tmp_path: Path) -> None:
    """跑完、跳過、失敗都交給寄送（短版跟著 drain 走）；寄送結果補進執行紀錄；沒接寄送（測試、手動）就不寄。"""
    seen: list[date] = []

    def sender(day):
        seen.append(day)
        return {"status": "sent", "by": "drain_end", "steps": [{"step": "publish"}]}

    record = sd.run(out_dir=tmp_path, now=_clock(datetime(2026, 12, 9, 5, 56, tzinfo=TPE)), load=_cfg,
                    guard=lambda *_a: {"safe": False, "reasons": ["working tree 不乾淨"]}, send_brief=sender)
    assert record["status"] == "skipped" and seen == [date(2026, 12, 9)]
    assert record["brief"] == {"status": "sent", "by": "drain_end"}
    saved = json.loads(sd.record_path("run", date(2026, 12, 9), tmp_path).read_text(encoding="utf-8"))
    assert saved["brief"]["status"] == "sent"

    def broken(_day):
        raise RuntimeError("boom")

    record = sd.run(out_dir=tmp_path, now=_clock(datetime(2026, 12, 9, 5, 56, tzinfo=TPE)), load=_cfg,
                    guard=lambda *_a: {"safe": False, "reasons": ["x"]}, send_brief=broken)
    assert record["status"] == "skipped" and record["brief"]["status"] == "error"


def test_expired_trial_keeps_asking_for_a_review(tmp_path: Path) -> None:
    """到期的提醒會自己出現（取代 A 試跑時另排的一次性提醒——那個也隨行程消失了）。"""
    _put(tmp_path, "trigger", date(2026, 12, 19), {"status": "not_triggered", "reason": "試跑已到期（2026-12-13）"})
    line = sd.status_line(today=date(2026, 12, 20), out_dir=tmp_path, load=_cfg)
    assert "試跑已到期，等你回顧" in line


def test_off_prints_nothing(tmp_path: Path) -> None:
    assert sd.status_line(today=TODAY, out_dir=tmp_path, load=lambda: _cfg(enabled=False)) is None
    assert sd.status_line(today=TODAY, out_dir=tmp_path, load=lambda: {"configured": False}) is None


def test_unreadable_config_is_said_not_hidden(tmp_path: Path) -> None:
    def broken():
        raise ValueError("drain.enabled 必須是 true 或 false")

    assert "設定讀不到" in sd.status_line(today=TODAY, out_dir=tmp_path, load=broken)


# ---------------------------------------------------------------------------
# Windows 工作的註冊（scripts/register_drain_task.py）
# ---------------------------------------------------------------------------

def test_registered_task_has_no_trigger_and_is_compared_in_minutes() -> None:
    """沒有時間觸發（只由 daily ⑳ 啟動）；時限比分鐘數——Windows 會把 PT330M 讀回成 PT5H30M（12-06 第一次 --apply 撞到）。"""
    from scripts import register_drain_task as reg

    cfg = {"task_name": "StockBotv2-Drain", "execution_time_limit_minutes": 330}
    xml = reg.build_task_xml(cfg, user="HOST\\me")
    parsed = reg.parse_task_xml(xml)
    assert reg.diff_fields(reg.expected_fields(cfg), parsed) == []
    assert parsed["triggers"] == 0 and parsed["logon_type"] == "InteractiveToken"
    assert parsed["command"].endswith("pythonw.exe") and parsed["arguments"] == r"crons\scheduled_drain.py run"
    assert reg.parse_task_xml(xml.replace("PT330M", "PT5H30M"))["execution_time_limit_minutes"] == 330


def test_brief_deadline_task_fires_daily_at_config_time_and_never_catches_up() -> None:
    """照寄的工作（2026-12-10，Phase 9C Step 9C.5）：每天 drain.brief_deadline_local 一次、跑 brief_send deadline；
    `StartWhenAvailable=false`——開機晚了那天 daily 會補跑、由它自己寄，照寄補跑會先搶到一天一次、寄出半份。
    讀回只比時刻（StartBoundary 的日期跟著註冊那天變）；已過今天的時刻就從明天起。"""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from scripts import register_drain_task as reg

    tz = ZoneInfo("Asia/Taipei")
    cfg = {"task_name": "StockBotv2-Drain", "execution_time_limit_minutes": 330, "brief_deadline": (7, 30),
           "brief_deadline_task_name": "StockBotv2-BriefDeadline"}
    xml = reg.build_deadline_xml(cfg, user="HOST\\me", now=datetime(2026, 12, 10, 7, 29, tzinfo=tz))
    parsed = reg.parse_task_xml(xml)
    assert reg.diff_fields(reg.expected_deadline_fields(cfg), parsed) == []
    assert parsed["triggers"] == 1 and parsed["start_time"] == "07:30"
    assert parsed["arguments"] == r"crons\brief_send.py deadline" and parsed["command"].endswith("pythonw.exe")
    assert "<StartWhenAvailable>false</StartWhenAvailable>" in xml and "\\StockBotv2-BriefDeadline<" in xml
    assert "2026-12-10T07:30:00" in xml
    later = reg.build_deadline_xml(cfg, user="HOST\\me", now=datetime(2026, 12, 10, 7, 31, tzinfo=tz))
    assert "2026-12-11T07:30:00" in later
    # 讀回時刻不同（有人在工作排程器手改成 08:00）→ 比對抓得到
    assert reg.diff_fields(reg.expected_deadline_fields(cfg), reg.parse_task_xml(xml.replace("T07:30:00", "T08:00:00")))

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
        "claude_effort": "xhigh", "timeout_minutes": 300, "execution_time_limit_minutes": 330}


def test_missing_section_means_off(tmp_path: Path) -> None:
    assert routine_config.load_drain(_write_config(tmp_path, None)) == {"configured": False, "enabled": False}


@pytest.mark.parametrize("bad", [
    {"enabled": "yes"}, {"task_name": " "}, {"trigger_cutoff_local": "9:00"}, {"trial_until": None},
    {"trial_from": "2026-12-14"}, {"claude_effort": None}, {"timeout_minutes": 10}, {"timeout_minutes": 300.5},
    {"execution_time_limit_minutes": 305}, {"claude_path": ""},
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


def test_run_ok_records_the_closing_line_and_releases_the_lock(tmp_path: Path) -> None:
    lock = tmp_path / "lock.json"
    seen = {}

    def runner(argv, *, prompt, env, stderr_path, timeout_minutes):
        seen["lock_owner"] = holder(lock)["owner"]
        seen["env_owner"] = env[sd.OWNER_ENV]
        seen["argv"] = argv
        return _outcome()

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
        raise RuntimeError("claude.exe 不見了")

    record = sd.run(out_dir=tmp_path, now=_clock(datetime(2026, 12, 8, 6, 52, tzinfo=TPE)), load=_cfg,
                    guard=lambda minutes, env: {"safe": True, "reasons": []}, runner=boom,
                    git=_fake_git(["a"]), lock_path=lock)
    assert record["status"] == "failed" and "claude.exe 不見了" in record["reason"]
    assert not lock.exists()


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


@pytest.mark.parametrize("kind, payload, words", [
    ("run", {"status": "ok", "started_at": "2026-12-08T06:52:00+08:00", "finished_at": "2026-12-08T09:31:00+08:00",
             "commits": 3, "done_line": "drain 完成：待你決定 2（本輪新 1）｜`1030 go`"},
     "昨天 跑完 06:52–09:31（3 個 commit）：待你決定 2（本輪新 1）｜`1030 go`"),
    ("run", {"status": "ok", "started_at": "2026-12-08T06:52:00+08:00", "finished_at": "2026-12-08T09:31:00+08:00",
             "done_line": None, "dirty_after": [" M a.py"]}, "工作目錄沒收乾淨"),
    ("run", {"status": "skipped", "started_at": "2026-12-08T06:52:00+08:00", "reason": "working tree 不乾淨"},
     "昨天 跳過（06:52）：working tree 不乾淨"),
    # 12-08 那一種在停放關著時：四個新檔、沒有已追蹤的改動——印理由；沒有理由（舊版 guard）就舉一個檔
    ("run", {"status": "skipped", "started_at": "2026-12-08T06:12:00+08:00", "reason": "working tree 不乾淨",
             "guard": {"reason_codes": ["dirty_tree"], "reasons": ["working tree 不乾淨"],
                       "dirty": {"count": 4, "tracked": 0, "untracked": 4,
                                 "newest_change": "2026-12-07T21:12:05+08:00",
                                 "sample": ["?? library/raw/mops_1815_excerpt.txt"]},
                       "park_refused": "停放沒開（config 的 drain.park_untracked）"}},
     "昨天 跳過（06:12）：4 個檔沒 commit（最後改動 12-07 21:12）——停放沒開"),
    ("run", {"status": "skipped", "started_at": "2026-12-08T06:12:00+08:00", "reason": "x",
             "guard": {"reason_codes": ["dirty_tree", "lock_held"], "reasons": ["working tree 不乾淨", "鎖在別人手上"],
                       "dirty": {"count": 2, "sample": [" M a.py", "?? b.txt"]}, "park_refused": None}},
     "昨天 跳過（06:12）：2 個檔沒 commit，例 a.py；鎖在別人手上"),
    ("run", {"status": "running", "started_at": "2026-12-08T06:52:00+08:00"}, "沒收尾"),
    ("run", {"status": "timeout", "started_at": "2026-12-08T06:52:00+08:00", "reason": "超過 300 分鐘"}, "**逾時**"),
    ("run", "{壞掉", "執行紀錄讀不到"),
    ("trigger", {"status": "not_triggered", "reason": "daily 09:12 才走到這一步"}, "昨天 沒觸發：daily 09:12"),
    ("trigger", {"status": "triggered", "task_name": "StockBotv2-Drain"}, "觸發了但沒有執行紀錄"),
    ("trigger", {"status": "failed", "reason": "schtasks /Run 失敗：x"}, "觸發失敗"),
])
def test_status_line_says_what_happened_yesterday(tmp_path: Path, kind, payload, words) -> None:
    _put(tmp_path, kind, YESTERDAY, payload)
    line = sd.status_line(today=TODAY, out_dir=tmp_path, load=_cfg)
    assert line.startswith("排程 drain（試跑 12-07～12-13）｜")
    assert words in line


def test_no_record_at_all_is_a_warning_inside_the_trial(tmp_path: Path) -> None:
    assert "**沒有任何紀錄**" in sd.status_line(today=TODAY, out_dir=tmp_path, load=_cfg)


def test_no_record_before_the_trial_is_not_a_warning(tmp_path: Path) -> None:
    line = sd.status_line(today=date(2026, 12, 7), out_dir=tmp_path, load=_cfg)
    assert "試跑還沒開始" in line and "**" not in line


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

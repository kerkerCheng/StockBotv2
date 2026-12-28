"""原生 CLI 與排程整合驗收。假行程、獨立帳本，不啟動模型或實際寄送。"""
import hashlib
import io
import json
import runpy
import subprocess
import threading
from datetime import datetime
from pathlib import Path

import pytest

from crons import codex_drain_executor as ce, scheduled_drain as sd
from engine_b import routine_config, writer_lock as wl

DONE = "停下原因：清完\ndrain 完成：待你決定 0（本輪新 0）｜沒有要你批的"


def test_command_receipt_excludes_git_message():
    assert ce._label("git commit -m confidential") == "shell"
    assert ce._label(r"& '.venv\Scripts\python.exe' -X utf8 -m engine_b.cli counts") == "engine_b.cli counts"


@pytest.mark.parametrize("event, expected", [
    ({"type": "error", "message": "You've hit your usage limit. private-data"}, "quota"),
    ({"type": "turn.failed", "error": {"code": "usage_limit_reached", "message": "private-data"}}, "quota"),
    ({"type": "error", "message": "rate limit exceeded: private-data"}, "error"),
    ({"type": "error", "message": "429 private-data"}, "error"),
    ({"type": "error", "message": "private-data: quota, no usage limit reached"}, "error"),
    ({"type": "error", "message": {"code": "usage_limit_reached"}}, "error"),
])
def test_codex_error_evidence(event, expected):
    receipt = ce.Receipt("test")
    receipt.observe(event)
    # 先拒收後的緩衝事件不能改寫第一個原因。
    receipt.observe({"type": "turn.failed", "error": {"code": "usage_limit_reached"}})
    packet = receipt.finish(1, token="never")
    verdict = sd.classify(packet, timeout_minutes=1)
    assert verdict["status"] == "failed"
    assert "private-data" not in str((packet, verdict))
    assert sd.stop_reason("failed", verdict["reason"], finished=datetime.now(), cfg={}) == expected


@pytest.mark.parametrize("change", [
    dict(stream_turns=0), dict(stream_turns=True), dict(exit=False), dict(exit=1),
    dict(stream_issue="turn.failed"), dict(guard_issue="output"), dict(executor="claude"),
    dict(reason=sd._USAGE_LIMIT),
])
def test_failed_drain_does_not_infer_two_signals_from_an_exit_code(tmp_path, change):
    day = datetime(2026, 12, 28).date()
    run = dict(status="failed", started_at="2026-12-28T05:53:15+08:00", reason=sd._UNKNOWN_STREAM,
               executor="codex", stream_turns=1, exit=0, stream_issue="error")
    run.update(change)
    sd.record_path("run", day, tmp_path).write_text(json.dumps(run), encoding="utf8")
    line = sd.describe_day(day, out_dir=tmp_path)
    assert run["reason"] in line and "同時收到錯誤" not in line and "補查" not in line


def test_failed_drain_shows_unfinished_files_without_paths(tmp_path):
    at = datetime(2026, 12, 23, 6, 14, tzinfo=sd._tz())
    path = sd.record_path("run", at.date(), tmp_path)
    path.write_text(json.dumps(dict(status="failed", started_at=at.isoformat(),
                                   reason="codex_error：error", dirty_after=["?? private-data"])), encoding="utf8")
    shown = sd.describe_day(at.date(), out_dir=tmp_path)
    assert "原因未明" in shown and "收尾時" in shown and "1 個檔" in shown
    assert "private-data" not in shown and "用量已達上限" not in shown


def test_executor_uses_native_approval_and_no_tool_proxy(monkeypatch, tmp_path):
    monkeypatch.setattr(ce.cli, "app_binary", lambda: "fixture")
    env = sd.child_env({"USERPROFILE": "C:/test", "SECRET": "private", wl.FINALIZE_ENV: "final"})
    with pytest.raises(wl.WriterOwnerRefused):
        ce.invocation(tmp_path, env)
    env[wl.BORROW_ENV] = "borrow"
    argv, child = ce.invocation(tmp_path, env)
    assert argv[:5] == ["fixture", "exec", "--cd", str(tmp_path), "--approve-for-me"]
    assert {"--ignore-user-config", "--strict-config", "--ephemeral", "--json", 'windows.sandbox="unelevated"'} <= set(argv)
    assert argv[-1] == "-" and not any("danger" in a or a == "--trust" or "borrow" in a for a in argv)
    assert not {"shell_tool", "unified_exec", "multi_agent", "app-server", "--add-dir"} & set(argv)
    assert child[wl.OWNER_ENV] == wl.DRAIN_OWNER and child[wl.BORROW_ENV] == "borrow"
    assert "private" not in child.values() and wl.FINALIZE_ENV not in child
    assert not (sd.ROOT / "crons/drain_permissions.py").exists()


def test_codex_config_needs_no_claude(tmp_path):
    data = json.loads(routine_config.DEFAULT_CONFIG.read_text(encoding="utf8"))
    data["drain"] = {k: v for k, v in data["drain"].items() if not k.startswith("claude_")}
    data["drain"]["executor"] = "codex"
    path = tmp_path / "config.json"
    path.write_text(json.dumps(data), encoding="utf8")
    assert routine_config.load_drain(path)["claude_path_resolved"] is None


@pytest.mark.parametrize("case", ["valid", "variable", "wrong_lease", "missing_guard", "malformed"])
def test_check_early_and_match_lease(case):
    receipt = ce.Receipt("test")
    for event in stream(case, "other" if case == "wrong_lease" else "test"):
        item = event.get("item", {})
        if "writer_guard" in item.get("command", ""):
            if case == "variable":
                item["command"] = r"& $py scripts\writer_guard.py check"
            if case == "malformed":
                item["aggregated_output"] = "{}"
        receipt.observe(event)
        if receipt.refused:
            break
    if case == "valid":
        assert receipt.guard_seen and not receipt.refused
    else:
        assert receipt.refused and not receipt.completed and not receipt.guard_seen
        assert receipt.error == ("wrong_writer_lease" if case == "wrong_lease" else "missing_writer_check")


@pytest.mark.parametrize("command", [
    r"$py = '.venv\Scripts\python.exe'; & $py -m engine_b.cli drain --limit 12",
    "python -m engine_b.cli counts; python -m engine_b.cli --help",
    "python -m engine_b.cli drain; python scripts/writer_guard.py check",
    "python scripts/writer_guard.py check | Out-String",
    "python scripts/writer_guard.py check; Get-Date",
])
@pytest.mark.parametrize("kind", ["item.started", "item.completed"])
def test_late_check_cannot_rescue_unknown_or_mixed_command(command, kind):
    receipt = ce.Receipt("test")
    for event in stream("ok"):
        if "writer_guard.py" in event.get("item", {}).get("command", ""):
            receipt.observe({"type": kind, "item": {"type": "command_execution", "command": command}})
            assert receipt.refused
        receipt.observe(event)
    assert receipt.finish(0, token="never")["result"]["result"] == "missing_writer_check"


def test_windows_wrapper_accepts_only_guard():
    shell = r'''"C:\WINDOWS\System32\WindowsPowerShell\v1.0\powershell.exe" -Command "& '.venv\Scripts\python.exe' scripts/writer_guard.py check"'''
    assert ce._guard_only(shell)
    assert not ce._guard_only(shell[:-1] + '; python -m engine_b.cli counts"')


# 由 12/22 本機 Codex 命令收據縮寫路徑，保留 -Command 的引號與反斜線。
PWSH = r'"C:\\Program Files\\WindowsApps\\Codex\\native\\powershell\\pwsh.exe" -Command '
OLD_CHECK = r"& '.venv\\Scripts\\python.exe' scripts/writer_guard.py check"
NEW_CHECK = "& '.venv/Scripts/python.exe' scripts/writer_guard.py check"


def test_guard_before_skill_read_and_same_plain_and_wrapped_command():
    assert sd.PROMPT.index(NEW_CHECK) < sd.PROMPT.index("skills/research-drain")
    assert ce._guard_only(NEW_CHECK) and ce._guard_only(PWSH + '"' + NEW_CHECK + '"')


@pytest.mark.parametrize("command", [OLD_CHECK, NEW_CHECK, OLD_CHECK.replace("scripts/", r"scripts\\")])
@pytest.mark.parametrize("case", ["ok", "wrong_owner", "wrong_lease", "skip"])
def test_windows_codex_guard_receipt_and_matching_lock(command, case):
    receipt = ce.Receipt("test")
    for event in stream(case, "other" if case == "wrong_lease" else "test"):
        item = event.get("item", {})
        if "writer_guard.py" in item.get("command", ""):
            item.update(id="guard", command=PWSH + '"' + command + '"')
            receipt.observe({"type": "item.started",
                             "item": {"id": "guard", "type": item["type"], "command": item["command"]}})
            assert not receipt.refused and not receipt.guard_seen
        receipt.observe(event)
        if receipt.refused:
            break
    result = receipt.finish(0, token="never")
    assert result["result"]["is_error"] == (case != "ok")
    assert receipt.guard_seen == (case == "ok")
    assert receipt.refused == (case != "ok")
    if case != "ok":
        assert result["result"]["result"] == {"wrong_owner": "wrong_writer_owner",
                                               "wrong_lease": "wrong_writer_lease",
                                               "skip": "writer_check_refused"}[case]


@pytest.mark.parametrize("body", [
    OLD_CHECK + "; Get-Date", OLD_CHECK + " | Out-String", OLD_CHECK + " --help",
    "Get-Date; " + OLD_CHECK, OLD_CHECK + "\nGet-Date", OLD_CHECK + '" "Get-Date',
    OLD_CHECK.replace(".venv", r".venv\\..\\other"), OLD_CHECK.replace(".venv", "$path"),
    OLD_CHECK.replace("check", "release"), OLD_CHECK.replace("check", "check --minutes 0"),
    OLD_CHECK.replace(r"\\Scripts", r"\\\\Scripts"), OLD_CHECK + " && echo private-data",
])
def test_unknown_or_combined_wrapped_command_stops_without_storing_it(body):
    receipt = ce.Receipt("test")
    receipt.observe({"type": "item.started", "item": {"type": "command_execution", "id": "first",
                                                       "command": PWSH + '"' + body + '"'}})
    assert receipt.refused and not receipt.guard_seen
    result = receipt.finish(1, token="never")
    assert result["result"]["result"] == "missing_writer_check"
    verdict = sd.classify(result, timeout_minutes=1)
    assert verdict["status"] == "failed" and "獨立檢查" in verdict["reason"]
    assert "private-data" not in json.dumps([result, verdict]) and not result["commands"]


def test_other_work_is_distinct_from_unrecognized_guard_syntax():
    receipt = ce.Receipt("test")
    receipt.observe({"type": "item.started", "item": {"type": "command_execution", "id": "first",
                                                       "command": "Get-Content skills/research-drain/SKILL.md"}})
    result = receipt.finish(1, token="never")
    assert "其他操作" in sd.classify(result, timeout_minutes=1)["reason"]
    assert "SKILL" not in json.dumps(result)


def test_first_project_start_is_already_too_late_for_guard():
    receipt = ce.Receipt("test")
    receipt.observe({"type": "item.started", "item": {"type": "command_execution",
                     "command": "python -u -B -m engine_b.cli drain --limit 12"}})
    assert receipt.refused and receipt.error == "missing_writer_check"


def test_failure_keeps_unpublished_observations_and_distinct_dispatch():
    receipt = ce.Receipt("test")
    for event in stream("ok"):
        item = event.get("item", {})
        if "counts" in item.get("command", ""):
            item.update(command="python -m engine_b.cli drain --supplements --limit 12",
                        aggregated_output="補查盤點 可接手 2 6 2 2\n")
        if item.get("phase") == "final_answer":
            item["text"] = "關注批次｜test｜4\n不要送出的草稿"
        receipt.observe(event)
    out = receipt.finish(1, token="never")
    assert out["result"]["is_error"] and "草稿" not in str(out)
    assert out["unverified_focus"] == ["關注批次｜test｜4"]
    assert "歷史 2" in sd.supplement_summary(out["supplements"])
    assert "重複" in sd.supplement_summary(out["supplements"] * 2)
    assert "未派" in sd.supplement_summary([dict(state="待新件")])


@pytest.mark.parametrize("wrapped", [OLD_CHECK, NEW_CHECK])
@pytest.mark.parametrize("failure", ["declined", "denied_path", "failed", "invalid_code", "invalid_status",
                                     "invalid_safe", "missing_exit", "untrusted", "unknown", "status_only"])
def test_unconfirmed_guard_is_terminal_even_if_followed_by_success(wrapped, failure):
    receipt = ce.Receipt("test")
    events = list(stream("ok"))
    step = next(e for e in events if "writer_guard" in e.get("item", {}).get("command", ""))
    for event in events[:events.index(step)]:
        receipt.observe(event)
    command = PWSH + '"' + wrapped + '"'
    item = dict(step["item"], command=command)
    item.update({
        "declined": dict(status="declined", exit_code=None, aggregated_output=""),
        "denied_path": dict(status="failed", exit_code=2,
                            aggregated_output="python: can't open file 'scripts/writer_guard.py': [Errno 13] Permission denied"),
        "failed": dict(status="failed", exit_code=1, aggregated_output=""),
        "invalid_code": dict(exit_code=False),
        "invalid_status": dict(status="failed"),
        "invalid_safe": dict(aggregated_output='{"safe":1}'),
        "missing_exit": dict(exit_code=None),
        "untrusted": dict(status="failed", exit_code=2,
                          aggregated_output="rejected, can't open file 'writer_guard.py'"),
        "unknown": dict(status="in_progress", exit_code=None, aggregated_output=""),
        "status_only": dict(status="declined"),
    }[failure])
    receipt.observe(dict(step, item=item))
    assert receipt.refused and not receipt.guard_seen
    initial = receipt.finish(1, token="private-data")
    assert initial["result"]["is_error"] and not initial["commands"][0]["safe"]
    for event in events[events.index(step):] + [{"type": "error"}, {"type": "turn.failed"}]:
        receipt.observe(event)
    result = receipt.finish(0, token="private-data")
    assert result["result"] == initial["result"]
    assert len(result["commands"]) == 1 and not receipt.guard_seen
    assert not receipt.completed and result["searches"] == 0 and not result["usage"]
    assert "private-data" not in json.dumps(result)


@pytest.mark.parametrize("case", ["parallel", "other_id", "no_id", "stream", "declined"])
def test_interleaved_writer_checks_cannot_approve_another_attempt(case):
    receipt = ce.Receipt("test")
    for event in stream("ok"):
        item = event.get("item", {})
        if "writer_guard.py" in item.get("command", ""):
            start = {"type": "item.started", "item": {"type": "command_execution",
                     "command": item["command"], "id": "first"}}
            if case == "no_id":
                start["item"].pop("id")
            if case == "declined":
                start["item"]["status"] = "declined"
            receipt.observe(start)
            if case == "other_id":
                item["id"] = "another"
            if case == "parallel":
                receipt.observe(start)
            if case == "stream":
                receipt.stream_error("invalid_json")
        receipt.observe(event)
    assert receipt.refused and not receipt.guard_seen and not receipt.commands
    verdict = sd.classify(receipt.finish(0, token="never"), timeout_minutes=1)
    assert verdict["status"] == "failed"
    if case == "stream":
        assert "紀錄中斷" in verdict["reason"]


def test_started_mixed_guard_cannot_be_recorded_as_success():
    receipt = ce.Receipt("test")
    for event in stream("ok"):
        item = event.get("item", {})
        if "writer_guard" in item.get("command", ""):
            item["command"] = PWSH + '"' + OLD_CHECK + '; Get-Date"'
            receipt.observe({"type": "item.started", "item": item})
        receipt.observe(event)
    assert receipt.refused and not receipt.commands and not receipt.guard_seen
    assert not receipt.searches and not receipt.answer and not receipt.completed


def stream(case, lease="test"):
    yield {"type": "thread.started", "thread_id": "trial"}
    yield {"type": "turn.started"}
    yield {"type": "item.completed", "item": {"type": "agent_message", "phase": "commentary", "text": "尚未完成"}}
    if case.startswith("outer_"):
        wrapper = {"id": "rejected", "type": "tool_call", "tool": "exec"}
        if case == "outer_other":
            wrapper["tool"] = "read_file"
        if case == "outer_unknown":
            wrapper["type"] = "new_tool"
        yield {"type": "item.started", "item": wrapper}
        done = {**wrapper, "status": "completed"}
        if case == "outer_declined":
            done["status"] = "declined"
        if case == "outer_error":
            done["is_error"] = True
        if case == "outer_failed":
            done["status"] = "failed"
        if case == "outer_mismatched":
            done["id"] = "other"
        yield {"type": "item.completed", "item": done}
    wrapper = {"type": "tool_call", "tool": "exec", "id": "wrapper"}
    if case not in ("missing_guard", "direct"):
        yield {"type": "item.started", "item": wrapper}
    if case in ("deny_no_command", "deny_pipe", "deny_timeout", "stuck_after_deny"):
        item = dict(type="command_execution", status="declined", id="denied", exit_code=None)
        if case != "deny_no_command":
            item["command"] = NEW_CHECK
        yield {"type": "item.completed", "item": item}
    if case in ("sandbox_retry", "refused_retry", "open_failed", "open_wrong_lease"):
        missing = r"C:\Python\python.exe: can't open file 'C:\scratch\scripts\writer_guard.py': [Errno 2] No such file or directory"
        yield {"type": "item.completed", "item": {"type": "command_execution", "status": "failed",
               "aggregated_output": missing if case.startswith("open_") else "",
               "command": "python scripts/writer_guard.py check", "exit_code": 1 if case == "sandbox_retry" else 2}}
        if case == "open_wrong_lease":
            lease = "wrong"
    if case.startswith("late_"):
        item = {"type": "command_execution", "command": PWSH + '"' + OLD_CHECK + '"',
                "status": "declined", "exit_code": None, "aggregated_output": "", "id": "blocked"}
        if case == "late_mixed":
            item["command"] = item["command"][:-1] + '; Get-Date"'
        if case == "late_read":
            item["command"] = "Get-Content skills/research-drain/SKILL.md"
        if case == "late_output":
            item.update(status="completed", exit_code=0, aggregated_output="not json")
        yield {"type": "item.started", "item": {**item, "status": "in_progress"}}
        yield {"type": "item.completed", "item": item}
        yield {"type": "turn.failed", "error": {"message": "private-data"}}
        yield {"type": "error"}
        yield ["bad event"]
    if case not in ("empty", "missing_guard"):
        command = r"& '.venv\Scripts\python.exe' scripts\writer_guard.py check --minutes 80"
        if case in ("wrapped", "mixed_first"):
            command = PWSH + '"' + OLD_CHECK + ('; Get-Date' if case == "mixed_first" else '') + '"'
            yield {"type": "item.started", "item": {"id": "first", "type": "command_execution", "command": command}}
            if case == "mixed_first":
                return
        output = json.dumps({"safe": not case.startswith("skip"),
                             "owner": "interactive" if case == "wrong_owner" else wl.DRAIN_OWNER,
                             "writer_lock": {"owner": wl.DRAIN_OWNER, "lease_id": lease}})
        if case in ("duplicate_safe", "duplicate_owner", "duplicate_lease_id"):
            key = case.removeprefix("duplicate_")
            output = output.replace(f'"{key}":', f'"{key}":false,"{key}":', 1)
        yield {"type": "item.completed", "item": {"type": "command_execution",
               "status": "failed" if case.startswith("skip") else "completed",
               "id": "first", "command": command, "aggregated_output": output,
               "exit_code": 2 if case.startswith("skip") else 0}}
    if case not in ("open_wrapper", "missing_guard", "direct"):
        yield {"type": "item.completed", "item": {**wrapper, "status": (
            "declined" if case == "close_declined" else "completed")}}
    if case in ("skip", "skip_uncertain"):
        return  # 父程序現在就終止 CLI，沒有正常收尾事件
    if case != "empty":
        yield {"type": "item.completed", "item": {"type": "command_execution", "status": "completed",
               "command": "Get-Content skills/research-drain/SKILL.md", "exit_code": 0}}
        if case in ("help", "stdlib"):
            yield {"type": "item.completed", "item": {"type": "command_execution", "status": "completed",
                   "command": "python -m engine_b.cli --help" if case == "help" else "python -m json.tool",
                   "exit_code": 0}}
        elif case != "preview":
            yield {"type": "item.completed", "item": {"type": "command_execution",
                   "status": "failed" if case == "failed_work" else "completed",
                   "command": "python -m engine_b.cli counts", "exit_code": 1 if case == "failed_work" else 0}}
        yield {"type": "item.completed", "item": {"type": "command_execution", "status": "completed",
               "command": "python scripts/prepare_research_action.py --dry-run --action-file private-data",
               "aggregated_output": "private-data", "exit_code": 0}}
    if case == "midrun":
        yield {"type": "item.completed", "item": {"type": "command_execution", "status": "failed",
               "command": "python scripts/writer_guard.py check", "exit_code": 2,
               "aggregated_output": json.dumps({"safe": False, "owner": wl.DRAIN_OWNER})}}
        return
    yield {"type": "item.completed", "item": {"type": "web_search", "query": "private-data"}}
    yield {"type": "item.completed", "item": {"type": "agent_message", "phase": "final_answer",
                                            "text": "做完了" if case == "bad_summary" else DONE}}
    if case == "interrupted":
        return
    if case in ("quota", "throttle", "disconnect"):
        message = {"quota": "You've hit your usage limit. private-data",
                   "throttle": "Rate limit exceeded: private-data",
                   "disconnect": "stream disconnected before completion: private-data"}[case]
        yield {"type": "error", "message": message}
        yield {"type": "turn.failed", "error": {"message": "private-data"}}
        return
    if case == "error":
        yield {"type": "turn.failed", "error": {"message": "private-data"}}
    if case == "before_completion":
        yield {"type": "error", "message": "private-data"}
    yield {"type": "turn.completed", "usage": {"input_tokens": 91}}
    if case in ("before_completion", "after_completion"):
        yield {"type": "error", "message": "private-data"}


# 兩層事件有時成對，有時只有直接命令。用同一份開工、工作和結帳測試各種抵達順序。
def opening_events(case, lease):
    direct = case.startswith(("orphan_", "direct_", "rejected_direct"))
    for event in stream("direct" if direct else case, lease):
        item = event.get("item", {})
        key = item.get("id")
        if case == "opening_cut" and key == "first":
            # 12/22 只知道第一個操作開始後沒有完成收據。用合法的開工指令模擬中斷，不推測原命令。
            yield {"type": "item.started", "item": {"id": key, "type": item["type"],
                   "command": NEW_CHECK, "status": "in_progress"}}
            return
        if case == "false_work" and "counts" in item.get("command", ""):
            item["exit_code"] = False
        if event["type"] != "item.completed" or key not in ("first", "wrapper"):
            yield event
            continue
        if key == "first" and case.startswith(("direct_", "exec_")):
            step = {"id": key, "type": item["type"], "command": item["command"],
                    "status": "in_progress", "exit_code": None, "aggregated_output": ""}
            step.update({
                "boolean": {"exit_code": False}, "nonzero": {"exit_code": 2},
                "output": {"aggregated_output": '{"safe":false}'},
                "minutes": {"command": item["command"].replace("80", "99")},
                "equivalent": {"command": item["command"].replace(chr(92), "/")},
            }[case.split("_")[1]])
            yield {"type": "item.started", "item": step}
        if case == f"event_error_{key}":
            event["error"] = {"message": "private-data"}
        if case == f"event_flag_{key}":
            event["is_error"] = True
        if case == f"event_refused_{key}":
            event["status"] = "declined"
        if case == "false_code" and key == "wrapper":
            item["exit_code"] = False
        yield event
        if key == "wrapper" or direct:
            tool = {"id": "later", "type": "tool_call", "tool": "exec"}
            if case in LATER_WORK:
                yield {"type": "item.started", "item": tool}
                yield {"type": "item.completed", "item": dict(type="command_execution", id="aux",
                       status="failed", command="Get-Content unavailable", exit_code=1)}
                extra = {"work_failed": {"status": "failed"}, "work_error": {"is_error": True},
                         "work_declined": {"status": "declined"}, "work_code": {"exit_code": 1}}.get(case, {})
                yield {"type": "item.completed", "item": dict(tool, status="failed"), **extra}
            if case.startswith("rejected_"):
                if not direct:
                    tool["id"] = "wrapper"
                extra = {"status": "declined"} if case.endswith("status") else {"is_error": True}
                yield {"type": "item.completed", "item": dict(tool, status="declined"), **extra}
            if case.startswith("orphan_"):
                yield {"type": "item.completed", "item": dict(tool, status=case.removeprefix("orphan_"))}
            if case.startswith("repeat_"):
                tool["id"] = case.removeprefix("repeat_")
                yield {"type": "item.completed", "item": dict(tool, status="declined")}
            if case == "changed_command":
                yield {"type": "item.completed", "item": dict(type="command_execution", id="first",
                       status="completed", command="python -m engine_b.cli counts", exit_code=0)}


LATER_WORK = ["other_work", "work_failed", "work_error", "work_declined", "work_code"]
CONFLICTS = [f"{path}_{case}" for path in ("direct", "exec")
             for case in ("boolean", "nonzero", "output", "minutes")]
CONFLICTS += ["rejected_direct_status", "rejected_direct_error", "rejected_exec_status", "rejected_exec_error",
              "orphan_declined", "orphan_failed", "orphan_completed", "repeat_wrapper", "repeat_first",
             "event_error_first", "event_error_wrapper", "event_flag_first", "event_flag_wrapper",
             "event_refused_first", "event_refused_wrapper", "false_code", "changed_command"]


@pytest.mark.parametrize("case", [*CONFLICTS, *LATER_WORK, "stuck_after_deny", "buffer_exit_stuck", "false_work",
                                  "direct_equivalent", "exec_equivalent", "opening_cut",
                                  "buffer_exit0", "buffer_exit1", "ok", "preview", "skip", "missing_guard", "failed_work", "sandbox_retry",
                                  "help", "stdlib", "skip_uncertain", "refused_retry", "not_started",
                                  "wrong_owner", "open_failed", "open_wrong_lease", "midrun", "wrapped", "mixed_first",
                                  "late_declined", "late_mixed", "late_read", "late_output", "late_uncertain",
                                  "outer_other", "outer_declined", "outer_unknown", "outer_mismatched", "direct",
                                  "outer_empty", "outer_failed", "outer_error", "open_wrapper", "close_declined",
                                  "duplicate_safe", "duplicate_owner", "duplicate_lease_id", "duplicate_event",
                                  "deny_pipe", "deny_timeout", "deny_no_command",
                                  "timeout", "missing_kill", "kill_timeout",
                                  "unknown", "noexit", "nonzero", "bad_summary", "interrupted", "error", "empty",
                                  "quota", "throttle", "disconnect", "before_completion", "after_completion"])
def test_scheduled_native_cli(tmp_path, monkeypatch, case):
    from engine_b import todo_ledger as tl

    at = datetime(2026, 12, 18, 6, 2, tzinfo=sd._tz())
    lock = tmp_path / "lease"
    skill = tmp_path / "skills/research-drain/SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("original skill", encoding="utf8")
    monkeypatch.setattr(sd, "collect_round_ledger", lambda *a: [tl.LedgerCount(k, k, 0) for k in tl.ROUND_KEYS])
    monkeypatch.setattr(sd, "claude_argv", lambda *a: pytest.fail("禁止回退"))
    monkeypatch.setattr(ce.cli, "app_binary", lambda: "fixture")
    sent = []
    visible = []
    stopped = threading.Event()
    uncertain = {"missing_kill", "kill_timeout", "unknown", "noexit", "skip_uncertain", "late_uncertain"}
    if case in ("stuck_after_deny", "buffer_exit_stuck"):
        uncertain.add(case)
        # 在讀取完成前回到主程序，核對隔離的檔案也有第一個拒絕原因。
        class Unconfirmed(threading.Thread):
            def is_alive(self):
                return True

        monkeypatch.setattr(sd.threading, "Thread", Unconfirmed)
    killed = []
    prompts = []

    class Input(io.BytesIO):
        def close(self):
            if not self.closed:
                prompts.append(self.getvalue().decode("utf-8"))
            super().close()

    def kill(pid):
        assert pid == 123
        killed.append(pid)
        stopped.set()
        if case == "missing_kill":
            raise FileNotFoundError("taskkill.exe")
        if case == "kill_timeout":
            raise subprocess.TimeoutExpired("taskkill", 1)
        return case not in ("unknown", "skip_uncertain", "late_uncertain")

    def read_lines(lease):
        if case.startswith("buffer_exit"):
            assert stopped.wait(3)
        for event in opening_events(case, lease):
            if case.startswith("buffer_exit") and event.get("item", {}).get("phase") == "final_answer":
                event["item"]["text"] = "關注批次｜private-data｜4\n" + DONE
            line = json.dumps(event)
            if case == "duplicate_event":
                line = line.replace('"status": "completed"', '"status": "declined", "status": "completed"')
            yield (line + "\n").encode()
            if case == "deny_pipe" and event.get("item", {}).get("status") == "declined":
                raise BrokenPipeError("private-data")

    class Fake:
        pid = 123
        waits = 0

        def __init__(self, argv, **kwargs):
            assert kwargs["cwd"] == str(tmp_path) and argv[1] == "exec"
            assert "--approve-for-me" in argv and not kwargs.get("shell")
            if case == "not_started":
                raise FileNotFoundError("codex")
            env = kwargs["env"]
            assert wl.holder(lock)["delegate"] == hashlib.sha256(env[wl.BORROW_ENV].encode()).hexdigest()
            assert env[wl.OWNER_ENV] == wl.DRAIN_OWNER
            self.stdin = Input()
            self.stdout = read_lines(wl.holder(lock)["lease_id"])

        def wait(self, timeout):
            self.waits += 1
            if case.startswith("buffer_exit") and self.waits == 1:
                raise subprocess.TimeoutExpired("fixture", timeout)
            if case == "deny_timeout" and self.waits == 1 and stopped.wait(1):
                raise subprocess.TimeoutExpired("fixture", timeout)
            if case == "noexit" or self.waits == 1 and case in (uncertain - {"skip_uncertain", "late_uncertain", "stuck_after_deny"}) | {"timeout"}:
                raise subprocess.TimeoutExpired("fixture", timeout)
            return 1 if case in ("nonzero", "buffer_exit1") else 0

        def kill(self):
            pass

    monkeypatch.setattr(sd, "_kill_tree", kill)
    monkeypatch.setattr(sd.subprocess, "Popen", Fake)
    run = runpy.run_path(sd.__file__)["run"] if case == "not_started" else sd.run
    def send(day):
        sent.append(day)
        visible.append(sd.describe_day(day, out_dir=tmp_path))
        return {"status": "sent"}

    result = run(now=lambda: at, load=routine_config.load_drain, out_dir=tmp_path, lock_path=lock,
                 root=tmp_path, guard=lambda *a: {"safe": True}, git=lambda *a: "",
                 send_brief=send)
    assert result["executor"] == "codex" and sent == [at.date()]
    expected = {**dict.fromkeys(LATER_WORK, "ok"), "direct_equivalent": "ok", "exec_equivalent": "ok",
                "buffer_exit0": "timeout", "buffer_exit1": "timeout",
                "ok": "ok", "wrapped": "ok", "direct": "ok", "open_failed": "ok",
                "skip": "skipped", "timeout": "timeout"}
    assert result["status"] == expected.get(case, "failed"), result.get("reason")
    if case in ("before_completion", "after_completion"):
        # 12/28 只知道兩種信號都出現。兩種順序都得留下失敗，後到的錯誤不能改寫先後。
        saved = json.loads(sd.record_path("run", at.date(), tmp_path).read_text(encoding="utf-8"))
        assert saved["exit"] == 0 and saved["stream_turns"] == 1 and saved["stream_issue"] == "error"
        assert saved["status"] == "failed" and saved["reason"] == sd._UNKNOWN_STREAM
        marker = saved["activity"]["first_native_error"]
        assert set(marker) == {"received_at", "completion_seen"}
        assert datetime.fromisoformat(marker["received_at"]).utcoffset().total_seconds() == 0
        assert marker["completion_seen"] is (case == "after_completion")
        assert "private-data" not in str(saved) and marker["received_at"] not in visible[0]
        with pytest.raises(ValueError, match="工具計時缺漏"):
            sd.timing_report(at.date(), out_dir=tmp_path)
    if case == "ok" or case.startswith("late_"):
        assert "first_native_error" not in result["activity"]
    if case in ("quota", "throttle", "disconnect", "error"):
        expected_text = {"quota": "用量已達上限", "throttle": "請求頻率受限",
                         "disconnect": "連線中斷", "error": "原因未明"}[case]
        assert expected_text in visible[0] and "private-data" not in visible[0]
        assert result["stopped_why"] == ("quota" if case == "quota" else "error")
    if case in LATER_WORK:
        assert not killed and result["commands"][0]["safe"] and not result.get("guard_issue")
    if case.startswith("rejected_"):
        assert "原生審核拒絕" in visible[0]
    if case in CONFLICTS or case.startswith("buffer_exit") or case == "stuck_after_deny":
        saved = json.loads(sd.record_path("run", at.date(), tmp_path).read_text(encoding="utf-8"))
        assert killed == [123] and "已收尾" not in visible[0]
        assert not any(c.get("safe") for c in saved.get("commands") or [])
        assert not saved["searches"] and not saved["stream_turns"] and not saved.get("usage")
        assert not saved.get("focus") and not saved.get("unverified_focus")
        assert "drain 完成" not in (saved.get("result_tail") or "")
        if case == "stuck_after_deny":
            assert saved["guard_issue"] == "declined" and "無法確定子程序已結束" in visible[0]
        elif case.startswith("buffer_exit"):
            assert not saved["commands"] and not saved["events"] and saved["timed_out"]
            if case == "buffer_exit_stuck":
                assert "無法確定子程序已結束" in visible[0]
        else:
            assert saved["guard_issue"] in ("wrapper", "declined", "output")
    if case.startswith(("outer_", "duplicate_", "deny_")) or case in ("open_wrapper", "close_declined"):
        assert killed == [123]
        assert "跑完" not in visible[0]
        if case == "deny_pipe":
            assert result["stream_issue"] == "read_after_abort"
        if case == "deny_timeout":
            assert result["wait_after_abort"]
        if case not in ("open_wrapper", "close_declined"):
            assert not any(c.get("safe") for c in result["commands"])
        if case.startswith("deny_") or case in ("outer_declined", "close_declined"):
            assert "原生審核拒絕" in result["reason"] and "原生審核拒絕" in visible[0]
    if case.startswith("late_"):
        assert killed == [123] and not result["searches"] and not result["stream_turns"]
        assert len(result["commands"]) == (0 if case in ("late_read", "late_mixed", "late_output") else 1)
        label, issue = {
            "late_mixed": ("獨立檢查", "format"), "late_read": ("其他操作", "other"),
            "late_output": ("無法核對", "output"), "late_declined": ("原生審核拒絕", "declined"),
            "late_uncertain": ("無法確認子行程已終止", "declined"),
        }[case]
        saved = json.loads(sd.record_path("run", at.date(), tmp_path).read_text(encoding="utf-8"))
        assert saved["guard_issue"] == issue
        assert saved["stream_issue"] == "turn.failed"
        assert label in saved["reason"] and label in sd.describe_day(at.date(), out_dir=tmp_path)
    if case in ("open_wrong_lease", "sandbox_retry"):
        assert killed == [123]
        expected_reason = "wrong_writer_lease" if case == "open_wrong_lease" else "無法核對"
        assert expected_reason in result["reason"]
    if case == "open_failed":
        assert not killed and [c["safe"] for c in result["commands"][:2]] == [False, True]
    if case == "wrapped":
        assert not killed and result["commands"][0]["safe"] is True
    if case == "mixed_first":
        assert killed == [123] and not result["commands"] and "獨立檢查" in result["reason"]
        assert "Get-Date" not in json.dumps(result)
    if case == "missing_guard":
        assert killed == [123] and "其他操作" in result["reason"]
    if case == "opening_cut":
        saved = json.loads(sd.record_path("run", at.date(), tmp_path).read_text(encoding="utf-8"))
        assert saved["status"] == "failed" and saved["commands"] == []
        assert not saved.get("focus") and "已收尾" not in visible[0]
        assert saved["reason"] and saved["reason"] in visible[0]
    if case in ("skip", "skip_uncertain", "refused_retry", "midrun", "wrong_owner"):
        assert killed == [123]
    if case == "midrun":
        assert "writer_check_interrupted" in result["reason"]
    assert "private-data" not in json.dumps(result)
    if case == "false_work":
        assert not killed and "no_research_command" in result["reason"]
    if case == "ok":
        # 驗送到原生 CLI 的任務全文，不能只在 skill 或 --help 說明。
        prompt, = prompts
        assert prompt.startswith(sd.PROMPT)
        assert all(term in prompt for term in (
            "A3 研究敘事", "alpha brief <T> --add", "author=scheduled_drain", "賭注", "反證", "候選狀態", "有到期日的等待",
            "入圖", "Engine C 判讀", "獨立 thesis", "實盤", "人工核准", "不得繞過"))
        assert "688313" not in prompt
        assert result["skill_sha256"] == hashlib.sha256(skill.read_bytes()).hexdigest()
        assert result["configured_model"] == ce.cli.MODEL and result["session_id"] == "trial"
        assert result["usage"]["input_tokens"] == 91 and result["searches"] == 1
        assert result["commands"][0]["command"] == "scripts.writer_guard check"
        assert result["commands"][-1]["command"] == "scripts/prepare_research_action.py"
        assert result["commands"][-1]["preview"]
    if case in uncertain:
        assert wl.holder(lock)["quarantined"] and result["writer_lock"]["recovery_required"]
        assert result["writer_lock"]["released"] is False
    else:
        assert result["writer_lock"]["released"] and not lock.exists()


def test_scheduled_can_propose_but_not_decide(monkeypatch):
    from engine_b import todo
    from scripts import record_trade
    from thesis import pending_lifecycle

    monkeypatch.setenv(wl.OWNER_ENV, wl.DRAIN_OWNER)
    pool = todo.empty_pool()
    item = todo.upsert(pool, item_type="ra_admission", ref_id="test", title="test", hint="test", source="test")
    todo.recommend(pool, item["n"], "go", reason="test", judgment="test")
    with pytest.raises(wl.WriterOwnerRefused):
        todo.resolve(pool, item["n"], "drop", reason="未授權")
    for call in [todo.complete_engine_c_observation, todo.complete_theme_cohort,
                 todo.complete_registry_batch, todo.complete_thesis_mutation]:
        with pytest.raises(wl.WriterOwnerRefused):
            call(pool, item["n"])
    with pytest.raises(wl.WriterOwnerRefused):
        todo.complete_ra_admission(pool, item["n"], action_digest="fixture")
    with pytest.raises(wl.WriterOwnerRefused):
        pending_lifecycle.apply_proposal("fixture")
    with pytest.raises(wl.WriterOwnerRefused):
        record_trade.main([])
    with pytest.raises(wl.WriterOwnerRefused):
        todo.main(["resolve", "1", "--verb", "go"])
    assert not item.get("resolved_at")


def test_admission_review_controls_display_only(tmp_path, monkeypatch):
    from engine_b import admission_audit as audit, todo
    from crons import daily_brief, heartbeat

    path = tmp_path / "audit.jsonl"
    path.touch()
    monkeypatch.setattr(audit, "LEDGER_PATH", path)
    monkeypatch.setattr(audit, "sampled", lambda n, every: True)
    pool = todo.empty_pool()
    item = todo.upsert(pool, item_type="ra_admission", ref_id="test", title="test", hint="test", source="test")
    item["added_at"] = "2026-12-17T02:00:00Z"
    todo.recommend(pool, item["n"], "go", reason="test", judgment="test")
    for state in ("待核", "有缺陷", "乾淨"):
        if state != "待核":
            row = dict(n=item["n"], found_by="抽查", date="2026-12-17", verdict=state,
                       defects=[] if state == "乾淨" else ["未核實"], note="fixture")
            path.write_text(json.dumps(row), encoding="utf8")
        view = todo.actionable_items(pool)
        lines, batch = daily_brief.decisions_block(actionable=view, problem=None, todo_mod=todo)
        assert heartbeat.recommended_batch(view)[0] == batch
        assert batch == ("1 go" if state == "乾淨" else None)
        if not batch:
            assert state in "".join(lines)
            assert "1 go" not in "".join(heartbeat._pq2_item_lines(view, todo_mod=todo))
        assert item["recommendation"]["verb"] == "go" and not item["resolved_at"]


@pytest.mark.parametrize("target", [dict(wake_brief="co:axt"), dict(wake_pq2=1), dict(hypothesis_ref="h1"),
                                    dict(wake_lead="lead1")])
@pytest.mark.parametrize("due,expires", [("TBD", "2026-12-20"), ("2026-12-20", "TBD"),
                                          ("2026-12-21", "2026-12-20")])
def test_invalid_date_cannot_create_never_expiring_wait(target, due, expires):
    from engine_b import event_watch as ew

    data = {"watches": []}
    with pytest.raises(ew.EventWatchError):
        ew.add_watch(data, kind="date", until=due, expires=expires, **target)
    assert not data["watches"]


def test_direct_human_writes_refuse_borrower(monkeypatch, tmp_path):
    from fetchers import gsheets
    from loader import load_to_neo4j as loader
    from portfolio import looked_log
    from scripts import apply_ra_admission, backfill_source_quotes, record_trade
    import sys

    monkeypatch.setenv(wl.OWNER_ENV, wl.DRAIN_OWNER)
    monkeypatch.setattr(record_trade, "TRADE_LOG", tmp_path / "trade")
    monkeypatch.setattr(sys, "argv", ["backfill_source_quotes", "--extractions", str(tmp_path)])
    for write in (lambda: apply_ra_admission.check_and_stamp(1, "a" * 64, root=tmp_path, pool_path=tmp_path / "pool"),
                  lambda: loader.load({}, None), lambda: loader._execute(None, "test"), backfill_source_quotes.main,
                  lambda: record_trade.looked_main([]), lambda: record_trade._append_trade({}),
                  lambda: looked_log.append({}, path=tmp_path / "looked"), lambda: gsheets._get_service(writable=True)):
        with pytest.raises(wl.WriterOwnerRefused):
            write()
    assert not list(tmp_path.iterdir())
    monkeypatch.delenv(wl.OWNER_ENV)
    monkeypatch.setenv(wl.BORROW_ENV, "test")
    with pytest.raises(wl.WriterOwnerRefused):
        wl.require_interactive_owner()

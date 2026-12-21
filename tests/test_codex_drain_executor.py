"""原生 CLI 與排程整合驗收。假行程、獨立帳本，不啟動模型或實際寄送。"""
import hashlib
import io
import json
import runpy
import subprocess
from datetime import datetime
from pathlib import Path

import pytest

from crons import codex_drain_executor as ce, scheduled_drain as sd
from engine_b import routine_config, writer_lock as wl

DONE = "停下原因：清完\ndrain 完成：待你決定 0（本輪新 0）｜沒有要你批的"


def test_command_receipt_excludes_git_message():
    assert ce._label("git commit -m confidential") == "shell"
    assert ce._label(r"& '.venv\Scripts\python.exe' -X utf8 -m engine_b.cli counts") == "engine_b.cli counts"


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


def stream(case, lease="test"):
    yield {"type": "thread.started", "thread_id": "trial"}
    yield {"type": "turn.started"}
    yield {"type": "item.completed", "item": {"type": "agent_message", "phase": "commentary", "text": "尚未完成"}}
    yield {"type": "item.started", "item": {"type": "tool_call", "tool": "exec"}}
    if case in ("sandbox_retry", "refused_retry", "open_failed"):
        yield {"type": "item.completed", "item": {"type": "command_execution", "status": "failed",
               "aggregated_output": "python: can't open file 'writer_guard.py'" if case == "open_failed" else "",
               "command": "python scripts/writer_guard.py check", "exit_code": 1 if case == "sandbox_retry" else 2}}
    if case not in ("empty", "missing_guard"):
        yield {"type": "item.completed", "item": {"type": "command_execution",
               "status": "failed" if case.startswith("skip") else "completed",
               "command": r"& '.venv\Scripts\python.exe' scripts\writer_guard.py check --minutes 80",
               "aggregated_output": json.dumps({"safe": not case.startswith("skip"),
                                                "owner": "interactive" if case == "wrong_owner" else wl.DRAIN_OWNER,
                                                "writer_lock": {"owner": wl.DRAIN_OWNER, "lease_id": lease}}),
               "exit_code": 2 if case.startswith("skip") else 0}}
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
    yield {"type": "item.completed", "item": {"type": "tool_call", "tool": "exec"}}
    yield {"type": "item.completed", "item": {"type": "web_search", "query": "private-data"}}
    yield {"type": "item.completed", "item": {"type": "agent_message", "phase": "final_answer",
                                            "text": "做完了" if case == "bad_summary" else DONE}}
    if case == "interrupted":
        return
    if case == "error":
        yield {"type": "turn.failed", "error": {"message": "private-data"}}
    yield {"type": "turn.completed", "usage": {"input_tokens": 91}}


@pytest.mark.parametrize("case", ["ok", "preview", "skip", "missing_guard", "failed_work", "sandbox_retry",
                                  "help", "stdlib", "skip_uncertain", "refused_retry", "not_started",
                                  "wrong_owner", "open_failed", "midrun",
                                  "timeout", "missing_kill", "kill_timeout",
                                  "unknown", "noexit", "nonzero", "bad_summary", "interrupted", "error", "empty"])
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
    uncertain = {"missing_kill", "kill_timeout", "unknown", "noexit", "skip_uncertain"}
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
        if case == "missing_kill":
            raise FileNotFoundError("taskkill.exe")
        if case == "kill_timeout":
            raise subprocess.TimeoutExpired("taskkill", 1)
        return case not in ("unknown", "skip_uncertain")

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
            self.stdout = io.BytesIO(b"".join((json.dumps(event) + "\n").encode()
                                             for event in stream(case, wl.holder(lock)["lease_id"])))

        def wait(self, timeout):
            self.waits += 1
            if case == "noexit" or self.waits == 1 and case in (uncertain - {"skip_uncertain"}) | {"timeout"}:
                raise subprocess.TimeoutExpired("fixture", timeout)
            return 1 if case == "nonzero" else 0

        def kill(self):
            pass

    monkeypatch.setattr(sd, "_kill_tree", kill)
    monkeypatch.setattr(sd.subprocess, "Popen", Fake)
    run = runpy.run_path(sd.__file__)["run"] if case == "not_started" else sd.run
    result = run(now=lambda: at, load=routine_config.load_drain, out_dir=tmp_path, lock_path=lock,
                 root=tmp_path, guard=lambda *a: {"safe": True}, git=lambda *a: "",
                 send_brief=lambda day: sent.append(day) or {"status": "sent"})
    assert result["executor"] == "codex" and sent == [at.date()]
    expected = {"ok": "ok", "sandbox_retry": "ok", "open_failed": "ok", "skip": "skipped", "timeout": "timeout"}
    assert result["status"] == expected.get(case, "failed"), result.get("reason")
    if case in ("skip", "skip_uncertain", "refused_retry", "midrun", "wrong_owner"):
        assert killed == [123]
    if case == "midrun":
        assert "writer_check_interrupted" in result["reason"]
    assert "private-data" not in json.dumps(result)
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

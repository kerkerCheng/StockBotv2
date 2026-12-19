"""Codex 合成探針。測試一律用假 CLI，不連網。"""
import json
from pathlib import Path
import subprocess
import sys

import pytest

from crons import codex_step as probe
from scripts import codex_daily_probe


def stream(answer=probe.EXPECTED, kind="agent_message"):
    return "\n".join(map(json.dumps, [
        {"type": "thread.started"}, {"type": "turn.started"},
        {"type": "item.completed", "item": {"type": kind, "text": json.dumps(answer)}},
        {"type": "turn.completed"},
    ])).encode()


@pytest.fixture
def cli(monkeypatch, tmp_path):
    monkeypatch.delenv("STOCKBOT_WRITER_OWNER", raising=False)
    for name in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "CODEX_API_KEY", "CODEX_HOME",
                 "OPENAI_BASE_URL", "NOTIFY_TOKEN"):
        monkeypatch.setenv(name, "SECRET")
    monkeypatch.setattr(probe, "app_binary", lambda: str(Path.home() / "fake-codex.exe"))
    monkeypatch.setattr(probe.tempfile, "tempdir", str(tmp_path))
    calls = []
    replies = [b"Logged in using ChatGPT\n", stream()]

    def run(args, **kw):
        calls.append(args)
        assert not list(kw["cwd"].iterdir())
        assert "SECRET" not in kw["env"].values()
        assert kw["timeout"] <= 90
        if args[1] == "exec":
            assert kw["input"] == probe.PROMPT.encode()
            schema = Path(args[args.index("--output-schema") + 1])
            assert schema.read_text(encoding="utf-8") == probe.schema_text(probe.llm_step.PRESCREEN_SCHEMA)
        data = replies.pop(0)
        if isinstance(data, Exception):
            raise data
        if isinstance(data, tuple):
            return subprocess.CompletedProcess(args, data[0], data[1], b"SECRET")
        return subprocess.CompletedProcess(args, 0, data, b"")

    monkeypatch.setattr(probe.subprocess, "run", run)
    return calls, replies


def invoke(monkeypatch, capsys, live=True):
    monkeypatch.setattr(sys, "argv", ["probe"] + (["--live"] if live else []))
    status = codex_daily_probe.main()
    output = capsys.readouterr().out
    assert "SECRET" not in output
    report = json.loads(output)
    assert report["daily_allowed"] is False and report["capabilities"] == "unverified"
    return status, report


def test_login_only_by_default(cli, monkeypatch, capsys):
    assert invoke(monkeypatch, capsys, live=False)[0] == 0
    assert [args[1:] for args in cli[0]] == [["login", "status"]]


@pytest.mark.parametrize("owner", ["scheduled", "scheduled_drain", "other"])
def test_refuse_noninteractive(cli, monkeypatch, owner):
    monkeypatch.setenv("STOCKBOT_WRITER_OWNER", owner)
    assert probe.probe(True)["error"] == "interactive_only"
    assert not cli[0]


@pytest.mark.parametrize("login", [b"", b"Logged in using an API key SECRET",
                                  b"Logged in using ChatGPT\nLogged in using API key"])
def test_refuse_login(cli, login):
    cli[1][0] = login
    assert probe.probe(True)["error"] == "chatgpt_login_unverified"
    assert len(cli[0]) == 1


def test_refuse_project_instructions(cli, tmp_path):
    (tmp_path / "AGENTS.override.md").touch()
    assert probe.probe(True)["error"] == "unsafe_cwd"
    assert not cli[0]


def test_valid_answer_does_not_prove_capabilities(cli, monkeypatch, capsys):
    status, report = invoke(monkeypatch, capsys)
    assert status == 2 and report["json_match"] is True
    _, args = cli[0]
    assert args[1] == "exec" and args[-1] == "-"
    assert '--sandbox' not in args
    assert {'default_permissions="daily"', 'permissions.daily.network.enabled=false', 'agents.max_depth=0',
            'permissions.daily.filesystem={":minimal"="read",":workspace_roots"="read"}'} <= set(args)
    assert not any("mxc" in arg.lower() or "workspace-write" in arg for arg in args)
    assert {"--strict-config", "--ephemeral", "--ignore-user-config", "--json",
            'forced_login_method="chatgpt"', 'web_search="disabled"',
            'approval_policy="never"', 'model_provider="openai"'} <= set(args)
    assert {"shell_tool", "hooks", "apps", "plugins", "multi_agent", "computer_use"} <= {
        args[i+1] for i, x in enumerate(args) if x == "--disable"}
    assert not any(x.startswith("--dangerously") or x == "--trust" for x in args)


@pytest.mark.parametrize("bad", [
    stream(kind="command_execution"), stream({"flags": []}), stream() + b"\n" + stream(),
    b'{"type":"SECRET"}\n' + stream(), b"not json SECRET", b'{"type":"a","type":"b"}',
    subprocess.TimeoutExpired("SECRET", 90), (1, stream()),
])
def test_fail_closed(cli, monkeypatch, capsys, bad):
    cli[1][1] = bad
    assert invoke(monkeypatch, capsys)[0] == 1


def test_six_tasks_share_schema_and_preserve_required_nulls():
    from copy import deepcopy
    from crons import daily_executor, llm_step
    from engine_b.routine_config import LLM_STEP_TASKS

    assert set(LLM_STEP_TASKS) == set(llm_step.TASK_SCHEMAS) == set(probe.SAMPLES)
    for task, sample in probe.SAMPLES.items():
        invocation = daily_executor.prepare({"executor": "codex"}, task)
        assert isinstance(invocation, daily_executor.CodexInvocation)
        assert (invocation.model, invocation.effort) == ("gpt-6.3-astra", "xhigh")
        assert invocation.run.func is probe.run_codex and invocation.run.keywords == {"task": task}
        assert invocation.argv == () and invocation.decision_source == "codex-exec"
        value = deepcopy(sample)
        if task == "digest":
            value["impacts"] = None
        if task == "lead_split":
            value["proposals"][0].update(trace_status=None, parked_reason=None, trigger=None,
                                         quote=None, dispositions=None)
        assert probe.inspect_events(stream(value).decode(), task)["json_match"]
        if task in ("digest", "lead_split"):
            assert not probe.inspect_events(stream(sample).decode(), task)["json_match"]
        assert not probe.inspect_events(stream({**value, "extra": 1}).decode(), task)["json_match"]


def test_live_all_stops_on_first_failure(monkeypatch, capsys):
    calls = []

    def fake(live, task):
        assert live
        calls.append(task)
        return {"task": task, "exit": 0, "json_match": len(calls) == 1}

    monkeypatch.setattr(probe, "probe", fake)
    monkeypatch.setattr(sys, "argv", ["probe", "--task", "all", "--live"])
    assert codex_daily_probe.main() == 1
    reports = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert len(calls) == 2 and [r["task"] for r in reports] == calls
    assert all(not r["daily_allowed"] for r in reports)


def _events(task, *, search=True):
    wrapper = {"id": "w", "type": "tool_call", "tool": "exec"}
    query = {"id": "s", "type": "web_search", "call_id": "call"}
    paired = [
        {"type": "item.started", "item": wrapper},
        {"type": "item.started", "item": query},
        {"type": "item.completed", "item": {
            **query, "action": {"type": "search", "queries": ["one", "two"]},
            "results": [{"url": "https://example.org/news", "title": "來源",
                         "snippet": "https://made.up/snippet"}]}},
        {"type": "item.completed", "item": wrapper},
    ]
    return [
        {"type": "thread.started", "thread_id": "test-session"}, {"type": "turn.started"},
        {"type": "item.completed", "item": {"id": "a", "type": "agent_message",
         "phase": "commentary", "text": "https://made.up/comment"}},
        *(paired if search else []),
        {"type": "item.completed", "item": {"id": "f", "type": "agent_message",
         "phase": "final_answer", "text": json.dumps(probe.SAMPLES[task])}},
        {"type": "turn.completed", "usage": {"input_tokens": 83, "cached_input_tokens": 11}},
    ]


def _invoke_daily(monkeypatch, tmp_path, events, task="poll", exit_code=0):
    import io
    from crons import daily_executor, llm_step

    search = task in ("radar", "poll")
    invocation = daily_executor.prepare({"executor": "codex"}, task)
    collector = probe.SearchCollector()
    work = tmp_path / "empty"
    work.mkdir(exist_ok=True)
    monkeypatch.setattr(probe, "app_binary", lambda: "codex.exe")
    monkeypatch.setattr(probe.subprocess, "run", lambda *a, **k:
                        subprocess.CompletedProcess([], 0, b"", b"Logged in using ChatGPT"))
    monkeypatch.delenv("STOCKBOT_WRITER_OWNER", raising=False)
    schemas = []

    def popen(args, **kw):
        from types import SimpleNamespace

        assert kw["cwd"] == work and kw["shell"] is False and "SECRET" not in kw["env"].values()
        assert "test-prompt" not in args and args[-1] == "-"
        assert args[args.index("--model") + 1] == invocation.model
        assert [arg for arg in args if arg.startswith("model_reasoning_effort=")] == [
            f'model_reasoning_effort="{invocation.effort}"'
        ]
        assert ('web_search="live"' in args) == search
        assert ('web_search="disabled"' in args) != search
        assert "unified_exec" in args and "shell_tool" in args and "--ignore-user-config" in args
        schema = Path(args[args.index("--output-schema") + 1])
        schemas.append(schema)
        assert schema.parent != work and json.loads(schema.read_text(encoding="utf8")) == probe.transport_schema(task)
        raw = b"\n".join(json.dumps(event).encode() for event in events)
        return SimpleNamespace(stdin=io.BytesIO(), stdout=io.BytesIO(raw), poll=lambda: exit_code,
                               wait=lambda: exit_code)

    monkeypatch.setattr(probe.subprocess, "Popen", popen)
    args = {"observe": collector.observe, "tools": llm_step.RADAR_TOOLS} if search else {}
    result = invocation.run("test-prompt", argv=invocation.argv, cwd=work, timeout_minutes=1,
                            env={"OPENAI_API_KEY": "SECRET", "CODEX_HOME": "SECRET"}, **args)
    assert schemas and not any(p.exists() for p in schemas)
    return result, collector.as_record()


@pytest.mark.parametrize("task", ["radar", "poll"])
def test_native_search_requires_paired_events_and_uses_only_result_fields(monkeypatch, tmp_path, task):
    result, evidence = _invoke_daily(monkeypatch, tmp_path, _events(task), task)
    assert result.status == "ok" and result.session_id == "test-session" and result.model is None
    assert result.usage == {"input_tokens": 83, "cached_input_tokens": 11}
    assert evidence == {"searches": 1, "queries": ["one", "two"], "urls": ["https://example.org/news"],
                        "titles": {"https://example.org/news": "來源"},
                        "events": [{"queries": ["one", "two"], "urls": ["https://example.org/news"],
                                    "titles": {"https://example.org/news": "來源"}}]}


@pytest.mark.parametrize("kind", ["command_execution", "file_change", "mcp_tool_call", "collab_tool_call",
                                  "unknown", "web_search", "tool_call"])
@pytest.mark.parametrize("task", ["poll", "prescreen"])
def test_forbidden_items_fail_the_whole_step(monkeypatch, tmp_path, kind, task):
    events = _events(task, search=task == "poll")
    events.insert(-2, {"type": "item.completed", "item": {"type": kind, "id": "x", "tool": "exec"}})
    result, _ = _invoke_daily(monkeypatch, tmp_path, events, task)
    assert result.status == "capability_violation" and result.structured is None


def test_completed_search_without_hits_counts_as_searched(monkeypatch, tmp_path):
    events = _events("poll")
    events[5]["item"].update(status="completed", results=[])
    result, record = _invoke_daily(monkeypatch, tmp_path, events)
    assert result.status == "ok" and record["searches"] == 1 and record["urls"] == []


@pytest.mark.parametrize("bad", ["missing", "wrong_call", "not_search", "duplicate", "bare_exec", "extra",
                                 "failed_search", "failed_wrapper", "failed_turn",
                                 "malformed", "wrong_schema", "missing_results", "nonzero"])
def test_search_refuses_unverifiable_turn(monkeypatch, tmp_path, bad):
    events = _events("poll", search=bad != "missing")
    if bad == "wrong_call":
        events[5]["item"]["call_id"] = "foreign"
    elif bad == "not_search":
        events[5]["item"]["action"]["type"] = "openPage"
    elif bad == "duplicate":
        events.insert(-2, events[-2])
    elif bad == "bare_exec":
        del events[4:6]
    elif bad == "extra":
        events.append({"type": "error"})
    elif bad == "malformed":
        events[-2]["item"]["text"] = '{"results":[],"results":[]}'
    elif bad == "wrong_schema":
        events[-2]["item"]["text"] = '{"flags":[]}'
    elif bad == "missing_results":
        del events[5]["item"]["results"]
    elif bad == "failed_search":
        events[5]["item"].update(status="failed", results=[])
    elif bad == "failed_wrapper":
        events[6]["item"] = {**events[6]["item"], "error": "tool error"}
    elif bad == "failed_turn":
        events[-1]["status"] = "failed"
    result, _ = _invoke_daily(monkeypatch, tmp_path, events, exit_code=int(bad == "nonzero"))
    assert result.status != "ok" and result.structured is None
    if bad == "bare_exec":
        assert result.error == "工具呼叫結束前沒有已配對的搜尋事件"
    if bad == "not_search":
        assert result.error == "搜尋回合出現非關鍵字搜尋動作"


@pytest.mark.parametrize("forbidden", [".git", ".codex", ".agents", "AGENTS.md", "AGENTS.override.md"])
def test_no_inherited_workspace_files(monkeypatch, tmp_path, forbidden):
    monkeypatch.delenv("STOCKBOT_WRITER_OWNER", raising=False)
    work = tmp_path / "empty"
    work.mkdir()
    (tmp_path / forbidden).touch()
    with pytest.raises(ValueError, match="unsafe_cwd"):
        probe._preflight(work, {})


@pytest.mark.parametrize("failed", [True, False])
def test_failed_turn_or_missing_search_retains_reported_usage(monkeypatch, tmp_path, failed):
    events = _events("poll", search=False)
    if failed:
        events[-1]["type"] = "turn.failed"
    events[-1]["usage"].update(output_tokens=-1, reasoning_output_tokens=True)
    result, _ = _invoke_daily(monkeypatch, tmp_path, events)
    assert result.status == "failed" and result.error and result.structured is None
    assert result.session_id == "test-session" and result.model is None
    assert result.usage == {"input_tokens": 83, "cached_input_tokens": 11}


def test_drain_cannot_start_codex(monkeypatch, tmp_path):
    monkeypatch.setenv("STOCKBOT_WRITER_OWNER", "scheduled_drain")
    result = probe.run_codex("test", task="triage", argv=[], cwd=tmp_path, env={}, timeout_minutes=1)
    assert result.status == "capability_violation" and result.session_id is None

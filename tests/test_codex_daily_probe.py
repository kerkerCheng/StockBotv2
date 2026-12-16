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
    monkeypatch.setattr(probe.shutil, "which", lambda _: str(Path.home() / "fake-codex.exe"))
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
    assert args[args.index("--sandbox") + 1] == "read-only"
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
        assert not hasattr(invocation, "run")
        assert ("搜尋網址" in invocation.blocked_reason) == (task in ("radar", "poll"))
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

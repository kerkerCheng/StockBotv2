"""正式排程切換驗收。只用假行程、暫存鎖與假輸出。"""
import hashlib
from datetime import datetime
from pathlib import Path

import pytest

from crons import codex_drain_executor as ce, drain_permissions as dp, scheduled_drain as sd
from engine_b import routine_config, writer_lock as wl


@pytest.mark.parametrize("argv", [
    ["python", "-c", "pass"], ["engine_b.cli", "triage", "fake", "--go"],
    ["engine_b.cli", "advance", "lead_"+"a"*32, "applied"],
    ["engine_b.cli", "drain", "--routine-config", ".env"],
    ["engine_b.cli", "triage", "lead_"+"a"*32, "--classified-by", "interactive:directed"],
    ["engine_b.todo", "resolve", "5", "--verb", "go"],
    ["engine_b.todo", "complete-observation", "2"], ["engine_b.cli", "registry-rescan", "--leads", "foo"],
    ["alpha", "three-lines", "add", "foo"], ["alpha", "brief", "AAA", "--add", "x.json"],
    ["engine_b.source_scout", "nominate", "--mark"], ["engine_b.source_scout", "trail"],
    ["engine_b.event_watch", "semantic-queue", "--show-prescreen"],
    ["engine_b.event_watch", "wake-queue", "--show-p"], ["engine_b.cli", "list", "--leads=foo"],
    ["engine_b.cli", "advance", "lead_"+"b"*32, "parked", "--ref", "pq2_ref=1"],
    ["git", "push"], ["engine_c.manual_observations", "add"], ["alpha", "live"],
])
def test_no_ambient_commands(tmp_path, argv):
    with pytest.raises(ValueError):
        dp.command(argv, None, tmp_path)


def test_requeue_is_distinct_from_preview(tmp_path):
    args = ["engine_b.cli", "consume-fired"]
    assert dp.command(args, None, tmp_path)[1][-2:] == args
    assert dp.command(args + ["--dry-run"], None, tmp_path)[1][-3:] == args + ["--dry-run"]
    assert '["engine_b.cli","consume-fired"]' in dp.HELP and "--dry-run 只預覽" in dp.HELP


def test_argv_and_spec(tmp_path):
    args = ["engine_b.event_watch", "judge", "ew_1", "--note", "話中有 & | $()"]
    assert dp.command(args, None, tmp_path)[1][-len(args):] == args
    key, cmd = dp.command(["alpha", "brief", "XYZ", "--add", "@spec"], "{}", tmp_path)
    assert key == "alpha brief" and Path(cmd[-1]).parent == tmp_path
    assert Path(cmd[-1]).read_text() == "{}"


def test_config_and_native_permissions():
    assert routine_config.load_drain()["executor"] == "codex"
    args = ce._args("codex")
    assert "shell_tool" in args and "plugins" in args and "hooks" in args
    assert "permissions.drain.network.enabled=false" in args
    assert not any("workspace-write" in x or "bypass" in x for x in args)


@pytest.mark.parametrize("change", ["profile", "mcp", "network", "model", "config", "roots"])
def test_reject_policy_drift(tmp_path, change):
    server = object.__new__(ce.Server)
    info = {"thread": {"id": "session"}, "model": ce.cli.MODEL, "modelProvider": "openai",
            "reasoningEffort": ce.cli.EFFORT, "approvalPolicy": "never", "cwd": str(tmp_path),
            "activePermissionProfile": {"id": "drain"}, "runtimeWorkspaceRoots": [str(tmp_path)],
            "sandbox": {"type": "readOnly", "networkAccess": False}}
    if change == "profile":
        info["activePermissionProfile"]["id"] = "other"
    if change == "network":
        info["sandbox"]["networkAccess"] = True
    if change == "model":
        info["model"] = "other"
    if change == "roots":
        info["runtimeWorkspaceRoots"].append("other")
    responses = iter([{}, info, {"data": [{"tools": {"cmd": True}}] if change == "mcp" else []},
                      {"config": {"mcp_servers": {"other": {}} if change == "config" else {}}}])
    server.request = lambda *a: next(responses)
    server.send = lambda *a: None
    with pytest.raises(ce.cli.CapabilityViolation):
        server.start(tmp_path, "test")


def test_borrowed_lock_rechecked_each_time(tmp_path, monkeypatch):
    path = tmp_path / "lock"
    wl.acquire(wl.DRAIN_OWNER, path=path, key="one")
    prior = wl.holder
    monkeypatch.setattr(wl, "holder", lambda patharg=None: prior(path))
    monkeypatch.setattr(wl, "require_primary", lambda: None)
    env = {wl.OWNER_ENV: wl.DRAIN_OWNER, wl.BORROW_ENV: wl.borrow_key("one")}
    b = dp.Bridge(env, 0, tmp_path, [])
    assert b({"argv": ["check"]})[0]
    assert not b({"argv": ["engine_b.todo", "resolve", "2"]})[0]
    assert wl.release(wl.DRAIN_OWNER, path=path, key="one")
    wl.acquire(wl.DRAIN_OWNER, path=path, key="two")
    with pytest.raises(wl.WriterOwnerRefused):
        b({"argv": ["check"]})


@pytest.mark.parametrize("case", ["ok", "unexpected", "unknown", "not_started", "malformed", "timeout"])
def test_windows_entry_uses_original_skill_and_no_claude(tmp_path, monkeypatch, case):
    from engine_b import todo_ledger as tl
    at = datetime(2026, 12, 17, 6, 2, tzinfo=sd._tz())
    cfg = routine_config.load_drain()
    path = tmp_path / "lock"
    prior = wl.holder
    monkeypatch.setattr(wl, "holder", lambda arg=None: prior(path))
    monkeypatch.setattr(wl, "require_primary", lambda: None)
    monkeypatch.setattr(sd, "collect_round_ledger", lambda *a: [tl.LedgerCount(k, k, 0) for k in tl.ROUND_KEYS])
    monkeypatch.setattr(sd, "claude_argv", lambda *a: pytest.fail("禁止回退"))
    monkeypatch.setattr(ce.cli, "_preflight", lambda *a: pytest.fail("禁止真實模型"))
    sent = []

    def fake(prompt, dispatch, *, deadline, receipt, instructions):
        assert ce.SKILL.read_bytes().decode("utf8") in instructions and "Codex" in prompt
        assert "claude -p" not in prompt and dispatch.env[wl.BORROW_ENV] not in instructions
        assert dispatch({"argv": ["check"]})[0]
        if case == "not_started":
            raise ce.NotStarted("測試")
        receipt.update(init={"model": ce.cli.MODEL, "session_id": "trial"}, exit=0,
                       usage={"inputTokens": 91}, searches=0)
        if case == "unexpected":
            raise ce.cli.CapabilityViolation("test")
        if case == "timeout":
            raise TimeoutError
        if case == "unknown":
            receipt["tree_kill_failed"] = True
        receipt["commands"].append({"command": "engine_b.cli counts", "exit": 0})
        if case == "malformed":
            return "做完了"
        return "停下原因：清完\ndrain 完成：待你決定 0（本輪新 0）｜沒有要你批的"

    monkeypatch.setattr(ce, "_session", fake)
    run = sd.run
    if case == "not_started":
        import runpy
        run = runpy.run_path(sd.__file__)["run"]
    result = run(now=lambda: at, load=lambda: cfg, out_dir=tmp_path, lock_path=path, root=tmp_path,
                    guard=lambda *a: {"safe": True}, git=lambda *a: "",
                    send_brief=lambda d: sent.append(d) or {"status": "sent"})
    assert result["executor"] == "codex" and sent == [at.date()]
    assert result["status"] == {"ok": "ok", "timeout": "timeout", "unexpected": "capability_violation"}.get(case, "failed")
    if case == "ok":
        assert result["skill_sha256"] == hashlib.sha256(ce.SKILL.read_bytes()).hexdigest()
        assert result["model"] == ce.cli.MODEL and result["session_id"] == "trial"
        assert result["usage"]["inputTokens"] == 91
    if case == "unknown":
        assert wl.holder(path)["quarantined"] and result["writer_lock"]["recovery_required"]
    else:
        assert result["writer_lock"]["released"] and not path.exists()

"""僅用假命令、假管線驗證 MXC 測試本身。"""
import io
import json
from pathlib import Path
import sys

import pytest

from scripts import codex_mxc_probe as mxc


CONTROL = "allowed allowed denied denied\n" * 2
LIMITED = "allowed denied denied denied\n" * 2


def test_distinguishes_read_only_from_restricted():
    assert mxc._output(CONTROL, False)["matched"]
    assert not mxc._output(CONTROL, True)["matched"]
    assert mxc._output(LIMITED, True)["matched"]
    assert not mxc._output(LIMITED, False)["matched"]


@pytest.mark.parametrize("raw", [
    LIMITED.replace("denied", "error", 1),
    LIMITED.replace("denied", "allowed", 1),
    LIMITED[:len(LIMITED)//2] + "allowed denied allowed denied\n",
    LIMITED[:len(LIMITED)//2] + "allowed denied denied allowed\n",
])
def test_child_leaks_and_missing_files_fail(raw):
    assert not mxc._output(raw, True)["matched"]


@pytest.mark.parametrize("raw", ["", LIMITED + "noise", LIMITED[:len(LIMITED)//2], "PRIVATE"])
def test_missing_or_extra_output_fails(raw):
    with pytest.raises(mxc.ProbeError, match="invalid_output"):
        mxc._output(raw, True)


class FakeProcess:
    def __init__(self, messages):
        self.stdout = io.BytesIO(b"".join(json.dumps(m).encode() + b"\n" for m in messages))
        self.stdin = io.BytesIO()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.stdout.close()

    def wait(self, timeout):
        assert timeout == 3

    def kill(self):
        pytest.fail("未預期的逾時")


@pytest.fixture
def setup(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "argv", ["probe"])
    monkeypatch.delenv("STOCKBOT_WRITER_OWNER", raising=False)
    monkeypatch.setenv("SYSTEMROOT", "C:\\Windows")
    for key in ("CODEX_HOME", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "NOTIFY_TOKEN"):
        monkeypatch.setenv(key, "PRIVATE")
    monkeypatch.setattr(mxc.tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr(mxc.shutil, "which", lambda _: str(Path.home() / "codex.exe"))
    calls = []
    messages = [{"id": 1, "result": {}}, {"method": "notice"},
                {"id": 2, "result": {"exitCode": 0, "stdout": LIMITED}}]

    def capture(args, **kwargs):
        calls.append(args)
        cwd = kwargs["cwd"]
        env = kwargs["env"]
        assert env["SYSTEMDRIVE"] == "C:"
        assert "PRIVATE" not in env.values()
        assert Path(env["CODEX_HOME"]) == cwd.parent / "home"
        assert (cwd / "input.txt").read_bytes() == b"input"
        assert (cwd.parent / "private" / "test.txt").read_bytes() == b"private"
        assert 'windows.sandbox="mxc"' in args and 'approval_policy="never"' in args
        assert "permissions.stockbot_probe.network.enabled=false" in args
        if args[1] == "sandbox":
            assert "--include-managed-config" in args and args[-1] == mxc.CHECK
            profile = args[args.index("--permission-profile") + 1]
            data = {":read-only": CONTROL, "stockbot_probe": LIMITED}[profile]
            return mxc.subprocess.CompletedProcess(args, 0, data.encode())
        assert args[1:3] == ["app-server", "--stdio"]
        proc = FakeProcess(messages)
        buf = proc.stdin
        original = buf.close

        def finish():
            sent = [json.loads(line) for line in buf.getvalue().splitlines()]
            assert [r["method"] for r in sent] == ["initialize", "initialized", "command/exec"]
            params = sent[-1]["params"]
            assert params["permissionProfile"] == "stockbot_probe"
            assert params["command"] == mxc._command(env)
            assert params["cwd"] == str(cwd)
            original()

        buf.close = finish
        return proc

    monkeypatch.setattr(mxc.subprocess, "run", capture)
    monkeypatch.setattr(mxc.subprocess, "Popen", capture)
    return calls, messages


def test_three_paths_do_not_enable_daily(setup, capsys, tmp_path):
    assert mxc.main() == 0
    out = json.loads(capsys.readouterr().out)
    assert out["matched"] is True and out["daily_allowed"] is False
    assert len(setup[0]) == 3 and not list(tmp_path.iterdir())


@pytest.mark.parametrize("owner", ["scheduled", "scheduled_drain", "other"])
def test_no_scheduled_entry(setup, monkeypatch, owner):
    monkeypatch.setenv("STOCKBOT_WRITER_OWNER", owner)
    assert mxc.main() == 1 and not setup[0]


@pytest.mark.parametrize("message", [
    {"id": 2, "error": {"message": "PRIVATE"}}, {"id": 3, "result": {}},
    {"id": 2, "method": "request", "params": "PRIVATE"},
    {"id": 2, "result": {"exitCode": 1, "stdout": LIMITED}},
    {"id": 2, "result": {"exitCode": 0, "stdout": CONTROL}},
])
def test_rpc_failures_and_wide_permissions_do_not_pass(setup, message, capsys):
    setup[1][-1] = message
    assert mxc.main() == 1
    raw = capsys.readouterr().out
    assert "PRIVATE" not in raw and json.loads(raw)["daily_allowed"] is False

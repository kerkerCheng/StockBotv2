"""Codex App Server 帳號探針。全程假管線，不讀本機帳號。"""
import io
import json
from pathlib import Path
import sys

import pytest

from scripts import codex_app_probe as app


class Pipe(io.BytesIO):
    def close(self):
        self.calls = [json.loads(line) for line in self.getvalue().splitlines()]
        super().close()


class Process:
    def __init__(self, replies):
        self.stdin = Pipe()
        self.stdout = io.BytesIO(b"".join(json.dumps(x).encode() + b"\n" for x in replies))
        self.stopped = False

    def wait(self, timeout):
        assert timeout <= 3
        self.stopped = True
        return 0


@pytest.fixture
def setup(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "argv", ["codex_app_probe"])
    monkeypatch.setattr(app.tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr(app.shutil, "which", lambda _: str(Path.home() / "codex.exe"))
    monkeypatch.delenv("STOCKBOT_WRITER_OWNER", raising=False)
    for key in ("OPENAI_API_KEY", "CODEX_API_KEY", "ANTHROPIC_API_KEY", "CODEX_HOME", "NOTIFY_TOKEN"):
        monkeypatch.setenv(key, "PRIVATE")
    replies = [
        {"id": 1, "result": {}},
        {"method": "notice", "params": {"text": "PRIVATE"}},
        {"id": 3, "result": {"account": {"type": "chatgpt", "email": "PRIVATE", "planType": "plus"}}},
        {"id": 4, "result": {"ordinaryUsageAllowed": False, "accountId": "PRIVATE",
                             "rateLimits": {"planType": "plus",
                                            "primary": {"usedPercent": 13, "windowDurationMins": 300},
                                            "secondary": {"usedPercent": 80, "windowDurationMins": 10080,
                                                          "resetsAt": 1800000000}}}},
    ]
    procs = []

    def popen(argv, **kwargs):
        assert "PRIVATE" not in kwargs["env"].values()
        assert not list(kwargs["cwd"].iterdir())
        assert argv[1:3] == ["app-server", "--stdio"]
        assert {'web_search="disabled"', 'sandbox_mode="read-only"', 'approval_policy="never"'} <= set(argv)
        assert kwargs["stderr"] == app.subprocess.DEVNULL
        procs.append(Process(replies))
        return procs[-1]

    monkeypatch.setattr(app.subprocess, "Popen", popen)
    return replies, procs


def check(capsys, status):
    assert app.main() == status
    raw = capsys.readouterr().out
    assert "PRIVATE" not in raw
    report = json.loads(raw)
    assert report["daily_allowed"] is False
    return report


def test_account_only_and_redaction(setup, capsys):
    replies, procs = setup
    report = check(capsys, 0)
    assert report["ordinary_usage_allowed"] is False
    assert report["plan"] == "plus"
    assert report["windows"][0] == {"used_pct": 13, "minutes": 300, "resets_at": None}
    assert report["windows"][1]["minutes"] == 10080
    assert report["windows"][1]["resets_at"]
    proc, = procs
    assert proc.stopped
    assert [c["method"] for c in proc.stdin.calls] == [
        "initialize", "initialized", "account/read", "account/rateLimits/read"]
    assert proc.stdin.calls[2]["params"] == {"refreshToken": False}


@pytest.mark.parametrize("plan, expected", [(None, None), ("PRIVATE", "other")])
def test_missing_and_unrecognized_plans_are_distinct(setup, capsys, plan, expected):
    replies, _ = setup
    replies[2]["result"]["account"]["planType"] = plan
    replies[3]["result"]["rateLimits"].pop("planType")
    assert check(capsys, 0)["plan"] == expected


def test_absence_is_not_zero_or_permission(setup, capsys):
    result = setup[0][-1]["result"]
    del result["ordinaryUsageAllowed"]
    result["rateLimits"]["primary"] = None
    report = check(capsys, 0)
    assert report["ordinary_usage_allowed"] is None
    assert len(report["windows"]) == 1 and report["windows"][0]["minutes"] == 10080


@pytest.mark.parametrize("owner", ["scheduled", "scheduled_drain", "other"])
def test_no_scheduler(setup, capsys, monkeypatch, owner):
    monkeypatch.setenv("STOCKBOT_WRITER_OWNER", owner)
    check(capsys, 1)
    assert not setup[1]


@pytest.mark.parametrize("bad", [None, True, -1, 101, "PRIVATE"])
def test_bad_percent_fails(setup, capsys, bad):
    setup[0][-1]["result"]["rateLimits"]["primary"]["usedPercent"] = bad
    assert check(capsys, 1)["error"] == "invalid_usage"


@pytest.mark.parametrize("bad", [{"id": 3, "result": {"account": {"type": "apiKey"}}},
                                 {"id": 3, "error": {"message": "PRIVATE"}},
                                 {"id": 3, "method": "unexpected", "params": {"token": "PRIVATE"}},
                                 {"id": 4, "result": {}}, None])
def test_bad_rpc_never_queries_limits(setup, capsys, bad):
    replies, procs = setup
    replies[2:] = [] if bad is None else [bad]
    check(capsys, 1)
    assert procs[0].stopped
    assert procs[0].stdin.calls[-1]["method"] == "account/read"


def test_model_turn_forbidden(setup, tmp_path):
    with app._server("fake", tmp_path, {}) as request:
        with pytest.raises(app.ProbeError, match="unsupported_method"):
            request("turn/start")
    assert len(setup[1][0].stdin.calls) == 2

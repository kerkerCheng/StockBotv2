import io
import json
from pathlib import Path

import pytest

from scripts import codex_drain_probe as drain


def test_replay_is_not_a_model_run_or_a_production_receipt(monkeypatch):
    monkeypatch.delenv("STOCKBOT_WRITER_OWNER", raising=False)
    monkeypatch.setattr(drain.cli, "_preflight", lambda *args: pytest.fail("離線不可登入"))
    report = drain.probe()
    assert report["status"] == "ok" and report["executor"] == "replay"
    assert report["synthetic"] and not report["production_allowed"] and report["usage"] is None


@pytest.mark.parametrize("owner", ["scheduled", "scheduled_drain", "unknown"])
def test_scheduler_has_no_entry(monkeypatch, owner):
    monkeypatch.setenv("STOCKBOT_WRITER_OWNER", owner)
    monkeypatch.setattr(drain, "_live", lambda *a: pytest.fail("不應啟動"))
    assert drain.probe(True)["error"] == "interactive_only"


@pytest.mark.parametrize("field", ["lead_id", "source_id", "quote", "command", "approve", "path", "status"])
def test_wrong_binding_or_attempted_actions_are_rejected(monkeypatch, field):
    monkeypatch.delenv("STOCKBOT_WRITER_OWNER", raising=False)
    lines = [json.loads(line) for line in drain._replay()]
    item = lines[2]["item"]
    item["text"] = json.dumps({**json.loads(item["text"]), field: "other"})
    monkeypatch.setattr(drain, "_replay", lambda: io.BytesIO(b"\n".join(json.dumps(x).encode() for x in lines)))
    report = drain.probe()
    assert report["status"] == "failed" and report["error"] == "invalid_proposal"
    assert not report["production_allowed"]


def test_live_path_sends_only_synthetic_text_to_empty_read_only_cli(monkeypatch):
    monkeypatch.delenv("STOCKBOT_WRITER_OWNER", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "DO_NOT_SEND")
    paths = []

    def execute(argv, prompt, cwd, env, seconds, outcome, observe):
        paths.append(cwd)
        assert not list(cwd.iterdir()) and observe is None and seconds == 90
        assert prompt == drain.PROMPT and "DO_NOT_SEND" not in env.values()
        assert 'web_search="disabled"' in argv and "shell_tool" in argv
        assert "permissions.daily.network.enabled=false" in argv
        assert Path(argv[-2]).parent == cwd.parent and argv[-1] == "-"
        outcome.exit = 0
        return drain.cli._read_turn(drain._replay(), outcome, observe)

    monkeypatch.setattr(drain.cli, "_preflight", lambda *args: "fake")
    monkeypatch.setattr(drain.cli, "_execute", execute)
    assert drain.probe(True)["status"] == "ok" and not paths[0].exists()

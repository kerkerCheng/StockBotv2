"""互動補跑分類（scripts/triage_catchup.py）：與 daily ⑥⑦a⑦b 同一條路；沒持互動 writer lock 就不跑（⑦b 會寫 lead registry）。"""
from __future__ import annotations

import importlib.util
import sys
import json
from types import SimpleNamespace

import pytest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def _load():
    spec = importlib.util.spec_from_file_location("triage_catchup", ROOT / "scripts" / "triage_catchup.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_refuses_to_run_without_the_interactive_writer_lock(tmp_path, monkeypatch, capsys):
    from engine_b import writer_lock

    catchup = _load()
    monkeypatch.setattr(writer_lock, "holder", lambda *a, **k: None)
    assert catchup.main(["--out", str(tmp_path)]) == 2
    assert "writer lock" in capsys.readouterr().err
    monkeypatch.setattr(writer_lock, "holder", lambda *a, **k: {"owner": "scheduled", "expires_at": "2999-01-01T00:00:00+00:00"})
    assert catchup.main(["--out", str(tmp_path)]) == 2
    monkeypatch.setattr(writer_lock, "holder", lambda: {"owner": "interactive", "expires_at": "2999-01-01T00:00:00Z"})
    assert catchup.main(["--out", str(tmp_path)]) == 2  # 只有角色的舊鎖不代表持有權。


@pytest.mark.parametrize("executor,prefix", [("codex", "codex-exec"), ("claude", "claude-p")])
@pytest.mark.parametrize("failed", [False, True])
def test_it_uses_the_same_llm_path_as_the_daily(tmp_path, monkeypatch, executor, prefix, failed):
    from crons import codex_step, llm_step
    from engine_b import routine_config, writer_lock

    monkeypatch.delenv("STOCKBOT_WRITER_OWNER", raising=False)
    monkeypatch.delenv(writer_lock.BORROW_ENV, raising=False)
    monkeypatch.setattr(writer_lock, "LOCK_PATH", tmp_path / "lock.json")
    cfg = routine_config.load_llm()
    cfg.update(executor=executor, cwd_path=tmp_path / "empty")
    monkeypatch.setattr(routine_config, "load_llm", lambda: cfg)
    catchup = _load()
    applied = []

    def run(argv, **kwargs):
        if "--triage-batch" in argv:
            return SimpleNamespace(returncode=0, stdout='[{"lead_id":"L"}]', stderr="")
        assert "triage-apply" in argv
        data = json.loads(Path(argv[argv.index("--file") + 1]).read_text(encoding="utf8"))
        assert data["run_id"] == argv[-1]
        applied.extend(data["items"])
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    def fake(prompt, *, argv, **kw):
        assert prompt == llm_step.compose_triage_prompt([{"lead_id": "L"}])
        if executor == "codex":
            assert not argv and kw["task"] == "triage"
        else:
            assert "--tools" in argv and argv[argv.index("--tools") + 1] == ""
        return llm_step.LlmOutcome(status="failed" if failed else "ok", session_id="S",
                                   structured={"items": [{"lead_id": "L"}]})

    monkeypatch.setattr(catchup.subprocess, "run", run)
    monkeypatch.setattr(codex_step, "run_codex", fake)
    monkeypatch.setattr(llm_step, "run_claude", fake)
    with writer_lock.hold(writer_lock.INTERACTIVE_OWNER):
        assert catchup.main(["--out", str(tmp_path)]) == int(failed)
    assert applied == ([] if failed else [{"lead_id": "L", "decided_by": prefix + ":S"}])
    assert (tmp_path / "triage_result.json").exists() != failed

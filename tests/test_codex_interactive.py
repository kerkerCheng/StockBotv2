"""互動試跑、額度查詢與手動回復。全程假模型，不碰正式資料。"""
import json

import pytest

from crons import codex_step, llm_step, llm_quota
from engine_b import routine_config
from scripts import codex_app_probe, trial_daily_brief as trial


def test_codex_does_not_require_claude_but_switching_back_does(tmp_path):
    path = tmp_path / "cfg.json"
    config = json.loads(routine_config.DEFAULT_CONFIG.read_text(encoding="utf8"))
    config["llm"]["executor"] = "codex"
    for key in ("claude_model", "claude_effort", "claude_path", "step_models"):
        config["llm"].pop(key, None)
    path.write_text(json.dumps(config), encoding="utf8")
    assert routine_config.load_llm(path)["executor"] == "codex"
    config["llm"]["executor"] = "claude"
    path.write_text(json.dumps(config), encoding="utf8")
    with pytest.raises(ValueError, match="claude_model"):
        routine_config.load_llm(path)


def test_quota_reads_actual_windows_without_a_model_or_claude(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(routine_config, "load_llm", lambda: {"executor": "codex"})
    monkeypatch.setattr(llm_quota, "probe", lambda *a, **k: pytest.fail("不可呼叫 Claude"))
    monkeypatch.setattr(codex_app_probe, "probe", lambda: {"windows": [
        {"minutes": 10080, "used_pct": 85, "resets_at": None},
        {"minutes": 90, "used_pct": 0, "resets_at": None}]})
    assert llm_quota.main(["--probe", "--json", "--record-dir", str(tmp_path)]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["usage"] is None and data["probe"]["executor"] == "codex"
    assert data["probe"]["usage"]["windows"]["seven_day"]["utilization"] == 0.85
    assert "90 分鐘 0%" in data["probe"]["line"] and "5 小時 未回報" in data["probe"]["line"]


def test_quota_error_redacted_no_fallback(monkeypatch):
    def bad():
        raise ValueError("PRIVATE")
    monkeypatch.setattr(codex_app_probe, "probe", bad)
    result = llm_quota._codex_quota()
    assert result["status"] == "failed" and result["error"] == "ValueError" and result["rate_limit"] is None


@pytest.mark.parametrize("task", ["radar", "digest"])
def test_trial_uses_correct_search_policy_and_fails_closed(tmp_path, monkeypatch, task):
    def fake(prompt, *, argv, **kwargs):
        assert not argv and kwargs["task"] == task
        if task == "radar":
            assert kwargs["tools"] == llm_step.RADAR_TOOLS
            kwargs["observe"]({"action": {"type": "search", "query": "q"}, "results": []})
        else:
            assert "observe" not in kwargs and "tools" not in kwargs
        return llm_step.LlmOutcome(status="ok", session_id="s", structured=codex_step.SAMPLES[task])

    monkeypatch.setattr(codex_step, "run_codex", fake)
    monkeypatch.setattr(llm_step, "run_claude", lambda *a, **k: pytest.fail("不可呼叫 Claude"))
    cfg = {"executor": "codex", "cwd_path": tmp_path}
    got = trial._run(cfg, task, "synthetic", timeout=1)
    if task == "radar":
        assert got["collector"].queries == ["q"]
    else:
        assert got["collector"] is None
    monkeypatch.setattr(codex_step, "run_codex", lambda *a, **k: llm_step.LlmOutcome(status="timeout"))
    with pytest.raises(SystemExit, match="timeout"):
        trial._run(cfg, task, "synthetic", timeout=1)

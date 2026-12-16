"""Phase 9A Step 9A.4 契約測試：分步模型彈性（預設全留 opus+xhigh）、triage 擋純轉述、todo_ledger 瘦身與收窄。"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _write_llm_cfg(tmp_path: Path, llm_patch: dict) -> Path:
    cfg = json.loads((ROOT / "config" / "daily_routine.json").read_text(encoding="utf-8"))
    cfg["llm"] = {**cfg["llm"], "executor": "claude", "cwd": str(tmp_path / "llm_cwd"), **llm_patch}
    path = tmp_path / "daily_routine.json"
    path.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
    return path


def test_real_daily_routine_keeps_opus_xhigh_for_every_llm_task() -> None:
    from crons import llm_step
    from engine_b.routine_config import LLM_STEP_TASKS, load_llm

    llm = load_llm()
    assert llm["claude_model"] == "opus"
    assert llm["claude_effort"] == "xhigh"
    # Phase 9E Step 9E.4 第 7 點：預篩明寫 opus＋xhigh（日後頂層降級時它不跟著降）；其餘照舊繼承頂層。
    # 9E.6：線索分流照 plan 走 Sonnet（影子量過才放行；9E.9 量不過才換 Opus）——唯一一個明寫降級的步驟。
    assert llm["step_models"] == {"prescreen": {"claude_model": "opus", "claude_effort": "xhigh"},
                                  "lead_split": {"claude_model": "sonnet", "claude_effort": "high"}}
    for task in LLM_STEP_TASKS:
        expected = ("sonnet", "high") if task == "lead_split" else ("opus", "xhigh")
        assert llm_step.resolve_step_model(llm, task) == expected, task


def test_step_models_overrides_only_target_task_and_inherits_missing_fields(tmp_path: Path) -> None:
    from crons import llm_step
    from engine_b.routine_config import load_llm

    path = _write_llm_cfg(tmp_path, {
        "step_models": {
            "triage": {"claude_model": "sonnet", "claude_effort": "high"},
            "digest": {"claude_effort": "medium"},
            "poll": {"claude_model": "sonnet"},
        },
    })
    llm = load_llm(path, repo_root=tmp_path / "repo")
    assert llm_step.resolve_step_model(llm, "triage") == ("sonnet", "high")
    assert llm_step.resolve_step_model(llm, "digest") == ("opus", "medium")
    assert llm_step.resolve_step_model(llm, "poll") == ("sonnet", "xhigh")
    assert llm_step.resolve_step_model(llm, "prescreen") == ("opus", "xhigh")
    assert llm_step.resolve_step_model(llm, "radar") == ("opus", "xhigh")


@pytest.mark.parametrize("bad_step_models, match", [
    ("sonnet", "必須是 object"),
    ({"unknown_step": {"claude_model": "sonnet"}}, "未知步驟"),
    ({"triage": "sonnet"}, "必須是 object"),
    ({"triage": {"model": "sonnet"}}, "不認識的鍵"),
    ({"triage": {"claude_model": "  "}}, "不可為空"),
    ({"triage": {"claude_effort": "turbo"}}, "claude_effort"),
])
def test_load_llm_rejects_invalid_step_models_fail_closed(tmp_path: Path, bad_step_models, match: str) -> None:
    from engine_b.routine_config import load_llm

    path = _write_llm_cfg(tmp_path, {"step_models": bad_step_models})
    with pytest.raises(ValueError, match=match):
        load_llm(path, repo_root=tmp_path / "repo")


def test_daily_llm_propose_uses_per_step_model_in_argv_and_record(tmp_path: Path) -> None:
    from crons import daily_task as dt
    from crons import llm_step
    from engine_b.routine_config import load_llm

    path = _write_llm_cfg(tmp_path, {"step_models": {"triage": {"claude_model": "sonnet", "claude_effort": "high"}}})
    llm = load_llm(path, repo_root=tmp_path / "repo")
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    now = datetime(2026, 12, 7, 6, 0, tzinfo=timezone.utc)
    seen: list[list[str]] = []

    def fake_runner(prompt, *, argv, cwd, env, timeout_minutes, **kwargs):
        seen.append(list(argv))
        return llm_step.LlmOutcome(status="ok", structured={"items": []}, session_id="sess_1")

    run = dt.DailyRun(
        out_dir=out_dir,
        config_path=path,
        lock_path=tmp_path / "lock.json",
        clock=lambda: now,
        llm_runner=fake_runner,
    )
    run.llm = llm
    batch_path = Path(run._templates()["triage_batch"])
    batch_path.write_text(json.dumps({"run_id": run.run_id, "payload": [{"lead_id": "L1", "title": "x"}]}), encoding="utf-8")
    step = next(s for s in dt.DAILY_STEPS if s.llm_task == "triage")
    run._llm_propose(step, now)

    assert len(seen) == 1
    argv = seen[0]
    assert argv[argv.index("--model") + 1] == "sonnet"
    assert argv[argv.index("--effort") + 1] == "high"
    row = run.record["steps"][-1]
    assert row["status"] == "ok"
    assert row["configured_model"] == "sonnet" and row["configured_effort"] == "high"


def test_signal_triage_criteria_blocks_relay_without_new_fact() -> None:
    from crons import llm_step

    criteria = llm_step.triage_criteria()
    assert "relay_no_new_fact" in criteria
    assert "純轉述已公告舊聞" in criteria


def test_todo_ledger_has_24_focused_cells_and_fails_closed_on_broken_story_pages(monkeypatch) -> None:
    from datetime import date
    from alpha.providers import story_pages
    from engine_b import todo_ledger as tl

    # 9A.4 收成 24 格；Phase 9C Step 9C.2（使用者 2026-12-09 第 4 題）加「三條線卡該改版」一格＝25
    # 修訂 A9（2026-12-09 舊尺全拆）加被動格「敘事還在用舊尺」＝26（被動：計數、不進「下一步」）
    # Phase 9D（2026-12-14 使用者「go A」）加「找帳號的貼文還沒有去向」＝27（歸一輪；不是行政填空——每一則是一件還沒對過庫的事）
    assert len(tl.LEDGER) == 27 and "todo.three_lines_card" in tl.LEDGER_KEYS and "todo.retired_ruler" in tl.PASSIVE_KEYS
    assert "todo.scout_landing" in tl.ROUND_KEYS
    monkeypatch.setattr(story_pages, "current_pages", lambda: ({}, ["story_pages.jsonl:1: bad"]))
    board = {
        "counts": {},
        "holdings": {"status": "ok"},
        "groups": {"open": [{"ticker": "AAA", "company_id": "co:aaa", "going_concern": "unread"}], "held": []},
        "new_edges_check": {"status": "ok"},
        "reading_change_check": {"status": "ok", "unchecked": 0},
        "checkpoint_check": {"status": "ok", "filings": "ok", "calendar": "ok", "reason": None},
    }
    rows = {
        r.key: r
        for r in tl.collect(
            today=date(2026, 12, 7),
            leads_store={"leads": {}},
            watches=[],
            todo_items=[],
            hypotheses=[],
            briefs=[],
            reading_needs_reread=0,
            layer_note_reread=0,
            candidates=board,
            thesis_due=[],
            loaders={"classification_gaps": lambda: [], "undisposed": lambda: [], "parked_without_expiry": lambda: [],
                     "stale_lead_entities": lambda: 0, "story_page_gaps": lambda: [], "current_stories": lambda: {},
                     "admission_audit_ledger": lambda: ([], []), "pending_going_concern": lambda: {},
                     "three_line_cards": lambda: {"cards": [], "ledger_errors": []},
                     "scout_unlanded": lambda: ([], 0)},
        )
    }
    assert rows["todo.going_concern"].count is None and "壞行" in (rows["todo.going_concern"].reason or "")

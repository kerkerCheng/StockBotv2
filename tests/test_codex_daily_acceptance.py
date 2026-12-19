"""只在暫存目錄建立當日收據。提議與搜尋紀錄走 Daily 的正式序列化。"""
import json
from datetime import date, datetime, timezone

import pytest

from crons import codex_step, daily_task, llm_step
from engine_b import radar, routine_config
from scripts.codex_daily_acceptance import inspect_day


def _save(path, data):
    path.write_text(json.dumps(data), encoding="utf8")


@pytest.fixture
def run(tmp_path):
    out = tmp_path / "heartbeat"
    out.mkdir()
    (tmp_path / "empty.txt").write_text("合成", encoding="utf8")
    now = datetime(2026, 12, 17, 5, 10, tzinfo=timezone.utc)
    daily = daily_task.DailyRun(out_dir=out, clock=lambda: now)
    daily.llm = routine_config.load_llm()
    daily.llm.update(executor="codex", cwd_path=tmp_path / "empty")
    daily.radar = routine_config.load_radar()
    daily.record.update(llm_executor="codex", llm_model=codex_step.MODEL, llm_effort=codex_step.EFFORT,
                        status="completed", finished_at=now.isoformat(), schedule_check={"status": "match"},
                        writer_lock={"acquired": True})
    for step in daily_task.DAILY_STEPS:
        if step.kind != "llm":
            daily._step_row(step, status="ok", summary={"rejected": 0})
            continue
        task = step.llm_task
        spec = daily._llm_task(task)
        item = {"lead_id": "TEST-42", "watch_id": "W-TEST", "text_path": str(tmp_path / "empty.txt")}
        _save(spec["batch"], {"run_id": daily.run_id, "run_date": daily.date, spec["batch_key"]: [item]})

        def fake(*a, observe=None, **kwargs):
            if observe:
                observe({"action": {"type": "search", "query": "合成"}, "results": []})
            return llm_step.LlmOutcome(status="ok", session_id=task, structured=codex_step.SAMPLES[task],
                                       usage={"input_tokens": 5}, exit=0,
                                       codex_policy={"profile": "daily", "web_search": bool(observe)})
        daily.llm_runner = fake
        daily._llm_propose(step, now)
    _apply_radar(daily)
    for kind in ("heartbeat", "brief"):
        (out / f"{kind}_{daily.date}.md").write_text("ok", encoding="utf8")
    for kind, status in (("brief_send", "sent"), ("drain_trigger", "triggered"), ("drain_run", "running")):
        _save(out / f"{kind}_{daily.date}.json", {"date": daily.date, "status": status, "claimed_at": now.isoformat(),
                                                    "at": now.isoformat(), "started_at": now.isoformat(),
                                                    "finished_at": now.isoformat()})
    return daily


def _apply_radar(daily, *urls):
    spec = daily._llm_task("radar")
    proposals = json.loads(spec["result"].read_text(encoding="utf8"))
    if urls:
        batch = json.loads(spec["batch"].read_text(encoding="utf8"))
        batch["requests"][0]["max_items"] = 5
        _save(spec["batch"], batch)
        proposals["items"] = [dict(url=url, fact="新產線", scope="theme") for url in urls]
        proposals["no_material_change"] = False
        search = proposals["search_calls"][0]
        search.update(urls=["https://example.com/a"], titles={"https://example.com/a": "測試"})
        proposals["search"] = llm_step.merge_search_records([search])
        _save(spec["result"], proposals)
    rows = {s["key"]: s for s in daily.record["steps"]}
    rows["01c_radar_propose"]["proposed"] = len(proposals["items"])
    rows["01e_radar_apply"].update(radar.apply(
        spec["result"], spec["batch"], daily.run_id, store_path=daily.out_dir / "leads.json",
        receipt_dir=daily.out_dir, today=date.fromisoformat(daily.date)))
    daily.save_record()
    return daily.out_dir / f"radar_{daily.date}.json"


def check(run):
    return inspect_day(date.fromisoformat(run.date), run.out_dir)


def test_accepts_six_real_proposal_records_with_no_assumed_model(run):
    result = check(run)
    assert result["status"] == "ok", result
    assert all(t["actual_models"] == [] and t["usage_reported"] == 1 for t in result["tasks"].values())
    assert inspect_day(date(2026, 12, 18), run.out_dir)["status"] == "pending"


def test_radar_refusal_keeps_step_evidence_even_without_a_proposal(run):
    rows = {s["key"]: s for s in run.record["steps"]}
    rows["01c_radar_propose"]["status"] = "capability_violation"
    rows["01e_radar_apply"]["status"] = "skipped"
    run.record["capability_violation"] = True
    run._llm_task("radar")["result"].unlink()
    run.save_record()
    result = check(run)
    radar = result["tasks"]["radar"]
    assert result["status"] == "failed" and result["errors"] == ["模型回合或工具事件未通過檢查"]
    assert radar["steps"] == ["capability_violation", "ok", "skipped"]
    assert radar["calls"] == 1 and "缺本輪提議檔" in radar["errors"]


def test_radar_duplicate_is_accounted_for_but_other_rejections_still_fail(run):
    _apply_radar(run, "https://example.com/a", "https://EXAMPLE.com/a/#fragment")
    result = check(run)
    assert result["status"] == "ok", result
    task = result["tasks"]["radar"]
    assert task["apply"]["new"] == task["apply"]["rejected"] == task["deduplicated"] == 1
    _apply_radar(run, "https://example.com/a")  # 已在池內，整輪只有重複
    assert check(run)["status"] == "ok"
    _apply_radar(run, "https://example.com/a", "https://example.com/b")
    assert check(run)["status"] == "failed"


@pytest.mark.parametrize("damage", ["missing", "run", "date", "session", "count", "reason", "id",
                                     "url", "accepted", "daily", "negative", "bool", "other", "fact", "search"])
def test_duplicate_needs_matching_radar_receipt(run, damage):
    path = _apply_radar(run, "https://example.com/a", "https://example.com/a")
    receipt = json.loads(path.read_text(encoding="utf8"))
    row = next(s for s in run.record["steps"] if s["key"] == "01e_radar_apply")
    if damage == "missing":
        path.unlink()
    elif damage == "run":
        receipt["run_id"] = "old"
    elif damage == "date":
        receipt["date"] = "2026-12-16"
    elif damage == "session":
        receipt["sessions"] = []
    elif damage == "count":
        receipt["summary"]["duplicate"] = row["summary"]["duplicate"] = 2
    elif damage == "reason":
        receipt["rejected"][0]["reason"] = row["rejected"][0]["reason"] = "invalid"
    elif damage == "id":
        receipt["rejected"][0]["lead_id"] = row["rejected"][0]["lead_id"] = "unrelated"
    elif damage == "url":
        receipt["accepted"][0]["url"] = "https://example.com/b"
    elif damage == "accepted":
        receipt["accepted"].clear()
    elif damage == "daily":
        row["rejected"] = []
    elif damage in ("negative", "bool"):
        receipt["summary"]["new"] = row["summary"]["new"] = True if damage == "bool" else -1
    elif damage in ("fact", "search"):
        result = run._llm_task("radar")["result"]
        proposals = json.loads(result.read_text(encoding="utf8"))
        if damage == "fact":
            proposals["items"][1]["fact"] = ""
        else:
            proposals["search_calls"][0].update(urls=[], titles={})
            proposals["search"] = llm_step.merge_search_records(proposals["search_calls"])
        _save(result, proposals)
    else:
        next(s for s in run.record["steps"] if s["key"] == "07b_triage_apply")["summary"]["rejected"] = 1
    if damage != "missing":
        _save(path, receipt)
    run.save_record()
    assert check(run)["status"] == "failed"


@pytest.mark.parametrize("command", ["alpha brief", "engine_b.impact"])
def test_declined_command_needs_review_even_after_successful_reads(run, command):
    path = run.out_dir / f"drain_run_{run.date}.json"
    record = json.loads(path.read_text(encoding="utf8"))
    commands = [{"command": command, "status": "declined", "exit": None, "preview": False},
                {"command": "alpha brief", "status": "completed", "exit": 0, "preview": False}]
    _save(path, dict(record, status="ok", stopped_why="clear", commands=commands))
    result = check(run)
    assert result["status"] == "review"
    assert result["drain_declined"] == 1
    assert result["drain_brief_declined"] == int(command == "alpha brief")
    _save(path, dict(record, status="ok", stopped_why="clear", commands=commands[1:]))
    assert check(run)["status"] == "ok"


def test_clean_process_exit_does_not_hide_a_research_error(run):
    path = run.out_dir / f"drain_run_{run.date}.json"
    record = json.loads(path.read_text(encoding="utf8"))
    _save(path, dict(record, status="ok", stopped_why="error"))
    result = check(run)
    assert result["status"] == "review" and result["drain_stopped_why"] == "error"


@pytest.mark.parametrize("damage", ["integrity", "usage", "executor", "duplicate", "dropped", "stale",
                                     "session", "query", "apply", "health", "brief", "missing"])
def test_completed_does_not_certify_mismatched_records(run, damage):
    rows = {s["key"]: s for s in run.record["steps"]}
    if damage in ("stale", "session", "query"):
        path = run._llm_task("poll")["result"]
        data = json.loads(path.read_text(encoding="utf8"))
        if damage == "stale":
            data["run_id"] = "yesterday"
        elif damage == "session":
            data["search_calls"][0]["session_id"] = "wrong"
        else:
            data["search_calls"][0]["queries"] = []
        _save(path, data)
    elif damage == "brief":
        (run.out_dir / f"brief_send_{run.date}.json").unlink()
    elif damage == "missing":
        run._llm_task("radar")["result"].unlink()
    elif damage == "duplicate":
        run.record["steps"].append(dict(run.record["steps"][0]))
    elif damage == "executor":
        run.record["llm_executor"] = "claude"
    elif damage == "usage":
        rows["07a_triage_propose"]["calls"][0]["usage"] = None
    elif damage == "integrity":
        rows["08_integrity_after_triage"]["status"] = "violation"
    elif damage == "dropped":
        rows["10b_prescreen_propose"]["not_run_batches"] = 1
    elif damage == "apply":
        rows["10g_poll_apply"]["summary"]["not_searched"] = 1
    else:
        rows["07c_classification_health"]["status"] = "failed"
    run.save_record()
    assert check(run)["status"] == {"health": "review", "brief": "pending"}.get(damage, "failed")

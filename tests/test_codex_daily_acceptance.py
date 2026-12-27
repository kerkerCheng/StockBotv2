"""只在暫存目錄建立當日收據。提議與搜尋紀錄走 Daily 的正式序列化。"""
import json
from datetime import date, datetime, timezone

import pytest

from crons import codex_step, daily_task, early_cards, llm_step
from engine_b import radar, routine_config
from scripts.codex_daily_acceptance import inspect_day


def _save(path, data):
    path.write_text(json.dumps(data), encoding="utf8")


@pytest.fixture
def run(tmp_path):
    return _make_run(tmp_path)


def _make_run(tmp_path, *urls):
    # 用新 DailyRun 產生真實不同的輪次，共用當日原帳與收據。
    out = tmp_path / "heartbeat"
    out.mkdir(exist_ok=True)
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
    _apply_radar(daily, *urls)
    for kind in ("heartbeat", "brief"):
        (out / f"{kind}_{daily.date}.md").write_text("ok", encoding="utf8")
    for kind, status in (("brief_send", "sent"), ("drain_trigger", "triggered"), ("drain_run", "running")):
        _save(out / f"{kind}_{daily.date}.json", {"date": daily.date, "status": status, "claimed_at": now.isoformat(),
                                                    "at": now.isoformat(), "started_at": now.isoformat(),
                                                    "finished_at": now.isoformat()})
    _bind_brief(daily)
    return daily


def _bind_brief(daily, text="ok", **bundle):
    out, day = daily.out_dir, daily.date
    (out / f"brief_{day}.md").write_text(text, encoding="utf8")
    early_cards.freeze(out / f"early_cards_{day}.json", day, text, dict(cards=[], **bundle))
    path = out / f"brief_send_{day}.json"
    send = json.loads(path.read_bytes())
    send.update(early_cards_digest=early_cards.file_digest(out, day),
                receipt=dict(status="sent", sent_parts=2, total_parts=2, brief_digest=early_cards._digest(text)))
    _save(path, send)
    return send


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
    return inspect_day(date.fromisoformat(run.date), run.out_dir, leads_path=run.out_dir / "pending_leads.json")


def test_daily_keeps_all_deferred_ids_beyond_the_usual_sample(run, monkeypatch):
    rejected = [{"lead_id": str(n), "reason": "留待同輪研究補分：原件尚未讀到，需補讀"} for n in range(31)]
    payload = json.dumps({"summary": {"rejected": len(rejected)}, "rejected": rejected})
    monkeypatch.setattr(run, "_skip_reason", lambda *args: None)
    monkeypatch.setattr(run, "_run", lambda *a, **kw: ("ok", daily_task.Completed(0, payload, ""), 1, None))
    step = next(s for s in daily_task.DAILY_STEPS if s.key == "07b_triage_apply")
    run.run_step(step)
    assert run.record["steps"][-1]["rejected"] == rejected


@pytest.fixture
def deferred(run):
    spec = run._llm_task("triage")
    batch = json.loads(spec["batch"].read_text(encoding="utf8"))
    batch["payload"][0].update(status="pending", review_version=2)
    _save(spec["batch"], batch)
    proposals = json.loads(spec["result"].read_text(encoding="utf8"))
    call = proposals["triage_calls"][0]
    proposals["items"][0].update(lead_id="TEST-42", decision="no_go", filter_kind="unreadable",
                                 triage_batch=call["batch"], decided_by=call["decided_by"])
    _save(spec["result"], proposals)
    apply = next(row for row in run.record["steps"] if row["key"] == "07b_triage_apply")
    apply.update(summary={"pass": 0, "filter": 0, "processed": 0, "rejected": 1, "not_answered": 0},
                 rejected=[{"lead_id": "TEST-42", "reason": "留待同輪研究補分：原件尚未讀到，需補讀"}])
    run.save_record()
    path = run.out_dir / f"drain_run_{run.date}.json"
    drain = json.loads(path.read_text(encoding="utf8"))
    end = "2026-12-17T05:20:00+00:00"
    drain.update(by="scheduled", status="ok", finished_at=end, stopped_why="clear",
                 writer_lock={"acquired_at": drain["started_at"], "released_at": end, "released": True})
    _save(path, drain)
    stamp = "2026-12-17T13:15:00+08:00"
    receipt = {"decision": "go", "tier": 4, "reason": "已核原圖", "decided_at": stamp,
               "classification": {"classified_by": "interactive:backfill", "classified_at": stamp,
                                  "content_type": "structural_fact", "decision_impact": "structure_change",
                                  "reason": "已核原圖"}}
    lead = {"lead_id": "TEST-42", "triage": receipt}
    return apply, path, drain, lead


@pytest.mark.parametrize("case", ["go", "no_go", "history", "running", "missing", "late", "early", "duplicate",
                                  "wrong_id", "rejected", "truncated", "missing_class", "late_class",
                                  "bad_lock", "bad_batch", "recall", "no_answer", "not_triggered"])
def test_only_same_drain_decisions_resolve_07b(run, deferred, case):
    apply, path, drain, lead = deferred
    decision = lead["triage"]
    if case == "no_go":
        decision.update(decision="no_go")
        decision.pop("classification")
    elif case in ("history", "duplicate"):
        lead["triage_history"] = [{"triage": decision}]
        if case == "history":
            lead["triage"] = None
    elif case in ("missing", "running"):
        lead["triage"] = None
        if case == "running":
            drain.update(status="running", finished_at=None)
    elif case in ("early", "late"):
        decision["decided_at"] = f"2026-12-17T05:{'09' if case == 'early' else '21'}:00+00:00"
    elif case == "wrong_id":
        apply["rejected"][0]["lead_id"] = "OTHER"
    elif case == "rejected":
        apply["rejected"][0]["reason"] = "filter_kind 與初篩結果不符，待補分"
    elif case == "truncated":
        apply["rejected"].clear()
    elif case == "no_answer":
        apply["summary"]["not_answered"] = 1
    elif case == "missing_class":
        decision.pop("classification")
    elif case == "late_class":
        decision["classification"]["classified_at"] = "2026-12-17T05:21:00+00:00"
    elif case == "bad_lock":
        drain["writer_lock"]["released"] = False
    elif case == "not_triggered":
        (run.out_dir / f"drain_trigger_{run.date}.json").unlink()
    elif case in ("bad_batch", "recall"):
        spec = run._llm_task("triage")
        p = spec["batch" if case == "recall" else "result"]
        obj = json.loads(p.read_text(encoding="utf8"))
        if case == "recall":
            obj["payload"][0]["recall_input"] = {}
        else:
            obj["items"][0]["triage_batch"] = 5
        _save(p, obj)
    run.save_record()
    _save(path, drain)
    _save(run.out_dir / "pending_leads.json", {"leads": {"TEST-42": lead}})
    result = check(run)
    task = result["tasks"]["triage"]
    if case in ("go", "no_go", "history"):
        assert result["status"] == "ok", task
        assert task["handoff"] == {"deferred": 1, "go": int(case != "no_go"),
                                   "no_go": int(case == "no_go"), "missing": []}
        assert task["apply"]["rejected"] == 1
    elif case == "running":
        assert result["status"] == "pending"
    else:
        assert result["status"] == "failed" and task["errors"]
        if case in ("missing", "early", "late", "duplicate"):
            assert task["handoff"]["missing"] == ["TEST-42"]


def test_failed_round_keeps_exact_handoff_without_passing(run, deferred):
    _, path, drain, lead = deferred
    _save(path, dict(drain, status="failed", reason="missing_writer_check"))
    _save(run.out_dir / "pending_leads.json", {"leads": {"TEST-42": lead}})
    result = check(run)
    assert result["status"] == "failed"
    assert result["tasks"]["triage"]["handoff"] == {"deferred": 1, "go": 1, "no_go": 0, "missing": []}


def test_accepts_six_real_proposal_records_with_no_assumed_model(run):
    result = check(run)
    assert result["status"] == "ok", result
    assert all(t["actual_models"] == [] and t["usage_reported"] == 1 for t in result["tasks"].values())
    assert inspect_day(date(2026, 12, 18), run.out_dir)["status"] == "pending"


@pytest.mark.parametrize("damage", ["partial", "missing", "replaced", "cards", "research"])
def test_sent_requires_readable_delivery(run, damage):
    send = _bind_brief(run, "**本輪查核**" if damage == "research" else "**A 軌薄卡**")
    if damage == "partial":
        send["receipt"]["sent_parts"] = 1
    elif damage == "missing":
        send.pop("receipt")
    elif damage == "replaced":
        (run.out_dir / f"brief_{run.date}.md").write_text("另一版", encoding="utf8")
    elif damage == "cards":
        (run.out_dir / f"early_cards_{run.date}.json").write_text("{}", encoding="utf8")
    _save(run.out_dir / f"brief_send_{run.date}.json", send)
    report = check(run)
    assert report["brief_send"] == "sent" and report["status"] == "failed"
    assert report["delivery"]["text_verified"] == (damage in ("cards", "research"))
    assert report["delivery"]["research"] is None


def test_delivery_preserves_verified_copy_after_late_refresh(run):
    send = _bind_brief(run, "**A 軌薄卡** 早上寄出的版本")
    early_cards.preserve_sent(run.out_dir, run.date, send)
    (run.out_dir / f"brief_{run.date}.md").write_text("收尾新版", encoding="utf8")
    (run.out_dir / f"early_cards_{run.date}.json").write_text("{}", encoding="utf8")
    report = check(run)
    assert report["status"] == "ok"
    assert report["delivery"]["text_verified"] and report["delivery"]["parts"] == 2
    assert report["delivery"]["cards"] == 0 and report["delivery"]["research"] is None


@pytest.mark.parametrize("text,expected", [("舊版文字", "ok"), ("**A 軌薄卡**", "failed"),
                                           ("**本輪查核**", "failed")])
def test_delivery_legacy_text_does_not_claim_missing_details(run, text, expected):
    send = _bind_brief(run, text)
    send.pop("early_cards_digest")
    _save(run.out_dir / f"brief_send_{run.date}.json", send)
    report = check(run)
    assert report["status"] == expected
    assert report["delivery"] == dict(text_verified=True, parts=2, cards=None, research=None)


@pytest.mark.parametrize("same_run", [False, True])
def test_delivery_requires_current_run_before_counting_research(run, same_run):
    history = dict(run_id=run.run_id if same_run else "另一輪", rows={}, groups=[], shown=[], sources=[],
                   since=f"{run.date}T00:00:00+08:00", until=f"{run.date}T06:00:00+08:00")
    _bind_brief(run, "**本輪查核**", research=history)
    report = check(run)
    assert report["delivery"]["text_verified"] and report["delivery"]["cards"] == 0
    if same_run:
        assert report["status"] == "ok" and report["delivery"]["research"] == 0
    else:
        assert report["status"] == "failed" and report["delivery"]["research"] is None
        assert "實寄查核明細未對上本輪 Daily" in report["errors"]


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


def test_radar_duplicate_is_accounted_for_but_other_rejections_still_fail(tmp_path):
    run = _make_run(tmp_path, "https://example.com/a", "https://EXAMPLE.com/a/#fragment")
    result = check(run)
    assert result["status"] == "ok", result
    task = result["tasks"]["radar"]
    assert task["apply"]["new"] == task["apply"]["rejected"] == task["deduplicated"] == 1
    run = _make_run(tmp_path, "https://example.com/a")  # 已在池內，整輪只有重複
    assert check(run)["status"] == "ok"
    run = _make_run(tmp_path, "https://example.com/a", "https://example.com/b")
    assert check(run)["status"] == "failed"


@pytest.mark.parametrize("damage", ["missing", "run", "date", "session", "count", "reason", "id",
                                     "url", "accepted", "daily", "negative", "bool", "other", "fact", "search"])
def test_duplicate_needs_matching_radar_receipt(tmp_path, damage):
    run = _make_run(tmp_path, "https://example.com/a", "https://example.com/a")
    path = run.out_dir / f"radar_{run.date}.json"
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
    assert result["review_reasons"] == ["研究有 1 次命令遭拒"]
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
    assert result["review_reasons"] == ["研究回報因錯誤停止"]


@pytest.mark.parametrize("status", ["ok", "failed"])
@pytest.mark.parametrize("count", [5, 10])
def test_files_left_at_close_warn_in_both_the_brief_and_acceptance(run, status, count):
    from crons import scheduled_drain

    path = run.out_dir / f"drain_run_{run.date}.json"
    record = dict(json.loads(path.read_text(encoding="utf8")), status=status, stopped_why="time",
                  round_left=[], dirty_after=[f"?? .state/private-name-{i}" for i in range(count)])
    _save(path, record)
    result = check(run)
    line = scheduled_drain.describe_day(date.fromisoformat(run.date), out_dir=run.out_dir)
    assert result["status"] == "review" and result["drain_run"] == status
    notice = result["drain_file_warning"]
    assert notice in result["review_reasons"] and notice in line
    assert "收尾時" in notice and "可能擋住下一輪自動研究" in notice
    assert ("至少 10 個檔" if count == 10 else "5 個檔") in notice
    assert "private-name" not in line + str(result)

    _save(path, dict(record, status="ok", dirty_after=None, parked={"paths": ["old.txt"]}))
    assert check(run)["status"] == "ok"
    assert notice not in scheduled_drain.describe_day(date.fromisoformat(run.date), out_dir=run.out_dir)


def test_empty_prescreen_explains_review_without_claiming_no_work(run):
    rows = {s["key"]: s for s in run.record["steps"]}
    task = run._llm_task("prescreen")
    for key, changes in (("batch", {"items": []}), ("result", {"flags": [], "sessions": []})):
        path = task[key]
        _save(path, dict(json.loads(path.read_text(encoding="utf8")), **changes))
    rows["10b_prescreen_propose"].update(batch=0, proposed=0, calls=[])
    run.save_record()
    result = check(run)
    assert result["status"] == "review" and result["brief_send"] == "sent"
    [reason] = result["review_reasons"]
    assert "語意預篩" in reason and "批次為空" in reason and "未驗到模型呼叫" in reason
    assert "未取到全文" not in reason

    rows["10c_prescreen_apply"]["summary"].update(no_fetcher=1, no_text=2, fetch_time_limit=3)
    rows["07c_classification_health"]["status"] = "failed"
    run.save_record()
    result = check(run)
    assert result["status"] == "review"
    other, empty = result["review_reasons"]
    assert "07c_classification_health" in other
    assert "無取件方法 1，未取到全文 2，超過取件時間 3" in empty

    (run.out_dir / f"brief_send_{run.date}.json").unlink()
    assert check(run)["status"] == "pending"
    rows["10b_prescreen_propose"]["not_run_batches"] = 1
    run.save_record()
    assert check(run)["status"] == "failed"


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


@pytest.mark.parametrize("prior_items", [False, True])
def test_two_real_runs_keep_daily_totals_and_verify_latest_separately(tmp_path, prior_items):
    url = "https://example.com/a"
    urls = [url, url] if prior_items else []
    first = _make_run(tmp_path, *urls)
    assert check(first)["status"] == "ok"
    second = _make_run(tmp_path, *urls)
    assert first.run_id != second.run_id
    report = check(second)
    assert report["status"] == "ok", report
    assert report["tasks"]["radar"]["deduplicated"] == len(urls)
    path = second.out_dir / f"radar_{second.date}.json"
    record = json.loads(path.read_text(encoding="utf8"))
    assert record["summary"]["searches"] == 2 and record["run_summary"]["searches"] == 1
    assert record["summary"]["rejected"] == (3 if prior_items else 0)
    assert record["summary"]["new"] == int(prior_items)
    assert record["run_summary"]["new"] == 0
    fields = ["summary", "run_summary", "earlier_runs", "queries", "run_rejected", "accepted", "word"]
    if prior_items:
        fields.append("prior_url")
    for field in fields:
        copy = json.loads(json.dumps(record))
        if field in ("summary", "run_summary"):
            copy[field]["searches"] += 1
        elif field == "earlier_runs":
            copy[field][0]["summary"]["searches"] += 1
        elif field == "accepted":
            copy[field].append({"lead_id": "extra"})
        elif field == "word":
            copy["queries"][-1] = "另一個查詢"
        elif field == "prior_url":
            prior = copy["earlier_runs"][0]
            for rows in (prior["rejected"], prior["run_rejected"], copy["rejected"]):
                rows[0]["url"] = "https://example.com/other"
        else:
            copy[field].append("extra")
        _save(path, copy)
        assert check(second)["status"] == "failed", field


def test_original_single_run_receipt_stays_readable(run):
    path = run.out_dir / f"radar_{run.date}.json"
    receipt = json.loads(path.read_text(encoding="utf8"))
    for key in ("earlier_runs", "run_summary", "run_rejected", "input_digest"):
        receipt.pop(key)
    _save(path, receipt)
    assert check(run)["status"] == "ok"

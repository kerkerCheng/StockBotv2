"""混合部署、重送、批次不足及判讀污染都用小型離線收據重播。"""
from datetime import date
import json

from engine_b.shadow_measurement import measure, _check_parts


def _write(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


def _seed(root):
    start = {"mode": "shadow", "shadow_from": "2026-12-12"}
    _write(root / "config/daily_routine.json", {"lead_split": {
        **start, "shadow_days": 14, "min_protected_sample": 20}})
    _write(root / "config/event_watch.json", {"settle": {**start, "shadow_days": 28}})
    home = root / "library"
    hb = home / "private/heartbeat"
    watches, rows, store = [], [], {}
    for n, executor in enumerate(["claude", "codex"]):
        day = f"2026-12-1{2 + n}"
        stamp = f"2026-12-1{1 + n}T21:50:00+00:00"
        rid, lid = f"run{n}", f"lead{n}"
        model = "sonnet" if not n else None
        steps = []
        for key, sid, apply in (("10b_prescreen_propose", "p", "10c_prescreen_apply"),
                                 ("11g_split_propose", "s", "11i_split_apply")):
            steps.extend([{"key": key, "status": "ok", "configured_model": model or "gpt",
                           "configured_effort": "high", "calls": [
                               {"session_id": sid+rid, "model": model, "status": "ok"}]},
                          {"key": apply, "status": "ok"}])
        _write(hb / f"daily_run_{day}.json", {"date": day, "run_id": rid, "status": "completed",
                "llm_executor": executor, "steps": steps, "dirty_count": 0, "head": "d"*40})
        pair = {"watch_id": "w"+lid, "lead_id": lid}
        batch = {"run_id": rid, "run_date": day}
        flag = {**pair, "session_id": "p"+rid, "verdict": "likely_unrelated"}
        _write(hb / f"prescreen_batch_{day}.json", {**batch, "items": [{**pair, "segments": 1}]})
        _write(hb / f"prescreen_{day}.json", {**batch, "flags": [flag]})
        watches.append({"watch_id": pair["watch_id"], "semantic_flags": {lid: {
            **flag, "at": stamp, "settle": {"would": True, "class": "test"}}},
            "judgments": [{"lead_id": lid, "at": day+"T09:00:00+08:00", "touches": "yes",
                           "saw_prescreen": n == 0}]})
        rows.append({**batch, "at": stamp, "model": model, "session_id": "s"+rid, "lead_id": lid,
                     "key": lid+"@"+stamp, "entered_pq1_at": stamp, "valid": True, "source": "x:a",
                     "user_named": True, "proposal": {"route": "chase" if n else "park"}})
        store[lid] = {"triage": {"decided_at": stamp}, "status": "parked"}
    _write(home / "leads/event_watches.json", {"watches": watches})
    _write(home / "leads/pending_leads.json", {"leads": store})
    ledger = home / "private/lead_split/proposals.jsonl"
    ledger.parent.mkdir(parents=True)
    ledger.write_text("\n".join(map(json.dumps, [*rows, rows[1]])), encoding="utf-8")
    summaries = [{"run_date": f"2026-12-1{2+n}", "run_id": f"run{n}", "proposed": n+1}
                 for n in range(2)]
    (ledger.parent / "runs.jsonl").write_text("\n".join(map(json.dumps, summaries)), encoding="utf-8")
    return hb


def _report(root):
    return measure(root, today=date(2026, 12, 13), version=lambda *_: "v1")


def test_window_per_deployment_and_no_leak_or_authorization(tmp_path):
    _seed(tmp_path)
    def frozen():
        return {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    before = frozen()
    r = _report(tmp_path)
    assert not r["receipt_gaps"] and not r["unattributed"]
    assert r["authorization"] == "none" and before == frozen()
    split, new, old_flags, flags = r["groups"]
    assert split["violations"] == ["lead0"] and not new["violations"]
    assert new["executor"] == "codex" and new["configured_model"] == "gpt" and new["model"] is None
    assert new["earliest_review"] == "2026-12-27" and new["sample"] == 1 and new["retries"] == 1
    assert old_flags["independent"] == 0 and old_flags["outcomes"] == {"saw_prescreen": 1}
    assert flags["earliest_review"] == "2027-01-10" and flags["overturned"] == [["wlead1", "lead1"]]


def test_settle_measures_only_the_original_version_and_keeps_other_outcomes(tmp_path):
    hb = _seed(tmp_path)
    batch = hb / "prescreen_batch_2026-12-13.json"
    path = tmp_path / "library/leads/event_watches.json"
    data, payload = json.loads(path.read_text()), json.loads(batch.read_text())
    w = data["watches"][1]
    w["semantic_flags"]["lead1"]["text_sha256"] = "a" * 64
    w["judgments"][0]["prescreen_text_sha256"] = "a" * 64
    for original, current, outcome in [("a", "a", "overturned"), ("a", "b", "version_changed"),
                                       ("a", None, "version_unverified"), ("b", "a", "version_unverified")]:
        payload["items"][0]["text_sha256"] = original * 64
        w["judgments"][0]["judged_text_sha256"] = current * 64 if current else None
        _write(path, data)
        _write(batch, payload)
        block = _report(tmp_path)["groups"][-1]
        assert block["would"] == 1 and block["outcomes"] == {outcome: 1}
        assert block["independent"] == int(outcome == "overturned")
        assert bool(block["overturned"]) == (outcome == "overturned")


def test_bad_receipts_and_replayed_sessions_are_visible(tmp_path):
    hb = _seed(tmp_path)
    p = hb / "daily_run_2026-12-13.json"
    run = json.loads(p.read_text())
    run["steps"][2]["calls"] *= 2
    _write(p, run)
    p = hb / "prescreen_2026-12-13.json"
    _write(p, {"run_id": "wrong"})
    r = _report(tmp_path)
    assert all(g["executor"] == "claude" for g in r["groups"])
    assert ["2026-12-13", "settle", "wrong_batch_evidence"] in r["receipt_gaps"]
    assert sum(x["count"] for x in r["unattributed"]) == 3
    run["dirty_count"] = 1
    _write(hb / "daily_run_2026-12-13.json", run)
    assert ["2026-12-13", "split", "unknown_deployment"] in _report(tmp_path)["receipt_gaps"]


def test_segmented_flag_needs_all_calls_in_one_group():
    items = [{"segment": i, "segments": 2} for i in (1, 2)]
    flags = [{**x, "verdict": "likely_unrelated", "session_id": str(x["segment"])} for x in items]
    pair = ("w", "l")
    parts = {pair: (items, flags)}
    calls = {("settle", "1"): ["group"], ("settle", "2"): ["other"]}
    assert _check_parts(pair, "1", parts, calls) == "mixed_segment_calls"
    calls["settle", "2"] = ["group"]
    assert not _check_parts(pair, "1", parts, calls)
    flags.pop()
    assert _check_parts(pair, "1", parts, calls) == "missing_segment"


def test_judgment_before_flag_or_duplicate_does_not_count(tmp_path):
    _seed(tmp_path)
    p = tmp_path / "library/leads/event_watches.json"
    data = json.loads(p.read_text())
    judges = data["watches"][1]["judgments"]
    judges[0]["at"] = "2026-12-11T00:00:00Z"
    _write(p, data)
    assert _report(tmp_path)["groups"][-1]["outcomes"] == {"unverified_judgment": 1}
    judges[0]["at"] = "2026-12-13T00:00:00Z"
    judges *= 2
    _write(p, data)
    assert _report(tmp_path)["groups"][-1]["outcomes"] == {"ambiguous_judgment": 1}


def test_a_successful_process_is_not_a_completed_round(tmp_path):
    hb = _seed(tmp_path)
    _write(hb / "drain_run_2026-12-13.json", {"date": "2026-12-13", "status": "ok",
           "finished_at": "2026-12-13T07:21:00+08:00", "round_left": [{"key": "todo.leads", "count": 8}],
           "stopped_why": "time"})
    (hb / "brief_2026-12-13.md").write_text("### ⑤ 下一次研究\n要現在補才貼 /research-drain", encoding="utf-8")
    missing, observed = _report(tmp_path)["drain_attention"]
    assert missing["settled"] is None and missing["brief_mentions_command"] is None
    assert observed["settled"] is False and observed["brief_mentions_command"]


def test_returning_to_the_old_deployment_restarts_the_clock(tmp_path):
    hb = _seed(tmp_path)
    first = (hb / "daily_run_2026-12-12.json").read_text()
    third = first.replace("run0", "run2").replace("12-12", "12-14")
    (hb / "daily_run_2026-12-14.json").write_text(third)
    ledger = tmp_path / "library/private/lead_split/proposals.jsonl"
    row = json.loads(ledger.read_text().splitlines()[0])
    row.update(run_id="run2", session_id="srun2", run_date="2026-12-14", at="2026-12-14T06:00:00+08:00")
    with ledger.open("a") as stream:
        stream.write("\n" + json.dumps(row))
    r = measure(tmp_path, today=date(2026, 12, 14), version=lambda *_: "v1")
    groups = [g for g in r["groups"] if g["task"] == "split" and g["executor"] == "claude"]
    assert [g["episode"] for g in groups] == [1, 3]
    assert all(g["cross_group_keys"] == 1 for g in groups)
    assert groups[-1]["earliest_review"] == "2026-12-28"


def test_missing_lead_cannot_count_as_terminal_or_protected_sample(tmp_path):
    _seed(tmp_path)
    _write(tmp_path / "library/leads/pending_leads.json", {"leads": {}})
    r = _report(tmp_path)
    for g in r["groups"][:2]:
        assert g["missing"] == 1 and g["sample"] == g["terminal"] == 0
        assert g["rows_total"] == g["proposals"] + g["rejected"] + g["retries"]
        assert g["proposals"] == g["terminal"] + g["missing"] + g["pending"]
    steps = r["daily"][-1]["steps"]
    assert steps["17_finalize"] is None
    assert steps["11g_split_propose"][0]["calls"][0]["usage"] is None


def test_tool_violation_is_not_a_clean_sample(tmp_path):
    hb = _seed(tmp_path)
    p = hb / "daily_run_2026-12-13.json"
    run = json.loads(p.read_text())
    run["steps"][2]["calls"][0].update(violations=["forbidden"], usage={"input_tokens": 42})
    _write(p, run)
    r = _report(tmp_path)
    assert ["2026-12-13", "split", "call_unusable"] in r["receipt_gaps"]
    c = r["daily"][-1]["steps"]["11g_split_propose"][0]["calls"][0]
    assert c["violations"] == 1 and c["usage"]["input_tokens"] == 42
    assert not any(g["task"] == "split" and g["executor"] == "codex" for g in r["groups"])

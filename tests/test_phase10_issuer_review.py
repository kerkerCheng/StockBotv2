"""交割後原件只連到可核的舊題。沿用既有等待和跨題收據。"""
from copy import deepcopy
from datetime import datetime, timedelta
import json
from types import SimpleNamespace

import pytest

from crons import harvest_leads
from engine_b import cli, coverage_review as cv, event_watch as ew, history_review
from engine_b import issuer_review as ir, leads, research_review
from engine_b.discovery import TPE
from fetchers import edgar

NOW = datetime(2026, 12, 22, 16, tzinfo=TPE)
ISSUER = "co:churchill_capital_xi"
SUBJECT = "co:agility_robotics"
BASE = "https://www.sec.gov/Archives/edgar/data/2074973/"
CLOSE = "000121390026116898/ea0311204-8k_churchill11.htm"
Q3 = "000121390026119801/ea0311936-10q_agility.htm"
AFTER = "000143774926040038/agil20261216_8k.htm"


def sample():
    store = leads.empty_store()
    rows = []
    for path, day, form in [(CLOSE, "2026-11-06", "8-K"), (Q3, "2026-11-13", "10-Q"),
                            (AFTER, "2026-12-16", "8-K")]:
        lid = leads.lead_id_for(BASE + path)
        row = dict(lead_id=lid, source="edgar:CCXI", company_id=ISSUER, source_class="primary", url=BASE + path,
                   form_type=form, entities=dict(company_ids=[ISSUER], tickers=["CCXI"]), status="parked",
                   first_seen=day + "T23:00:00+00:00", published_at=day, title="CCXI " + form, refs={},
                   triage={"tier": 1, "decision": "go"})
        store["leads"][lid] = row
        rows.append(row)
    watch = dict(watch_id="ew_0074_2026-09-04", status="active", entities=[SUBJECT],
                 created_at="2026-09-04T01:00:00+00:00", kind="entity_filing_signal", expires="2027-01-02",
                 note="內部判斷不能跟著工作單", condition="買方具名")
    return store, *rows, watch


def test_no_retag_no_firing_and_do_not_mix_periods():
    store, close, q3, after, w = sample()
    later = dict(w, watch_id="late", created_at="2026-11-07T00:00:00+00:00")
    watches = [w, later, dict(w, watch_id="not_yet", created_at="2026-12-19T00:00:00+00:00"),
               dict(w, watch_id="date", kind="date"), dict(w, watch_id="old", expires="2026-12-01"),
               dict(w, watch_id="bad", expires=""), dict(w, watch_id="other", status="fired"),
               dict(w, watch_id="done", consumed_leads=list(store["leads"])),
               dict(w, watch_id="both", entities=[SUBJECT, ISSUER])]
    before = deepcopy((store, watches))
    assert ir.review(close, store, NOW, watches)["watch_ids"] == [w["watch_id"]]
    prior = ir.review(q3, store, NOW, watches)
    assert not prior["watch_ids"] and "2026-09-30" in prior["question"]
    assert not ir.review(after, store, NOW - timedelta(days=1), watches).get("watch_ids")
    groups, counts = cv.tasks(store, NOW, watches=watches)
    tasks = groups["跨題"]
    assert [t["lead_id"] for t in tasks] == [close["lead_id"], after["lead_id"]]
    assert tasks[-1]["filing_review"]["watch_ids"] == [w["watch_id"], "late"]
    assert tasks[-1]["filing_review"]["proof"] == close["url"]
    assert counts["issuer_withheld"] == 2 and w["note"] not in str(tasks)
    assert (store, watches) == before
    assert not cv.allocate(groups, [], [], room=0, day=NOW.date())[1]
    assert cv.allocate(groups, [], [], room=12, day=NOW.date())[1] == tasks


@pytest.mark.parametrize("target,changes", [
    ("proof", {"refs": {"trace_gap": "restricted"}}), ("proof", {"company_id": SUBJECT}),
    ("proof", {"form_type": "10-Q"}), ("proof", {"published_at": "2026-11-07"}),
    ("row", {"entities": {"tickers": ["CCXI", "WRONG"]}}), ("row", {"source_class": "secondary"}),
    ("row", {"first_seen": "2026-12-25T00:00:00+00:00"}), ("row", {"company_id": SUBJECT}),
    ("row", {"published_at": "2026-12-20"}), ("row", {"url": BASE + CLOSE}),
    ("row", {"form_type": "4"}), ("row", {"refs": {"trace_original_url": BASE + CLOSE}}),
    ("row", {"refs": {"trace_original_date": "2026-12-03"}}),
    ("row", {"refs": {"storage_permission": "local_only"}}),
])
def test_document_or_issuer_not_verified(target, changes):
    store, close, _, after, w = sample()
    (close if target == "proof" else after).update(changes)
    assert not (ir.review(after, store, NOW, [w]) or {}).get("watch_ids")


def test_current_edgar_index_pins_each_period_and_name(monkeypatch):
    store, _, _, _, w = sample()
    recent = dict(form=["8-K", "10-Q"], filingDate=["2026-12-21", "2026-12-20"],
                  accessionNumber=["0001437749-26-040043", "0001437749-26-040042"],
                  primaryDocument=["event.htm", "quarter.htm"], reportDate=["2026-12-19", "2026-09-30"])
    data = dict(name="Agility Robotics, Inc.", cik="0002074973",
                formerNames=[dict(name="Churchill Capital Corp XI")], filings=dict(recent=recent))
    monkeypatch.setattr(harvest_leads, "_edgar_watch_tickers", lambda watch: ["CCXI"])
    monkeypatch.setattr(edgar, "fetch_submissions", lambda cik: data)
    harvest_leads.harvest_edgar(harvest_leads.load_config(), store, seen_at="2026-12-21T23:00:00+00:00")
    event, quarterly = list(store["leads"].values())[-2:]
    assert event["company_id"] == ISSUER and event["filing_period"]["report_date"] == "2026-12-19"
    assert ir.review(event, store, NOW, [w]) is None  # 分類前不碰一手等待
    event["triage"] = {"tier": 1, "decision": "go"}
    assert ir.review(event, store, NOW, [w])["watch_ids"] == [w["watch_id"]]
    assert not ir.review(quarterly, store, NOW, [w])["watch_ids"]
    quarterly["filing_period"]["report_date"] = "2026-12-20"
    assert ir.review(quarterly, store, NOW, [w])["unverified"]
    ir.capture(event, dict(report_date="2026-12-20", registrant="Unknown"))
    assert ir.review(event, store, NOW, [w])["unverified"]
    recent["reportDate"].pop()
    ir.refresh_periods(data, store, "edgar:CCXI", observed=NOW.isoformat(), effective="2026-11-04")
    assert all(row["filing_period"]["report_date"] is None for row in (event, quarterly))


@pytest.mark.parametrize("change", ["period", "filename", "duplicate"])
def test_proof_outside_new_intake_limit_is_still_checked(monkeypatch, change):
    store, close, _, after, w = sample()
    recent = dict(form=["8-K"] * 10, filingDate=["2026-12-16"] * 9 + ["2026-11-06"],
                  reportDate=["2026-12-16"] * 9 + ["2026-11-02"],
                  accessionNumber=["0001437749-26-040038"] + [f"0001437749-26-00000{i}" for i in range(8)]
                                  + ["0001213900-26-116898"],
                  primaryDocument=[AFTER.split("/")[1]] + ["other.htm"] * 8 + [CLOSE.split("/")[1]])
    data = dict(name="Agility Robotics, Inc.", cik="0002074973",
                formerNames=[dict(name="Churchill Capital Corp XI")], filings=dict(recent=recent))
    monkeypatch.setattr(harvest_leads, "_edgar_watch_tickers", lambda watch: ["CCXI"])
    monkeypatch.setattr(edgar, "fetch_submissions", lambda cik: data)
    monkeypatch.setattr(ew, "load_watches", lambda **kw: {"watches": [w]})
    config = harvest_leads.load_config()
    config["edgar_watch"]["lookback_count"] = 8
    monkeypatch.setattr(leads, "_now", lambda: NOW.isoformat())
    harvest_leads.harvest_edgar(config, store, seen_at=NOW.isoformat())
    assert len(store["leads"]) == 3 + 7
    task = cv.tasks(store, NOW)[0]["跨題"][-1]
    assert task["lead_id"] == after["lead_id"] and close["filing_period"]["report_date"] == "2026-11-02"
    if change == "period":
        recent["reportDate"][-1] = "2026-11-05"
    elif change == "filename":
        recent["primaryDocument"][-1] = "other.htm"
    else:
        recent["accessionNumber"][-2] = recent["accessionNumber"][-1]
    harvest_leads.harvest_edgar(config, store, seen_at=NOW.isoformat())
    assert len(store["leads"]) == 10 and not cv.tasks(store, NOW)[0]["跨題"]
    assert ir.review(after, store, NOW, [w])["unverified"]
    with pytest.raises(ValueError):
        cv.record(store, after["lead_id"], f"{task['token']}｜無新增｜{after['url']}｜第一頁｜未提買方｜未答", now=NOW)


def test_repeated_index_can_retract_an_existing_period(monkeypatch):
    store, close, _, _, w = sample()
    recent = dict(form=["10-Q"], filingDate=["2026-12-21"], accessionNumber=["0001437749-26-040043"],
                  primaryDocument=["quarter.htm"], reportDate=["2026-11-30"])
    data = dict(name="Agility Robotics, Inc.", cik="0002074973",
                formerNames=[dict(name="Churchill Capital Corp XI")], filings=dict(recent=recent))
    monkeypatch.setattr(harvest_leads, "_edgar_watch_tickers", lambda watch: ["CCXI"])
    monkeypatch.setattr(edgar, "fetch_submissions", lambda cik: data)
    monkeypatch.setattr(ew, "load_watches", lambda **kw: {"watches": [w]})

    def refresh(offset):
        harvest_leads.harvest_edgar(harvest_leads.load_config(), store, seen_at=(NOW - timedelta(hours=offset)).isoformat())

    refresh(5)
    row = list(store["leads"].values())[-1]
    row.update(status="parked", triage=dict(tier=1, decision="go"))
    before = cv.tasks(store, NOW)[0]["跨題"][-1]
    assert before["filing_review"]["watch_ids"] == [w["watch_id"]]
    refresh(4)
    assert cv.tasks(store, NOW)[0]["跨題"][-1] == before
    recent["reportDate"][0] = "2026-09-30"
    refresh(3)
    after = cv.tasks(store, NOW)[0]["跨題"][-1]
    assert not after["filing_review"]["watch_ids"] and before["token"] != after["token"]
    assert ir.review(row, store, NOW - timedelta(hours=4), [w])["unverified"]
    with pytest.raises(ValueError):
        cv.record(store, row["lead_id"], f"{before['token']}｜無新增｜{row['url']}｜第一頁｜無新買方｜未答", now=NOW)
    recent["reportDate"][0] = "2026-11-30"
    refresh(2)
    assert cv.tasks(store, NOW)[0]["跨題"][-1]["token"] != before["token"]


def test_no_metadata_writes_to_old_premerger_filings():
    store, close, _, after, w = sample()
    row = dict(after, published_at="2026-10-01", url=BASE + "000143774926010000/old.htm")
    store["leads"]["prior"] = row
    recent = dict(form=["8-K"], filingDate=["2026-10-01"], reportDate=["2026-10-01"],
                  accessionNumber=["0001437749-26-010000"], primaryDocument=["old.htm"])
    data = dict(cik="0002074973", name="Agility Robotics, Inc.", filings=dict(recent=recent))
    snapshot = deepcopy(store)
    ir.refresh_periods(data, store, "edgar:CCXI", observed=NOW.isoformat(), effective="2026-11-04")
    assert store == snapshot


def test_closing_proof_must_agree_and_receipt_cannot_go_back_in_time(monkeypatch):
    store, close, _, after, w = sample()
    monkeypatch.setattr(ew, "load_watches", lambda **kw: {"watches": [w]})
    original = cv.tasks(store, NOW)[0]["跨題"][-1]
    tomorrow = NOW + timedelta(days=1)
    cv.record(store, after["lead_id"], f"{original['token']}｜無新增｜{after['url']}｜第二頁｜未提買方｜未答", now=tomorrow)
    assert cv.tasks(store, NOW)[0]["跨題"][-1]["lead_id"] == after["lead_id"]
    assert cv.tasks(store, tomorrow)[0]["跨題"][-1]["lead_id"] == close["lead_id"]
    ir.capture(close, dict(report_date="2026-11-05", registrant="Agility Robotics, Inc.",
                           form="8-K", filed="2026-11-06"))
    assert ir.review(close, store, NOW, [w])["unverified"]
    assert ir.review(after, store, NOW, [w])["unverified"]
    assert not cv.tasks(store, NOW)[0]["跨題"]


def test_recall_of_closing_proof_preserves_distinct_filing_and_waits(monkeypatch):
    store, close, _, after, w = sample()
    monkeypatch.setattr(ew, "load_watches", lambda **kw: {"watches": [w]})
    monkeypatch.setattr(history_review, "manifest", lambda: {close["lead_id"]: {"version": "v"}})
    later = NOW + timedelta(hours=1)
    monkeypatch.setattr(leads, "_now", lambda: later.isoformat())
    def reply(r, task, when):
        cv.record(store, r["lead_id"], f"{task['token']}｜無新增｜{r['url']}｜第四頁｜未揭露｜未答", now=when)
    one, two = cv.tasks(store, NOW)[0]["跨題"]
    reply(close, one, NOW)
    leads.annotate_refs(store, close["lead_id"], refs={"recall_outcome": "原申報｜無新增｜維持"})
    snapshot = deepcopy(store)
    remaining, = cv.tasks(store, later)[0]["跨題"]
    assert remaining["lead_id"] == after["lead_id"] and store == snapshot
    with pytest.raises(ValueError):
        reply(after, two, later)
    reply(after, remaining, later)
    assert not cv.tasks(store, later)[0]["跨題"]
    w["condition"] = "買方交付時程"
    assert len(cv.tasks(store, later)[0]["跨題"]) == 2
    w["condition"] = "買方具名"
    close["raw_text"] = "新版"
    assert len(cv.tasks(store, later)[0]["跨題"]) == 2
    close["refs"]["trace_storage_permission"] = "local_only"
    groups, counts = cv.tasks(store, later)
    assert not groups["跨題"] and counts["issuer_unverified"] >= 2 and w["status"] == "active"


def test_other_filing_does_not_reopen_when_proof_gets_own_later_receipt(monkeypatch):
    store, close, _, after, w = sample()
    monkeypatch.setattr(ew, "load_watches", lambda **kw: {"watches": [w]})
    monkeypatch.setattr(history_review, "manifest", lambda: {close["lead_id"]: {"version": "v"}})
    monkeypatch.setattr(leads, "_now", lambda: (NOW + timedelta(minutes=1)).isoformat())
    def answer(row, when):
        task = next(t for t in cv.tasks(store, when)[0]["跨題"] if t["lead_id"] == row["lead_id"])
        cv.record(store, row["lead_id"], f"{task['token']}｜無新增｜{row['url']}｜第四頁｜未揭露｜未答", now=when)
    answer(after, NOW)
    leads.annotate_refs(store, close["lead_id"], refs={"recall_outcome": "原申報｜無新增｜維持"})
    later = NOW + timedelta(minutes=2)
    answer(close, later)
    assert not cv.tasks(store, later)[0]["跨題"]
    close["recall_checks"][0]["observed"] = "無法還原"
    pending, = cv.tasks(store, later)[0]["跨題"]
    assert pending["lead_id"] == after["lead_id"]


def test_current_question_and_proof_at_reply_time(monkeypatch):
    store, close, _, after, w = sample()
    monkeypatch.setattr(ew, "load_watches", lambda **kw: {"watches": [w]})
    def task():
        return cv.tasks(store, NOW)[0]["跨題"][-1]

    def reply(item):
        cv.record(store, after["lead_id"], f"{item['token']}｜無新增｜{after['url']}｜第 2 頁｜買方未揭露｜未答", now=NOW)

    original = task()
    w["condition"] = "最低承諾量"
    with pytest.raises(ValueError):
        reply(original)
    reply(task())
    assert task()["lead_id"] == close["lead_id"]
    w["condition"] = "交付時程"
    assert task()["lead_id"] == after["lead_id"]
    current = task()
    close["refs"]["trace_gap"] = "restricted"
    with pytest.raises(ValueError):
        reply(current)
    assert w["status"] == "active" and len(after["coverage_checks"]) == 1


def test_active_drain_shows_only_ids_and_proof_in_both_formats(tmp_path, monkeypatch, capsys):
    import datetime as dt

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW.astimezone(tz)

    monkeypatch.setattr(dt, "datetime", Clock)
    store, close, _, after, w = sample()
    after.update(status="triaged_go")
    path = tmp_path / "leads.json"
    monkeypatch.setattr(leads, "DEFAULT_LEADS_PATH", path)
    monkeypatch.setattr(ew, "WATCHES_PATH", tmp_path / "watches.json")
    monkeypatch.setattr(cli, "_held", lambda **kw: (frozenset(), frozenset()))
    monkeypatch.setattr(cli, "_closure_line", lambda: "測試用結尾")
    monkeypatch.setattr(leads, "classification_gaps", lambda store: [])
    monkeypatch.setattr(history_review, "manifest", lambda: {})
    monkeypatch.setattr(research_review, "status", lambda day: SimpleNamespace(detail=lambda: "回看"))
    ew.save_watches(dict(schema_version=1, watches=[w]))
    leads.save(store, path)
    before = path.read_bytes(), ew.WATCHES_PATH.read_bytes()
    args = ["--leads", str(path), "drain", "--tracked", "", "--limit", "1"]
    assert cli.main(args) == 0
    plain = capsys.readouterr().out
    assert cli.main(args + ["--json"]) == 0
    raw = capsys.readouterr().out
    item, = [i for i in json.loads(raw) if i["kind"] == "lead"]
    assert w["note"] not in raw + plain
    assert item["filing_review"]["watch_ids"] == [w["watch_id"]]
    assert w["watch_id"] in plain and close["url"] in plain
    assert (path.read_bytes(), ew.WATCHES_PATH.read_bytes()) == before

    # 即使只剩兩份不能合讀的原件，也要顯示未核，不可只印佇列已空。
    store["leads"] = {row["lead_id"]: row for row in (close, after)}
    after["status"] = "parked"
    close["refs"]["trace_gap"] = "restricted"
    leads.save(store, path)
    assert cli.main(args) == 0
    output = capsys.readouterr()
    assert "2 份待核" in output.out and "佇列已空" not in output.out
    assert cli.main(args + ["--json"]) == 0
    output = capsys.readouterr()
    assert "issuer_unverified" in output.err and json.loads(output.out) == []

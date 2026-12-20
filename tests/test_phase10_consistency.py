"""10E 逐筆從搜尋到隔日研究。測試隔離正式帳，使用真正的套用與讀取入口。"""
from datetime import datetime, timedelta
import json
from pathlib import Path

import pytest

from crons.daily_brief import events_block
from engine_b import coverage_review, digest, history_review, intake_review, lead_state, leads, radar
from engine_b.discovery import TPE
from scripts.codex_daily_acceptance import _radar_deduplicated

NOW = datetime(2026, 12, 20, 9, tzinfo=TPE)
URL = "https://example.org/title"
FACT = "https://example.org/fact"
TITLE = "Factory launches semiconductor transformer"
KEY = leads.lead_id_for(URL)


def batch(root, rid, *, offset=0, titles=(), facts=(), limit=1, invalid=False):
    now = NOW + timedelta(days=offset)
    day = str(now.date())
    pairs = {url: TITLE for url in titles}
    pairs.update({url: "正式新聞" for url in facts})
    search = dict(urls=sorted(pairs), titles=pairs, queries=["事件"], searches=1)
    result = dict(schema="llm-result-v1", run_date=day, run_id=rid, sessions=[rid], search=search,
                  items=[dict(url=url, fact="已收到公告", scope="market", theme="new") for url in facts],
                  search_calls=[dict(**search, events=[search], session_id=rid)])
    if invalid:
        result.pop("search_calls")
    request = dict(run_id=rid, requests=[dict(max_market_items=limit)])
    paths = [root/f"radar_{part}_{day}.json" for part in ("proposals", "batch")]
    for p, value in zip(paths, (result, request)):
        p.write_text(json.dumps(value), encoding="utf8")
    applied = radar.apply(*paths, rid, store_path=root/"leads", receipt_dir=root, today=now.date(), now=now)
    path = root/f"radar_{day}.json"
    receipt = json.loads(path.read_text("utf8"))
    if not invalid:
        _radar_deduplicated(root, day, result, request, applied)
    return receipt, (root, day, result, request, applied)


def pending(receipt):
    return receipt["run_search_gaps"]["continuity"]["waiting"]


@pytest.mark.parametrize("repeat", [False, True])
def test_same_title_survives_real_overwrite_and_next_day(tmp_path, repeat):
    first, _ = batch(tmp_path, "a", facts=[FACT], titles=[URL])
    assert set(pending(first)) == {KEY}
    if repeat:
        second, _ = batch(tmp_path, "b")
        assert pending(second) == pending(first)
        assert TITLE not in (tmp_path/f"radar_proposals_{NOW.date()}.json").read_text("utf8")
        assert len(second["accepted"]) == 1
    receipt, _ = batch(tmp_path, "c", offset=1)
    store = leads.load(tmp_path/"leads")
    row = store["leads"][KEY]
    assert row["search_origin"] == dict(run_id="a", session="a", day=str(NOW.date()), added_on="2026-12-21")
    assert row["status"] == "pending" and not row["published_at"]
    assert not pending(receipt) and not receipt["accepted"]
    assert not digest.build_request([row], receipt, today=NOW.date())["leads"]
    assert TITLE not in str(events_block(digest=None, receipt=receipt, digest_problem=None, radar_problem=None))
    assert len(coverage_review.tasks(store, NOW+timedelta(days=1))[0]["標題"]) == 1
    assert batch(tmp_path, "c", offset=1)[0] == receipt
    assert len(leads.load(tmp_path/"leads")["leads"]) == 2


@pytest.mark.parametrize("offset", [0, 1])
def test_already_received_is_not_sent_again(tmp_path, offset):
    batch(tmp_path, "a", facts=[FACT], titles=[URL])
    receipt, _ = batch(tmp_path, "b", offset=offset, facts=[URL], limit=2)
    assert KEY in receipt["run_search_gaps"]["continuity"]["existing"]
    assert not pending(receipt) and not receipt["search_gaps"]["added"]
    assert not lead_state.title_only(leads.load(tmp_path/"leads")["leads"][KEY])


def test_overdue_is_visible_new_first_no_double_spending(tmp_path):
    batch(tmp_path, "a", facts=[FACT], titles=[URL])
    # 無可用存檔、三十日邊界及先送新件，均不可取消暫緩的舊件。
    skipped, _ = batch(tmp_path, "b", offset=29, invalid=True)
    assert set(pending(skipped)) == {KEY}
    old, _ = batch(tmp_path, "c", offset=30, titles=[URL+"/fresh"])
    assert set(pending(old)) == {KEY} and old["search_gaps"]["counts"]["overdue"] == 1
    assert "已到期仍待查" in str(events_block(digest=None, receipt=old, digest_problem=None, radar_problem=None))
    reread, _ = batch(tmp_path, "d", offset=30)
    assert pending(old) == pending(reread)
    latest, _ = batch(tmp_path, "e", offset=31)
    assert not pending(latest)
    assert latest["search_gaps"]["added"][0]["lead_id"] == KEY


def test_receipt_replace_interruption_keeps_prior_waiting(tmp_path, monkeypatch):
    replace = Path.replace
    def broken(src, dst):
        if dst.name.startswith("radar_"):
            raise OSError("test interruption")
        return replace(src, dst)
    with monkeypatch.context() as m:
        m.setattr(Path, "replace", broken)
        with pytest.raises(OSError, match="test interruption"):
            batch(tmp_path, "a", facts=[FACT], titles=[URL])
    later, _ = batch(tmp_path, "b", offset=1)
    assert later["search_gaps"]["added"][0]["lead_id"] == KEY


@pytest.mark.parametrize("damage", ["swap", "source", "late", "carry", "summary", "lost", "previous"])
def test_acceptance_checks_identity_not_only_counts(tmp_path, damage):
    batch(tmp_path, "a", facts=[FACT], titles=[URL, URL+"/two"])
    receipt, args = batch(tmp_path, "b", offset=1, facts=[FACT+"/other"])
    gaps = receipt["run_search_gaps"]
    flow = gaps["continuity"]
    if damage == "swap":
        flow["waiting"][KEY]["title"] = "Changed"
    elif damage == "source":
        flow["waiting"][KEY]["run_id"] = "other"
    elif damage == "late":
        flow["waiting"][KEY]["due"] = "2099-12-01"
    elif damage == "carry":
        flow["carried"] = "other"
    elif damage == "summary":
        receipt["search_gaps"]["counts"]["deferred"] = 0
    elif damage == "previous":
        (tmp_path/f"radar_{NOW.date()}.json").write_text("{}", encoding="utf8")
    else:
        flow["waiting"].pop(KEY)
    gaps["continuity_digest"] = lead_state.digest(flow)
    (tmp_path/f"radar_{args[1]}.json").write_text(json.dumps(receipt), encoding="utf8")
    with pytest.raises((ValueError, KeyError)):
        _radar_deduplicated(*args)


def test_duplicate_requires_same_original_before_and_after_triage():
    store = leads.empty_store()
    def add(url):
        lid, _ = leads.register(store, source="x:test", url=url, title="事件",
                                raw_text="Company announced a new supply contract", seen_at=NOW.isoformat())
        return store["leads"][lid]
    lead, owner = add(URL), add(FACT)
    owner["status"] = "applied"
    reply = dict(filter_kind="duplicate", reason="重複轉述")
    sent = intake_review.prepare([lead], store, {}, images=False)[0][0]
    assert not intake_review.need_review(lead, sent, reply, store)
    owner["title"] = "已更正"
    assert intake_review.need_review(lead, sent, reply, store)
    owner["title"] = "事件"
    leads.triage(store, lead["lead_id"], go=False, tier=3, reason=reply["reason"], covered_by=owner["lead_id"])
    assert not coverage_review.tasks(store, NOW)[0]["轉述"]
    owner["title"] = "已更正"
    assert coverage_review.tasks(store, NOW)[0]["轉述"][0]["lead_id"] == lead["lead_id"]


def test_public_excerpt_is_not_proof_of_original_access():
    row = dict(lead_id="sample", source="edgar:10-K", url=URL, title="公告", refs=dict(trace_status="partial"))
    sent = history_review.copy_for_review(row, {"images": []})
    assert "trace_status" not in sent["refs"] and not lead_state.public_original(row)
    row["refs"]["trace_original_url"] = "https://intranet.local/source"
    with pytest.raises(ValueError):
        history_review.copy_for_review(row, {"images": []})


def test_delayed_first_start_rescues_cutover_candidates_then_uses_receipts(tmp_path):
    # 舊版沒有交接欄。即使第一輪延誤，12/20 已存在的候補仍能接續。
    date = "2026-11-21"
    event = dict(urls=[URL], titles={URL: TITLE})
    old = dict(schema="llm-result-v1", run_date=date, run_id="old", sessions=["old"],
               items=[], search=event, search_calls=[dict(**event, session_id="old")])
    receipt = dict(schema="radar-receipt-v1", run_id="old", date=date, sessions=["old"])
    path = tmp_path/f"radar_proposals_{date}.json"
    path.write_text(json.dumps(old), encoding="utf8")
    (tmp_path/f"radar_{date}.json").write_text(json.dumps(receipt), encoding="utf8")
    first, _ = batch(tmp_path, "first", offset=1, facts=[FACT])
    assert pending(first)[KEY]["day"] == date
    assert first["search_gaps"]["counts"]["overdue"] == 1
    path.unlink()
    second, _ = batch(tmp_path, "other", offset=2)
    assert not pending(second)
    row = leads.load(tmp_path/"leads")["leads"][KEY]
    assert row["search_origin"]["run_id"] == "old"
    assert row["first_seen"].startswith("2026-12-22")


def test_duplicate_observation_never_resets_original_deadline_or_spends_twice(tmp_path):
    one, _ = batch(tmp_path, "first", titles=[URL], facts=[FACT])
    two, _ = batch(tmp_path, "second", titles=[URL], offset=29, facts=[FACT+"/b"])
    assert pending(two) == pending(one)
    last, _ = batch(tmp_path, "third", titles=[URL], offset=30, limit=2)
    assert len(last["search_gaps"]["added"]) == 1
    assert last["search_gaps"]["added"][0]["run_id"] == "first"
    assert len(leads.load(tmp_path/"leads")["leads"]) == 3


def legacy(root, *, received=False, issued=True):
    """前版只記暫緩數，沒有跨輪候補。保留前版原本會發出的欄位。"""
    from engine_b.radar_gaps import DELIVERY
    receipt, _ = batch(root, "old", facts=[FACT], titles=[URL], limit=10 if received else 1)
    receipt.pop("candidate_schema")
    for key in ("summary", "run_summary"):
        receipt[key].pop("candidate_digest", None)
    for key in ("search_gaps", "run_search_gaps"):
        gaps = receipt[key]
        for extra in ("continuity", "continuity_digest", "retry_on", "reason"):
            gaps.pop(extra, None)
        gaps["counts"].pop("overdue")
        if not issued:
            del receipt[key]
    path = root/f"radar_{NOW.date()}.json"
    path.write_text(json.dumps(receipt), encoding="utf8")
    store = leads.load(root/"leads")
    leads.set_source_state(store, DELIVERY, receipt=receipt, version=lead_state.digest(receipt),
                           previous=lead_state.digest({}))
    leads.save(store, root/"leads")
    return path


def empty_plan_context():
    from engine_b.impact import Context
    return Context(briefs=[], readings={}, watches=[], companies={}, shared=frozenset(),
                   node_names={}, lifecycle=None), {}


def prepare_next(root):
    radar.prepare("new", root/f"radar_batch_{NOW.date()}.json", max_items=0, today=NOW.date(),
                  receipt_dir=root, themes={}, watches=[], plan_context=empty_plan_context)


@pytest.mark.parametrize("interruption", ["no", "retry", "next_day"])
def test_cutover_before_proposal_replacement(tmp_path, interruption):
    legacy(tmp_path)
    prepare_next(tmp_path)
    (tmp_path/f"radar_proposals_{NOW.date()}.json").unlink(missing_ok=True)
    if interruption == "retry":
        prepare_next(tmp_path)
    if interruption != "next_day":
        receipt, _ = batch(tmp_path, "new")
        assert pending(receipt)[KEY]["run_id"] == "old"
    later, _ = batch(tmp_path, "next", offset=1)
    assert later["search_gaps"]["added"] == [dict(lead_id=KEY, day="2026-12-20", added_on="2026-12-21",
                                                      run_id="old", session="old")]


def test_cutover_missing_inputs_cannot_replace_legacy(tmp_path):
    path = legacy(tmp_path)
    before = path.read_bytes()
    with pytest.raises(ValueError):
        batch(tmp_path, "direct")
    assert path.read_bytes() == before
    with pytest.raises(ValueError):
        prepare_next(tmp_path)


@pytest.mark.parametrize("field", ["day", "run_id", "session", "added_on"])
def test_verify_committed_origin_before_reusing_room(tmp_path, field):
    batch(tmp_path, "a", titles=[URL])
    path = tmp_path/"leads"
    store = leads.load(path)
    store["leads"][KEY]["search_origin"][field] = "2026-12-19"
    leads.save(store, path)
    before = path.read_bytes()
    with pytest.raises(ValueError):
        batch(tmp_path, "b", titles=[URL+"/new"])
    assert path.read_bytes() == before


@pytest.mark.parametrize("change", ["not_added", "wrong_one"])
def test_cannot_relabel_or_swap_selected_with_new_digest(tmp_path, change):
    if change == "wrong_one":
        batch(tmp_path, "a", facts=[FACT], titles=[URL])
    receipt, args = batch(tmp_path, "b", offset=1, titles=[URL+"/new"])
    gaps, report = receipt["run_search_gaps"], receipt["search_gaps"]
    flow = gaps["continuity"]
    new = gaps["added"][0]["lead_id"]
    assert new != KEY
    if change == "not_added":
        flow["existing"].append(new)
        for part in (gaps, report):
            part["counts"].update(added=0, existing=1)
            part["added"].clear()
    else:
        flow["waiting"].pop(KEY)
        flow["waiting"][new] = flow["found"][new]
        for part in (gaps, report):
            part["added"][0].update(lead_id=KEY, day="2026-12-20", run_id="a", session="a")
    gaps["continuity_digest"] = lead_state.digest(flow)
    (tmp_path/f"radar_{args[1]}.json").write_text(json.dumps(receipt), encoding="utf8")
    with pytest.raises(ValueError):
        _radar_deduplicated(*args)


def test_two_relay_paths_reopen_on_partial_original(tmp_path):
    store = leads.empty_store()
    def register(url, source):
        lid, _ = leads.register(store, source=source, url=url, title="合作公告",
                                raw_text="Company announces a new optical contract", seen_at=NOW.isoformat())
        return store["leads"][lid]
    owner = register(FACT, "official:news")
    relay = register(URL, "x:one")
    manual = register(URL+"/manual", "x:two")
    lid = owner["lead_id"]
    owner.update(status="parked", refs=dict(trace_status="original_obtained", trace_requires_user="false",
                                            trace_gap="resolved", trace_original_url=FACT))
    leads.triage(store, relay["lead_id"], go=False, tier=3, reason="重複轉述", covered_by=lid)
    # 舊版轉述未記承接者，交由研究補核。
    manual.update(status="triaged_no_go", triage=dict(reason="重複轉述"))
    task, = coverage_review.tasks(store, NOW)[0]["轉述"]
    coverage_review.record(store, manual["lead_id"], f"{task['token']}｜承接｜{FACT}｜正文｜確認訂約｜{lid}", now=NOW)
    assert not coverage_review.tasks(store, NOW)[0]["轉述"]
    leads.annotate_refs(store, lid, refs={"trace_status": "partial"})
    assert {t["lead_id"] for t in coverage_review.tasks(store, NOW)[0]["轉述"]} == {KEY, manual["lead_id"]}


def test_first_import_same_url_keeps_earliest_and_latest_observation(tmp_path):
    old = tmp_path/"old"
    old.mkdir()
    legacy(old)
    previous = "2026-11-21"
    for name in ("radar", "radar_proposals", "radar_batch"):
        text = (old/f"{name}_{NOW.date()}.json").read_text("utf8").replace("2026-12-20", previous)
        data = json.loads(text)
        if name == "radar":
            data.pop("input_digest")
        (tmp_path/f"{name}_{previous}.json").write_text(json.dumps(data), encoding="utf8")
    receipt, _ = batch(tmp_path, "new", titles=[URL], facts=[FACT], offset=1)
    assert receipt["run_search_gaps"]["continuity"]["found"][KEY]["run_id"] == "new"
    assert pending(receipt)[KEY]["day"] == previous
    assert receipt["search_gaps"]["counts"]["overdue"] == 1


def test_cutover_uses_committed_receipt_if_publication_interrupted(tmp_path, monkeypatch):
    legacy(tmp_path).unlink()
    monkeypatch.setattr(radar, "OUT_DIR", tmp_path)
    monkeypatch.setattr(leads, "DEFAULT_LEADS_PATH", tmp_path/"leads")
    prepare_next(tmp_path)
    receipt, _ = batch(tmp_path, "new")
    assert pending(receipt)[KEY]["run_id"] == "old"


def test_changed_cutover_input_cannot_replace_batch(tmp_path):
    legacy(tmp_path)
    old = tmp_path/f"radar_proposals_{NOW.date()}.json"
    before = (tmp_path/f"radar_batch_{NOW.date()}.json").read_bytes()
    old.write_text(old.read_text("utf8").replace(TITLE, TITLE+" changed"), encoding="utf8")
    with pytest.raises(ValueError, match="換版"):
        prepare_next(tmp_path)
    assert (tmp_path/f"radar_batch_{NOW.date()}.json").read_bytes() == before


def test_replay_verifies_order_even_when_local_and_daily_checksums_match(tmp_path):
    from engine_b.radar_gaps import candidate_digest
    batch(tmp_path, "first", facts=[FACT], titles=[URL])
    row, args = batch(tmp_path, "next", offset=1, titles=[URL+"/new"])
    gaps = row["run_search_gaps"]
    flow = gaps["continuity"]
    new = gaps["added"][0]["lead_id"]
    flow["waiting"] = {new: flow["found"][new]}
    for part in (gaps, row["search_gaps"]):
        part["added"][0].update(lead_id=KEY, day="2026-12-20", run_id="first", session="first")
    gaps["continuity_digest"] = lead_state.digest(flow)
    stamp = candidate_digest(row)
    for part in (row["summary"], row["run_summary"], args[-1]["summary"]):
        part["candidate_digest"] = stamp
    (tmp_path/f"radar_{args[1]}.json").write_text(json.dumps(row), encoding="utf8")
    with pytest.raises(ValueError, match="選取"):
        _radar_deduplicated(*args)


def test_daily_run_rejects_relabelled_existing_with_rewritten_receipt(tmp_path):
    from engine_b.radar_gaps import candidate_digest
    row, args = batch(tmp_path, "first", titles=[URL])
    gaps = row["run_search_gaps"]
    flow = gaps["continuity"]
    flow["existing"] = [KEY]
    for part in (gaps, row["search_gaps"]):
        part["counts"].update(added=0, existing=1)
        part["added"].clear()
    gaps["continuity_digest"] = lead_state.digest(flow)
    row["summary"]["candidate_digest"] = row["run_summary"]["candidate_digest"] = candidate_digest(row)
    (tmp_path/f"radar_{args[1]}.json").write_text(json.dumps(row), encoding="utf8")
    with pytest.raises(ValueError, match="雷達收據與本輪"):
        _radar_deduplicated(*args)


def test_cannot_downgrade_current_receipt_to_unverified_legacy(tmp_path):
    row, args = batch(tmp_path, "first", titles=[URL])
    for key in ("candidate_schema", "run_search_gaps", "search_gaps", "earlier_runs",
                "run_summary", "run_rejected", "input_digest"):
        del row[key]
    (tmp_path/f"radar_{args[1]}.json").write_text(json.dumps(row), encoding="utf8")
    with pytest.raises(ValueError, match="補查依據"):
        _radar_deduplicated(*args)


@pytest.mark.parametrize("damage", ["date", "both_dates", "no_commit"])
def test_first_run_only_spends_from_a_confirmed_same_day_receipt(tmp_path, damage):
    from engine_b.radar_gaps import DELIVERY
    batch(tmp_path, "a", titles=[URL], limit=10)
    batch(tmp_path, "b", offset=1, titles=[URL+"/b"], limit=10)
    path = tmp_path/"leads"
    store = leads.load(path)
    old = store["leads"][KEY]
    old["search_origin"]["added_on"] = "2026-12-22"
    if damage != "date":
        old["first_seen"] = (NOW + timedelta(days=2)).isoformat()
    if damage == "no_commit":
        store["source_state"].pop(DELIVERY)
    leads.save(store, path)
    before = path.read_bytes()
    titles = [URL+s for s in ("/c", "/d", "/e")]
    with pytest.raises(ValueError, match="補收"):
        batch(tmp_path, "c", offset=2, titles=titles, limit=10)
    assert not (tmp_path/"radar_2026-12-22.json").exists() and path.read_bytes() == before
    if damage != "no_commit":
        old["search_origin"]["added_on"] = "2026-12-20"
        old["first_seen"] = NOW.isoformat()
        leads.save(store, path)
        receipt, _ = batch(tmp_path, "c", offset=2, titles=titles, limit=10)
        assert {r["lead_id"] for r in receipt["search_gaps"]["added"]} == {leads.lead_id_for(u) for u in titles}
        assert not receipt["run_search_gaps"]["earlier_today"]
        again, _ = batch(tmp_path, "d", offset=2, titles=[URL+"/f"], limit=10)
        assert len(again["run_search_gaps"]["earlier_today"]) == 3 and not again["run_search_gaps"]["added"]


@pytest.mark.parametrize("offset", [0, 2])
def test_no_same_day_parent_rejects_unearned_carry_even_when_resealed(tmp_path, offset):
    from engine_b.radar_gaps import candidate_digest
    if offset:
        batch(tmp_path, "a", titles=[URL], limit=10)
        batch(tmp_path, "b", offset=1, titles=[URL+"/b"], limit=10)
    row, args = batch(tmp_path, "c", offset=offset, limit=10)
    gaps, report = row["run_search_gaps"], row["search_gaps"]
    ghost = dict(lead_id=KEY, day="2026-12-20", added_on=args[1], session="a", run_id="a")
    gaps["earlier_today"] = [ghost]
    report.update(added=[ghost])
    report["counts"]["added"] = 1
    for part in (row["summary"], row["run_summary"], args[-1]["summary"]):
        part["candidate_digest"] = candidate_digest(row)
    (tmp_path/f"radar_{args[1]}.json").write_text(json.dumps(row), encoding="utf8")
    with pytest.raises(ValueError, match="補收"):
        _radar_deduplicated(*args)


def test_legacy_same_day_issued_supplement_counts_once(tmp_path):
    legacy(tmp_path, received=True)
    prepare_next(tmp_path)
    row, _ = batch(tmp_path, "new", titles=[URL+"/b", URL+"/c", URL+"/d"], limit=10)
    gaps = row["run_search_gaps"]
    assert [r["lead_id"] for r in gaps["earlier_today"]] == [KEY]
    assert len(gaps["added"]) == 2 and len(pending(row)) == 1
    assert len(row["search_gaps"]["added"]) == 3
    replay, _ = batch(tmp_path, "again", limit=10)
    assert not replay["run_search_gaps"]["added"]
    assert replay["search_gaps"]["added"] == row["search_gaps"]["added"]


def test_legacy_without_itemized_receipt_cannot_charge_today_or_tomorrow(tmp_path):
    path = legacy(tmp_path, received=True, issued=False)
    before = path.read_bytes()
    prepare_next(tmp_path)
    with pytest.raises(ValueError, match="補收"):
        batch(tmp_path, "new", titles=[URL+"/b"], limit=10)
    assert before == path.read_bytes()
    row, _ = batch(tmp_path, "next", offset=1, titles=[URL+"/b", URL+"/c", URL+"/d"], limit=10)
    assert not row["run_search_gaps"]["earlier_today"]
    assert len(row["search_gaps"]["added"]) == 3
    assert KEY not in {r["lead_id"] for r in row["search_gaps"]["added"]}


def test_uncommitted_title_cannot_spend_daily_budget(tmp_path):
    from engine_b import radar_gaps
    store = leads.empty_store()
    lid, _ = leads.register(store, source="web_radar:new", url=URL, title=TITLE, seen_at=NOW.isoformat())
    store["leads"][lid]["search_origin"] = dict(day="2026-12-20", run_id="ghost", session="s",
                                               added_on="2026-12-20")
    with pytest.raises(ValueError, match="補收"):
        radar_gaps.supplement(store, tmp_path, today=NOW.date(), now=NOW)


def test_prepare_preserves_unverifiable_legacy_files_before_search(tmp_path, monkeypatch):
    legacy(tmp_path, received=True, issued=False)
    monkeypatch.setattr(radar, "OUT_DIR", tmp_path)
    monkeypatch.setattr(leads, "DEFAULT_LEADS_PATH", tmp_path/"leads")
    previous = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    with pytest.raises(ValueError, match="補收"):
        prepare_next(tmp_path)
    assert previous == {p.name: p.read_bytes() for p in tmp_path.iterdir()}


def manual_after_issue(root, *, received=False, modern=False):
    # 模擬舊版補收另存於原帳，排程已交付的逐筆收據沒有這筆。
    if modern:
        batch(root, "new", limit=10, titles=[URL])
    else:
        legacy(root, received=received)
    store = leads.load(root/"leads")
    lid, _ = leads.register(store, source="web_radar:new", url=URL+"/manual", title=TITLE,
                            source_class="secondary", seen_at=(NOW+timedelta(hours=1)).isoformat())
    store["leads"][lid]["search_origin"] = dict(day="2026-11-20", run_id="manual", session="manual",
                                                added_on="2026-12-20")
    leads.save(store, root/"leads")
    return lid


@pytest.mark.parametrize("received", [False, True])
@pytest.mark.parametrize("offset", [1, 35])
def test_legacy_extra_not_billed_after_rollover(tmp_path, monkeypatch, received, offset):
    key = manual_after_issue(tmp_path, received=received)
    day = (NOW + timedelta(days=offset)).date()
    monkeypatch.setattr(radar, "OUT_DIR", tmp_path)
    monkeypatch.setattr(leads, "DEFAULT_LEADS_PATH", tmp_path/"leads")
    before = (tmp_path/f"radar_{NOW.date()}.json").read_bytes()
    original = leads.load(tmp_path/"leads")["leads"][key]
    with pytest.raises(ValueError, match="補收"):
        prepare_next(tmp_path)
    radar.prepare("next", tmp_path/f"radar_batch_{day}.json", max_items=0, today=day,
                  receipt_dir=tmp_path, themes={}, watches=[], plan_context=empty_plan_context)
    titles = [URL+i for i in ("/c", "/d", "/e")]
    one, _ = batch(tmp_path, "next", titles=titles, offset=offset, limit=10)
    assert not one["run_search_gaps"]["earlier_today"]
    assert {r["lead_id"] for r in one["search_gaps"]["added"]} == {leads.lead_id_for(u) for u in titles}
    two, _ = batch(tmp_path, "repeat", offset=offset, limit=10)
    assert not two["run_search_gaps"]["added"]
    for item in (one, two):
        assert item["search_gaps"]["legacy_extra"] == [key]
        assert "舊版收據未列 1 則" in str(events_block(digest=None, receipt=item, digest_problem=None, radar_problem=None))
    assert leads.load(tmp_path/"leads")["leads"][key] == original
    assert (tmp_path/f"radar_{NOW.date()}.json").read_bytes() == before
    tomorrow, _ = batch(tmp_path, "after", offset=offset+1, limit=10)
    assert not tomorrow["search_gaps"].get("legacy_extra")


@pytest.mark.parametrize("damage", ["same_day", "issued_changed", "issued_gone", "modern"])
def test_legacy_exception_does_not_hide_invalid_receipts(tmp_path, damage):
    manual_after_issue(tmp_path, received=True, modern=damage == "modern")
    path = tmp_path/"leads"
    store = leads.load(path)
    if damage == "issued_changed":
        store["leads"][KEY]["search_origin"]["session"] = "other"
    if damage == "issued_gone":
        del store["leads"][KEY]
    leads.save(store, path)
    before = path.read_bytes()
    with pytest.raises(ValueError, match="補收"):
        batch(tmp_path, "changed", offset=0 if damage == "same_day" else 1, limit=10)
    assert path.read_bytes() == before

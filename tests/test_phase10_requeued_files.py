"""重排轉交只列文件識別。驗同次與下一次、盲讀和失效收據。"""
from __future__ import annotations

from copy import deepcopy
import json

import pytest

from engine_b import cli, leads, research_handoff as rh

WID = "ew_1234_2026-11-01"
BEFORE = "2025-12-21T23:58:00+08:00"
MIDDLE = "2025-12-21T15:59:00+00:00"
AFTER = "2025-12-22T00:00:00+08:00"
SECRET = "不得把預篩引文或指示印到研究清單"


def sample():
    store = leads.empty_store()
    lid, *files = [leads.register(store, source="mops:test", url=f"https://example.org/{i}",
                                  title="同一份標題", seen_at=BEFORE)[0] for i in range(4)]
    leads.triage(store, lid, go=True, tier=2, reason="機器設備",
                 classification={"content_type": "financial_fact", "decision_impact": "confidence_only"})
    row = store["leads"][lid]
    trigger = f"event_watch:{WID}"
    row["refs"] = dict(trace_status="partial", parked_reason="等買方揭露原廠",
                       trace_requeued_at=MIDDLE, trace_requeue_trigger=trigger,
                       trace_trigger_watch_ref=WID, trace_trigger_event_ref="lead:" + files[0])
    row["requeued"] = [dict(at=MIDDLE, trigger=trigger, watch_id=WID, reason=SECRET, from_status="parked")]
    wake = dict(kind="entity_filing_signal", at=BEFORE, lead_id=files[0], matched=files, wake_lead=lid)
    watch = dict(watch_id=WID, wake_lead=lid, kind=wake["kind"], status="active",
                 created_at=BEFORE, expires="2025-12-31",
                 reactivations=[dict(at=AFTER, woken_by=wake)],
                 wake_judgments=[dict(lead_id=files[0], at=MIDDLE, touches="no", note=SECRET)])
    return store, row, watch, files


def test_previous_trace_points_to_recorded_fields_only_and_does_not_copy_values():
    _, row, _, _ = sample()
    refs = row["refs"]
    refs.update(trace_requeued_at=AFTER, trace_attempts_ref="local/only.md",
                primary_url="https://example.org/report", trace_original_url="  ", trace_gap="restricted")
    previous = deepcopy(row)
    text = cli._previous_conclusion(row)
    assert "trace_attempts_ref、primary_url" in text and "同一 lead_id" in text
    assert "trace_original_url" not in text and "local/only.md" not in text and "example.org" not in text
    assert row == previous
    refs.update(trace_attempts_ref=None, primary_url=[], trace_original_url="https://example.org/first")
    assert "trace_original_url" in cli._previous_conclusion(row)
    refs.pop("trace_original_url")
    assert "同一 lead_id" not in cli._previous_conclusion(row)
    refs.pop("trace_requeued_at")
    refs.update(trace_attempts_ref="here")
    assert cli._previous_conclusion(row) is None


def test_requeue_uses_same_episode_not_latest_or_a_first_document_shortcut():
    store, row, w, ids = sample()
    later = dict(kind=w["kind"], at="2026-12-22T00:10:00+08:00",
                 lead_id="lead_" + "5"*32, wake_lead=row["lead_id"])
    w["reactivations"].append(dict(at="2026-12-22T00:11:00+08:00", woken_by=later))
    w["woken_by"] = later
    w["status"] = "fired"
    before = deepcopy([store, w])
    info = rh.requeued_files(row, [w], store["leads"])
    assert info == {"matched": True, "first": ids[0], "pending": ids[1:], "recorded": [ids[0]]}
    assert [store, w] == before
    line = cli._previous_conclusion(row, info)
    assert all(line.count(k) == 1 for k in ids)
    assert line.index(ids[1]) < line.index(ids[2]) < line.index(ids[0])
    assert SECRET not in line and later["lead_id"] not in line


@pytest.mark.parametrize("case", [
    "another_owner", "another_question", "wrong_first", "stale_refs", "duplicate", "duplicate_watch",
    "no_history", "no_timestamp", "bad_time", "later", "earlier", "future_record", "outside_record",
    "incomplete_judgment", "new_trigger", "bad_matched", "no_file", "wrong_file", "corrupt", "odd_key",
    "retargeted", "retargeted_during", "future_file", "duplicate_receipt", "missing_stamp", "reordered",
    "missing_trigger", "new_owner", "future_episode", "first_after_wake", "wrong_status",
])
def test_unknown_provenance_stays_unverified(case):
    store, row, w, ids = sample()
    latest = row["requeued"][-1]
    episode = w["reactivations"][0]
    wake = episode["woken_by"]
    data = store["leads"]
    if case == "another_owner":
        wake["wake_lead"] = ids[1]
    elif case == "missing_trigger":
        del row["refs"]["trace_requeue_trigger"]
    elif case == "new_owner":
        row["refs"]["trace_requeue_trigger"] = "user_go"
    elif case == "future_episode":
        episode["at"] = "2099-12-22T00:00:00+08:00"
    elif case == "first_after_wake":
        data[ids[0]]["first_seen"] = MIDDLE
    elif case == "wrong_status":
        latest["from_status"] = "pending"
    elif case == "another_question":
        w["wake_lead"] = ids[1]
    elif case == "wrong_first":
        row["refs"]["trace_trigger_event_ref"] = "lead:" + ids[2]
    elif case == "stale_refs":
        latest["at"] = BEFORE
    elif case == "duplicate":
        w["reactivations"].append(deepcopy(episode))
    elif case == "duplicate_watch":
        pass
    elif case == "no_history":
        row.pop("requeued")
    elif case == "no_timestamp":
        episode.pop("at")
    elif case == "bad_time":
        wake["at"] = "2026-12-21T23:58:00"
    elif case == "later":
        wake["at"] = AFTER
    elif case == "earlier":
        episode["at"] = BEFORE
    elif case == "future_record":
        w["wake_judgments"][0]["at"] = AFTER
    elif case == "outside_record":
        w["wake_judgments"][0]["at"] = "2025-01-01T10:00:00+08:00"
    elif case == "incomplete_judgment":
        w["wake_judgments"][0].pop("touches")
    elif case == "new_trigger":
        row["requeued"].append(dict(at=AFTER, trigger="user_go"))
    elif case == "bad_matched":
        wake["matched"] = ids[1]
    elif case == "no_file":
        del data[ids[2]]
    elif case == "wrong_file":
        data[ids[1]]["lead_id"] = ids[0]
    elif case == "corrupt":
        w["wake_judgments"] = 42
    elif case in ("retargeted", "retargeted_during"):
        w["retargets"] = [dict(at=AFTER if case == "retargeted" else MIDDLE,
                               from_entities=["co:original"], to_entities=["co:other"])]
    elif case == "future_file":
        data[ids[1]]["first_seen"] = AFTER
    elif case == "duplicate_receipt":
        w["wake_judgments"].append(deepcopy(w["wake_judgments"][0]))
    elif case == "missing_stamp":
        del row["refs"]["trace_requeued_at"]
    elif case == "reordered":
        wake["matched"] = list(reversed(ids))
    elif case == "odd_key":
        wake["matched"] = [*ids, SECRET]
        data[SECRET] = {"lead_id": SECRET}
    info = rh.requeued_files(row, [w, w] if case == "duplicate_watch" else [w], data)
    assert info == {"matched": False}
    line = cli._previous_conclusion(row, info)
    assert "原件未核" in line and not any(k in line for k in ids)
    assert SECRET not in line


def test_positive_still_shown_and_non_document_requeue_cannot_borrow_old_reference():
    store, row, w, ids = sample()
    w["wake_judgments"].append(dict(lead_id=ids[1], at=MIDDLE, touches="yes", quote=SECRET))
    info = rh.requeued_files(row, [w], store["leads"])
    assert info["recorded"] == ids[:2] and info["pending"] == ids[2:]
    assert ids[1] in cli._previous_conclusion(row, info) and SECRET not in str(info)
    for kind in ("user_document", "public_document_retry", "user_go"):
        row["refs"]["trace_requeue_trigger"] = kind
        row["requeued"].append(dict(trigger=kind, at=AFTER))
        assert rh.requeued_files(row, [w], store["leads"]) is None
        line = cli._previous_conclusion(row)
        assert kind in line and ids[0] not in line


def test_related_document_reference_stays_when_it_matches_its_own_trigger():
    store, row, w, ids = sample()
    trigger = "related_triaged_lead:" + ids[1]
    row["refs"]["trace_requeue_trigger"] = trigger
    row["requeued"].append(dict(trigger=trigger, at=AFTER))
    assert rh.requeued_files(row, [w], store["leads"]) is None
    assert "trace_trigger_event_ref" not in cli._queue_lead(row)["refs"]
    row["refs"]["trace_trigger_event_ref"] = "lead:" + ids[1]
    assert cli._queue_lead(row)["refs"]["trace_trigger_event_ref"] == "lead:" + ids[1]


def test_date_poll_and_single_file():
    store, row, w, ids = sample()
    docs = store["leads"]
    wake = w["reactivations"][0]["woken_by"]
    wake["matched"] = ids[:1]
    w["wake_judgments"] = []
    assert rh.requeued_files(row, [w], docs)["pending"] == ids[:1]
    row["refs"]["trace_trigger_event_ref"] = "watch:" + WID
    for kind in ("date", "poll_hit"):
        w["kind"] = kind if kind == "date" else "entity_filing_signal"
        w["reactivations"] = [] if kind == "date" else [dict(at=AFTER, woken_by=dict(
            kind="poll_hit", wake_lead=row["lead_id"], at=BEFORE, note=SECRET))]
        info = rh.requeued_files(row, [w], docs)
        assert not info["matched"] and "url" not in info
        line = cli._previous_conclusion(row, info)
        assert "未核" in line and SECRET not in line and ids[0] not in line


@pytest.mark.parametrize("case", ["valid", "earlier", "late_document", "late_origin", "late_watch", "before_origin",
                                  "expired", "unknown_time", "missing_origin", "stale_owner", "premature_first"])
def test_receipt_needs_the_original_question_watch_and_each_document_in_order(case):
    store, row, watch, ids = sample()
    later = store["leads"][ids[1]]
    later["first_seen"] = MIDDLE
    judgment = dict(lead_id=ids[1], at=MIDDLE, touches="yes")
    watch["wake_judgments"].append(judgment)
    if case == "earlier":
        judgment["at"] = "2025-12-21T15:58:20+00:00"
    if case == "late_document":
        later["first_seen"] = AFTER
    if case == "late_origin":
        row["first_seen"] = AFTER
    if case == "late_watch":
        watch["created_at"] = MIDDLE
    if case == "before_origin":
        row["first_seen"] = "2025-12-21T23:57:59+08:00"
        watch["created_at"] = "2025-12-21T23:57:58+08:00"
    if case == "expired":
        watch["expires"] = "2025-12-20"
    if case == "unknown_time":
        later["first_seen"] = "2025-12-21T23:58:30"
    if case == "missing_origin":
        del store["leads"][row["lead_id"]]
    if case == "stale_owner":
        store["leads"][row["lead_id"]] = {**row, "first_seen": AFTER}
    if case == "premature_first":
        store["leads"][ids[0]]["first_seen"] = "2025-12-21T23:57:30+08:00"
    info = rh.requeued_files(row, [watch], store["leads"])
    if case == "valid":
        assert info["recorded"] == ids[:2] and info["pending"] == ids[2:]
    else:
        assert info == {"matched": False}


HIT = "https://example.org/issuer/hit-123"


@pytest.mark.parametrize("kind", ["poll", "date_poll", "date"])
@pytest.mark.parametrize("hint", ["previous", "custom", "updated", "long", "wrong_day"])
def test_replaced_query_before_hit_or_date(monkeypatch, kind, hint):
    store, row, w = consume_nonfile(monkeypatch, kind)
    before = "2025-12-05T10:00:00+08:00"
    row["first_seen"] = w["created_at"] = before
    old = "買方是否具名" * (60 if hint == "long" else 1)
    row["trace_history"] = [{"at": "2025-12-07T09:00:00+08:00", "trace_next_trigger": old}]
    current = "買方是否付款"
    if hint == "wrong_day":
        current += "，2025-12-25 回查"
        if kind == "date_poll":
            w["until"] = "2025-12-25"  # 同一天期才算提前收到，舊日期的反例另驗。
    row["refs"]["trace_next_trigger"] = current
    w["poll"]["query_hint"] = {"updated": current, "custom": "source:ir 設備付款",
                                "wrong_day": current}.get(hint, old[:200])
    info = rh.requeued_files(row, [w], store["leads"])
    line = cli._previous_conclusion(row, info)
    # 網搜可以提早叫醒。未到日不能冒充日期已到。
    if hint in ("custom", "updated") or (kind != "date" and hint == "wrong_day"):
        assert info["matched"]
        assert kind == "date" or HIT in line
    else:
        assert not info["matched"] and "未核" in line and HIT not in line + str(info)


@pytest.mark.parametrize("poll", [True, False])
@pytest.mark.parametrize("case", ["alias", "identity", "kind", "restored", "first_question"])
def test_explicit_wait_must_match_the_source_subject(monkeypatch, poll, case):
    store, row, w = consume_nonfile(monkeypatch, "poll") if poll else sample()[:3]
    w["entities"] = ["co:axt"]
    row["refs"].update(trace_trigger_kind="primary_source_signal", trace_trigger_entities=["co:axt"])
    monkeypatch.setattr(leads, "_now", lambda: AFTER)
    if case in ("identity", "kind"):
        # 舊批首次遇到這個欄位時沒有變動史。仍須核對目前明示的目標。
        if case == "identity":
            row["refs"]["trace_trigger_entities"] = ["co:nvidia"]
        else:
            row["refs"]["trace_trigger_kind"] = "related_entity_signal"
    if case == "restored":
        for who in ("co:nvidia", "co:axt"):
            leads.annotate_refs(store, row["lead_id"], refs={"trace_trigger_entities": [who]})
    if case == "first_question":
        row["refs"].pop("trace_next_trigger", None)
        leads.annotate_refs(store, row["lead_id"], refs={"trace_next_trigger": "付款資料"})
    info = rh.requeued_files(row, [w], store["leads"])
    assert info["matched"] == (case == "alias")
    if not info["matched"]:
        assert "未核" in cli._previous_conclusion(row, info) and HIT not in str(info)


@pytest.mark.parametrize("kind", ["date", "entity_filing_signal"])
@pytest.mark.parametrize("style", ["auto", "custom", "unchanged"])
def test_repark_updates_only_automatic_query_and_explicit_date(tmp_path, monkeypatch, kind, style):
    from datetime import date
    from engine_b import event_watch as ew, watch_poll as wp
    from types import SimpleNamespace

    monkeypatch.setattr(ew, "WATCHES_PATH", tmp_path / "watches.json")
    monkeypatch.setattr(ew, "_today", lambda: date(2025, 12, 5))
    monkeypatch.setattr(ew, "_now", lambda: "2025-12-05T10:01:00+08:00")
    monkeypatch.setattr(leads, "_now", lambda: "2025-12-05T10:00:00+08:00")
    store, row, _, _ = sample()
    row.pop("requeued")
    row["refs"] = {}
    row["triage"]["decided_at"] = row["first_seen"] = "2025-12-05T09:00:00+08:00"
    old, new = "2025-12-10 查具名", "2025-12-20 查付款"
    custom = "AXT site:sec.gov 買方"
    refs = dict(trace_status="partial", parked_reason="等買方公告", trace_next_trigger=old,
                trace_requires_user="false", trace_trigger_kind=kind,
                trace_trigger_entities=["co:axt"] if kind != "date" else [])
    lid = row["lead_id"]
    leads.advance(store, lid, "parked", ref=refs)
    data = ew.load_watches()
    w, = data["watches"]
    w["poll"]["eligible"] = True
    if style == "custom":
        w["poll"]["query_hint"] = custom
    ew.save_watches(data)
    leads.advance(store, lid, "pending")
    leads.advance(store, lid, "parked", ref={**refs, "trace_next_trigger": old if style == "unchanged" else new})
    data = ew.load_watches()
    watch, = data["watches"]
    assert watch["watch_id"] == w["watch_id"]
    assert watch["until"] == ("2025-12-10" if style == "unchanged" else "2025-12-20")
    expected = {"custom": custom, "unchanged": old, "auto": new}[style]
    assert watch["poll"]["query_hint"] == expected
    assert len(watch.get("retargets", [])) == int(style != "unchanged")
    item, = wp.build_items(data, registry=SimpleNamespace(company=lambda e: None), leads_store=store["leads"],
                           today=date(2025, 12, 6), max_items=3)
    assert item["query_hint"] == expected
    ew.record_poll_hit(data, w["watch_id"], url=HIT, title="買方", summary="摘要",
                       why="具名", claimed_published_at=None, run_id="test")
    assert expected in "\n".join(wp.queue_lines(data, store["leads"]))


def consume_nonfile(monkeypatch, kind, url=HIT):
    from engine_b import event_watch as ew
    store, row, w, _ = sample()
    row["status"] = "parked"
    row.pop("requeued")
    row["refs"] = dict(trace_status="partial", parked_reason="等買方揭露原廠",
                       trace_requires_user="false", trace_next_trigger="原件")
    w.update(reactivations=[], wake_judgments=[], status="active",
             poll={"eligible": True}, until="2025-12-21" if kind != "poll" else None)
    if kind != "poll":
        w["kind"] = "date"
    data = {"watches": [w]}
    monkeypatch.setattr(ew, "_now", lambda: BEFORE)
    if kind == "date":
        from datetime import date
        ew.check_watches(data, today=date(2025, 12, 21))
    else:
        ew.record_poll_hit(data, WID, url=url, title="原件", summary=SECRET, why=SECRET,
                           claimed_published_at=None, run_id="one")
        ew.judge_poll_hit(data, WID, url=url, touches=True, note=SECRET, quote=SECRET)
    monkeypatch.setattr(ew, "_now", lambda: AFTER)
    assert leads.consume_fired_lead_watches(store, data, at=MIDDLE)["requeued"] == [row["lead_id"]]
    return store, row, w


@pytest.mark.parametrize("case", ["poll", "date", "date_poll", "restricted", "private", "ambiguous",
                                  "unknown", "same_time_different_url", "unsigned", "late_poll", "other_episode",
                                  "wrong_lead", "date_too_early", "poll_without_url", "token_url", "stale_ref"])
def test_handoff_points_to_the_exact_hit_without_blind_review_leak(monkeypatch, case):
    kind = "date" if case in ("date", "date_too_early") else "date_poll" if case == "date_poll" else "poll"
    url = HIT + "?token=unsafe" if case == "token_url" else HIT
    store, row, watch = consume_nonfile(monkeypatch, kind, url)
    if case == "date_too_early":
        watch["until"] = "2025-12-22"
    if case == "restricted":
        row["refs"]["trace_gap"] = "restricted"
    if case == "private":
        row["refs"]["trace_requires_user"] = True
    if case == "unknown":
        del row["refs"]["trace_requires_user"]
    if case == "stale_ref":
        row["refs"]["trace_trigger_event_ref"] = "watch:another"
    if kind == "poll":
        hit, = watch["poll"]["hits"]
        wake = watch["reactivations"][0]["woken_by"]
        if case == "ambiguous":
            watch["poll"]["hits"].append(deepcopy(hit))
        if case == "same_time_different_url":
            hit["url"] += "4"
        if case == "unsigned":
            hit["judged"]["touches"] = "no"
        if case == "late_poll":
            hit["at"] = AFTER
        if case == "other_episode":
            hit["judged"]["at"] = MIDDLE
        if case == "wrong_lead":
            wake["wake_lead"] = "another"
        if case == "poll_without_url":
            wake.pop("url")
    before = deepcopy((store, watch))
    info = rh.requeued_files(row, [watch], store["leads"])
    assert before == (store, watch)
    assert info is not None
    line = cli._previous_conclusion(row, info)
    payload = json.dumps([info, cli._queue_lead(row)], ensure_ascii=False)
    assert SECRET not in line + payload
    if case in ("poll", "date_poll"):
        assert info["kind"] == "poll_hit" and info["url"] == HIT
        assert WID in line and "輪詢命中" in line and line.count(HIT) == 1
    elif case == "date":
        assert info["kind"] == "date" and "到日回查" in line and "2025-12-21" in line
    else:
        assert HIT not in line + payload
        assert not info["matched"] and "未核" in line
    assert WID in payload


def test_legacy_anchor_keeps_only_what_can_be_recovered():
    store, row, w, ids = sample()
    del w["reactivations"][0]["woken_by"]["matched"]
    info = rh.requeued_files(row, [w], store["leads"])
    assert info == {"matched": False, "first": ids[0]}
    line = cli._previous_conclusion(row, info)
    assert "完整清單未核" in line and ids[0] in line and ids[1] not in line


@pytest.mark.parametrize("kind", ["poll", "date_poll"])
@pytest.mark.parametrize("change", ["wait", "question", "back_again", "fresh", "other"])
def test_poll_belongs_to_question_at_first_hit(monkeypatch, kind, change):
    store, row, w = consume_nonfile(monkeypatch, kind)
    found = "2025-12-21T23:57:30+08:00"
    old = "2025-12-21T23:57:00+08:00"
    row["first_seen"] = w["created_at"] = old
    hit, = w["poll"]["hits"]
    hit["at"] = found
    changed = "2025-12-21T15:57:40+00:00"
    if change in ("wait", "fresh"):
        w["retargets"] = [{"at": old if change == "fresh" else changed, "from_kind": w["kind"]}]
    else:
        monkeypatch.setattr(leads, "_now", lambda: changed)
        before = row["refs"]["trace_next_trigger"]
        refs = {"trace_next_trigger": "買方付款了嗎"} if change != "other" else {"research_change": "另記說明"}
        leads.annotate_refs(store, row["lead_id"], refs=refs)
        if change == "back_again":
            leads.annotate_refs(store, row["lead_id"], refs={"trace_next_trigger": before})
    info = rh.requeued_files(row, [w], store["leads"])
    line = cli._previous_conclusion(row, info)
    if change in ("fresh", "other"):
        assert info["matched"] and HIT in line
    else:
        assert not info["matched"] and "未核" in line and HIT not in line + str(info)


@pytest.mark.parametrize("kind", ["before_consume", "after_consume", "same", "earlier", "unreadable", "first"])
def test_document_handoff_needs_the_question_at_wake(monkeypatch, kind):
    from engine_b import event_watch as ew
    store, row, watch, ids = sample()
    row["refs"]["trace_next_trigger"] = "等買方具名"
    monkeypatch.setattr(leads, "_now", lambda: AFTER)
    if kind == "unreadable":
        row["trace_history"] = [{"at": "bad", "trace_next_trigger": "舊條件"}]
    elif kind in ("before_consume", "same", "first"):
        row["status"] = "parked"
        row.pop("requeued")
        row["refs"] = dict(trace_status="partial", parked_reason="等買方揭露原廠",
                           trace_requires_user="false", trace_next_trigger="等買方具名",
                           trace_trigger_kind="entity_filing_signal", trace_trigger_entities=["co:AXTI"])
        watch.update(entities=["co:AXTI"], status="fired", woken_by=watch["reactivations"].pop()["woken_by"])
        data = {"watches": [watch]}
        monkeypatch.setattr(ew, "_now", lambda: AFTER)
        monkeypatch.setattr(leads, "_now", lambda: "2025-12-21T23:58:40+08:00")
        ensure = ew.ensure_trace_watch
        monkeypatch.setattr(ew, "ensure_trace_watch", lambda *a, **kw: ensure(*a, **kw, data=data))
        if kind == "first":
            del row["refs"]["trace_next_trigger"]
        leads.advance(store, row["lead_id"], "pending")
        refs = dict(row["refs"])
        if kind in ("before_consume", "first"):
            refs["trace_next_trigger"] = "買方付款了嗎"
        leads.advance(store, row["lead_id"], "parked", ref=refs)
        assert not watch.get("retargets")
        assert leads.consume_fired_lead_watches(store, data, at=MIDDLE)["requeued"] == [row["lead_id"]]
    else:
        if kind == "earlier":
            monkeypatch.setattr(leads, "_now", lambda: "2025-12-21T23:57:00+08:00")
        leads.annotate_refs(store, row["lead_id"], refs={"trace_next_trigger": "買方付款了嗎"})
    info = rh.requeued_files(row, [watch], store["leads"])
    if kind in ("same", "earlier"):
        assert info["matched"] and info["recorded"] == ids[:1]
    else:
        assert info == {"matched": False}
        assert not any(k in cli._previous_conclusion(row, info) for k in ids)


@pytest.mark.parametrize("case", ["complete", "unreadable", "different_store", "manual",
                                  "poll", "date_poll", "date", "poll_restricted", "broken_poll",
                                  "broken_document", "old_broken", "other_reason", "edited_question",
                                  "edited_origin", "edited_old_hit", "edited_origin_then_reverted"])
def test_drain_both_views_share_only_document_references(tmp_path, monkeypatch, capsys, case):
    from engine_b import event_watch as ew, history_review, research_review
    from types import SimpleNamespace

    store, row, watch, ids = sample()
    if case in {"edited_origin", "edited_origin_then_reverted", "edited_old_hit"}:
        if case == "edited_old_hit":
            store, row, watch = consume_nonfile(monkeypatch, "poll")
        monkeypatch.setattr(leads, "_now", lambda: AFTER)
        row["refs"]["trace_original_url"] = "https://example.org/first"
        leads.annotate_refs(store, row["lead_id"], refs={"trace_original_url": "https://example.org/second"})
        if case == "edited_origin_then_reverted":
            leads.annotate_refs(store, row["lead_id"], refs={"trace_original_url": "https://example.org/first"})
        assert row["trace_history"][-1]["trace_source_version"] and "example.org" not in str(row["trace_history"])
    if case == "broken_poll":
        store, row, watch = consume_nonfile(monkeypatch, "poll")
        row["refs"]["trace_gap"] = "restricted"
    if case == "edited_question":
        row["refs"]["trace_next_trigger"] = "買方具名"
        monkeypatch.setattr(leads, "_now", lambda: AFTER)
        leads.annotate_refs(store, row["lead_id"], refs={"trace_next_trigger": "買方付款"})
    if case in ("broken_poll", "broken_document", "old_broken", "other_reason"):
        rec = row["requeued"][-1]
        rec.pop("watch_id")
        rec.pop("trigger")
        if case == "other_reason":
            rec["trigger"] = "other"
        if case == "old_broken":
            row["requeued"].append(dict(trigger="user_go", at=AFTER, reason="主動點名"))
            row["refs"].update(trace_requeue_trigger="user_go", trace_requeued_at=AFTER)
    if case in ("poll", "date_poll", "date", "poll_restricted"):
        store, row, watch = consume_nonfile(monkeypatch, "poll" if case == "poll_restricted" else case)
        if case == "poll_restricted":
            row["refs"]["trace_gap"] = "restricted"
    path = tmp_path / "leads.json"
    monkeypatch.setattr(leads, "DEFAULT_LEADS_PATH", path if case != "different_store" else tmp_path / "other")
    monkeypatch.setattr(ew, "WATCHES_PATH", tmp_path / "watches.json")
    monkeypatch.setattr(cli, "_held", lambda **kw: (frozenset(), frozenset()))
    monkeypatch.setattr(cli, "_closure_line", lambda: "測試用結尾")
    monkeypatch.setattr(history_review, "manifest", lambda: {})
    monkeypatch.setattr(research_review, "status", lambda day: SimpleNamespace(detail=lambda: "回看"))
    if case == "manual":
        row["refs"].update(trace_requeue_trigger="user_document", trace_requeued_at=AFTER)
        row["requeued"].append(dict(trigger="user_document", at=AFTER, reason="主動點名"))
    if case == "unreadable":
        watch["reactivations"].clear()
    if case == "complete":
        row["refs"]["trace_attempts_ref"] = "local/prior-trace.md"
    ew.save_watches(dict(schema_version=1, watches=[watch]))
    leads.save(store, path)
    before = path.read_bytes(), ew.WATCHES_PATH.read_bytes()
    command = ["--leads", str(path), "drain", "--tracked", "", "--limit", "1"]
    assert cli.main(command) == 0
    plain = capsys.readouterr().out
    assert cli.main(command + ["--json"]) == 0
    raw = capsys.readouterr().out
    item, = [r for r in json.loads(raw) if r["kind"] == "lead"]
    assert SECRET not in raw + plain
    assert "等買方揭露原廠" in plain and "partial" in plain
    if case == "complete":
        assert "trace_attempts_ref" in plain and "local/prior-trace.md" not in plain
        assert item["lead"]["refs"]["trace_attempts_ref"] == "local/prior-trace.md"
        info = item["requeued_files"]
        assert info["pending"] == ids[1:] and info["recorded"] == ids[:1]
        assert all(plain.count(k) == 1 for k in ids)
        assert "最先叫醒" in plain
    elif case in ("poll", "date_poll"):
        assert item["requeued_files"]["url"] == HIT and item["requeued_files"]["kind"] == "poll_hit"
        assert plain.count(HIT) == raw.count(HIT) == 1
        assert "輪詢命中" in plain and "到日回查" not in plain
    elif case == "date":
        assert item["requeued_files"]["kind"] == "date" and "到日回查" in plain
        assert HIT not in raw + plain and "輪詢命中" not in plain.split("這次叫醒")[-1]
    elif case in ("poll_restricted", "edited_old_hit"):
        assert HIT not in raw + plain and "網址未核" in plain
        assert not item["requeued_files"]["matched"]
    elif case in ("manual", "old_broken"):
        assert "主動點名" in raw and row["refs"]["trace_requeue_trigger"] in plain
        assert "requeued_files" not in item and ids[0] not in plain + raw
    else:
        assert HIT not in plain + raw
        assert item["requeued_files"] == {"matched": False}
        assert "原件未核" in plain and ids[0] not in raw + plain
    assert before == (path.read_bytes(), ew.WATCHES_PATH.read_bytes())


@pytest.mark.parametrize("key,old,new", [
    ("trace_original_url", "https://example.org/q1", "https://example.org/q2"),
    ("trace_original_date", "2025-12-01", "2025-12-02"),
    ("trace_origin_entity", "co:first", "co:second"),
    ("trace_attempts_ref", "SEC 0000000000-25-123456", "SEC 0000000000-25-123457"),
    ("trace_storage_permission", "repo_excerpt", "local_only"),
])
@pytest.mark.parametrize("case", ["same", "before", "changed", "advance", "first"])
def test_handoff_does_not_relabel_evidence(monkeypatch, key, old, new, case):
    store, row, w, ids = sample()
    if case != "first":
        row["refs"][key] = old
    monkeypatch.setattr(leads, "_now", lambda: "2025-12-21T23:57:00+08:00" if case == "before" else AFTER)
    if case == "advance":
        leads.advance(store, row["lead_id"], "researching", ref={key: new})
    else:
        leads.annotate_refs(store, row["lead_id"], refs={key: old if case == "same" else new})
    receipt = rh.requeued_files(row, [w], store["leads"])
    assert receipt["matched"] == (case in {"same", "before"})
    assert (ids[0] in cli._previous_conclusion(row, receipt)) == receipt["matched"]


OLD = "AXT 公開買方身分 2025-12-10"
NEW = "AXT 設備付款金額 2025-12-20"


def _revised_wait(tmp_path, monkeypatch, *, query=NEW, previous=OLD, kind="date", custom=False):
    from datetime import date
    from engine_b import event_watch as ew

    monkeypatch.setattr(ew, "WATCHES_PATH", tmp_path / "watches.json")
    monkeypatch.setattr(ew, "_today", lambda: date(2025, 12, 5))
    monkeypatch.setattr(ew, "_now", lambda: "2025-12-05T10:01:00+08:00")
    monkeypatch.setattr(leads, "_now", lambda: "2025-12-05T10:00:00+08:00")
    store, row, _, _ = sample()
    row.pop("requeued")
    row["refs"] = {}
    row["triage"]["decided_at"] = row["first_seen"] = "2025-12-05T09:00:00+08:00"
    lid = row["lead_id"]
    refs = dict(trace_status="partial", parked_reason="等買方公告", trace_requires_user="false",
                trace_next_trigger=previous, trace_trigger_kind=kind,
                trace_trigger_entities=["co:axt"] if kind != "date" else [])
    leads.advance(store, lid, "parked", ref=refs)
    assert not row.get("trace_history")
    data = ew.load_watches()
    w, = data["watches"]
    w["poll"]["eligible"] = True
    if custom:
        w["poll"]["query_hint"] = "AXT site:sec.gov"
    ew.save_watches(data)
    leads.advance(store, lid, "pending", ref={"trace_next_trigger": query})
    leads.advance(store, lid, "parked", ref={**refs, "trace_next_trigger": query})
    monkeypatch.setattr(ew, "_now", lambda: "2025-12-06T10:01:00+08:00")
    return store, row, ew.load_watches()


@pytest.mark.parametrize("origin", [True, False])
def test_enriching_missing_provenance_invalidates_the_original_only_once(monkeypatch, origin):
    store, row, w, ids = sample()
    chosen = row if origin else store["leads"][ids[0]]
    assert rh.requeued_files(row, [w], store["leads"])["matched"]
    for stamp in (AFTER, "2025-12-23T00:00:00+08:00"):
        monkeypatch.setattr(leads, "_now", lambda: stamp)
        leads.register(store, source=chosen["source"], url=chosen["url"], title=chosen["title"],
                       seen_at=stamp, form_type="8-K")
        assert chosen["content_updated_at"] == AFTER
        handoff = rh.requeued_files(row, [w], store["leads"])
        if origin:
            assert not handoff["matched"]
        else:
            # 叫醒原題的各份文件保留同次清單。已有紀錄不認定為已核過現版。
            assert handoff["recorded"] == ids[:1] and handoff["pending"] == ids[1:]
            assert "紀錄只對當時版本" in cli._previous_conclusion(row, handoff)


def test_backfill_provenance_also_invalidates_prior_question(monkeypatch):
    store, row, w, _ = sample()
    monkeypatch.setattr(leads, "_now", lambda: AFTER)
    leads.backfill_provenance(store, feeds=[])
    assert row["content_updated_at"] == AFTER
    assert not rh.requeued_files(row, [w], store["leads"])["matched"]


def test_changed_title_breaks_old_question_through_register(monkeypatch):
    store, row, w, _ = sample()
    assert rh.requeued_files(row, [w], store["leads"])["matched"]
    monkeypatch.setattr(leads, "_now", lambda: AFTER)
    lid, new = leads.register(store, source=row["source"], url=row["url"],
                              title=row["title"] + "更正原先說法", seen_at=AFTER)
    assert not new and lid == row["lead_id"] and row["content_updated_at"] == AFTER
    receipt = rh.requeued_files(row, [w], store["leads"])
    assert not receipt["matched"] and "未核" in cli._previous_conclusion(row, receipt)


def test_changing_date_along_with_kind_cannot_bypass_registration(tmp_path, monkeypatch):
    from datetime import date
    from engine_b import watch_poll as wp

    store, row, data = _revised_wait(tmp_path, monkeypatch, custom=True)
    with pytest.raises(leads.LeadStateError):
        leads.annotate_refs(store, row["lead_id"], refs={"trace_next_trigger": OLD, "trace_trigger_kind": "date"})
    assert row["refs"]["trace_next_trigger"] == NEW
    w, = data["watches"]
    w["until"] = "2025-12-10"
    counts = wp.prepare("one", tmp_path / "batch", today=date(2025, 12, 6),
                        data=data, leads_store=store["leads"])
    assert counts["withheld"] == 1 and not counts["selected"]


@pytest.mark.parametrize("wrong", [True, False])
def test_early_hit_only_for_the_registered_date(monkeypatch, wrong):
    store, row, w = consume_nonfile(monkeypatch, "date_poll")
    row["first_seen"] = w["created_at"] = "2025-12-05T10:00:00+08:00"
    row["refs"]["trace_next_trigger"] = "2025-12-25 回查"
    w["until"] = "2025-12-23" if wrong else "2025-12-25"
    w["poll"]["query_hint"] = "AXT site:sec.gov"
    receipt = rh.requeued_files(row, [w], store["leads"])
    assert receipt["matched"] == (not wrong)
    assert (HIT in cli._previous_conclusion(row, receipt)) == (not wrong)


@pytest.mark.parametrize("mode", ["date_only", "same_day", "earlier_pending", "unrelated", "earlier_related"])
def test_one_event_or_date_research_handoff(tmp_path, monkeypatch, mode):
    from datetime import date
    from engine_b import event_watch as ew

    day = date(2025, 12, 21)
    store, row, data = _revised_wait(tmp_path, monkeypatch, kind="entity_filing_signal",
                                     query="2025-12-21 重看，年報期限 2025-12-20")
    w, = data["watches"]
    assert w["until"] == str(day)
    docs = [r for r in store["leads"].values() if r is not row]
    if mode == "date_only":
        docs.clear()
    for doc in docs:
        doc.update(company_id="co:axt", raw_text="設備公告", first_seen="2025-12-20T11:00:00+08:00",
                   triage={"tier": 1, "decision": "go", "decided_at": "2025-12-20T12:00:00+08:00"})
    if mode not in ("same_day", "date_only"):
        monkeypatch.setattr(ew, "_now", lambda: "2025-12-20T13:00:00+08:00")
        ew.check_watches(data, leads=store["leads"], today=date(2025, 12, 20))
        assert w["status"] == "fired"
        if mode == "unrelated":
            for doc in docs:
                ew.judge_wake(data, w["watch_id"], touches=False, note="未回答原題",
                              lead_id=doc["lead_id"], leads=store["leads"])
            assert w["status"] == "active" and w["until"] == str(day)
            docs.clear()
        if mode == "earlier_related":
            ew.judge_wake(data, w["watch_id"], touches=True, quote="設備公告", note="觸及",
                          lead_id=docs[0]["lead_id"], leads=store["leads"])
            monkeypatch.setattr(ew, "_now", lambda: "2025-12-20T15:00:00+08:00")
            assert leads.consume_fired_lead_watches(store, data, at="2025-12-20T14:00:00+08:00")["requeued"]
            assert w["status"] == "active" and w["until"] == str(day)
            return
    monkeypatch.setattr(ew, "_now", lambda: BEFORE)
    ew.check_watches(data, leads={r["lead_id"]: r for r in docs}, today=day)
    monkeypatch.setattr(ew, "_now", lambda: AFTER)
    assert leads.consume_fired_lead_watches(store, data, at=MIDDLE)["requeued"] == [row["lead_id"]]
    assert w["status"] == "consumed"
    result = rh.requeued_files(row, [w], store["leads"])
    assert result["matched"]
    if docs:
        assert result["recheck_on"] == str(day)
        assert set(result["pending"]) == {d["lead_id"] for d in docs}
    else:
        assert result["kind"] == "date"
    assert str(day) in cli._previous_conclusion(row, result)
    assert not ew.check_watches(data, leads=store["leads"], today=day)
    assert not leads.consume_fired_lead_watches(store, data, at=MIDDLE)["requeued"]


@pytest.mark.parametrize("date_first", [False, True])
def test_sequential_triage_includes_all_files_before_consuming(tmp_path, monkeypatch, date_first):
    from datetime import date
    from engine_b import event_watch as ew
    store, row, data = _revised_wait(tmp_path, monkeypatch, kind="entity_filing_signal",
                                     query="2025-12-21 重看驗收")
    day = date(2025, 12, 21)
    monkeypatch.setattr(ew, "_today", lambda *_: day)
    monkeypatch.setattr(ew, "_now", lambda: BEFORE)
    if date_first:
        ew.check_watches(data, today=day)
        ew.save_watches(data)
    ids = []
    for other in list(store["leads"].values()):
        if other is row:
            continue
        other.update(company_id="co:axt", raw_text="設備公告", first_seen="2025-12-21T12:00:00+08:00")
        ids.append(other["lead_id"])
        leads.triage(store, ids[-1], go=True, tier=1, reason="一手設備公告", decided_at=BEFORE,
                     classification={"content_type": "financial_fact", "decision_impact": "confidence_only"})
    data = ew.load_watches()
    w, = data["watches"]
    assert len(ew.fresh_matches(w, store["leads"])) == (3 if date_first else 2)
    monkeypatch.setattr(ew, "_now", lambda: AFTER)
    assert leads.consume_fired_lead_watches(store, data, at=MIDDLE)["requeued"] == [row["lead_id"]]
    result = rh.requeued_files(row, [w], store["leads"])
    assert result["matched"] and set(result["pending"]) == set(ids)
    assert all(k in cli._previous_conclusion(row, result) for k in ids)
    assert not ew.check_watches(data, leads=store["leads"], today=day)


def test_old_wait_alignment_only_for_the_declared_question(tmp_path, monkeypatch):
    from datetime import date
    from engine_b import event_watch as ew
    store, row, data = _revised_wait(tmp_path, monkeypatch, kind="entity_filing_signal",
                                     query="等買方；到 2026-04-30 未出現就重問")
    w, = data["watches"]
    w.update(until=None, expires="2026-02-17")
    today = date(2025, 12, 10)
    assert ew.align_trace_dates(data, store["leads"], today) == [w["watch_id"]]
    assert w["until"] == "2026-04-30" and w["expires"] > w["until"]
    assert not ew.align_trace_dates(data, store["leads"], today)
    assert ew.recheck_date("預計財報 2026-04-30（推估）") is None
    assert ew.next_declared_date("2026-04-01 重看，財報期限 2026-03-31", today=today) == date(2026, 4, 1)


def test_repark_after_the_first_mentioned_date_keeps_future_check(tmp_path, monkeypatch):
    from datetime import date
    from engine_b import event_watch as ew

    store, row, data = _revised_wait(tmp_path, monkeypatch, custom=True)
    monkeypatch.setattr(ew, "_today", lambda: date(2025, 12, 15))
    monkeypatch.setattr(ew, "_now", lambda: "2025-12-15T10:01:00+08:00")
    monkeypatch.setattr(leads, "_now", lambda: "2025-12-15T10:00:00+08:00")
    refs = dict(trace_status="partial", parked_reason="等後續公告", trace_trigger_kind="date",
                trace_requires_user="false", trace_next_trigger="依 2025-12-10 公告，2025-12-20 回查")
    leads.advance(store, row["lead_id"], "pending")
    leads.advance(store, row["lead_id"], "parked", ref=refs)
    data = ew.load_watches()
    w, = data["watches"]
    assert w["until"] == "2025-12-20"
    monkeypatch.setattr(ew, "_now", lambda: BEFORE)
    ew.check_watches(data, today=date(2025, 12, 21))
    monkeypatch.setattr(ew, "_now", lambda: AFTER)
    assert leads.consume_fired_lead_watches(store, data, at=MIDDLE)["requeued"] == [row["lead_id"]]
    assert rh.requeued_files(row, [w], store["leads"])["matched"]


@pytest.mark.parametrize("location", [
    r"\\NAS\private\hidden", r"..\private\hidden", r".state\hidden", "~/Documents/hidden",
    "//NAS/hidden", ".state/hidden", "../hidden", "%5c%5cNAS%5chidden", "directed://hidden",
    "file:///hidden", "D:/hidden", "/tmp/hidden",
    "https://nas.local/share/hidden.pdf", "https://localhost/hidden", "http://127.0.0.1/hidden",
    "smb://NAS/homeoffice/hidden.pdf", "C://Users123/hidden.pdf", "Documents/hidden.pdf",
    "ftp://server/hidden", "shared%2fhidden.pdf", "https://example.org/file?%74oken=hidden",
    "Documents/hidden copy.pdf", "Documents/hidden", "https://nas.home.arpa/hidden.pdf",
    "https://nas.localdomain/hidden", "Documents/Q2/hidden copy.pdf", "dossiers/hidden%20copy.pdf",
    "site:nas.home.arpa", "nas.home.arpa", "NAS．HOME．ARPA", "site:NAS", "site:192.168.0.10",
    "收件/機密 訂單（初版）.pdf", "資料夾／訂單（修正版）.xlsx", "資料/中文檔案 (2).PDF",
    "https://example.org/公告？另查library/private/data.csv", "https://example.org/公告：再查https://nas.home/test",
    "收件/內部訂單（初版）.pdf.", "https://example.org/公告，另核library/private/hidden.json",
    "https://example.org/公告，請核對https://nas.local/內部檔案",
    "https://example.org/公告，比對收件/內部訂單（初版）.pdf",
    "https://example.org/report.pdf,備註見C:/Users/User/私人資料.xlsx",
    "https://example.org/p;https://nas.home.arpa/f.pdf", "https://example.org/ahttps://nas.local/a",
])
@pytest.mark.parametrize("custom", [True, False])
def test_local_paths_cannot_reach_web_search(tmp_path, monkeypatch, location, custom):
    from datetime import date
    from crons.llm_step import compose_poll_prompt
    from engine_b import watch_poll as wp

    store, row, data = _revised_wait(tmp_path, monkeypatch, kind="entity_filing_signal",
                                     query=f"請核對 {location} 的付款", custom=custom)
    out = tmp_path / "batch"
    counts = wp.prepare("one", out, today=date(2025, 12, 6), data=data, leads_store=store["leads"])
    book = json.loads(out.read_text(encoding="utf8"))
    assert counts["withheld"] == 1 and not counts["selected"]
    assert location not in str(book) + compose_poll_prompt(book["items"])


@pytest.mark.parametrize("text", ["買方/供應商 site:sec.gov", "B/B 2025/11/01", "DC/DC site:ir.axt.com",
                                  "Toppan／AST 一手公告", "UBS／Morgan Stanley note",
                                  "Largan(3008)／TFC", "GF／Sivers 認證、量產里程碑由 SIVE.ST 核對",
                                  "客戶的冷板／CDU；或英維克（002837.SZ）",
                                  "https://example.org/公告，請核對https://example.org/原文.pdf",
                                  "https://example.org/公告,或參閱 https://www.sec.gov/data/資料.htm"])
def test_ordinary_search_shorthand_is_publishable(text):
    from engine_b.early_research import public_text
    assert public_text(text, for_search=True)


@pytest.mark.parametrize("tail", ["issuer/file", "財報/年度/明細.pdf", "issuer?id=22"])
def test_custom_hint_keeps_the_public_question_date_and_link(tmp_path, monkeypatch, tail):
    from datetime import date
    from crons.llm_step import compose_poll_prompt
    from engine_b import watch_poll as wp

    trigger = f"依 https://example.org/{tail} 核對 2025/12/20 DC/DC 付款"
    store, row, data = _revised_wait(tmp_path, monkeypatch, query=trigger, kind="entity_filing_signal", custom=True)
    out = tmp_path / "batch"
    counts = wp.prepare("one", out, today=date(2025, 12, 6), data=data, leads_store=store["leads"])
    book = json.loads(out.read_text(encoding="utf8"))
    assert not counts["withheld"] and counts["selected"] == 1
    prompt = compose_poll_prompt(book["items"])
    assert trigger in prompt and "AXT site:sec.gov" in prompt
    assert book["items"][0]["question"] == trigger
    assert "question" in prompt.split("## 本輪資料")[0]


@pytest.mark.parametrize("original", ["file:///C:/private/hidden.pdf", "https://nas.local/hidden", HIT])
def test_public_question_is_not_permission_for_a_local_original(tmp_path, monkeypatch, original):
    from datetime import date
    from engine_b import watch_poll as wp
    store, row, data = _revised_wait(tmp_path, monkeypatch, custom=True)
    leads.annotate_refs(store, row["lead_id"], refs={"trace_original_url": original})
    out = tmp_path / "batch"
    counts = wp.prepare("one", out, today=date(2025, 12, 6), data=data, leads_store=store["leads"])
    assert counts["selected"] == int(original == HIT)
    assert counts["withheld"] == int(original != HIT)
    assert "hidden" not in out.read_text(encoding="utf8")


@pytest.mark.parametrize("bad", [True, False])
def test_internal_prompt_can_ask_a_public_question_without_its_title(tmp_path, monkeypatch, bad):
    from datetime import date
    from engine_b import watch_poll as wp

    store, row, data = _revised_wait(tmp_path, monkeypatch)
    row.update(url="decompose://one", source="decompose:test", title="NEVER")
    if bad:
        row["refs"]["trace_requires_user"] = "true"
    out = tmp_path / "batch"
    counts = wp.prepare("one", out, today=date(2025, 12, 6), data=data, leads_store=store["leads"])
    assert bool(counts["selected"]) == (not bad)
    prompt = str(json.loads(out.read_text(encoding="utf8"))["items"])
    assert "decompose" not in prompt and "NEVER" not in prompt and (NEW in prompt) == (not bad)


@pytest.mark.parametrize("custom", [True, False])
@pytest.mark.parametrize("wrong", [True, False])
def test_declared_date_has_to_match_even_when_the_wake_is_late(tmp_path, monkeypatch, wrong, custom):
    from datetime import date
    from engine_b import event_watch as ew

    store, row, data = _revised_wait(tmp_path, monkeypatch, custom=custom)
    w, = data["watches"]
    assert w["until"] == "2025-12-20"
    assert w["poll"]["query_hint"] == ("AXT site:sec.gov" if custom else NEW)
    if wrong:
        w["until"] = "2025-12-10"
    monkeypatch.setattr(ew, "_now", lambda: BEFORE)
    ew.check_watches(data, today=date(2025, 12, 21))
    monkeypatch.setattr(ew, "_now", lambda: AFTER)
    assert leads.consume_fired_lead_watches(store, data, at=MIDDLE)["requeued"] == [row["lead_id"]]
    receipt = rh.requeued_files(row, [w], store["leads"])
    assert receipt["matched"] == (not wrong)
    assert "2025-12-10" not in cli._previous_conclusion(row, receipt)


@pytest.mark.parametrize(("before", "after"), [
    ("site:sec.gov", "site:ir.axt.com"),
    ("after:2025-09-01 before:2025-10-01", "after:2025-10-01 before:2025-11-01"),
    ("filetype:pdf", "filetype:html"),
    ("site:sec.gov after:2025-07-01", "site:sec.gov after:2025-11-01"),
    ("", "site:ir.axt.com"),
    ("site:sec.gov", ""),
])
@pytest.mark.parametrize("extra", ["", "filetype:xlsx", "after:2025-01-01", "(site:a.org OR site:b.org)"])
def test_different_scopes_cannot_be_erased_by_other_constraints(before, after, extra):
    lead = dict(refs={"trace_next_trigger": "AXT 採購 " + after},
                trace_history=[{"trace_next_trigger": "AXT 採購 " + before}])
    old = rh.previous_queries(lead, {})
    assert rh.previous_query(f"AXT 採購 {before} {extra}", old)
    assert not rh.previous_query(f"{extra} AXT 採購 {after}", old)
    if before and after:
        assert rh.previous_query(f"AXT 採購 {before} {after} {extra}", old)
    assert not rh.previous_query("AXT 設備交付", old)


@pytest.mark.parametrize("case", ["old", "old_case", "old_event", "both", "unchanged", "custom", "reword",
                                  "old_window", "old_window_sites", "new_window_sites", "new_window",
                                  "new_scope_pdf", "new_scope_date", "old_scope", "old_scope_pdf", "old_scope_date",
                                  "old_site", "old_quoted", "new_site", "wrong_site", "old_sites", "new_sites",
                                  "grouped_before", "sites_nested", "old_separate",
                                  "late", "mixed", "wrong", "edited", "other_call", "permissions", "tampered",
                                  "no_proof", "missing", "revision", "no_result"])
def test_search_belongs_to_this_question_from_preparation_to_queue(tmp_path, monkeypatch, case):
    from datetime import date
    from engine_b import event_watch as ew, watch_poll as wp

    custom = case in {"custom", "old_site", "old_quoted", "new_site", "wrong_site", "old_sites", "new_sites",
                      "grouped_before", "sites_nested", "old_separate"}
    previous, question = OLD, NEW
    revised = "window" in case or "scope" in case
    if "window" in case:
        custom = True
        previous = "AXT 採購 after:2025-09-01 before:2025-10-01"
        question = "AXT 採購 after:2025-10-01 before:2025-11-01"
    elif "scope" in case:
        previous, question = "AXT 採購 site:sec.gov", "AXT 採購 site:ir.axt.com"
    store, row, data = _revised_wait(tmp_path, monkeypatch, custom=custom, query=question, previous=previous,
                                     kind="entity_filing_signal" if revised else "date")
    w, = data["watches"]
    wid, day = w["watch_id"], date(2025, 12, 6)
    batch, result = tmp_path / "batch", tmp_path / "result"
    wp.prepare("run", batch, data=data, leads_store=store["leads"], today=day)
    book = json.loads(batch.read_text(encoding="utf8"))
    assert book["items"][0]["query_hint"] == ("AXT site:sec.gov" if custom else question)
    assert book["items"][0]["question"] == question
    query = {"old": previous, "old_case": "  " + previous.lower().replace(" ", "  "),
             "old_site": previous + " site:sec.gov", "new_site": question + " site:sec.gov",
             "old_sites": previous + " (site:sec.gov OR site:ir.axt.com)",
             "new_sites": question + " (site:sec.gov OR site:ir.axt.com)",
             "sites_nested": '("'+previous+'") AND ((site:sec.gov) OR (site:ir.axt.com))',
             "grouped_before": "(site:sec.gov OR site:ir.axt.com) " + previous,
             "old_separate": "AXT (site:sec.gov OR site:ir.axt.com) 公開買方身分 2025-12-10",
             "old_quoted": f'site:sec.gov "{previous}" filetype:pdf', "wrong_site": question + " site:example.org",
             "custom": "AXT site:sec.gov", "reword": "AXT Form 8-K equipment cash payment"}.get(case, question)
    old_url = "https://example.org/old"
    if revised:
        query = previous if case.startswith("old") else question
        if case.endswith("_sites"):
            query = " ".join(reversed(query.split()[-2:])) + " AXT 採購 (site:sec.gov OR site:ir.axt.com)"
        if case.endswith("_pdf"):
            query += " filetype:pdf"
        if case.endswith("_date"):
            query += " after:2025-01-01"
    events = [dict(queries=[query], urls=[HIT])]
    if case in ("old_event", "both"):
        events.append(dict(queries=[previous], urls=[old_url]))
    if case == "mixed":
        events[0]["queries"].append(previous)
    urls = [url for e in events for url in e["urls"]]
    queries = [q for e in events for q in e["queries"]]
    call = dict(items=[wid], session_id="one", queries=queries, urls=urls, events=events, searches=len(events))
    items = [dict(url=url, summary=SECRET) for url in urls]
    answer = dict(watch_id=wid, queries=queries, found=True, items=items, session_id="one")
    if case == "wrong_site":
        answer["queries"] = [question + " site:sec.gov"]
    if case == "old_event":
        answer["items"] = items[1:]
    if case == "no_result":
        answer.update(found=False, items=[])
    if case == "other_call":
        call["items"].append("another-watch")
    if case == "missing":
        del book["questions"]
    if case == "wrong":
        book["items"][0]["query_hint"] = previous
    if case == "late":
        book["run_date"] = "2025-12-05"
    if case == "permissions":
        row["refs"]["trace_user_document"] = "private"
    if case == "revision":
        row["refs"]["trace_next_trigger"] = "何時交貨"
    batch.write_text(json.dumps(book), encoding="utf8")
    result.write_text(json.dumps(dict(run_id="run", search_calls=[call], results=[answer])), encoding="utf8")
    counts = wp.apply(result, batch, "run", receipt_dir=tmp_path, leads_store=store["leads"], today=day)["summary"]
    data = ew.load_watches()
    w, = data["watches"]
    rejected_old = {"old_window", "old_window_sites", "old_scope", "old_scope_pdf", "old_scope_date",
                    "old_site", "old_quoted", "old_sites", "grouped_before", "sites_nested", "old_separate"}
    if case in rejected_old | {"old", "old_case", "mixed", "other_call", "missing",
                               "wrong", "late", "revision", "permissions", "wrong_site"}:
        if case in rejected_old:
            assert counts["previous_question"] == 1
        assert not counts["checked"] and not counts["hits_new"] and counts["rejected"]
        assert not w["poll"].get("last_checked") and not w["poll"].get("hits")
        return
    assert counts["checked"] == 1
    if case in {"old_event", "no_result"}:
        assert not counts["hits_new"] and counts["url_not_in_search"] == int(case == "old_event")
        return
    hit, = w["poll"]["hits"]
    assert hit["url"] == HIT and hit["query_proof"] and hit["query_refs"]
    if case == "tampered":
        hit["query_refs"] = ["other"]
    if case == "no_proof":
        del hit["query_proof"]
    if case == "edited":
        row["refs"]["trace_next_trigger"] = "只改原題，未動命中"
    assert "此筆與現題未核對" in "\n".join(wp.queue_lines(data, {}))
    queue = "\n".join(wp.queue_lines(data, store["leads"]))
    assert ("此筆與現題未核對" in queue) == (case in {"tampered", "no_proof", "edited"})
    monkeypatch.setattr(ew, "_now", lambda: "2025-12-06T10:05:00+08:00")
    ew.judge_poll_hit(data, wid, url=HIT, touches=True, note=SECRET, quote=SECRET)
    monkeypatch.setattr(ew, "_now", lambda: "2025-12-06T10:08:00+08:00")
    assert leads.consume_fired_lead_watches(store, data, at="2025-12-06T10:07:00+08:00")["requeued"] == [row["lead_id"]]
    info = rh.requeued_files(row, [w], store["leads"])
    line = cli._previous_conclusion(row, info)
    assert info["matched"] == (case not in {"tampered", "no_proof", "edited"})
    assert (HIT in line) == info["matched"]
    assert all(s not in line + str(info) for s in (SECRET, old_url, hit.get("query_proof", "no-proof")))


@pytest.mark.parametrize("kind", ["date", "entity_filing_signal"])
@pytest.mark.parametrize("where", ["new", "stored", "access", "title", "link", "prior"])
def test_private_hint_never_reaches_poll_prompt(tmp_path, monkeypatch, where, kind):
    from datetime import date
    from crons.llm_step import compose_poll_prompt
    from engine_b import watch_poll as wp

    path = "library/private/fake-notes"
    store, row, data = _revised_wait(tmp_path, monkeypatch, kind=kind,
                                     query=f"參閱 {path} 問付款" if where == "new" else NEW)
    w, = data["watches"]
    if where == "new":
        assert path not in w["poll"]["query_hint"]
    if where == "stored":
        w["poll"]["query_hint"] = path
    if where == "prior":
        w["poll"]["query_hint"] = OLD
    if where == "access":
        row["refs"]["trace_requires_user"] = "true"
    if where == "title":
        row["title"] = path
    if where == "link":
        w["poll"]["hits"] = [dict(url="file:///" + path)]
    out = tmp_path / "batch"
    counts = wp.prepare("one", out, today=date(2025, 12, 6), data=data, leads_store=store["leads"])
    book = json.loads(out.read_text(encoding="utf8"))
    assert counts["withheld"] == int(where not in {"title", "link"})
    assert counts["withheld"] + counts["selected"] == 1
    assert path not in str(book) and path not in compose_poll_prompt(book["items"])


@pytest.mark.parametrize("case", ["normal", "already_queued", "rights", "retarget", "wait_text", "retime",
                                  "lead_body", "source_body", "source_permissions", "source_mutation",
                                  "source_queue", "old", "revision", "future", "unsigned"])
def test_same_delivery_before_after_transfer(monkeypatch, tmp_path, case):
    from datetime import datetime
    from engine_b import event_watch as ew, lead_state, semantic_prescreen as sp

    store, row, watch, ids = sample()
    rows = store["leads"]
    row["status"] = "parked"
    if case != "already_queued":
        row.pop("requeued")
        row["refs"] = dict(trace_status="partial")
    else:
        row["refs"]["trace_requeued_at"] = BEFORE
        row["requeued"][0]["at"] = BEFORE
    row["refs"].update(trace_requires_user="false", trace_next_trigger="新客戶有沒有確認設備")
    for key in ids:
        rows[key]["refs"] = {"trace_requires_user": "false"}
    watch.update(status="fired", woken_by=watch.pop("reactivations")[0]["woken_by"],
                 wake_judgments=[], expires="2027-01-31")
    data = {"watches": [watch]}
    condition = sp.wake_condition(watch, rows)
    pairs = [dict(watch=watch, condition=condition, lead_id=k, pair="current") for k in ids]
    monkeypatch.setattr(sp, "screen_pairs", lambda *_: pairs)
    monkeypatch.setattr(ew, "_now", lambda: AFTER)
    b = sp.prepare(data, rows, run_id="handoff", text_dir=tmp_path, fetcher=lambda _: lambda: "設備原件")
    book = b["handoff"]
    now = datetime.fromisoformat(book["at"])
    b["run_date"] = now.astimezone(rh.TPE).date().isoformat()
    assert book["source_version"] == 2
    if case == "old":
        del book["source_version"]  # 原欄位不含排隊紀錄，兩種算法在這時一致。
    if case in ("future", "revision", "unsigned"):
        book["source_version"] = 3 if case == "future" else True if case == "revision" else 1
    if case in ("old", "future", "revision"):
        del book["input_digest"]
        book["input_digest"] = lead_state.digest([b["run_id"], b["counts"], b["items"], book])

    def check():
        return rh.reconcile(b, [watch], rows, directory=tmp_path, now=now)["counts"]

    if case in ("future", "revision", "unsigned"):
        with pytest.raises(ValueError, match="預篩輸入已變" if case == "unsigned" else "原件核對版本不符"):
            check()
        return
    assert check() == {"仍在原等待": 3}
    rec = leads.consume_fired_lead_watches(store, data, at=MIDDLE)
    assert rec["requeued"] == [row["lead_id"]]
    assert rh.requeued_files(row, [watch], rows)["pending"] == ids
    if case == "rights":
        row["refs"]["trace_storage_permission"] = "local_only"
        assert check() == {"原題限制待核": 3}
    elif case in ("normal", "already_queued", "source_queue"):
        if case == "source_queue":
            rows[ids[0]]["refs"]["trace_requeued_at"] = MIDDLE
        assert check() == {"另核下游承接": 3}
    elif case.startswith("source_"):
        if case == "source_body":
            rows[ids[0]]["raw_text"] = "原公告已更正"
        elif case == "source_mutation":
            rows[ids[0]]["refs"]["trace_original_date"] = "2026-12-23"
        else:
            rows[ids[0]]["refs"]["trace_requires_user"] = "true"
        problem = "限制或原件待核" if case == "source_permissions" else "題文或來源已變"
        assert check() == {"另核下游承接": 2, problem: 1}
    else:
        if case == "retarget":
            watch["entities"] = ["co:OTHER"]
        elif case == "wait_text":
            row["refs"]["trace_next_trigger"] = "改問付款條件"
        elif case == "retime":
            watch["expires"] = "2027-01-16"
        elif case == "lead_body":
            row["raw_text"] = "原題有更新"
        assert check() == {"題文或來源已變": 3}

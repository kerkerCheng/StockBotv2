"""用合成收件穿過初篩、追源、等待和當日短版。"""
import hashlib
from datetime import date, datetime, timezone
from types import SimpleNamespace

import pytest

from crons.llm_step import _prompt_lead
from crons.research_delivery import early_lines
from engine_b import discovery as disc, event_watch, leads
from engine_b.intake_review import need_review, prepare
from engine_b.lead_images import attach_images
from scripts.phase10_recall import replay
from scripts.phase10_review import early_view


def test_ocr_is_bounded_and_never_accepts_unreadable_or_foreign_paths(tmp_path):
    lid = "lead_" + "f" * 32
    rel = f"library/private/lead_media/{lid}/1.jpg"
    path = tmp_path / rel
    path.parent.mkdir(parents=True)
    content = b"\xff\xd8\xffimage"
    path.write_bytes(content)
    digest = hashlib.sha256(content).hexdigest()
    media = dict(type="photo", cache=dict(local_path=rel, sha256=digest))
    row = dict(lead_id=lid, media=[media], title="圖")
    attach_images([row], root=tmp_path, reader=lambda batch, timeout: ["hello"])
    assert row["image_review"][0]["text"] == "hello"
    assert not need_review(row, row, {}, {})
    attach_images([row], root=tmp_path, reader=lambda *_: ["x"*2000])
    assert need_review(row, row, {}, {})
    attach_images([row], root=tmp_path, seconds=0)
    assert row["image_review"][0]["status"] == "超過時限"
    attach_images([row], root=tmp_path, reader=lambda *_: [])
    assert row["image_review"][0]["status"] == "辨識失敗"
    path.write_bytes(content + b"x")
    row["media"] += [dict(type="photo", cache=dict(local_path=rel.replace(lid, ".."))), None]
    attach_images([row], root=tmp_path, reader=lambda *_: pytest.fail())
    assert all(not item.get("text") for item in row["image_review"])
    assert need_review(row, row, {}, {})


def test_context_and_exact_coverage_do_not_change_live_sources():
    entry = dict(lead_id="a", status="pending", source="x:test", title="A", raw_text="production volume ordered "*3,
                 refs=dict(radar_company_ids=["co:test"], relates_to=["w"]))
    cover = dict(entry, lead_id="b", status="applied", url="https://example.org/post/b")
    store = dict(leads=dict(a=entry, b=cover))
    rows, counts = prepare([entry], store, {"watches": [dict(watch_id="w", condition="signed orders", note="私人")]})
    assert "review_watches" not in entry and counts["covered"] == counts["linked"] == 1
    sent = rows[0]
    prompt = _prompt_lead(sent)
    assert "私人" not in str(prompt) and prompt["review_watches"][0]["condition"] == "signed orders"
    assert need_review(entry, sent, {}, store)
    del entry["refs"]["relates_to"]
    duplicate = dict(filter_kind="duplicate")
    assert not need_review(entry, sent, duplicate, store)
    # 只有同文且沒有公開來源，不能沿用送審時的承接。
    url = cover.pop("url")
    assert need_review(entry, sent, duplicate, store)
    cover["url"] = url
    cover["raw_text"] += "more"
    assert need_review(entry, sent, duplicate, store)
    assert need_review(dict(entry, raw_text="https://t.co/url"), sent, {}, store)


def test_poll_requires_matching_subject_and_preserves_manual_hint():
    w = dict(status="active", watch_id="w", wake_brief="co:test", note="機密", poll={"eligible": False})
    with pytest.raises(ValueError):
        disc.enable_missing([w], company_id="co:wrong", watch_id="w", ticker="T")
    assert disc.enable_missing([w], company_id="co:test", watch_id="w", ticker="T")
    assert "機密" not in w["poll"]["query_hint"] and "last_checked" not in w["poll"]
    assert not disc.enable_missing([w], company_id="co:test", watch_id="w", ticker="T", query="換")


def test_public_retry_once_and_new_question_reaches_daily_without_candidate(monkeypatch, tmp_path):
    monkeypatch.setattr(event_watch, "WATCHES_PATH", tmp_path / "watches.json")
    monkeypatch.setattr(event_watch, "_today", lambda *a, **kw: date(2026, 12, 1))
    row = dict(status="triaged_go", lead_id="a", refs={}, triage=dict(classification={"content_type": "structural_fact"}))
    store = {"leads": {"a": row}}
    ref = dict(trace_gap="parse_failed", trace_status="partial", parked_reason="PDF 空頁",
               trace_next_trigger="2027-01-30 下一份申報", trace_trigger_kind="date",
               trace_trigger_entities=[], trace_requires_user="false")
    with pytest.raises(ValueError):
        leads.advance(store, "a", "parked", ref=dict(ref, trace_requires_user=True))
    with pytest.raises(ValueError):
        leads.advance(store, "a", "parked", ref=dict(ref, early_source="URL"))
    assert row["status"] == "triaged_go"
    leads.advance(store, "a", "parked", ref={**ref, "early_question": "零件放量？", "early_disproof": "訂單取消",
                  "early_source": "公告 p.1", "research_change": "開始接單"})
    data = event_watch.load_watches()
    assert len(data["watches"]) == 1 and data["watches"][0]["until"] == "2027-01-30"
    row["transitions"][-1]["at"] = "2026-12-01T17:00:00+00:00"
    from copy import deepcopy
    for change in [{"trace_gap": "restricted"}, {"trace_gap": "resolved"}, {"trace_requires_user": "true "},
                   {"trace_requires_user": "unknown"}]:
        corrected = deepcopy(store)
        leads.annotate_refs(corrected, "a", refs=change)
        result = disc.retry_public(corrected, data, today=date(2026, 12, 3))
        assert not result["requeued"] and sum(result["skipped"].values()) == 1
    with pytest.raises(ValueError):
        leads.annotate_refs(store, "a", refs={"trace_gap": "fetch_failed"})
    period = SimpleNamespace(since=datetime(2026, 12, 1, tzinfo=timezone.utc),
                             until=datetime(2026, 12, 3, tzinfo=timezone.utc))
    assert "零件放量" in early_lines(store, period)[0]
    assert "訂單取消" in early_view(store["leads"], data["watches"])
    assert not early_view(store["leads"], data["watches"], company_id="co:other")
    assert disc.retry_public(store, data, today=date(2026, 12, 2))["requeued"] == []
    assert disc.retry_public(store, data, today=date(2026, 12, 3))["requeued"] == ["a"]
    assert not early_lines(store, period)
    leads.advance(store, "a", "parked", ref=dict(ref, trace_next_trigger="2026-12-27 改查原站"))
    updated, = event_watch.load_watches()["watches"]
    assert updated["watch_id"] == data["watches"][0]["watch_id"]
    assert updated["until"] == "2026-12-27" and updated["poll"]["query_hint"] == "2026-12-27 改查原站"
    assert updated["retargets"][-1]["from_until"] == "2027-01-30"
    assert updated["retargets"][-1]["from_query_hint"] == "2027-01-30 下一份申報"
    assert event_watch.check_watches({"watches": [updated]}, leads={}, today=date(2026, 12, 27))
    assert not early_lines(store, period) and "early_question" not in row["refs"]
    assert disc.retry_public(store, data, today=date(2027, 1, 3))["skipped"] == {"已重試": 1}


@pytest.mark.parametrize("gap", ["restricted", "not_disclosed", "future_event", None])
def test_old_or_non_public_results_are_not_retried(gap):
    row = dict(status="parked", refs={"trace_gap": "fetch_failed"}, transitions=[dict(to="parked", trace_gap=gap)])
    assert not disc.retry_public({"leads": {"a": row}}, {"watches": []}, today=date.today())["input"]


def test_replay_keeps_missing_dates_and_rejects_mismatched_images():
    rows = {"a": dict(status="triaged_no_go", media=[{"cache": {"sha256": "a"}}]),
            "b": dict(status="applied", transitions=[{"to": "parked"}])}
    with pytest.raises(ValueError):
        list(replay(rows, {"a": [{"text": "sample", "sha256": "b"}]}))
    items = list(replay(rows, {"a": [{"text": "actuator", "sha256": "a"}]}))
    assert items[0]["published_at"] is None and items[0]["first_seen_tpe"] is None
    assert "機器人字樣" in items[0]["tags"] and items[1]["original_group"] == "已另處理"
    assert items[1]["first_recorded_reason"] is None
    rows["b"]["triage_history"] = [dict(status="triaged_no_go", triage=dict(
        decided_at="2026-07-31T05:10:00+00:00", reason="未附原件"))]
    rows["b"]["transitions"] = []
    assert next(replay({"b": rows["b"]}, {}))["first_recorded_reason"] == "未附原件"

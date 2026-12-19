from datetime import date, datetime
import json
from pathlib import Path

import pytest

from scripts.phase10_funnel import _attachments, _batch_diff, funnel, receipts, source_link

from scripts.phase10_review import check_watch, group_leads, previous_a, unassigned_view, TPE


def test_wait_can_be_missing_ambiguous_late_or_wrong_owner():
    today = date(2026, 12, 19)
    w = dict(watch_id="w", status="active", until="2027-01-02", expires="2027-03-01")
    r = dict(company_id="co:one", watch=w)
    one = dict(w, wake_brief="co:one", poll={"eligible": False})
    assert check_watch(r, {}, today)[1] is None
    assert check_watch(r, {"w": [one, one]}, today)[1] is None
    assert check_watch(r, {"w": [dict(one, wake_brief="co:two")]}, today)[1] is None
    assert check_watch(r, {"w": [dict(one, status="expired")]}, today)[1] is None
    assert check_watch(r, {"w": [one]}, today)[0] == "已登記"
    assert "到期" in check_watch(r, {"w": [one]}, date(2027, 1, 2))[0]


def test_counts_once_per_lead_and_never_guesses_identity():
    now = datetime(2026, 12, 19, 9, tzinfo=TPE)
    item = dict(first_seen="2026-12-12T16:00:00Z", entities={"company_ids": ["co:a", "co:b"]})
    store = {"one": item, "bad": {}, "naive": dict(item, first_seen="2026-12-18"),
             "noid": dict(item, entities={"tickers": ["A"]}),
             "future": dict(item, first_seen="2026-12-19T05:00:00Z"),
             "other": dict(item, entities={"company_ids": ["co:c"]})}
    counts, linked = group_leads(store, {"co:a", "co:b"}, now)
    assert sum(counts.values()) == len(store)
    assert counts["同公司，待辨內容"] == 1 and counts["時間未明"] == 2
    assert counts["未附公司"] == counts["未連至缺 X 公司"] == counts["區間外"] == 1
    assert linked["co:a"] == linked["co:b"] and len(linked["co:a"]) == 1


def test_a_history_stops_at_board_revision(tmp_path):
    path = tmp_path / "sample.jsonl"
    early = dict(company_id="co:a", brief_id="early", candidate_state={"state": "pass"})
    later = dict(company_id="co:a", brief_id="next", candidate_state={"state": "open", "track": "a_track"})
    current = dict(company_id="co:a", brief_id="present", candidate_state={"state": "pass"})
    path.write_text("\n".join(json.dumps(r) for r in [early, later, current]), encoding="utf-8")
    assert previous_a(path, early) == "未見明文 A 軌"
    assert previous_a(path, current) == "曾寫可開 A · next"
    assert "待核" in previous_a(path, dict(current, company_id="co:b"))
    assert "對不上" in previous_a(path, dict(current, brief_id="pending"))


def test_unassigned_uses_direct_lead_and_discloses_filters():
    now = datetime(2026, 12, 19, 9, tzinfo=TPE)
    raw = dict(first_seen=now.isoformat(), status="parked", title="<A>",
               refs=dict(trace_status="isolated_tier_3", trace_next_trigger="查原件"))
    items = []
    group_leads({"l1": raw, "l2": dict(raw, status="applied")}, set(), now, unassigned=items)
    watch = dict(watch_id="w", kind="date", status="active", wake_lead="l2", until="2027-01-23",
                 expires="2027-02-23", poll=dict(eligible=False))
    html = unassigned_view(items, [watch], now.date())
    assert "未直接連結 1" in html and "applied 1" in html and "&lt;A&gt;" in html
    assert "未啟用網搜 1" in unassigned_view(items, [dict(watch, wake_lead="l1")], now.date())
    filing = dict(watch, wake_lead="l1", kind="entity_filing_signal", until=None, entities=["co:a"])
    assert "新文件或到期 · 未啟用網搜 1" in unassigned_view(items, [filing], now.date())
    assert "待核" in unassigned_view(items, [dict(filing, entities=[])], now.date())
    assert "已到期或期限有誤 1" in unassigned_view(
        items, [dict(watch, wake_lead="l1", until="2026-12-18")], now.date())


def test_radar_ids_are_structured_names_are_not():
    now = datetime(2026, 12, 19, 12, tzinfo=TPE)
    item = dict(first_seen=now.isoformat(), refs={"radar_company_ids": ["co:a", "co:b"]})
    store = {"radar": item, "both": dict(item, company_id="co:a"),
             "raw": dict(item, refs={"radar_entities": ["ABC"]})}
    recent = []
    counts, linked = group_leads(store, {"co:a", "co:b"}, now, recent=recent)
    assert counts["未附公司"] == 1 and len(recent) == 3
    assert len(linked["co:a"]) == len(linked["co:b"]) == 2

    class Unknown:
        def has_company(self, cid):
            return False

    with pytest.raises(ValueError, match="名冊"):
        group_leads(store, set(), now, registry=Unknown())


def test_closed_and_waiting_use_trace_policy_and_count_unique_leads():
    stamp = datetime(2026, 12, 19, 12, tzinfo=TPE)
    rows = [(stamp, key, dict(status="parked", refs={"trace_status": key}))
            for key in ("not_pursued", "original_obtained", "isolated_tier_3", "partial", "unknown")]
    wait = dict(wake_lead="isolated_tier_3", status="active", poll={"eligible": False},
                kind="date", until="2027-05-01")
    html = funnel(rows, [wait, dict(wait, watch_id="w2")], Path(__file__).resolve().parents[1])
    assert "已結束 2，未結 2，分類待查 1" in html
    assert "只有日期 1" in html and "未見直接等待" in html


def test_same_size_wrong_id_or_duplicate_is_not_a_match():
    batch = dict(exit=0, payload=[dict(lead_id="aa"), dict(lead_id="bb")])
    _, missing, extra, dup = _batch_diff(batch, {"items": [dict(lead_id="aa"), dict(lead_id="aa")]})
    assert missing == {"bb": 1} and extra == {"aa": 1} and dup == {"aa"}


def test_http_review_does_not_mistake_watch_number_for_response():
    stamp = datetime(2026, 12, 19, 12, tzinfo=TPE)
    rows = [(stamp, reason, dict(status="parked", refs={"trace_status": "isolated_tier_3",
                                                       "parked_reason": reason}))
            for reason in ("ew_1403", "原件 403", "403、403")]
    html = funnel(rows, [], Path(__file__).resolve().parents[1])
    assert "隔離理由提及 403 · 回查原件 · 2" in html


def test_reject_mixed_runs_wrong_watch_and_absent_receipts(tmp_path):
    today = date(2026, 12, 19)
    def save(kind, **fields):
        (tmp_path / f"{kind}_{today}.json").write_text(json.dumps(dict(
            date=str(today), run_date=str(today), run_id="one") | fields), encoding="utf-8")
    save("daily_run")
    save("triage_batch", payload=[dict(lead_id="one")], exit=0)
    save("triage", items=[dict(lead_id="one")], run_id="two")
    save("watch_poll_batch", counts={"budget": 20, "due": 1}, items=[dict(watch_id="a")])
    save("watch_poll", checked=["b"])
    result = receipts(tmp_path, today, {})
    assert result.count("批次不符") == 14
    save("triage", items=[dict(lead_id="other")])
    save("watch_poll", checked=["a"])
    result = receipts(tmp_path, today, {"one": {"status": "parked"}})
    assert "缺回 1 · 批外 1" in result and "現況 parked" in result and "已查 1" in result


def test_only_safe_local_images_and_public_source_links(tmp_path):
    folder = tmp_path / "library/private/lead_media/l1"
    folder.mkdir(parents=True)
    (folder / "a.png").touch()
    def image_link(path, lid="l1"):
        return _attachments({"media": [{"cache": {"local_path": path}}]}, lid, tmp_path)
    valid = "library/private/lead_media/l1/a.png"
    assert "本機圖" in image_link(valid)
    assert not image_link(valid, "l2") and not image_link("library/private/lead_media/../a.png", "..")
    assert not image_link(valid + ".html") and not image_link("//host/share/unsafe.png")
    assert "href" not in source_link(dict(url="javascript:bad"))
    assert "href" not in source_link(dict(url="https://[bad"))
    assert "&quot;" in source_link(dict(url='https://example.org/"x'))

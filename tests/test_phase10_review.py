from datetime import date, datetime
import json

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

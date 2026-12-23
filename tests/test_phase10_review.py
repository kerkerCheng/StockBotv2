from copy import deepcopy
from datetime import date, datetime
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts.phase10_funnel import _attachments, _batch_diff, funnel, receipts, source_link

from scripts.phase10_review import check_watch, group_leads, previous_a, radar_questions, unassigned_view, TPE


@pytest.fixture
def radar_pair():
    now = datetime(2026, 12, 23, 11, tzinfo=TPE)
    registry = SimpleNamespace(has_company=lambda cid: cid in {"co:c", "co:d"},
                               company=lambda cid: SimpleNamespace(display_name="CoreWeave <測試>"))
    old = dict(lead_id="old", status="parked", refs=dict(
        trace_trigger_kind="primary_source_signal", trace_trigger_entities=["co:c"],
        trace_next_trigger="CoreWeave 下一季 10-Q backlog 揭露", trace_status="partial",
        trace_requires_user=False))
    watch = dict(watch_id="ew_0037", kind="entity_filing_signal", status="active",
                 created_at="2026-10-08T01:33:48+00:00", expires="2026-12-25",
                 entities=["co:c"], wake_lead="old")
    new = dict(lead_id="news", source="web_radar:new", status="triaged_no_go",
               url="https://investors.coreweave.com/results", triage=dict(decision="no_go"),
               first_seen="2026-11-12T21:39:00+00:00", published_at="2026-11-10",
               refs=dict(radar_fact="季末 backlog <原文>", radar_company_ids=["co:c"]))
    return {"old": old, "news": new}, [watch], registry, now


def test_radar_follows_existing_questions_without_changing_new_topic_triage(radar_pair):
    rows, watches, registry, now = radar_pair
    for lid, expires in (("later", "2026-12-31"), ("today", "2026-12-23"), ("week", "2026-12-30")):
        rows[lid] = dict(rows["old"], lead_id=lid)
        watches.append(dict(watches[0], watch_id=lid, wake_lead=lid, expires=expires))
    rows["news"]["company_id"] = "co:c"  # 同一公司有兩種定位仍只計一次
    before = deepcopy((rows, watches))
    html = radar_questions(rows, watches, registry, now)
    assert (rows, watches) == before
    assert "1 則收件，對到 4 條等待，共 4 組" in html and "今天至 2026-12-30 到期 · 3 條" in html
    assert html.index("到期 2026-12-23") < html.index("ew_0037") < html.index("到期 2026-12-30")
    assert html.index("到期 2026-12-30") < html.index("較晚到期 · 1 條") < html.index("到期 2026-12-31")
    assert "2026/11/13 收到 · 初篩未過" in html and html.count(rows["news"]["url"]) == 4
    assert "&lt;測試&gt;" in html and "&lt;原文&gt;" in html and "CoreWeave 下一季" in html


@pytest.mark.parametrize("change", [
    lambda o, n, w: o["refs"].update(trace_requires_user=True),
    lambda o, n, w: o["refs"].update(trace_gap="resolved"),
    lambda o, n, w: o.update(transitions=[dict(research_public=False)]),
    lambda o, n, w: o["refs"].pop("trace_trigger_entities"),
    lambda o, n, w: n["refs"].update(radar_company_ids=["co:d"]),
    lambda o, n, w: n["refs"].update(radar_company_ids=["co:c", "co:unknown"]),
    lambda o, n, w: n["refs"].update(trace_gap="restricted"),
    lambda o, n, w: n.update(transitions=[dict(research_public=False)]),
    lambda o, n, w: n.update(first_seen="2026-09-01T00:00:00+00:00"),
    lambda o, n, w: n.update(published_at="2026-10-07"),
    lambda o, n, w: n.update(content_updated_at="2026-12-26T00:00:00+00:00"),
    lambda o, n, w: n.update(published_at=None),
    lambda o, n, w: w[0].update(consumed_leads=["news"]),
    lambda o, n, w: w[0].update(created_at="2026-10-08"),
    lambda o, n, w: w[0].update(expires="2026-12-22"),
    lambda o, n, w: w[0].update(until="2026-12-24"),
    lambda o, n, w: w[0].update(entities=["co:c", "co:d"]),
    lambda o, n, w: w.append(dict(w[0])),
    lambda o, n, w: w.append(dict(w[0], status="fired", watch_id="other")),
])
def test_radar_does_not_show_a_pair_when_unverified(radar_pair, change):
    rows, watches, registry, now = radar_pair
    assert "ew_0037" in radar_questions(*radar_pair)
    change(rows["old"], rows["news"], watches)
    html = radar_questions(rows, watches, registry, now)
    assert "0 則收件，對到 0 條等待" in html and "核對範圍" in html
    assert "CoreWeave" not in html and "原文" not in html and "investors.coreweave.com" not in html


def test_wait_can_be_missing_ambiguous_late_or_wrong_owner():
    today = date(2026, 12, 19)
    w = dict(watch_id="w", status="active", until="2027-01-02", expires="2027-03-01")
    r = dict(company_id="co:one", watch=w)
    one = dict(w, kind="date", wake_brief="co:one", poll={"eligible": False})
    assert check_watch(r, {}, today)[1] is None
    assert check_watch(r, {"w": [one, one]}, today)[1] is None
    assert check_watch(r, {"w": [dict(one, wake_brief="co:two")]}, today)[1] is None
    assert check_watch(r, {"w": [dict(one, status="expired")]}, today)[1] is None
    assert check_watch(r, {"w": [one]}, today)[0] == "已登記"
    assert "到期" in check_watch(r, {"w": [one]}, date(2027, 1, 2))[0]


@pytest.mark.parametrize("kind", ["entity_filing_signal", "related_entity_signal"])
def test_main_wait_can_wake_on_an_event_without_a_calendar_date(kind):
    today = date(2026, 12, 22)
    card = dict(watch_id="w", status="active", until=None, expires="2027-06-30")
    row = dict(company_id="co:one", watch=card)
    record = dict(card, kind=kind, wake_brief="co:one", entities=["co:buyer"])
    for day in (today, date(2027, 6, 30)):
        assert check_watch(row, {"w": [record]}, day) == ("已登記", record)
    assert "到期" in check_watch(row, {"w": [record]}, date(2027, 7, 1))[0]
    for bad in ([], [" "], [None], "co:buyer", None):
        assert "待核" in check_watch(row, {"w": [dict(record, entities=bad)]}, today)[0]
    for bad in (None, "unknown", "date", "semantic_condition"):
        assert check_watch(row, {"w": [dict(record, kind=bad)]}, today)[0] != "已登記"


@pytest.mark.parametrize("kind,until,expires", [
    ("date", "2027-02-01", "2027-01-31"), ("date", None, "2027-01-31"),
    ("entity_filing_signal", None, "2027-02-29"), ("entity_filing_signal", None, None),
    ("date", "20270131", "2027-02-05"), ("related_entity_signal", None, "20270301"),
])
def test_main_wait_rejects_incomplete_or_inconsistent_dates(kind, until, expires):
    card = dict(watch_id="w", status="active", until=until, expires=expires)
    rec = dict(card, wake_brief="co:one", kind=kind, entities=["co:buyer"])
    row = dict(company_id="co:one", watch=card)
    assert check_watch(row, {"w": [rec]}, date(2026, 12, 22))[0] != "已登記"


def test_report_shows_trigger_and_poll_separately_without_counting_main_wait_twice(tmp_path):
    from scripts.phase10_review import report

    now = datetime(2026, 12, 22, 9, tzinfo=TPE)
    card = dict(watch_id="w", status="active", until=None, expires="2027-06-30")
    filing = dict(card, wake_brief="co:one", kind="entity_filing_signal", entities=["co:one"],
                  poll=dict(eligible=True, last_checked="2026-12-22"))
    other = dict(filing, watch_id="other", wake_brief="", wake_lead="unrelated")
    row = dict(ticker="AAA", company_id="co:one", watch=card, reason="還缺買方確認",
               brief_id="v", start_gate=dict(items=[]))
    board = dict(today=now.date().isoformat(), generated_at=now.isoformat(), names={"AAA": "甲"},
                 groups={"missing": [row], "open": [], "pass": []}, side_groups=dict(gate_blocked=[]))
    inputs = {
        "config/company_identity.json": dict(version=1, companies=[dict(company_id="co:one", research_ticker="AAA")]),
        "config/lead_trace_status.json": dict(statuses={}),
        "library/private/app/state/candidates.json": board,
        "library/leads/event_watches.json": dict(watches=[filing, other]),
        "library/leads/pending_leads.json": dict(leads={}),
    }
    for rel, value in inputs.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value), encoding="utf-8")
    html = report(tmp_path, now)
    assert "主等待 ｜ 已登記 1" in html and "主等待定期網搜 ｜ 已啟用 1" in html
    assert "等一手文件 · 到期 2027-06-30 · 上次網搜 2026-12-22" in html
    assert "重問 未核" not in html and "日期待查" not in html
    assert "另有同公司非日期等待 ｜ 一手文件 1" in html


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

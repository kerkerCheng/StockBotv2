"""實際短版、APP 的資料及固定對話的輸入須講同一件事。"""
from __future__ import annotations

from datetime import datetime, timedelta
import json

import pytest

from crons import additions, brief_research as br, daily_brief, early_cards, heartbeat
from engine_b import digest
from scripts import phase10_daily
from tests.test_phase10_maintenance import delivery_case  # noqa: F401

NOW = datetime.fromisoformat("2026-12-21T07:20:00+08:00")
DAY = NOW.date().isoformat()
START = NOW - timedelta(days=1)
URL = "https://example.org/filings"
FACT = "報導聲稱高力拿到認證"
NOTE = "高力只核到用途，認證與出貨尚未核到。"


def lead(key, note=NOTE, **refs):
    return dict(lead_id=key, status="parked", source="web_radar:new", title=f"消息 {key}",
                source_class="secondary", url=URL, first_seen=(NOW - timedelta(hours=1)).isoformat(),
                published_at="2026-12-19", company_id="co:" + key,
                refs=dict(dict(research_change=note, trace_requires_user="false", radar_fact=FACT), **refs),
                transitions=[dict(at=NOW.isoformat(), to="parked", research_change=note)])


def project(*rows):
    return br.project({"leads": {r["lead_id"]: r for r in rows}}, START, NOW)


def sent(folder, text, bundle):
    file = folder / f"brief_{DAY}.md"
    file.write_text(text, encoding="utf8")
    early_cards.freeze(file, DAY, text, bundle)
    send = dict(date=DAY, status="sent", finished_at=(NOW + timedelta(minutes=1)).isoformat(),
                early_cards_digest=early_cards.file_digest(folder, DAY),
                receipt=dict(status="sent", total_parts=2, sent_parts=2, brief_digest=early_cards._digest(text)))
    (folder / f"brief_send_{DAY}.json").write_text(json.dumps(send), encoding="utf8")
    return send


@pytest.mark.parametrize("change", ["late", "replaced", "missing", "bad", "naive", "future", "status", "access",
                                    "private", "old", "mismatch", "url", "body", "unknown", "gap", "rid"])
def test_never_attach_stale_or_unshareable_notes(change):
    row = lead("x")
    end, refs = row["transitions"][0], row["refs"]
    if change == "late":
        end["at"] = (NOW + timedelta(seconds=1)).isoformat()
    elif change == "replaced":
        row["content_updated_at"] = (NOW + timedelta(minutes=1)).isoformat()
    elif change == "missing":
        del row["first_seen"]
    elif change == "bad":
        end["at"] = "昨天"
    elif change == "naive":
        end["at"] = "2026-12-21T01:00"
    elif change == "future":
        row["published_at"] = "2026-12-22"
    elif change == "status":
        row["status"] = "triaged_go"
    elif change == "access":
        refs["trace_requires_user"] = "true"
    elif change == "private":
        refs["trace_storage_permission"] = "local_only"
    elif change == "old":
        end["at"] = START.isoformat()
    elif change == "mismatch":
        refs["research_change"] = "另一版"
    elif change == "unknown":
        del refs["trace_requires_user"]
    elif change == "url":
        refs["trace_original_url"] = URL + "?token=1"
    elif change == "body":
        end["research_change"] = refs["research_change"] = "library/private/notes"
    elif change == "gap":
        refs["trace_gap"] = "restricted"
    elif change == "rid":
        row["lead_id"] = "y"
    data = br.project({"leads": {"x": row}}, START, NOW)
    assert not data["rows"] and NOTE not in str(data)
    assert sum(data["skipped"].values()) == (0 if change in {"late", "old"} else 1)


def test_same_url_different_issuers_and_partial_coverage():
    a, b = lead("a", "南亞科為預算上限"), lead("b", "緯創含設備和廠房")
    rows = project(a, b)["rows"]
    assert len(rows) == 2
    text = br.annotated("兩公司擴產", ["a", "b", "c"], rows)
    assert "2/3" in text and "南亞科" in text and "緯創" in text
    for r in (a, b):
        r["refs"]["trace_storage_permission"] = "local_only"
    data = project(a, b)
    assert data["skipped"] == {"公開條件未核": 2}
    assert br.annotated("南亞科、緯創", ["a", "b"], data["rows"]) == "原訊待核｜南亞科、緯創"


def test_group_by_filing_and_entity_never_drop_distinct_questions():
    def row(key, note):
        r = lead(key, note, trace_attempts_ref="SEC 0001437749-26-035282 10-Q", trace_trigger_watch_ref="w")
        return r

    a, b, other = row("a", "AAOI 已售第三輪"), row("b", "AAOI 增股待表決"), row("c", "同件另一公司")
    b["company_id"] = a["company_id"]
    data = project(a, b, other)
    assert data["groups"] == [["a", "b"]]
    lines, added = br.initial(data["rows"], set(), data["groups"])
    assert added == {"a", "b", "c"} and "已售" in lines[0] and "待表決" in lines[0]
    assert lines[0].count("另一公司") == 0


@pytest.mark.parametrize("change", ["day", "run", "radar", "digest", "batch", "duplicate", "title"])
def test_never_attach_to_a_different_batch_or_copy(change):
    raw = lead("a")
    rows = project(raw)["rows"]
    run = dict(run_id="r", date=DAY)
    accepted = dict(lead_id="a", fact=FACT, url=URL)
    radar = dict(run, accepted=[accepted])
    request = digest._lead_row(raw)
    batch = dict(run_id="r", run_date=DAY, requests=[{"leads": [request]}])
    dg = run.copy()
    if change == "day":
        run["date"] = "2026-12-20"
    elif change == "run":
        run["run_id"] = "new"
    elif change == "radar":
        accepted["fact"] = "新版本"
    elif change == "digest":
        request["excerpt"] = "新摘錄"
    elif change == "batch":
        batch["run_id"] = "new"
    elif change == "duplicate":
        radar["accepted"].append(accepted)
    elif change == "title":
        raw["search_origin"] = "search"
        rows = project(raw)["rows"]
        assert rows["a"]["supplement"]
    rc, dc = br.match({"leads": {"a": raw}}, rows, DAY, run, radar, dg, batch)
    assert ("a" in rc) == (change in {"digest", "batch"})
    assert ("a" in dc) == (change in {"radar", "duplicate"})


def test_one_snapshot_reaches_canonical_app_and_mobile(delivery_case, tmp_path, monkeypatch):
    board, store, _ = delivery_case
    board["today"] = DAY
    ls = store["leads"]
    ls.clear()
    ls.update({k: lead(k, text) for k, text in
               [("a", NOTE), ("b", "Inspec 新接單削弱轉單假設"), ("c", "另案一"), ("d", "另案二"),
                ("e", "華碩未證舊單補齊，保留終端風險"), ("f", "不應公開的結論")]})
    ls["b"]["refs"]["radar_fact"] = "十月下滑"
    ls["f"]["refs"]["trace_storage_permission"] = "local_only"
    run = dict(date=DAY, run_id="run", steps=[])
    monkeypatch.setattr(additions, "collect", lambda **_: additions.Additions(START, NOW, candidate_board=board))
    monkeypatch.setattr(heartbeat, "watch_today_counts", lambda **_: {})
    for name, obj in {
        "daily_run": run,
        "radar": dict(run, accepted=[dict(lead_id=k, fact=ls[k]["refs"]["radar_fact"], url=URL) for k in "ab"]),
        "digest": dict(run, schema=digest.DIGEST_SCHEMA, leads=[dict(lead_ids=["a"], text="初版摘要認證已定案")]),
        "digest_batch": dict(run_id="run", run_date=DAY, requests=[dict(leads=[digest._lead_row(ls["a"])])]),
    }.items():
        (tmp_path / f"{name}_{DAY}.json").write_text(json.dumps(obj), encoding="utf8")
    bundle = {}
    text = daily_brief.compose_brief(now=NOW, summary="Daily", snapshot={}, heartbeat_dir=tmp_path,
                                     run_record_path=tmp_path / f"daily_run_{DAY}.json", early_out=bundle)
    assert text.count(NOTE) == 1 and text.index(NOTE) < text.index(FACT)
    assert "初版摘要認證已定案" not in text and "Inspec" in text
    assert "華碩" not in text and "不應公開" not in text + str(bundle)
    assert "短版逐題列 4 則" in text and "公開條件未核 1" in text
    send = sent(tmp_path, text, bundle)
    ls["e"]["refs"]["research_change"] = "後來才知道"
    app = early_cards.read(tmp_path, DAY, text)
    assert dict(app, run_id="run") == early_cards.read(tmp_path, DAY, text, send=send)
    more = [c for group in app["research"] for c in group if not c["shown"]]
    assert len(more) == 1 and "華碩" in more[0]["note"]
    html = phase10_daily.render(tmp_path, DAY)
    assert "華碩" in html and "Inspec" in html and "不應公開" not in html
    assert "初版摘要認證已定案" not in html and "後來才知道" not in html
    assert html.index(NOTE) < html.index(FACT)
    assert "12/21 06:20" in html and "12/21 07:20" in html and "2026-12-19" in html


@pytest.mark.parametrize("variant", ["shared", "other", "more", "multi", "ambiguous", "indirect", "incomplete"])
def test_one_checked_fact_is_not_two_headlines(delivery_case, tmp_path, monkeypatch, variant):
    from crons import focus
    board, store, _ = delivery_case
    board["today"] = DAY
    fact = "大量量測機確認量提高"
    note = fact + "。外包還沒有實績。接著看第二家外包交付"
    line = "**大量 3167.TW｜偏正面** " + note
    def lines(*a, facts, **kw):
        facts["3167.TW"] = ("co:a", "-", (fact, note), line)
        return [] if variant == "incomplete" else [line]
    monkeypatch.setattr(focus, "lines", lines)
    monkeypatch.setattr(additions, "collect", lambda **_: additions.Additions(START, NOW, candidate_board=board))
    monkeypatch.setattr(heartbeat, "watch_today_counts", lambda **_: {})
    ls = store["leads"]
    ls.clear()
    ls["a"] = lead("a", note + ("，尚未通過測試" if variant == "more" else ""))
    ls["b"] = dict(lead("b", "同份簡報另一題，成型機仍未分列"), company_id="co:a")
    if variant == "other":
        ls["a"]["company_id"] = "co:different"
    if variant == "indirect":
        ls["a"].pop("company_id")
    if variant == "multi":
        ls["a"]["entities"] = {"company_ids": ["co:b"]}
    if variant == "ambiguous":
        ls["c"] = dict(lead("c", note), company_id="co:a")
    bundle = {}
    text = daily_brief.compose_brief(now=NOW, summary="Daily", snapshot={}, heartbeat_dir=tmp_path,
                                     run_record_path=None, early_out=bundle)
    assert "成型機仍未分列" in text
    if variant != "shared":
        assert not bundle["research"].get("focus_repeats")
        assert ls["a"]["refs"]["research_change"] in text
        return
    assert text.count(fact) == 1
    assert "短版逐題列 2 則" in text
    assert br.annotated("待核的原訊", ["a"], {"a": dict(note=note, in_focus="3167.TW")}) == (
        "查核｜見 3167.TW 逐檔影響\n  原訊（以查核為準）｜待核的原訊")
    sent(tmp_path, text, bundle)
    app = early_cards.read(tmp_path, DAY, text)
    repeat, = [r for group in app["research"] for r in group if r.get("in_focus")]
    assert repeat["shown"] and repeat["note"] == note and repeat["source"] == URL
    preview = phase10_daily.render(tmp_path, DAY)
    assert "見下方逐檔影響" in preview and URL in preview
    assert preview.split('id="raw"')[0].count(fact) == 1


@pytest.mark.parametrize("case", ["layer", "gap", "supplement", "before_review", "on_close", "detail_only"])
def test_focus_retains_recheck_and_origin_once(delivery_case, tmp_path, monkeypatch, case):
    from crons import focus
    board, store, row = delivery_case
    board["today"] = DAY
    row.update(page_gaps=["card"] if case == "gap" else [])
    fact = "量產時程有改變。"
    line = "**OLD｜偏負面** " + fact + "交貨推遲。接著看下季"

    def lines(*a, facts, **kw):
        facts["OLD"] = ("co:old", "L2", (fact, line), line)
        return [line]

    monkeypatch.setattr(focus, "lines", lines)
    monkeypatch.setattr(additions, "collect", lambda **_: additions.Additions(START, NOW, candidate_board=board))
    monkeypatch.setattr(heartbeat, "watch_today_counts", lambda **_: {})
    item = dict(lead("L2", fact), company_id="co:old")
    if case == "layer":
        item["triage"] = dict(layer_question="供應層")
    if case == "supplement":
        item["search_origin"] = "search"
    store["leads"] = {"L2": item}
    fault = case in {"before_review", "on_close", "detail_only"}
    if fault:
        from alpha.providers import edge, three_lines
        from types import SimpleNamespace

        def fail():
            raise FileNotFoundError

        if case != "on_close":
            monkeypatch.setattr(edge, "load_edge_thresholds", fail)
        else:
            monkeypatch.setattr(three_lines, "open_readonly", lambda: SimpleNamespace(close=fail))
    run = dict(date=DAY, run_id="run", steps=[])
    radar = dict(run, accepted=[dict(lead_id="L2", fact=FACT, url=URL)])
    if case == "detail_only":
        radar["accepted"].clear()
        for key in ("A", "B"):
            extra = lead(key, key + " 客戶採購未核")
            extra["url"] = URL + "/" + key
            store["leads"][key] = extra
    for name, obj in {"daily_run": run, "radar": radar}.items():
        (tmp_path / f"{name}_{DAY}.json").write_text(json.dumps(obj), encoding="utf8")
    bundle = {}
    text = daily_brief.compose_brief(now=NOW, summary="Daily", snapshot={}, heartbeat_dir=tmp_path,
                                     run_record_path=tmp_path / f"daily_run_{DAY}.json", early_out=bundle)
    if fault:
        assert "研究摘要未讀到" in text and "見 OLD 逐檔影響" not in text
        assert not bundle["research"].get("focus_repeats")
        if case == "detail_only":
            assert fact not in text and "短版逐題列 2 則" in text
            sent(tmp_path, text, bundle)
            data = early_cards.read(tmp_path, DAY, text)
            assert any(r["note"] == fact and not r["shown"] for g in data["research"] for r in g)
            return
        assert text.count(fact) == 1 and "短版逐題列 1 則" in text
        sent(tmp_path, text, bundle)
        assert early_cards.read(tmp_path, DAY, text)["research"][0][0]["note"] == fact
        return
    assert bundle["research"]["focus_repeats"] == {"L2": "OLD"}
    assert text.count(fact) == 1
    if case == "supplement":
        assert "補查" in next(s for s in text.splitlines() if "補查" in s and "OLD" in s)
    else:
        assert any("研究回看" in s and "舊卡點文字" in s and "逐檔" in s for s in text.splitlines())
    sent(tmp_path, text, bundle)
    preview = phase10_daily.render(tmp_path, DAY).split('id="raw"')[0]
    assert preview.count(fact) == 1 and URL in preview
    if case == "supplement":
        assert "補查" in preview


@pytest.mark.parametrize("change", ["same_day", "note", "partial", "time", "missing", "swapped"])
def test_receipt_failure_cannot_invent_a_research_detail(tmp_path, change):
    data = project(lead("x"))
    data["shown"] = []
    bundle = dict(cards=[], research=data)
    text = "**本輪查核**"
    send = sent(tmp_path, text, bundle)
    path = tmp_path / f"early_cards_{DAY}.json"
    if change == "same_day":
        data["rows"]["x"]["note"] = "重組"
        early_cards.freeze(tmp_path / "brief.md", DAY, text, bundle)
    elif change == "note":
        path.write_text(path.read_text(encoding="utf8").replace(NOTE, "竄改"), encoding="utf8")
    elif change == "partial":
        send["receipt"]["sent_parts"] = 1
    elif change == "time":
        send["finished_at"] = START.isoformat()
    elif change == "swapped":
        text += "另一輪"
    elif change == "missing":
        path.unlink()
    batch = early_cards.read(tmp_path, DAY, text, send=send)
    assert "research" not in batch and (batch.get("error") or batch.get("research_error"))


def test_failed_freeze_cannot_reuse_an_older_identical_brief(tmp_path, monkeypatch):
    text = "## Daily\n**本輪查核**\n"
    day = datetime.now(br.early_research.TPE).date().isoformat()
    out = tmp_path / f"brief_{day}.md"
    early_cards.freeze(out, day, text, dict(cards=[]))

    def unavailable(*args):
        raise OSError

    def compose(**kwargs):
        kwargs["early_out"].update(cards=[])
        return text

    monkeypatch.setattr(daily_brief, "compose_brief", compose)
    monkeypatch.setattr(early_cards, "freeze", unavailable)
    assert heartbeat.main(["--out", str(tmp_path / "hb.md"), "--brief-out", str(out)]) == 0
    actual = out.read_text(encoding="utf8")
    assert "明細未封存" in actual and early_cards.read(tmp_path, day, actual).get("error")


@pytest.mark.parametrize("date_field", ["published_at", "trace_original_date"])
@pytest.mark.parametrize("when, allowed", [
    ("2026-12-21", True), ("2026-12-22", False),
    ("2026-12-20T23:20:00Z", True), ("2026-12-20T23:20:01Z", False),
    ("2026-12-21T07:20:01+08:00", False), ("2026-12-21T07:10:00", False),
    ("2026-12-35", False), ("非日期", False), (None, True),
])
def test_no_future_publication_or_ambiguous_timestamp(date_field, when, allowed):
    row = lead("x", trace_original_url=URL + "/filing")
    where = row if date_field == "published_at" else row["refs"]
    where[date_field] = when
    actual = project(row)
    assert ("x" in actual["rows"]) == allowed
    if not allowed:
        assert actual["skipped"] == {"版本或時間未核": 1}


def test_later_annotation_cannot_change_what_an_earlier_result_used(monkeypatch):
    from engine_b import leads
    monkeypatch.setattr(leads, "_now", lambda: NOW.isoformat())
    raw = lead("x")
    raw.update(status="researching", transitions=[], refs={})
    store = {"leads": {"x": raw}}
    leads.advance(store, "x", "parked", ref=dict(research_change=NOTE, trace_requires_user="false",
                                                 trace_original_url=URL + "/v1", trace_original_date="2026-12-20"))
    assert project(raw)["rows"]["x"]["link"].endswith("v1")
    leads.annotate_refs(store, "x", refs={"trace_original_date": "2026-12-22", "trace_original_url": URL + "/future"})
    assert not project(raw)["rows"]
    # 回填一個早日期也不能改掛另一份原件。
    leads.annotate_refs(store, "x", refs={"trace_original_date": "2026-12-19", "trace_original_url": URL + "/v2"})
    assert not project(raw)["rows"]


def news_copy(delivery_case, folder, monkeypatch, *, url=URL, fill=0, trace_date=None):
    board, store, _ = delivery_case
    board["today"] = DAY
    monkeypatch.setattr(additions, "collect", lambda **_: additions.Additions(START, NOW, candidate_board=board))
    monkeypatch.setattr(heartbeat, "watch_today_counts", lambda **_: {})
    rows = store["leads"]
    rows.clear()
    for i in range(fill):
        key = f"l{i}"
        rows[key] = dict(lead(key), status="triaged_go", transitions=[], refs={})
    item = dict(lead_id="r", fact=FACT, title="本輪公開標題", url=url, publisher="公告", scope="theme")
    row = rows["r"] = dict(lead("r"), title=item["title"], url=url)
    row["refs"].update(radar_run="one", trace_original_date=trace_date, trace_original_url=URL + "/original")
    request = digest.build_request(list(rows.values()), {"accepted": [item]}, today=NOW.date())
    run = dict(date=DAY, run_id="one", steps=[])
    files = dict(daily_run=run, radar=dict(run, accepted=[item]),
                 digest=dict(run, schema=digest.DIGEST_SCHEMA, leads=[dict(lead_ids=["r"], text=FACT)]),
                 digest_batch=dict(run_id="one", run_date=DAY, requests=[request]))
    for k, obj in files.items():
        (folder / f"{k}_{DAY}.json").write_text(json.dumps(obj), encoding="utf8")
    bundle = {}
    text = daily_brief.compose_brief(now=NOW, summary="Daily", snapshot={}, heartbeat_dir=folder,
                                     run_record_path=folder / f"daily_run_{DAY}.json", early_out=bundle)
    send = sent(folder, text, bundle)
    return text, send, files


def test_replay_does_not_rejoin_a_second_run_even_when_message_is_identical(delivery_case, tmp_path, monkeypatch):
    text, send, files = news_copy(delivery_case, tmp_path, monkeypatch)
    packet = phase10_daily.reading(tmp_path, DAY)
    assert packet["run_id"] == "one" and "本輪公開標題" in str(packet["sources"])
    before = phase10_daily.render(tmp_path, DAY)
    assert "本輪公開標題" in before
    app = early_cards.read(tmp_path, DAY, text)
    assert "本輪公開標題" in str(app) and dict(app, run_id="one") == early_cards.read(tmp_path, DAY, text, send=send)
    for k, obj in files.items():
        obj["run_id"] = "two"
        new = json.dumps(obj, ensure_ascii=False).replace("本輪公開標題", "另一輪標題").replace(URL, URL + "/swapped")
        (tmp_path / f"{k}_{DAY}.json").write_text(new, encoding="utf8")
    assert phase10_daily.render(tmp_path, DAY) == before
    assert phase10_daily.delivery(tmp_path, DAY) == (text, dict(app, run_id="one"))
    assert phase10_daily.reading(tmp_path, DAY) == packet
    assert packet["research"] == app["research"]
    for k in files:
        (tmp_path / f"{k}_{DAY}.json").unlink()
    assert phase10_daily.render(tmp_path, DAY) == before
    (tmp_path / f"early_cards_{DAY}.json").unlink()
    html = phase10_daily.render(tmp_path, DAY)
    assert NOTE in html and "本輪公開標題" not in html and "未對上" in html
    failed = phase10_daily.reading(tmp_path, DAY)
    assert failed["error"] and failed["brief"] == text
    assert not {"early_updates", "research", "sources", "run_id"}.intersection(failed)


def test_reading_keeps_questions_without_evidence_out_of_new_findings(tmp_path):
    question = dict.fromkeys(early_cards.FIELDS, "")
    question.update(name="待驗問題", question="會自製嗎？", status="原件待核", next="重核本次查核用的原件與版本",
                    date_label="等待到期日", date="2027-01-02", kind="early", fresh=True)
    old = dict(question, name="舊件", change="先前猜測", fresh=False)
    current = dict(question, name="設備商", status="續查", change="只到驗證", checked="仍缺買方證明",
                   evidence=URL, disproof="買方自製", original_disproof=["取消採購"],
                   owner="sha256:" + "a"*64, subject="sha256:" + "b"*64)
    text = "**A 軌薄卡** 新增或更新 2"
    send = sent(tmp_path, text, {"cards": [old, question, current, dict(old, kind="missing")]})
    result = phase10_daily.reading(tmp_path, DAY)
    assert result["brief"] == text and result["other_card_count"] == 2
    assert result["research_error"] and "先前猜測" not in str(result)
    [pending] = result["questions_only"]
    assert pending["question"] == question["question"] and pending["date_label"] == "等待到期日"
    assert "change" not in pending and "evidence" not in pending
    [change] = result["early_updates"]
    assert change["checked"] == current["checked"] and change["evidence"] == URL
    assert change["original_disproof"] == ["取消採購"] and "owner" not in change
    send["receipt"]["sent_parts"] = 1
    (tmp_path / f"brief_send_{DAY}.json").write_text(json.dumps(send), encoding="utf8")
    with pytest.raises(ValueError, match="實寄版"):
        phase10_daily.reading(tmp_path, DAY)


@pytest.mark.parametrize("url", [URL + "?token=DEMO", "http://example.org/a", "https://user@example.org/a",
                                 URL + "?api_key=DEMO", "https://example.org/a?%74oken=DEMO"])
def test_same_public_check_for_source_links_everywhere(delivery_case, tmp_path, monkeypatch, url):
    text, _, _ = news_copy(delivery_case, tmp_path, monkeypatch, url=url)
    assert "公開條件未核 1" in text and FACT in text and NOTE not in text
    html = phase10_daily.render(tmp_path, DAY)
    assert url not in html and "DEMO" not in html and "本輪公開標題" not in html
    assert url not in str(early_cards.read(tmp_path, DAY, text))


def test_same_day_original_published_after_check_not_linked(delivery_case, tmp_path, monkeypatch):
    text, _, _ = news_copy(delivery_case, tmp_path, monkeypatch, trace_date="2026-12-21T07:21:00+08:00")
    assert "版本或時間未核 1" in text and "原訊待核" in text and NOTE not in text
    assert URL + "/original" not in phase10_daily.render(tmp_path, DAY)


@pytest.mark.parametrize("field,value", [
    ("url", URL + "?token=DEMO"), ("title", "原訊 https://example.org/?api_key=DEMO"),
    ("published", "2026-12-21T07:20:01+08:00"), ("published", "2026-12-22"),
])
def test_recheck_each_sealed_source_even_when_file_and_receipt_agree(tmp_path, field, value):
    data = project(lead("r"))
    item = dict(title="不該公開的來源", url=URL, published="2026-12-20")
    item[field] = value
    data.update(shown=[], sources=[item])
    text = "**本輪查核**"
    sent(tmp_path, text, dict(cards=[], research=data))
    assert "research_error" in early_cards.read(tmp_path, DAY, text)
    out = phase10_daily.render(tmp_path, DAY)
    assert "不該公開的來源" not in out and "DEMO" not in out and "查核明細未核對" in out


def test_radar_only_151st_input_joins_without_using_a_stale_digest(delivery_case, tmp_path, monkeypatch):
    text, _, files = news_copy(delivery_case, tmp_path, monkeypatch, fill=digest.MAX_LEADS)
    batch = files["digest_batch"]["requests"][0]
    assert all(r["lead_id"] != "r" for r in batch["leads"])
    assert batch["radar"][0]["lead_id"] == "r"
    assert text.count(FACT) == text.count(NOTE) == 1 and "原訊待核" not in text
    assert "一起列在②" in text and "本輪公開標題" in phase10_daily.render(tmp_path, DAY)


@pytest.mark.parametrize("change", ["title", "fact", "duplicate", "version", "wrong_day"])
def test_do_not_use_radar_only_row_as_a_bypass(change):
    raw = lead("a")
    rows = project(raw)["rows"]
    run = dict(run_id="r", date=DAY)
    accepted = dict(lead_id="a", title=raw["title"], fact=FACT, url=URL)
    radar = dict(run, accepted=[accepted])
    req = digest.build_request([], radar, today=NOW.date())
    if change == "duplicate":
        req["radar"] *= 2
    elif change == "version":
        req["leads"] = [dict(digest._lead_row(raw), excerpt="另一版")]
    elif change == "wrong_day":
        req["today"] = "2026-12-20"
    else:
        req["radar"][0][change] = "另一份"
    batch = dict(run_id="r", run_date=DAY, requests=[req])
    _, dc = br.match({"leads": {"a": raw}}, rows, DAY, run, radar, run, batch)
    assert "a" not in dc


@pytest.mark.parametrize("field,before,after", [
    ("trace_original_date", "2026-12-22", "2026-12-19"),
    ("trace_original_date", "2026-12-16", "2026-12-19"),
    ("trace_attempts_ref", "SEC 0001437749-26-035282", "SEC 0001437749-26-035283"),
    ("radar_fact", "客戶還沒確認", "買方已確認"),
    ("radar_company_ids", ["co:x"], ["co:y"]),
    ("trace_origin_entity", "co:x", "co:y"),
])
def test_new_conclusion_keeps_evidence_even_without_original_url(monkeypatch, field, before, after):
    from engine_b import leads, lead_state
    raw = lead("x")
    raw.update(status="researching", transitions=[], refs={field: before})
    store = {"leads": {"x": raw}}
    monkeypatch.setattr(leads, "_now", lambda: NOW.isoformat())
    leads.advance(store, "x", "parked", ref=dict(research_change=NOTE, trace_requires_user="false"))
    assert bool(project(raw)["rows"]) == (before != "2026-12-22")
    other = lead_state.evidence_version(raw)
    monkeypatch.setattr(leads, "_now", lambda: (NOW + timedelta(minutes=5)).isoformat())
    if field in {"trace_original_date", "trace_attempts_ref", "radar_fact"}:
        leads.annotate_refs(store, "x", refs={field: after})
    else:
        raw["refs"][field] = after
    assert lead_state.evidence_version(raw) == other  # 既有轉述核對不跟著失效
    out = br.project(store, START, NOW + timedelta(minutes=6))
    assert out["rows"] == {} and out["skipped"] == {"版本或時間未核": 1}


def thin_case():
    from types import SimpleNamespace
    from engine_b import leads
    from tests.test_phase10_thin import NOW as at, subject
    store = leads.empty_store()
    lid, watch = subject(store)
    period = SimpleNamespace(since=at - timedelta(days=1), until=at)
    row = store["leads"][lid]
    row["first_seen"] = (at - timedelta(hours=4)).isoformat()
    return store, row, [watch], period


@pytest.mark.parametrize("issue", ["seen", "changed", "published", "original", "original_link", "lead_link",
                                    "new_text", "new_company", "new_source", "only_question", "directive_without_proof"])
def test_same_verdict_across_thin_detail_app_and_mobile(tmp_path, issue):
    from engine_b import lead_state
    store, raw, watches, period = thin_case()
    end = raw["transitions"][-1]
    later = (period.until - timedelta(minutes=2)).isoformat()
    if issue == "seen":
        raw["first_seen"] = later
    elif issue == "changed":
        raw["content_updated_at"] = later
    elif issue == "published":
        raw["published_at"] = later
    elif issue == "original":
        raw["refs"]["trace_original_date"] = later
    elif issue == "original_link":
        raw["refs"]["trace_original_url"] = URL + "?token=DEMO"
    elif issue == "lead_link":
        raw["url"] = URL + "?token=DEMO"
    elif issue == "directive_without_proof":
        raw.update(source="directed:user", url="directed://XYZ/note")
        raw["refs"]["early_source"] = end["early"]["early_source"] = "內部備忘"
    end["research_evidence_version"] = lead_state.research_version(raw)
    if issue == "new_text":
        raw["raw_text"] = "換版，不能倒填"
    elif issue == "new_company":
        raw["company_id"] = "co:other"
    elif issue == "new_source":
        raw["refs"]["trace_attempts_ref"] = "SEC 0001437749-26-035283"
    elif issue == "only_question":
        raw["refs"]["research_change"] = "新判斷未核"
    data = br.project(store, period.since, period.until, watches=watches)
    assert not data["rows"] and sum(data["skipped"].values()) == 1
    from crons import research_delivery
    assert not list(research_delivery._recent(store, period))
    bundle = early_cards.project(store, watches, {}, period)
    [card] = bundle["cards"]
    assert card["question"] == end["early"]["early_question"] and card["date"] == watches[0]["until"]
    assert "待核" in card["status"] and not card.get("owner")
    assert not any(card[k] for k in ("source", "url", "change", "checked", "evidence", "context"))
    text = "\n".join(early_cards.brief(bundle, lambda s, n: s[:n]))
    day = period.until.date()
    early_cards.freeze(tmp_path / "brief.md", day, text, bundle)
    app = early_cards.read(tmp_path, day, text)
    mobile = phase10_daily.thin_html(app)
    for v in (text, str(app), mobile):
        assert "買方點名模組廠" not in v and "DEMO" not in v and "新判斷未核" not in v
        assert card["question"] in v and card["date"] in v


@pytest.mark.parametrize("scheme", ["directed", "https"])
def test_research_with_a_public_document_and_existing_wait_survives_next_day(scheme):
    from engine_b import lead_state
    store, row, watches, period = thin_case()
    if scheme == "directed":
        row.update(source="directed:user", url="directed://XYZ/note")
    row["transitions"][-1]["research_evidence_version"] = lead_state.research_version(row)
    packet = br.project(store, period.since, period.until, watches=watches)
    [result] = packet["rows"].values()
    assert result["source"].startswith("https://") and "directed://" not in str(packet)
    assert "買方點名模組廠" in result["note"]
    period.since += timedelta(days=1)
    period.until += timedelta(days=1)
    assert not br.project(store, period.since, period.until, watches=watches)["rows"]
    [card] = early_cards.project(store, watches, {}, period)["cards"]
    assert not card["fresh"] and card["change"] == "買方點名模組廠" and card["url"].startswith("https://")


def test_legacy_receipt_warns_without_inventing_a_new_version():
    store, _, watches, period = thin_case()
    bundle = early_cards.project(store, watches, {}, period)
    assert "原件版號" in " ".join(early_cards.brief(bundle, lambda s, n: s[:n]))
    assert "原件版號" in phase10_daily.thin_html(bundle)
    data = br.project(store, period.since, period.until, watches=watches)
    assert data["unversioned"] == 1


@pytest.mark.parametrize("issue", ["late_receipt", "token", "new_date", "new_subject", "safe_directed", "private"])
def test_compose_and_replay_never_resurrect_a_withdrawn_result(delivery_case, tmp_path, monkeypatch, issue):
    from crons import research_delivery
    from engine_b import event_watch, lead_state

    board, store, _ = delivery_case
    board["today"] = DAY
    test, row, watches, _ = thin_case()
    row["first_seen"] = (NOW - timedelta(hours=2)).isoformat()
    end = row["transitions"][-1]
    end["at"] = (NOW - timedelta(hours=1)).isoformat()
    watches[0].update(until="2026-12-29", expires="2027-01-27")
    if issue == "late_receipt":
        row["first_seen"] = NOW.isoformat()
    if issue == "token":
        row["refs"]["trace_original_url"] = URL + "?token=DEMO"
    if issue == "safe_directed":
        row.update(source="directed:user", url="directed://XYZ/note")
    end["research_evidence_version"] = lead_state.research_version(row)
    if issue == "new_date":
        row["refs"]["trace_original_date"] = "2026-12-16"
    if issue == "new_subject":
        row["entities"] = {"company_ids": ["co:old"]}
    if issue == "private":
        row["refs"]["trace_storage_permission"] = "local_only"
    store["leads"] = test["leads"]
    monkeypatch.setattr(event_watch, "load_watches", lambda **_: {"watches": watches})
    delta = additions.Additions(START, NOW, candidate_board=board)
    monkeypatch.setattr(additions, "collect", lambda **_: delta)
    monkeypatch.setattr(heartbeat, "watch_today_counts", lambda **_: {})
    bundle = {}
    text = daily_brief.compose_brief(now=NOW, summary="Daily", snapshot={}, heartbeat_dir=tmp_path,
                                     run_record_path=None, early_out=bundle)
    sent(tmp_path, text, bundle)
    outcomes = [text, str(early_cards.read(tmp_path, DAY, text)), phase10_daily.render(tmp_path, DAY),
                "\n".join(research_delivery.collect(delta, full=True))]
    for value in outcomes:
        assert ("買方點名模組廠" in value) == (issue == "safe_directed")
        assert (end["early"]["early_question"] in value) == (issue not in {"private", "safe_directed"} or
                                                              (issue == "safe_directed" and value != text))
        assert "DEMO" not in value and "directed://" not in value
    assert ("可列 1 則" in text) == (issue == "safe_directed")
    assert ("原件待核" in text) == (issue not in {"safe_directed", "private"})


@pytest.mark.parametrize("field,value", [
    ("trace_user_document", "private"), ("trace_storage_permission", "local_only"),
    ("storage_permission", "restricted"), ("trace_access_method", "user_document"),
    ("trace_requires_user", "true"), ("trace_requires_user", None),
])
def test_relaxing_restrictions_does_not_publish_an_earlier_result(monkeypatch, field, value):
    from engine_b import leads

    row = dict(lead("locked"), status="researching", transitions=[], refs={})
    store = {"leads": {"locked": row}}
    monkeypatch.setattr(leads, "_now", lambda: NOW.isoformat())
    if value is not None:
        row["refs"][field] = value
    change = dict(research_change=NOTE)
    if field != "trace_requires_user":
        change["trace_requires_user"] = "false"
    leads.advance(store, "locked", "parked", ref=change)
    assert row["transitions"][-1]["research_public"] is False
    row["refs"].pop(field, None)
    row["refs"]["trace_requires_user"] = "false"
    assert not project(row)["rows"]


@pytest.mark.parametrize("state", ["resolved", "private", "now_private", "new", "old_private"])
def test_answered_questions_are_readable_without_new_work(monkeypatch, state):
    from types import SimpleNamespace
    from engine_b import early_research, leads, lead_state
    from crons import research_delivery

    row = dict(lead("answered"), status="researching", transitions=[], refs={})
    store = {"leads": {"answered": row}}
    monkeypatch.setattr(leads, "_now", lambda: NOW.isoformat())
    change = dict(research_change=NOTE, trace_requires_user="false", trace_gap="resolved",
                  trace_status="original_obtained")
    if state in ("private", "old_private"):
        change["trace_storage_permission"] = "local_only"
    leads.advance(store, "answered", "parked", ref=change)
    if state == "new":
        row["title"] += "更正"
    if state == "now_private":
        row["refs"]["trace_storage_permission"] = "local_only"
    if state == "old_private":
        row["refs"].pop("trace_storage_permission")
    assert lead_state.public_original(row) == (state not in {"private", "now_private"})
    assert not early_research.public_access(row["refs"])
    assert not early_research.active(store, [], NOW)[0]
    visible = state == "resolved"
    assert bool(project(row)["rows"]) == visible
    period = SimpleNamespace(since=START, until=NOW)
    assert bool(list(research_delivery._recent(store, period))) == visible


@pytest.mark.parametrize("key", ["primary_url", "canonical_url", "audio_url", "trace_original_url"])
@pytest.mark.parametrize("bad", [False, True])
def test_keep_original_and_recheck_all_document_addresses(monkeypatch, key, bad):
    from engine_b import leads
    from crons import research_delivery
    from types import SimpleNamespace

    store = leads.empty_store()
    lid, _ = leads.register(store, source="edgar:XYZ", url=URL, title="公司公告",
                            seen_at=(NOW - timedelta(hours=3)).isoformat(), source_class="primary")
    leads.triage(store, lid, go=True, tier=1, reason="核對原公告")
    monkeypatch.setattr(leads, "_now", lambda: NOW.isoformat())
    before = "https://www.sec.gov/Archives/edgar/data/1234/000143774926035282/a.htm"
    after = before.replace("35282", "35283")
    leads.advance(store, lid, "parked", ref={
        "research_change": NOTE, "trace_requires_user": "false", "trace_status": "original_obtained",
        key: before + "?token=NEVER" if bad else before})
    row = store["leads"][lid]
    sealed = project(row)
    assert bool(sealed["rows"]) == (not bad)
    if not bad and key in {"trace_original_url", "primary_url"}:
        assert sealed["rows"][lid]["link"] == before
    if key == "primary_url" and not bad:
        from engine_b.watch_poll import lead_accessions
        assert lead_accessions(row)
        initial = lead_accessions(row)
    leads.annotate_refs(store, lid, refs={key: after})
    if key == "primary_url" and not bad:
        assert initial.isdisjoint(lead_accessions(row))
    assert not project(row)["rows"]
    assert not list(research_delivery._recent(store, SimpleNamespace(since=START, until=NOW)))


def test_directed_only_with_the_public_original_it_used(monkeypatch):
    from engine_b import leads
    row = dict(lead("named"), status="researching", transitions=[], refs={},
               source="directed:user", url="directed://named/idea")
    monkeypatch.setattr(leads, "_now", lambda: NOW.isoformat())
    store = {"leads": {"named": row}}
    leads.advance(store, "named", "parked", ref=dict(
        research_change=NOTE, trace_requires_user="false", trace_status="original_obtained",
        trace_original_url=URL, trace_original_date="2026-12-18"))
    sealed = project(row)
    assert sealed["rows"]["named"]["source"] == sealed["rows"]["named"]["link"] == URL
    assert "directed://" not in str(sealed)
    row["refs"]["trace_original_url"] = URL + "/changed"
    assert not project(row)["rows"]


@pytest.mark.parametrize("case", ["fired", "expired", "duplicate", "rekey", "new_day", "right_then_private",
                                  "private_then_open", "moved", "hint", "error", "review_ok",
                                  "primary_url", "canonical_url", "source_doc", "focus_company_id"])
def test_one_read_for_questions_detail_and_summary(delivery_case, tmp_path, monkeypatch, case):
    from engine_b import event_watch, lead_state
    from crons import research_delivery
    board, store, _ = delivery_case
    board["today"] = DAY
    sample, row, watches, _ = thin_case()
    store["leads"] = sample["leads"]
    row["first_seen"] = (NOW - timedelta(hours=4)).isoformat()
    end, w = row["transitions"][-1], watches[0]
    end["at"] = (NOW - timedelta(hours=1)).isoformat()
    w.update(until="2026-12-25", expires="2027-01-23")
    end["research_public"] = case != "private_then_open"
    row["refs"].update(primary_url="https://www.sec.gov/Archives/edgar/data/1234/000143774926035282/press.htm",
                       canonical_url=URL, source_doc="document-a", focus_company_id="co:example")
    end["research_evidence_version"] = lead_state.research_version(row)
    end["research_wait_version"] = lead_state.research_wait_version(w)
    if case in {"primary_url", "canonical_url", "source_doc", "focus_company_id"}:
        from engine_b import leads
        changed = dict(primary_url=row["refs"]["primary_url"].replace("35282", "35283"),
                       canonical_url=URL + "/2", source_doc="document-b", focus_company_id="co:other")
        leads.annotate_refs(store, row["lead_id"], refs={case: changed[case]})
    if case == "fired":
        w["status"] = "fired"
    if case == "expired":
        w["until"] = DAY
    if case == "duplicate":
        watches.append(dict(w, wake_lead="other"))
    if case == "rekey":
        w["watch_id"] = "ew_new"
    if case == "new_day":
        w["until"] = "2026-12-27"
    if case == "right_then_private":
        row["refs"]["trace_storage_permission"] = "private"
    if case == "moved":
        w["entities"] = ["co:other"]
    if case == "hint":
        w["poll"]["query_hint"] = "另一題"
    delta = additions.Additions(START, NOW, candidate_board=board)
    monkeypatch.setattr(additions, "collect", lambda **_: delta)
    monkeypatch.setattr(heartbeat, "watch_today_counts", lambda **_: {})
    reads = []

    def load(*, require_existing):
        assert require_existing
        reads.append(True)
        if case == "error":
            raise OSError
        return {"watches": watches}

    monkeypatch.setattr(event_watch, "load_watches", load)
    handoff = {}
    summary = "\n".join(research_delivery.collect(delta, store=store, handoff=handoff))
    assert len(reads) == 1
    bundle = {}
    text = daily_brief.compose_brief(now=NOW, summary="Daily", snapshot={}, heartbeat_dir=tmp_path,
                                     run_record_path=None, early_out=bundle)
    sent(tmp_path, text, bundle)
    assert len(reads) == 2  # 研究收尾與整則短報各讀一次，失敗也不重讀。
    valid = case == "review_ok"
    assert ("短版逐題列 1 則" in text) == valid
    assert bool(handoff["rows"]) == valid
    assert len(handoff["shown"]) == int(valid)
    for part in (summary, text, str(early_cards.read(tmp_path, DAY, text)), phase10_daily.render(tmp_path, DAY),
                 "\n".join(research_delivery.collect(delta, full=True))):
        assert ("買方點名模組廠" in part) == valid
        if case in {"new_day", "rekey", "primary_url", "canonical_url", "source_doc", "focus_company_id"}:
            assert "待驗問題" in part and w["until"] in part
        elif not valid:
            assert end["early"]["early_question"] not in part
    if case == "error":
        assert "研究回看未完成" in text


def test_only_whole_notes_really_printed_are_counted(delivery_case, tmp_path, monkeypatch):
    from tests.test_phase10_thin import subject
    from engine_b import event_watch
    board, store, _ = delivery_case
    board["today"] = DAY
    store["leads"].clear()
    watches, ids = [], []
    for i, note in enumerate(["機櫃｜只確認廠務", "付款｜" + "金額待確認" * 48, "水冷｜買方未公開"]):
        lid, w = subject(store, i)
        w.update(until="2026-12-23", expires="2027-01-21")
        watches.append(w)
        ids.append(lid)
        row = store["leads"][lid]
        row["first_seen"] = (NOW - timedelta(hours=4)).isoformat()
        row["transitions"][-1]["at"] = (NOW - timedelta(hours=1, minutes=3-i)).isoformat()
        row["transitions"][-1]["research_change"] = row["refs"]["research_change"] = note
    monkeypatch.setattr(additions, "collect", lambda **_: additions.Additions(START, NOW, candidate_board=board))
    monkeypatch.setattr(event_watch, "load_watches", lambda **_: {"watches": watches})
    monkeypatch.setattr(heartbeat, "watch_today_counts", lambda **_: {})
    bundle = {}
    text = daily_brief.compose_brief(now=NOW, summary="Daily", snapshot={}, heartbeat_dir=tmp_path,
                                     run_record_path=None, early_out=bundle)
    assert "可列 3 則，短版逐題列 1 則" in text and "水冷" not in text
    assert bundle["research"]["shown"] == ids[:1] and not any(lid in str(bundle["cards"]) for lid in ids)
    sent(tmp_path, text, bundle)
    checked = early_cards.read(tmp_path, DAY, text)["research"]
    assert [r["shown"] for group in checked for r in group] == [True, False, False]
    assert "水冷" in phase10_daily.render(tmp_path, DAY)


@pytest.mark.parametrize("case", ["same", "second", "swapped", "removed", "broken", "wrong_date", "other_run",
                                  "two_sentences", "old_impact", "changed_rights"])
def test_app_impact_uses_only_the_frozen_batch(delivery_case, tmp_path, monkeypatch, case):
    from webapp.materialize import materialize_daily
    from webapp.store import StateArtifactStore

    _, store, _ = delivery_case
    _, _, files = news_copy(delivery_case, tmp_path, monkeypatch)
    impact = dict(schema=digest.IMPACT_SCHEMA, date="2026-12-20" if case == "wrong_date" else DAY,
                  run_id="bad" if case == "other_run" else "one",
                  rows=[dict(lead_id="r", title="本輪公開標題", readings={"tech:chip": ["文章"]})])
    files.update(impact=impact)
    if case == "two_sentences":
        note = "高力只核到用途。未確認訂單，不能據此提高出貨預期。"
        row = store["leads"]["r"]
        row["refs"]["research_change"] = row["transitions"][-1]["research_change"] = note
    if case == "old_impact":
        impact["rows"][0]["title"] += "\n"
    if case == "changed_rights":
        store["leads"]["r"]["refs"]["trace_user_document"] = "private"
    files["radar"]["summary"] = {"new": 1}
    files["digest"]["summary"] = {"kept": 1}
    for stem, doc in files.items():
        (tmp_path / f"{stem}_{DAY}.json").write_text(json.dumps(doc), encoding="utf8")
    bundle = {}
    text = daily_brief.compose_brief(now=NOW, summary="Daily", snapshot={}, heartbeat_dir=tmp_path,
                                     run_record_path=tmp_path / f"daily_run_{DAY}.json", early_out=bundle)
    sent(tmp_path, text, bundle)
    store["leads"]["r"]["refs"]["radar_fact"] = "不該從現帳借來的新說法"
    for stem, doc in files.items():
        path = tmp_path / f"{stem}_{DAY}.json"
        if case == "removed":
            path.unlink()
        elif case in {"second", "swapped"}:
            doc["summary"] = {"new": 99, "kept": 99}
            if case == "second":
                doc["run_id"] = "two"
            path.write_text(json.dumps(doc).replace("tech:chip", "tech:other"), encoding="utf8")
    if case == "broken":
        (tmp_path / f"early_cards_{DAY}.json").unlink()
    _, ready = materialize_daily(store=StateArtifactStore(tmp_path / "state"), day=NOW.date(), heartbeat_dir=tmp_path,
                                 leads=store["leads"], decisions_path=tmp_path / "decisions", pool_path=tmp_path / "pool")
    shown = ready["touched"]
    assert "不該從現帳" not in str(shown) and "tech:other" not in str(shown)
    if case in {"wrong_date", "other_run", "broken"}:
        assert shown["absence"] and not shown["groups"]
    elif case in {"changed_rights", "old_impact"}:
        assert "標題未核" in str(shown) and "只核到用途" not in str(shown)
    elif case == "two_sentences":
        assert note in text and note in str(shown)
    else:
        assert shown["groups"][0]["node"] == "tech:chip" and "只核到用途" in str(shown)
    if case != "broken":
        assert ready["radar"]["new"] == ready["digest"]["summary"]["kept"] == 1
    else:
        assert not ready["radar"] and not ready["digest"]["present"]


@pytest.mark.parametrize("ending", ["，", "；", "。", "、", "！", ",", ";"])
def test_public_text_ends_each_reference_before_the_next_one(ending):
    from engine_b import early_research as er

    first = "https://example.org/第一份.pdf"
    second = "https://ir.example.org/第二份.pdf"
    private = "https://nas.home.arpa/NEVER.pdf"
    source = "法說 " + first + ending
    assert early_cards.source(source) == ("法說", first)
    assert er.public_text(source + second, for_search=True)
    assert br.public_message(source + second) == source + second
    assert br.public_message(source + private) == source + "〔連結未核〕"
    assert not er.public_text(source + private, for_search=True)
    assert not er.public_text(source + "資料/內部訂單（初版）.pdf.", for_search=True)
    assert er.public_text("site:sec.gov" + ending + "請查原文", for_search=True)
    assert not er.public_text("site:nas.home.arpa" + ending + "請查原文", for_search=True)


@pytest.mark.parametrize("leaf", ["Q2(1).pdf", "report;rev=3", "download?items=1,2",
                                  "Investor's_Day.pdf", "ir?ids=ABC,+DEF", "ir?stocks=華碩,緯創"])
def test_keep_complete_inline_source_or_withhold_the_whole_link(leaf):
    from engine_b.early_research import public_text

    url = "https://example.org/" + leaf
    assert early_cards.source("年報 " + url) == ("年報", url)
    assert br.public_message("年報 " + url) == "年報 " + url
    secret = url + ("&" if "?" in leaf else "?") + "token=NEVER"
    assert br.public_message("年報 " + secret) == "年報 〔連結未核〕"
    assert not public_text(secret, for_search=True)
    assert not public_text(url + ",Documents/hidden.pdf", for_search=True)
    assert not public_text(url + ";shared/hidden.pdf", for_search=True)


@pytest.mark.parametrize("case", ["empty", "missing", "different", "duplicate", "stale", "wrong_date"])
def test_absent_search_title_can_only_use_a_verified_same_batch_input(case):
    raw = lead("a")
    run = dict(run_id="r", date=DAY)
    news = dict(lead_id="a", fact=FACT, url=URL, title=None, published_at=raw["published_at"])
    receipt = dict(run, accepted=[news])
    item = digest._lead_row(raw)
    batch = dict(run_id="r", run_date=DAY, requests=[{"leads": [item]}])
    if case == "missing":
        batch["requests"] = []
    if case == "different":
        news["title"] = "另一篇"
    if case == "duplicate":
        batch["requests"][0]["leads"].append(item)
    if case == "stale":
        item["title"] = "前一版"
    if case == "wrong_date":
        news["published_at"] = "2022-01-10"
    rc, _ = br.match({"leads": {"a": raw}}, project(raw)["rows"], DAY, run, receipt, run, batch)
    assert bool(rc) == (case == "empty")


def test_search_date_followed_by_ticker_does_not_look_like_a_local_file():
    from engine_b import early_research as er

    for search in (True, False):
        assert er.public_text("2025/11/01 查 2330.TW", for_search=search)
        assert not er.public_text("2025/11/01 查 資料/報告.pdf", for_search=search)
        assert not er.public_text("收件/2025/11/01/私人.pdf", for_search=search)
        assert not er.public_text("2025/11/01.pdf", for_search=search)


@pytest.mark.parametrize("token", ["DIRECTED://named/NEVER", "deep-dive://named/NEVER"])
def test_local_reference_is_never_a_readable_note_or_question(token):
    assert "NEVER" not in br.public_message("外部報導 " + token + "，待查")
    assert not project(lead("x", note="消息 " + token))["rows"]
    store, row, watches, period = thin_case()
    end = row["transitions"][-1]
    end["early"]["early_question"] = row["refs"]["early_question"] = token
    assert not br.project(store, period.since, period.until, watches=watches)["rows"]
    assert not early_cards.project(store, watches, {}, period)["cards"]


@pytest.mark.parametrize("url", ["https://example.org/Investor's_Day.pdf", "https://example.org/ir?ids=ABC,+DEF",
                                 "https://example.org/ir?stocks=華碩,緯創", "https://example.org/ir/Plan_(1).pdf",
                                 "https://example.org/投資人說明會（下午）.pdf"])
@pytest.mark.parametrize("wrapper", ["{}", "（{}），詳見第3頁", "{}，詳見第3頁"])
def test_full_document_address_in_directed_thin_and_frozen_reading(tmp_path, url, wrapper):
    from engine_b import lead_state
    from html import unescape
    store, row, watches, period = thin_case()
    row.update(source="directed:user", url="directed://X/REDACT")
    end = row["transitions"][-1]
    row["refs"]["trace_status"] = "partial"
    end["early"]["early_source"] = row["refs"]["early_source"] = "法說 " + wrapper.format(url)
    end["research_evidence_version"] = lead_state.research_version(row)
    packet = br.project(store, period.since, period.until, watches=watches)
    assert packet["rows"][row["lead_id"]]["source"] == url
    cards = early_cards.project(store, watches, {}, period)
    assert cards["cards"][0]["url"] == url
    if "詳見" in wrapper:
        assert "詳見第3頁" in cards["cards"][0]["source"]
    day = period.until.date()
    text = "\n".join(early_cards.brief(cards, lambda s, n: s[:n]))
    early_cards.freeze(tmp_path / "brief.md", day, text, cards)
    app = early_cards.read(tmp_path, day, text)
    assert app["cards"][0]["url"] == url
    assert f'href="{url}"' in unescape(phase10_daily.thin_html(app))


@pytest.mark.parametrize("raw", ["Investor's_Day.pdf", "ir?ids=ABC,+DEF", "ir?stocks=華碩,緯創", "投資人說明會（下午）.pdf"])
def test_rejected_radar_address_is_a_whole_field_not_a_title(raw):
    url = "https://example.org/" + "archive/" * 10 + raw
    receipt = {"rejected": [{"url": url}, {"url": url + "?token=NEVER"}]}
    lines = daily_brief.events_block(digest=None, receipt=receipt, digest_problem=None, radar_problem=None)
    content = "\n".join(lines)
    assert url in content and "NEVER" not in content and "〔連結未核〕" in content


def test_changing_dispatch_metadata_keeps_evidence_and_old_primary_is_not_retroactive():
    from engine_b import lead_state
    raw = lead("named", primary_url="https://example.org/source.pdf")
    assert not project(raw)["rows"]["named"]["link"]
    raw["transitions"][-1]["research_evidence_version"] = lead_state.research_version(raw)
    raw["refs"].update(trace_trigger_event_ref="lead:other", trace_requeued_at=NOW.isoformat(),
                       trace_trigger_watch_ref="ew_1", trace_requeue_trigger="event_watch:ew_1")
    assert project(raw)["rows"]["named"]["link"] == raw["refs"]["primary_url"]


@pytest.mark.parametrize("mode", ["date", "event", "entity_filing_signal", "related_entity_signal"])
@pytest.mark.parametrize("changed", [False, True])
def test_same_date_label_in_delivery_and_rendering(tmp_path, mode, changed):
    from copy import deepcopy
    from engine_b import event_watch, lead_state
    store, row, watches, period = thin_case()
    w = watches[0]
    if mode != "date":
        w.update(kind="entity_filing_signal" if mode == "event" else mode, entities=["co:widget"])
        if mode == "event":
            w["until"] = None
        row["refs"].update(trace_trigger_kind=w["kind"], trace_trigger_entities=w["entities"])
    end = row["transitions"][-1]
    end["research_evidence_version"] = lead_state.research_version(row)
    if changed:
        row["refs"]["primary_url"] = URL + "/new"
    packet = early_cards.project(store, watches, {}, period)
    [card] = packet["cards"]
    label = "等待到期日" if mode == "event" else "回查日"
    assert card["date_label"] == label and card["date"] == (w["until"] or w["expires"])
    if mode in event_watch.SCREENED_WAKE_KINDS:
        # 同一題可因新文件提前醒來。無新文件時，卡片上的回查日仍會叫醒原題。
        due = datetime.fromisoformat(card["date"]).date()
        previous = due - timedelta(days=1)
        def fired(day, **extra):
            return event_watch.check_watches({"watches": deepcopy(watches)}, today=day,
                                             leads={**store["leads"], **extra})
        assert not fired(previous)
        [timed] = fired(due)
        assert timed["woken_by"]["kind"] == "date" and timed["expires"] > card["date"]
        [early] = fired(previous, doc=dict(company_id="co:widget", first_seen=previous.isoformat(),
                                          triage={"decision": "go", "tier": 1}))
        assert early["woken_by"]["lead_id"] == "doc"
    text = "\n".join(early_cards.brief(packet, lambda s, n: s[:n]))
    day = period.until.date()
    early_cards.freeze(tmp_path / "brief.md", day, text, packet)
    app = early_cards.read(tmp_path, day, text)
    assert app["cards"][0]["date_label"] == label
    html = phase10_daily.thin_html(app)
    assert label in html and card["date"] in html
    if mode == "event":
        assert "原等待回查" not in html
    # 舊批沒記種類，不能從今日名冊或字串猜當時的語意。
    del card["date_label"]
    early_cards.freeze(tmp_path / "brief.md", day, text, packet)
    previous = phase10_daily.thin_html(early_cards.read(tmp_path, day, text))
    assert "原等待日期" in previous and "原等待回查" not in previous


@pytest.mark.parametrize("filename", ["投資人說明會（下午）.pdf", "投資人會議【東京】.pdf",
                                      "數字、展望(1).pdf", "次期；公開說明.pdf",
                                      "IR?stocks=台灣，韓國", "申報資料。初版.pdf", "Broker's_Day.pdf"])
def test_whole_inline_document_and_credentials_consistent(filename):
    from engine_b import early_research
    url = "https://example.org/ir/" + filename
    assert early_research.public_url(url)
    assert early_cards.source("法說 " + url) == ("法說", url)
    assert br.public_message("法說 " + url) == "法說 " + url
    assert br.public_message("法說 " + url + "?token=NEVER") == "法說 〔連結未核〕"
    assert br.public_message("法說 " + url + "?%74oken=NEVER") == "法說 〔連結未核〕"
    assert br.public_message("法說 " + url + "，https://nas.home.arpa/rejected?auth=NEVER") == "法說 " + url + "，〔連結未核〕"
    assert not early_research.public_text("核 " + url + "，NAS.home.arpa 內網", for_search=True)
    assert not early_research.public_text(url + "，收件/明細（更新）.pdf", for_search=True)


def test_public_search_does_not_bury_another_location_in_a_utf8_filename():
    from engine_b import early_research
    for url in ("https://example.org/公開（附表）.pdf", "https://example.org/公開，2026.pdf"):
        assert early_research.public_text("查詢 " + url, for_search=True)
        assert not early_research.public_text(url + "，參考 https://nas.home.arpa/a", for_search=True)
        assert not early_research.public_text(url + "，參考資料/昨天.xlsx", for_search=True)


@pytest.mark.parametrize("field", ["fact", "title", "url"])
def test_complete_radar_address_with_credential_never_reaches_readers(field, tmp_path, delivery_case, monkeypatch):
    run = dict(date=DAY, run_id="one", steps=[])
    address = "https://example.org/投資人說明會（下午）.pdf?token=NEVER"
    caveat = "，但尚未取得客戶驗收，不能視為收入。"
    message = f"供應商稱已出貨（{address}）{caveat}"
    item = {"lead_id": "ad", "url": URL, field: message}
    receipt = dict(run, accepted=[item], rejected=[{"url": address}])
    if field == "url":
        item["url"] = address
    board, store, _ = delivery_case
    board["today"] = DAY
    store["leads"].clear()
    monkeypatch.setattr(additions, "collect", lambda **_: additions.Additions(START, NOW, candidate_board=board))
    monkeypatch.setattr(heartbeat, "watch_today_counts", lambda **_: {})
    for key, data in (("daily_run", run), ("radar", receipt)):
        (tmp_path / f"{key}_{DAY}.json").write_text(json.dumps(data), encoding="utf8")
    bundle = {}
    text = daily_brief.compose_brief(now=NOW, summary="Daily", snapshot={}, heartbeat_dir=tmp_path,
                                     run_record_path=tmp_path / f"daily_run_{DAY}.json", early_out=bundle)
    sent(tmp_path, text, bundle)
    assert "〔連結未核〕" in text and "NEVER" not in text
    assert "NEVER" not in str(early_cards.read(tmp_path, DAY, text))
    reading = phase10_daily.render(tmp_path, DAY)
    assert "NEVER" not in reading
    if field == "fact":
        assert caveat in text and caveat in reading and caveat in br._headline(message)


@pytest.mark.parametrize("restricted", [False, True])
def test_parking_is_not_a_manual_research_fallback(delivery_case, restricted):
    from crons import research_delivery

    board, store, _ = delivery_case
    parked = lead("parked_a", None, trace_status="partial", source_doc="NEVER.pdf",
                  parked_reason="公告需登入 https://example.org/投資人說明會（下午）.pdf?token=NEVER，暫不引用。")
    if restricted:
        parked["refs"].update(trace_requires_user="true", trace_storage_permission="local_only")
    for item in [parked["refs"], parked["transitions"][-1]]:
        del item["research_change"]
    store["leads"] = {"parked_a": parked, "checked": lead("checked")}
    delta = additions.Additions(START, NOW, candidate_board=board)
    for full in (False, True):
        manual = "\n".join(research_delivery.collect(delta, store=store, full=full))
        assert "NEVER" not in manual and "公告需登入" not in manual
        assert manual.count("追查紀錄") == 1 and NOTE in manual
        assert "另有 1 則只有處置紀錄" in manual
        assert ("parked_a" in manual) == full
    assert set(project(parked, lead("checked"))["rows"]) == {"checked"}


def test_local_handoff_keeps_rejection_reasons_separate_without_reusing_results(delivery_case, monkeypatch):
    from copy import deepcopy
    from crons import research_delivery
    from engine_b import lead_state, leads

    board, store, _ = delivery_case
    monkeypatch.setattr(research_delivery, "coverage", lambda day: ["既有覆蓋提醒"])
    batch = store["leads"] = {}
    for key in ("updated", "status_only", "private", "old", "ready"):
        row = batch[key] = lead(key, NOTE if key == "ready" else "不能重印的舊結論", trace_status="partial")
        end = row["transitions"][-1]
        if key == "old":
            end["at"] = START.isoformat()
        if key == "private":
            row["refs"]["trace_storage_permission"] = "local_only"
        end["research_evidence_version"] = lead_state.research_version(row)
    leads.annotate_refs(store, "updated", refs={"research_change": "不能直接交付的新稿"})
    leads.annotate_refs(store, "status_only", refs={"trace_status": "original_obtained"})
    batch["old"]["title"] += "換版"
    delta = additions.Additions(START, NOW, candidate_board=board)
    original = deepcopy(store)
    local = "\n".join(research_delivery.collect(delta, store=store, full=True))
    preview = "\n".join(research_delivery.collect(delta, store=store))
    handoff = {}
    brief = "\n".join(research_delivery.collect(delta, store=store, handoff=handoff))
    assert local.splitlines()[:3] == [
        "交付待核｜版本或時間未核（2 則）｜updated、status_only",
        "交付待核｜公開條件未核（1 則）｜private",
        "既有覆蓋提醒",
    ]
    assert preview.startswith("既有覆蓋提醒") and brief.startswith("既有覆蓋提醒")
    assert "old" not in local
    assert "交付待核｜" not in preview + brief
    assert "另有 3 則已結案" in preview
    assert set(handoff["rows"]) == {"ready"}
    assert handoff["skipped"] == {"版本或時間未核": 2, "公開條件未核": 1}
    assert "不能重印" not in local + preview + brief + str(handoff)
    assert "不能直接交付" not in local + preview + brief + str(handoff)
    assert NOTE in local and store == original


def test_link_boundary_has_no_whitespace_requirement():
    from engine_b import early_research as er
    for leaf in ("(1)/日報（早上）.pdf", "表一，表二.pdf", "IR?stocks=台灣，韓國", "IR?ids=A,+B"):
        url = URL + "/" + leaf
        text = "資料（" + url + "）仍缺原件。"
        assert list(er.inline_links(text)) == [(3, url)]
        assert br.public_message(text.replace("https:", "http:")) == "資料（〔連結未核〕）仍缺原件。"
    assert br.public_message("看（http://example.org/a.pdf），尚未驗收。") == "看（〔連結未核〕），尚未驗收。"
    assert br.public_message("（公告見 http://example.org/a.pdf）仍未驗收") == "（公告見 〔連結未核〕）仍未驗收"
    assert br.public_message("見 http://example.org/a.pdf，僅 1.5%。") == "見 〔連結未核〕，僅 1.5%。"
    assert br.public_message("見 http://example.org/a.pdf，僅1.5%。") == "見 〔連結未核〕，僅1.5%。"
    assert br.public_message("看 " + URL + "/a.pdf?token=NEVER，尚未驗收。") == "看 〔連結未核〕，尚未驗收。"
    assert "NEVER" not in br.public_message("看 " + URL + "/甲，乙.pdf?token=NEVER，尚未驗收。")


@pytest.mark.parametrize("sealed", [False, True])
def test_full_manual_reading_prints_the_final_limit_and_version_status(delivery_case, sealed):
    from crons import research_delivery
    from engine_b import lead_state
    board, store, _ = delivery_case
    msg = "設備已進廠" * 59 + "，但未取得客戶驗收，不能視為收入。"
    url = URL + "/source-v1.pdf"
    row = lead("a", msg, primary_url=url, trace_status="partial")
    if sealed:
        row["transitions"][-1]["research_evidence_version"] = lead_state.research_version(row)
    store["leads"] = {"a": row}
    delta = additions.Additions(START, NOW, candidate_board=board)
    manual = "\n".join(research_delivery.collect(delta, store=store, full=True))
    assert msg in manual
    assert ("舊件未留原件版號" in manual) == (not sealed)
    assert (url in manual) == sealed


@pytest.mark.parametrize("file", [
    "法說（{url}），但尚未取得客戶驗收。",
    "法說 {url}，但尚未取得客戶驗收。",
    "尚未取得客戶驗收，詳見法說 {url}",
])
@pytest.mark.parametrize("field", ["trace_original_url", "primary_url", ""])
@pytest.mark.parametrize("state", ["partial", "original_obtained"])
def test_same_directed_source_keeps_its_caveat_in_all_reading_modes(
        file, field, state, delivery_case, tmp_path, monkeypatch):
    from crons import research_delivery
    from engine_b import event_watch, lead_state

    board, store, _ = delivery_case
    board["today"] = DAY
    test, row, watches, _ = thin_case()
    row["first_seen"] = (NOW - timedelta(hours=2)).isoformat()
    end = row["transitions"][-1]
    end["at"] = (NOW - timedelta(hours=1)).isoformat()
    watches[0].update(until="2026-12-29", expires="2027-01-27")
    row.update(source="directed:user", url="directed://XYZ/note")
    url = "https://example.org/ir?stocks=台灣，韓國" if field else "https://example.org/法說（下午）.pdf"
    row["refs"].update(trace_status=state, trace_original_date="2026-12-19")
    if field:
        row["refs"][field] = url
    row["refs"]["early_source"] = end["early"]["early_source"] = file.format(url=url)
    end["research_evidence_version"] = lead_state.research_version(row)
    store["leads"] = test["leads"]
    monkeypatch.setattr(event_watch, "load_watches", lambda **_: {"watches": watches})
    delta = additions.Additions(START, NOW, candidate_board=board)
    monkeypatch.setattr(additions, "collect", lambda **_: delta)
    monkeypatch.setattr(heartbeat, "watch_today_counts", lambda **_: {})
    bundle = {}
    text = daily_brief.compose_brief(now=NOW, summary="Daily", snapshot={}, heartbeat_dir=tmp_path,
                                     run_record_path=None, early_out=bundle)
    sent(tmp_path, text, bundle)
    frozen = early_cards.read(tmp_path, DAY, text)
    assert frozen["cards"][0]["url"] == url
    for out in (str(frozen["cards"][0]), phase10_daily.render(tmp_path, DAY),
                "\n".join(research_delivery.collect(delta, full=True))):
        assert "尚未取得客戶驗收" in out and url in out and "directed:" not in out


@pytest.mark.parametrize("suffix", ["ABC,+DEF", "台灣，韓國"])
def test_same_prefix_does_not_merge_two_separate_queries(suffix):
    link = URL + "?ids=" + suffix
    assert early_cards.source("第3頁 " + link, originals=[link[:len(URL) + 6]]) == ("第3頁", link)


def test_directed_source_label_without_embedded_url_does_not_disappear():
    from engine_b import lead_state

    store, row, watches, period = thin_case()
    row.update(source="directed:user", url="directed://XYZ/note")
    end = row["transitions"][-1]
    row["refs"].update(trace_status="original_obtained", trace_original_date="2026-12-18",
                       trace_original_url=URL)
    row["refs"]["early_source"] = end["early"]["early_source"] = "第3頁，客戶尚未驗收"
    end["research_evidence_version"] = lead_state.research_version(row)
    [card] = early_cards.project(store, watches, {}, period)["cards"]
    assert card["url"] == URL and "第3頁，客戶尚未驗收" in card["source"]


@pytest.mark.parametrize("field", ["trace_original_url", "primary_url"])
@pytest.mark.parametrize("url", [
    URL + "/ir.pdf", URL + "/ir?stocks=台灣", URL + "/ir?stocks=台灣，韓國", URL + "/ir?ids=ABC,+DEF",
])
@pytest.mark.parametrize("suffix", ["，p.3尚未取得客戶驗收。", "，尚未取得客戶驗收。", "。詳見第3頁，尚未取得客戶驗收。"])
def test_structured_document_guides_reading_before_word_boundaries(field, url, suffix):
    from engine_b import lead_state

    store, row, watches, period = thin_case()
    row.update(source="directed:user", url="directed://X/NEVER")
    end = row["transitions"][-1]
    primary = "https://example.org/ir?stocks=台灣"
    row["refs"].update(trace_original_url=primary, primary_url=URL + "/other.pdf",
                       trace_status="original_obtained", trace_original_date="2026-12-19")
    row["refs"][field] = url
    row["refs"]["early_source"] = end["early"]["early_source"] = "法說 " + url + suffix
    end["research_evidence_version"] = lead_state.research_version(row)
    verified = br.verify_early(store, watches, period.until)
    packet = br.project(store, period.since, period.until, verified=verified)
    assert packet["rows"][row["lead_id"]]["source"] == url
    assert packet["rows"][row["lead_id"]]["link"] == row["refs"]["trace_original_url"]
    [card] = early_cards.project(store, watches, {}, period, verified=verified)["cards"]
    assert card["url"] == url and "尚未取得客戶驗收" in card["source"]
    assert "NEVER" not in str(packet) + str(card)


@pytest.mark.parametrize("bounds", ["（）", "()", "【】", "「」", "《》", "〈〉", "''", '""', "<>", "“”", "『』", "[]"])
@pytest.mark.parametrize("where", ["trace_original_url", "primary_url", "canonical_url", "audio_url", "url"])
def test_closed_citation_preserves_entire_distinct_document(bounds, where):
    from engine_b import lead_state

    short = "https://example.org/ir?stocks=台灣"
    full = short + "，韓國"
    raw = f"法說{bounds[0]}{full}{bounds[1]}，p.3尚未取得客戶驗收。"
    store, row, watches, period = thin_case()
    end = row["transitions"][-1]
    if where == "url":
        row["url"] = short
    else:
        row.update(source="directed:user", url="directed://X/NEVER")
        row["refs"][where] = short
    row["refs"]["early_source"] = end["early"]["early_source"] = raw
    end["research_evidence_version"] = lead_state.research_version(row)
    verified = br.verify_early(store, watches, period.until)
    [card] = early_cards.project(store, watches, {}, period, verified=verified)["cards"]
    assert card["url"] == full
    assert card["source"] == "法說 · p.3尚未取得客戶驗收"
    [record] = br.project(store, period.since, period.until, verified=verified)["rows"].values()
    assert record["source"] == (short if where == "url" else full)
    assert record["link"] == (short if where in {"trace_original_url", "primary_url"} else "")


@pytest.mark.parametrize("bounds", ["（）", "()", "【】", "「」", "《》", "〈〉", "''", '""', "<>"])
def test_unwrapped_or_closed_with_two_different_sources_and_a_caveat(bounds):
    short = "https://example.org/ir?stocks=台灣"
    long = short + "，韓國"
    for url in (short, long):
        for source in (url, bounds[0] + url + bounds[1]):
            label, address = early_cards.source(f"法說{source}，p.3尚未取得客戶驗收。", originals=[short, long])
            assert address == url and "p.3尚未取得客戶驗收" in label


@pytest.mark.parametrize("pattern", [
    "法說（原件：{url}，p.3，尚未取得客戶驗收）",
    "法說（{url}，p.3尚未取得客戶驗收）",
    "法說（原件：{url}，p.3尚未取得客戶驗收）",
    "法說 {url}（p.3尚未取得客戶驗收）",
    "法說【原件：{url}】，p.3尚未取得客戶驗收。",
    "法說［{url}］，p.3尚未取得客戶驗收。",
    "法說「{url}，p.3尚未取得客戶驗收」",
    "法說「{url}」，p.3尚未取得客戶驗收。",
    '法說原件 "{url}"，p.3，尚未取得客戶驗收。',
    "法說（{url}，p.3，尚未取得客戶驗收），p.4，設備已進廠。",
    '法說原件 "{url}，p.3，尚未取得客戶驗收"，第4頁，設備已進廠。',
    "法說（{url}，尚未取得客戶驗收。設備已進廠。）",
    "法說（{url}，尚未取得客戶驗收，設備已進廠。）",
    '法說原件 "{url}" p.3，尚未取得客戶驗收。p.4，設備已進廠。',
    "法說（{url}，尚未取得客戶驗收） p.4，設備已進廠。",
    "法說（{url}，尚未取得客戶驗收） ，p.4，設備已進廠。",
    "法說（{url}）附註（p.3尚未取得客戶驗收）",
    "法說 {url} (p.3尚未取得客戶驗收)",
])
@pytest.mark.parametrize("leaf", ["ir.pdf", "簡報（第二版）.pdf", "ir?stocks=台灣，韓國", "ir?lang=中文",
                                  "ir?ids=ABC,DEF&lang=en", "ir(P3).pdf", "ir(P3)-v2.pdf",
                                  "ir(P3)-Q4/view", "ir?ids=ABC(P3)-DEF&lang=en",
                                  "ir?ids=ABC,P3-4", "ir?ids=ABC,P3,高力", "ir?stocks=台積電，聯發科"])
def test_reader_can_see_a_qualification_inside_or_after_citation(
        pattern, leaf, tmp_path, delivery_case, monkeypatch):
    from html.parser import HTMLParser

    from crons import research_delivery
    from engine_b import event_watch, lead_state
    from webapp.materialize import materialize_daily
    from webapp.store import StateArtifactStore

    class Reading(HTMLParser):
        def handle_data(self, data):
            words.append(data)

        def handle_starttag(self, tag, attrs):
            if tag == "a":
                links.append(dict(attrs).get("href"))

    url = "https://example.org/" + leaf
    board, store, _ = delivery_case
    board["today"] = DAY
    example, row, watches, _ = thin_case()
    row.update(first_seen=(NOW - timedelta(hours=2)).isoformat(), source="directed:user", url="directed://X/note")
    watches[0].update(until="2026-12-29", expires="2027-01-27")
    end = row["transitions"][-1]
    end["at"] = (NOW - timedelta(hours=1)).isoformat()
    original = url.partition(",DEF")[0].partition("(P3)")[0].partition(",P3")[0]
    if "台積電" in leaf:
        original = "https://example.org/report.pdf"
    row["refs"].update(trace_status="original_obtained", trace_original_date="2026-12-19", trace_original_url=original)
    row["refs"]["early_source"] = end["early"]["early_source"] = pattern.format(url=url)
    end["research_evidence_version"] = lead_state.research_version(row)
    store["leads"] = example["leads"]
    delta = additions.Additions(START, NOW, candidate_board=board)
    monkeypatch.setattr(event_watch, "load_watches", lambda **_: {"watches": watches})
    monkeypatch.setattr(additions, "collect", lambda **_: delta)
    monkeypatch.setattr(heartbeat, "watch_today_counts", lambda **_: {})
    bundle = {}
    text = daily_brief.compose_brief(now=NOW, summary="Daily", snapshot={}, heartbeat_dir=tmp_path,
                                     run_record_path=None, early_out=bundle)
    sent(tmp_path, text, bundle)
    _, ready = materialize_daily(store=StateArtifactStore(tmp_path / "state"), day=NOW.date(), heartbeat_dir=tmp_path,
                                 leads=store["leads"], decisions_path=tmp_path / "decisions", pool_path=tmp_path / "pool")
    note = ("p.3，尚未取得客戶驗收" if "p.3，" in pattern else "p.3尚未取得客戶驗收"
            if "p.3" in pattern else "尚未取得客戶驗收")
    words, links = [], []
    Reading().feed(phase10_daily.render(tmp_path, DAY))
    assert note in "".join(words) and url in links
    assert not any(note in (link or "") for link in links)
    [card] = ready["early_cards"]["cards"]
    assert note in card["source"] and card["url"] == url
    assert note in "\n".join(research_delivery.collect(delta, full=True))
    if "設備已進廠" in pattern:
        assert "設備已進廠" in card["source"] and "設備已進廠" in "".join(words)
        assert "設備已進廠" in "\n".join(research_delivery.collect(delta, full=True))


@pytest.mark.parametrize("outer", ["（原件：{}）", "（公告見 {}）", "【文件：{}】", "「原件：{}」", "(PDF {})"])
def test_distinct_query_in_citation_with_a_label(outer):
    short = "https://example.org/ir?stocks=台灣"
    longer = short + "，韓國"
    label, link = early_cards.source("法說" + outer.format(longer) + "，p.3尚未取得客戶驗收。", originals=[short])
    assert link == longer and "p.3尚未取得客戶驗收" in label


@pytest.mark.parametrize("locator", ["p.3", "第3頁", "第 3 頁", "P.23"])
@pytest.mark.parametrize("original", ["short", "long", "none"])
def test_page_inside_label_still_belongs_to_text_before_resolving_similar_queries(locator, original):
    short = "https://example.org/ir?stocks=台灣"
    longer = short + "，韓國"
    urls = {"short": [short], "long": [longer], "none": []}
    label, link = early_cards.source(f"法說（原件：{longer}，{locator}尚未取得客戶驗收）", originals=urls[original])
    assert link == longer and locator + "尚未取得客戶驗收" in label


@pytest.mark.parametrize("leaf", ["會議（第二版）.pdf", "會議，p.3.pdf", "ir?ids=ABC,+DEF"])
def test_verified_filename_can_itself_include_a_location(leaf):
    url = "https://example.org/" + leaf
    label, link = early_cards.source(f"法說（{url}，p.3尚未取得客戶驗收）", originals=[url])
    assert link == url and "p.3尚未取得客戶驗收" in label


@pytest.mark.parametrize("registered, extra", [
    ("ir?ids=ABC", ",DEF&lang=en"), ("ir?ids=ABC", ";field=DEF#p.4"),
    ("ir?ids=ABC", ",DEF%2BGH"), ("ir", "(1)?type=transcript"),
    ("ir", "（台灣）.pdf?lang=tw"), ("ir", ",extra/file?lang=zh"),
    ("ir?ids=台灣", "，韓國&lang=en"), ("ir?ids=ABC", ",DEF;lang=en#summary"),
    ("ir", "[v1]/slide.pdf"), ("ir", ";download"), ("ir", ","),
    ("ir?ids=ABC", ",p.3&lang=en"), ("ir", ";p.3/other"),
    ("ir", "(P3)-v2.pdf"), ("ir", "(P3)-Q4/view"), ("ir?ids=ABC", "(P3)-DEF&lang=en"),
])
def test_a_prefix_of_a_url_is_not_a_second_boundary(registered, extra):
    first = "https://example.org/" + registered
    actual = first + extra
    for pattern in ["原件（{}）", "原件（公告：{}）", "原件「{}」", '原件"{}"', "原件<{}>"]:
        label, link = early_cards.source("p.3尚未取得客戶驗收 " + pattern.format(actual), originals=[first])
        assert link == actual and "p.3尚未取得客戶驗收" in label
    if extra != ",":
        label, link = early_cards.source("p.3尚未取得客戶驗收 " + actual, originals=[first])
        assert link == actual and "p.3尚未取得客戶驗收" in label


@pytest.mark.parametrize("url", ["http://example.org/ir.pdf", "https://example.org/ir.pdf?token=NEVER",
                                 "https://example.org/ir(P3).pdf?token=NEVER",
                                 "https://example.org/ir(P3)-v2.pdf?token=NEVER",
                                 "http://example.org/ir?stocks=台積電，聯發科",
                                 "https://example.org/ir?token=NEVER,P3-4"])
@pytest.mark.parametrize("pattern", [
    "已出貨（原件：{}，p.3尚未取得客戶驗收）。", "已出貨（{}，p.3尚未取得客戶驗收）。",
    "已出貨 {}（p.3尚未取得客戶驗收）。", "已出貨（{}），p.3尚未取得客戶驗收。",
    "已出貨 {}，p.3尚未取得客戶驗收。", "已出貨（{}，尚未取得客戶驗收）。",
    "已出貨「{}」，p.3尚未取得客戶驗收。",
    "已出貨（原件：{}，p.3，尚未取得客戶驗收）",
    '已出貨原件 "{}"，p.3，尚未取得客戶驗收。',
    "法說（{}，p.3，尚未取得客戶驗收），p.4，設備已進廠。",
    '法說原件 "{}，p.3，尚未取得客戶驗收"，第4頁，設備已進廠。',
    '法說原件 "{}" p.3，尚未取得客戶驗收。p.4，設備已進廠。',
    "法說（{}，尚未取得客戶驗收） p.4，設備已進廠。",
])
def test_hide_the_link_only_and_keep_the_qualification_in_the_market_report(
        url, pattern, tmp_path, delivery_case, monkeypatch):
    from html.parser import HTMLParser

    from webapp.materialize import materialize_daily
    from webapp.store import StateArtifactStore

    _, store, _ = delivery_case
    _, _, files = news_copy(delivery_case, tmp_path, monkeypatch)
    message = pattern.format(url)
    files["radar"]["accepted"][0]["fact"] = store["leads"]["r"]["refs"]["radar_fact"] = message
    path = tmp_path / f"radar_{DAY}.json"
    path.write_text(json.dumps(files["radar"]), encoding="utf8")
    bundle = {}
    text = daily_brief.compose_brief(now=NOW, summary="Daily", snapshot={}, heartbeat_dir=tmp_path,
                                     run_record_path=tmp_path / f"daily_run_{DAY}.json", early_out=bundle)
    sent(tmp_path, text, bundle)
    _, ready = materialize_daily(store=StateArtifactStore(tmp_path / "state"), day=NOW.date(), heartbeat_dir=tmp_path,
                                 leads=store["leads"], decisions_path=tmp_path / "decisions", pool_path=tmp_path / "pool")
    # HTML 會跳脫引號。對照實際文字，並另外核 HTML 原始碼沒有受限參數。
    words = []

    class ReadText(HTMLParser):
        def handle_data(self, data):
            words.append(data)

    rendered = phase10_daily.render(tmp_path, DAY)
    assert url not in rendered and "NEVER" not in rendered
    ReadText().feed(rendered)
    for out in (text, ready["brief"]["markdown"], "".join(words)):
        assert url not in out and "NEVER" not in out
        assert message.replace(url, "〔連結未核〕") in out
    assert message.replace(url, "〔原文連結〕") == br._headline(message)


@pytest.mark.parametrize("leaf", [
    "ir(P3).pdf", "ir（第3頁）.pdf", "ir【p3】.pdf", "ir,P.3.pdf", "ir，第3頁簡報.pdf",
    "ir[P3]/view", "ir(P3)?lang=en", "ir(P3)#table", "ir(P3);download", "ir(第3頁).xlsx",
    "ir?ids=ABC,P3&lang=en", "ir?ids=ABC,P3+DEF", "ir?ids=ABC(P3),DEF",
    "ir(P3)-v2.pdf", "ir(P3)-Q4/view", "ir?ids=ABC(P3)-DEF&lang=en",
    "ir(P3)_2版-3.pdf", "ir(P3)暫定-2.pdf", "ir(P3)-Q4", "ir(P3)_Q4",
    "ir（第3頁）-備份/說明", "ir(P3)(P4)-v2.pdf", "ir?ids=ABC(P3)-DEF",
    "ir?ids=ABC,P3,DEF", "ir?ids=ABC,P3;DEF",
])
def test_page_like_filename_is_protected_independently_of_original_column(leaf):
    from engine_b import early_research as er

    base = "https://example.org/ir"
    url = "https://example.org/" + leaf
    note = "p.3客戶尚未驗收"
    for registered in ([], [url], [base]):
        for text in (f"2026-12-19 {note} {url}", f"法說（{url}，{note}）",
                     f"法說（原件：{url}），{note}。", f"法說 {url}（{note}）"):
            label, link = early_cards.source(text, originals=registered)
            assert link == url and note in label
            assert list(er.inline_links(text)) == [(text.index(url), url)]
    hidden = url + ("&" if "?" in url else "?") + "token=NEVER"
    message = f"已出貨（原件：{hidden}，{note}）。"
    assert br.public_message(message) == f"已出貨（原件：〔連結未核〕，{note}）。"


@pytest.mark.parametrize("wrapper", ["「{}」", "（{}）", "【原件：{}】", "'{}'", '"{}"', "<{}>"])
def test_outer_delimiter_keeps_terminal_parentheses_in_the_filename(wrapper):
    first = "https://example.org/ir"
    full = first + "（第3頁）"
    note = "尚未驗收"
    for raw in (note + wrapper.format(full), wrapper.format(full) + "，p.3" + note):
        label, link = early_cards.source(raw, originals=[first])
        assert note in label and link == full


@pytest.mark.parametrize("leaf", ["ir.pdf", "ir(P3)-v2.pdf", "ir(P3)-Q4/view",
                                  "ir?ids=ABC(P3)-DEF&lang=en", "ir?stocks=台灣，韓國"])
def test_citation_boundaries_cover_the_whole_reference_and_all_notes(leaf):
    from engine_b import early_research as er

    url = "https://example.org/" + leaf
    secret = url + ("&" if "?" in url else "?") + "token=NEVER"
    for page in ("p.3", "P.23", "第3頁", "第 3 頁", "pp.3–4"):
        for punctuation in ("", "，", "：", "。", "、", "；", ",", ":", ";", "｜", " ", "， "):
            note = page + punctuation + "尚未取得客戶驗收"
            for frame in ("（原件：{}，%s）", "「{}，%s」", " {}（%s）", " {}，%s。"):
                pattern = "法說" + frame % note
                raw = pattern.format(url)
                for registered in ([], [url], ["https://example.org/ir"]):
                    label, link = early_cards.source(raw, originals=registered)
                    assert link == url and note in label, (raw, label, link)
                assert list(er.inline_links(raw)) == [(raw.index(url), url)]
                assert br.public_message(pattern.format(secret)) == pattern.format("〔連結未核〕")


@pytest.mark.parametrize("note", ["p.3，尚未確認B/B", "p.3：R&D費用", "p.3R&D費用未定", "第3頁，缺Q&A",
                                  "p.3，尚未驗收，詳見p.4。", "p.3，進廠；p.4：仍未驗收"])
def test_the_qualification_may_include_business_terms_or_another_page(note):
    url = "https://example.org/ir(P3)-v2.pdf"
    text = "法說（原件：" + url + "，" + note + "）"
    label, link = early_cards.source(text)
    assert note in label and link == url
    assert br.public_message(text.replace(url, url + "?token=NEVER")) == text.replace(url, "〔連結未核〕")


@pytest.mark.parametrize("wrapper", ['"{}"', "'{}'", "<{}>"])
def test_explicit_quoted_address_and_credential_are_one_literal(wrapper):
    from engine_b import early_research as er

    base = "https://example.org/ir?ids=ABC"
    for extra in ("P3", "P3-4", "P3,高力", "P3，甲", "第3頁", "P.3", "p.3,高力", "P3;Q4", "pp.2–4"):
        for sep in (",", ";", ":", "，", "｜", "；"):
            url = base + sep + extra
            pattern = "法說原件 " + wrapper + "，p.3，尚未取得客戶驗收。"
            text = pattern.format(url)
            for cols in ([], [base], [url]):
                assert list(er.inline_links(text, originals=cols)) == [(text.index(url), url)]
                assert early_cards.source(text, originals=cols) == ("法說原件 · p.3，尚未取得客戶驗收", url)
            for protected in (url.replace("ids=", "token="), url.replace("https:", "http:")):
                assert br.public_message(pattern.format(protected)) == pattern.format("〔連結未核〕")


@pytest.mark.parametrize("pair", ['""', "''", "<>", "「」", "〈〉", "【】", "（）"])
@pytest.mark.parametrize("url", ["https://example.org/ir.pdf", "https://example.org/ir?ids=ABC,P3-4"])
def test_complete_citation_can_be_in_a_frame_with_the_document(pair, url):
    first, last = pair
    for cue in ("，p.3，尚未取得客戶驗收", "，p.3尚未取得客戶驗收", "，尚未取得客戶驗收"):
        for pattern in (first + "{}" + cue + last, first + "{}" + last + cue,
                        first + "{}" + last + "仍未取得客戶驗收"):
            for registered in ([], [url], [url.split(",")[0]]):
                title, link = early_cards.source(pattern.format(url), originals=registered)
                assert "未取得客戶驗收" in title and link == url
            secret = url + ("&" if "?" in url else "?") + "token=NEVER"
            assert br.public_message(pattern.format(secret)) == pattern.format("〔連結未核〕")


@pytest.mark.parametrize("pair", ['""', "''", "<>", "「」", "（）", "【】", "《》", "()", "[]"])
def test_notes_after_citation_cannot_change_its_contents(pair):
    from engine_b import early_research as er

    prefix = "https://example.org/"
    for leaf in ("ir.pdf", "ir(P3)-v2.pdf", "ir?ids=ABC,P3-4", "ir?stocks=台灣，韓國"):
        address = prefix + leaf
        restricted = address + ("&" if "?" in address else "?") + "token=NEVER,P3-4"
        for note in ("，p.3，尚未取得客戶驗收", "，第3頁尚未取得客戶驗收", "，客戶尚未驗收", ""):
            citation = "法說" + pair[0] + "{}" + note + pair[1]
            for outside in ("", "，p.4，設備已進廠。", "，第4頁設備已進廠。", "仍待確認。",
                            " ，p.4，設備已進廠。", " p.4，設備已進廠。"):
                pattern = citation + outside
                raw = pattern.format(address)
                for known in ([address], [prefix + "ir"], []):
                    title, link = early_cards.source(raw, originals=known)
                    assert link == address and note.lstrip("，") in title
                    assert outside.strip().strip("，。") in title
                    assert list(er.inline_links(raw, originals=known)) == [(raw.index(address), address)]
                assert br.public_message(pattern.format(restricted)) == pattern.format("〔連結未核〕")


@pytest.mark.parametrize("citation", ["{}", "（{}）", "（原件：{}）", '原件"{}"', "【{}】"])
def test_chinese_query_does_not_eat_the_first_condition(citation):
    base = "https://example.org/ir?lang=中文"
    for original in (base, "https://example.org/ir?stocks=台灣，韓國",
                     "https://example.org/ir?stocks=台灣，韓國，美國", "https://example.org/ir?name=台積電"):
        for note in ("，尚未取得客戶驗收。設備已進廠。", "，未驗。已到廠。", "，客戶尚未驗收，設備已進廠。",
                     "，尚未取得客戶驗收", "，尚未驗收；待回覆。", "，仍待驗收。", "，未驗；p.4，進廠。"):
            raw = "法說" + citation.format(original + note)
            title, href = early_cards.source(raw, originals=[original])
            assert href == original and note.strip("，。") in title
            assert br.public_message(raw.replace("https:", "http:")) == raw.replace(original, "〔連結未核〕")
        label, link = early_cards.source("法說" + citation.format(original + "，未驗，已進廠。"), originals=[original])
        assert link == original and "未驗，已進廠" in label
    for names in ("台灣，韓國", "台灣，韓國，美國", "台灣、韓國、日本"):
        address = "https://example.org/ir?stocks=" + names
        for known in ([], [address.split("，")[0]], [address]):
            label, url = early_cards.source("原件" + citation.format(address) + "，p.3，尚未驗收", originals=known)
            assert url == address and "尚未驗收" in label
            label, url = early_cards.source(f"法說 ({address}, p.3尚未取得客戶驗收)", originals=known)
            assert url == address and "尚未取得客戶驗收" in label


@pytest.mark.parametrize("frame", ['"{}"', "'{}'", "<{}>", "「{}」", "（{}）", "【{}】", "({})", "{}"])
def test_isolated_query_is_a_single_token_even_with_unequal_company_names(frame):
    from engine_b import early_research as er

    for names in ("台積電，聯發科", "廣達，台積電", "台灣，韓國，日本", "台灣、馬來西亞、新加坡",
                  "台積電，廣達，創意", "TSMC，聯發科", "台積電，MediaTek", "台積電部門甲，乙"):
        address = "https://example.org/ir?stocks=" + names
        for suffix in ("", " p.3，尚未取得客戶驗收。p.4，設備已進廠。", " ，p.3，尚未取得客戶驗收。"):
            pattern = "法說原件 " + frame + suffix
            raw = pattern.format(address)
            for originals in ([], [address], ["https://example.org/report.pdf"], [address.split("，")[0]],
                              [address.rsplit("，", 1)[0]]):
                assert list(er.inline_links(raw, originals=originals)) == [(raw.index(address), address)]
                label, href = early_cards.source(raw, originals=originals)
                assert href == address and suffix.strip().strip("，。") in label
            for private in (address.replace("https:", "http:"), address.replace("stocks=", "token=")):
                assert br.public_message(pattern.format(private)) == pattern.format("〔連結未核〕")
            if suffix:
                together = "法說原件" + frame + suffix
                assert early_cards.source(together.format(address))[1] == address
                assert br.public_message(together.format(address.replace("https:", "http:"))) == together.format("〔連結未核〕")


@pytest.mark.parametrize("pair", ['""', "''", "<>", "「」", "（）", "【】", "《》", "()", "[]"])
def test_only_the_inside_of_a_citation_can_determine_its_fields(pair):
    from engine_b import early_research as er

    prefix = "https://example.org/ir?"
    for param in ("lang=中文", "name=台積電", "stocks=廣達，聯發科", "stocks=台積電，廣達，設備"):
        url = prefix + param
        for note in ("，尚未取得客戶驗收", "，客戶尚未驗收", "，p.3，尚未取得客戶驗收", ""):
            for title in ("法說", "法說原件 ", "法說原件"):
                citation = title + pair[0] + "{}" + note + pair[1]
                for outside in ("", "，p.4，設備已進廠。", " ，p.4，設備已進廠。", " p.4，設備已進廠。"):
                    pattern = citation + outside
                    for known in ([url], [], ["https://example.org/report.pdf"]):
                        raw = pattern.format(url)
                        assert list(er.inline_links(raw, originals=known)) == [(raw.index(url), url)]
                        label, link = early_cards.source(raw, originals=known)
                        assert link == url and note.lstrip("，") in label
                    assert br.public_message(pattern.format(url.replace("https:", "http:"))) == pattern.format("〔連結未核〕")


def test_structured_source_uses_its_own_two_fields_before_legacy_inline_recovery(monkeypatch):
    from engine_b import early_research as er

    def mixed(*args, **kwargs):
        raise AssertionError("已分欄的引文不應由舊文推測網址")

    monkeypatch.setattr(er, "_inline_address", mixed)
    title = "2026-12-21 p.3，設備進廠，客戶尚未驗收"
    original = "https://example.org/ir.pdf"
    for document in (original, "https://example.org/other?q=notes#p2", "https://example.org/另一份文件.pdf"):
        assert early_cards.source(title + " " + document, originals=[original]) == (title, document)
    names = "https://example.org/ir?names=台積電，聯發科，東京"
    assert early_cards.source(title + " " + names, originals=[names]) == (title, names)


@pytest.mark.parametrize("leaf", ["ir?notice=123", "ir?stocks=台灣，韓國", "ir?lang=中文"])
def test_message_cannot_turn_the_first_condition_into_a_query_value(leaf):
    address = "https://example.org/" + leaf
    note = "，客戶未簽收，不能視為收入。"
    for raw in (address + note, "來源 " + address + note, "來源「" + address + note + "」 ，p.4"):
        text, href = early_cards.source(raw)
        assert href == address and "客戶未簽收" in text and "不能視為收入" in text
        assert br.public_message(raw.replace(address, address + "&token=NEVER")) == raw.replace(address, "〔連結未核〕")


def test_separate_source_respects_every_existing_citation_boundary():
    from engine_b import early_research as er

    url = "https://example.org/report.pdf"
    for opening, closing in er._OUTER_PAIRS.items():
        source = "法說" + opening + "原件 " + url + closing + "尚未取得客戶驗收"
        assert er._separate_source(source, [url]) is None
        if opening != closing:
            label, link = early_cards.source(source, originals=[url])
            assert "尚未取得客戶驗收" in label and link == url
            assert br.public_message(source.replace(url, url + "?token=NEVER")) == source.replace(url, "〔連結未核〕")


def test_clean_display_cannot_join_another_title():
    title = "設備完工\n但是沒有客戶公告。@public https://example.org/news/1"
    raw = dict(lead("r"), title=title)
    store = {"leads": {"r": raw}}
    run = dict(date=DAY, run_id="one")
    other = title.replace("/1", "/2")
    assert br._headline(title) == br._headline(other) and "沒有客戶公告" in br._headline(title)
    for text in (title, other):
        impact = dict(run, rows=[dict(lead_id="r", title=text, nodes_named=["tech:chip"])])
        for bound in ({}, project(raw)["rows"]):
            view = br.market_snapshot(DAY, run, None, None, impact, bound, store=store, until=NOW)
            frozen = br.read_market(dict(market=view, run_id="one"), DAY)["impact"]["rows"][0]["title"]
            if text != title:
                assert "標題未核" in frozen
            elif bound:
                assert NOTE in frozen
            else:
                assert "原訊待核" in frozen and "沒有客戶公告" in frozen
            assert "https://" not in frozen and "@public" not in frozen

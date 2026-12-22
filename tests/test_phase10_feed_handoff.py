"""同一官網的取文與本機交接。新舊批次、原件和原題權限分開驗。"""
from copy import deepcopy
from datetime import datetime
import json

import pytest

from crons import brief_research as br
from engine_b import lead_state as state, research_handoff as rh, semantic_prescreen as sp
from tests.test_phase10_brief_research import NOW, lead, project
from tests.test_phase10_capacity import KEY, sample, seal

FEED = dict(source="sivers:press", source_class="primary", company_id="co:sivers_semiconductors",
            url="https://www.sivers-semiconductors.com/?feed=rss2&post_type=press")
DOC = dict(FEED, lead_id=KEY, url="https://www.sivers-semiconductors.com/press/agm/",
           title="Nomination Committee", published_at="Thu, 20 Aug 2020 05:00:00 +0000",
           first_seen="2020-08-21T06:33:00+08:00")


def registry(path, *feeds):
    path.write_text(json.dumps({"feeds": list(feeds)}), encoding="utf-8")


def prepare(monkeypatch, folder, *, row=None, feeds=(FEED,), origin=False):
    _, watches, rows, _ = sample(monkeypatch, folder / "initial")
    watches[0].pop("judgments")
    source = folder / "harvest_config.json"
    registry(source, *feeds)
    monkeypatch.setattr(sp, "HARVEST_CONFIG", source)
    rows[KEY] = dict(DOC if row is None else row)
    if origin:
        rows["old"] = dict(DOC, lead_id="old")
        watches[1]["wake_lead"] = "old"
    calls = []
    batch = sp.prepare({}, rows, run_id="compare", text_dir=folder,
                       fetcher=lambda r: lambda: calls.append(r["lead_id"]) or "一二三四五六七八九十")
    assert calls == [KEY]
    stamp = datetime.fromisoformat(batch["handoff"]["at"])
    batch["run_date"] = stamp.astimezone(rh.TPE).date().isoformat()
    return batch, watches, rows, stamp, source


def inspect(data, folder):
    b, w, rows, stamp, _ = data
    before = deepcopy(data)
    result = rh.reconcile(b, w, rows, directory=folder, now=stamp)
    assert before == data
    assert sum(result["counts"].values()) == 2
    assert result["receipts"] == {"absent": 2}
    return result["counts"]


def test_primary_press_document_joins_only_existing_local_questions(monkeypatch, tmp_path):
    data = prepare(monkeypatch, tmp_path, origin=True)
    assert sp.fetcher_for(DOC)
    assert not state.public_original(DOC) and state.history_local_only(DOC)
    assert inspect(data, tmp_path) == {"仍在原等待": 1, "原題限制待核": 1}
    assert not state.public_original(DOC) and state.history_local_only(DOC)


@pytest.mark.parametrize("before", [True, False])
@pytest.mark.parametrize("change", [
    {"source": "sivers:other"}, {"company_id": "co:other"}, {"source_class": "secondary"},
    {"url": "https://www.sivers-semiconductors.com.evil.example.org/press/agm/"},
    {"url": "http://www.sivers-semiconductors.com/press/agm/"},
    {"url": DOC["url"] + "?token=NEVER"}, {"url": DOC["url"] + "replacement/"},
    {"refs": {"trace_storage_permission": "local_only"}}, {"refs": {"trace_requires_user": "true"}},
    {"refs": {"trace_gap": "restricted"}}, {"refs": {"trace_user_document": "private"}},
    {"refs": {"storage_permission": "local_only"}}, {"refs": {"trace_requires_user": "false",
                                                           "trace_access_method": "signed_in"}},
])
def test_document_restriction_or_replacement_at_either_end(monkeypatch, tmp_path, before, change):
    original = dict(DOC, **change) if before else DOC
    data = prepare(monkeypatch, tmp_path, row=original)
    if not before:
        assert inspect(data, tmp_path) == {"仍在原等待": 2}
    data[2][KEY] = dict(DOC) if before else dict(DOC, **change)
    assert "仍在原等待" not in inspect(data, tmp_path)


@pytest.mark.parametrize("before", [True, False])
@pytest.mark.parametrize("feeds", [
    (), (FEED, FEED), (dict(FEED, company_id="co:other"),), (dict(FEED, company_id=None),),
    (dict(FEED, url="https://elsewhere.example.org/news"),), (dict(FEED, source_class="secondary"),),
    (dict(FEED, url=FEED["url"] + "&changed=true"),), (dict(FEED, url=FEED["url"].replace("https:", "http:")),),
])
def test_feed_must_be_unique_stable_and_primary_at_both_ends(monkeypatch, tmp_path, before, feeds):
    data = prepare(monkeypatch, tmp_path, feeds=feeds if before else (FEED,))
    if not before:
        assert inspect(data, tmp_path) == {"仍在原等待": 2}
    registry(data[4], *((FEED,) if before else feeds))
    assert "仍在原等待" not in inspect(data, tmp_path)


@pytest.mark.parametrize("case", ["old", "body", "new_title", "broken", "other_id", "gap"])
def test_no_retroactive_verified_documents_or_partial_handoff(monkeypatch, tmp_path, case):
    data = prepare(monkeypatch, tmp_path)
    batch, _, rows, _, source = data
    assert inspect(data, tmp_path) == {"仍在原等待": 2}
    if case == "old":
        batch["handoff"]["sources"][KEY] = rh._source(DOC)
        seal(batch)
    elif case == "body":
        (tmp_path / f"{KEY}.txt").write_text("換稿", encoding="utf8")
    elif case == "new_title":
        rows[KEY]["title"] += "，補充"
    elif case == "other_id":
        rows[KEY]["lead_id"] = "other"
    elif case == "broken":
        source.write_text("{", encoding="utf8")
    else:
        batch["items"].pop()
        seal(batch)
        assert inspect(data, tmp_path) == {"仍在原等待": 1, "分段缺漏": 1}
        return
    assert "仍在原等待" not in inspect(data, tmp_path)


@pytest.mark.parametrize("when", ["Sun, 20 Dec 2026 23:20:00 +0000", "Sun, 20 Dec 2026 23:20:00 GMT",
                                  "Mon, 21 Dec 2026 07:20:00 +0800", "Sun, 20 Dec 2026 18:20:00 -0500"])
def test_rss_instant_uses_the_same_cutoff_and_calendar_as_equivalent_iso(when):
    row = lead("news")
    row.update(source=DOC["source"], published_at=when)
    assert state.published_by(when, NOW)
    assert not state.published_by(when, NOW.replace(second=0, minute=19))
    packet = project(row)
    assert packet["rows"]["news"]["published"] == when
    assert br._date(when) == ("2026-12-21" if when.endswith("+0800") else "2026-12-20")
    assert br._date(when) == br._date({"GMT": "2026-12-20T23:20:00Z", "+0000": "2026-12-20T23:20:00Z",
                                     "+0800": NOW.isoformat(), "-0500": "2026-12-20T18:20:00-05:00"}[when.split()[-1]])


@pytest.mark.parametrize("when", [
    "Sun, 20 Dec 2026 23:20:01 +0000", "Sun, 20 Dec 2026 23:20:00", "Sun, 20 Dec 2026 23:20:00 XYZ",
    "Sun, 20 Dec 2026 23:20:00 -0000", "Sun, 20 Dec 2026 23:20:00 +0060",
    "Sun, 20 Dec 2026 23:20:00 GMT extra", "Wed, 20 Dec 2026 23:20:00 +0000",
    "Wed, 31 Feb 2026 00:00:00 +0000", "2026-12-20T00:00:00", "2026-12-20?23:20:00",
])
def test_ambiguous_or_later_than_check_is_not_evidence(when):
    assert not state.published_by(when, NOW)
    row = dict(lead("news"), published_at=when)
    assert not project(row)["rows"]


@pytest.mark.parametrize("field, value", [
    ("first_seen", None), ("first_seen", "2025-01-01T00:00:00"),
    ("first_seen", "2999-01-01T00:00:00+00:00"), ("published_at", "2999-01-01T00:00:00Z"),
    ("published_at", "Sat, 31 Feb 2026 13:00:00 +0800"),
])
def test_feed_article_must_be_known_at_capture(monkeypatch, tmp_path, field, value):
    data = prepare(monkeypatch, tmp_path, row=dict(DOC, **{field: value}))
    assert inspect(data, tmp_path) == {"限制或原件待核": 2}


def test_replaying_prior_feed_does_not_claim_a_change_to_original(monkeypatch, tmp_path):
    data = prepare(monkeypatch, tmp_path)
    b = data[0]
    # 以前的收據有題目和文件，但沒有登記者和來源網址的當時核對。
    b["handoff"]["sources"][KEY] = rh._source(DOC)
    seal(b)
    assert inspect(data, tmp_path) == {"限制或原件待核": 2}


def test_rss_freeze_and_read_preserve_the_three_times():
    when = "Thu, 20 Aug 2026 05:00:00 +0000"
    row = dict(lead("news"), published_at=when, first_seen="2026-08-20T22:33:00+00:00")
    data = project(row)
    data.update(shown=[])
    [[item]] = br.reading(data, NOW.date(), "", None)
    assert (item["published"], item["received"], item["checked"]) == ("2026-08-20", "08/21 06:33", "12/21 07:20")
    data["rows"]["news"]["published"] = "Mon, 21 Dec 2026 08:00:00 +0800"
    with pytest.raises(ValueError):
        br.reading(data, NOW.date(), "", None)

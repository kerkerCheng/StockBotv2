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
    # 合讀的正例一定要走實際官網取文分支。其餘來源以任意替身驗證不可補簽。
    monkeypatch.setattr(sp, "fetch_page_text", lambda url: calls.append(url) or "一二三四五六七八九十")
    batch = sp.prepare({}, rows, run_id="compare", text_dir=folder,
                       fetcher=lambda r: sp.fetcher_for(r) or (lambda: "摘要"))
    assert len(calls) <= 1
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


def page_batch(monkeypatch, folder, feeds, *, change=None):
    _, watches, rows, _ = sample(monkeypatch, folder / "base")
    watches[0].pop("judgments")
    rows[KEY] = dict(DOC, raw_text="只有摘要，請見完整公告。", **(change or {}))
    config = folder / "config.json"
    registry(config, *feeds)
    monkeypatch.setattr(sp, "HARVEST_CONFIG", config)
    calls = []
    monkeypatch.setattr(sp, "fetch_page_text", lambda url: calls.append(url) or "完整公告內文，已撤回認證。")

    def run(name):
        batch = sp.prepare({}, rows, run_id=name, text_dir=folder)
        at = datetime.fromisoformat(batch["handoff"]["at"])
        batch["run_date"] = at.astimezone(rh.TPE).date().isoformat()
        return batch, watches, rows, at, config

    return run, calls


def current_conditions(monkeypatch, folder, data):
    from engine_b import leads

    batch, watches, rows, at, _ = data
    day = batch["run_date"]
    monkeypatch.setattr(rh.ew, "load_watches", lambda **_: {"watches": watches})
    monkeypatch.setattr(leads, "load", lambda: {"leads": rows})
    record = dict(date=day, run_id=batch["run_id"], status="completed", started_at=at.isoformat(),
                  writer_lock={"released_at": at.isoformat()}, finished_at=at.isoformat(),
                  steps=[{"key": k, "status": "ok"} for k in ("10a_prescreen_prepare",
                         "10b_integrity_after_prescreen", "17_finalize")])
    folder.mkdir(exist_ok=True)
    for key, value in (("prescreen_batch", batch), ("daily_run", record)):
        (folder / f"{key}_{day}.json").write_text(json.dumps(value), encoding="utf-8")
    return rh.current(day, folder, document=KEY)["conditions"]


@pytest.mark.parametrize("feeds", [(), (FEED, FEED), (dict(FEED, source_class="secondary"),)])
def test_repaired_registration_cannot_promote_cached_summary(monkeypatch, tmp_path, feeds):
    directory = tmp_path / "semantic_text"
    run, calls = page_batch(monkeypatch, directory, feeds)
    first = run("without_registration")
    assert not calls and "只有摘要" in sp.read_batch_text(first[0]["items"][0])
    assert not current_conditions(monkeypatch, tmp_path / "heartbeat", first)
    registry(first[4], FEED)
    second = run("registered")
    assert calls == [DOC["url"]] and second[0]["counts"]["reused_text"] == 0
    assert "已撤回認證" in sp.read_batch_text(second[0]["items"][0])
    assert inspect(second, directory) == {"仍在原等待": 2}
    assert len(current_conditions(monkeypatch, tmp_path / "heartbeat", second)) == 2
    assert not current_conditions(monkeypatch, tmp_path / "heartbeat", first)
    third = run("same_document")
    assert calls == [DOC["url"]] and third[0]["counts"]["reused_text"] == 1
    assert inspect(third, directory) == {"仍在原等待": 2}


@pytest.mark.parametrize("cause", ["unchanged", "url", "feed", "company", "changed", "missing", "old", "restricted"])
def test_reuse_requires_same_page_and_record(monkeypatch, tmp_path, cause):
    run, calls = page_batch(monkeypatch, tmp_path, (FEED,))
    first = run("one")
    assert inspect(first, tmp_path) == {"仍在原等待": 2}
    doc = first[2][KEY]
    meta = tmp_path / f"{KEY}.json"
    if cause == "url":
        doc["url"] += "amended/"
    elif cause == "feed":
        registry(first[4], dict(FEED, url=FEED["url"] + "&other=1"))
    elif cause == "company":
        doc["company_id"] = "co:other"
    elif cause == "changed":
        doc["content_updated_at"] = "2025-11-24T03:33:00+00:00"
    elif cause == "missing":
        meta.unlink()
    elif cause == "old":
        old = json.loads(meta.read_text("utf-8"))
        old.pop("primary_page", None)
        meta.write_text(json.dumps(old), encoding="utf-8")
    elif cause == "restricted":
        doc["refs"] = {"trace_storage_permission": "local_only"}
    if cause != "unchanged":
        assert "仍在原等待" not in inspect(first, tmp_path)
    second = run("two")
    assert second[0]["counts"]["reused_text"] == int(cause == "unchanged")
    assert len(calls) == (1 if cause in {"unchanged", "restricted"} else 2)
    if cause == "restricted":
        assert second[0]["counts"]["no_fetcher"] == 2
    if cause in {"company", "restricted"}:
        assert "仍在原等待" not in inspect(second, tmp_path)
    else:
        assert inspect(second, tmp_path) == {"仍在原等待": 2}


@pytest.mark.parametrize("mode", ["failure", "budget"])
def test_cannot_fall_back_to_summary_when_full_page_is_unavailable(monkeypatch, tmp_path, mode):
    run, _ = page_batch(monkeypatch, tmp_path, ())
    first = run("without_registration")
    registry(first[4], FEED)
    if mode == "failure":
        monkeypatch.setattr(sp, "fetch_page_text", lambda url: None)
    else:
        monkeypatch.setattr(sp.ew, "load_config", lambda: dict(prescreen_segment_chars=5,
                            prescreen_segment_overlap_chars=1, prescreen_fetch_minutes=0))
    second = run("two")
    assert not second[0]["items"] and second[0]["counts"]["reused_text"] == 0
    assert second[0]["counts"]["no_text" if mode == "failure" else "fetch_time_limit"] == 2
    assert inspect(second, tmp_path) == {"未取文": 2}


@pytest.mark.parametrize("updated", ["2099-01-01T00:00:00+00:00", "invalid", "2019-01-01T00:00:00Z",
                                     "2026-01-01T00:00:00", "2026-01-01"])
def test_cannot_hand_off_unverified_update_time(monkeypatch, tmp_path, updated):
    run, _ = page_batch(monkeypatch, tmp_path, (FEED,), change={"content_updated_at": updated})
    assert inspect(run("one"), tmp_path) == {"限制或原件待核": 2}


def test_unproven_path_cannot_be_signed_by_later_identical_page(monkeypatch, tmp_path):
    run, _ = page_batch(monkeypatch, tmp_path, (FEED,))
    rows = {KEY: dict(DOC, raw_text="只有摘要，請見完整公告。")}
    unproven = sp.prepare({}, rows, run_id="other", text_dir=tmp_path,
                          fetcher=lambda _: lambda: "完整公告內文，已撤回認證。")
    at = datetime.fromisoformat(unproven["handoff"]["at"])
    unproven["run_date"] = at.astimezone(rh.TPE).date().isoformat()
    later = run("real")
    assert inspect(later, tmp_path) == {"仍在原等待": 2}
    assert unproven["items"][0]["text_sha256"] == later[0]["items"][0]["text_sha256"]
    assert "仍在原等待" not in inspect((unproven, later[1], rows, at, later[4]), tmp_path)


@pytest.mark.parametrize("change", [{"url": DOC["url"] + "?token=NEVER"},
                                    {"refs": {"trace_storage_permission": "local_only"}},
                                    {"refs": {"trace_requires_user": "true"}}])
def test_unverified_old_cache_does_not_expand_requests(monkeypatch, tmp_path, change):
    run, calls = page_batch(monkeypatch, tmp_path, (FEED,), change=change)
    batch = run("one")[0]
    assert not calls and batch["counts"]["no_fetcher"] == 2


def test_same_host_redirect_does_not_verify_another_page():
    class Other:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def geturl(self):
            return FEED["url"]

    with pytest.raises(ValueError, match="不同原件"):
        sp.fetch_page_text(DOC["url"], opener=lambda *a, **kw: Other())


@pytest.mark.parametrize("feeds", [(), (FEED, FEED)])
def test_unstamped_batch_cannot_borrow_new_proof_for_identical_text(monkeypatch, tmp_path, feeds):
    # 模擬登記恢復後，上一個開發版只有登記核對、卻重用舊摘要的那一批。
    directory = tmp_path / "semantic_text"
    run, calls = page_batch(monkeypatch, directory, feeds)
    initial = run("initial")
    assert not calls
    registry(initial[4], FEED)
    batch, watches, rows, at, _ = initial
    old = deepcopy(batch)
    old["run_id"] = "registration_only"
    source, valid = rh._document(rows[KEY], sp.primary_page_feeds(), at)
    assert valid and source != old["handoff"]["sources"][KEY]
    old["handoff"]["sources"][KEY] = source
    old["handoff"].pop("pages", None)
    seal(old)
    data = old, watches, rows, at, initial[4]
    assert not current_conditions(monkeypatch, tmp_path / "heartbeat", data)
    fixed = deepcopy(data)
    monkeypatch.setattr(sp, "fetch_page_text", lambda _: rows[KEY]["raw_text"])
    newer = run("real")
    assert newer[0]["items"][0]["text_sha256"] == old["items"][0]["text_sha256"]
    assert len(current_conditions(monkeypatch, tmp_path / "heartbeat", newer)) == 2
    for previous in (initial, data):
        assert not current_conditions(monkeypatch, tmp_path / "heartbeat", previous)
    assert fixed == data


def test_fetch_evidence_is_bound_to_the_batch_not_only_to_its_text(monkeypatch, tmp_path):
    run, calls = page_batch(monkeypatch, tmp_path, (FEED,))
    one = run("one")
    assert inspect(one, tmp_path) == {"仍在原等待": 2}
    unchanged = run("cache_hit")
    assert inspect(unchanged, tmp_path) == {"仍在原等待": 2}
    assert len(calls) == 1
    # 在同一網址重取，故意讓內容完全相同。新的取得收據不能代替舊的。
    (tmp_path / f"{KEY}.json").unlink()
    replaced = run("replaced")
    assert len(calls) == 2
    assert inspect(replaced, tmp_path) == {"仍在原等待": 2}
    assert replaced[0]["items"][0]["text_sha256"] == one[0]["items"][0]["text_sha256"]
    for earlier in (one, unchanged):
        assert inspect(earlier, tmp_path) == {"原文版本未核": 2}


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

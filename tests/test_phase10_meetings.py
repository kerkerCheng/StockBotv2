from datetime import datetime, timedelta

import pytest

from engine_b import coverage_review as coverage
from engine_b.discovery import TPE

NOW = datetime(2026, 12, 22, 5, tzinfo=TPE)
SLIDES = "https://mopsov.twse.com.tw/nas/STR/316720261221M001.pdf"


def sample():
    row = dict(lead_id="notice", title="受邀參加凱基證券活動", source="mops:3167.TW",
               company_id="co:ta_liang_technology", first_seen="2026-12-17T05:00:00+08:00",
               status="triaged_no_go", url="https://openapi.twse.com.tw/notice",
               raw_text="事實發生日：115/12/16\n1.召開法人說明會之日期：115/12/20～115/12/21\r\n")
    doc = dict(lead_id="slides", source="official:3167.TW", first_seen=NOW.isoformat(),
               url=SLIDES, title="法說簡報", status="parked",
               refs={"trace_requires_user": "false", "trace_status": "original_obtained"})
    return {"leads": {"notice": row, "slides": doc}}, row, doc


def meetings(store, now=NOW):
    return [r for r in coverage.tasks(store, now)[0]["跨題"] if r.get("meeting")]


def test_wait_for_last_day_and_verify_original_and_current_identity():
    store, row, doc = sample()
    assert not meetings(store, NOW - timedelta(hours=6))
    task, = meetings(store)
    assert task["meeting"] == "2026-12-21" and "3167.TW" in task["question"]
    assert coverage.allocate(coverage.tasks(store, NOW)[0], [], [], room=0, day=NOW.date()) == ([], [], [])
    def answer(result="承接", url=SLIDES):
        coverage.record(store, "notice", f"{task['token']}｜{result}｜{url}｜第十三頁｜對照上次簡報並無新增｜slides", now=NOW)
    with pytest.raises(ValueError):
        answer("無新增", row["url"])
    for bad in [row["url"], SLIDES.replace("3167", "3131")]:
        doc["url"] = bad
        with pytest.raises(ValueError):
            answer(url=bad)
    doc["url"] = SLIDES
    refs = doc.pop("refs")
    with pytest.raises(ValueError):
        answer()
    doc["refs"] = refs
    refs["trace_original_url"] = SLIDES.replace("3167", "3131")
    with pytest.raises(ValueError):
        answer()
    refs["trace_original_url"] = SLIDES
    answer()
    assert row["status"] == "triaged_no_go"
    assert not meetings(store)
    assert [r["lead_id"] for r in coverage.tasks(store, NOW)[0]["跨題"]] == ["slides"]
    doc["company_id"] = "co:other"
    assert meetings(store)
    with pytest.raises(ValueError):
        answer()


@pytest.mark.parametrize("provider", ["official", "mops"])
def test_notice_document_and_original_must_identify_one_issuer(provider):
    store, row, doc = sample()
    doc["refs"]["trace_original_url"] = SLIDES
    task, = meetings(store)
    def answer():
        coverage.record(store, "notice", f"{task['token']}｜承接｜{SLIDES}｜第十三頁｜同版對照｜slides", now=NOW)
    doc["source"] = provider + ":3131.TWO"
    with pytest.raises(ValueError):
        answer()
    assert meetings(store)
    doc["source"] = provider + ":3167.TW"
    answer()
    assert not meetings(store)
    doc["source"] = provider + ":3131.TWO"
    assert meetings(store)
    row["url"] += "?co_id=3131"
    assert coverage.tasks(store, NOW)[1]["meeting_unverified"] == 1


def test_same_work_is_available_in_morning_when_no_extra_slots():
    store, row, doc = sample()
    cid = row["company_id"]
    task, = meetings(store)
    assert not coverage.meetings_for_focus(store, NOW, {"co:other"})
    item, = coverage.meetings_for_focus(store, NOW, {cid})[cid]
    assert item == {k: task[k] for k in ("lead_id", "meeting", "token")}
    url = "https://example.org/company/investors.pdf"
    doc["url"] = doc["refs"]["trace_original_url"] = url
    def answer():
        coverage.record(store, "notice", f"{item['token']}｜承接｜{url}｜第十二頁｜與上次版本相同｜slides", now=NOW)
    doc["source"] = "official:3131.TWO"
    with pytest.raises(ValueError):
        answer()
    doc["source"] = "official:3167.TW"
    answer()
    assert not coverage.meetings_for_focus(store, NOW, {cid})
    doc["refs"]["trace_original_url"] = "https://example.org/wrong"
    assert coverage.meetings_for_focus(store, NOW, {cid})[cid]


def test_late_arrival_retries_and_restrictions():
    store, row, _ = sample()
    row["first_seen"] = NOW.isoformat()
    task, = meetings(store)
    coverage.record(store, "notice", f"{task['token']}｜受阻｜{row['url']}｜公告首段｜未發現簡報｜明日再查", now=NOW)
    assert not meetings(store)
    tomorrow = NOW + timedelta(days=1)
    assert meetings(store, tomorrow)
    row["refs"] = {"trace_requires_user": "true"}
    assert not meetings(store, tomorrow)


def test_bad_meeting_or_issuer_visible():
    store, row, _ = sample()
    row["company_id"] = "co:other"
    assert coverage.tasks(store, NOW)[1]["meeting_unverified"] == 1
    row["raw_text"] = "召開法人說明會之日期：115/02/30"
    assert coverage.tasks(store, NOW)[1]["meeting_unverified"] == 1


def test_rotate_even_one_slot_without_taking_earlier_assignments():
    docs = [dict(lead_id=str(i), meeting=i < 2) for i in range(4)]
    groups = {"轉述": [], "跨題": docs}
    assert {coverage.select(groups, 1, history=False, day=NOW.date()+timedelta(days=n))[0]["lead_id"]
            for n in range(8)} == {"0", "1", "2", "3"}
    assert len(coverage.allocate(groups, [], docs, room=3, day=NOW.date())[1]) == 2
    assert len(coverage.allocate(groups, [], [], room=3, day=NOW.date())[1]) == 3

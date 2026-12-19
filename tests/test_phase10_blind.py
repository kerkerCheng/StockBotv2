from datetime import date, timedelta
import json

import pytest

from scripts import phase10_blind as b


DAY = date(2026, 10, 8)
AT = "2026-10-08T04:00:00+08:00"
END = b.stamp("2026-12-19T06:00:00+08:00")


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf8")


def batch(root, day=DAY, **over):
    folder = root / "library/private/heartbeat"
    key = "06_triage_batch"
    write(folder / f"daily_run_{day}.json", dict(run_id="b", date=str(day),
          started_at=f"{day}T03:00:00+08:00", finished_at=f"{day}T08:00:00+08:00",
          steps=[dict(key=key, status="ok")]))
    row = dict(lead_id="x", status="pending", first_seen=AT, published_at="2026-10-01",
               refs={"radar_fact": "機器人實驗室", "parked_reason": "未來"}, company_id="co:a")
    write(folder / f"triage_batch_{day}.json", dict(dict(
          schema="daily-capture-v1", run_id="b", run_date=str(day), step=key,
          captured_at=f"{day}T05:00:00+08:00", exit=0, payload=[row]), **over))
    return folder, row


def test_freeze_has_no_later_fields_or_repeats(tmp_path):
    folder, _ = batch(tmp_path)
    batch(tmp_path, DAY + timedelta(days=1))
    panel = b.freeze(folder, DAY, DAY + timedelta(days=1))
    assert panel["counts"] == {"input": 2, "repeat": 1, "panel": 1}
    assert panel["rows"][0]["text"] == "機器人實驗室"
    assert "未來" not in str(panel) and "co:a" not in str(panel)
    assert panel["rows"][0]["first_seen"] != panel["rows"][0]["published_at"]


@pytest.mark.parametrize("changes", [dict(run_id="x"), dict(captured_at="2026-10-08"),
                                      dict(exit=1), dict(captured_at="2026-10-08T16:00:00Z")])
def test_bad_batch(tmp_path, changes):
    folder, _ = batch(tmp_path, **changes)
    with pytest.raises(ValueError):
        b.freeze(folder, DAY, DAY)


def test_conflict_and_no_text(tmp_path):
    folder, row = batch(tmp_path)
    batch(tmp_path, payload=[dict(row, published_at="2026-10-07T22:00:00Z"),
                             dict(row, lead_id="y", refs={}, published_at=None)])
    v = b.freeze(folder, DAY, DAY)
    assert not v["rows"] and v["counts"]["publication_conflict"] == v["counts"]["no_text"] == 1
    batch(tmp_path, payload=[row, row])
    with pytest.raises(ValueError):
        b.freeze(folder, DAY, DAY)


def test_locked_reveal_separates_proposal_actual_and_missed(tmp_path):
    folder, row = batch(tmp_path)
    panel = b.freeze(folder, DAY, DAY)
    call = dict(key=panel["rows"][0]["key"], label="追問", subject="機器人",
                excerpt="實驗室", question="付費？", disproof="只展示")
    ballot = dict(panel=b.digest(panel), calls=[call])
    write(folder / f"triage_{DAY}.json", dict(run_id="stale", run_date=str(DAY),
          items=[dict(lead_id="x", decision="go")]))
    live = dict(row, triage_history=[dict(triage=dict(decided_at="2026-10-08T06:00:00+08:00",
                                                    decision="no_go"))],
                triage=dict(decided_at="2026-12-20T01:00:00Z", decision="go"),
                transitions=[dict(at="2026-12-20T02:00:00Z", to="parked")])
    write(tmp_path / "library/leads/pending_leads.json", {"leads": {"x": live}})
    with pytest.raises(ValueError, match="敘事目錄缺失"):
        b.reveal(tmp_path, panel, ballot, b.digest(ballot), END)
    write(tmp_path / "library/private/alpha/briefs/other.jsonl", {"company_id": "co:other"})
    c = b.reveal(tmp_path, panel, ballot, b.digest(ballot), END)["cases"][0]
    assert c["proposed"] is None and c["trace"]["choices"][0][1] == "no_go"
    assert not c["trace"]["steps"] and len(c["trace"]["choices"]) == 1
    assert c["companies"]["co:a"]["at_intake"] is None
    with pytest.raises(ValueError):
        b.reveal(tmp_path, panel, ballot, "bad", END)
    call["excerpt"] = "不存在"
    with pytest.raises(ValueError):
        b.reveal(tmp_path, panel, ballot, b.digest(ballot), END)
    batch(tmp_path, payload=[dict(row, title="後來補了內容")])
    with pytest.raises(ValueError, match="封存版"):
        b.reveal(tmp_path, panel, ballot, b.digest(ballot), END)
    assert "gap" in b.trail(row, dict(live, url="changed"), END)
    assert "gap" in b.trail(row, dict(live, triage=dict(decided_at="2025-01-01T00:00:00Z",
                                                       decision="go")), END)


def test_no_retrospective_track_and_withdrawal():
    old = dict(brief_id="1", ticker="T", record_version="investor-brief/v2", retracted=False,
               candidate_state=dict(state="missing", watch_id="w"), created_at="2026-10-01T00:00:00Z")
    new = dict(old, brief_id="2", candidate_state=dict(state="open", track="cycle_timing"),
               created_at="2026-11-01T00:00:00Z")
    current = dict(new, brief_id="3", created_at="2026-12-21T00:00:00Z")
    res = b.versions([current, old, new], b.stamp(AT), END)
    assert res["at_intake"]["track"] is None and res["at_intake"]["watch"] == "w"
    assert [r["brief"] for r in res["later"]] == ["2"]
    assert b.versions([dict(old, retracted=True)], b.stamp(AT), END)["at_intake"]["state"] is None
    assert "gap" in b.versions([old, old], b.stamp(AT), END)

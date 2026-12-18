"""關注是個人閱讀設定。研究與個人決定獨立，只有可核對的晨間增量能進短版。"""
from __future__ import annotations

import json
from datetime import date, timedelta

import pytest

from crons import focus, heartbeat
from engine_b import attention, writer_lock
from portfolio import looked_log
from webapp.contracts import board_rows
from webapp.materialize import _attach_open_choice

DAY = date(2026, 12, 18)


class Registry:
    def company_id_for_ticker(self, t):
        return "co:" + t if t != "?" else None

    def research_ticker(self, cid):
        return cid[3:]


def candidate(t, group="open", **kw):
    return dict(ticker=t, company_id="co:" + t, group=group, page_gaps=[], brief_id="ib_" + t, **kw)


def board():
    data = {"today": str(DAY), "holdings": {"status": "ok"},
            "groups": {"held": [candidate("H", "held")], "open": [candidate("A"), candidate("600001.SS")],
                       "pass": [candidate("P", "pass")]}}
    pref = {"co:P": {"since": str(DAY - timedelta(days=30)), "level": "core", "question": "private"},
            "co:H": {"since": str(DAY), "level": "background"}}
    attention.attach(data, today=DAY, prefs=pref, registry=Registry())
    return data


def test_priority_does_not_change_research_or_personal_choices(monkeypatch):
    data = board()
    assert data["attention_check"]["counts"] == {"core": 2, "observe": 1, "background": 1}
    assert data["attention_check"]["total"] == 4 and data["attention_check"]["separate"] == 1
    assert "private" not in str(data)
    assert focus.targets(data)["P"]["group"] == "pass"
    assert focus.targets(data)["P"]["attention"]["due"]
    assert not focus.targets(data)["H"]["attention"]["due"]
    monkeypatch.setattr(looked_log, "load", lambda path: ([], []))
    monkeypatch.setattr(heartbeat, "_priced_rows", lambda d: (data["groups"]["open"], [], None))
    _attach_open_choice(data, today=DAY)
    assert data["choice_check"]["pending"] == 1
    assert [r["ticker"] for r in heartbeat.open_choice_rows(None, today=DAY)[0]] == ["A"]
    china = data["groups"]["open"][1]
    assert not china["choice"]["pending"]
    china["wait_expired"] = {"until": str(DAY), "why": "核買方"}
    assert attention.visible_choices([china]) == [china]


def test_market_resolution_holds_override_and_unresolved_are_explicit():
    data = {"groups": {"open": [candidate(t) for t in
            ("000001.SZ", "300001.SZ", "900001.SS", "0001.HK", "600002.SS", "920000.BJ", "?")],
                       "held": [candidate("688001.SS", "held")]}}
    attention.attach(data, today=DAY, registry=Registry(),
                     prefs={"co:600002.SS": {"since": str(DAY), "level": "core"}})
    assert {r["ticker"] for r in board_rows(data) if r["attention"]["separate"]} == {
        "000001.SZ", "300001.SZ", "920000.BJ"}
    assert data["attention_check"]["errors"] == ["? 名冊未核對"]
    assert data["attention_check"]["counts"]["core"] == 2


def test_interactive_only(monkeypatch):
    monkeypatch.setenv(writer_lock.OWNER_ENV, writer_lock.DRAIN_OWNER)
    monkeypatch.setattr("sys.argv", ["attention", "core", "AXTI"])
    with pytest.raises(writer_lock.WriterOwnerRefused):
        attention.main()


def save(folder, name, **kw):
    (folder / f"{name}_{DAY}.json").write_text(json.dumps(dict(date=str(DAY), **kw)), encoding="utf8")


@pytest.fixture
def inputs(tmp_path, monkeypatch):
    monkeypatch.setattr(focus, "get_registry", Registry)
    monkeypatch.setattr(attention, "load", lambda: {})
    steps = [{"key": k, "status": "ok"} for k in
             ("01_harvest", "01b_radar_prepare", "01c_radar_propose", "01e_radar_apply")]
    save(tmp_path, "daily_run", run_id="run", status="completed", steps=steps)
    save(tmp_path, "impact", schema="lead-impact-v1", run_id="run", counts={"leads": 3}, truncated=987,
         rows=[{"lead_id": "L1", "entities_given": ["co:H"]},
               {"lead_id": "L2", "title": "只有層", "watches": [{"owners": ["P"]}]},
               {"lead_id": "L3", "title": "沒有對到實體"}])
    save(tmp_path, "radar", run_id="run", accepted=[{"lead_id": "L1", "fact": "同一則"},
                                                  {"lead_id": "L4", "fact": "只見於雷達"}])
    (tmp_path / "jx.txt").write_text("公司公告\n量產時程維持不變\n", encoding="utf8")
    return tmp_path


def test_packet_replay_keeps_unmapped_and_deduplicates_radar(inputs):
    packet = list(focus.packet(board(), DAY, folder=inputs))
    rows = {r["id"]: r for r in packet if "id" in r}
    assert packet[0]["線索"] == len(rows) == 4
    assert rows["L1"]["點名"] == ["H"] and rows["L1"]["雷達"]["fact"] == "同一則"
    assert rows["L2"]["可能相關"] == ["P"] and rows["L3"]["可能相關"] == []
    assert rows["L4"]["雷達"]["published_at"] is None
    tally = focus.replay(board(), DAY, 1, folder=inputs)
    assert (tally["rows"], tally["direct"], tally["possible"], tally["unmapped_to_core"]) == (4, 1, 2, 2)


def test_paginated_reads_include_unmapped_and_last_page_once(inputs, monkeypatch):
    monkeypatch.setattr(focus, "PAGE_SIZE", 3)
    header, *companies = focus.packet(board(), DAY, folder=inputs, page=0)
    assert header["線索頁數"] == 2 and len(companies) == 3
    assert [x["id"] for page in (1, 2) for x in focus.packet(board(), DAY, folder=inputs, page=page)
            if "id" in x] == ["L1", "L2", "L3", "L4"]
    with pytest.raises(ValueError):
        list(focus.packet(board(), DAY, folder=inputs, page=3))


def test_directed_third_hop(monkeypatch):
    from alpha.providers import detective
    calls = []

    def fetch(cid):
        calls.append(cid)
        return [{"nid": "co:BUY", "hop": 2}, {"nid": "co:ONE", "via": None}, {"nid": "co:OTHER", "via": "x"}]

    monkeypatch.setattr(focus, "get_registry", Registry)
    monkeypatch.setattr(detective, "fetch_neighbor_rows", fetch)
    assert list(focus.edges(board(), "P", "BUY"))[1:] == [{"nid": "co:ONE", "via": None}]
    assert calls == ["co:P", "co:BUY"]
    with pytest.raises(ValueError):
        list(focus.edges(board(), "P", "OTHER"))
    assert "co:OTHER" not in calls


REPORT = """關注批次｜run｜4
關注｜P｜維持｜L1｜jx.txt:2｜量產時程維持不變｜對手重申計畫｜供應時點未變｜下季稼動率
關注｜H｜維持｜-｜jx.txt:2｜量產時程維持不變｜無新增｜時程未變｜月報
觀察已檢｜A"""


def render(folder, report=REPORT, status="ok"):
    save(folder, "drain_run", status=status, focus=focus.capture(report + "\n" + "其他內容" * 500))
    return "\n".join(focus.lines(board(), DAY, folder=folder, raw=folder))


def test_short_version_uses_full_receipt_and_exposes_coverage(inputs):
    text = render(inputs)
    assert "觀察已檢 1/1" in text and "核心追蹤滿 30 天" in text
    assert "P｜維持" in text and "我要看這檔 P" in text and "核過無新增｜H" in text
    assert "jx.txt:2" not in text and "量產時程維持不變" not in text and "其他內容" not in text
    assert "jx.txt:2" in "\n".join(focus.lines(board(), DAY, folder=inputs, raw=inputs, full=True))
    assert "未完成" not in text


@pytest.mark.parametrize("old,new", [
    ("run｜4", "old｜4"), ("run｜4", "run｜3"), ("L1", "L9"), ("jx.txt:2", "jx.txt:1"),
    ("jx.txt:2", "../jx.txt:2"), ("量產時程維持不變", "錯誤逐字引文內容"),
    ("對手重申計畫", "@everyone"), ("供應時點未變", "https://example.org"),
    ("觀察已檢｜A", "關注｜P｜重複回報"), ("維持", "買入"),
])
def test_unverified_reports_never_render_as_valid(inputs, old, new):
    text = render(inputs, REPORT.replace(old, new))
    assert "P｜維持" not in text and "未完成" in text and "我要看這檔 P" not in text


def test_partial_or_missing_receipts(inputs):
    assert "未收到本輪" in render(inputs, status="running")
    assert "觀察未檢｜A" in render(inputs, REPORT.replace("觀察已檢｜A", ""))
    save(inputs, "radar", run_id="old", accepted=[])
    text = render(inputs, REPORT.replace("run｜4", "run｜3"))
    assert "缺同輪雷達" in text and "核過無新增" not in text and "P｜維持" not in text
    assert "未就緒" in focus.lines(board(), DAY + timedelta(days=1), folder=inputs)[0]

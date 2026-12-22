"""關注是個人閱讀設定。研究與個人決定獨立，只有可核對的晨間增量能進短版。"""
from __future__ import annotations

import json
import shutil
import subprocess
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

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


def test_recheck_disproof_does_not_change_gate_core_or_explicit_preferences():
    from webapp.contracts import focus_roster
    rows = [candidate(t, None, declared="open",
                      start_gate={"ok": False, "items": [{"key": "disproof", "ok": False}]})
            for t in ("H", "P", "600001.SS", "?", "gap", "floor", "pass", "keep")]
    rows[4]["page_gaps"] = ["missing"]
    rows[5]["start_gate"]["items"][0]["key"] = "priced_in"
    rows[6]["declared"] = "pass"
    data = {"groups": {}, "side_groups": {"precondition_failed": rows}}
    prefs = {"co:H": {"level": "core", "since": str(DAY)}, "co:P": {"level": "background"}}
    attention.attach(data, today=DAY, prefs=prefs, registry=Registry())
    assert set(focus.targets(data)) == set(focus_roster(data)) == {"keep", "H"}
    assert rows[0]["attention"]["level"] == "core"
    assert rows[-1]["attention"]["reason"] == "反證待核"
    assert rows[-1]["attention"]["label"] == "持續觀察"
    assert not rows[-1]["start_gate"]["ok"] and not rows[-1]["group"]
    rows[-1]["start_gate"]["items"][0]["ok"] = True
    attention.attach(data, today=DAY, prefs=prefs, registry=Registry())
    assert set(focus.targets(data)) == {"H"}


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


def delivered(folder, data, text=REPORT):
    header = next(focus.packet(data, DAY, folder=folder, page=0))
    return focus.capture("\n".join([text, *header["版次回報"], "其他內容" * 500]))


def context(data):
    return {t: focus._binding(r) for t, r in focus.targets(data).items()}


def test_checked_meeting_shared_with_brief_and_old_chapters(inputs):
    from crons import brief_research as br
    from webapp.research_updates import build
    data = board()
    text = REPORT.replace("維持｜L1", "偏正面｜-").replace("對手重申計畫", "量測機已確認量提高")
    text += "\n故事待核｜P｜sp_0123456789abcdef｜q4" * 2
    text += "\n故事待核｜P｜tl_0123456789abcdef｜q8\n故事待核｜P｜任意文字｜q1"
    text += "\n故事待核｜H｜sp_0123456789abcdef｜q4"

    def load(report):
        save(inputs, "drain_run", status="ok", focus=delivered(inputs, data, report), focus_context=context(data))
        facts = {}
        lines = focus.lines(data, DAY, folder=inputs, raw=inputs, facts=facts)
        rows = build(data, DAY, inputs, raw=inputs)["rows"]
        return facts, lines, rows

    facts, lines, rows = load(text)
    assert set(facts) == {"P"}
    assert rows["P"]["check"]["passages"] == [
        {"edition": "sp_0123456789abcdef", "section": "q4"},
        {"edition": "tl_0123456789abcdef", "section": "q8"}]
    assert "passages" not in rows["H"]["check"]
    note = "量測機已確認量提高。供應時點未變。接著看下季稼動率"
    store = {"leads": {"pdf": dict(company_id="co:P", transitions=[dict(research_change=note)])}}
    checked = {"pdf": dict(note=note, thin=False)}
    assert br.focus_repeats(store, checked, facts, lines) == {"pdf": "P"}
    for printed in ["量測機已確認量提高", "量測機已確認量提高。"]:
        store["leads"]["pdf"]["transitions"][0]["research_change"] = checked["pdf"]["note"] = printed
        assert br.focus_repeats(store, checked, facts, lines) == {"pdf": "P"}
    store["leads"]["pdf"]["transitions"][0]["research_change"] = checked["pdf"]["note"] = note
    assert br.focus_repeats(store, checked, facts, []) == {}
    assert br.focus_repeats(store, checked, *load(text.replace("偏正面｜-", "偏正面｜L1"))[:2]) == {}
    for invalid in [text.replace("jx.txt:2", "jx.txt:3"), text.replace("偏正面", "未完成"),
                    text.replace("關注批次｜run", "關注批次｜old")]:
        ignored, _, updates = load(invalid)
        assert not ignored and not updates.get("P", {}).get("check", {}).get("passages")


def render(folder, report=REPORT, status="ok"):
    save(folder, "drain_run", status=status, focus=delivered(folder, board(), report), focus_context=context(board()))
    return "\n".join(focus.lines(board(), DAY, folder=folder, raw=folder))


def test_morning_impact_cannot_move_to_another_version(inputs):
    data = board()
    bindings = {t: focus._binding(r) for t, r in focus.targets(data).items()}
    bindings["P"][1] = "old"
    bindings["A"][0] = "co:other"
    save(inputs, "drain_run", status="ok", focus=delivered(inputs, data), focus_context=bindings)
    notes, ok = focus.assessments(data, DAY, folder=inputs, raw=inputs)
    assert set(ok) == {"H"} and "觀察已檢 0/1" in notes[0]
    from webapp.research_updates import build
    assert set(build(data, DAY, inputs, raw=inputs)["rows"]) == {"H"}
    save(inputs, "drain_run", status="failed", unverified_focus=focus.capture(REPORT), focus_context=bindings)
    assert not build(data, DAY, inputs, raw=inputs)["rows"]


@pytest.mark.parametrize("case", ["changed", "missing_read", "missing_close", "duplicate", "other_batch"])
def test_read_close_and_publish_must_agree(inputs, case):
    from webapp.research_updates import build
    data = board()
    report = delivered(inputs, data)
    if case == "changed":
        focus.targets(data)["P"]["brief_id"] = "ib_P_v2"
    if case == "missing_read":
        report = focus.capture(REPORT)
    if case == "duplicate":
        report.append(report[-1])
    if case == "other_batch":
        report[-1] = focus.version_lines(focus.targets(data), DAY, "not_this_run")[0]
    close = {} if case == "missing_close" else {"focus_context": context(data)}
    save(inputs, "drain_run", status="ok", focus=report, **close)
    text = "\n".join(focus.lines(data, DAY, folder=inputs, raw=inputs))
    ui = build(data, DAY, inputs, raw=inputs)
    assert "P｜維持" not in text and "P" not in ui["rows"]
    assert "無法對照" in text
    if case == "changed":
        assert set(ui["rows"]) == {"H"}
        save(inputs, "drain_run", status="ok", focus=delivered(inputs, data), **close)
        assert "P" in build(data, DAY, inputs, raw=inputs)["rows"]


def test_personal_choice_preserves_morning_impact_and_flags_later_mismatch(inputs, monkeypatch):
    from webapp.research_updates import build
    from webapp import api
    from types import SimpleNamespace
    data = board()
    save(inputs, "drain_run", status="ok", focus=delivered(inputs, data), focus_context=context(data))
    morning = build(data, DAY, inputs, raw=inputs)
    monkeypatch.setattr(api, "_today_updates", lambda *_: morning)
    monkeypatch.setattr(api, "_state", lambda *_: SimpleNamespace(read=lambda _: (data, SimpleNamespace(state="fresh"))))
    data["list_lights"] = [{"key": "open", "label": "可開"}]
    for row in focus.targets(data).values():
        row["light"] = {"key": "open", "label": "可開"}
    def visible():
        home = api._home_list(None, [])
        r = next(r for g in home["groups"] for r in g["rows"] if r["ticker"] == "P")
        return r["research_update"], home["research_incomplete"]
    initial, incomplete = visible()
    assert initial["check"]["impact"] == "供應時點未變" and not incomplete
    data["personal_decisions"] = {"co:P": {"choice": "不要", "brief_id": "ib_P", "date": str(DAY)}}
    assert visible() == (initial, False)
    focus.targets(data)["P"]["brief_id"] = "ib_P_v2"
    assert visible() == (None, True)
    assert "P｜維持" not in "\n".join(focus.lines(data, DAY, folder=inputs, raw=inputs))
    assert api._update_for(morning, data, "H", "co:H", "ib_H", "core")["check"]["fact"] == "無新增"


@pytest.mark.parametrize("individual", [False, True])
@pytest.mark.parametrize("when", ["before_close", "before_publish", "intraday"])
def test_observer_with_missing_short_story_never_erases_other_names(inputs, individual, when):
    from alpha.candidates import page_gaps
    from webapp.api import _coverage
    from webapp.research_updates import build
    data = board()
    report = delivered(inputs, data)
    if individual:
        report.append("關注｜A｜偏正面｜L1｜jx.txt:2｜量產時程維持不變｜有新需求｜等待交付｜下季稼動率")
    closing = context(data)
    save(inputs, "drain_run", status="ok", focus=report, focus_context=closing)
    earlier = build(data, DAY, inputs, raw=inputs)
    assert not earlier["incomplete"]
    focus.targets(data)["A"].update(brief_id="ib_A_v2", page_gaps=page_gaps([], has_story=False, has_card=True))
    attention.attach(data, today=DAY, prefs={"co:P": {"level": "core", "since": str(DAY)}}, registry=Registry())
    assert "A" not in focus.targets(data)
    if when == "before_close":
        save(inputs, "drain_run", status="ok", focus=report, focus_context=context(data))
    now = build(data, DAY, inputs, raw=inputs)
    assert set(now["rows"]) == {"P", "H"}
    coverage = _coverage(earlier if when == "intraday" else now, data)
    assert coverage == {"research_incomplete": True, "research_gaps": ["A"]}
    text = "\n".join(focus.lines(data, DAY, folder=inputs, raw=inputs))
    assert "未核｜A" in text and "P｜維持" in text and "核過無新增｜H" in text


def test_new_observer_and_explicit_incomplete_are_visible(inputs):
    from webapp.api import _coverage
    from webapp.research_updates import build
    data = board()
    report = delivered(inputs, data, REPORT.replace("P｜維持", "P｜未完成"))
    save(inputs, "drain_run", status="ok", focus=report, focus_context=context(data))
    morning = build(data, DAY, inputs, raw=inputs)
    assert morning["rows"]["P"]["check"]["direction"] == "未完成"
    assert _coverage(morning, data) == {"research_incomplete": True, "research_gaps": ["P"]}
    data["groups"]["open"].append(candidate("N", attention={"level": "observe"}))
    assert _coverage(morning, data)["research_gaps"] == ["N", "P"]
    assert build(data, DAY, inputs, raw=inputs)["unverified"] == ["N", "P"]


def original_and_current(t, key):
    assert t == "P" and key in ("ib_first", "ib_P")
    old = key == "ib_first"
    return {"ticker": t, "company_id": "co:P", "brief_id": key,
            "created_at": "2026-09-12T12:00:00+08:00" if old else "2026-12-17T12:00:00+08:00",
            "slots": [{"key": "demand", "text": "公司摘要。" + ("沒有新客戶" if old else "三次擴單，已有三位客戶")}],
            "disproof": [], "confirm": []}


def with_original():
    data = board()
    data["personal_decisions"] = {"co:P": {"choice": "不要", "date": "2026-09-13", "brief_id": "ib_first",
                                          "why": "只有一個客戶，需求不明", "until": None}}
    return data


@pytest.mark.parametrize("effect", ["理由未變", "局部更新", "理由動搖", "條件觸及"])
def test_long_term_view_matches_both_surfaces_without_rewriting_choice(inputs, monkeypatch, effect):
    from webapp.api import _update_for
    from webapp.research_updates import build
    from alpha.providers import briefs
    monkeypatch.setattr(briefs, "raw_record", original_and_current)
    data = with_original()
    if effect == "條件觸及":
        data["personal_decisions"]["co:P"].update(choice="等到條件", until="2026-12-25")
    before = json.dumps(data)
    comp = focus.comparison_packet(data, DAY, "P", folder=inputs)
    assert comp["理由"].startswith("只有") and comp["原版"] == "ib_first" and comp["現版"] == "ib_P"
    assert "沒有新客戶" in comp["跨版增刪"] and "三次擴單" in comp["跨版增刪"]
    assert "公司摘要" not in comp["跨版增刪"]
    reason = "多次更新合看，原本的單一客戶假設已改變"
    text = REPORT.replace("對手重申計畫", "無新增") + f"\n累積影響｜P｜{comp['比較碼']}｜{effect}｜{reason}"
    save(inputs, "drain_run", status="ok", focus=delivered(inputs, data, text), focus_context=context(data))
    ui = build(data, DAY, inputs, raw=inputs)
    short = "\n".join(focus.lines(data, DAY, folder=inputs, raw=inputs))
    full = "\n".join(focus.lines(data, DAY, folder=inputs, raw=inputs, full=True))
    view = _update_for(ui, data, "P", "co:P", "ib_P", "core")
    revisit = effect in ("理由動搖", "條件觸及")
    assert view["cumulative"]["revisit"] is revisit and ("值得重看" in short) is revisit
    assert reason in full and view["cumulative"]["reason"] == reason
    assert "只有一個客戶" not in str(ui) + full and before == json.dumps(data)
    data["personal_decisions"]["co:P"]["why"] = "同版新的理由"
    changed = _update_for(ui, data, "P", "co:P", "ib_P", "core")
    assert changed["check"] == view["check"] and "cumulative" not in changed
    assert "值得重看" not in "\n".join(focus.lines(data, DAY, folder=inputs, raw=inputs))


@pytest.mark.parametrize("case", ["missing", "duplicate", "foreign", "wrongkey", "noquote", "unverified", "revised"])
def test_unverified_reason_cannot_call_for_another_choice(inputs, case):
    from webapp.research_updates import build
    data = with_original()
    key = focus.comparison_packet(data, DAY, "P", folder=inputs, lookup=original_and_current)["比較碼"]
    extra = f"\n累積影響｜P｜{key}｜理由動搖｜一手資料顯示新證據"
    report = REPORT + {"missing": "", "duplicate": extra * 2, "wrongkey": extra.replace(key, "abc")}.get(case, extra)
    if case == "noquote":
        report = report.replace("jx.txt:2", "jx.txt:3")
    if case == "unverified":
        report = report.replace("P｜維持", "P｜未完成")
    save(inputs, "drain_run", status="ok", focus=delivered(inputs, data, report), focus_context=context(data))
    if case == "revised":
        data["personal_decisions"]["co:P"]["brief_id"] = "ib_P"
    def get(t, k):
        return dict(original_and_current(t, k), company_id="co:X") if case == "foreign" else original_and_current(t, k)
    ui = build(data, DAY, inputs, raw=inputs, lookup=get)
    assert ui["incomplete"] and "P" in ui["unverified"]
    assert "cumulative" not in ui["rows"].get("P", {})


@pytest.fixture
def morning(inputs, monkeypatch):
    """跑真的查核、短版、封存、寄送入口及 APP 投影。僅用隔離的原件與假投遞。"""
    import hashlib
    from alpha.providers import briefs
    from crons import brief_send, early_cards
    from webapp.research_updates import build

    monkeypatch.setattr(briefs, "raw_record", original_and_current)
    base = {kind: focus._read(inputs, kind, DAY) for kind in ("daily_run", "impact", "radar")}

    def run(offset, *, case="", why="只有一個客戶，需求不明", reason="原本的單一客戶假設不再成立",
            fact="無新增", due=None, source="jx.txt:2", follow="下季稼動率", direction="維持",
            impact="供應時點未變", effect="理由動搖", quote="量產時程維持不變"):
        day = DAY + timedelta(days=offset)
        data = with_original()
        data["today"] = str(day)
        decision = data["personal_decisions"]["co:P"]
        decision["why"] = why
        if due:
            decision.update(choice="等到條件", until=str(due))
        batch = f"run{offset}"

        def write(kind, obj):
            (inputs / f"{kind}_{day}.json").write_text(json.dumps(dict(obj, date=str(day))), encoding="utf8")

        for kind, obj in base.items():
            write(kind, dict(obj, run_id="wrong" if case == "radar" and kind == "radar" else batch))
        key = focus._comparison_key("P", focus.targets(data)["P"], day, batch, decision)
        report = REPORT.replace("run｜4", f"{batch}｜{3 if case == 'radar' else 4}")
        report = report.replace(REPORT.splitlines()[1],
                                f"關注｜P｜{direction}｜L1｜{source}｜{quote}｜{fact}｜{impact}｜{follow}")
        if case == "unknown":
            report = report.replace("維持｜L1", "維持｜L9")
        report += f"\n累積影響｜P｜{key}｜{effect}｜{reason}"
        lines = focus.capture(report) + focus.version_lines(focus.targets(data), day, batch)
        write("drain_run", dict(status="ok", focus=lines, focus_context=context(data), brief={"status": "sent"}))

        notices = {}
        short = "\n".join(focus.lines(data, day, folder=inputs, raw=inputs, notices=notices)) + "\n"
        from webapp import api
        data["list_lights"] = [{"key": "not_done", "label": "沒做深"}]
        focus.targets(data)["P"]["page_gaps"] = ["short_story"]
        ui = build(data, day, inputs, raw=inputs)
        monkeypatch.setattr(api, "_today_updates", lambda *_: ui)
        monkeypatch.setattr(api, "_state", lambda *_: SimpleNamespace(read=lambda _: (data, SimpleNamespace(state="fresh"))))
        home = api._home_list(None, [])
        run.row = next(r for g in home["groups"] for r in g["rows"] if r["ticker"] == "P")
        row = run.row["research_update"] or {}
        assert "focus_delivery" not in row and why not in str(notices) and "jx.txt" not in str(notices)
        if case == "omit":
            short = "\n".join(s for s in short.splitlines() if "值得重看" not in s)
        if case == "omit_fact":
            short = short.replace(fact, "")
        path = brief_send.brief_paths(day, inputs)["short"]
        path.write_text(short, encoding="utf8")
        bundle = {"cards": []}
        if case != "legacy":
            bundle["focus_delivery"] = notices
        early_cards.freeze(path, day, short, bundle)

        def publisher(argv, timeout):
            assert "--brief-file" in argv
            receipt = dict(status="sent" if case != "failed" else "delivery_failed",
                           brief_digest=hashlib.sha256(short.encode()).hexdigest(),
                           sent_parts=1 if case == "partial" else 2, total_parts=2)
            return 0, json.dumps(receipt), ""

        brief_send.send(day, by="drain", recompose_first=False, out_dir=inputs, runner=publisher)
        if case == "overwrite":
            path.write_text(short + "改", encoding="utf8")
        if case == "replaced":
            early_cards.freeze(path, day, short, dict(bundle, skipped={"x": 1}))
        if case == "lost":
            brief_send.record_path(day, inputs).unlink()
        if case == "lost_run":
            (inputs / f"drain_run_{day}.json").unlink()
        if case == "other_run":
            write("drain_run", dict(status="ok", focus=lines[:-1], focus_context=context(data)))
        return short, row.get("cumulative")
    return run


@pytest.mark.parametrize("case", ["unknown", "radar", "failed", "partial", "overwrite", "replaced",
                                  "lost", "lost_run", "other_run", "legacy", "omit", "omit_fact"])
def test_first_verified_alert_is_not_silenced_by_whole_brief_status(morning, case):
    earlier, first = morning(0, case=case)
    if case in ("unknown", "radar"):
        assert first is None and "值得重看" not in earlier and "原文未核對" in earlier
    short, current = morning(1)
    assert current["revisit"] and "值得重看" in short and "延續昨日結論" not in short


def test_three_deliveries_merge_only_verified_repeats_and_preserve_due_day(morning):
    due = DAY + timedelta(days=3)
    first, old = morning(0, due=due, fact="對手重申計畫")
    assert "值得重看" in first and old["revisit"]
    for i in (1, 2):
        short, current = morning(i, reason="原本的單一客戶假設不再成立。", fact="無新增。", due=due)
        assert current["continuing"] and not current["revisit"]
        assert "延續昨日結論｜P" in short and "值得重看" not in short
    short, current = morning(3, due=due)
    assert "值得重看" in short and current["revisit"]


@pytest.mark.parametrize("change", [dict(why="不同決定理由"), dict(reason="第二家買方又擴單")])
def test_changed_decision_or_reason_still_requests_review(morning, change):
    morning(0)
    short, current = morning(1, **change)
    assert "值得重看" in short and current["revisit"]


@pytest.mark.parametrize("change", [dict(follow="下週法說"), dict(impact="需求加速"), dict(fact="交期再提前"),
                                    dict(source="new.txt:2")])
def test_same_ticker_does_not_hide_new_choice_reason_news_or_source(inputs, morning, change):
    (inputs / "new.txt").write_bytes((inputs / "jx.txt").read_bytes())
    morning(0)
    short, current = morning(1, **change)
    assert "研究更新" in short and not current["revisit"] and not current["continuing"]
    assert "值得重看" not in short
    assert morning.row["research_update"]["check"]["summary"] in short
    assert morning.row["research_update"]["check"]["next_step"] in short


def _visible(row):
    """執行實際名單與詳頁共用的前端，檢查最後讀得到的文字。"""
    source = (Path(__file__).parents[1] / "webapp/static/app.js").read_text(encoding="utf8")
    functions = source[source.index("function personalDecision("):source.index("function listRows(")]
    functions += source[source.index("function companyEarly("):source.index("async function renderDaily(")]
    script = """
function el(tag, cls, text) {
  return {tag, cls, parts:[text || ''], append(...nodes){this.parts.push(...nodes)},
          appendChild(child){this.append(child)}, get textContent(){
            return this.parts.map(p => typeof p === 'string' ? p : p.textContent).join(' ')
          }};
}
""" + functions + "\nconst row = " + json.dumps(row) + """;
const list = listRow(row);
const detail = researchUpdate(row.research_update, row.personal_decision, true);
console.log(JSON.stringify([list.tag, list.textContent, detail.textContent]));
"""
    result = subprocess.run(["node", "-"], input=script, capture_output=True, encoding="utf8", check=True, timeout=10)
    return json.loads(result.stdout)


@pytest.mark.skipif(not shutil.which("node"), reason="用 Node.js 驗證實際個股列")
@pytest.mark.parametrize("effect", ["理由動搖", "局部更新", "理由未變"])
def test_actual_event_visible_before_dedup_even_without_story_page(inputs, morning, effect):
    reason = "目前仍要看買方是否擴大採購"
    morning(0, fact="買方已測試", effect=effect, reason=reason)
    fact = "第三家客戶將原訂五月設備提前到三月"
    impact = "放量時點可能提前"
    (inputs / "new.txt").write_text(fact, encoding="utf8")
    event = dict(fact=fact, impact=impact, direction="偏正面", effect=effect, reason=reason,
                 source="new.txt:1", quote=fact)
    short, current = morning(1, **event)
    tag, listing, detail = _visible(morning.row)
    assert not morning.row["has_page"] and tag == "div"
    for text in (short, listing, detail):
        assert text.count(fact) == 1 and text.index(fact) < text.index(impact) < text.index(reason)
        assert effect in text and "下季稼動率" in text and "值得重看" not in text
    assert not current["continuing"] and not current["revisit"]
    third, repeated = morning(2, **event)
    assert repeated["continuing"] and "延續昨日結論｜P" in third
    assert fact in _visible(morning.row)[1]


def test_repeated_event_not_suppressed_when_only_old_reason_was_printed(morning):
    morning(0)
    morning(1, fact="客戶交機提前", case="omit_fact")
    short, current = morning(2, fact="客戶交機提前")
    assert "客戶交機提前" in short and current["revisit"]


def test_short_version_uses_full_receipt_and_exposes_coverage(inputs):
    text = render(inputs)
    assert "觀察已檢 1/1" in text and "核心追蹤滿 30 天" in text
    assert "P｜維持" in text and "我要看這檔" not in text and "核過無新增｜H" in text
    _, items = focus.assessments(board(), DAY, folder=inputs, raw=inputs)
    assert items["P"]["impact"] == "供應時點未變" and items["P"]["follow"] == "下季稼動率"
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

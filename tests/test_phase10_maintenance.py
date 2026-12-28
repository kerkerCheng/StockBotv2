"""隔離驗收早期追查、改判與長短故事版次。"""
from dataclasses import replace
from datetime import timedelta
from types import SimpleNamespace

import pytest

from alpha.providers import story_pages as pages, stories
from crons import additions, early_cards, research_delivery
from engine_b import early_research, leads, writer_lock
from tests import test_story_pages_provider as page
from tests import test_research_delivery as delivery
from tests import test_todo_ledger as todo
from tests.test_additions import SINCE, UNTIL, _brief
from tests.test_phase10_thin import NOW, subject


def test_round_trip_track_missing_and_retraction_use_original_versions():
    before = _brief("a", SINCE.isoformat())
    start = _brief("b", (SINCE + timedelta(hours=1)).isoformat())
    start.candidate_state.track = "a_track"
    drop = _brief("c", UNTIL.isoformat(), state="pass")
    future = _brief("d", (UNTIL + timedelta(seconds=1)).isoformat(), state="missing")
    data = {"EX": [future, drop, before, start]}
    assert additions.research_paths(data, SINCE, UNTIL)["EX"] == ["可開（未分軌）", "可開（A 軌）", "研究不要"]
    drop.candidate_state.effective = "open"
    assert not additions.narrative_changes(data, SINCE, UNTIL)[2]
    assert len(additions.research_paths(data, SINCE, UNTIL)["EX"]) == 3
    drop.retracted = True
    assert additions.research_paths(data, SINCE, UNTIL)["EX"][-1] == "沒有敘事"
    assert additions.research_paths({"EX": [before, future]}, SINCE, UNTIL) == {}


def test_path_summary_only_explains_same_version_and_respects_market():
    board = delivery.review_board()
    row = board["groups"]["pass"][0]
    row["reason_story"] = "甲方未下單"
    delta = additions.Additions(NOW - timedelta(days=1), NOW, paths={"OLD": ["可開（A 軌）", "研究不要"]},
                                path_versions={"OLD": "before"})
    def show():
        return "\n".join(research_delivery.render(delta, board=board, store=leads.empty_store(),
                                                   pages={}, cards={}, excluded=set()))
    assert "可開（A 軌） → 研究不要｜甲方未下單" in show()
    row["brief_id"] = "tomorrow"
    assert "甲方未下單" not in show()
    row["attention"]["separate"] = True
    assert "研究不要" not in show()


@pytest.fixture
def delivery_case(monkeypatch):
    from alpha.providers import edge, three_lines
    from crons import focus, heartbeat
    from engine_b import event_watch, todo as tasks
    from identity import registry

    now = delivery.NOW
    monkeypatch.setattr(tasks, "load", lambda: {"items": []})
    monkeypatch.setattr(event_watch, "load_watches", lambda **_: {"watches": []})
    board = delivery.review_board()
    row = board["groups"]["pass"].pop()
    row.update(group=None, side="gate_blocked", gate_blocked_at="舊卡點文字", reason_story="舊判斷文字")
    board["side_groups"] = {"gate_blocked": [row]}
    store = leads.empty_store()
    store["leads"]["new"] = dict(company_id="co:old", source="mops:OLD", status="parked", lead_id="new",
                                 first_seen=now.isoformat(), url="https://example.org/mops",
                                 refs=dict(trace_requires_user="false", research_change="新公告"),
                                 transitions=[dict(to="parked", at=now.isoformat(), research_change="新公告")])
    codes = {delivery.CID: "ZZZZ", "co:old": "OLD"}
    reg = SimpleNamespace(research_ticker=codes.get, company_id_for_ticker={t: c for c, t in codes.items()}.get)
    monkeypatch.setattr(registry, "get_registry", lambda: reg)
    monkeypatch.setattr(heartbeat, "_load_state", lambda *a: (board, None))
    monkeypatch.setattr(leads, "load", lambda **_: store)
    monkeypatch.setattr(research_delivery, "coverage", lambda day: [])
    monkeypatch.setattr(research_delivery, "coverage_lines", lambda *a: [])
    monkeypatch.setattr(focus, "lines", lambda *a, **kw: [])
    monkeypatch.setattr(edge, "load_edge_thresholds", lambda: {"excluded_mega_anchors": set()})
    monkeypatch.setattr(pages, "current_pages", lambda: ({}, []))
    monkeypatch.setattr(three_lines, "current_cards", lambda: ({}, []))
    monkeypatch.setattr(three_lines, "open_readonly", lambda: None)
    return board, store, row


def test_only_canonical_short_version_carries_notice_proofs(delivery_case, tmp_path, monkeypatch):
    from crons import focus
    now = delivery.NOW
    delta = additions.collect(today=now.date(), now=now, send_dir=tmp_path)

    def lines(*args, notices, **kwargs):
        notices["OLD"] = {"line": "verified"}
        return ["個人比較"]

    monkeypatch.setattr(focus, "lines", lines)
    for full in (True, False):
        bundle = {}
        assert "個人比較" in research_delivery.collect(delta, full=full, early_out=bundle)
        assert "cards" in bundle
        assert bundle.get("focus_delivery") == (None if full else {"OLD": {"line": "verified"}})


@pytest.mark.parametrize("change", ["rewrite", "format", "retract", "move"])
def test_period_end_version_stops_old_gate_in_both_deliveries(change, tmp_path, monkeypatch, delivery_case):
    from engine_b import auto_deep
    board, store, row = delivery_case
    now = delivery.NOW
    prior = _brief("before", (now - timedelta(days=2)).isoformat(), state="pass")
    after = _brief("latest", now.isoformat(), refs=[] if change == "format" else ["source"],
                   state="missing" if change == "move" else "pass", retracted=change == "retract")
    future = _brief("future", (now + timedelta(seconds=1)).isoformat())
    monkeypatch.setattr(additions, "_load_briefs", lambda: {"OLD": [future, after, prior],
                                                          "ZZZZ": [_brief("ib", prior.created_at)]})
    auto_deep._register(store, "OLD", "前一版做深問題要查舊訂單", now - timedelta(days=1), "old")
    delta = additions.collect(today=now.date(), now=now, send_dir=tmp_path)
    assert not delta.unread and delta.path_versions == {"OLD": None if change == "retract" else "latest", "ZZZZ": "ib"}
    if change in ("rewrite", "format"):
        assert not delta.paths and not delta.moves
        assert delta.rewrites == ([("OLD", 1)] if change == "rewrite" else [])

    def show(full):
        return "\n".join(research_delivery.collect(delta, full=full))

    for full in (False, True):
        text = show(full)
        assert text.count("OLD 候選板尚未對版") == 1 and "新公告" in text
        assert "自動做深交付待核" in text and "尚未交齊" not in text and "前一版做深" not in text
        assert all(part not in text for part in ("舊卡點文字", "舊判斷文字", "before", "未完成"))
        assert ("狀態變更" in text) == (change in ("move", "retract"))
    row["attention"]["separate"] = True
    assert "OLD" not in show(False)
    assert "中國 A 股另列｜OLD 候選板尚未對版" in show(True)
    if change == "rewrite":
        row.update(brief_id="latest", gate_blocked_at="新卡點文字")
        assert "新卡點文字" in show(True) and "尚未對版" not in show(True)
        del delta.path_versions["OLD"]
        assert "新卡點文字" not in show(True) and "尚未對版" in show(True)


@pytest.mark.parametrize("failure", ["line", "io", "empty", "missing", "no_dir", "empty_dir", "all_bad"])
def test_unknown_version_is_not_unchanged_and_does_not_suppress_verified_rows(
        failure, delivery_case, tmp_path, monkeypatch):
    from alpha.providers import briefs
    from engine_b import auto_deep, event_watch

    board, store, row = delivery_case
    now = delivery.NOW
    folder = tmp_path / "briefs"
    monkeypatch.setattr(briefs, "BRIEF_DIR", folder)
    if failure != "no_dir":
        folder.mkdir()
    if failure not in {"no_dir", "empty_dir"}:
        (folder / "OLD.jsonl").touch()
        if failure != "missing":
            (folder / "ZZZZ.jsonl").touch()
    prior = (now - timedelta(days=2)).isoformat()

    def read(ticker):
        if ticker == "OLD" and failure != "all_bad":
            return [_brief("before", prior, state="pass")], []
        if failure == "io":
            raise OSError("檔案無法開啟")
        if failure == "empty":
            return [], []
        return [_brief("ib", prior)], ["有一列壞掉"]

    monkeypatch.setattr(briefs, "read_brief_records", read)
    issuer = board["groups"]["open"].pop()
    w = dict(watch_id="w", status="active", kind="date", until="2026-12-25",
             expires="2026-12-31", wake_brief=delivery.CID)
    issuer.update(group="held", declared="missing", reason_story="舊缺口", watch=w)
    board["groups"]["held"].append(issuer)
    monkeypatch.setattr(event_watch, "load_watches", lambda **_: {"watches": [w]})
    auto_deep._register(store, "ZZZZ", "應已失效的做深問題與舊判斷", now - timedelta(days=1), "old")
    delta = additions.collect(today=now.date(), now=now, send_dir=tmp_path)
    for full in (False, True):
        bundle = {}
        text = "\n".join(research_delivery.collect(delta, full=full, early_out=bundle))
        summary = additions.lines(delta)[0]
        assert "新公告" in text and "自動做深交付待核" in text
        assert not any(s in text for s in ("失效的做深", "尚未交齊", delivery.QUERY, "舊缺口"))
        assert not bundle["cards"] and bundle["skipped"] == {"缺 X 敘事待對版": 1}
        assert "今天沒有新增" not in summary and "未讀到" in summary
        if failure in {"no_dir", "empty_dir", "all_bad"}:
            assert "舊卡點文字" not in text and text.count("敘事帳未讀到") == 1
        else:
            assert "舊卡點文字" in text and "另 1 檔未讀到" in summary


def test_bad_third_ledger_cannot_reenable_old_gate_or_hide_new_citation(
        delivery_case, tmp_path, monkeypatch):
    from alpha.providers import briefs
    now = delivery.NOW
    monkeypatch.setattr(briefs, "BRIEF_DIR", tmp_path)
    for t in ["OLD", "ZZZZ", "THIRD"]:
        (tmp_path / f"{t}.jsonl").touch()
    prior = (now - timedelta(days=2)).isoformat()
    records = {"OLD": ([_brief("before", prior), _brief("after", now.isoformat(), ["new"])], []),
               "ZZZZ": ([_brief("ib", prior)], []), "THIRD": ([], ["壞列"])}
    monkeypatch.setattr(briefs, "read_brief_records", records.__getitem__)
    delta = additions.collect(today=now.date(), now=now, send_dir=tmp_path)
    for full in (False, True):
        text = "\n".join(research_delivery.collect(delta, full=full))
        assert "舊卡點文字" not in text and "尚未對版" in text and "新公告" in text
        assert delivery.QUERY in text
        assert "敘事換版已核 1 檔，另 1 檔未讀到" in additions.lines(delta)[0]


@pytest.mark.parametrize("situation", ["missing", "stale", "offline", "truncated", "empty", "error", "complete"])
@pytest.mark.parametrize("new_citation", [False, True])
def test_research_wrap_up_and_daily_share_the_same_coverage_check(
        delivery_case, monkeypatch, tmp_path, capsys, situation, new_citation):
    from datetime import datetime
    from crons import daily_brief, heartbeat, scheduled_drain

    board, _, _ = delivery_case
    now = delivery.NOW.replace(hour=13)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now.astimezone(tz)

    monkeypatch.setattr(additions, "datetime", Clock)
    monkeypatch.setattr(additions, "period_start", lambda **kwargs: (now - timedelta(hours=1), None))
    monkeypatch.setattr(scheduled_drain, "status_line", lambda **kwargs: "")
    prior = (now - timedelta(days=2)).isoformat()
    records = {"ZZZZ": [_brief("ib", prior)]}
    if new_citation:
        records["ZZZZ"].append(_brief("after", now.isoformat(), refs=["source"], state="pass"))
    if situation == "complete":
        records["OLD"] = [_brief("before", prior, state="pass")]
    monkeypatch.setattr(additions, "_load_briefs", lambda: records)
    board["universe"] = ["ZZZZ", "OLD"]
    if situation == "stale":
        board["today"] = str(now.date() - timedelta(days=1))
    elif situation == "truncated":
        board["side_groups"].clear()
    elif situation == "empty":
        board = {"today": str(now.date()), "groups": {}}
    reads = []

    def load(*args):
        reads.append(args)
        if situation == "error":
            raise OSError("無法讀取候選板")
        return ({}, "unavailable") if situation == "offline" else (board, None)

    monkeypatch.setattr(heartbeat, "_load_state", load)
    assert additions.main([]) == 0
    standalone = capsys.readouterr().out.splitlines()[0]
    assert len(reads) == 1
    digest = daily_brief.drain_head_line(today=now.date(), now=now, send_dir=tmp_path)
    assert len(reads) == 2 and standalone in digest
    assert ("今天沒有新增" in standalone) == (situation == "complete" and not new_citation)
    if situation == "missing":
        assert "另 1 檔未讀到" in standalone
    elif situation != "complete":
        assert "今日候選名單未核實" in standalone and "已核部分" in standalone
        assert any("候選板未就緒" in line for line in digest)
    if new_citation:
        assert "敘事換版" in standalone and "1 檔" in standalone and "期末狀態不同 1 檔" in standalone
        if situation != "complete":
            assert "敘事換版已核 1 檔" in standalone


def test_weekly_delivery_check_requires_same_version_and_verified_market(delivery_case, monkeypatch):
    from engine_b import auto_deep
    board, store, _ = delivery_case
    now = delivery.NOW
    row = board["groups"]["open"][0]
    lid = auto_deep._register(store, "ZZZZ", "舊任務的問題不能拿來當今天缺口", now - timedelta(days=1), "old")
    before = repr(store["leads"][lid])
    period = additions.Additions(now - timedelta(days=1), now, path_versions={"ZZZZ": "ib", "OLD": "before"})
    books, cards = {}, {}
    monkeypatch.setattr(delivery.story_pages, "current_pages", lambda: (books, []))
    monkeypatch.setattr(delivery.three_lines, "current_cards", lambda: (cards, []))

    def show(full=False):
        text = "\n".join(research_delivery.collect(period, full=full))
        assert "舊任務" not in text
        return text

    assert "自動做深尚未交齊" in show()
    row["attention"].pop("separate")
    assert "交付待核" in show() and "ZZZZ" not in show() and delivery.QUERY not in show()
    row["attention"]["separate"] = True
    assert "ZZZZ" not in show()
    assert "中國 A 股另列｜ZZZZ" in show(True)
    row["attention"]["separate"] = False
    row.update(page_gaps=[], story_id="st", priced_in_card={"card_id": "tl"})
    books[delivery.CID] = {"brief_id": "latest"}
    cards[delivery.CID] = {"card_id": "tl"}
    period.path_versions["ZZZZ"] = "latest"
    monkeypatch.setattr(research_delivery, "_on_page", lambda *a: True)
    assert "交付待核" in show() and "尚未交齊" not in show(True)
    row["brief_id"] = "latest"
    assert "自動做深" not in show()
    row["page_gaps"] = ["story"]
    assert "交付待核" in show() and "尚未交齊" not in show()
    board["groups"]["open"].clear()
    assert "交付待核" in show() and "ZZZZ" not in show()
    assert before == repr(store["leads"][lid])


def test_layer_handoff_only_identified_public_subject_and_recheck_old_reason():
    board = delivery.review_board()
    lead = dict(company_id="co:old", source="theme_scan:early", status="parked",
                lead_id="lid", url="https://example.org/layer", first_seen=delivery.NOW.isoformat(),
                refs=dict(trace_requires_user="false", research_change="客戶公告"),
                transitions=[dict(to="parked", at=delivery.NOW.isoformat(), research_change="客戶公告")])
    records = {"lid": lead}
    assert "原客戶沒有承諾" in delivery.review(board, records)
    row = board["groups"]["pass"][0]
    row.update(declared="missing", missing_label="長約", page_gaps=[])
    assert "長約" in delivery.review(board, records) and "四道起始門" in delivery.review(board, records)
    lead["entities"] = {"company_ids": [delivery.CID]}
    assert delivery.review(board, records) == ""
    assert "核對單一主體" in delivery.review(board, records, full=True)
    lead["refs"]["trace_requires_user"] = "true"
    assert "客戶公告" not in delivery.review(board, records, full=True)


def test_held_missing_still_visible_without_implying_a_or_exposing_holdings():
    s = leads.empty_store()
    cid = "co:one"
    w = dict(watch_id="w1", status="active", until="2027-05-01", expires="2027-07-31",
             kind="date", wake_brief=cid, entities=[])
    r = dict(ticker="ONE", company_id=cid, watch=dict(w), declared="missing", track="a_track",
             reason_story="等查核簽字", missing_label="查核")
    board = {"groups": {"held": [r]}}
    period = SimpleNamespace(since=delivery.NOW - timedelta(days=1), until=delivery.NOW)
    def build():
        return early_cards.project(s, [w], board, period)
    [card] = build()["cards"]
    assert card["status"] == "A 軌假設 · 缺 查核" and "已持有" not in str(card)
    r["track"] = None
    assert "A 軌" not in build()["cards"][0]["status"]
    w["status"] = "consumed"
    assert not build()["cards"] and build()["skipped"]["缺 X 等待待核"] == 1
    assert r["declared"] == "missing"


def test_question_without_confirm_carries_prompt_not_claim():
    s = leads.empty_store()
    lid, watch = subject(s)
    row = s["leads"][lid]
    del row["transitions"][-1]["early"]["early_confirm"], row["refs"]["early_confirm"]
    task = early_research.tasks(s, [watch], NOW)[0][0]
    period = SimpleNamespace(since=NOW - timedelta(days=1), until=NOW)
    card = early_cards.project(s, [watch], {}, period)["cards"][0]
    assert task["confirm"] == card["confirm"] and "採購？" in task["confirm"]
    assert "early_confirm" not in row["refs"]


def _status(tmp_path, *briefs):
    return pages.gaps_now(path=page._ledger(tmp_path), today=page.TODAY, brief_loader=lambda _: (briefs, []))


def _shorts(tmp_path):
    return stories.current_stories(path=page._ledger(tmp_path).with_name("stories.jsonl"))[0]


def test_existing_long_page_and_old_short_count_once_then_short_only_repair(tmp_path):
    old, new = page.BRIEF, page.NEWER
    source = page._short_story(tmp_path)
    assert not _status(tmp_path, old, new)
    head, _ = page._add(tmp_path, page._layout(tmp_path, new.brief_id), briefs=(old, new))
    gaps = _status(tmp_path, old, new)
    assert gaps[0]["items"] == ["短故事"]
    row = todo._collect(loaders={"story_page_gaps": lambda: gaps})["todo.story_page"]
    assert row.count == 1 and "短故事" in row.work
    result = page._rebind(tmp_path, briefs=(old, new))
    assert result["short_only"] and result["page_id"] == head["page_id"]
    assert len(pages.read_records(path=page._ledger(tmp_path))[0]) == 1
    assert _shorts(tmp_path)[new.brief_id]["rebind_from"] == source["story_id"]
    assert not any(g["kind"] == "stale" for g in _status(tmp_path, old, new))


def _bet_case(tmp_path):
    from tests.test_bet_line import _brief as bet_brief, BET
    from tests.test_story_hero import HERO
    # 反證同數量但順序對調，也會讓賭注句的反證序號指錯對象。
    old = replace(page.BRIEF, disproof=bet_brief().disproof)
    new = replace(page.NEWER, disproof=old.disproof, supersedes_id=old.brief_id)
    page._add(tmp_path, page._layout(tmp_path), briefs=(old,))
    short = page._short_story(tmp_path, old, hero=HERO, bet=BET)
    return old, new, short


def test_rebind_preserves_hero_bet_and_evidence(tmp_path):
    old, new, short = _bet_case(tmp_path)
    page._rebind(tmp_path, briefs=(old, new))
    after = _shorts(tmp_path)[new.brief_id]
    for key in ("hero", "bet", "candidate", "evidence", "slots"):
        assert short[key] == after[key]


@pytest.mark.parametrize("change", ["disproof", "slots", "state", "other", "withdrawn", "corrupt", "tamper", "skip"])
def test_rebind_refuses_changed_body_or_unreadable_line_before_either_write(tmp_path, change):
    old, new, short = _bet_case(tmp_path)
    path = page._ledger(tmp_path).with_name("stories.jsonl")
    if change == "disproof":
        new = replace(new, disproof=tuple(reversed(new.disproof)))
    elif change == "slots":
        new = replace(new, slots=(replace(new.slots[0], text="新客戶"), *new.slots[1:]))
    elif change == "state":
        new = replace(new, candidate_state=replace(new.candidate_state, reason="新理由"))
    elif change == "other":
        old = replace(old, company_id="co:other")
    elif change == "withdrawn":
        old = replace(old, retracted=True)
    elif change == "corrupt":
        with path.open("a", encoding="utf8") as f:
            f.write("x\n")
    elif change == "tamper":
        path.write_text(path.read_text("utf8").replace("NVIDIA", "篡改"), "utf8")
    elif change == "skip":
        new = replace(new, supersedes_id="unrelated")
    snapshot = path.read_bytes(), page._ledger(tmp_path).read_bytes()
    with pytest.raises(pages.ContractViolation):
        page._rebind(tmp_path, briefs=(old, new))
    assert snapshot == (path.read_bytes(), page._ledger(tmp_path).read_bytes())


def test_interrupted_after_short_retry_only_repairs_long(tmp_path, monkeypatch):
    old, new, _ = _bet_case(tmp_path)
    with monkeypatch.context() as m:
        def fail(*args):
            raise OSError("中斷")
        m.setattr(pages, "_append", fail)
        with pytest.raises(OSError):
            page._rebind(tmp_path, briefs=(old, new))
    assert _status(tmp_path, old, new)[0]["kind"] == "stale"
    snapshot = _shorts(tmp_path)
    page._rebind(tmp_path, briefs=(old, new))
    assert new.brief_id in snapshot and snapshot == _shorts(tmp_path)
    assert not any(g["kind"] == "stale" for g in _status(tmp_path, old, new))


def test_scheduled_rebind_must_be_in_maintenance_window(tmp_path, monkeypatch):
    old, new, _ = _bet_case(tmp_path)
    def fail():
        raise ValueError("已過期")
    monkeypatch.setenv(writer_lock.OWNER_ENV, writer_lock.DRAIN_OWNER)
    monkeypatch.setattr("engine_b.auto_deep.require_maintenance", fail)
    with pytest.raises(pages.ContractViolation, match="已過期"):
        page._rebind(tmp_path, briefs=(old, new))
    assert set(_shorts(tmp_path)) == {old.brief_id}


@pytest.mark.parametrize("group", ["held", "missing"])
@pytest.mark.parametrize("kind,entities", [("date", []), ("entity_filing_signal", ["co:client"]),
                                          ("related_entity_signal", ["co:client"])])
def test_live_owner_not_document_subject_and_single_valid_wait(group, kind, entities):
    cid = "co:issuer"
    w = dict(watch_id="ew_w", kind=kind, wake_brief=cid, status="active", entities=entities, expires="2027-05-31")
    if kind == "date":
        w["until"] = "2027-05-20"
    r = dict(company_id=cid, ticker="WID", declared="missing", track="a_track", reason_story="尚待買方揭露",
             watch={k: w.get(k) for k in ("status", "watch_id", "until", "expires")})
    board = {"groups": {group: [r]}}
    period = additions.Additions(delivery.NOW - timedelta(days=1), delivery.NOW)

    def show(*watches):
        return early_cards.project(leads.empty_store(), watches, board, period)

    assert "A 軌假設" in show(w)["cards"][0]["status"]
    if kind != "date":
        for malformed in (None, [], ["   "], [None], [" co:client"], "co:client"):
            bundle = show(dict(w, entities=malformed))
            assert not bundle["cards"] and bundle["skipped"] == {"缺 X 等待待核": 1}
    r["brief_id"] = "previous"
    period.path_versions = {"WID": "latest"}
    assert show(w)["skipped"] == {"缺 X 敘事待對版": 1}
    r["brief_id"] = "latest"
    assert show(w)["cards"]
    for invalid in ([], [w, w], [dict(w, status="consumed")], [dict(w, status="fired")],
                    [dict(w, entities=[cid], wake_brief="co:other")], [dict(w, kind="semantic_condition")],
                    [dict(w, expires="2027-04-10")], [dict(w, until="2027-05-18")]):
        bundle = show(*invalid)
        assert not bundle["cards"] and bundle["skipped"]["缺 X 等待待核"] == 1
    for stamp in ("2025-12-01", "2027-02-30", "20270531"):
        r["watch"]["expires"] = stamp
        assert not show(dict(w, expires=stamp))["cards"]


@pytest.mark.parametrize("short_only", [True, False])
@pytest.mark.parametrize("duplicate", [True, False])
def test_missing_or_ambiguous_registered_wait_rejects_before_either_append(tmp_path, duplicate, short_only):
    old, new = page.BRIEF, page.NEWER
    page._short_story(tmp_path)
    page._add(tmp_path, page._layout(tmp_path, (new if short_only else old).brief_id),
              briefs=(old, new) if short_only else (old,))
    long_path = page._ledger(tmp_path)
    short_path = long_path.with_name("stories.jsonl")
    snapshot = long_path.read_bytes(), short_path.read_bytes()
    watches = (page.WATCH, page.WATCH) if duplicate else ()
    with pytest.raises(pages.ContractViolation, match="重複" if duplicate else "找不到"):
        page._rebind(tmp_path, briefs=(old, new), watches=watches)
    assert snapshot == (long_path.read_bytes(), short_path.read_bytes())
    assert _status(tmp_path, old, new)[0]["kind"] == "stale"


def test_missing_wait_declaration_is_not_an_empty_list(tmp_path):
    import json
    old, new = page.BRIEF, page.NEWER
    page._short_story(tmp_path)
    page._add(tmp_path, page._layout(tmp_path), briefs=(old,))
    path = page._ledger(tmp_path)
    row = json.loads(path.read_text("utf8"))
    del row["declaration"]["waits"]
    path.write_text(json.dumps(row) + "\n", "utf8")
    snapshot = path.read_bytes(), _shorts(tmp_path)
    with pytest.raises(pages.ContractViolation, match="等待清單不全"):
        page._rebind(tmp_path, briefs=(old, new))
    assert snapshot == (path.read_bytes(), _shorts(tmp_path))


def test_other_named_company_blocks_merging_despite_only_one_missing():
    store = leads.empty_store()
    lid, w = subject(store)
    row = store["leads"][lid]
    row.update(company_id="co:one", entities={"company_ids": ["co:one", "co:two"]})
    primary = dict(kind="date", wake_brief="co:one", watch_id="w", until=str(NOW.date() + timedelta(days=4)),
                   expires=str(NOW.date() + timedelta(days=8)), status="active")
    missing = dict(ticker="ONE", company_id="co:one", watch=primary, declared="missing", track="a_track",
                   reason_story="等待買方澄清")
    period = additions.Additions(NOW - timedelta(days=1), NOW)
    result = early_cards.project(store, [w, primary], {"groups": {"missing": [missing]}}, period)
    thin, original = result["cards"]
    assert thin["kind"] == "early" and "ONE" not in thin["status"] and not thin["context"]
    assert original["name"] == "ONE" and original["kind"] == "missing"


@pytest.mark.parametrize("full", [False, True])
def test_recall_rechecks_access_at_display_time(full):
    from engine_b import history_review as hr
    from tests.test_phase10_rotation import setup_history
    from datetime import datetime
    store, entries = setup_history(1)
    lid, row = next(iter(store["leads"].items()))
    text = "檔案中提及的客戶是否續單"
    item = dict(lead_id=lid, decision="go", tier=3, reason="追訂單", layer_question=text)
    hr.record(store, entries, hr.copy_for_review(row, entries[lid]), item, "r")
    end = datetime.fromisoformat(row["recall"]["at"])
    delta = additions.Additions(end - timedelta(hours=2), end)
    def show():
        return "\n".join(research_delivery.render(delta, board=delivery.board(), store=store, pages={}, cards={},
                                                   excluded=set(), full=full, thin=True))
    assert text in show()
    leads.annotate_refs(store, lid, refs={"trace_requires_user": "true"})
    result = show()
    assert text not in result and "1 則舊案限本機核對" in result and lid not in result
    assert row["recall"]["layer_question"] == text


@pytest.mark.parametrize("group", ["gate_blocked", "precondition_failed"])
def test_side_rows_keep_separation_and_show_exact_gate_but_are_not_deep_candidates(group):
    from engine_b import auto_deep
    board = delivery.board()
    row = dict(ticker="OTHER", company_id="co:other", brief_id="ib_now", gate_blocked_at="缺反證期限",
               attention={"separate": True}, page_gaps=["story"])
    board["side_groups"] = {group: [row]}
    delta = additions.Additions(NOW - timedelta(days=1), NOW, moves=[("OTHER", "missing", "open")],
                                paths={"OTHER": ["缺 X", "可開（A 軌）"]}, path_versions={"OTHER": "ib_now"})
    def show(full):
        return "\n".join(research_delivery.render(delta, board=board, store=leads.empty_store(), pages={}, cards={},
                                                   excluded=set(), full=full))
    assert "OTHER" not in show(False)
    assert "OTHER" not in "\n".join(additions.lines(delta, company_details=False))
    assert "中國 A 股另列" in show(True) and "缺反證期限" in show(True)
    assert "OTHER" not in auto_deep.eligible(board, {}, set())
    row["attention"]["separate"] = False
    assert "缺反證期限" in show(False)
    row["brief_id"] = "later"
    assert "缺反證期限" not in show(True)


def test_day_counts_separate_reversals_track_changes_and_final_state():
    def version(key, hour, state, track=None):
        r = _brief(key, (SINCE + timedelta(hours=hour)).isoformat(), state=state)
        r.candidate_state.track = track
        return r
    start = version("a", 0, "open")
    data = {"FOLD": [start, version("b", 1, "missing"), version("c", 2, "open")],
            "TRACK": [start, version("d", 2, "open", "a_track")],
            "CHANGED": [start, version("e", 1, "pass")],
            "SAME": [start, version("f", 2, "missing"), version("g", 2, "open")]}
    paths = additions.research_paths(data, SINCE, UNTIL)
    changes = additions.narrative_changes(data, SINCE, UNTIL)[2]
    delta = additions.Additions(SINCE, UNTIL, moves=changes, paths=paths)
    assert set(paths) == {"FOLD", "TRACK", "CHANGED"} and changes == [("CHANGED", "open", "pass")]
    first = additions.lines(delta)[0]
    assert "期間曾改判（含分軌）3 檔" in first and "期末狀態不同 1 檔" in first
    delta.moves.clear()
    delta.paths.pop("CHANGED")
    assert "今天沒有新增" not in additions.lines(delta)[0]
    legacy = version("h", 0, "open")
    legacy.candidate_state.state = "priced_wait"
    paths = additions.research_paths({"OLD": [legacy, version("i", 1, "open")]}, SINCE, UNTIL)
    assert paths["OLD"] == ["等回落（舊制）", "可開（未分軌）"]

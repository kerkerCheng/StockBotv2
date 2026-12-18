"""隔離重播排程、情資待核與晨間交付。"""
import json
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from alpha.providers import detective, sns_questions as sns, story_pages, three_lines
from crons import additions, heartbeat, research_delivery as delivery, scheduled_drain as sd, threads_pilot as threads
from engine_b import auto_deep as auto, leads, todo_ledger as tl, writer_lock as lock
from tests import test_story_pages_provider as stories

NOW = datetime(2026, 12, 17, 6, 40, tzinfo=auto.TPE)
QUERY = "查買方季報是否揭露量產分單與第二來源"
CID = "co:zzzz_example"


def board():
    row = dict(company_id=CID, ticker="ZZZZ", brief_id="ib", page_gaps=["card", "story"],
               confirm=[dict(state="active", condition=QUERY)])
    return dict(today="2026-12-17", names={"ZZZZ": "範例精密"}, groups={"held": [], "open": [row]})


def test_previous_handoff_only_passes_real_labels(tmp_path, monkeypatch):
    data = dict(finished_at="2026-12-16T23:59:10+08:00",
                round_left=[dict(key="todo.leads", label="惡意輸入"), dict(key="假的"), dict(key="todo.leads")])
    monkeypatch.setattr(tl, "latest_round", lambda **kw: (data, None))
    fields, text = sd.handoff(NOW.date(), tmp_path)
    assert fields["keys"] == ["todo.leads"] and "待查線索" in text and "惡意輸入" not in text
    assert "假的" not in text
    data["round_left"] = None
    assert sd.handoff(NOW.date(), tmp_path) == ({"known": False}, "")


def test_delivery_requires_current_page_card_and_changes(monkeypatch):
    b, s = board(), leads.empty_store()
    a = additions.Additions(NOW - timedelta(days=1), NOW, rewrites=[("ZZZZ", 2)], moves=[("ZZZZ", "missing", "open")])
    s["leads"]["l"] = dict(status="parked", source="x:a", refs=dict(research_change="客戶沒列分單"),
                           transitions=[dict(to="parked", at=NOW.isoformat(), research_change="客戶沒列分單")])
    s["leads"]["older"] = dict(status="parked", refs=dict(research_change="過期摘要"),
                                transitions=[dict(to="parked", at=a.since.isoformat())])
    pages, cards = {}, {}

    def text():
        return "\n".join(delivery.render(a, board=b, store=s, pages=pages, cards=cards, excluded=[]))

    assert "可點名做深" in text() and QUERY in text() and "收盤未讀" in text()
    assert "過期摘要" not in text() and "客戶沒列分單" in text() and "狀態變更" in text()
    pages[CID] = {"brief_id": "old"}
    b["groups"]["open"][0].update(page_gaps=[], story_id="st", priced_in_card={"card_id": "tl"}, reason_story="等新單")
    cards[CID] = {"card_id": "tl"}
    assert "更新可讀" not in text()
    pages[CID]["brief_id"] = "ib"
    monkeypatch.setattr(delivery, "_on_page", lambda *a: False)
    assert "頁面待更新" in text() and "更新可讀" not in text()
    monkeypatch.setattr(delivery, "_on_page", lambda *a: True)
    assert "更新可讀" in text() and "等新單" in text()
    cards.clear()
    assert "更新可讀" not in text()


def test_historical_backlog_does_not_mask_the_current_balance():
    old = dict(finished_at=NOW.isoformat(), by="scheduled", stopped_why="time",
               round_left=[dict(key="todo.leads", count=207)])
    text = tl.next_prompt({"todo.leads": 15}, record=old)
    assert "重讀現況｜待查線索 15" in text
    assert "淨增" not in tl.next_prompt({"todo.leads": None}, record=old)


def test_quote_dates_and_units(monkeypatch):
    from engine_c import history
    bars = [dict(bar_date="2026-12-15", close_adjusted=10, quote_unit="USD"),
            dict(bar_date="2026-12-16", close_raw=22, close_adjusted=11, quote_unit="USD")]
    monkeypatch.setattr(history, "price_series", lambda *a, **kw: bars)
    assert delivery._close(True, "ZZZZ", NOW.date()) == "12-16 收 22 USD（還原後 +10.0%）"
    bars[0]["quote_unit"] = "JPY"
    assert "%" not in delivery._close(True, "ZZZZ", NOW.date())


def test_missing_step_is_not_completed(tmp_path):
    assert delivery.coverage(NOW.date(), tmp_path)
    d = dict(date=str(NOW.date()), steps=[dict(key=k, status="ok") for k in delivery.STEPS])
    p = tmp_path / f"daily_run_{NOW.date()}.json"
    p.write_text(json.dumps(d))
    assert delivery.coverage(NOW.date(), tmp_path) == []
    d["steps"][0]["status"] = "failed"
    p.write_text(json.dumps(d))
    assert "來源擷取" in delivery.coverage(NOW.date(), tmp_path)[0]


@pytest.fixture()
def scheduled(monkeypatch):
    from identity import registry
    s = leads.empty_store()
    lease = dict(lease_id="one")
    monkeypatch.setenv(lock.OWNER_ENV, lock.DRAIN_OWNER)
    monkeypatch.setenv(lock.BORROW_ENV, "test-borrow")
    monkeypatch.setattr(lock, "require_writer", lambda: lease)
    monkeypatch.setattr(auto, "_now", lambda: NOW)
    cfg = dict(configured=True, enabled=True, trial_from_date=NOW.date(), trial_until_date=NOW.date(), wrap_up=(7, 20))
    monkeypatch.setattr(auto.routine_config, "load_drain", lambda: cfg)
    monkeypatch.setattr(registry, "get_registry", lambda: stories.REGISTRY)
    monkeypatch.setattr(delivery, "coverage", lambda day: [])
    monkeypatch.setattr(heartbeat, "_load_state", lambda *a: (board(), None))
    monkeypatch.setattr(story_pages, "current_brief", lambda t: SimpleNamespace(brief_id="ib"))
    monkeypatch.setattr(story_pages, "current_pages", lambda **kw: ({}, []))
    monkeypatch.setattr(leads, "load", lambda: s)
    monkeypatch.setattr(leads, "save", lambda value: None)
    ledger = [tl.LedgerCount(k, k, 0) for k in tl.ROUND_KEYS]
    monkeypatch.setattr(sd, "collect_round_ledger", lambda now: ledger)
    return s, cfg, lease, ledger


def test_no_open_with_missing_work_or_wrong_role(monkeypatch, scheduled):
    s, cfg, lease, ledger = scheduled
    ledger.pop()
    with pytest.raises(ValueError, match="例行查證"):
        auto.start("ZZZZ", QUERY)
    for count in (None, 1):
        ledger.append(tl.LedgerCount(tl.ROUND_KEYS[-1], "沒做完", count))
        with pytest.raises(ValueError, match="例行查證"):
            auto.start("ZZZZ", QUERY)
    cfg.update(enabled=False)
    with pytest.raises(ValueError, match="試跑"):
        auto.start("ZZZZ", QUERY)
    monkeypatch.setenv(lock.OWNER_ENV, lock.SCHEDULED_OWNER)
    with pytest.raises(lock.WriterOwnerRefused):
        auto.start("ZZZZ", QUERY)
    assert not s["leads"]


def test_open_and_recheck_on_submission(monkeypatch, scheduled):
    s, cfg, lease, ledger = scheduled
    lid = auto.start("ZZZZ", QUERY)
    assert s["leads"][lid]["status"] == "triaged_go"
    auto.require_assignment("ZZZZ", CID, "ib")
    for args in [("ZZZZ", CID, "old"), ("ZZZZ", "other", "ib"), ("LITE", CID, "ib")]:
        with pytest.raises(ValueError):
            auto.require_assignment(*args)
    lease.update(lease_id="two")
    with pytest.raises(ValueError):
        auto.require_assignment("ZZZZ", CID, "ib")
    lease.update(lease_id="one")
    cards = {}
    monkeypatch.setattr(three_lines, "current_cards", lambda: (cards, []))
    with pytest.raises(ValueError, match="三條線"):
        auto.require_assignment("ZZZZ", CID, "ib", story=True)
    cards[CID] = dict(writer_owner=lock.DRAIN_OWNER, ticker="ZZZZ", created_at=NOW.isoformat(), brief_id="before")
    auto.require_assignment("ZZZZ", CID, "ib", story=True)
    s["leads"][lid]["status"] = "parked"
    with pytest.raises(ValueError):
        auto.require_assignment("ZZZZ", CID, "ib")
    with pytest.raises(ValueError, match="上限"):
        auto.start("ZZZZ", QUERY)


def test_resume_only_one_debt_next_day(monkeypatch, scheduled):
    s, cfg, lease, ledger = scheduled
    lid = auto.start("ZZZZ", QUERY)
    next_day = NOW + timedelta(days=1)
    cfg.update(trial_until_date=next_day.date())
    lease.update(lease_id="next")
    monkeypatch.setattr(auto, "_now", lambda: next_day)
    monkeypatch.setattr(heartbeat, "_load_state", lambda *a: (dict(board(), today=str(next_day.date())), None))
    ledger[:] = [tl.LedgerCount(k, k, int(k == "todo.leads")) for k in tl.ROUND_KEYS]
    assert auto.start("ZZZZ", QUERY) == lid
    assert len(s["leads"][lid]["scheduled_sessions"]) == 2
    auto.require_assignment("ZZZZ", CID, "ib")


def test_week_bound_and_manual_does_not_count():
    store = leads.empty_store()
    leads.register(store, source=tl.DEEP_DIVE_SOURCE, url="deep-dive://USER/other", seen_at=NOW.isoformat())
    for days, ticker in ((2, "AA"), (1, "BB")):
        lid = auto._register(store, ticker, QUERY, NOW - timedelta(days=days), "test")
        store["leads"][lid]["status"] = "parked"
    with pytest.raises(ValueError, match="上限"):
        auto._register(store, "CC", QUERY, NOW, "test")
    assert auto._register(store, "CC", QUERY, NOW + timedelta(days=4), "test")


def test_story_write_requires_assignment(tmp_path, monkeypatch, scheduled):
    folder = stories._layout(tmp_path)
    with pytest.raises(story_pages.ContractViolation, match="排程交故事拒收"):
        stories._add(tmp_path, folder)
    assert not stories._ledger(tmp_path).exists() and not stories._page_dir(tmp_path).exists()
    auto.start("ZZZZ", QUERY)
    monkeypatch.setattr(story_pages, "current_brief", lambda t: stories.BRIEF)
    card = dict(writer_owner=lock.DRAIN_OWNER, ticker="ZZZZ", created_at=NOW.isoformat())
    monkeypatch.setattr(three_lines, "current_cards", lambda: ({CID: card}, []))
    assert stories._add(tmp_path, folder)[0]["brief_id"] == stories.BRIEF.brief_id


def test_zero_left_does_not_cancel_an_error(tmp_path, monkeypatch):
    monkeypatch.setattr(sd, "collect_round_ledger", lambda now: [tl.LedgerCount(k, k, 0) for k in tl.ROUND_KEYS])
    for status, stop in (("ok", "error"), ("timeout", None), ("ok", "quota")):
        rec = sd.round_fields(status, None, finished=NOW, cfg={}, reported=stop)
        assert rec["round_left"] == [] and rec["stopped_why"]
        rec.update(status=status, finished_at=NOW.isoformat(), started_at=NOW.isoformat(), stop_reported=stop)
        sd.record_path("run", NOW.date(), tmp_path).write_text(json.dumps(rec))
        assert "跑完" not in sd.describe_day(NOW.date(), out_dir=tmp_path)
        assert not sd._round_done(NOW.date(), tmp_path)
        current, _ = tl.latest_round(today=NOW.date(), out_dir=tmp_path)
        assert "無法確認研究完成" in tl.next_prompt({}, record=current)


def test_story_quote_glob_and_skipped_cold_read_rejected(tmp_path, scheduled):
    folder = stories._layout(tmp_path)
    (folder / sns.FILE).write_bytes((folder / "source_excerpt.txt").read_bytes())
    stories._edit_decl(folder, quote_sources=[f"{stories.RELATIVE.as_posix()}/*.json"])
    report = story_pages.check_folder(folder, **stories._kw(tmp_path))
    assert "W6" in stories._codes(report.warnings)
    assert not any(p.endswith(sns.FILE) for p in report.quote_files)
    with pytest.raises(story_pages.ContractViolation, match="長引文"):
        stories._add(tmp_path, folder)
    stories._edit_decl(folder, cold_read={"skipped": "未執行"})
    with pytest.raises(story_pages.ContractViolation, match="冷讀"):
        stories._add(tmp_path, folder)
    assert not stories._ledger(tmp_path).exists()


def test_story_borrow_without_scheduled_owner_still_refused(tmp_path, monkeypatch, scheduled):
    folder = stories._layout(tmp_path)
    monkeypatch.delenv(lock.OWNER_ENV)
    with pytest.raises(story_pages.ContractViolation, match=lock.OWNER_ENV):
        stories._add(tmp_path, folder)
    assert not stories._ledger(tmp_path).exists()


def test_story_maintenance_only_when_needed(tmp_path, monkeypatch, scheduled):
    folder = stories._layout(tmp_path)
    # 只在暫存資料夾建立上一輪的互動舊頁，對版時還原排程身分與借鎖。
    with monkeypatch.context() as m:
        m.delenv(lock.OWNER_ENV)
        m.delenv(lock.BORROW_ENV)
        old, _ = stories._add(tmp_path, folder)
    monkeypatch.setattr(story_pages, "current_pages", lambda **kw: ({CID: old}, []))
    with pytest.raises(story_pages.ContractViolation, match="舊版敘事自己登記"):
        stories._rebind(tmp_path, briefs=(stories.BRIEF, stories.NEWER),
                        watch_loader=stories._sourced(f"brief:{stories.BRIEF.brief_id}#1"))
    stories._edit_decl(folder, brief_id=stories.NEWER.brief_id)
    monkeypatch.setattr(story_pages, "current_brief", lambda *a, **kw: stories.NEWER)
    record, _ = stories._add(tmp_path, folder, briefs=(stories.BRIEF, stories.NEWER))
    assert record["supersedes_id"] == old["page_id"]


def test_sns_question_only_no_duplicate_or_quote(tmp_path):
    s = leads.empty_store()
    text = "範例精密已開始送樣測試。範例精密第二季量產出貨。範例精密目標價提高兩成。範例精密收盤價 100 元，明天衝 120 元。"
    lid, _ = leads.register(s, source="x:source", url="https://x.com/source/status/330", raw_text=text)
    s["leads"][lid]["status"] = "triaged_go"
    rows = [dict(post_id=pid, text=text, handle="h") for pid in ("330", "331")]
    (tmp_path / "shadow_posts.jsonl").write_text("\n".join(map(json.dumps, rows)))
    one = stories.REGISTRY.company(CID)
    data = sns.collect(CID, {CID: one}, stories.REGISTRY, store=s, scout=tmp_path)
    assert len({r["claim_id"] for r in data["questions"]}) == 2
    assert all(r["published"] is None and r["lead"] == lid for r in data["questions"])
    assert data["counts"]["repeated_text"] == 2 and data["counts"]["missing_or_duplicate"] == 1
    (tmp_path / sns.FILE).write_text(text, encoding="utf8")
    (tmp_path / "MANIFEST.md").write_text("- " + sns.FILE)
    assert sns.FILE not in detective.listed_files(tmp_path)
    assert detective.make_reader(tmp_path)(sns.FILE) is None


def test_weekly_public_only(monkeypatch):
    store, sent = leads.empty_store(), []
    post = dict(username="klu_jfk", permalink="https://threads.net/@klu_jfk/post/abc", text="供應鏈待核")

    def get(url, **options):
        assert url.startswith("https://graph.threads.com/") and not options["allow_redirects"]
        assert "secret-value" not in str(options["params"])
        sent.append(1)
        return SimpleNamespace(status_code=200, json=lambda: dict(data=[post, post, dict(post, username="else")],
                                                                  paging={"next": "https://else.example/"}))
    monkeypatch.delenv(threads.TOKEN, raising=False)
    threads.harvest(store, now=NOW, get=get)
    assert not sent and not store["leads"]
    monkeypatch.setenv(threads.TOKEN, "secret-value")
    for days in (0, 1, 6, 7):
        threads.harvest(store, now=NOW + timedelta(days=days), get=get)
    assert len(sent) == 2 and len(store["leads"]) == 1
    r = next(iter(store["leads"].values()))
    assert r["source_class"] == "secondary" and r["status"] == "pending" and not r["published_at"]
    assert store["source_state"][threads.SOURCE]["truncated"]
    assert "secret-value" not in str(store)
    threads.harvest(store, now=NOW + timedelta(days=14), get=lambda *a, **kw: SimpleNamespace(status_code=403))
    assert store["harvest_log"][-1]["result"] == "fetch_failed"

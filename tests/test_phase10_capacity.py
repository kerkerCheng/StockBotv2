"""10F.4 研究對帳與容量，同一批即使改分工也不能變更原題。"""
from __future__ import annotations

import copy
import json
from datetime import datetime, timedelta, timezone
import threading

import pytest

from crons import daily_task as dt, scheduled_drain
from crons.codex_drain_executor import Activity
from crons.llm_step import LlmOutcome
from engine_b import coverage_review as coverage, research_handoff as rh, routine_config
from engine_b import semantic_prescreen as sp
from engine_b.lead_state import digest

KEY = "lead_" + "a" * 32


def row(k):
    return {"lead_id": k, "source": "mops:1234.TW", "url": "https://example.org/news", "title": "取得設備"}


def sample(monkeypatch, tmp_path):
    watches = [dict(watch_id=f"ew_{i}", condition=f"問題{i}", status="fired", kind=sp.ew.SEMANTIC_KIND,
                    woken_by={"lead_id": KEY}, expires="2027-01-01") for i in range(2)]
    leads = {KEY: row(KEY)}
    monkeypatch.setattr(sp, "screen_pairs", lambda *_: [
        dict(watch=w, condition=w["condition"], lead_id=KEY, pair="current") for w in watches])
    monkeypatch.setattr(sp.ew, "load_config", lambda: dict(prescreen_segment_chars=5,
                        prescreen_segment_overlap_chars=1, prescreen_fetch_minutes=2))
    batch = sp.prepare({}, leads, run_id="run", text_dir=tmp_path, fetcher=lambda _: lambda: "一二三四五六七八九十")
    stamp = datetime.fromisoformat(batch["handoff"]["at"])
    batch["run_date"] = stamp.astimezone(rh.TPE).date().isoformat()
    watches[0]["judgments"] = [{"lead_id": KEY, "touches": "no", "at": stamp.isoformat()}]
    return batch, watches, leads, stamp


def seal(batch):
    book = batch["handoff"]
    book.pop("input_digest", None)
    book["input_digest"] = digest([batch["run_id"], batch["counts"], batch["items"], book])


def test_one_file_many_questions(monkeypatch, tmp_path):
    b, w, l, now = sample(monkeypatch, tmp_path)
    saved = copy.deepcopy((b, w, l))
    result = rh.reconcile(b, w, l, directory=tmp_path, now=now)
    assert result["counts"] == {"同鍵有紀錄": 1, "仍在原等待": 1}
    assert (b, w, l) == saved
    w[1]["status"] = "active"
    assert rh.reconcile(b, w, l, directory=tmp_path, now=now)["counts"]["另核下游承接"] == 1
    w[0]["judgments"] *= 2
    assert rh.reconcile(b, w, l, directory=tmp_path, now=now)["counts"]["重複待核"] == 1
    with pytest.raises(ValueError):
        rh.reconcile(b, w, l, directory=tmp_path, now=now-timedelta(seconds=1))


@pytest.mark.parametrize("case", ["old", "future", "different", "new_question", "new_body", "restricted",
                                  "missing", "duplicate", "reorder", "wrong_version", "new_title", "new_target"])
def test_no_credit_for_unverified_pair(monkeypatch, tmp_path, case):
    b, w, l, now = sample(monkeypatch, tmp_path)
    j = w[0]["judgments"][0]
    if case in ("old", "future"):
        j["at"] = (now + timedelta(seconds=1 if case == "future" else -1)).isoformat()
    elif case == "different":
        j["lead_id"] = "other"
    elif case == "new_question":
        w[0]["condition"] = "新問題"
    elif case == "new_target":
        w[0]["source_ref"] = "new"
    elif case == "new_body":
        (tmp_path / f"{KEY}.txt").write_text("改版", encoding="utf8")
    elif case == "new_title":
        l[KEY]["title"] = "新版"
    elif case == "restricted":
        l[KEY]["refs"] = {"trace_storage_permission": "local_only"}
    else:
        if case == "missing":
            b["items"].pop(0)
        elif case == "duplicate":
            b["items"].append(b["items"][0])
        elif case == "reorder":
            b["items"].reverse()
        else:
            b["items"][0]["text_sha256"] = "other"
        seal(b)
    result = rh.reconcile(b, w, l, directory=tmp_path, now=now)
    assert not result["counts"].get("同鍵有紀錄") and result["pairs"] == 2


def test_no_fetcher_and_replaced_batch(monkeypatch, tmp_path):
    b, w, l, now = sample(monkeypatch, tmp_path)
    b["items"] = []
    with pytest.raises(ValueError):
        rh.reconcile(b, w, l, directory=tmp_path, now=now)
    b["counts"]["no_fetcher"] = 2
    seal(b)
    assert rh.reconcile(b, w, l, directory=tmp_path, now=now)["counts"] == {"未取文": 2}
    stamp = b["run_date"]
    (tmp_path / f"prescreen_batch_{stamp}.json").write_text(json.dumps(b))
    (tmp_path / f"daily_run_{stamp}.json").write_text(json.dumps(
        {"run_id": "different", "date": stamp, "status": "completed"}))
    assert "problem" in rh.summary(stamp, tmp_path)


def test_today_reader_rechecks_permission_and_run(monkeypatch, tmp_path):
    from engine_b import leads
    folder = tmp_path/"heartbeat"
    folder.mkdir()
    b, w, live, when = sample(monkeypatch, tmp_path/"semantic_text")
    monkeypatch.setattr(rh.ew, "load_watches", lambda **kw: {"watches": w})
    monkeypatch.setattr(leads, "load", lambda: {"leads": live})
    day = b["run_date"]
    (folder / f"prescreen_batch_{day}.json").write_text(json.dumps(b))
    record = dict(date=day, run_id="run", status="completed", started_at=when.isoformat(),
                  writer_lock={"released_at": when.isoformat()},
                  steps=[{"key": k, "status": "ok"} for k in ("10a_prescreen_prepare",
                         "10b_integrity_after_prescreen", "17_finalize")],
                  finished_at=when.isoformat())
    path = folder / f"daily_run_{day}.json"
    path.write_text(json.dumps(record))
    assert len(rh.current(day, folder, document=KEY)["conditions"]) == 2
    live[KEY]["refs"] = {"trace_storage_permission": "local_only"}
    result = rh.current(day, folder, document=KEY)
    assert not result["conditions"] and result["receipts"] == {"single": 1, "absent": 1}
    assert result["counts"] == {"限制或原件待核": 2}
    path.write_text(json.dumps(dict(record, started_at=(when+timedelta(seconds=1)).isoformat())))
    assert rh.summary(day, folder) == {"problem": "ValueError"}


@pytest.mark.parametrize("field,value", [("triage_parallel", 0), ("poll_parallel", 3),
                                         ("poll_parallel", True), ("poll_chunk_size", 2)])
def test_config_does_not_allow_more_lanes(tmp_path, field, value):
    data = json.loads(routine_config.DEFAULT_CONFIG.read_bytes())
    data["llm"][field] = value
    p = tmp_path/"bad_config"
    p.write_text(json.dumps(data))
    with pytest.raises(ValueError, match=field):
        routine_config.load_llm(p)


def test_elapsed_interval_has_disjoint_categories_and_unknowns():
    ticks = iter([0, 2, 3, 4, 8, 9, 10])
    timer = Activity(lambda: next(ticks))
    for kind, key, tool in [("started", "w", "web_search"), ("started", "c", "command_execution"),
                            ("completed", "w", "web_search"), ("completed", "c", "command_execution"),
                            ("completed", "missing", "file_change")]:
        timer.observe({"type": "item." + kind, "item": {"id": key, "type": tool, "command": "private content"}})
    r = timer.report()
    assert r["seconds"] == {"unattributed": 4, "web_search": 1, "overlap": 1, "command": 4}
    assert r["unmatched"] == 1 and sum(r["seconds"].values()) == r["elapsed"]
    assert "private" not in str(r)


def test_health_marks_incomplete_separately(tmp_path):
    day = datetime.now().date()
    rec = {"status": "ok", "round_left": [{}], "stopped_why": "early", "reported_blocker": "取件",
           "question_audit": {"pairs": 9, "counts": {"同鍵有紀錄": 7, "仍在原等待": 2},
                              "receipts": {"single": 7, "absent": 2}},
           "activity": {"seconds": {"web_search": 120, "unattributed": 500}, "unmatched": 0}}
    scheduled_drain._save(scheduled_drain.record_path("run", day, tmp_path), rec)
    line = scheduled_drain.describe_day(day, out_dir=tmp_path)
    assert all(s in line for s in ["早於收工", "交接共 9 組", "2 組無逐筆紀錄", "卡在取件", "網搜 2.0 分"])


def test_one_document_many_questions_in_status(tmp_path):
    day = datetime.now().date()
    audit = {"pairs": 241, "document_count": 10, "counts": {"題文或來源已變": 196, "原題限制待核": 45},
             "receipts": {"single": 207, "absent": 34}}

    def render():
        rec = {"status": "ok", "round_left": [{}], "stopped_why": "time", "question_audit": audit}
        scheduled_drain._save(scheduled_drain.record_path("run", day, tmp_path), rec)
        return scheduled_drain.describe_day(day, out_dir=tmp_path)

    assert "交接 10 份文件共 241 組｜34 組無逐筆紀錄（合讀另核）｜207 組有紀錄，版本或限制待核" in render()
    audit.update(pairs=4, document_count=1, counts={"同鍵有紀錄": 2, "重複待核": 1, "仍在原等待": 1},
                 receipts={"single": 2, "multiple": 1, "absent": 1})
    assert "1 組無逐筆紀錄（合讀另核）｜1 組紀錄重複待核" in render()
    audit["receipts"].pop("multiple")
    assert "逐題交接未核" in render() and "組無逐筆紀錄" not in render()
    audit.update(counts={"同鍵有紀錄": 4}, receipts={"single": 4})
    assert "交接" not in render() and "尚有未完" in render()
    audit["document_count"] = 5
    assert "逐題交接未核" in render()


@pytest.mark.parametrize("mode", ["open", "pending", "watch", "missing", "zero", "history_unknown"])
def test_background_preview_uses_drain_without_issuing_work(tmp_path, monkeypatch, capsys, mode):
    from engine_b import cli, event_watch, history_review, leads
    from tests.test_phase10_thin import subject

    path = tmp_path / "leads"
    store = leads.empty_store()
    lid, watch = subject(store)
    if mode == "pending":
        leads.register(store, source="x:test", url="https://example.org/news",
                       seen_at=datetime.now(timezone.utc).isoformat())
    if mode == "watch":
        watch.update(status="fired")
    leads.save(store, path)
    monkeypatch.setattr(leads, "DEFAULT_LEADS_PATH", path)
    monkeypatch.setattr(cli, "_held", lambda **kwargs: pytest.fail("不應讀取持股"))
    def registry(**kwargs):
        if mode == "missing":
            raise OSError
        return {"watches": [watch]}

    def roster():
        if mode == "history_unknown":
            raise ValueError
        return {lid: {}}

    monkeypatch.setattr(event_watch, "load_watches", registry)
    monkeypatch.setattr(history_review, "manifest", roster)
    monkeypatch.setattr(history_review, "outstanding", lambda *_: [])
    before = path.read_bytes()
    args = ["--leads", str(path), "drain", "--limit", "0" if mode == "zero" else "12"]
    assert cli.main(args + ["--background-preview"]) == 0
    output = capsys.readouterr()
    report = json.loads(output.out)
    assert report["mode"] == "preview"
    assert lid not in output.out and "token" not in output.out and "補查盤點" not in output.err
    assert path.read_bytes() == before
    if mode == "missing":
        assert report["available"]["早期"] is None and report["available"]["跨題"] is None
    if mode == "history_unknown":
        assert report["available"]["歷史"] is None
    if mode in {"pending", "watch", "missing", "zero"}:
        assert not any(report["batch"].values())
        assert report["blockers"] or report["limit"] == 0
    else:
        assert report["early"] == report["early_batch"] == {"首查": 1}
        assert cli.main(args + ["--supplements", "--json", "--tracked", ""]) == 0
        items = json.loads(capsys.readouterr().out)
        assert len(items) == sum(report["batch"].values()) == 1
        assert items[0]["kind"] == "early_probe" and items[0]["lead"]["lead_id"] == lid


@pytest.mark.parametrize("mode", ["missing", "invalid", "empty", "history_partial", "history_done"])
def test_background_preview_requires_actual_registries(tmp_path, monkeypatch, capsys, mode):
    from engine_b import cli, event_watch, history_review, leads

    path = tmp_path / "leads.json"
    if mode == "invalid":
        path.write_text("not JSON")
    elif mode != "missing":
        store = leads.empty_store()
        if mode == "history_done":
            lid, _ = leads.register(store, source="x:test", url="https://example.org/old")
            store["leads"][lid]["status"] = "parked"
        leads.save(store, path)
    monkeypatch.setattr(leads, "DEFAULT_LEADS_PATH", path)
    monkeypatch.setattr(event_watch, "load_watches", lambda **kw: {"watches": []})
    monkeypatch.setattr(cli, "_held", lambda **kw: pytest.fail("不可讀持股"))
    # 走真正的缺檔讀取路徑。已完成的情形有名冊，但無一題尚待回閱。
    manifest = history_review.manifest
    monkeypatch.setattr(history_review, "manifest", lambda: manifest(root=tmp_path))
    if mode in {"history_done", "history_partial"}:
        key = lid if mode == "history_done" else "absent"
        monkeypatch.setattr(history_review, "manifest", lambda: {key: {}})
        monkeypatch.setattr(history_review, "outstanding", lambda *_: [])
    result = cli.main(["--leads", str(path), "drain", "--limit", "12", "--background-preview"])
    output = capsys.readouterr()
    if mode in {"missing", "invalid"}:
        assert result == 2 and not output.out and "線索名冊未核" in output.err
        assert path.exists() == (mode == "invalid")
        return
    report = json.loads(output.out)
    assert result == 0 and report["available"]["早期"] == 0
    if mode == "history_done":
        assert report["unknown"] == [] and report["available"]["歷史"] == 0
    else:
        assert report["unknown"] == ["歷史"] and report["available"]["歷史"] is None
        assert report["shared_leads"] is None and "歷史回閱名冊未核" in output.err


@pytest.mark.parametrize("case", ["primary", "published", "original", "token", "valid"])
def test_early_handoff_uses_actual_evidence_and_shared_public_check(tmp_path, monkeypatch, case):
    from types import SimpleNamespace
    from engine_b import early_research as er, event_watch, leads
    from crons import brief_research, early_cards

    monkeypatch.setattr(event_watch, "WATCHES_PATH", tmp_path / "watch.json")
    s = leads.empty_store()
    now = datetime.now(er.TPE)
    future = (now.date() + timedelta(days=3)).isoformat()
    lid, _ = leads.register(s, source="x:test", url="https://example.org/post", raw_text="公開原文",
                            published_at=future if case == "published" else None)
    leads.triage(s, lid, go=True, tier=1, reason="查證公開採購",
                 classification=dict(content_type="structural_fact", decision_impact="structure_change"))
    ref = dict(trace_status="partial", trace_requires_user="false", trace_trigger_kind="date",
               trace_gap="not_disclosed", trace_next_trigger="查買方採購公告", parked_reason="未具名",
               research_change="模組廠｜尚未點名誰供貨", early_question="外購誰的零件？",
               early_source="客戶公告第二頁", early_disproof="買方自製", early_confirm="量產採購單",
               primary_url="https://example.org/first")
    if case == "original":
        ref["trace_original_date"] = future
    if case == "token":
        ref["trace_original_url"] = "https://example.org/private?token=DEMO"
    leads.advance(s, lid, "parked", ref=ref)
    w = event_watch.load_watches()["watches"]
    now = datetime.now(er.TPE) + timedelta(seconds=2)
    [first] = er.tasks(s, w, now)[0]
    token = first["token"]
    answer = "｜續查｜https://example.org/second-report｜第二份限定結論｜另查第二份附件"
    if case == "primary":
        leads.annotate_refs(s, lid, refs={"primary_url": "https://example.org/second"})
        [second] = er.tasks(s, w, now)[0]
        assert second["token"] != token
        with pytest.raises(ValueError):
            leads.annotate_refs(s, lid, refs={"early_check": token + answer})
        token = second["token"]
    if case != "valid":
        with pytest.raises(ValueError):
            leads.annotate_refs(s, lid, refs={"early_check": token + answer.replace("續查", "等事件")})
    leads.annotate_refs(s, lid, refs={"early_check": token + answer})
    if case == "primary":
        leads.annotate_refs(s, lid, refs={"primary_url": ref["primary_url"]})
    later = now + timedelta(days=1)
    [next_item] = er.tasks(s, w, later)[0]
    checked, _ = brief_research.verify_early(s, w, later)
    [card] = early_cards.project(s, w, {}, SimpleNamespace(since=now - timedelta(days=1), until=later))["cards"]
    if case == "valid":
        assert next_item["previous"]["result"] == card["checked"] == "第二份限定結論"
        assert next_item["next"] == card["next"] == "另查第二份附件"
        return
    if case != "primary":
        assert checked[lid][1][1] == ("公開條件未核" if case == "token" else "版本或時間未核")
    assert next_item["next"] == ref["trace_next_trigger"] and next_item["previous"]["unverified"]
    assert not card["checked"] and not card["evidence"]
    for term in ("第二份限定結論", "另查第二份附件", "second-report", "DEMO"):
        assert term not in str(next_item) and term not in str(card)


@pytest.mark.parametrize("action", ["等事件", "續查", "受阻"])
def test_legacy_attempt_keeps_rotation_without_reusing_answer(action):
    from engine_b import early_research as er
    from crons import early_cards
    from tests.test_phase10_thin import NOW, subject, value
    from types import SimpleNamespace

    s = {"leads": {}}
    lid, watch = subject(s)
    [task] = er.tasks(s, [watch], NOW)[0]
    er.record(s, lid, value(task["token"], action), watches=[watch], now=NOW)
    check = s["leads"][lid]["early_checks"][0]
    check.pop("basis")
    check.pop("event_basis", None)
    next_day = NOW + timedelta(days=1)
    assert not er.tasks(s, [watch], NOW)[0]
    [card] = early_cards.project(s, [watch], {}, SimpleNamespace(since=NOW, until=next_day))["cards"]
    assert not card["checked"] and not card["evidence"] and "上次追查待核" in card["status"]
    batch = er.tasks(s, [watch], next_day)[0]
    if action == "等事件":
        assert not batch and "等事件" in card["status"]
    else:
        [item] = batch
        assert item["previous"] == {"at": check["at"], "action": action, "unverified": True}
        assert item["next"] == task["next"] and check["next"] not in str(item)
        er.record(s, lid, value(item["token"], "續查"), watches=[watch], now=next_day)
        assert er.tasks(s, [watch], next_day + timedelta(days=1))[0][0]["previous"]["result"] == check["result"]


def test_two_offline_batches_yield_to_new_work_without_manual_help(tmp_path, monkeypatch, capsys):
    from engine_b import cli, event_watch, history_review, leads
    from tests.test_phase10_coverage import example
    from tests.test_phase10_thin import subject, value

    store = leads.empty_store()
    watches = [subject(store, i)[1] for i in range(4)]
    for kind, size in (("轉述", 12), ("跨題", 4)):
        for i in range(size):
            example(store, kind, f"https://example.org/{size}/{i}")
    roster = {}
    for i in range(4):
        lid, _ = leads.register(store, source="x:history", url=f"https://example.org/history/{i}")
        store["leads"][lid].update(status="parked", recall=dict(campaign=history_review.CAMPAIGN,
                                                               follow="查原件"))
        roster[lid] = dict(version=f"history-{i}")
    path = tmp_path / "leads.json"
    monkeypatch.setattr(leads, "DEFAULT_LEADS_PATH", path)
    monkeypatch.setattr(event_watch, "load_watches", lambda **kw: {"watches": watches})
    monkeypatch.setattr(history_review, "manifest", lambda: roster)
    monkeypatch.setattr(cli, "_held", lambda **kw: pytest.fail("不應連線"))
    cmd = ["--leads", str(path), "drain", "--limit", "12"]

    def batch(blocked=False):
        leads.save(store, path)
        before = path.read_bytes()
        assert cli.main(cmd + ["--background-preview"]) == 0
        report = json.loads(capsys.readouterr().out)
        assert cli.main(cmd + ["--supplements", "--json", "--tracked", ""]) == 0
        items = json.loads(capsys.readouterr().out)
        assert path.read_bytes() == before and not report["unknown"]
        if blocked:
            assert report["blockers"] and sum(report["batch"].values()) == 0 and not items
        else:
            assert report["batch"] == {"早期": 2, "轉述": 6, "跨題": 2, "歷史": 2}
            assert len(items) == len({x["lead"]["lead_id"] for x in items}) == 12
        return items

    first = batch()
    assert first == batch()
    for item in first:
        lead = item["lead"]
        if item["kind"] == "early_probe":
            refs = {"early_check": value(lead["token"])}
        elif item["kind"] == "recall_review":
            refs = {"recall_outcome": "模擬原件｜核完｜無新增"}
        else:
            refs = {"coverage_check": lead["token"] + "｜受阻｜https://example.org/original｜附件｜限流｜另查公告"}
        leads.annotate_refs(store, lead["lead_id"], refs=refs)
    assert not {x["lead"]["lead_id"] for x in first} & {x["lead"]["lead_id"] for x in batch()}
    leads.register(store, source="x:test", url="https://example.org/new")
    batch(blocked=True)


def test_new_document_reopens_the_question_without_copying_its_old_wait():
    from engine_b import early_research as er
    from tests.test_phase10_thin import split_question, NOW

    store, row, watches, _ = split_question(action="等事件")
    later = NOW + timedelta(days=1)
    assert not er.tasks(store, watches, later)[0]
    row["refs"]["primary_url"] = "https://example.org/changed"
    [item] = er.tasks(store, watches, later)[0]
    assert item["previous"]["unverified"] and "追公開招標" not in str(item)
    row["refs"].pop("primary_url")
    assert not er.tasks(store, watches, later)[0]


def test_early_recheck_handoff_keeps_the_last_verified_attempt_only():
    from engine_b import early_research as er
    from tests.test_phase10_thin import NOW, split_question

    store, row, watches, _ = split_question()
    later = NOW + timedelta(days=1)
    [item] = er.tasks(store, watches, later)[0]
    assert item["previous"]["result"] == "第 3 頁只到模組"
    assert item["previous"]["action"] == "續查" and item["next"] == "追公開招標"
    assert "version" not in item["previous"]
    er.record(store, item["lead_id"], item["token"] + "｜受阻｜https://example.org/new｜原件無法載入｜走交易所附件",
              now=later, watches=watches)
    assert not er.tasks(store, watches, later)[0]
    tomorrow = later + timedelta(days=1)
    [item] = er.tasks(store, watches, tomorrow)[0]
    assert item["previous"]["action"] == "受阻" and "第 3 頁" not in str(item)
    assert item["previous"]["source"].endswith("/new")
    watches[0]["retargets"] = ["changed"]
    [item] = er.tasks(store, watches, tomorrow)[0]
    assert "result" not in item["previous"] and "source" not in item["previous"]
    assert "走交易所附件" not in str(item)
    row["refs"]["trace_storage_permission"] = "local_only"
    assert not er.tasks(store, watches, tomorrow)[0]


@pytest.mark.parametrize("room", range(14))
def test_capacity_does_not_steal_small_batch_or_duplicate(room):
    day = datetime.now().date()
    groups = {kind: [row(f"{kind}{i}") for i in range(10)] for kind in ("轉述", "跨題")}
    early = [row("e1"), row("e2"), row("e3")]
    history = [row("轉述0"), row("e1"), *[row(f"h{i}") for i in range(20)]]
    a, b, c = coverage.allocate(groups, early, history, room=room, day=day)
    assert len({i["lead_id"] for i in a+b+c}) == len(a+b+c) == min(12, room)
    if room <= 6:
        assert len(a) == min(1, room)
        assert b == coverage.select(groups, max(0, room-1), history=True, day=day)
    if room >= 7:
        assert len(a) == 2 and sum(x["lead_id"].startswith("跨題") for x in b) == 2
        assert len(c) >= (1 if room == 7 else 2)
    if room >= 12:
        assert [len(a), len(b), len(c)] == [2, 8, 2]

@pytest.mark.parametrize("kind", ["triage", "poll"])
@pytest.mark.parametrize("failure", ["none", "bad_id", "denied", "partial", "deadline", "same_session",
                                     "timeout_reuse", "malformed_reuse", "residue", "instruction"])
def test_dual_call_order_and_attribution(tmp_path, monkeypatch, kind, failure):
    monkeypatch.setattr(dt, "INSTRUCTION_FILES", ("test-instruction.md",))
    now = [datetime.now(timezone.utc)]
    first = threading.Event()
    barrier = threading.Barrier(2, timeout=4)
    dirs = {}
    ident = "watch_id" if kind == "poll" else "lead_id"
    out = "results" if kind == "poll" else "items"

    def fake(prompt, *, cwd, observe=None, **kwargs):
        n = next(n for n in range(3) if f"ZZ{n}" in prompt)
        dirs[n] = cwd
        if n < 2:
            barrier.wait()
        if n == 0:
            assert first.wait(4)
        if n == 1:
            if failure == "deadline":
                now[0] += timedelta(hours=1)
            if failure in ("residue", "instruction"):
                for folder in dirs.values():
                    (folder / "sentinel.txt" if failure == "residue" else
                     folder.parent / "test-instruction.md").write_text("keep")
            first.set()
        if observe:
            observe({"type": "assistant", "message": {"content": [
                {"type": "tool_use", "name": "WebSearch", "id": "q", "input": {"query": f"query{n}"}}]}})
            observe({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "q"}]},
                     "tool_use_result": {"searchCount": 1,
                                         "results": [{"content": [{"url": f"https://x.test/{n}"}]}]}})
        if n == 0 and failure in ("denied", "partial"):
            return LlmOutcome(status="timeout" if failure == "partial" else "capability_violation")
        if n == 0 and failure in ("timeout_reuse", "malformed_reuse"):
            return LlmOutcome(status="timeout" if failure == "timeout_reuse" else "ok",
                              structured={}, session_id="s1", init={})
        session = "s" if failure == "same_session" else f"s{n}"
        item = {ident: f"ZZ{1 if failure == 'bad_id' else n}"}
        return LlmOutcome(status="ok", session_id=session, init={}, structured={out: [item]})

    run = dt.DailyRun(out_dir=tmp_path/"out", clock=lambda: now[0], llm_runner=fake)
    run.llm = dict(routine_config.load_llm(), executor="claude", cwd_path=tmp_path/"work",
                   triage_chunk_size=1, poll_parallel=2, triage_parallel=2)
    run.deadline = now[0] + timedelta(minutes=30)
    spec = run._llm_task(kind)
    spec["batch"].parent.mkdir(parents=True, exist_ok=True)
    rows = [{ident: f"ZZ{i}"} for i in range(3)]
    if failure in ("partial", "timeout_reuse", "malformed_reuse"):
        if kind == "triage":
            rows[0]["recall_input"] = True
        else:
            rows[0]["watch_id"] = "issuer:ZZ0"
    spec["batch"].write_text(json.dumps({"run_id": run.run_id, spec["batch_key"]: rows}))
    run._llm_propose(next(s for s in run.steps if s.llm_task == kind), now[0])
    r = run.record["steps"][-1]
    assert r["max_in_flight"] == 2 and dirs[0] != dirs[1]
    if failure in ("denied", "same_session", "deadline", "bad_id", "timeout_reuse",
                   "malformed_reuse", "residue", "instruction"):
        assert r["status"] != "ok" and not spec["result"].exists()
        if failure.endswith("_reuse"):
            assert "同一回合" in r["error"]
            assert [c["session_id"] for c in r["calls"][:2]] == ["s1", "s1"]
            assert r["calls"][0]["status"] != "ok" and r["calls"][1]["status"] == "ok"
        if failure in ("residue", "instruction"):
            assert len(dirs) == 2 and len(r["calls"]) == 2 and r["not_run_items"] == 1
            assert (dirs[0]/"sentinel.txt" if failure == "residue" else tmp_path/"test-instruction.md").exists()
        if failure == "deadline":
            assert r["not_run_batches"] == 1 and len(dirs) == 2
        return
    assert r["status"] == "ok"
    data = json.loads(spec["result"].read_bytes())
    subset = [1, 2] if failure == "partial" else [0, 1, 2]
    assert [x[ident] for x in data[out]] == [f"ZZ{i}" for i in subset]
    if failure == "partial":
        assert data["unsent"][0][ident] == rows[0][ident]
    if kind == "poll":
        assert [x["queries"] for x in data["search_calls"]] == [[f"query{i}"] for i in subset]
        assert [x["session_id"] for x in data["search_calls"]] == [f"s{i}" for i in subset]
    else:
        assert [x["items"] for x in data["triage_calls"]] == [[f"ZZ{i}"] for i in subset]


@pytest.mark.parametrize("case", ["new_url", "origin_date", "entity", "role", "hand_off", "local_then_public",
                                  "original_then_public", "changed_original"])
def test_no_cross_revision_question(monkeypatch, tmp_path, case):
    b, w, live, when = sample(monkeypatch, tmp_path)
    origin = row("origin")
    live["origin"] = origin
    w[0]["wake_lead"] = "origin"
    live[KEY]["refs"] = {"trace_original_url": "https://example.org/v1", "trace_requires_user": "false"}
    if case in ("local_then_public", "original_then_public"):
        lead = live[KEY] if case == "local_then_public" else origin
        lead.setdefault("refs", {})["trace_storage_permission"] = "local_only"
    b = sp.prepare({}, live, run_id="r", text_dir=tmp_path, fetcher=lambda _: lambda: "不再取文")
    b["handoff"]["at"] = when.isoformat()
    seal(b)
    changed = {"new_url": ("trace_original_url", "https://example.org/v2"),
               "origin_date": ("trace_original_date", "2026-12-20"),
               "entity": ("trace_origin_entity", "co:test")}
    if case in changed:
        key, value = changed[case]
        live[KEY]["refs"][key] = value
    elif case == "role":
        w[0]["condition_role"] = "confirm"
    elif case == "hand_off":
        w[0]["wake_brief"] = "co:test"
    elif case == "changed_original":
        origin["url"] += "/replaced"
    else:
        lead["refs"].pop("trace_storage_permission")
    result = rh.reconcile(b, w, live, directory=tmp_path, now=when)
    assert result["documents"][KEY]["ew_0"] == "題文或來源已變"
    assert result["receipts"]["single"] == 1


def test_updated_announcement_first_read_through_handoff(tmp_path, monkeypatch):
    from engine_b import leads
    from crons import llm_step
    store = leads.empty_store()
    args = dict(source="mops:1234.TW", url="https://example.org/f")
    lid, fresh = leads.register(store, **args, raw_text="第一段")
    assert fresh
    watch = dict(watch_id="q", kind=sp.ew.SEMANTIC_KIND, condition="問題", status="fired",
                 woken_by={"lead_id": lid})
    monkeypatch.setattr(sp, "screen_pairs", lambda *_: [
        dict(watch=watch, condition=watch["condition"], lead_id=lid, pair="current")])
    live = store["leads"]
    first = sp.prepare({}, live, run_id="one", text_dir=tmp_path)
    text = "第一段\r\n追加證據"
    assert leads.register(store, **args, raw_text=text) == (lid, False)
    assert not sp.cached_text(lid, live[lid], text_dir=tmp_path)
    second = sp.prepare({}, live, run_id="two", text_dir=tmp_path)
    assert second["counts"]["reused_text"] == 0
    assert text in llm_step.compose_prescreen_prompt(second["items"])
    with pytest.raises(ValueError):
        llm_step.compose_prescreen_prompt(first["items"])
    third = sp.prepare({}, live, run_id="three", text_dir=tmp_path)
    assert third["counts"]["reused_text"] == 1 and sp.read_batch_text(third["items"][0]) == text
    def check(b):
        return rh.reconcile(b, [watch], live, directory=tmp_path, now=datetime.now(timezone.utc))["counts"]
    assert check(first) == {"題文或來源已變": 1}
    assert check(third) == {"仍在原等待": 1}
    # 即使把舊快取與本輪來源重新封在一起，也不能冒充同版。
    stale = copy.deepcopy(third)
    stale["items"] = first["items"]
    seal(stale)
    assert check(stale) == {"原文版本未核": 1}


@pytest.mark.parametrize("case", ["missing", "empty_object", "malformed", "duplicates", "unknown", "pq2",
                                  "disproof", "poll", "empty", "active"])
def test_one_waiting_list_controls_dispatch_and_visibility(tmp_path, monkeypatch, capsys, case):
    from engine_b import cli, leads
    path = tmp_path / "leads"
    registry = tmp_path / "watches"
    monkeypatch.setattr(sp.ew, "WATCHES_PATH", registry)
    monkeypatch.setattr(cli, "_held", lambda **kw: (frozenset(), frozenset()))
    store = leads.empty_store()
    lid, _ = leads.register(store, source="x:test", url="https://example.org/relay",
                            seen_at="2026-12-10T00:00:00+08:00", title="合作公告", raw_text="Company reports orders")
    store["leads"][lid].update(status="triaged_no_go", triage={"reason": "relay_no_new_fact，已轉述"})
    leads.save(store, path)
    w = dict(watch_id="a", status="fired", kind="date")
    if case == "pq2":
        w["wake_pq2"] = 1
    if case == "disproof":
        w.update(kind=sp.ew.SEMANTIC_KIND, disproof_ref="thesis:a")
    if case in ("poll", "active"):
        w.update(status="active", poll={"hits": [{"url": "https://example.org/hit", "judged": case == "active"}]})
    if case == "unknown":
        w["status"] = "bad"
    data = {"schema_version": 1, "watches": [] if case == "empty" else [w]}
    if case == "duplicates":
        data["watches"].append(w)
    if case != "missing":
        registry.write_text({"empty_object": "{}", "malformed": "bad"}.get(case, json.dumps(data)))
    assert cli.main(["--leads", str(path), "drain", "--limit", "12", "--json"]) == 0
    result, = json.loads(capsys.readouterr().out)
    assert cli.main(["--leads", str(path), "drain", "--supplements", "--limit", "12", "--json"]) == 0
    extra = capsys.readouterr()
    if case in ("empty", "active"):
        assert "補查盤點 可接手 0 1 0 0" in extra.err
        assert json.loads(extra.out) == [result]
        leads.register(store, source="x:new", url="https://example.org/new",
                       seen_at="2026-12-13T00:00:00+08:00", title="新件", raw_text="new")
        leads.save(store, path)
        assert cli.main(["--leads", str(path), "drain", "--supplements", "--limit", "12", "--json"]) == 0
        again = capsys.readouterr()
        assert "補查盤點 待新件 0 0 0 0" in again.err and "coverage_review" not in again.out
        assert result["kind"] == "coverage_review" and result["lead"]["lead_id"] == lid
    elif case in ("pq2", "disproof", "poll"):
        assert result["target"] == case and result["watch"]["watch_id"] == "a"
    else:
        assert result["kind"] == "watch_registry_unverified" and result["reason"]
    assert registry.exists() == (case != "missing")


def test_ready_at_writer_release_even_while_heartbeat_runs(tmp_path, monkeypatch):
    from engine_b import leads
    folder = tmp_path/"heartbeat"
    folder.mkdir()
    b, w, live, when = sample(monkeypatch, tmp_path/"semantic_text")
    monkeypatch.setattr(rh.ew, "load_watches", lambda **kw: {"watches": w})
    monkeypatch.setattr(leads, "load", lambda: {"leads": live})
    day = b["run_date"]
    (folder / f"prescreen_batch_{day}.json").write_text(json.dumps(b))
    record = dict(date=day, run_id="run", status="running", started_at=when.isoformat(),
                  writer_lock={"released_at": when.isoformat()},
                  steps=[{"key": k, "status": "ok"} for k in ("10a_prescreen_prepare",
                         "10b_integrity_after_prescreen", "17_finalize", "17b_drain_trigger")])
    path = folder / f"daily_run_{day}.json"
    path.write_text(json.dumps(record))
    assert rh.current(day, folder)["pairs"] == 2
    for k, v in [("steps", record["steps"][:2]), ("writer_lock", {}), ("run_id", "other"),
                 ("integrity_violation", True), ("writer_lock", {"released_at": (when-timedelta(seconds=1)).isoformat()})]:
        path.write_text(json.dumps({**record, k: v}))
        assert "problem" in rh.summary(day, folder)


@pytest.mark.parametrize("audit", [{"problem": "absent"}, {"pairs": 4, "counts": {"同鍵有紀錄": 3},
                         "receipts": {"single": 3}}, {"pairs": 4, "counts": {}, "receipts": {"single": 4}}])
def test_audit_visibility_separate_from_9e(tmp_path, audit):
    day = datetime.now().date()
    rec = {"status": "ok", "round_left": [], "question_audit": audit}
    scheduled_drain._save(scheduled_drain.record_path("run", day, tmp_path), rec)
    line = scheduled_drain.describe_day(day, out_dir=tmp_path)
    assert "跑完" not in line and "已收尾，逐題交接待核" in line
    assert scheduled_drain._round_done(day, tmp_path)

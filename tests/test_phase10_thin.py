"""使用真實 CLI、等待版本與每日投影，禁止把追問題當正式決策。"""
from datetime import datetime, timedelta
import json
from types import SimpleNamespace

import pytest

from crons import early_cards as cards, research_delivery
from engine_b import cli, early_research as er, event_watch, history_review as hr, leads
from scripts.phase10_daily import thin_html

NOW = datetime.now(er.TPE).replace(microsecond=0)
URL = "https://example.org/report"


def subject(store, i=0, gap="not_disclosed"):
    # 這張舊卡的查核在三小時前，收件必須更早。晚於查核的反例見本輪交付測試。
    lid, _ = leads.register(store, source="x:test", url=f"{URL}/{i}",
                            seen_at=(NOW - timedelta(hours=4)).isoformat())
    q = dict(early_question="哪家公司能接到外購的量？", early_confirm="買方點名且有重複採購",
             early_source="買方公告第二段 " + URL, early_disproof="買方自製", next="看採購公告")
    stamp = (NOW - timedelta(hours=3, minutes=-i)).isoformat()
    end = dict(at=stamp, to="parked", early=q, research_change="手臂｜買方點名模組廠", trace_gap=gap)
    row = store["leads"][lid]
    row.update(status="parked", transitions=[end], refs=dict(
        trace_requires_user="false", trace_gap=gap, trace_next_trigger=q["next"], trace_trigger_kind="date",
        trace_status="partial", research_change=end["research_change"], **{k: v for k, v in q.items() if k != "next"}))
    return lid, dict(watch_id=f"ew_{i}", wake_lead=lid, status="active", kind="date",
                     until=(NOW.date() + timedelta(days=5)).isoformat(),
                     expires=(NOW.date() + timedelta(days=15)).isoformat(), poll=dict(query_hint=q["next"]))


def value(token, action="續查"):
    return f"{token}｜{action}｜{URL}｜第 3 頁只到模組｜追公開招標"


@pytest.mark.parametrize("state", ["pass", "open", "gate_blocked", "precondition_failed",
                                   "held_pass", "held_blocked", "no_narrative"])
def test_link_only_exact_company_and_edition(tmp_path, state):
    from identity.registry import get_registry
    from webapp import api
    from scripts.phase10_daily import thin_html

    s = leads.empty_store()
    lid, watch = subject(s)
    t = "LPK.DE"
    cid = get_registry().company_id_for_ticker(t)
    assert cid
    s["leads"][lid]["company_id"] = cid
    day = NOW.date()
    period = SimpleNamespace(since=NOW - timedelta(days=1), until=NOW, path_versions={})
    case = dict(ticker=t, company_id=cid, brief_id="v1", group=state, declared=state,
                reason_story="早先未驗收", track_label="週期時間差", attention={"level": "core"})
    board = dict(today=str(day), groups={}, side_groups={})
    if state == "no_narrative":
        case = dict(ticker=t, company_id=cid)
        board["no_narrative"] = [case]
    elif state in ("gate_blocked", "precondition_failed"):
        case.update(group=None, side=state, declared="pass" if state == "gate_blocked" else "open",
                    gate_blocked_at="層讀過")
        board["side_groups"][state] = [case]
    elif state.startswith("held_"):
        case.update(group="held", declared="pass", choice={"why": "私人的選擇"},
                    gate_blocked_at="層讀過" if state == "held_blocked" else None)
        board["groups"]["held"] = [case]
    else:
        board["groups"][state] = [case]
    def batch():
        return cards.project(s, [watch], board, period)
    b = batch()
    [c] = b["cards"]
    assert c["owner"] and c["subject"] and c["kind"] == "early" and t in c["status"]
    label = {"no_narrative": "尚無現行敘事", "pass": "研究暫不看好",
             "precondition_failed": "層讀過", "held_blocked": "層讀過", "held_pass": "研究暫不看好",
             "gate_blocked": "層讀過", "open": "週期時間差"}[state]
    assert label in c["context"]
    if state != "no_narrative":
        assert "早先未驗收" in c["context"]
    assert "持有" not in str(c) and "私人的選擇" not in str(c)
    path = tmp_path / f"brief_{day}.md"
    cards.freeze(path, day, "早報", b)
    frozen = cards.read(tmp_path, day, "早報")
    assert label in thin_html(frozen)
    u = {"thin": frozen["cards"]}
    linked = api._early_for(u, board, case)
    assert linked == {"early_cards": [{k: v for k, v in c.items() if k not in ("owner", "subject")}]}
    assert api._early_for(u, board, case, page=case.copy()) == linked
    assert api._early_for(u, board, dict(case, attention={}, choice={})) == linked
    for mutation in (dict(ticker="OTHER"), dict(company_id="co:other")):
        assert not api._early_for(u, board, dict(case, **mutation))
    for mutation in (dict(brief_id="v2"), dict(gate_blocked_at="另有缺口"), dict(story_id="s2"),
                     dict(reason_story="已驗收"), dict(reason="新理由"), dict(story_id="s2", reason_story="已驗收")):
        new = dict(case, **mutation)
        for result in (api._early_for(u, board, new), api._early_for(u, board, case, page=new),
                       api._early_for(u, board, new, page=case)):
            assert result == {"early_pending": True}
    assert "早先未驗收" in thin_html(frozen) or state == "no_narrative"
    assert not api._early_for(u, dict(board, today="2020-01-01"), case)
    assert not api._early_for(u, dict(board, as_of=str(day)), case)
    assert not api._early_for({"thin": [dict(c, subject=None)]}, board, case)
    assert not api._early_for({"thin": [dict(c, owner=None)]}, board, case)
    period.path_versions[t] = "new"
    assert "subject" not in batch()["cards"][0]
    period.path_versions.clear()
    board["groups"]["duplicate"] = [case.copy()]
    assert "subject" not in batch()["cards"][0]
    del board["groups"]["duplicate"]
    s["leads"][lid]["entities"] = {"company_ids": ["co:other"]}
    assert "subject" not in batch()["cards"][0]
    assert batch()["cards"][0]["question"] == c["question"]


@pytest.mark.parametrize("linked", [True, False])
def test_original_disproof_is_frozen_with_verified_brief(tmp_path, monkeypatch, linked):
    from crons import additions
    from engine_b import todo
    from identity.registry import get_registry
    from webapp import api

    t, day = "LPK.DE", NOW.date()
    cid = get_registry().company_id_for_ticker(t)
    store = leads.empty_store()
    lid, watch = subject(store)
    if linked:
        store["leads"][lid]["company_id"] = cid
    main = dict(watch_id="ew_main", wake_brief=cid, status="active", kind="date",
                until=watch["until"], expires=watch["expires"])
    row = dict(ticker=t, company_id=cid, declared="missing", watch=main, brief_id="v1",
               reason="尚未驗收", confirm=[dict(condition="驗收後增購第二條產線")])
    board = dict(today=str(day), groups={"missing": [row]})
    clause = "取消訂單或將剩餘機台交貨延至 2027 年第一季以後"
    def record(version, at, *conditions):
        return SimpleNamespace(created_at=at, brief_id=version, ticker=t, company_id=cid,
                               retracted=False, evidence_refs=[], candidate_state=None,
                               disproof=[SimpleNamespace(condition=x) for x in conditions])
    past = record("v1", NOW - timedelta(hours=1), clause)
    future = record("v2", NOW + timedelta(hours=1), "下一版才知道")
    monkeypatch.setattr(additions, "_load_briefs", lambda: {t: [future, past]})
    monkeypatch.setattr(additions, "_candidate_board", lambda _: board)
    monkeypatch.setattr(todo, "load", lambda: {})
    monkeypatch.setattr(event_watch, "load_watches", lambda **_: {"watches": []})
    def project():
        add = additions.collect(today=day, now=NOW, send_dir=tmp_path)
        assert not add.unread
        return cards.project(store, [main, watch], board, add)
    def selected(batch):
        return next(c for c in batch["cards"] if c["kind"] == ("early" if linked else "missing"))
    batch = project()
    card = selected(batch)
    assert card["original_disproof"] == [clause] and card["conditions"] == "驗收後增購第二條產線"
    assert card["disproof"] == ("買方自製" if linked else "")
    assert str(batch).count(clause) == 1 and "下一版才知道" not in str(batch)
    assert clause not in str(cards.brief(batch, research_delivery._short))
    path = tmp_path / f"brief_{day}.md"
    cards.freeze(path, day, "短版", batch)
    past.company_id = "co:other"
    assert clause not in str(project())
    past.company_id = cid
    future.created_at = NOW
    assert clause not in str(project()) and "下一版才知道" not in str(project())
    future.retracted = True
    assert clause not in str(project())
    frozen = cards.read(tmp_path, day, "短版")
    assert thin_html(frozen).count(clause) == 1 and "下一版才知道" not in str(frozen)
    if linked:
        updates = {"thin": frozen["cards"]}
        assert api._early_for(updates, board, row)["early_cards"][0]["original_disproof"] == [clause]
        assert api._early_for(updates, board, dict(row, brief_id="v2")) == {"early_pending": True}
    future.retracted = False
    row["brief_id"] = "v2"
    if linked:
        future.disproof = record("v2", NOW, "買方自製", clause, "買方自製").disproof
        cards.freeze(path, day, "同文", project())
        same = cards.read(tmp_path, day, "同文")
        assert selected(same)["original_disproof"] == [clause]
        assert "買方自製（原敘事也列為反證）" in thin_html(same)
        assert thin_html(same).count("買方自製") == 1
    future.disproof = record("v2", NOW, clause, "第二條 <條件>", "C:\\private\\file.txt").disproof
    many = project()
    assert selected(many)["original_disproof"] == [clause, "第二條 <條件>"]
    assert many["skipped"]["原敘事反證文字待核"] == 1
    assert "private" not in str(many)
    assert "原敘事反證條件　2 條" in thin_html(many) and "&lt;條件&gt;" in thin_html(many)
    selected(many)["original_disproof"] = ["C:\\private\\file.txt"]
    cards.freeze(path, day, "短版", many)
    assert cards.read(tmp_path, day, "短版").get("error")
    del card["original_disproof"]
    cards.freeze(path, day, "舊版", batch)
    assert "original_disproof" not in selected(cards.read(tmp_path, day, "舊版"))


def test_stocks_and_detail_reconcile_the_same_page_before_showing_a_card(tmp_path):
    """經過真正兩個入口，避免只有詳頁把個股版本交給核對步驟。"""
    import asyncio
    from identity.registry import get_registry
    from webapp import api

    ticker, day = "LPK.DE", NOW.date()
    cid = get_registry().company_id_for_ticker(ticker)
    store = leads.empty_store()
    lid, watch = subject(store)
    store["leads"][lid]["company_id"] = cid
    initial = dict(company_id=cid, ticker=ticker, group="pass", declared="pass", page_gaps=[],
                   story_id="s1", brief_id="b1", reason="尚未驗收", reason_story="等待買方")
    board_row, detail_row = dict(initial), dict(initial)
    board = dict(today=str(day), groups={"pass": [board_row]},
                 list_lights=[{"key": "not_done", "label": "未成頁"}])
    period = SimpleNamespace(since=NOW - timedelta(days=1), until=NOW, path_versions={})
    batch = cards.project(store, [watch], board, period)
    cards.freeze(tmp_path / f"brief_{day}.md", day, "晨報", batch)
    daily = dict(as_of=str(day), early_cards=cards.read(tmp_path, day, "晨報"))
    [frozen] = daily["early_cards"]["cards"]
    line = {"key": "candidate:state", "datum": {"value": detail_row}}
    page = dict(point_in_time_mode="current", as_of=None, company_id=cid, ticker=ticker,
                overview={"ticker": ticker}, view={"candidate": {"lines": [line]}})
    fresh = SimpleNamespace(state="fresh", to_dict=lambda: {"state": "fresh"})
    snapshots = [(ticker, page, fresh, None)]
    files = SimpleNamespace(read_all=lambda: iter(snapshots), read=lambda _: (page, fresh), directory=tmp_path)
    states = {"candidates": board, "daily": daily}
    app = SimpleNamespace(state=SimpleNamespace(store=files, state_store=SimpleNamespace(
        read=lambda kind: (states.get(kind, {}), fresh))))
    request = SimpleNamespace(app=app, path_params={"ticker": ticker})

    def home():
        data = json.loads(asyncio.run(api.stocks(request)).body)
        [row] = [row for g in data["list"]["groups"] for row in g["rows"]]
        return row

    def detail():
        return json.loads(asyncio.run(api.stock_detail(request)).body)

    assert home()["early_cards"] == detail()["early_cards"]
    assert home()["early_cards"][0]["question"] == frozen["question"]
    for changed in (detail_row, board_row):
        for key in ("story_id", "reason", "reason_story", "brief_id", "gate_blocked_at"):
            changed[key] = "新版"
            for response in (home(), detail()):
                assert response.get("early_pending") and "early_cards" not in response, key
            changed.clear()
            changed.update(initial)
    # 先換個股、後換名單也不能讓晨間理由重新出現。
    detail_row.update(story_id="s2")
    board_row.update(story_id="s2")
    assert home()["early_pending"] and detail()["early_pending"]
    detail_row.update(initial)
    board_row.update(initial)
    assert home()["early_cards"] == detail()["early_cards"]
    # 原本應有頁但檔案缺失要待核。確實無頁的公司沿用名單閱讀。
    snapshots.clear()
    assert home()["early_pending"] and "early_cards" not in home()
    board_row["page_gaps"] = ["card"]
    assert not home()["has_page"] and home()["early_cards"][0]["question"] == frozen["question"]
    snapshots.append((ticker, None, None, "讀檔失敗"))
    assert home()["early_pending"] and "early_cards" not in home()
    snapshots[:] = [(ticker, page, fresh, None)]
    board_row["page_gaps"] = []
    page["view"]["candidate"]["lines"] = []
    assert home()["early_pending"] and detail()["early_pending"]
    page["view"]["candidate"]["lines"] = [line]
    page["point_in_time_mode"] = "historical"
    assert "early_cards" not in home() and "early_cards" not in detail()
    assert frozen["context"].endswith("等待買方")


def test_early_render_on_list_detail_and_daily():
    import shutil
    import subprocess
    from pathlib import Path
    if not shutil.which("node"):
        pytest.skip("需要 Node.js")
    source = (Path(__file__).parents[1] / "webapp/static/app.js").read_text(encoding="utf8")
    code = source[source.index("function companyEarly("):source.index("async function renderDaily(")]
    code += source[source.index("function checkCoverage("):source.index("function reviewPrompt(")]
    script = """
const assert = require('node:assert/strict');
function el(tag,cls,text) {return {parts:[text||''], append(...n){this.parts.push(...n)},
  appendChild(n){this.append(n)}, get textContent(){return this.parts.map(x=>x.textContent||x).join(' ')}}}
const cards = [{kind:'early',name:'新線索',question:'有外購嗎',fresh:false,status:'早期待驗',
   context:'研究暫不看好',confirm:'連續驗收',disproof:'改自製',next:'讀原件',change:'剛通過認證'}];
for(const n of [companyEarly(cards,false),dailyThinCards({cards})])
  for (const t of ['有外購嗎','研究暫不看好','連續驗收','改自製','讀原件']) assert.ok(n.textContent.includes(t));
assert.ok(companyEarly(cards,true).textContent.includes('有外購嗎'));
for(const compact of [true,false]) {
  const pending = companyEarly(cards,compact,true).textContent;
  assert.ok(pending.includes('薄卡待核') && pending.includes('Daily') && !pending.includes('研究暫不看好'));
}
assert.ok(!companyEarly([],false));
assert.ok(checkCoverage({}).includes('沒有已核'));
const p = {attention:'持續觀察',research_update:{day:'2026-12-21',check:{direction:'未完成'}}};
assert.ok(checkCoverage(p).includes('觀察線索比對') && checkCoverage(p).includes('未完成'));
"""
    subprocess.run(["node", "-"], input=code + script, encoding="utf8", check=True, timeout=10)


@pytest.mark.parametrize("action", ["受阻", "等事件", "續查"])
def test_rotation_records_only_current_version_and_leaves_real_wait(action):
    s = leads.empty_store()
    lid, a = subject(s)
    other, b = subject(s, 1)
    _, c = subject(s, 2, gap="future_event")
    watches = [a, b, c]
    first, second = er.tasks(s, watches, NOW)[0]
    assert [first["lead_id"], second["lead_id"]] == [lid, other]
    answer = value(first["token"], action)
    er.record(s, lid, answer, watches=watches, now=NOW)
    assert s["leads"][lid]["status"] == "parked" and a["status"] == "active"
    assert er.tasks(s, watches, NOW)[0] == [second]
    later = NOW + timedelta(days=1)
    next_round = er.tasks(s, watches, later)[0]
    assert next_round[0] == second
    if action == "等事件":
        assert len(next_round) == 1
    else:
        assert next_round[1]["next"] == "追公開招標" and next_round[1]["token"] != first["token"]
    with pytest.raises(ValueError):
        er.record(s, lid, answer, watches=watches, now=later)


@pytest.mark.parametrize("change", ["private", "gap", "status", "method", "storage", "hint", "duplicate",
                                     "fired", "expired", "retarget", "revision", "mismatch", "entity"])
def test_changed_access_or_watch_never_accepts_old_answer(change):
    s = leads.empty_store()
    lid, watch = subject(s)
    w = [watch]
    t = er.tasks(s, w, NOW)[0][0]["token"]
    r = s["leads"][lid]
    if change == "private":
        r["refs"]["trace_requires_user"] = True
    elif change == "gap":
        r["refs"]["trace_gap"] = "restricted"
    elif change == "status":
        r["status"] = "applied"
    elif change == "method":
        r["refs"]["trace_access_method"] = "user_document"
    elif change == "storage":
        r["refs"]["trace_storage_permission"] = "private"
    elif change == "hint":
        watch["poll"]["query_hint"] = "已換題"
    elif change == "duplicate":
        w.append(dict(watch))
    elif change == "fired":
        watch["status"] = "fired"
    elif change == "expired":
        watch["until"] = NOW.date().isoformat()
    elif change == "retarget":
        watch["until"] = watch["expires"]
    elif change == "mismatch":
        r["refs"]["early_question"] = "另一題"
    elif change == "entity":
        watch["entities"] = ["co:other"]
    else:
        r["transitions"][-1]["at"] = NOW.isoformat()
    with pytest.raises(ValueError):
        er.record(s, lid, value(t), watches=w, now=NOW)
    if change not in {"retarget", "revision"}:
        assert not er.tasks(s, w, NOW)[0]
    assert "early_checks" not in r


def test_unrelated_annotation_does_not_repeat_a_check_or_reset_event_wait():
    s = leads.empty_store()
    lid, watch = subject(s)
    t = er.tasks(s, [watch], NOW)[0][0]["token"]
    er.record(s, lid, value(t, "等事件"), watches=[watch], now=NOW)
    s["leads"][lid]["refs"]["research_report"] = "說明補充"
    assert er.tasks(s, [watch], NOW + timedelta(days=1))[0] == []
    s["leads"][lid]["refs"]["trace_gap"] = "restricted"
    batch = cards.project(s, [watch], {}, SimpleNamespace(since=NOW - timedelta(days=1), until=NOW))
    assert batch["skipped"] and not batch["cards"]


@pytest.mark.parametrize("bad", ["http://example.org", "https://127.0.0.1", "https://example.com@internal",
                                "https://x.local", "file:///home", "https://x.com/?api_key=p", "https://x.com?%74oken=x"])
def test_private_sources_rejected(bad):
    assert not er.public_url(bad)


def test_drain_keeps_fresh_work_first_and_persists_receipt_once(tmp_path, monkeypatch, capsys):
    s = leads.empty_store()
    lid, watch = subject(s)
    other, _ = leads.register(s, source="edgar:WID", url=URL + "/new")
    old, _ = leads.register(s, source="x:test", url=URL + "/old")
    s["leads"][old]["status"] = "parked"
    path = tmp_path / "store"
    monkeypatch.setattr(leads, "DEFAULT_LEADS_PATH", path)
    monkeypatch.setattr(cli, "_held", lambda **kw: (frozenset(), frozenset()))
    monkeypatch.setattr(event_watch, "load_watches", lambda **kw: dict(watches=[watch]))
    monkeypatch.setattr(hr, "manifest", lambda: {})
    monkeypatch.setattr(hr, "outstanding", lambda *_: [dict(lead_id=old, source="x:test", follow="查證")])
    cmd = ["--leads", str(path)]

    def drain(n):
        assert cli.main(cmd + ["drain", "--limit", str(n), "--json"]) == 0
        return json.loads(capsys.readouterr().out)

    leads.save(s, path)
    assert not drain(3)  # 新件尚待初篩
    leads.triage(s, other, go=True, tier=1, reason="新文件",
                 classification=dict(content_type="structural_fact", decision_impact="structure_change"))
    leads.save(s, path)
    assert not drain(0)
    assert [r["kind"] for r in drain(1)] == ["lead"]
    batch = drain(3)
    assert [r["kind"] for r in batch] == ["lead", "early_probe", "recall_review"]
    token = batch[1]["lead"]["token"]
    args = cmd + ["annotate", lid, "--ref", "early_check=" + value(token)]
    assert cli.main(args + ["--ref", "trace_status=partial"]) == 1
    assert cli.main(args) == 0
    assert cli.main(args) == 1
    assert len(leads.load(path)["leads"][lid]["early_checks"]) == 1


def split_question(status="partial", action="續查", *, origin="decompose", dated_event=False, gap="not_disclosed"):
    from engine_b import lead_state

    store = leads.empty_store()
    lid, watch = subject(store, gap=gap)
    row = store["leads"][lid]
    row.update(source=f"{origin}:test", url=f"{origin}://example/internal")
    row["refs"]["trace_status"] = status
    if dated_event:
        watch.update(kind="entity_filing_signal", entities=["co:widget"])
        row["refs"].update(trace_trigger_kind=watch["kind"], trace_trigger_entities=watch["entities"])
    end = row["transitions"][-1]
    if origin == "directed":
        row["refs"]["early_source"] = end["early"]["early_source"] = "尚無公開文件"
    end.update(research_public=True, research_wait_version=lead_state.research_wait_version(watch))
    end["research_evidence_version"] = lead_state.research_version(row)
    if action:
        [task] = er.tasks(store, [watch], NOW)[0]
        er.record(store, lid, value(task["token"], action), watches=[watch], now=NOW)
    return store, row, [watch], SimpleNamespace(since=NOW - timedelta(minutes=10), until=NOW)


def _deliver_thin(tmp_path, bundle, text):
    from scripts.phase10_daily import reading
    from webapp.materialize import materialize_daily
    from webapp.store import StateArtifactStore

    day = NOW.date()
    path = tmp_path / f"brief_{day}.md"
    path.write_text(text, encoding="utf8")
    cards.freeze(path, day, text, bundle)
    send = dict(date=str(day), status="sent", early_cards_digest=cards.file_digest(tmp_path, day),
                receipt=dict(status="sent", total_parts=1, sent_parts=1, brief_digest=cards._digest(text)))
    (tmp_path / f"brief_send_{day}.json").write_text(json.dumps(send), encoding="utf8")
    _, payload = materialize_daily(store=StateArtifactStore(tmp_path / "state"), day=day, heartbeat_dir=tmp_path,
                                   leads={}, decisions_path=tmp_path / "d.jsonl", pool_path=tmp_path / "pool.json")
    [app] = payload["early_cards"]["cards"]
    return app, reading(tmp_path, str(day))


def test_decompose_first_probe_shows_pending_without_claim_or_scheduled_promise(tmp_path):
    s, row, w, period = split_question(action=None)
    period.since = NOW - timedelta(days=1)
    bundle = cards.project(s, w, {}, period)
    text = "\n".join(cards.brief(bundle, research_delivery._short))
    app, packet = _deliver_thin(tmp_path, bundle, text)
    assert not packet["early_updates"]
    [mobile] = packet["questions_only"]
    [probe] = er.tasks(s, w, NOW)[0]
    assert bundle["pending"] == 1 and "previous" not in probe
    assert app["status"] == mobile["status"] and app["status"] in text
    assert "原提問無公開連結 · 待主動追查" in text
    assert app["next"] == mobile["next"] and "重核本次" not in app["next"]
    assert app["date"] == mobile["date"] == probe["due"]
    assert app["question"] == mobile["question"] == probe["question"]
    assert not any(app[k] for k in ("change", "checked", "evidence", "url", "source"))
    for val in (text, str(mobile), str(app)):
        assert "decompose:" not in val and row["refs"]["research_change"] not in val


@pytest.mark.parametrize("dated_event", [False, True])
@pytest.mark.parametrize("status,action", [("partial", "續查"), ("awaiting_named_disclosure", "等事件"),
                                            ("partial", "受阻")])
def test_decompose_followup_delivery(tmp_path, status, action, dated_event):
    from crons import brief_research

    s, row, w, period = split_question(status, action, dated_event=dated_event)
    verified = brief_research.verify_early(s, w, NOW)
    assert not brief_research.project(s, NOW - timedelta(days=1), NOW, watches=w, verified=verified)["rows"]
    bundle = cards.project(s, w, {}, period, verified=verified)
    [card] = bundle["cards"]
    assert card["fresh"] and card["status"].endswith(action)
    assert card["question"] == row["refs"]["early_question"] and card["date"] == w[0]["until"]
    assert not any(card[k] for k in ("change", "source", "url", "context", "conditions"))
    text = "\n".join(cards.brief(bundle, research_delivery._short))
    assert "第 3 頁" in text and card["question"] in text
    app, packet = _deliver_thin(tmp_path, bundle, text)
    [mobile] = packet["early_updates"]
    for c in (app, mobile):
        assert c["date_label"] == "回查日" and c["date"] == w[0]["until"]
        assert c["evidence"] == URL and c["checked"] == "第 3 頁只到模組" and c["next"] == "追公開招標"
        assert "買方點名模組廠" not in str(c) and "decompose:" not in str(c)
    later = SimpleNamespace(since=NOW, until=NOW + timedelta(days=1))
    assert not cards.project(s, w, {}, later)["cards"][0]["fresh"]
    tasks, _ = er.tasks(s, w, later.until)
    if action == "等事件":
        assert not tasks
    else:
        [again] = tasks
        assert again["due"] == app["date"] and again["next"] == app["next"]
        assert again["previous"]["result"] == app["checked"]


@pytest.mark.parametrize("issue", ["no_receipt", "directed", "missing_origin", "missing_wait",
                                    "changed_company", "changed_wait", "private", "unsafe_url",
                                    "future", "wrong_receipt", "unsafe_root"])
def test_decompose_followup_stays_hidden_when_unverified(issue):
    s, row, w, period = split_question(origin="directed" if issue == "directed" else "decompose")
    end, check = row["transitions"][-1], row["early_checks"][-1]
    if issue == "no_receipt":
        row.pop("early_checks")
    elif issue == "missing_origin":
        end.pop("research_evidence_version")
    elif issue == "missing_wait":
        end.pop("research_wait_version")
    elif issue == "changed_company":
        row["company_id"] = "co:other"
    elif issue == "changed_wait":
        w[0]["retargets"] = ["changed"]
    elif issue == "private":
        row["refs"]["trace_storage_permission"] = "local_only"
    elif issue == "unsafe_url":
        check["source"] += "?token=DEMO"
    elif issue == "future":
        check["at"] = (NOW + timedelta(hours=1)).isoformat()
    elif issue == "wrong_receipt":
        check["version"] = "old"
    elif issue == "unsafe_root":
        row["refs"]["primary_url"] = "https://example.org/?token=DEMO"
    batch = cards.project(s, w, {}, period)
    assert all(not (c["fresh"] or c["checked"] or c["evidence"] or c["change"]) for c in batch["cards"])
    assert "DEMO" not in str(batch) and "第 3 頁" not in str(batch)
    if issue in ("no_receipt", "wrong_receipt"):
        # 其他版本的回答不能代替本版查核。和研究端對齊，題目仍可派，舊結論仍隱藏。
        [probe] = er.tasks(s, w, NOW)[0]
        assert "previous" not in probe and "原提問無公開連結 · 待主動追查" in str(batch)
    else:
        assert "原提問無公開連結 · 待主動追查" not in str(batch)


def test_decompose_without_probe_does_not_promise_active_research():
    s, _, w, period = split_question(action=None, gap="future_event")
    assert not er.tasks(s, w, NOW)[0]
    [card] = cards.project(s, w, {}, period)["cards"]
    assert "待主動追查" not in card["status"] and not card["checked"]


@pytest.mark.parametrize("read", [False, True])
def test_scheduled_probe_does_not_need_an_open_or_a_headline(tmp_path, monkeypatch, capsys, read):
    """第三題沒有進實寄摘要。完全不讀與讀過，隔日應交給同一條研究路徑。"""
    from scripts.phase10_daily import reading

    store = leads.empty_store()
    _, a = subject(store, 0, gap="future_event")
    _, b = subject(store, 1, gap="future_event")
    lid, w = subject(store, 2)
    watches = [a, b, w]
    yesterday = NOW - timedelta(days=1)
    for i, row in enumerate(store["leads"].values()):
        row["first_seen"] = (yesterday - timedelta(hours=2)).isoformat()
        end = row["transitions"][-1]
        end["at"] = (yesterday - timedelta(minutes=30 - i)).isoformat()
        end["early"]["early_question"] = row["refs"]["early_question"] = f"哪個買方驗收第{i}道工序？"
        end["research_change"] = row["refs"]["research_change"] = f"工序{i}｜仍缺第{i}道工序的訂單"
    period = SimpleNamespace(since=yesterday - timedelta(days=1), until=yesterday)
    bundle = cards.project(store, watches, {}, period)
    body = "\n".join(cards.brief(bundle, research_delivery._short))
    assert "第2道工序" not in body and "另有 1 則更新" in body
    day = yesterday.date().isoformat()
    brief = tmp_path / f"brief_{day}.md"
    brief.write_text(body, encoding="utf8")
    cards.freeze(brief, day, body, bundle)
    send = dict(date=day, status="sent", early_cards_digest=cards.file_digest(tmp_path, day),
                receipt=dict(status="sent", total_parts=1, sent_parts=1, brief_digest=cards._digest(body)))
    (tmp_path / f"brief_send_{day}.json").write_text(json.dumps(send), encoding="utf8")
    path = tmp_path / "leads.json"
    monkeypatch.setattr(leads, "DEFAULT_LEADS_PATH", path)
    monkeypatch.setattr(event_watch, "load_watches", lambda **kw: dict(watches=watches))
    monkeypatch.setattr(hr, "manifest", lambda: {})
    monkeypatch.setattr(hr, "outstanding", lambda *_: [])
    leads.save(store, path)
    before = {f: f.read_bytes() for f in tmp_path.iterdir() if f.is_file()}
    if read:
        packet = reading(tmp_path, day)
        assert len(packet["early_updates"]) == 3
        assert packet["early_updates"][2]["question"] == "哪個買方驗收第2道工序？"
        assert packet["early_updates"][2]["disproof"] == "買方自製"
        assert packet["early_updates"][2]["date"] == w["until"]
    assert before == {f: f.read_bytes() for f in tmp_path.iterdir() if f.is_file()}
    cmd = ["--leads", str(path)]
    assert cli.main(cmd + ["drain", "--supplements", "--limit", "12", "--json"]) == 0
    [assigned] = json.loads(capsys.readouterr().out)
    assert assigned["kind"] == "early_probe" and assigned["lead"]["lead_id"] == lid
    assert cli.main(cmd + ["annotate", lid, "--ref", "early_check=" + value(assigned["lead"]["token"])]) == 0
    updated = leads.load(path)
    assert not er.tasks(updated, watches, datetime.now(er.TPE))[0]
    [again] = er.tasks(updated, watches, datetime.now(er.TPE) + timedelta(days=1))[0]
    assert again["lead_id"] == lid and again["next"] == "追公開招標"
    assert all(x["status"] == "active" for x in watches)


def test_daily_reads_only_same_version_and_safely_renders(tmp_path):
    from webapp.materialize import materialize_daily
    from webapp.store import StateArtifactStore

    s = leads.empty_store()
    lid, watch = subject(s)
    primary = dict(watch_id="ew_wid", wake_brief="co:widget", status="active", kind="date",
                   until=watch["until"], expires=watch["expires"])
    w = [watch, primary]
    missing = dict(company_id="co:widget", watch=primary, ticker="WID", reason_story="等正式交貨", missing_label="訂單",
                   confirm=[dict(condition="客戶端公告"), dict(condition="跨廠複製")])
    board = dict(groups=dict(missing=[missing]))
    period = SimpleNamespace(since=NOW - timedelta(days=1), until=NOW)
    early, original = cards.project(s, w, board, period)["cards"]
    assert original["kind"] == "missing" and "缺" in original["status"]
    assert "跨廠複製" in original["conditions"] == cards.clean(original["conditions"])
    assert early["url"] == URL and early["fresh"] and early["confirm"]
    s["leads"][lid]["refs"]["radar_company_ids"] = ["co:widget", "co:other"]
    assert len(cards.project(s, w, board, period)["cards"]) == 2
    s["leads"][lid]["refs"]["radar_company_ids"] = ["co:widget"]
    er.record(s, lid, value(er.tasks(s, w, NOW)[0][0]["token"]), watches=w, now=NOW)
    batch = cards.project(s, w, board, period)
    [card] = batch["cards"]
    assert "WID" in card["status"] and "續查" in card["status"] and "第 3 頁" in card["checked"]
    assert "可開" not in card["status"] and batch["pending"] == 0
    brief = "\n".join(cards.brief(batch, research_delivery._short))
    assert "買方" not in brief and "主動查 0" in brief and lid not in brief
    day = NOW.date()
    path = tmp_path / f"brief_{day}.md"
    path.write_text(brief, encoding="utf8")
    assert cards.read(tmp_path, day, "舊版") == {}
    assert cards.read(tmp_path, day, brief)["error"]
    card["name"] = "<script>不執行</script>"
    cards.freeze(path, day, brief, batch)
    frozen = cards.read(tmp_path, day, brief)
    receipt = {"early_cards_digest": cards.file_digest(tmp_path, day)}
    assert cards.read(tmp_path, day, brief, send=receipt) == frozen
    assert cards.read(tmp_path, day, brief, send={})["error"]
    cards.freeze(path, day, brief, dict(batch, pending=3))
    assert cards.read(tmp_path, day, brief, send=receipt)["error"]
    assert "href=" in thin_html(frozen) and "<script>" not in thin_html(frozen)
    assert cards.read(tmp_path, day, brief + "不同版本")["error"]
    _, payload = materialize_daily(store=StateArtifactStore(tmp_path / "state"), day=day, heartbeat_dir=tmp_path,
                                   leads={}, decisions_path=tmp_path / "d.jsonl", pool_path=tmp_path / "pool.json")
    assert payload["early_cards"] == frozen and payload["brief"]["markdown"] == brief
    cache = tmp_path / f"early_cards_{day}.json"
    cache.write_text(cache.read_text(encoding="utf8").replace("WID", "OTHER"), encoding="utf8")
    assert cards.read(tmp_path, day, brief)["error"]
    card["url"] = "javascript:alert(1)"
    cards.freeze(path, day, brief, batch)
    assert cards.read(tmp_path, day, brief)["error"]


@pytest.mark.parametrize("state,kind,subjects,wanted", [
    ("awaiting_named_disclosure", None, [], "date"),
    ("awaiting_named_disclosure", None, ["co:example"], "entity_filing_signal"),
    ("original_obtained", None, ["co:example"], "entity_filing_signal"),
    ("partial", "primary_source_signal", ["co:example"], "entity_filing_signal"),
    ("partial", "date", ["co:example"], "date"),
])
def test_real_trace_plan_reaches_app_and_rejects_outdated_answer(monkeypatch, tmp_path, state, kind, subjects, wanted):
    monkeypatch.setattr(event_watch, "WATCHES_PATH", tmp_path/"watches.json")
    store = leads.empty_store()
    lid, _ = leads.register(store, source="x:test", url=URL, raw_text="公開原件")
    leads.triage(store, lid, go=True, tier=1, reason="待查公開採購",
                 classification=dict(content_type="structural_fact", decision_impact="structure_change"))
    ref = dict(trace_trigger_entities=subjects, trace_requires_user="false", trace_status=state,
               trace_gap="not_disclosed", trace_next_trigger="查客戶端採購公告", parked_reason="未具名",
               research_change="模組廠｜買方沒有點名零件廠", early_question="外購誰的零件？",
               early_source="客戶公告 p.2 " + URL, early_disproof="客戶自製", early_confirm="買方點名量產零件")
    if kind:
        ref["trace_trigger_kind"] = kind
    leads.advance(store, lid, "parked", ref=ref)
    w = event_watch.load_watches()["watches"]
    assert len(w) == 1 and w[0]["kind"] == wanted
    if wanted == "entity_filing_signal":
        assert not w[0].get("until")
    now = datetime.now(er.TPE) + timedelta(seconds=1)
    period = SimpleNamespace(since=now - timedelta(days=1), until=now)
    [task] = er.tasks(store, w, now)[0]
    [card] = cards.project(store, w, {}, period)["cards"]
    assert task["due"] == card["date"] == (w[0].get("until") or w[0]["expires"])
    assert card["confirm"] == ref["early_confirm"] and card["question"] == task["question"]
    row = store["leads"][lid]
    _, new = leads.register(store, source="x:test", url=URL, raw_text="公開原件，更正採購來源")
    assert not new and row["content_updated_at"]
    assert task["token"] != er.tasks(store, w, now)[0][0]["token"]
    with pytest.raises(ValueError):
        er.record(store, lid, value(task["token"]), watches=w, now=now)
    assert "early_checks" not in row


@pytest.mark.parametrize("field", ["raw_text", "title", "published_at", "media", "content_updated_at"])
def test_content_fields_bound_even_if_timestamp_unchanged(field):
    s = leads.empty_store()
    lid, a = subject(s)
    t = er.tasks(s, [a], NOW)[0][0]["token"]
    s["leads"][lid][field] = [{"type": "photo"}] if field == "media" else "原文更正"
    with pytest.raises(ValueError):
        er.record(s, lid, value(t), watches=[a], now=NOW)


@pytest.mark.parametrize("bad", ["missing", "later", "compact", "invalid_expiry"])
def test_broken_date_wait_no_task_display_or_write(bad):
    s = leads.empty_store()
    lid, a = subject(s)
    t = er.tasks(s, [a], NOW)[0][0]["token"]
    if bad == "missing":
        del a["until"]
    elif bad == "later":
        a["until"] = (NOW.date() + timedelta(days=20)).isoformat()
    elif bad == "compact":
        a["until"] = a["until"].replace("-", "")
    else:
        a["expires"] = None
    delta = SimpleNamespace(since=NOW - timedelta(days=1), until=NOW)
    assert not er.tasks(s, [a], NOW)[0] and not cards.project(s, [a], {}, delta)["cards"]
    with pytest.raises(ValueError):
        er.record(s, lid, value(t), watches=[a], now=NOW)


@pytest.mark.parametrize("key,private", [("trace_access_method", "user_document"), ("trace_storage_permission", "private"),
                                         ("storage_permission", "local"), ("trace_user_document", "path"),
                                         ("trace_requires_user", "true"), ("trace_requires_user", None),
                                         ("trace_gap", "restricted")])
def test_restricted_question_never_reshown_after_wake(key, private):
    s = leads.empty_store()
    lid, a = subject(s)
    row = s["leads"][lid]
    period = SimpleNamespace(since=NOW - timedelta(days=1), until=NOW)
    old = dict(row["refs"])
    row["refs"][key] = private
    assert not research_delivery.early_lines(s, period, full=True)
    assert not cards.project(s, [a], {}, period)["cards"]
    row.update(status="triaged_go", requeued=[dict(at=NOW.isoformat())])
    assert not research_delivery.early_cycle(s, period, full=True)
    row["refs"] = old
    assert "回到研究" in research_delivery.early_cycle(s, period)[0]

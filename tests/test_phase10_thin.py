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
    lid, _ = leads.register(store, source="x:test", url=f"{URL}/{i}")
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
    monkeypatch.setattr(cli, "_fired_watch_summary", lambda: dict(lead=[], pq2=[], hypothesis=[]))
    monkeypatch.setattr(event_watch, "load_watches", lambda: dict(watches=[watch]))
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

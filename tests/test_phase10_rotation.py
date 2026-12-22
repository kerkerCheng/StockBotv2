"""10B.2／10C。只用臨時檔與虛構公司。"""
from datetime import date, datetime, timedelta, timezone
import json
from types import SimpleNamespace

import pytest

from crons import llm_step, research_delivery as delivery
from engine_b import cli, company_sweep as cs, event_watch as ew, history_review as hr, leads, watch_poll

DAY = date(2026, 12, 24)
ID = "issuer:co:widget"
URL = "https://widget.example/news"


def put(path, obj):
    path.write_text(json.dumps(obj), encoding="utf8")
    return path


class Registry:
    def company(self, cid):
        if cid == "co:widget":
            return SimpleNamespace(display_name="Widget Co", research_ticker="WID")

    def company_id_for_ticker(self, t):
        return "co:widget" if t == "WID" else None


def board():
    return dict(today=str(DAY), groups={"held": [dict(company_id="private")],
                "pass": [dict(company_id="co:widget", ticker="WID", reason="private")]},
                side_groups=dict(gate_blocked=[]))


def case():
    items, _ = cs.select(cs.roster(board(), Registry(), DAY), [], DAY, 1, 3)
    batch = dict(items=items, run_id="r", run_date=str(DAY), hits_per_watch=3)
    call = dict(items=[ID], urls=[URL], queries=["WID orders"], session_id="s", searches=1,
                events=[dict(queries=["WID orders"], urls=[URL])])
    reply = dict(watch_id=ID, queries=call["queries"], session_id="s", found=True,
                 items=[dict(url=URL, summary="待核原件", published_at="2099-01-01")])
    return batch, dict(run_id="r", search_calls=[call], results=[reply])


def test_rotation():
    names = {str(i): "n" for i in range(74)}
    history = []
    for i in range(8):
        now = DAY - timedelta(days=4-i)
        room = (10, 13, 18)[i % 3]
        items, _ = cs.select(names, history, now, room, 3)
        assert len(items) <= room and (i >= 4 or len(items) == 5)
        chosen = [z["watch_id"] for z in items]
        history.insert(0, (now, dict(issuers=dict(selected=chosen, checked=chosen[1:]))))
    assert len(set(k for _, r in history for k in r["issuers"]["selected"])) == 74
    assert not cs.select(names, history, DAY, 0, 3)[0]
    with pytest.raises(ValueError):
        cs.roster(board(), Registry(), DAY - timedelta(days=1))
    wrong = board()
    wrong["groups"]["pass"][0]["ticker"] = "OTHER"
    with pytest.raises(ValueError):
        cs.roster(wrong, Registry(), DAY)


@pytest.mark.parametrize("fault", ["urls", "session", "other", "duplicate", "unrelated", "private", "empty"])
def test_issuer_proof(fault):
    batch, result = case()
    answer, call = result["results"][0], result["search_calls"][0]
    if fault == "urls":
        call["urls"] = []
    elif fault == "session":
        answer["session_id"] = "x"
    elif fault == "other":
        call["items"].append("another")
    elif fault == "duplicate":
        result["results"].append(answer)
    elif fault == "unrelated":
        answer["queries"] = call["queries"] = ["other firm"]
    elif fault == "empty":
        result["results"] = []
    else:
        answer["items"][0]["url"] = call["urls"][0] = "https://127.0.0.1/test"
    summary = cs.validate(batch, result, DAY)
    assert summary["rejected"] and not summary["checked"] and not summary["hits"]


def test_issuer_prompt_scopes_each_query_to_one_company():
    batch, _ = case()
    instructions = llm_step.compose_poll_prompt(batch["items"]).split(llm_step.DATA_START)[0]
    assert "至少一條查詢" not in instructions
    assert "每條查詢" in instructions and "完整股票代號" in instructions
    assert "該次查詢結果直接列出的網址" in instructions


@pytest.mark.parametrize("second,expected", [
    (["小工具 1234 法說"], False),
    (["小工具 1234.TW 法說"], True),
    (["Widget Co 子公司 訂單"], True),
    (["小工具 1234.TW 法說", "他社公告"], False),
])
def test_issuer_followup_url_needs_its_own_company_search(second, expected):
    batch, result = case()
    batch["items"][0]["entities"] = ["Widget Co 1234.TW"]
    call = result["search_calls"][0]
    first = ["Widget Co 1234.TW 訂單"]
    call.update(searches=2, queries=first + second,
                events=[dict(queries=first, urls=[]), dict(queries=second, urls=[URL])])
    reply = result["results"][0]
    reply["queries"] = call["queries"]
    proof = cs.validate(batch, result, DAY)
    assert bool(proof["checked"]) is expected and bool(proof["hits"]) is expected
    # 內文的連結沒有出現在任何一次搜尋結果中，不能拿先前的查詢替它作證。
    reply["items"][0]["url"] = "https://widget.example/linked-video"
    proof = cs.validate(batch, result, DAY)
    assert not proof["checked"] and not proof["hits"] and proof["rejected"]


def test_prepare_apply_receive(tmp_path, monkeypatch):
    monkeypatch.setattr(cs, "BOARD", put(tmp_path/"names", board()))
    path = tmp_path/"watches"
    ew.save_watches(dict(schema_version=1, watches=[]), path)
    monkeypatch.setattr(ew, "load_watches", lambda *a: dict(watches=[]))
    before = path.read_bytes()
    batch = tmp_path/f"watch_poll_batch_{DAY}.json"
    counts = watch_poll.prepare("r", batch, today=DAY, registry=Registry(), leads_store={})
    assert counts["issuers"]["selected"] == 1 and "private" not in batch.read_text(encoding="utf8")
    raw = case()[1]
    results = put(tmp_path/f"watch_poll_proposals_{DAY}.json", raw)
    summary = watch_poll.apply(results, batch, "r", watches_path=path, receipt_dir=tmp_path,
                               today=DAY, leads_store={})["summary"]
    assert summary["checked"] == 0 and summary["issuers"]["checked"] == 1 and path.read_bytes() == before
    store = leads.empty_store()
    assert cs.receive(store, tmp_path, DAY + timedelta(days=1), Registry()) == dict(new=1)
    row, = store["leads"].values()
    assert row["source_class"] == "secondary" and row["status"] == "pending"
    assert not row.get("published_at") and not row["refs"].get("relates_to")
    assert cs.receive(store, tmp_path, DAY, Registry()) == dict(duplicate=1)
    # 同日再跑覆蓋最新每日檔，前次已驗證的網址仍可收，封存遭改動則拒絕。
    for name in ("batch_", "proposals_", ""):
        put(tmp_path/f"watch_poll_{name}{DAY}.json", dict(run_id="new"))
    assert cs.receive(leads.empty_store(), tmp_path, DAY, Registry()) == dict(new=1)
    assert cs.select({ID: "Widget Co WID"}, cs.recent(tmp_path, DAY), DAY, 10, 3)[0] == []
    put(next((tmp_path/"issuer_runs").rglob("*.json")), {})
    with pytest.raises(ValueError):
        cs.receive(leads.empty_store(), tmp_path, DAY, Registry())


def setup_history(n=4):
    store, entries = leads.empty_store(), {}
    for i in range(n):
        k, _ = leads.register(store, source="x:test", url=f"https://example.com/{i}", raw_text="公開線索",
                              seen_at="2026-12-18T20:00:00+00:00")
        row = store["leads"][k]
        row.update(status="parked" if i%2 else "triaged_no_go", refs=dict(parked_reason="舊判斷"))
        entries[k] = dict(group=row["status"], images=[], version=hr.digest(row))
    return store, entries


def test_fixed_parked_window_preserves_gaps_followups_and_versions(tmp_path, monkeypatch):
    monkeypatch.setattr(watch_poll, "OUT_DIR", tmp_path)
    store, entries = setup_history(10)
    rows = store["leads"]
    gap, old, _, first, _, private, _, checked, _, bad = entries
    for k in (gap, old, private, checked):
        rows[k]["first_seen"] = "2026-11-19T15:59:59+00:00"
    rows[first].update(first_seen="2026-11-19T16:00:00+00:00", published_at="2026-07-01")
    rows[private]["refs"]["trace_gap"] = "restricted"
    rows[bad]["first_seen"] = "2026-11-19"
    for k in entries:
        entries[k]["version"] = hr.digest(rows[k])
    rows[checked]["recall"] = dict(campaign=hr.CAMPAIGN, follow="待對原件")
    assert hr.progress(store, entries) == dict(pending=6, deferred=2, follow=1, changed=1)
    assert {item["lead_id"] for item in hr.outstanding(store, entries)} == {checked, bad}
    for day in (DAY, date(2027, 2, 1)):
        batch = hr.extra(store, entries, fresh=0, limit=200, chunk=30, today=day)
        assert {r["lead_id"] for r in batch} == set(entries) - {old, private, checked, bad}
    with pytest.raises(ValueError):
        hr.record(store, entries, hr.copy_for_review(rows[old], entries[old]),
                  dict(lead_id=old, decision="no_go", reason="過期批次", tier=3), "outdated")
    monkeypatch.setattr(hr, "manifest", lambda: entries)
    text = delivery.coverage_lines(store, DAY)[0]
    # 讀過標題、仍待對原件的例子不能提前算進「已核完」。
    assert "已核完 0/8" in text and "待對原件 1" in text and "另暫緩 2" in text
    leads.annotate_refs(store, checked, refs={"recall_outcome": "原件｜無異動｜續等"})
    assert hr.state(rows[checked], entries[checked]) == "reviewed"
    text = delivery.coverage_lines(store, DAY)[0]
    assert "已核完 1/8" in text and "待對原件 0" in text
    rows[private]["refs"]["trace_gap"] = "變更"
    assert hr.state(rows[private], entries[private]) == "changed"
    assert "已核完 1/9" in delivery.coverage_lines(store, DAY)[0]


def test_draw_deferred_context_only_for_current_research(tmp_path, monkeypatch, capsys):
    store, entries = setup_history(6)
    current, issuer, _, layer, _, unknown = entries
    rows = store["leads"]
    for k in (issuer, layer, unknown):
        rows[k]["first_seen"] = "2026-10-01T01:00:00+00:00"
    rows[issuer]["company_id"] = "co:widget"
    rows[layer]["refs"]["radar_layer"] = "tech:part"
    rows[unknown]["entities"] = dict(tickers=["WID"], company_ids=["co:missing"])
    rows[current]["entities"] = dict(tickers=["WID"], company_ids=["co:missing"])
    rows[current]["refs"].update(radar_layer="tech:part", radar_company_ids=["co:widget"])
    for k in entries:
        entries[k]["version"] = hr.digest(rows[k])
    rows[current]["recall"] = dict(campaign=hr.CAMPAIGN, follow="待核真偽", layer_question="是否轉自製？")
    monkeypatch.setattr("identity.registry.get_registry", Registry)
    monkeypatch.setattr(hr, "manifest", lambda: entries)
    monkeypatch.setattr(cli, "_held", lambda **kw: (frozenset(), frozenset()))
    monkeypatch.setattr("engine_b.event_watch.load_watches", lambda **kw: {"watches": []})
    path = tmp_path / "store"
    monkeypatch.setattr(leads, "DEFAULT_LEADS_PATH", path)
    leads.save(store, path)
    original = path.read_bytes()
    cmd = ["--leads", str(path)]
    assert cli.main(cmd + ["drain", "--limit", "1", "--json"]) == 0
    [item] = json.loads(capsys.readouterr().out)
    assert item["lead"]["lead_id"] == current and item["deferred_context"]["count"] == 2
    assert cli.main(cmd + ["related", current]) == 0
    matches = json.loads(capsys.readouterr().out)["deferred_parked"]
    assert {r["lead_id"] for r in matches} == {issuer, layer}
    assert not any(r["lead_id"] == unknown for r in matches)
    assert path.read_bytes() == original

    # 新公告有自己的研究名額。相同公司舊案只能作為回查索引，不能擠掉當日新件。
    fresh, _ = leads.register(store, source="edgar:WID", url="https://example.com/filing")
    leads.triage(store, fresh, go=True, tier=1, reason="新文件",
                 classification=dict(content_type="structural_fact", decision_impact="structure_change"))
    rows[fresh]["company_id"] = "co:widget"
    leads.save(store, path)
    assert cli.main(cmd + ["drain", "--limit", "1", "--json"]) == 0
    [item] = json.loads(capsys.readouterr().out)
    assert item["lead"]["lead_id"] == fresh
    assert item["deferred_context"] == dict(count=1, latest=dict(lead_id=issuer, shared=["co:widget"]))
    assert cli.main(cmd + ["drain", "--limit", "0", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == []


def test_batches_retry_and_isolation():
    store, entries = setup_history(10)
    rows = list(store["leads"].values())
    rows[0]["refs"]["trace_requires_user"] = "true"
    rows[1]["refs"]["trace_gap"] = "restricted"
    entries[rows[1]["lead_id"]]["version"] = hr.digest(rows[1])
    assert hr.progress(store, entries) == dict(changed=1, local=1, pending=8)
    assert len(list(hr.outstanding(store, entries))) == 2
    kw = dict(fresh=3, limit=6, chunk=4, today=DAY)
    a = hr.extra(store, entries, **kw)
    b = hr.extra(store, entries, **kw, last_batch=a)
    assert len(a) == 3 and not {r["lead_id"] for r in a} & {r["lead_id"] for r in b}
    assert "舊判斷" not in llm_step.compose_triage_prompt(a)
    assert len(hr.extra(store, entries, fresh=3, limit=6, chunk=4, today=DAY-timedelta(days=1))) == 1
    assert not hr.extra(store, entries, fresh=6, limit=6, chunk=4, today=DAY)
    item = dict(lead_id=a[0]["lead_id"], reason="要查", decision="go", tier=4)
    with pytest.raises(ValueError):
        hr.record(store, entries, dict(a[0], title="改寫"), item, "r")
    store["leads"][item["lead_id"]]["refs"]["trace_requires_user"] = "true"
    with pytest.raises(ValueError):
        hr.record(store, entries, a[0], item, "r")


def test_mix_new_and_recall(tmp_path, monkeypatch):
    store, entries = setup_history(2)
    a, b = entries
    pending, _ = leads.register(store, source="x:test", url="https://example.com/new")
    refused, _ = leads.register(store, source="x:test", url="https://example.com/other")
    monkeypatch.setattr(hr, "manifest", lambda: entries)
    path = tmp_path / "store"
    leads.save(store, path)
    rows = hr.extra(store, entries, fresh=2, limit=4, chunk=4, today=DAY)
    rows.extend([dict(lead_id=pending), dict(lead_id=refused)])
    batch = put(tmp_path/"batch", dict(run_id="r", payload=rows))
    go = dict(decision="go", reason="有具體變更", tier=3, filter_kind=None, layer_question="轉自製？",
              content_type="structural_fact", decision_impact="candidate_set")
    no = dict(decision="no_go", reason="無內文", tier=3, filter_kind="unreadable", layer_question=None)
    result = put(tmp_path/"result", dict(run_id="r", triage_calls=[
        dict(batch=0, decided_by="cli:s", items=[a, b, pending, refused])], items=[
        dict(go, lead_id=a, decided_by="cli:s", triage_batch=0),
        dict(no, lead_id=b, decided_by="cli:s", triage_batch=0), dict(go, lead_id=pending),
        dict(no, lead_id=refused, filter_kind="irrelevant", layer_question="何時量產？")]))
    args = ["--leads", str(path), "triage-apply", "--file", str(result), "--batch", str(batch), "--run-id", "r"]
    assert cli.main(args) == 0
    updated = leads.load(path)
    assert hr.progress(updated, entries) == dict(follow=2)
    assert updated["leads"][pending]["triage"]["layer_question"] == "轉自製？"
    assert updated["leads"][refused]["status"] == "pending"
    assert updated["leads"][a]["status"] == "triaged_no_go" and updated["leads"][b]["status"] == "parked"
    assert cli.main(args) == 0
    assert leads.load(path)["leads"] == updated["leads"]
    with pytest.raises(ValueError):
        leads.annotate_refs(updated, a, refs={"recall_outcome": "已讀"})
    for outcome in ("原件｜首版｜留原等待", "公告第二段｜更正｜仍等確認"):
        observed = hr.digest(updated["leads"][a])
        leads.annotate_refs(updated, a, refs={"recall_outcome": outcome})
        assert updated["leads"][a]["recall_checks"][-1]["observed"] == observed
    row = updated["leads"][a]
    assert row["trace_history"][-1]["recall_outcome"] == row["recall_checks"][0]["outcome"]
    assert len(row["recall_checks"]) == 2 and row["recall_checks"][1]["version"] == entries[a]["version"]
    row["title"] = "更正後再核對，結論相同"
    observed = hr.digest(row)
    leads.annotate_refs(updated, a, refs={"recall_outcome": outcome})
    assert len(row["recall_checks"]) == 3 and row["recall_checks"][-1]["observed"] == observed
    assert hr.progress(updated, entries) == dict(reviewed=1, follow=1)


@pytest.mark.parametrize("fault", ["unsent", "session", "batch", "missing"])
def test_bad_chunk_does_not_resolve(tmp_path, monkeypatch, fault):
    store, entries = setup_history(1)
    k, = entries
    monkeypatch.setattr(hr, "manifest", lambda: entries)
    path = tmp_path/"store"
    leads.save(store, path)
    rows = hr.extra(store, entries, fresh=2, limit=4, chunk=4, today=DAY)
    batch = put(tmp_path/"batch", dict(run_id="r", payload=rows))
    item = dict(decision="no_go", reason="無關", tier=3, filter_kind="irrelevant", layer_question=None,
                lead_id=k, triage_batch=0, decided_by="cli:s")
    call = dict(batch=0, decided_by="cli:s", items=[k])
    raw = dict(run_id="r", items=[item], triage_calls=[call])
    if fault == "unsent":
        raw["unsent"] = [dict(lead_id=k, reason="dropped:failed")]
    elif fault == "session":
        item["decided_by"] = "cli:t"
    elif fault == "batch":
        item["triage_batch"] = 1
    else:
        raw.pop("triage_calls")
    result = put(tmp_path/"result", raw)
    assert cli.main(["--leads", str(path), "triage-apply", "--file", str(result),
                     "--batch", str(batch), "--run-id", "r"]) == 0
    assert hr.progress(leads.load(path), entries) == dict(pending=1)


def test_truncated_body_still_open():
    store, entries = setup_history(1)
    k, = entries
    row = store["leads"][k]
    row["raw_text"] = "長" * (llm_step.RAW_TEXT_MAX_CHARS + 1)
    entries[k]["version"] = hr.digest(row)
    sent = hr.copy_for_review(row, entries[k])
    assert "以下截斷" in llm_step._prompt_lead(sent)["raw_text"]
    hr.record(store, entries, sent, dict(lead_id=k, reason="無關", tier=4, decision="no_go",
                                         filter_kind="irrelevant"), "r")
    assert hr.state(row, entries[k]) == "follow" and "補讀全文" in row["recall"]["gap"]


@pytest.mark.parametrize("provider", ["claude", "codex"])
def test_query_proof_is_per_search(provider):
    from crons import codex_step
    batch, result = case()
    collector = (codex_step if provider == "codex" else llm_step).SearchCollector()
    for q, hits in (("WID orders", []), ("Tesla model Y", [dict(url=URL)])):
        if provider == "codex":
            collector.observe(dict(action=dict(type="search", queries=[q]), results=hits))
        else:
            block = dict(type="tool_use", name="WebSearch", id=q, input=dict(query=q))
            collector.observe(dict(type="assistant", message=dict(content=[block])))
            collector.observe(dict(type="user", message=dict(content=[dict(type="tool_result", tool_use_id=q)]),
                                   tool_use_result=dict(searchCount=1, results=[dict(content=hits)])))
    result["search_calls"][0].update(collector.as_record())
    assert not cs.validate(batch, result, DAY)["hits"]
    batch["items"][0]["entities"] = ["Modine Manufacturing Company MOD"]
    result["results"][0]["queries"] = ["Tesla model Y"]
    assert not cs.validate(batch, result, DAY)["checked"]
    call = result["search_calls"][0]
    call["titles"] = {URL: "Tesla"}
    call["queries"].append("MOD orders")
    call["events"].append(dict(queries=["MOD orders"], urls=[URL], titles={URL: "Modine"}))
    result["results"][0]["queries"] = ["MOD orders"]
    hit, = cs.validate(batch, result, DAY)["hits"]
    assert hit["title"] == "Modine"


def test_thin_return_and_replacement():
    now = datetime(2026, 12, 24, tzinfo=timezone.utc)
    period = SimpleNamespace(since=now-timedelta(days=1), until=now)
    q = dict(early_question="會外包？", early_disproof="自製", early_source="原件", next="1/10")
    trail = [dict(at="2026-12-01", early=q, to="parked")]
    row = dict(status="parked", transitions=trail, refs={"trace_requires_user": "false"})
    store = {"leads": {"id": row}}
    assert "自製" in delivery.early_cycle(store, period)[0]
    row.update(status="triaged_go", requeued=[dict(at=now.isoformat())])
    assert "回到研究" in delivery.early_cycle(store, period)[0]
    row.update(status="parked")
    trail.append(dict(at=now.isoformat(), to="parked"))
    assert not delivery.early_cycle(store, period)

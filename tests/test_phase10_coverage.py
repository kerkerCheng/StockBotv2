"""12/20 真實漏法的最小重現。測試不取外網，也不改歷史資料。"""
from copy import deepcopy
from datetime import datetime, timedelta
import json

import pytest

from crons.daily_brief import events_block
from engine_b import cli, coverage_review as coverage, history_review, intake_review, lead_text, leads, radar
from engine_b.radar_gaps import supplement, TPE

NOW = datetime(2026, 12, 20, 11, tzinfo=TPE)
DAY = NOW.date()
URL = "https://example.org/transformer"
TITLE = "Eaton launches NeoCore medium-voltage solid state transformer system"


def source(day=DAY):
    pair = dict(urls=[URL], titles={URL: TITLE})
    result = dict(schema="llm-result-v1", run_id="r", run_date=str(day), sessions=["s"], search=pair,
                  search_calls=[dict(**pair, events=[deepcopy(pair)], session_id="s")], items=[])
    receipt = dict(schema="radar-receipt-v1", run_id="r", date=str(day), sessions=["s"],
                   summary=dict(max_market_items=10, new_market=7))
    return result, receipt


def test_short_keeps_all_facts_and_no_fake_acceptance():
    fact = "央行指出，" + "多項出口延後，" * 12 + "\n自由現金流缺口擴大至 9,869 億。"
    receipt = dict(accepted=[dict(fact=fact)], search_gaps=dict(counts=dict(added=1, deferred=3)))
    lines = events_block(receipt=receipt, digest=None, radar_problem=None, digest_problem=None)
    assert "另送補查 1" in lines[1] and " ".join(fact.split()) in lines[2]


def test_apply_routes_search_gap_to_pending_without_synthesizing_fact(tmp_path):
    result, _ = source()
    batch = dict(run_id="r", requests=[dict(max_market_items=2)])
    path = tmp_path/"leads"
    for name, value in (("result", result), ("batch", batch)):
        (tmp_path/name).write_text(json.dumps(value), encoding="utf8")
    for i in range(2):
        output = radar.apply(tmp_path/"result", tmp_path/"batch", "r", store_path=path,
                             receipt_dir=tmp_path, today=DAY, now=NOW, registry=object())
        assert not output["summary"]["new"]
        receipt = json.loads((tmp_path/f"radar_{DAY}.json").read_text("utf8"))
        assert not receipt["accepted"]
        assert receipt["search_gaps"]["counts"]["added"] == 1
        assert bool(output.get("replayed")) == bool(i)
    store = leads.load(path)
    row, = store["leads"].values()
    assert row["status"] == "pending" and not row["published_at"] and not row["refs"]
    assert row["search_origin"]["session"] == "s" and row["title"] == TITLE
    assert lead_text.body_fetcher_for(row) is None
    assert lead_text.held_pending(store["leads"]) == [row["lead_id"]]
    with pytest.raises(ValueError):
        leads.triage(store, row["lead_id"], go=False, reason="純意見", tier=3)
    task, = coverage.tasks(store, NOW)[0]["標題"]
    coverage.record(store, row["lead_id"], f"{task['token']}｜無新增｜{URL}｜第一段｜標題混用不同產品｜無可對照", now=NOW)
    leads.triage(store, row["lead_id"], go=False, reason="無可對照", tier=3)


@pytest.mark.parametrize("fault", ["date", "run", "session", "title", "unpaired", "cap", "rejected", "private", "missing"])
def test_reject_unpaired_or_ineligible_results(tmp_path, fault):
    result, receipt = source()
    if fault == "date":
        result["run_date"] = "2027-01-01"
    elif fault == "run":
        receipt["run_id"] = "x"
    elif fault == "session":
        result["search_calls"][0]["session_id"] = "foreign"
    elif fault == "title":
        result["search_calls"][0]["events"][0]["titles"][URL] = "different"
    elif fault == "unpaired":
        result["search_calls"][0]["events"] = []
    elif fault == "cap":
        receipt["summary"]["new_market"] = 10
    elif fault == "rejected":
        result["items"] = [dict(url=URL)]
    elif fault == "private":
        result = json.loads(json.dumps(result).replace(URL, "https://localhost/test"))
    else:
        result.pop("search_calls")
    store = leads.empty_store()
    r = supplement(store, tmp_path, today=DAY, now=NOW, current=(result, receipt))
    assert not r["added"] and not store["leads"]


def test_backfill_only_from_matching_archive_and_never_backdate(tmp_path):
    store = leads.empty_store()
    day = DAY - timedelta(days=3)
    past, receipt = source(day)
    past["search_calls"][0].pop("events")
    for name, data in (("radar_proposals", past), ("radar", receipt)):
        (tmp_path/f"{name}_{day}.json").write_text(json.dumps(data), encoding="utf8")
    current, today = source()
    current["search_calls"][0]["events"] = []
    supplement(store, tmp_path, today=DAY, now=NOW, current=(current, today))
    row, = store["leads"].values()
    assert row["first_seen"] == NOW.isoformat() and row["search_origin"]["day"] == str(day)
    assert row["published_at"] is None
    with pytest.raises(ValueError):
        supplement(store, tmp_path, today=day, now=NOW)


def example(store, kind, url=URL):
    source = "web_radar:new" if kind == "跨題" else "x:user"
    lid, _ = leads.register(store, source=source, title="陽程法說會" if kind == "跨題" else "合作公告",
                            raw_text="Micron and Wolfspeed announce $600 million partnership",
                            url=url, seen_at=NOW.isoformat())
    row = store["leads"][lid]
    if kind == "轉述":
        row.update(status="triaged_no_go", triage=dict(reason="relay_no_new_fact，已轉述"))
    if kind == "跨題":
        row.update(status="parked", refs=dict(parked_reason="已看光通訊", trace_requires_user="false",
                                              trace_status="partial"))
    return row


@pytest.mark.parametrize("host,title,fact,source,wanted", [
    ("statementdog.com", "雍智估營收成長 - 財報狗", "", "web_radar:a", False),
    ("www.statementdog.com", "矽格竹科投資案 - 財報狗", "", "web_radar:a", False),
    ("statementdog.com", "雍智法說會 - 財報狗", "", "web_radar:a", True),
    ("statementdog.com", "矽格財報公告 - 財報狗", "", "web_radar:a", True),
    ("statementdog.com", "產能擴充 - 財報狗", "年度財報", "web_radar:a", True),
    ("statementdog.com", "消息 - 財報狗", "", "x:news", True),
    ("statementdog.com.example.org", "消息 - 財報狗", "", "web_radar:a", True),
])
def test_only_publisher_suffix_is_excluded(host, title, fact, source, wanted):
    store = leads.empty_store()
    row = example(store, "跨題", "https://" + host + "/news/123")
    row.update(title=title, source=source)
    row["refs"]["radar_fact"] = fact
    before = deepcopy(row)
    assert bool(coverage.tasks(store, NOW)[0]["跨題"]) == wanted
    assert row == before
    row["form_type"] = "10-Q"
    assert coverage.tasks(store, NOW)[0]["跨題"]


@pytest.mark.parametrize("title,url,fact,hint", [
    ("甲"*459 + "annual report 引用另份文件", URL, "公報", "標題第 460 字有「annual report」"),
    ("📄\n需核 Earnings Call", URL, "", "標題第 6 字有「Earnings Call」"),
    ("消息 - 財報狗", "https://statementdog.com/news", "年度財報", "雷達摘要第 3 字有「財報」"),
    ("新聞", URL + "/transcript", "年報", f"網址第 {len(URL) + 2} 字有「transcript」"),
    ("新聞", URL + "/annual", "report", ""),
])
def test_cross_question_points_to_original_field_without_reprinting_context(title, url, fact, hint):
    store = leads.empty_store()
    row = example(store, "跨題", url)
    row["title"] = title
    row["refs"]["radar_fact"] = fact
    before = deepcopy(row)
    task, = coverage.tasks(store, NOW)[0]["跨題"]
    prefix = hint + "，先核所指文件。" if hint else ""
    assert task["question"] == prefix + coverage.QUESTIONS["跨題"]
    assert row == before
    row["form_type"] = "10-Q"
    direct, = coverage.tasks(store, NOW)[0]["跨題"]
    assert direct["question"] == coverage.QUESTIONS["跨題"]
    row["refs"]["trace_requires_user"] = "true"
    assert not coverage.tasks(store, NOW)[0]["跨題"]


def _recall(monkeypatch, store, row, at, outcome="公司原文｜核查時間｜留原題"):
    monkeypatch.setattr(history_review, "manifest", lambda: {row["lead_id"]: {"version": "v"}})
    monkeypatch.setattr(leads, "_now", lambda: at.isoformat())
    leads.annotate_refs(store, row["lead_id"], refs={"recall_outcome": outcome})


def test_recall_keeps_retry_but_not_intervening_or_duplicate_replies(monkeypatch):
    store = leads.empty_store()
    row = example(store, "轉述")
    def reply(task, when):
        coverage.record(store, row["lead_id"], f"{task['token']}｜受阻｜{URL}｜索引｜限流｜改查官網", now=when)
    reply(coverage.tasks(store, NOW)[0]["轉述"][0], NOW)
    _recall(monkeypatch, store, row, NOW + timedelta(minutes=1))
    assert coverage.tasks(store, NOW + timedelta(hours=1))[1]["retry"] == 1
    tomorrow = NOW + timedelta(days=1)
    old, = coverage.tasks(store, tomorrow)[0]["轉述"]
    assert old["last_checked"] == NOW.isoformat()
    _recall(monkeypatch, store, row, tomorrow, "原件第二頁｜更正｜留原題")
    with pytest.raises(ValueError):
        reply(old, tomorrow)
    task, = coverage.tasks(store, tomorrow)[0]["轉述"]
    assert task["last_checked"] == NOW.isoformat()
    reply(task, tomorrow + timedelta(minutes=1))
    assert coverage.tasks(store, tomorrow + timedelta(hours=1))[1]["retry"] == 1
    with pytest.raises(ValueError):
        reply(task, tomorrow + timedelta(hours=1))
    assert len(row["coverage_checks"]) == 2


@pytest.mark.parametrize("fault", ["observed", "outcome", "campaign", "version", "at", "manifest", "raw", "title", "missing"])
def test_unverified_recall_or_changed_evidence_cannot_retire_question(monkeypatch, fault):
    store = leads.empty_store()
    row = example(store, "跨題")
    task, = coverage.tasks(store, NOW)[0]["跨題"]
    coverage.record(store, row["lead_id"], f"{task['token']}｜無新增｜{URL}｜第四頁｜沒有新增｜保留", now=NOW)
    _recall(monkeypatch, store, row, NOW + timedelta(minutes=1))
    later = NOW + timedelta(hours=1)
    assert not coverage.tasks(store, later)[0]["跨題"]
    if fault == "raw":
        row["raw_text"] += " corrected"
    elif fault == "title":
        row["title"] += "更正"
    elif fault == "manifest":
        monkeypatch.setattr(history_review, "manifest", lambda: {})
    elif fault == "missing":
        del row["recall_checks"]
    else:
        row["recall_checks"][0][fault] = "2030-01-01T00:00:00Z" if fault == "at" else "變更"
    reopened, = coverage.tasks(store, later)[0]["跨題"]
    assert reopened["last_checked"] is None


def test_relay_cannot_hide_under_opinion_or_manual_no_go():
    store = leads.empty_store()
    row = example(store, "待分")
    item = dict(filter_kind="opinion", reason="relay_no_new_fact，沒有新事實")
    assert intake_review.need_review(row, {}, item, store)
    with pytest.raises(ValueError, match="承接"):
        leads.triage(store, row["lead_id"], go=False, tier=3, reason=item["reason"])
    other = example(store, "待分", URL+"/original")
    other.update(status="parked", refs=dict(trace_status="original_obtained", trace_requires_user="false"))
    key = other["lead_id"]
    assert not intake_review.need_review(row, {"covered_by": key}, item, store)
    leads.triage(store, row["lead_id"], go=False, tier=3, reason=item["reason"], covered_by=key)
    assert row["triage"]["covered_by"] == key and not coverage.tasks(store, NOW)[0]["轉述"]
    other.update(status="pending")
    assert coverage.tasks(store, NOW)[0]["轉述"]


@pytest.mark.parametrize("kind", ["跨題", "轉述"])
def test_original_link_must_survive_restrictions_and_reopen_if_filtered(kind):
    store = leads.empty_store()
    row = example(store, kind)
    lid = row["lead_id"]
    original = deepcopy(row)
    version = history_review.digest(row)
    task, = coverage.tasks(store, NOW)[0][kind]
    owner, _ = leads.register(store, url=URL+"/new", source="official:news", title="合作原件")
    value = f"{task['token']}｜承接｜{URL}/new｜公告第二段｜合約含增資｜{owner}"
    for bad in (value.replace(owner, lid), value.replace("/new", "/wrong")):
        with pytest.raises(ValueError):
            coverage.record(store, lid, bad, now=NOW)
    for key, change in (("trace_gap", "restricted"), ("trace_requires_user", "true")):
        row["refs"][key] = change
        with pytest.raises(ValueError):
            coverage.record(store, lid, value, now=NOW)
        row["refs"] = deepcopy(original["refs"])
    row["title"] += "更新"
    with pytest.raises(ValueError):
        coverage.record(store, lid, value, now=NOW)
    row["title"] = original["title"]
    coverage.record(store, lid, value, now=NOW)
    with pytest.raises(ValueError):
        coverage.record(store, lid, value, now=NOW)
    assert not coverage.tasks(store, NOW)[0][kind]
    assert row["status"] == original["status"] and row["refs"] == original["refs"]
    entry = dict(version=version, group=row["status"])
    assert history_review.state(row, entry) == history_review.state(original, entry)
    store["leads"][owner]["title"] = "新原文"
    assert coverage.tasks(store, NOW)[0][kind]
    store["leads"][owner]["title"] = "合作原件"
    store["leads"][owner]["status"] = "triaged_no_go"
    retry, = coverage.tasks(store, NOW)[0][kind]
    assert retry["token"] != task["token"]


def test_blocked_not_finished_and_future_invalid():
    store = leads.empty_store()
    row = example(store, "轉述")
    t, = coverage.tasks(store, NOW)[0]["轉述"]
    value = f"{t['token']}｜受阻｜{URL}｜索引｜限流｜改查官網"
    with pytest.raises(ValueError):
        coverage.record(store, row["lead_id"], value.replace("受阻", "無新增"), now=NOW)
    coverage.record(store, row["lead_id"], value, now=NOW)
    assert coverage.tasks(store, NOW)[1]["retry"] == 1
    assert coverage.tasks(store, NOW+timedelta(days=1))[0]["轉述"]
    row["first_seen"] = "2028-01-01"
    assert coverage.tasks(store, NOW)[1]["invalid_date"] == 1


def test_drains_share_room_and_receipt(tmp_path, monkeypatch, capsys):
    store = leads.empty_store()
    doc = example(store, "跨題")
    doc["first_seen"] = (NOW - timedelta(days=1)).isoformat()
    fresh = example(store, "待分", URL+"/new")
    path = tmp_path/"leads"
    monkeypatch.setattr(cli, "_held", lambda **kw: (frozenset(), frozenset()))
    monkeypatch.setattr("engine_b.event_watch.load_watches", lambda **kw: {"watches": []})
    cmd = ["--leads", str(path)]
    def drain():
        leads.save(store, path)
        assert cli.main(cmd+["drain", "--limit", "1", "--json"]) == 0
        return json.loads(capsys.readouterr().out)
    assert not drain()
    fresh.update(status="triaged_no_go", triage=dict(reason="無關"))
    item, = drain()
    assert item["kind"] == "coverage_review" and item["lead"]["lead_id"] == doc["lead_id"]
    value = f"coverage_check={item['lead']['token']}｜無新增｜{URL}｜問答段｜重核散熱驗證｜前案已有"
    assert cli.main(cmd+["annotate", doc["lead_id"], "--ref", value]) == 0
    assert cli.main(cmd+["annotate", doc["lead_id"], "--ref", value]) == 1
    assert len(leads.load(path)["leads"][doc["lead_id"]]["coverage_checks"]) == 1


def test_rotation_shares_leftover_with_older_work():
    groups = {kind: [dict(key=f"{kind}-{i}") for i in range(4)] for kind in ("轉述", "跨題")}
    assert not coverage.select(groups, 0, history=True, day=DAY)
    assert len(coverage.select(groups, 3, history=True, day=DAY)) == 2
    assert {t["key"] for t in coverage.select(groups, 12, history=True, day=DAY)} == {
        "轉述-0", "轉述-3", "跨題-0", "跨題-3"}
    assert len({item["key"] for i in range(12)
                for item in coverage.select(groups, 1, history=True, day=DAY+timedelta(days=i))}) == 4


def committed_title(root, *, limit=1):
    """同日補收只認已提交的明細。先走真實套用，下一批才能升級或沿用額度。"""
    first, _ = source()
    first["run_id"] = "before"
    run_radar(root, first, limit=limit)
    return leads.load(root/"leads")


def test_subsequent_radar_fact_can_adopt_pending_title(tmp_path):
    store = committed_title(tmp_path, limit=2)
    result, _ = source()
    lid = leads.lead_id_for(URL)
    assert store["leads"][lid]["search_origin"]["run_id"] == "before"
    path = tmp_path/"leads"
    batch = dict(run_id="r", requests=[dict(max_market_items=2)])
    result["items"] = [dict(url=URL, fact="公司宣布正式上市", scope="market", theme="new")]
    for name, value in (("result", result), ("batch", batch)):
        (tmp_path/name).write_text(json.dumps(value), encoding="utf8")
    radar.apply(tmp_path/"result", tmp_path/"batch", "r", store_path=path, receipt_dir=tmp_path,
                today=DAY, now=NOW)
    row = leads.load(path)["leads"][lid]
    assert row["search_origin"] and row["refs"]["radar_fact"] == "公司宣布正式上市"
    assert not coverage.tasks(leads.load(path), NOW)[0]["標題"]


def test_replay_cap_remembers_previous_intake(tmp_path):
    store = committed_title(tmp_path)
    result, receipt = source()
    receipt["summary"]["new_market"] = 9
    result = json.loads(json.dumps(result).replace(URL, URL+"/new"))
    second = supplement(store, tmp_path, today=DAY, now=NOW, current=(result, receipt))
    assert second["counts"]["deferred"] == 1 and len(second["earlier_today"]) == 1
    assert len(store["leads"]) == 1


def test_same_and_different_run_preserve_cap_and_receipt(tmp_path):
    result, _ = source()
    batch = dict(requests=[dict(max_market_items=1)])
    official = "https://example.org/announce"
    result["search"]["urls"].append(official)
    result["items"] = [dict(url=official, fact="宣布開發協議", scope="market", theme="new")]
    path = tmp_path/"leads"
    receipt = tmp_path/f"radar_{DAY}.json"

    def run(rid):
        result["run_id"] = batch["run_id"] = rid
        for name, value in (("result", result), ("batch", batch)):
            (tmp_path/name).write_text(json.dumps(value), encoding="utf8")
        return radar.apply(tmp_path/"result", tmp_path/"batch", rid, store_path=path,
                           receipt_dir=tmp_path, today=DAY, now=NOW)
    run("a")
    original = receipt.read_bytes()
    assert run("a")["replayed"] and receipt.read_bytes() == original
    run("b")
    latest = json.loads(receipt.read_text("utf8"))
    assert latest["earlier_runs"][0]["run_id"] == "a"
    assert latest["accepted"][0]["fact"] == "宣布開發協議"
    assert latest["summary"]["new_market"] == 1 and not latest["search_gaps"]["added"]
    assert len(leads.load(path)["leads"]) == 1
    result["items"][0]["fact"] = "改過"
    with pytest.raises(ValueError, match="輸入變更"):
        run("a")


def test_resolved_public_document_and_owner_still_valid():
    store = leads.empty_store()
    doc = example(store, "跨題")
    doc["refs"].update(trace_gap="resolved", trace_status="original_obtained")
    row = example(store, "轉述", URL+"/relay")
    groups, counts = coverage.tasks(store, NOW)
    assert counts["跨題"] == 1
    token = groups["轉述"][0]["token"]
    source_id = doc["lead_id"]
    coverage.record(store, row["lead_id"], f"{token}｜承接｜{URL}｜第一頁｜同一份原件｜{source_id}", now=NOW)
    assert not coverage.tasks(store, NOW)[0]["轉述"]
    doc["refs"]["trace_gap"] = "restricted"
    groups, counts = coverage.tasks(store, NOW)
    assert groups["轉述"] and not groups["跨題"] and counts["restricted"] == 1


def test_checked_ends_do_not_starve_middle():
    store = leads.empty_store()
    for i in range(3):
        example(store, "跨題", URL+f"/{i}")
    groups, _ = coverage.tasks(store, NOW)
    middle = groups["跨題"][1]["lead_id"]
    for item in coverage.select(groups, 12, history=False, day=DAY):
        coverage.record(store, item["lead_id"], f"{item['token']}｜受阻｜{URL}｜逐字稿｜限流｜改查官網", now=NOW)
    tomorrow = NOW + timedelta(days=1)
    groups, _ = coverage.tasks(store, tomorrow)
    selected = coverage.select(groups, 12, history=False, day=tomorrow.date())
    assert selected[0]["lead_id"] == middle


def test_pending_retry_does_not_hold_other_work(tmp_path, monkeypatch, capsys):
    store = leads.empty_store()
    now = datetime.now(TPE)
    doc = example(store, "跨題", URL+"/call")
    doc["first_seen"] = now.isoformat()
    supplement(store, tmp_path, today=now.date(), now=now, current=source(now.date()))
    t, = coverage.tasks(store, now)[0]["標題"]
    coverage.record(store, t["lead_id"], f"{t['token']}｜受阻｜{URL}｜官網｜限流｜查索引", now=now)
    path = tmp_path/"store"
    leads.save(store, path)
    monkeypatch.setattr(cli, "_held", lambda **kw: (frozenset(), frozenset()))
    monkeypatch.setattr("engine_b.event_watch.load_watches", lambda **kw: {"watches": []})
    assert cli.main(["--leads", str(path), "drain", "--limit", "12", "--json"]) == 0
    item, = json.loads(capsys.readouterr().out)
    assert item["lead"]["lead_id"] == doc["lead_id"]


def test_old_title_never_becomes_news_or_impact(tmp_path):
    from types import SimpleNamespace
    from engine_b import digest
    from crons.daily_brief import leads_block
    store = leads.empty_store()
    supplement(store, tmp_path, today=DAY, now=NOW, current=source())
    row, = store["leads"].values()
    row["search_origin"]["day"] = "2026-11-30"
    lid = row["lead_id"]
    data = digest.build_request([row], None, today=DAY, impact_candidates=[dict(lead_id=lid)])
    assert data["leads"] == data["impact_candidates"] == []
    assert not data["internal_total"] and data["search_review_total"] == 1
    assert digest.impact_bundle([row], set(), SimpleNamespace(briefs=[])) == ([], [], 0)
    saved = dict(leads=[dict(text=TITLE, lead_ids=[lid])])
    lines = leads_block(digest=saved, todays=[row], since=NOW-timedelta(days=1), digest_problem=None)
    assert "外面新進 0" in lines[1] and "搜尋補查 1" in lines[1] and TITLE not in str(lines)


def test_unchecked_title_cannot_be_advanced_or_disguised_as_radar(tmp_path):
    store = leads.empty_store()
    supplement(store, tmp_path, today=DAY, now=NOW, current=source())
    row, = store["leads"].values()
    lid = row["lead_id"]
    leads.annotate_refs(store, lid, refs={"radar_fact": "補一行假摘要"})
    for status in ("triaged_no_go", "triaged_go", "parked"):
        with pytest.raises(ValueError, match="搜尋標題"):
            leads.advance(store, lid, status)
    with pytest.raises(ValueError, match="搜尋標題"):
        leads.triage(store, lid, go=True, reason="未讀原文", tier=3)
    task, = coverage.tasks(store, NOW)[0]["標題"]
    coverage.record(store, lid, f"{task['token']}｜已核原文｜{URL}｜正文第 2 段｜具名新產品｜交追源", now=NOW)
    leads.triage(store, lid, go=True, reason="具名產品有待追查", tier=3)
    assert row["status"] == "triaged_go"


def run_radar(root, result, *, limit=1, day=DAY):
    path = root / "leads"
    batch = dict(requests=[dict(max_market_items=limit)], run_id=result["run_id"])
    for name, value in (("result", result), ("batch", batch)):
        (root/name).write_text(json.dumps(value), encoding="utf8")
    return radar.apply(root/"result", root/"batch", result["run_id"], store_path=path, receipt_dir=root,
                       today=day, now=NOW+timedelta(days=(day-DAY).days))


def formal(run="a"):
    result, _ = source()
    result["run_id"] = run
    official = "https://example.org/news/" + run
    result["search"]["urls"].append(official)
    result["items"] = [dict(url=official, fact=f"正式消息 {run}", scope="market", theme="new")]
    return result


@pytest.mark.parametrize("prior", [False, True])
@pytest.mark.parametrize("new_run", [False, True])
def test_receipt_replace_crash_restores_before_replay_or_next_run(tmp_path, monkeypatch, prior, new_run):
    from pathlib import Path
    day_path = tmp_path / f"radar_{DAY}.json"
    if prior:
        run_radar(tmp_path, formal("first"))
    result = formal()
    limit = 1 + int(prior)
    replace = Path.replace

    def fail_receipt(src, dst):
        if dst == day_path:
            raise OSError("interrupt receipt")
        return replace(src, dst)

    with monkeypatch.context() as m:
        m.setattr(Path, "replace", fail_receipt)
        with pytest.raises(OSError, match="interrupt receipt"):
            run_radar(tmp_path, result, limit=limit)
    assert len(leads.load(tmp_path/"leads")["leads"]) == limit
    day_path.with_suffix(".json.tmp").unlink(missing_ok=True)
    replay = run_radar(tmp_path, formal("b") if new_run else result, limit=limit)
    assert bool(replay.get("replayed")) != new_run
    receipt = json.loads(day_path.read_text("utf8"))
    assert receipt["accepted"][-1]["fact"] == "正式消息 a"
    assert "正式消息 a" in str(events_block(digest=None, receipt=receipt, digest_problem=None, radar_problem=None))
    assert receipt["summary"]["new_market"] == len(leads.load(tmp_path/"leads")["leads"]) == limit
    assert not receipt["search_gaps"]["added"]


@pytest.mark.parametrize("raw", ['{"unexpected":1}', "null", "{}", "[]"])
def test_unknown_receipt_is_not_overwritten(tmp_path, raw):
    run_radar(tmp_path, formal())
    day_path = tmp_path / f"radar_{DAY}.json"
    day_path.write_text(raw, encoding="utf8")
    with pytest.raises(ValueError, match="不覆寫"):
        run_radar(tmp_path, formal("b"))
    assert day_path.read_text("utf8") == raw
    assert len(leads.load(tmp_path/"leads")["leads"]) == 1


def test_prior_day_interrupted_delivery_recovers_at_rollover(tmp_path):
    run_radar(tmp_path, formal())
    path = tmp_path / f"radar_{DAY}.json"
    old = json.loads(path.read_text("utf8"))
    path.unlink()
    next_day = DAY+timedelta(days=1)
    result = formal("b")
    result["run_date"] = str(next_day)
    run_radar(tmp_path, result, day=next_day)
    assert json.loads(path.read_text("utf8")) == old
    assert len(leads.load(tmp_path/"leads")["leads"]) == 2


def test_day_summary_counts_search_reject_and_supplement_only_once(tmp_path):
    a, _ = source()
    a["search"].update(searches=3, queries=["半導體"])
    a["items"] = [dict(url="https://unknown.example/test", fact="拒收")]
    run_radar(tmp_path, a, limit=2)
    b = formal("b")
    b["search"].update(searches=2, queries=["silicon"])
    run_radar(tmp_path, b, limit=2)
    replay = run_radar(tmp_path, a, limit=2)
    assert replay["summary"]["searches"] == 3 and replay["summary"]["rejected"] == 1
    receipt = json.loads((tmp_path/f"radar_{DAY}.json").read_text("utf8"))
    summary = receipt["summary"]
    assert summary["searches"] == 5 and summary["queries"] == len(receipt["queries"]) == 2
    assert summary["rejected"] == len(receipt["rejected"]) == 1
    assert receipt["search_gaps"]["counts"]["added"] == 1
    assert not receipt["run_search_gaps"]["added"]
    lines = events_block(digest=None, receipt=receipt, digest_problem=None, radar_problem=None)
    assert "另送補查 1" in lines[1]


@pytest.mark.parametrize("promotion", [False, True])
def test_verified_original_can_take_over_relay_even_if_it_started_as_title(tmp_path, promotion):
    store = committed_title(tmp_path)
    source_id = leads.lead_id_for(URL)
    relay = example(store, "轉述", URL+"/relay")
    key = relay["lead_id"]
    item, = coverage.tasks(store, NOW)[0]["轉述"]
    reply = f"{item['token']}｜承接｜{URL}｜公告第2段｜對過原件與交付條件｜{source_id}"
    with pytest.raises(ValueError, match="承接"):
        coverage.record(store, key, reply, now=NOW)
    if promotion:
        leads.save(store, tmp_path/"leads")
        result, _ = source()
        result["items"] = [dict(url=URL, fact="公司新產品", scope="market", theme="new")]
        run_radar(tmp_path, result)
        store = leads.load(tmp_path/"leads")
    else:
        t, = coverage.tasks(store, NOW)[0]["標題"]
        coverage.record(store, source_id, f"{t['token']}｜已核原文｜{URL}｜正文第2段｜已讀到新產品｜追源", now=NOW)
    leads.triage(store, source_id, go=True, reason="產品", tier=3)
    owner = store["leads"][source_id]
    owner.update(status="parked", refs=dict(**owner["refs"], trace_status="original_obtained",
                                              trace_requires_user="false", trace_gap="resolved"))
    coverage.record(store, key, reply, now=NOW)
    assert not coverage.tasks(store, NOW)[0]["轉述"]
    owner["refs"]["trace_gap"] = "restricted"
    assert coverage.tasks(store, NOW)[0]["轉述"]


@pytest.mark.parametrize("new_title", ["公司法說會", ""])
def test_new_title_replaces_old_in_summary_fallback_impact_and_tags(tmp_path, new_title):
    from engine_b import digest, impact
    from crons.daily_brief import leads_block
    store = leads.empty_store()
    supplement(store, tmp_path, today=DAY, now=NOW, current=source())
    lid = leads.lead_id_for(URL)
    old = store["leads"][lid]
    old["themes"] = {"old": "obsolete"}
    old["entities"] = {"company_ids": ["co:obsolete"]}
    leads.save(store, tmp_path/"leads")
    day = DAY+timedelta(days=1)
    result, _ = source(day)
    result["search"]["titles"][URL] = new_title
    result["items"] = [dict(url=URL, fact="公司正式法說已發布", scope="market", theme="new")]
    run_radar(tmp_path, result, day=day)
    store = leads.load(tmp_path/"leads")
    since = NOW+timedelta(hours=12)
    row, = digest.select_leads(store, now=NOW+timedelta(days=1), since=since)
    assert row["search_version"]["title"] == TITLE
    assert row["first_seen"] == NOW.isoformat() and row["title"] == (new_title or "公司正式法說已發布")
    assert "old" not in row["themes"] and "co:obsolete" not in str(row["entities"])
    leads.triage(store, lid, go=True, tier=3, reason="具名新法說")
    receipt = json.loads((tmp_path/f"radar_{day}.json").read_text("utf8"))
    req = digest.build_request([row], receipt, today=day)
    assert TITLE not in str(req) and req["leads"][0]["title"] == row["title"]
    lines = leads_block(digest=None, todays=[row], since=since, digest_problem=None)
    assert TITLE not in str(lines) and row["title"] in str(lines)
    ctx = impact.Context(briefs=[], readings={}, watches=[], companies={}, shared=frozenset(),
                         node_names={"tech:old": "solid state transformer"}, lifecycle=None)
    assert impact.impact(old, ctx)["nodes_named"]
    assert not digest.impact_bundle([row], {lid}, ctx)[0][0]["nodes_named"]


@pytest.mark.parametrize("reason", ["無新事實", "無新增"])
def test_checked_title_no_change_wording(tmp_path, reason):
    store = leads.empty_store()
    supplement(store, tmp_path, today=DAY, now=NOW, current=source())
    task, = coverage.tasks(store, NOW)[0]["標題"]
    lid = task["lead_id"]
    coverage.record(store, lid, f"{task['token']}｜無新增｜{URL}｜正文｜已比對原件｜沒有變動", now=NOW)
    leads.triage(store, lid, go=False, tier=3, reason=reason)
    assert not coverage.tasks(store, NOW)[0]["轉述"]


def test_archive_warning_survives_later_success_and_counts_distinct_days(tmp_path):
    broken = formal("first")
    del broken["search_calls"]
    run_radar(tmp_path, broken)
    run_radar(tmp_path, dict(broken, run_id="second"))
    run_radar(tmp_path, formal("last"))
    receipt = json.loads((tmp_path/f"radar_{DAY}.json").read_text("utf8"))
    assert not receipt["run_search_gaps"]["counts"].get("invalid_archive")
    assert receipt["search_gaps"]["counts"]["invalid_archive"] == 1
    assert receipt["search_gaps"]["invalid_days"] == [DAY.isoformat()]
    lines = events_block(digest=None, receipt=receipt, digest_problem=None, radar_problem=None)
    assert "存檔待核 1" in lines[1]


@pytest.mark.parametrize("promote", [False, True])
def test_actual_original_must_remain_public_and_unchanged(tmp_path, promote):
    store = committed_title(tmp_path)
    lid = leads.lead_id_for(URL)
    relay = example(store, "轉述", URL+"/relay")["lead_id"]
    def reply():
        item, = coverage.tasks(store, NOW)[0]["轉述"]
        return f"{item['token']}｜承接｜{URL}｜公司公告｜核對出貨日期｜{lid}"
    if promote:
        leads.save(store, tmp_path/"leads")
        result, _ = source()
        result["items"] = [dict(url=URL, fact="公司新產品", scope="market", theme="new")]
        run_radar(tmp_path, result)
        store = leads.load(tmp_path/"leads")
    else:
        t, = coverage.tasks(store, NOW)[0]["標題"]
        coverage.record(store, lid, f"{t['token']}｜已核原文｜{URL}｜正文｜原文已讀｜追源", now=NOW)
    leads.triage(store, lid, go=True, reason="產品", tier=3)
    if not promote:
        coverage.record(store, relay, reply(), now=NOW)
        assert not coverage.tasks(store, NOW)[0]["轉述"]
    leads.advance(store, lid, "researching")
    if not promote:
        assert not coverage.tasks(store, NOW)[0]["轉述"]
    private = "https://intranet.local/loan"
    leads.advance(store, lid, "parked", ref=dict(trace_status="original_obtained",
                  trace_requires_user="false", trace_gap="resolved", trace_next_trigger="無",
                  trace_original_url=private))
    assert coverage.tasks(store, NOW)[0]["轉述"]
    with pytest.raises(ValueError, match="承接"):
        coverage.record(store, relay, reply(), now=NOW)
    leads.annotate_refs(store, lid, refs={"trace_original_url": URL+"/release"})
    coverage.record(store, relay, reply(), now=NOW)
    assert not coverage.tasks(store, NOW)[0]["轉述"]
    leads.annotate_refs(store, lid, refs={"trace_original_url": URL+"/new"})
    assert coverage.tasks(store, NOW)[0]["轉述"]
    coverage.record(store, relay, reply(), now=NOW)
    assert not coverage.tasks(store, NOW)[0]["轉述"]
    leads.annotate_refs(store, lid, refs={"trace_original_url": private})
    assert coverage.tasks(store, NOW)[0]["轉述"]
    with pytest.raises(ValueError, match="承接"):
        coverage.record(store, relay, reply(), now=NOW)


def test_duplicate_text_cannot_cover_changed_or_private_original():
    store = leads.empty_store()
    row = example(store, "待分")
    owner = example(store, "待分", URL+"/other")
    key = owner["lead_id"]
    owner.update(status="parked", refs=dict(trace_status="original_obtained", trace_requires_user="false",
                                             trace_original_url="https://intranet.local/loan"))
    item = dict(reason="重複轉述", filter_kind="duplicate")
    assert intake_review.need_review(row, {"covered_by": key}, item, store)
    with pytest.raises(ValueError, match="承接"):
        leads.triage(store, row["lead_id"], go=False, tier=3, reason=item["reason"], covered_by=key)
    owner["refs"]["trace_original_url"] = URL+"/original"
    leads.triage(store, row["lead_id"], go=False, tier=3, reason=item["reason"], covered_by=key)
    assert not coverage.tasks(store, NOW)[0]["轉述"]
    for new in (URL+"/changed", "https://intranet.local/loan"):
        owner["refs"]["trace_original_url"] = new
        assert coverage.tasks(store, NOW)[0]["轉述"]
    owner["refs"]["trace_original_url"] = URL+"/original"
    for key, value in (("trace_gap", "restricted"), ("trace_requires_user", "true"),
                       ("trace_user_document", "yes"), ("trace_storage_permission", "private")):
        before = owner["refs"].copy()
        owner["refs"][key] = value
        assert not intake_review.covered(row, owner)
        assert coverage.tasks(store, NOW)[0]["轉述"]
        owner["refs"] = before
    owner["refs"].pop("trace_requires_user")
    assert coverage.tasks(store, NOW)[0]["轉述"]

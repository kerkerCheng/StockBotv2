"""Engine B pending-leads 狀態機、去重與 harvest 誠實降級測試（plan U1）。"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from engine_b import leads
from crons import harvest_leads


def test_formatted_write_preserves_bytes_and_failed_commit(tmp_path, monkeypatch):
    import os
    from io import StringIO

    path = tmp_path / "leads.json"
    data = {"leads": {"乙": ["台灣\n🛰", None, 1.25], "甲": {"a": True}}}
    previous = StringIO()
    json.dump(data, previous, ensure_ascii=False, sort_keys=True, indent=2)
    expected = (previous.getvalue() + "\n").replace("\n", os.linesep).encode("utf-8")
    leads.save(data, path)
    assert path.read_bytes() == expected

    def fail(_):
        raise OSError("磁碟未寫入")

    monkeypatch.setattr(os, "fsync", fail)
    with pytest.raises(OSError, match="磁碟未寫入"):
        leads.save({"leads": {}}, path)
    assert path.read_bytes() == expected and list(tmp_path.iterdir()) == [path]


# --- URL 去重 / 註冊冪等 ---------------------------------------------------

def test_register_is_idempotent_by_normalized_url() -> None:
    store = leads.empty_store()
    id1, new1 = leads.register(store, source="s", url="https://Example.com/a/")
    id2, new2 = leads.register(store, source="s", url="https://example.com/a")
    assert id1 == id2  # 正規化後同一 URL
    assert new1 is True and new2 is False
    assert len(store["leads"]) == 1


def test_reregister_does_not_clobber_status_or_triage() -> None:
    store = leads.empty_store()
    lead_id, _ = leads.register(store, source="s", url="https://x.io/1")
    leads.triage(store, lead_id, go=True, tier=2, reason="有新角度")
    leads.advance(store, lead_id, "researching")
    # 同 URL 重複 harvest 不得倒退狀態
    again_id, is_new = leads.register(store, source="s", url="https://x.io/1")
    assert again_id == lead_id and is_new is False
    assert store["leads"][lead_id]["status"] == "researching"
    assert store["leads"][lead_id]["triage"]["decision"] == "go"


def test_reregister_enriches_full_text_and_media_without_clobbering_state() -> None:
    store = leads.empty_store()
    full = ("第一段 " + ("完整 roundup 內容 " * 20)).strip()
    short = full[:140]
    lead_id, _ = leads.register(
        store, source="x:author", url="https://x.com/author/status/1", title=short
    )
    leads.triage(store, lead_id, go=True, tier=3, reason="值得追源")

    again_id, is_new = leads.register(
        store,
        source="x:author",
        url="https://x.com/author/status/1",
        title=full,
        raw_text=full.replace(" ", "\n", 1),
        media=[{
            "media_key": "3_1",
            "type": "photo",
            "url": "https://pbs.twimg.com/media/one.jpg",
            "cache": {
                "local_path": "library/private/lead_media/lead_1/3_1.jpg",
                "sha256": "a" * 64,
                "bytes": 12,
                "content_type": "image/jpeg",
            },
        }],
    )

    lead = store["leads"][lead_id]
    assert again_id == lead_id and is_new is False
    assert lead["status"] == "triaged_go"
    assert lead["triage"]["reason"] == "值得追源"
    assert lead["title"] == full
    assert "\n" in lead["raw_text"]
    assert lead["media"][0]["cache"]["bytes"] == 12


def test_register_rejects_empty_source_and_url() -> None:
    store = leads.empty_store()
    with pytest.raises(ValueError):
        leads.register(store, source="", url="https://x.io/1")
    with pytest.raises(ValueError):
        leads.register(store, source="s", url="   ")


# --- 封閉狀態機 -----------------------------------------------------------

def test_full_forward_path() -> None:
    store = leads.empty_store()
    lead_id, _ = leads.register(store, source="s", url="https://x.io/2")
    leads.triage(store, lead_id, go=True, tier=1, reason="tier1 filing")
    for nxt in ("researching", "action_prepared", "applied"):
        leads.advance(store, lead_id, nxt)
    assert store["leads"][lead_id]["status"] == "applied"


def test_illegal_transition_rejected() -> None:
    store = leads.empty_store()
    lead_id, _ = leads.register(store, source="s", url="https://x.io/3")
    # pending 不能直接跳到 applied
    with pytest.raises(leads.LeadStateError):
        leads.advance(store, lead_id, "applied")


def test_applied_is_terminal_cannot_park() -> None:
    store = leads.empty_store()
    lead_id, _ = leads.register(store, source="s", url="https://x.io/4")
    leads.triage(store, lead_id, go=True, tier=1, reason="ok")
    leads.advance(store, lead_id, "researching")
    leads.advance(store, lead_id, "action_prepared")
    leads.advance(store, lead_id, "applied")
    with pytest.raises(leads.LeadStateError):
        leads.advance(store, lead_id, "parked")


def test_park_and_unpark_clears_triage() -> None:
    store = leads.empty_store()
    lead_id, _ = leads.register(store, source="s", url="https://x.io/5")
    leads.triage(store, lead_id, go=False, tier=4, reason="純社群猜測")
    leads.advance(store, lead_id, "parked")
    assert store["leads"][lead_id]["status"] == "parked"
    leads.advance(store, lead_id, "pending")  # un-park
    assert store["leads"][lead_id]["status"] == "pending"
    assert store["leads"][lead_id]["triage"] is None


def test_advance_unknown_lead_or_status() -> None:
    store = leads.empty_store()
    with pytest.raises(leads.LeadStateError):
        leads.advance(store, "lead_missing", "parked")
    lead_id, _ = leads.register(store, source="s", url="https://x.io/6")
    with pytest.raises(leads.LeadStateError):
        leads.advance(store, lead_id, "nonsense")


def test_annotate_refs_preserves_parked_status_and_triage() -> None:
    store = leads.empty_store()
    lead_id, _ = leads.register(store, source="s", url="https://x.io/audio")
    leads.triage(store, lead_id, go=True, tier=3, reason="待追音訊")
    leads.advance(store, lead_id, "parked")

    lead = leads.annotate_refs(
        store,
        lead_id,
        refs={"outcome": "official_audio_obtained", "asr_timestamp": "00:08:38-00:09:10"},
    )

    assert lead["status"] == "parked"
    assert lead["triage"]["decision"] == "go"
    assert lead["refs"]["asr_timestamp"] == "00:08:38-00:09:10"


def test_annotate_refs_rejects_empty_refs_and_unknown_lead() -> None:
    store = leads.empty_store()
    lead_id, _ = leads.register(store, source="s", url="https://x.io/audio-2")
    with pytest.raises(ValueError):
        leads.annotate_refs(store, lead_id, refs={})
    with pytest.raises(leads.LeadStateError):
        leads.annotate_refs(store, "lead_missing", refs={"outcome": "x"})


# --- triage 約束 ----------------------------------------------------------

def test_triage_requires_reason_and_valid_tier() -> None:
    store = leads.empty_store()
    lead_id, _ = leads.register(store, source="s", url="https://x.io/7")
    with pytest.raises(ValueError):
        leads.triage(store, lead_id, go=True, tier=2, reason="  ")
    with pytest.raises(ValueError):
        leads.triage(store, lead_id, go=True, tier=9, reason="x")


def test_triage_only_from_pending() -> None:
    store = leads.empty_store()
    lead_id, _ = leads.register(store, source="s", url="https://x.io/8")
    leads.triage(store, lead_id, go=True, tier=2, reason="ok")
    with pytest.raises(leads.LeadStateError):
        leads.triage(store, lead_id, go=True, tier=2, reason="再一次")


def test_related_triaged_lead_requeues_machine_linked_trace_backlog() -> None:
    store = leads.empty_store()
    parked_id, _ = leads.register(
        store,
        source="x:old",
        url="https://x.com/old/status/trace",
        title="Waiting for $AXTI primary source",
    )
    # 等待從 park 那一刻起算（[321]）：park 當下就已存在的舊 lead 不該立刻觸發重查，
    # 因為 park 的決定已經考慮過當時的資訊。故時間軸必須真實：先 park，後有新事件。
    leads.triage(
        store, parked_id, go=True, tier=4, reason="需要追原文",
        decided_at="2026-08-01T00:00:00+00:00",
    )
    leads.advance(store, parked_id, "parked", ref={
        "parked_reason": "目前只有 tier 3 轉述",
        "trace_status": "isolated_tier_3",
        "trace_next_trigger": "下一份 AXT filing 或一手文件",
        "trace_requires_user": "false",
    })
    # 2026-10-08（failure log #1）：沒有明示時，標的＝觸發條件點名的公司、只等一手（之前是 lead 全部實體、任何提及）
    refs = store["leads"][parked_id]["refs"]
    assert refs["trace_trigger_kind"] == "entity_filing_signal"
    assert "co:axt" in refs["trace_trigger_entities"]

    event_id, _ = leads.register(
        store,
        source="edgar:AXTI",
        url="https://www.sec.gov/Archives/edgar/data/axt/new-filing",
        title="AXTI 8-K",
    )
    event = leads.triage(
        store,
        event_id,
        go=True,
        tier=1,
        reason="一手 filing，值得追源",
        decided_at="2026-08-02T00:00:00+00:00",
    )

    parked = store["leads"][parked_id]
    assert parked["status"] == "triaged_go"
    assert parked["refs"]["trace_requeue_trigger"] == (
        f"related_triaged_lead:{event_id}"
    )
    assert parked["refs"]["trace_trigger_event_ref"] == f"lead:{event_id}"
    assert event["triage"]["related_trace_requeues"] == [parked_id]


def test_related_signal_never_bypasses_trace_requiring_user() -> None:
    store = leads.empty_store()
    parked_id, _ = leads.register(
        store,
        source="x:old",
        url="https://x.com/old/status/paywall-axti",
        title="$AXTI paywalled report",
    )
    leads.triage(store, parked_id, go=True, tier=4, reason="需要合法 access")
    leads.advance(store, parked_id, "parked", ref={
        "parked_reason": "需使用者提供合法 access",
        "trace_status": "isolated_tier_3",
        "trace_next_trigger": "取得合法報告全文",
        "trace_requires_user": "true",
    })
    event_id, _ = leads.register(
        store,
        source="edgar:AXTI",
        url="https://www.sec.gov/Archives/edgar/data/axt/other",
    )
    leads.triage(store, event_id, go=True, tier=1, reason="新 filing")

    assert store["leads"][parked_id]["status"] == "parked"


def test_campaign_requeue_preserves_prior_triage_receipt() -> None:
    store = leads.empty_store()
    lead_id, _ = leads.register(
        store, source="x:test", url="https://x.com/test/status/1"
    )
    leads.triage(store, lead_id, go=False, tier=4, reason="未追蹤標的")

    lead = leads.requeue_for_triage(
        store,
        lead_id,
        reason="使用者指定 robotics campaign",
        campaign_id="robotics_30d",
        requeued_at="2026-07-29T00:00:00+00:00",
    )

    assert lead["status"] == "pending" and lead["triage"] is None
    assert lead["refs"]["campaign_ids"] == ["robotics_30d"]
    assert lead["triage_history"] == [{
        "status": "triaged_no_go",
        "triage": {
            "decision": "no_go",
            "tier": 4,
            "reason": "未追蹤標的",
            "decided_at": lead["triage_history"][0]["triage"]["decided_at"],
            "priority_flags": {},
        },
        "superseded_at": "2026-07-29T00:00:00+00:00",
        "superseded_reason": "使用者指定 robotics campaign",
        "campaign_id": "robotics_30d",
    }]


def test_campaign_requeue_rejects_non_no_go() -> None:
    store = leads.empty_store()
    lead_id, _ = leads.register(
        store, source="x:test", url="https://x.com/test/status/2"
    )
    with pytest.raises(leads.LeadStateError, match="只允許 triaged_no_go"):
        leads.requeue_for_triage(
            store, lead_id, reason="x", campaign_id="campaign"
        )


# --- harvest_log 誠實降級 -------------------------------------------------

def test_record_run_rejects_unknown_result() -> None:
    store = leads.empty_store()
    with pytest.raises(ValueError):
        leads.record_run(store, source="s", result="maybe", new=0)


def test_record_run_rejects_unknown_failure_class_and_class_on_success() -> None:
    store = leads.empty_store()
    with pytest.raises(ValueError, match="failure_class"):
        leads.record_run(
            store,
            source="s",
            result="fetch_failed",
            new=0,
            failure_class="shrug",
        )
    with pytest.raises(ValueError, match="successful"):
        leads.record_run(
            store,
            source="s",
            result="ok",
            new=0,
            failure_class="access_blocked",
        )


def test_unresolved_harvest_failures_clear_only_after_same_source_recovers() -> None:
    store = leads.empty_store()
    leads.record_run(
        store,
        source="edgar:AXTI",
        result="fetch_failed",
        new=0,
        failure_class="access_blocked",
    )
    leads.record_run(
        store,
        source="customer_ir:casela",
        result="fetch_failed",
        new=0,
        failure_class="tls_failure",
    )
    assert {
        item["source"]: item["failure_class"]
        for item in leads.unresolved_harvest_failures(store)
    } == {
        "customer_ir:casela": "tls_failure",
        "edgar:AXTI": "access_blocked",
    }

    leads.record_run(store, source="edgar:AXTI", result="ok", new=1)

    unresolved = leads.unresolved_harvest_failures(store)
    assert [item["source"] for item in unresolved] == ["customer_ir:casela"]


def test_parse_failed_is_logged_not_silently_empty() -> None:
    store = leads.empty_store()
    with pytest.raises(harvest_leads.HarvestParseError):
        harvest_leads.parse_rss(b"<not valid xml", "aleabitoreddit_rss")
    # 呼叫端要把它記成 parse_failed，而不是當成 0 新文
    leads.record_run(store, source="aleabitoreddit_rss", result="parse_failed", new=0)
    log = store["harvest_log"]
    assert log[-1]["result"] == "parse_failed"


# --- RSS / Atom 解析 ------------------------------------------------------

def test_parse_rss_extracts_items() -> None:
    xml = b"""<?xml version="1.0"?>
    <rss version="2.0"><channel><title>Serenity</title>
      <item><title>InP capacity note</title>
        <link>https://aleabitoreddit.substack.com/p/inp-1</link>
        <pubDate>Tue, 21 Jul 2026 08:00:00 GMT</pubDate></item>
      <item><title>Second post</title>
        <link>https://aleabitoreddit.substack.com/p/post-2</link></item>
    </channel></rss>"""
    items = harvest_leads.parse_rss(xml, "aleabitoreddit_rss")
    assert len(items) == 2
    assert items[0]["url"].endswith("/inp-1")
    assert items[0]["published_at"].startswith("Tue")
    assert items[1]["published_at"] is None


def test_parse_atom_uses_link_href() -> None:
    xml = b"""<?xml version="1.0"?>
    <feed xmlns="http://www.w3.org/2005/Atom">
      <entry><title>Atom item</title>
        <link href="https://example.com/atom-1"/>
        <updated>2026-07-21T00:00:00Z</updated></entry>
    </feed>"""
    items = harvest_leads.parse_rss(xml, "some_atom")
    assert items == [
        {"url": "https://example.com/atom-1", "title": "Atom item",
         "published_at": "2026-07-21T00:00:00Z"}
    ]


# --- EDGAR 純轉換 ---------------------------------------------------------

def test_filings_to_leads_builds_stable_urls() -> None:
    filings = [
        {"accession": "000082031826000013", "primary_doc": "iivi-20260331.htm",
         "form_type": "10-Q", "filed_date": "2026-05-06"},
    ]
    out = harvest_leads.filings_to_leads("COHR", "0000820318", filings)
    assert out[0]["source"] == "edgar:COHR"
    assert out[0]["url"] == (
        "https://www.sec.gov/Archives/edgar/data/820318/"
        "000082031826000013/iivi-20260331.htm"
    )
    assert "10-Q filed 2026-05-06" in out[0]["title"]


def test_auto_no_go_forms_never_reach_the_triage_queue() -> None:
    """Form 4 要留下記錄、但不得吃 pq1 預算。

    2026-09-10 實測 267 筆 Form 4 lead：applied 0、action_prepared 0，其中 160 筆
    走完 triaged_go → pq1 → parked。**不是把 "4" 從 forms 移除**——移除連「大額裁量性
    內部人賣出」的脈絡也一起丟；這裡驗的是「登記了但不進 pending」。
    """
    store = leads.empty_store()
    items = harvest_leads.filings_to_leads("TSM", "1046179", [
        {"accession": "000110465926100001", "primary_doc": "a.htm",
         "form_type": "4", "filed_date": "2026-09-09"},
        {"accession": "000110465926100002", "primary_doc": "b.htm",
         "form_type": "8-K", "filed_date": "2026-09-09"},
    ])
    new = harvest_leads._register_all(store, "edgar:TSM", items, None,
                                      auto_no_go_forms=frozenset({"4"}))
    assert new == 2, "兩筆都要被登記——記錄留著才 grep 得到"
    by_status = {lead["status"]: lead for lead in store["leads"].values()}
    assert set(by_status) == {"triaged_no_go", "pending"}
    assert "4 filed" in by_status["triaged_no_go"]["title"]
    assert "8-K filed" in by_status["pending"]["title"]
    # no_go 必須說得出理由（INV-3：不得靜默沉底）
    assert "pq1 drain" in by_status["triaged_no_go"]["triage"]["reason"]
    # 不在清單裡的 form 一律照舊走 pending → triage
    assert by_status["pending"]["triage"] is None
    # 機械 FILTER 標明判斷者（Phase 1 Step 1.2a）：心跳的「分類層上次成功」靠它排除，不 parse 理由
    assert by_status["triaged_no_go"]["triage"]["decided_by"] == "harvest:auto_no_go_forms"


def test_auto_no_go_forms_must_be_a_subset_of_harvested_forms(tmp_path: Path) -> None:
    """列一個不在 forms 裡的 form＝死設定：規則看起來生效，實際永遠沒東西可套。"""
    bad = tmp_path / "cfg.json"
    bad.write_text(json.dumps({
        "feeds": [],
        "edgar_watch": {"tickers": ["COHR"], "forms": ["8-K"], "auto_no_go_forms": ["4"]},
    }), encoding="utf-8")
    with pytest.raises(ValueError, match="auto_no_go_forms"):
        harvest_leads.load_config(bad)


def test_edgar_watch_derive_flags_must_be_boolean(tmp_path: Path) -> None:
    """推導開關是行為開關：字串 "false" 在 Python 裡是真值，寫錯會靜默打開（L16-3；#133 2026-11-07）。"""
    for key in ("derive_from_tracked", "derive_from_narratives", "derive_from_waits"):
        bad = tmp_path / f"{key}.json"
        bad.write_text(json.dumps({"feeds": [], "edgar_watch": {"tickers": [], "forms": ["8-K"], key: "false"}}),
                       encoding="utf-8")
        with pytest.raises(ValueError, match=key):
            harvest_leads.load_config(bad)


def test_harvest_says_which_edgar_derivation_it_could_not_read(monkeypatch, capsys) -> None:
    """一個推導來源讀不到：其餘照抓，而且 stderr 說得出少了哪一份（INV-3；#133）。"""
    from engine_b import routine_config

    def boom():
        raise OSError("敘事帳本讀不到")

    monkeypatch.setattr(routine_config, "narrative_tickers", boom)
    monkeypatch.setattr(routine_config, "waiting_tickers", lambda: frozenset({"GLW"}))
    got = harvest_leads._edgar_watch_tickers(
        {"tickers": ["AMAT"], "derive_from_narratives": True, "derive_from_waits": True})
    assert got == ["AMAT", "GLW"]
    assert "derive_from_narratives" in capsys.readouterr().err


# --- config fail closed ---------------------------------------------------

def test_load_config_fail_closed_on_missing_fields(tmp_path: Path) -> None:
    bad = tmp_path / "cfg.json"
    bad.write_text(json.dumps({"feeds": [{"source": "x"}]}), encoding="utf-8")
    with pytest.raises(ValueError):
        harvest_leads.load_config(bad)
    bad.write_text(json.dumps({"edgar_watch": {"tickers": "COHR"}}), encoding="utf-8")
    with pytest.raises(ValueError):
        harvest_leads.load_config(bad)


def test_load_config_accepts_repo_default() -> None:
    cfg = harvest_leads.load_config()  # repo 內 crons/harvest_config.json
    assert isinstance(cfg["feeds"], list)  # 2026-07-25 起為空（substack 已由 X 取代）
    assert "aleabitoreddit" in cfg["x_accounts"]["handles"]
    assert "COHR" in cfg["edgar_watch"]["tickers"]


# --- atomic 寫檔 round-trip ----------------------------------------------

def test_save_load_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "sub" / "pending_leads.json"
    store = leads.empty_store()
    lead_id, _ = leads.register(store, source="edgar:COHR",
                                url="https://x.io/9", title="t")
    leads.triage(store, lead_id, go=True, tier=1, reason="ok")
    leads.save(store, path)
    assert path.exists()
    reloaded = leads.load(path)
    assert reloaded["leads"][lead_id]["status"] == "triaged_go"
    assert reloaded["schema_version"] == leads.SCHEMA_VERSION


def test_load_missing_returns_empty_skeleton(tmp_path: Path) -> None:
    store = leads.load(tmp_path / "nope.json")
    assert store == leads.empty_store()


def test_load_lazily_migrates_v1_store_to_v2(tmp_path: Path) -> None:
    path = tmp_path / "pending_leads.json"
    path.write_text(
        json.dumps({"schema_version": "1", "leads": {}, "harvest_log": []}),
        encoding="utf-8",
    )
    assert leads.load(path)["schema_version"] == "2"


def test_status_counts(tmp_path: Path) -> None:
    store = leads.empty_store()
    a, _ = leads.register(store, source="s", url="https://x.io/a")
    b, _ = leads.register(store, source="s", url="https://x.io/b")
    leads.register(store, source="s", url="https://x.io/c")
    leads.triage(store, a, go=True, tier=2, reason="ok")
    leads.triage(store, b, go=False, tier=4, reason="no")
    counts = leads.status_counts(store)
    assert counts == {"triaged_go": 1, "triaged_no_go": 1, "pending": 1}


# --- harvest run 端到端（無網路，注入 items）-----------------------------

def test_run_records_fetch_failed_for_unreachable_feed(monkeypatch) -> None:
    store = leads.empty_store()
    config = {"feeds": [{"source": "dead_feed", "url": "https://0.0.0.0/none"}],
              "edgar_watch": {}}

    def boom(url, **kw):
        raise OSError("no route")

    monkeypatch.setattr(harvest_leads, "fetch_url", boom)
    harvest_leads.run(config, store)
    assert store["harvest_log"][-1] == {
        **store["harvest_log"][-1],
        "source": "dead_feed",
        "result": "fetch_failed",
        "new": 0,
        "failure_class": "transport_failure",
    }
    assert len(store["leads"]) == 0


def test_requeue_consumed_marker_stops_same_entity_waking_lead_repeatedly() -> None:
    """2026-08-12 迴歸：同一個標的重複觸發，會把 pq1 預算耗在必然無產出的重查上。

    park 的理由（缺某份特定文件、內容不屬圖譜材料）不會因為「又一則提到同一檔的
    貼文」而改變，因此第二次以後的同標的觸發必須被擋下；新標的仍應正常喚醒。

    2026-10-08 起「任何提及」不再是預設（failure log #1），這條測的是**明示** `related_entity_signal` 時的消化標記。
    """
    store = leads.empty_store()
    parked_id, _ = leads.register(
        store,
        source="x:old",
        url="https://x.com/old/status/macro",
        title="$AXTI and $LITE macro roundup",
    )
    # 等待從 park 那一刻起算（[321]）：park 當下就已存在的舊 lead 不該立刻觸發重查，
    # 因為 park 的決定已經考慮過當時的資訊。故時間軸必須真實：先 park，後有新事件。
    leads.triage(
        store, parked_id, go=True, tier=4, reason="需要追原文",
        decided_at="2026-08-01T00:00:00+00:00",
    )
    wide = {"trace_trigger_kind": "related_entity_signal", "trace_trigger_entities": ["AXTI", "LITE"]}
    leads.advance(store, parked_id, "parked", ref={
        "parked_reason": "只有 tier 3 轉述",
        "trace_status": "isolated_tier_3",
        "trace_next_trigger": "取得券商報告原文",
        "trace_requires_user": "false",
        **wide,
    })

    def _fire(source: str, url: str, title: str, at: str) -> None:
        lead_id, _ = leads.register(store, source=source, url=url, title=title)
        leads.triage(store, lead_id, go=True, tier=1, reason="一手 filing", decided_at=at)

    # 第一次 AXTI 觸發 → 喚醒
    _fire("edgar:AXTI", "https://sec.gov/axt/1", "AXTI 8-K", "2026-08-02T00:00:00+00:00")
    assert store["leads"][parked_id]["status"] == "triaged_go"
    # [321]：消化標記住在 Event Watch，不再於 lead refs 留第二份——
    # 兩份會偏離，而偏離不會報錯（L16）。
    from engine_b import event_watch as ew

    watch = next(
        w for w in ew.load_watches()["watches"] if w.get("wake_lead") == parked_id
    )
    assert "AXTI" in watch["consumed_entities"]

    # 重新 park 後，同一個 AXTI 再來一次 → 不得再喚醒
    leads.advance(store, parked_id, "parked", ref={
        "parked_reason": "重查後仍無新事證",
        "trace_status": "isolated_tier_3",
        "trace_next_trigger": "取得券商報告原文",
        "trace_requires_user": "false",
        **wide,
    })
    _fire("edgar:AXTI", "https://sec.gov/axt/2", "AXTI 8-K 第二份", "2026-08-03T00:00:00+00:00")
    assert store["leads"][parked_id]["status"] == "parked", (
        "同一標的的第二次觸發不應再喚醒已重查過的 parked lead"
    )

    # 但**新**標的（LITE）仍應喚醒
    _fire("edgar:LITE", "https://sec.gov/lite/1", "LITE 8-K", "2026-08-04T00:00:00+00:00")
    assert store["leads"][parked_id]["status"] == "triaged_go", (
        "尚未消化過的新標的仍必須能觸發重查"
    )


def test_primary_source_signal_only_wakes_on_tier1_documents() -> None:
    """B 類等待條件：等某方未來的具名一手揭露，不是「該實體被提到」。

    用 related_entity_signal 表達時，任何一則提到該公司的推文都會觸發重查，於是每次
    都得到「trigger 沒帶來新東西」（2026-08-12 實測，5 個 pq1 slot 全被這類重排吃光）。
    """
    store = leads.empty_store()
    parked_id, _ = leads.register(
        store,
        source="x:old",
        url="https://x.com/old/status/memo",
        title="$META internal memo 轉述",
    )
    leads.triage(
        store, parked_id, go=True, tier=4, reason="需要 memo 原文",
        decided_at="2026-08-01T00:00:00+00:00",
    )
    leads.advance(store, parked_id, "parked", ref={
        "parked_reason": "只有二手轉述，未見 memo 原文",
        "trace_status": "partial",
        "trace_next_trigger": "Meta 一手揭露",
        "trace_requires_user": "false",
        "trace_trigger_kind": "primary_source_signal",
        "trace_trigger_entities": ["META"],
    })

    def _fire(source: str, url: str, title: str, tier: int, at: str) -> None:
        lead_id, _ = leads.register(store, source=source, url=url, title=title)
        leads.triage(store, lead_id, go=True, tier=tier, reason="r", decided_at=at)

    # 又一則提到 $META 的推文（tier 4）→ 不得觸發
    _fire("x:someone", "https://x.com/a/1", "$META 又有新聞", 4, "2026-08-02T00:00:00+00:00")
    assert store["leads"][parked_id]["status"] == "parked", (
        "primary_source_signal 不應被二手轉述觸發"
    )

    # Meta 的 tier-1 一手 filing → 必須觸發
    _fire("edgar:META", "https://sec.gov/meta/10q", "META 10-Q", 1, "2026-08-03T00:00:00+00:00")
    assert store["leads"][parked_id]["status"] == "triaged_go"
    refs = store["leads"][parked_id]["refs"]
    assert refs["trace_trigger_kind"] == "primary_source_signal", (
        "kind 不得被覆寫回 related_entity_signal，否則限縮只生效一次"
    )
    # 一手來源不以標的消化：下一季的 filing 可能正好含有等待中的揭露
    assert "trace_requeue_consumed_entities" not in refs

    leads.advance(store, parked_id, "parked", ref={
        "parked_reason": "該季 filing 未含 memo 內容",
        "trace_status": "partial",
        "trace_requires_user": "false",
    })
    _fire("edgar:META", "https://sec.gov/meta/10k", "META 10-K", 1, "2026-08-04T00:00:00+00:00")
    assert store["leads"][parked_id]["status"] == "triaged_go", (
        "同一實體的**下一份**一手文件仍必須觸發"
    )


def test_re_park_with_a_narrower_trigger_retargets_the_reused_watch() -> None:
    """2026-10-07 AAOI：研究完重新停放、改成只等 AAOI 自己的申報；沿用的 watch 若不跟著改，
    仍是「AAOI／LITE 有任何新動靜」，下一則提到 LITE 的 CPO 新聞又會把它叫醒（L17 對稱面）。
    2026-10-08 起每次停放都重算觸發條件（明示的照用）：明示同一個寬條件 → 不動；不明示 → 由觸發文字推（只等點名的 AAOI）。"""
    from engine_b import event_watch as ew

    store = leads.empty_store()
    parked_id, _ = leads.register(store, source="x:old", url="https://x.com/old/status/atm",
                                  title="$AAOI ATM done at 105.36 avg, $LITE too")
    leads.triage(store, parked_id, go=True, tier=4, reason="要一手", decided_at="2026-08-01T00:00:00+00:00")
    base = {"parked_reason": "只有推文", "trace_status": "lead_only_tier_4",
            "trace_next_trigger": "AAOI 10-Q 的 ATM 段", "trace_requires_user": "false"}
    wide = {"trace_trigger_kind": "related_entity_signal", "trace_trigger_entities": ["AAOI", "LITE"]}
    leads.advance(store, parked_id, "parked", ref=base | wide)

    def _fire(source: str, url: str, title: str, tier: int, at: str) -> None:
        lead_id, _ = leads.register(store, source=source, url=url, title=title)
        leads.triage(store, lead_id, go=True, tier=tier, reason="r", decided_at=at)

    def _watch() -> dict:
        return next(w for w in ew.load_watches()["watches"] if w.get("wake_lead") == parked_id)

    assert _watch()["kind"] == "related_entity_signal" and "LITE" in _watch()["entities"]
    _fire("x:someone", "https://x.com/a/1", "$LITE CPO 新聞", 4, "2026-08-02T00:00:00+00:00")
    assert store["leads"][parked_id]["status"] == "triaged_go"     # 寬條件：提到 LITE 就醒

    # 明示同一個寬條件 → 沿用，不改
    leads.advance(store, parked_id, "parked", ref=base | wide)
    assert _watch()["kind"] == "related_entity_signal" and not _watch().get("retargets")

    _fire("x:someone", "https://x.com/a/2", "$AAOI 新聞", 4, "2026-08-03T00:00:00+00:00")
    assert store["leads"][parked_id]["status"] == "triaged_go"
    leads.advance(store, parked_id, "parked", ref=base | {
        "trace_trigger_kind": "entity_filing_signal", "trace_trigger_entities": ["AAOI"]})
    watch = _watch()
    assert (watch["kind"], watch["entities"]) == ("entity_filing_signal", ["AAOI"])
    assert watch["retargets"][-1]["from_kind"] == "related_entity_signal"
    assert "LITE" in watch["retargets"][-1]["from_entities"]

    _fire("x:someone", "https://x.com/a/3", "$LITE 又一則", 4, "2026-08-04T00:00:00+00:00")
    _fire("x:someone", "https://x.com/a/4", "$AAOI 又一則推文", 4, "2026-08-05T00:00:00+00:00")
    assert store["leads"][parked_id]["status"] == "parked", "改窄之後，推文不得再叫醒它"
    _fire("edgar:AAOI", "https://sec.gov/aaoi/10q", "AAOI 10-Q", 1, "2026-08-06T00:00:00+00:00")
    assert store["leads"][parked_id]["status"] == "triaged_go", "AAOI 自己的一手申報必須叫醒它"

    # 不明示 → 由觸發文字推：「AAOI 10-Q 的 ATM 段」點名的是 AAOI（不帶 $ 的已登記代號），只等一手
    leads.advance(store, parked_id, "parked", ref=dict(base))
    watch = _watch()
    assert (watch["kind"], watch["entities"]) == ("entity_filing_signal", ["co:applied_optoelectronics"])
    assert watch["retargets"][-1]["from_entities"] == ["AAOI"]


def test_trace_backlog_flags_entries_no_trigger_can_ever_reach() -> None:
    """2026-08-13：既不需人工 authority、又沒有具名標的的 parked lead 已經死了。

    兩種 trace_trigger_kind 都靠具名標的比對；沒有標的就永遠不會命中，而它看起來
    仍在「等事件」。標出來才不會變成安靜沉底的黑洞（同 §10.11 的「有入口沒出口」）。
    """
    store = leads.empty_store()

    def _park(url: str, title: str, ref: dict) -> str:
        lead_id, _ = leads.register(store, source="x:t", url=url, title=title)
        leads.triage(store, lead_id, go=True, tier=4, reason="r")
        leads.advance(store, lead_id, "parked", ref=ref)
        return lead_id

    base = {
        "parked_reason": "trace 未果",
        "trace_status": "isolated_tier_3",
        "trace_requires_user": "false",
    }
    # 有具名標的 → 可觸發
    reachable = _park(
        "https://x.com/a/1", "$AXTI 相關轉述",
        base | {"trace_next_trigger": "AXT 一手揭露"},
    )
    # 有觸發條件、但沒點名任何已登記公司 → 2026-10-08 起等日子（到 TTL 重跑一次路線；failure log #15 ④）
    dated = _park(
        "https://x.com/a/2", "某份政府報告的轉述（無具名公司）",
        base | {"trace_next_trigger": "canonical_dhs_committee_report"},
    )
    # 連觸發條件都沒寫、也沒有明示標的 → 永遠不會命中
    unreachable = _park(
        "https://x.com/a/4", "某份轉述（無具名公司、沒寫觸發條件）", dict(base),
    )
    # 無標的但需人工 authority → 走 pq2，本來就不靠自動觸發
    manual = _park(
        "https://x.com/a/3", "付費報告轉述（無具名公司）",
        base | {"trace_next_trigger": "取得報告原文", "trace_requires_user": "true"},
    )

    rows = {row["lead_id"]: row for row in leads.trace_backlog(store)}
    # [321]：等待狀態由 Event Watch registry 回答。有具名標的的在 park 當下
    # 就自動建 watch，因此是 watching（且拿到到期日）。
    assert rows[reachable]["wake_state"] == "watching"
    assert rows[reachable]["auto_trigger_reachable"] is True
    assert rows[reachable]["unreachable_reason"] is None
    assert rows[reachable]["expires"], "watch 必須帶到期日，無限期等待會腐爛成事實"

    assert rows[dated]["wake_state"] == "watching"
    from engine_b import event_watch as ew

    dated_watch = next(w for w in ew.load_watches()["watches"] if w.get("wake_lead") == dated)
    assert dated_watch["kind"] == "date" and dated_watch["until"] and dated_watch["expires"] > dated_watch["until"]

    # 無具名標的、也沒寫觸發條件 → 建不出觸發條件，是唯一真正的黑洞，必須現形。
    assert rows[unreachable]["wake_state"] == "unwatched"
    assert rows[unreachable]["auto_trigger_reachable"] is False
    assert "沒有對應的 Event Watch" in rows[unreachable]["unreachable_reason"]

    assert rows[manual]["wake_state"] == "pq2_manual"
    assert rows[manual]["auto_trigger_reachable"] is True, (
        "requires_user 走 pq2 人工授權，不該被標成不可達"
    )


def _park_with_trace(store, *, url, title, entities_hint=""):
    lead_id, _ = leads.register(store, source="x:old", url=url, title=title)
    leads.triage(
        store, lead_id, go=True, tier=4, reason="需要追原文",
        decided_at="2026-08-01T00:00:00+00:00",
    )
    leads.advance(store, lead_id, "parked", ref={
        "parked_reason": "目前只有 tier 3 轉述",
        "trace_status": "isolated_tier_3",
        "trace_next_trigger": "下一份一手文件",
        "trace_requires_user": "false",
    })
    return lead_id


def test_consume_fired_lead_watches_requeues_parked_and_reactivates_watch() -> None:
    """段 1（fired_lead_requeue）：不論是誰把 watch 標成 fired，parked lead 都要被排回 pq1。"""
    from engine_b import event_watch as ew

    store = leads.empty_store()
    parked_id = _park_with_trace(
        store, url="https://x.com/old/status/1", title="Waiting for $AXTI primary source",
    )
    watch_data = ew.load_watches()          # conftest 已把 registry 導向暫存檔；park 建了一個 watch
    watch = next(w for w in watch_data["watches"] if w.get("wake_lead") == parked_id)
    # 模擬「另一個呼叫端」（todo sync）把它標成 fired 後存檔，而 triage 路徑再也看不到它
    watch["status"] = "fired"
    watch["woken_by"] = {"kind": "related_entity_signal", "lead_id": "lead_event",
                         "shared_entities": ["AXTI"], "at": "2026-09-08T00:00:00+00:00"}

    result = leads.consume_fired_lead_watches(store, watch_data, at="2026-09-09T00:00:00+00:00")

    assert result["requeued"] == [parked_id]
    lead = store["leads"][parked_id]
    assert lead["status"] == "triaged_go"
    assert lead["refs"]["trace_requeue_trigger"] == f"event_watch:{watch['watch_id']}"
    assert lead["refs"]["trace_trigger_watch_ref"] == watch["watch_id"]
    assert lead["refs"]["trace_trigger_event_ref"] == "lead:lead_event"
    assert watch["status"] == "active"          # 等待條件仍成立，回去續等
    assert result["skipped"] == [] and result["consumed"] == []


def test_due_date_watch_is_not_labelled_as_related_lead_wake() -> None:
    """failure log #191（2026-12-04）：日期型追源 watch 在別則 lead 的 triage 裡到期，曾被記成
    related_triaged_lead:<那則>（共用標的空的），drain 印「這次叫醒：lead:<不相干的那則>」。
    修後：triage 路徑不碰日期型，留 fired 交 consume-fired，標成 watch:<id>、叫醒過即 consume。"""
    from engine_b import event_watch as ew

    store = leads.empty_store()
    dated, _ = leads.register(store, source="x:old", url="https://x.com/a/dated", title="某份轉述（無具名公司）")
    leads.triage(store, dated, go=True, tier=4, reason="需要追原文", decided_at="2026-08-01T00:00:00+00:00")
    leads.advance(store, dated, "parked", ref={
        "parked_reason": "原文已讀", "trace_status": "original_obtained",
        "trace_next_trigger": "no_retry_unless_named_customer", "trace_requires_user": "false",
    })
    watch_data = ew.load_watches()
    watch = next(w for w in watch_data["watches"] if w.get("wake_lead") == dated)
    assert watch["kind"] == "date"
    watch["until"] = "2026-08-02"            # 已到期
    ew.save_watches(watch_data)

    event_id, _ = leads.register(store, source="edgar:AXTI", url="https://www.sec.gov/x/axti-8k", title="AXTI 8-K")
    leads.triage(store, event_id, go=True, tier=1, reason="一手 filing", decided_at="2026-08-03T00:00:00+00:00")

    assert store["leads"][dated]["status"] == "parked", "日期到期不是這則 8-K 叫醒的，不得記成 related_triaged_lead"
    watch_data = ew.load_watches()
    watch = next(w for w in watch_data["watches"] if w.get("wake_lead") == dated)
    assert watch["status"] == "fired"

    result = leads.consume_fired_lead_watches(store, watch_data, at="2026-08-03T01:00:00+00:00")
    refs = store["leads"][dated]["refs"]
    assert result["requeued"] == [dated]
    assert refs["trace_requeue_trigger"] == f"event_watch:{watch['watch_id']}"
    assert refs["trace_trigger_event_ref"] == f"watch:{watch['watch_id']}"
    assert watch["status"] == "consumed"     # 日期型叫醒過就完成；再停放時建下一輪


def test_consume_fired_lead_watches_handles_in_flight_and_terminal_leads() -> None:
    from engine_b import event_watch as ew

    store = leads.empty_store()
    in_flight, _ = leads.register(store, source="edgar:LITE", url="https://x.io/f")
    leads.triage(store, in_flight, go=True, tier=1, reason="一手")
    done, _ = leads.register(store, source="edgar:COHR", url="https://x.io/d")
    leads.triage(store, done, go=False, tier=4, reason="無關")
    watch_data = {"schema_version": 1, "watches": [
        {"watch_id": "ew_a", "status": "fired", "kind": "related_entity_signal",
         "wake_lead": in_flight, "entities": ["LITE"], "expires": "2027-01-01",
         "woken_by": {"kind": "related_entity_signal", "lead_id": "x", "shared_entities": ["LITE"]}},
        {"watch_id": "ew_b", "status": "fired", "kind": "related_entity_signal",
         "wake_lead": done, "entities": ["COHR"], "expires": "2027-01-01", "woken_by": {}},
        {"watch_id": "ew_c", "status": "fired", "kind": "related_entity_signal",
         "wake_lead": "lead_ghost", "entities": ["X"], "expires": "2027-01-01", "woken_by": {}},
        {"watch_id": "ew_d", "status": "active", "kind": "related_entity_signal",
         "wake_lead": in_flight, "entities": ["LITE"], "expires": "2027-01-01", "woken_by": None},
        {"watch_id": "ew_e", "status": "fired", "kind": "fact_verification",
         "wake_pq2": 12, "entities": ["X"], "expires": "2027-01-01", "woken_by": {}},
    ]}

    result = leads.consume_fired_lead_watches(store, watch_data)

    by_id = {w["watch_id"]: w for w in watch_data["watches"]}
    assert result["reactivated"] == [in_flight] and by_id["ew_a"]["status"] == "active"
    assert by_id["ew_b"]["status"] == "consumed"                 # 終局 lead：沒有東西可醒
    assert by_id["ew_c"]["status"] == "consumed"                 # lead 不存在
    assert {row["watch_id"] for row in result["consumed"]} == {"ew_b", "ew_c"}
    assert by_id["ew_d"]["status"] == "active"                   # 沒 fired 的不動
    assert by_id["ew_e"]["status"] == "fired"                    # pq2 型不是本 consumer 的事
    assert store["leads"][in_flight]["status"] == "triaged_go"   # 不重複排隊
    assert store["leads"][done]["status"] == "triaged_no_go"


def test_consume_fired_lead_watches_leaves_unrequeueable_lead_visible() -> None:
    """lead 沒有 trace receipt 時 requeue 會拒絕——必須留在 fired 現形，不硬塞、不吞掉。"""
    store = leads.empty_store()
    lead_id, _ = leads.register(store, source="x:old", url="https://x.io/p")
    leads.triage(store, lead_id, go=True, tier=4, reason="ok")
    store["leads"][lead_id]["status"] = "parked"                 # 直接改：故意沒有 trace receipt
    watch_data = {"schema_version": 1, "watches": [
        {"watch_id": "ew_z", "status": "fired", "kind": "related_entity_signal",
         "wake_lead": lead_id, "entities": ["X"], "expires": "2027-01-01", "woken_by": {}},
    ]}
    result = leads.consume_fired_lead_watches(store, watch_data)
    assert result["requeued"] == []
    assert len(result["skipped"]) == 1 and "trace backlog receipt" in result["skipped"][0]["reason"]
    assert watch_data["watches"][0]["status"] == "fired"
    assert store["leads"][lead_id]["status"] == "parked"


def test_announcements_to_leads_keeps_the_primary_text_and_dedupes_per_announcement() -> None:
    """MOPS 重訊沒有可構造的單則永久連結（ROADMAP Phase 6 / D15）。

    所以兩件事必須同時成立：①去重鍵要能分開同一家公司同一天的兩則；
    ②**一手內容必須自帶**（raw_text），追源不依賴那個 URL 點得開。
    """
    rows = [
        {"company_code": "3105", "company_name": "穩懋", "spoke_date": "2026-09-16",
         "spoke_time": "07:00:03", "subject": "本公司訂購廠務工程公告。",
         "detail": "1.事實發生日：民國115年09月16日", "source_url": "https://example/api"},
        {"company_code": "3105", "company_name": "穩懋", "spoke_date": "2026-09-16",
         "spoke_time": "07:00:03", "subject": "另一則完全不同的重訊",
         "detail": "", "source_url": "https://example/api"},
    ]
    out = harvest_leads.announcements_to_leads("3105.TWO", rows)

    assert [item["source"] for item in out] == ["mops:3105.TWO"] * 2
    # 同一秒的兩則不得撞成同一個 lead——主旨指紋在去重鍵裡。
    assert out[0]["url"] != out[1]["url"]
    assert out[0]["published_at"] == "2026-09-16"
    # ticker 放在標題最前面，entity 解析才對得上（台股中文名對不上 registry 的 display_name）。
    assert out[0]["title"].startswith("3105.TWO ")
    assert "本公司訂購廠務工程公告。" in out[0]["raw_text"]
    assert "民國115年09月16日" in out[0]["raw_text"]
    # 註冊一次之後重跑不得長出第二筆。
    store = leads.empty_store()
    assert harvest_leads._register_all(store, "mops:3105.TWO", out, None) == 2
    assert harvest_leads._register_all(store, "mops:3105.TWO", out, None) == 0


def test_mops_watch_config_rejects_a_watcher_that_watches_nothing() -> None:
    """tickers 空 ＋ derive_from_registry=false ＝ 每天回報成功卻監看 0 檔（L13-2）。"""
    import json
    from pathlib import Path

    base = json.loads(harvest_leads.DEFAULT_CONFIG_PATH.read_text(encoding="utf-8"))
    assert base["mops_watch"]["derive_from_registry"] is True

    def _write(tmp: Path, mops: dict) -> Path:
        payload = dict(base)
        payload["mops_watch"] = mops
        # X 段會另外要求 monthly_spend_cap_usd，這裡只驗 mops 那一段，沿用原檔即可。
        path = tmp / "harvest_config.json"
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return path

    import tempfile

    with tempfile.TemporaryDirectory() as raw:
        tmp = Path(raw)
        ok = _write(tmp, {"tickers": [], "derive_from_registry": True})
        assert harvest_leads.load_config(ok)["mops_watch"]["derive_from_registry"] is True

        blind = _write(tmp, {"tickers": [], "derive_from_registry": False})
        with pytest.raises(ValueError, match="監看 0 檔"):
            harvest_leads.load_config(blind)


def test_mops_watch_manual_list_is_a_floor_not_a_replacement() -> None:
    """derivation 的上游讀不到時不得靜默縮小監看範圍（與 edgar_watch 同一個 fail-safe）。"""
    from engine_b.routine_config import mops_watch_tickers

    watch = {"tickers": ["9999.TWO"], "derive_from_registry": True}
    merged = mops_watch_tickers(watch, registry_tickers=frozenset({"3081.TWO", "AAPL"}))
    assert merged == ["3081.TWO", "9999.TWO"]      # 美股不進台股 watcher
    # 關閉 derivation 時只剩手動清單，手動清單永遠在。
    assert mops_watch_tickers({"tickers": ["9999.TWO"], "derive_from_registry": False},
                              registry_tickers=frozenset({"3081.TWO"})) == ["9999.TWO"]


def test_parked_without_expiry_finds_the_holes_trace_backlog_cannot_see() -> None:
    """INV-2 的黑洞：parked 但**沒有任何機制會讓它回來**（ROADMAP Phase 6，使用者核准 A）。

    ⚠ 這不是 `trace_backlog` 的子集。`trace_backlog` 的入口條件是「有 trace_status 或
    parked_reason 含 trace」——park 時沒留下追源標記的 lead 連進都進不去，於是它的
    `wake_state=unwatched` 永遠數不到它們（2026-09-17 實測：真實池子裡 3 筆黑洞，
    而 trace_backlog 回報 unwatched 0）。
    """
    from engine_b import event_watch as ew

    store = leads.empty_store()

    def _park(url: str, refs: dict | None = None) -> str:
        lead_id, _ = leads.register(store, source="edgar:X", url=url, title="X 8-K")
        leads.triage(store, lead_id, go=False, tier=1, reason="不追")
        leads.advance(store, lead_id, "parked", ref=refs or None)
        return lead_id

    hole = _park("https://e/1")
    with_pq2 = _park("https://e/2", {"pq2_ref": "601"})
    terminal = _park("https://e/3", {"trace_status": "not_pursued",
                                     "parked_reason": "trace 已終局"})
    watched = _park("https://e/4")

    watch_data = ew.load_watches()
    ew.add_watch(watch_data, kind="related_entity_signal", wake_lead=watched,
                 expires="2027-01-01", entities=["X"])
    ew.save_watches(watch_data)

    holes = {row["lead_id"] for row in leads.parked_without_expiry(store)}
    assert hole in holes
    assert with_pq2 not in holes, "有 pq2 編號＝球在待辦池，它自己有生命週期"
    assert terminal not in holes, "terminal trace_status＝追源已有終局，不需要回來"
    assert watched not in holes, "有 watch＝會被事件或到期喚醒"


def test_parked_without_expiry_counts_an_open_pq2_pointing_back_as_covered(monkeypatch) -> None:
    """對稱面（2026-10-07 實測 3 筆全是這一型）：「向你要文件」的 `source_trace_review` 是收集器從 lead 推出來的——
    pq2 那端有 `ref_id`、lead 這端永遠沒有 `pq2_ref`。未結案的項目指回來＝有機制會回來；結案了就不算。
    待辦池讀不到時當成沒有任何項目指回來——多報不少報。"""
    from engine_b import todo

    store = leads.empty_store()

    def _park(url: str) -> str:
        lead_id, _ = leads.register(store, source="directed:x", url=url, title="向你要文件")
        leads.triage(store, lead_id, go=False, tier=3, reason="要文件")
        leads.advance(store, lead_id, "parked", ref={"trace_status": "awaiting_named_disclosure",
                                                     "trace_requires_user": "true"})
        return lead_id

    asked = _park("https://e/ask")
    answered = _park("https://e/answered")
    pool = {"items": [{"n": 716, "type": "source_trace_review", "ref_id": asked, "resolved_at": None},
                      {"n": 717, "type": "source_trace_review", "ref_id": answered,
                       "resolved_at": "2026-10-07T00:00:00+00:00"}], "log": [], "next_n": 718}
    monkeypatch.setattr(todo, "load", lambda *a, **k: pool)
    holes = {row["lead_id"] for row in leads.parked_without_expiry(store)}
    assert asked not in holes, "未結案的 pq2 指回來＝球在待辦池"
    assert answered in holes, "pq2 已結案、又沒有 watch 或終局——那才是黑洞"

    def broken(*_a, **_k):
        raise ValueError("todo pool 格式非法")

    monkeypatch.setattr(todo, "load", broken)
    assert asked in {row["lead_id"] for row in leads.parked_without_expiry(store)}, "待辦池讀不到：多報不少報"


def test_parked_without_expiry_ignores_free_text_parked_reason() -> None:
    """`parked_reason` 是自由文字，**不得決定去留**（L16-3）。

    一筆寫著「只是治理公告、無 thesis 內容」的 lead 讀起來像終局，但機器讀不到散文。
    要讓機器知道它是終局，正確做法是給它一個 terminal `trace_status`。
    """
    store = leads.empty_store()
    lead_id, _ = leads.register(store, source="edgar:X", url="https://e/9", title="X 8-K")
    leads.triage(store, lead_id, go=False, tier=1, reason="治理")
    leads.advance(store, lead_id, "parked", ref={
        "parked_reason": "governance_only_bylaw_quorum_no_supply_chain_or_thesis_content"})

    assert {row["lead_id"] for row in leads.parked_without_expiry(store)} == {lead_id}


def test_one_broken_parked_lead_does_not_block_the_whole_triage(monkeypatch, tmp_path, capsys) -> None:
    """⚠⚠ **一筆壞掉的舊 parked lead 不得阻斷整條分類層**（2026-09-20 實測）。

    事發：triage 一條**全新的** pending lead 時整個命令失敗，錯誤是
    「lead 沒有 trace backlog receipt」——而**壞掉的不是被 triage 的那一條**，
    是一條 entity 有交集的舊 parked lead（全庫當時有 4 條缺 `trace_status`，
    都是 2026-07 的資料，早於 [321] 把 trace 併入 event_watch registry）。

    後果有三層，每一層都比上一層難發現：
    ①分類層是 daily 排程在跑的，所以一筆舊髒資料可以擋住**每天**的分流；
    ②錯誤訊息指向的是**別條 lead**，看的人會去檢查錯的東西；
    ③triage 失敗時新 lead 留在 `pending`，而「沒有新 lead」與「triage 壞了」同形。

    修法：skip 那一筆**並印警告**（INV-3：不得靜默），triage 本身照常完成。
    ⚠ 這不是放寬——被跳過的 watch 會 `reactivate` 回 active，等 receipt 補上再叫醒。
    """
    store = leads.empty_store()
    fresh, _ = leads.register(store, source="x:test", url="https://x.io/fresh")
    store["leads"][fresh]["entities"] = {"tickers": ["AMD"], "company_ids": ["co:amd"]}
    broken, _ = leads.register(store, source="x:test", url="https://x.io/broken")
    leads.triage(store, broken, go=True, tier=4, reason="先讓它成為 parked",
                 classification={"content_type": "sentiment",
                                 "decision_impact": "confidence_only", "reason": "x"})
    store["leads"][broken]["status"] = "parked"
    store["leads"][broken]["entities"] = {"tickers": ["AMD"], "company_ids": ["co:amd"]}
    store["leads"][broken]["refs"] = {}          # ← 缺 trace_status，就是那個壞形狀

    # triage 新 lead 必須成功，不得因為那一筆而整個失敗。
    leads.triage(store, fresh, go=True, tier=4, reason="新 lead 照常分流",
                 classification={"content_type": "structural_fact",
                                 "decision_impact": "candidate_set", "reason": "x"})
    assert store["leads"][fresh]["status"] == "triaged_go"
    assert store["leads"][broken]["status"] == "parked", "壞掉那筆不該被硬拉回來"


_PASS = {"content_type": "structural_fact", "decision_impact": "candidate_set", "reason": "走圖問句"}


def test_directed_dive_requires_classification_before_trace_park():
    store = leads.empty_store()
    lid, _ = leads.register(store, source="directed:deep_dive", url="deep-dive://TEST/2026-12-17")
    ref = {"trace_status": "original_obtained", "parked_reason": "點名已完成"}
    before = json.dumps(store)
    with pytest.raises(leads.LeadStateError, match="做深工單缺分類"):
        leads.advance(store, lid, "parked", ref=ref)
    assert json.dumps(store) == before
    leads.triage(store, lid, go=True, tier=4, reason="查證可承接工序", classification=_PASS,
                 classified_by="interactive:directed")
    receipt = store["leads"][lid]["triage"].copy()
    leads.advance(store, lid, "parked", ref=ref)
    leads.advance(store, lid, "pending")
    leads.advance(store, lid, "parked")
    assert store["leads"][lid]["triage"] == receipt
    assert not leads.dormant_classification_gaps(store)


def test_directed_dive_cannot_add_trace_after_park_but_filter_needs_no_classification():
    store = leads.empty_store()
    lid, _ = leads.register(store, source=leads.DEEP_DIVE_SOURCE, url="deep-dive://TEST/2026-12-18")
    ref = {"trace_status": "not_pursued"}
    leads.advance(store, lid, "parked")
    before = json.dumps(store)
    with pytest.raises(leads.LeadStateError, match="做深工單缺分類"):
        leads.annotate_refs(store, lid, refs=ref)
    assert json.dumps(store) == before
    leads.advance(store, lid, "pending")
    leads.triage(store, lid, go=False, tier=4, reason="取消")
    leads.advance(store, lid, "parked", ref=ref)
    assert not leads.dormant_classification_gaps(store)


def test_classified_by_defaults_to_the_semantic_classifier_and_records_an_interactive_source() -> None:
    """Phase 4 Step 4.5b：PASS 分類是誰下的寫進收據；不給＝分類層（與舊行為相同）。"""
    store = leads.empty_store()
    default, _ = leads.register(store, source="x:test", url="https://x.io/default")
    walked, _ = leads.register(store, source="graph_walk:sole_supplier_self_reported",
                               url="graph-walk://sole_supplier_self_reported/mat:x")
    leads.triage(store, default, go=True, tier=4, reason="r", classification=_PASS)
    leads.triage(store, walked, go=True, tier=4, reason="r", classification=_PASS,
                 classified_by="interactive:graph_walk")
    assert store["leads"][default]["triage"]["classification"]["classified_by"] == "triage_semantic_v1"
    assert store["leads"][walked]["triage"]["classification"]["classified_by"] == "interactive:graph_walk"


def test_classified_by_is_a_closed_vocabulary_and_needs_a_classification() -> None:
    store = leads.empty_store()
    lead_id, _ = leads.register(store, source="x:test", url="https://x.io/typo")
    with pytest.raises(ValueError, match="未登記"):
        leads.triage(store, lead_id, go=True, tier=4, reason="r", classification=_PASS, classified_by="interactive")
    with pytest.raises(ValueError, match="classification"):
        leads.triage(store, lead_id, go=False, tier=4, reason="r", classified_by="interactive:graph_walk")
    assert store["leads"][lead_id]["status"] == "pending"
    # 9E.1 第 9 點：研究輪替 daily 補分有自己的值；同義詞照樣拒收（L16），不借 directed
    for synonym in ("interactive:back_fill", "interactive:backfilled", "backfill"):
        with pytest.raises(ValueError, match="未登記"):
            leads.triage(store, lead_id, go=True, tier=4, reason="r", classification=_PASS, classified_by=synonym)
    leads.triage(store, lead_id, go=True, tier=4, reason="r", classification=_PASS, classified_by="interactive:backfill")
    assert store["leads"][lead_id]["triage"]["classification"]["classified_by"] == leads.BACKFILL_CLASSIFIER


def test_correct_classified_by_changes_only_that_field_and_keeps_the_old_value() -> None:
    """Phase 6 Step 6.3f：已分類 lead 的 classified_by 更正——只改那一欄、舊值與 pq2 收據記在同一個 classification 上。"""
    store = leads.empty_store()
    lead_id, _ = leads.register(store, source="x:test", url="https://x.io/legacy")
    leads.triage(store, lead_id, go=True, tier=4, reason="r", classification=_PASS)
    before = json.loads(json.dumps(store["leads"][lead_id]))
    out = leads.correct_classified_by(store, lead_id, "interactive:directed", pq2=671, reason="互動判斷，不是分類層",
                                      at="2026-10-03T00:00:00+00:00")
    assert out == {"lead_id": lead_id, "from": "triage_semantic_v1", "to": "interactive:directed"}
    cls = store["leads"][lead_id]["triage"]["classification"]
    assert cls["classified_by"] == "interactive:directed"
    assert cls["classified_by_correction"] == {"from": "triage_semantic_v1", "to": "interactive:directed", "pq2": 671,
                                               "reason": "互動判斷，不是分類層", "at": "2026-10-03T00:00:00+00:00"}
    after = json.loads(json.dumps(store["leads"][lead_id]))
    after["triage"]["classification"].pop("classified_by_correction")
    after["triage"]["classification"]["classified_by"] = "triage_semantic_v1"
    assert after == before, "除了那一欄與收據，其他一個字都不動"
    from engine_b import priority

    priority.validate_classification(cls, require_receipt=True)   # 收據鍵不擋既有驗證


def test_correct_classified_by_refuses_unknown_values_and_unclassified_leads() -> None:
    store = leads.empty_store()
    lead_id, _ = leads.register(store, source="x:test", url="https://x.io/raw")
    with pytest.raises(ValueError, match="未登記"):
        leads.correct_classified_by(store, lead_id, "interactive", pq2=1, reason="r")
    with pytest.raises(leads.LeadStateError, match="補分類"):
        leads.correct_classified_by(store, lead_id, "interactive:directed", pq2=1, reason="r")


def test_queue_segments_count_interactive_research_leads_separately() -> None:
    """佇列段 triaged_go_leads 按分類是誰下的分開計——互動起的研究不是分類層在出貨（L12）。"""
    from engine_b import queue_segments

    store = leads.empty_store()
    for n, who in enumerate(("triage_semantic_v1", "interactive:graph_walk", "interactive:graph_walk",
                             "interactive:directed", None)):
        lead_id, _ = leads.register(store, source="x:test", url=f"https://x.io/q{n}")
        leads.triage(store, lead_id, go=True, tier=4, reason="r",
                     classification=None if who is None else _PASS, classified_by=who)
    observed = queue_segments.observe(leads=store["leads"])
    assert observed["triaged_go_by_classifier"] == {
        "interactive:graph_walk": 2, "interactive:directed": 1, "triage_semantic_v1": 1, "unclassified": 1}


def test_directed_research_is_its_own_classifier_not_a_graph_walk_hit() -> None:
    """Phase 5 Step 5.1（#34）：使用者點名／plan 指定的互動研究有自己的值——不再借用 graph_walk（量測時來源標籤要
    分得出「走圖產出」與「點名產出」）。字彙仍是封閉的：同義詞照擋，既有值照收。"""
    store = leads.empty_store()
    directed, _ = leads.register(store, source="directed:phase5-test", url="https://x.io/directed")
    leads.triage(store, directed, go=True, tier=4, reason="使用者點名", classification=_PASS,
                 classified_by="interactive:directed")
    assert store["leads"][directed]["triage"]["classification"]["classified_by"] == "interactive:directed"
    for synonym in ("interactive:user", "directed", "interactive:Directed"):
        lead_id, _ = leads.register(store, source="x:test", url=f"https://x.io/{synonym}")
        with pytest.raises(ValueError, match="未登記"):
            leads.triage(store, lead_id, go=True, tier=4, reason="r", classification=_PASS, classified_by=synonym)


def test_advance_records_each_transition_with_a_time() -> None:
    """2026-10-07：每日訊息①「研究到終局幾條」數的是這裡——每次轉移一筆（時間、從哪、到哪）；非法轉移不留紀錄。"""
    store = leads.empty_store()
    lead_id, _ = leads.register(store, source="test", url="https://example.com/transitions")
    leads.triage(store, lead_id, go=True, tier=3, reason="test")
    leads.advance(store, lead_id, "researching")
    leads.advance(store, lead_id, "parked", ref={"trace_status": "not_pursued"})
    moves = store["leads"][lead_id]["transitions"]
    assert [(m["from"], m["to"]) for m in moves] == [("triaged_go", "researching"), ("researching", "parked")]
    assert all(m["at"] for m in moves)
    with pytest.raises(leads.LeadStateError):
        leads.advance(store, lead_id, "applied")
    assert len(store["leads"][lead_id]["transitions"]) == 2

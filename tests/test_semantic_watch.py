"""語意條件 watch（`semantic_condition`）與語意預篩（Phase 1 Step 1.4；G7、C2、C7）。

守的機制：
- 「kind × 喚醒目標」每一組都有平行消費端的條目，不落到「未知」或預設「假設」（2026-09-02 事故的守門）。
- 語意型 T0 只認 lead 的**來源宣告**（primary、不是持股申報、實體交集、時間在建立之後），**不看 triage**；
  其他 kind 的判準不變。`published_at` 的 ISO 與 RFC 822 都要解析，解析不到只用 first_seen 並計數。
- 登記的驗證：L7 三件套、至少一個 registry 解析得到的 co:*、到期不早於條件寫的日期。
- 判定只在互動（judge）；預篩只標旗、不改狀態，名額每日、沒有 fetcher 的不佔名額、引文必須原文逐字。
- 來源宣告寫成 lead 頂層欄位：經過 register 補強與 backfill_entities(rescan) 之後仍叫得醒（N-a）。
"""
from __future__ import annotations

import json
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from engine_b import event_watch as ew
from engine_b import leads as leads_mod
from engine_b import semantic_prescreen as sp

SIVERS = "co:sivers_semiconductors"
COND = "Sivers 期中或年報揭露 CW DFB laser array 進入量產，或客戶在正式文件具名（2027-03-31 前）"


def _fresh():
    return {"schema_version": 1, "watches": []}


def _semantic(data, **over):
    kwargs = dict(kind=ew.SEMANTIC_KIND, disproof_ref="thesis:thesis/sivers_v4_lane_memo.md#1",
                  source_ref="thesis:thesis/sivers_v4_lane_memo.md#1", expires="2027-06-30",
                  entities=[SIVERS, "SIVE.ST"], condition=COND, check_frequency="每季財報後",
                  action_48h="重讀 thesis 並決定是否 revise", today=date(2026, 9, 24))
    kwargs.update(over)
    watch = ew.add_watch(data, **kwargs)
    watch["created_at"] = "2026-09-24T00:00:00+00:00"
    return watch


def _lead(**over):
    lead = {"source": "mfn:sivers-semiconductors", "source_class": "primary", "company_id": SIVERS,
            "first_seen": "2026-09-25T06:00:00+00:00", "published_at": "Thu, 25 Sep 2026 05:00:00 +0000",
            "title": "Sivers Semiconductors interim report", "entities": {"tickers": [], "company_ids": []},
            "triage": None, "refs": {}}
    lead.update(over)
    return lead


# ---------------------------------------------------------------------------
# kind × 喚醒目標：每一組都要有條目
# ---------------------------------------------------------------------------

def _one_of_each():
    data = _fresh()
    ew.add_watch(data, kind="date", wake_pq2=1, expires="2027-01-01", until="2026-10-01")
    ew.add_watch(data, kind="entity_filing_signal", wake_lead="lead_x", expires="2027-01-01", entities=["NVDA"])
    ew.add_watch(data, kind="fact_verification", hypothesis_ref="hy_1", expires="2027-01-01",
                 fact="x", fact_check_ref="lead_1", entities=["AMD"])
    ew.add_watch(data, kind="related_entity_signal", wake_lead="lead_2", expires="2027-01-01", entities=["COHR"])
    _semantic(data)
    return data


@pytest.mark.parametrize("index", range(5))
def test_every_kind_and_wake_target_has_its_own_entry(index) -> None:
    from engine_b import queue_segments as qs

    watch = _one_of_each()["watches"][index]
    assert "未知 kind" not in ew.watch_detail(watch)
    target = ew.wake_target(watch)
    assert target["kind"] != "unknown"
    if not watch.get("hypothesis_ref"):
        assert target["kind"] != "hypothesis", "沒有假設 id 的 watch 不得被預設成「假設」（§14 陷阱）"
    fired = dict(watch, status="fired")
    segment = qs.classify_watch(fired)
    assert segment and not segment.startswith("unmapped"), segment
    if watch["kind"] == ew.SEMANTIC_KIND:
        assert segment == "semantic_pending_check" and target["kind"] == "disproof"


def test_fired_summary_puts_semantic_watches_in_their_own_bucket(monkeypatch) -> None:
    from engine_b import cli

    data = _one_of_each()
    for watch in data["watches"]:
        watch["status"] = "fired"
    monkeypatch.setattr(ew, "load_watches", lambda *a, **k: data)
    summary, _ = cli._fired_watch_summary()
    assert len(summary["disproof"]) == 1 and all(w.get("hypothesis_ref") for w in summary["hypothesis"])


def test_drain_counters_put_narrative_waits_in_their_own_pile_not_hypothesis_check(monkeypatch) -> None:
    """drain 的段 1 計數器分堆**呼叫 classify_watch**（3.6 覆核）：`wake_brief` 的 date watch 醒來、敘事自己的
    `brief:` 反證醒來，都是「敘事該重寫」，不是假設對照、也不是反證待檢（3.4 在 classify_watch 修過的同一個錯）。"""
    from engine_b import cli

    data = {"watches": [
        {"watch_id": "ew_d", "kind": "date", "status": "fired", "until": "2026-09-01", "expires": "2099-01-01",
         "wake_brief": "co:axt"},
        {"watch_id": "ew_b", "kind": ew.SEMANTIC_KIND, "status": "fired", "source_ref": "brief:ib_x#1",
         "disproof_ref": "brief:ib_x#1", "expires": "2099-01-01", "entities": ["co:axt"], "condition": "c" * 30},
        {"watch_id": "ew_h", "kind": "date", "status": "fired", "until": "2026-09-01", "expires": "2099-01-01",
         "hypothesis_ref": "hyp_1"},
    ]}
    monkeypatch.setattr(ew, "load_watches", lambda *a, **k: data)
    summary, _ = cli._fired_watch_summary()
    assert [w["watch_id"] for w in summary["narrative"]] == ["ew_d", "ew_b"]
    assert [w["watch_id"] for w in summary["hypothesis"]] == ["ew_h"] and summary["disproof"] == []


# ---------------------------------------------------------------------------
# 登記的驗證
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("over, needle", [
    ({"check_frequency": ""}, "L7"),
    ({"action_48h": ""}, "L7"),
    ({"condition": "太短"}, "至少"),
    ({"entities": ["SIVE.ST"]}, "co:"),                                    # 只有 ticker（N-b）
    ({"entities": ["co:not_a_real_company_xyz"]}, "INV-1"),
    ({"expires": "2027-01-01"}, "早於條件自己寫的日期"),                     # 條件寫了 2027-03-31
    ({"expires": "2026-09-01"}, "晚於建立日"),
    ({"source_ref": "memo#1", "disproof_ref": "memo#1"}, "source_ref"),
    ({"disproof_ref": "thesis:other.md#2"}, "disproof_ref"),
])
def test_registration_rejects_incomplete_or_unanchored_conditions(over, needle) -> None:
    with pytest.raises(ew.EventWatchError, match=needle):
        _semantic(_fresh(), **over)


def test_disproof_ref_is_exclusive_to_semantic_and_semantic_requires_it() -> None:
    with pytest.raises(ew.EventWatchError):
        ew.add_watch(_fresh(), kind="related_entity_signal", disproof_ref="thesis:x.md#1",
                     expires="2027-01-01", entities=["COHR"])
    with pytest.raises(ew.EventWatchError):
        _semantic(_fresh(), disproof_ref="", wake_lead="lead_1")


def test_condition_dates_and_published_at_parsing() -> None:
    assert ew.condition_dates("到 2027-06-30 或 2027 年 1 月 5 日") == [date(2027, 6, 30), date(2027, 1, 5)]
    assert ew.parse_published("Tue, 30 Jun 2026 23:15:00 +0000") == date(2026, 6, 30)
    assert ew.parse_published("2026-09-16") == date(2026, 9, 16)
    assert ew.parse_published("2026-08-03T23:35:14.000Z") == date(2026, 8, 3)
    assert ew.parse_published("不是日期") is None


# ---------------------------------------------------------------------------
# T0 矩陣
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("lead, fires", [
    (_lead(), True),                                                                     # 未 triage 的 MFN 公告
    (_lead(source="edgar:X", form_type="8-K", title="8-K"), True),                       # 一手 8-K
    (_lead(form_type="4", triage={"decision": "no_go", "tier": 1}), False),              # Form 4（即使 tier=1）
    (_lead(form_type="SC 13G/A"), False),                                                # 持股申報
    (_lead(source_class="secondary"), False),                                            # secondary feed
    (_lead(source="x:aleabitoreddit", source_class="secondary",
           triage={"decision": "go", "tier": 1}), False),                                # X（triage tier 不算數）
    (_lead(published_at="Tue, 01 Sep 2026 05:00:00 +0000"), False),                     # RFC 822 回補舊文件
    (_lead(published_at="2026-09-01"), False),                                           # ISO 回補舊文件
    (_lead(first_seen="2026-09-23T00:00:00+00:00"), False),                              # 建立之前就出現
    (_lead(company_id="co:iqe"), False),                                                 # 實體沒交集
])
def test_t0_matrix(lead, fires) -> None:
    data = _fresh()
    _semantic(data)
    fired = ew.check_watches(data, leads={"L1": lead}, today=date(2026, 9, 25))
    assert bool(fired) is fires
    if fires:
        woken = data["watches"][0]["woken_by"]
        assert woken["lead_id"] == "L1" and woken["disproof_ref"].startswith("thesis:")


def test_unparsable_published_at_falls_back_to_first_seen_and_is_counted() -> None:
    data = _fresh()
    _semantic(data)
    stats: dict[str, int] = {}
    fired = ew.check_watches(data, leads={"L1": _lead(published_at="sometime")}, today=date(2026, 9, 25),
                             stats=stats)
    assert fired and stats["published_at_unparsed"] == 1


def test_consumed_lead_does_not_refire_and_other_kinds_are_untouched() -> None:
    data = _fresh()
    watch = _semantic(data)
    ew.check_watches(data, leads={"L1": _lead()}, today=date(2026, 9, 25))
    ew.judge(data, watch["watch_id"], touches=False, note="只是股權變動")
    assert watch["status"] == "active"
    assert ew.check_watches(data, leads={"L1": _lead()}, today=date(2026, 9, 26)) == []
    # 其他 kind 的一手判準仍看 triage tier（一個字都不動）
    other = ew.add_watch(data, kind="entity_filing_signal", wake_lead="lead_z", expires="2027-01-01",
                         entities=[SIVERS])
    other["created_at"] = "2026-09-24T00:00:00+00:00"
    fired = ew.check_watches(data, leads={"L2": _lead()}, today=date(2026, 9, 25))
    assert not [f for f in fired if f["kind"] == "entity_filing_signal"], \
        "未 triage 的 lead 對 entity_filing_signal 仍不算一手"
    assert [f["kind"] for f in fired] == [ew.SEMANTIC_KIND]


def test_declared_company_survives_register_enrichment_and_entity_rescan() -> None:
    """N-a：`entities` 會被只從文字重算並覆寫——宣告的公司住頂層欄位，由 lead_entities() 併入。"""
    from engine_b.entities import backfill_entities, lead_entities

    store = leads_mod.empty_store()
    lead_id, _ = leads_mod.register(store, source="mfn:sivers-semiconductors",
                                    url="https://mfn.se/cis/a/sivers-semiconductors/interim-q3-abc12345",
                                    title="Delårsrapport", source_class="primary", company_id=SIVERS)
    leads_mod.register(store, source="mfn:sivers-semiconductors",
                       url="https://mfn.se/cis/a/sivers-semiconductors/interim-q3-abc12345",
                       title="Delårsrapport Q3 2026", raw_text="Sivers ...")          # 內容補強
    backfill_entities(store, rescan=True)
    lead = store["leads"][lead_id]
    assert SIVERS not in (lead["entities"].get("company_ids") or [])   # 文字抽不到全名
    assert SIVERS in lead_entities(lead)                                 # 但宣告仍併入
    lead["first_seen"] = "2026-09-25T06:00:00+00:00"
    data = _fresh()
    _semantic(data)
    assert ew.check_watches(data, leads={lead_id: lead}, today=date(2026, 9, 25))


def test_register_rejects_bad_provenance_and_fills_only_missing_fields() -> None:
    store = leads_mod.empty_store()
    with pytest.raises(leads_mod.LeadProvenanceError):
        leads_mod.register(store, source="x", url="https://e.com/1", source_class="tier1")
    with pytest.raises(leads_mod.LeadProvenanceError):
        leads_mod.register(store, source="x", url="https://e.com/1", company_id="co:made_up_zzz")
    lead_id, _ = leads_mod.register(store, source="x", url="https://e.com/2", source_class="secondary")
    leads_mod.register(store, source="x", url="https://e.com/2", source_class="primary", company_id=SIVERS)
    lead = store["leads"][lead_id]
    assert lead["source_class"] == "secondary" and lead["company_id"] == SIVERS   # 不覆寫、只補缺


def test_harvest_feed_config_must_declare_company_and_class(tmp_path) -> None:
    from crons import harvest_leads as h

    base = {"feeds": [{"source": "f", "url": "https://e.com/rss"}]}
    path = tmp_path / "cfg.json"
    for feed_over in ({}, {"company_id": None}, {"source_class": "primary"},
                      {"company_id": "co:made_up_zzz", "source_class": "primary"},
                      {"company_id": None, "source_class": "first_hand"}):
        cfg = {"feeds": [{**base["feeds"][0], **feed_over}]}
        path.write_text(json.dumps(cfg), encoding="utf-8")
        with pytest.raises(ValueError):
            h.load_config(path)
    cfg = {"feeds": [{**base["feeds"][0], "company_id": None, "source_class": "secondary"}]}
    path.write_text(json.dumps(cfg), encoding="utf-8")
    assert h.load_config(path)["feeds"][0]["source_class"] == "secondary"


def test_provenance_error_is_counted_not_silently_dropped(capsys) -> None:
    from crons import harvest_leads as h

    store = leads_mod.empty_store()
    errors: list[str] = []
    new = h._register_all(store, "edgar:X", [{"url": "https://e.com/a", "title": "X 8-K filed 2026-09-25"}], None,
                          provenance={"source_class": "primary", "company_id": "co:made_up_zzz"}, errors=errors)
    assert new == 1 and len(errors) == 1, "lead 照樣登記、宣告錯誤被計數（不走泛用 ValueError 被吞掉）"
    leads_mod.record_run(store, source="edgar:X", result="ok", new=new, provenance_errors=len(errors))
    assert store["harvest_log"][-1]["provenance_errors"] == 1


def test_backfill_provenance_is_idempotent_and_reads_edgar_forms() -> None:
    store = leads_mod.empty_store()
    leads_mod.register(store, source="edgar:NVDA", url="https://www.sec.gov/a", title="NVDA 8-K filed 2026-09-01 [000001]")
    leads_mod.register(store, source="edgar:NVDA", url="https://www.sec.gov/b", title="NVDA SC 13G/A filed 2026-09-01")
    leads_mod.register(store, source="mfn:sivers-semiconductors", url="https://mfn.se/c", title="t")
    leads_mod.register(store, source="weekly:cpo", url="https://e.com/d", title="t")
    feeds = [{"source": "mfn:sivers-semiconductors", "company_id": SIVERS, "source_class": "primary"}]
    counts = leads_mod.backfill_provenance(store, feeds=feeds)
    assert counts == {"edgar:*": 2, "mfn:sivers-semiconductors": 1}
    forms = sorted(l.get("form_type") for l in store["leads"].values() if l["source"].startswith("edgar"))
    assert forms == ["8-K", "SC 13G/A"]
    assert leads_mod.backfill_provenance(store, feeds=feeds) == {}, "第二次跑不得再改任何東西"
    assert "source_class" not in next(l for l in store["leads"].values() if l["source"] == "weekly:cpo")


# ---------------------------------------------------------------------------
# 判定與計數
# ---------------------------------------------------------------------------

def test_judge_yes_consumes_with_quote_and_no_reactivates_with_note() -> None:
    data = _fresh()
    watch = _semantic(data)
    ew.check_watches(data, leads={"L1": _lead()}, today=date(2026, 9, 25))
    with pytest.raises(ew.EventWatchError):
        ew.judge(data, watch["watch_id"], touches=True, note="觸及", quote="")
    with pytest.raises(ew.EventWatchError):
        ew.judge(data, watch["watch_id"], touches=False, note=" ")
    judgment = ew.judge(data, watch["watch_id"], touches=True, note="量產了", quote="entered volume production")
    assert watch["status"] == "consumed" and judgment["touches"] == "yes" and judgment["handled"] is None


def test_counters_count_semantic_states_and_unreachable_only_when_coverage_given() -> None:
    data = _fresh()
    reachable = _semantic(data)
    _semantic(data, entities=["co:jx_advanced_metals"] if _has("co:jx_advanced_metals") else [SIVERS],
              source_ref="thesis:thesis/sivers_v4_lane_memo.md#2", disproof_ref="thesis:thesis/sivers_v4_lane_memo.md#2")
    ew.check_watches(data, leads={"L1": _lead()}, today=date(2026, 9, 25))
    assert reachable["status"] == "fired"
    c = ew.counters(data)
    assert c["semantic_pending_check"] >= 1 and c["semantic_unreachable"] is None
    c = ew.counters(data, coverage=frozenset({SIVERS}))
    assert c["semantic_unreachable"] == (1 if _has("co:jx_advanced_metals") else 0)


def _has(company_id: str) -> bool:
    from identity.registry import get_registry

    return get_registry().has_company(company_id)


# ---------------------------------------------------------------------------
# 預篩：prepare
# ---------------------------------------------------------------------------

def _fired_semantic(data, n, *, lead_prefix="L"):
    for i in range(n):
        watch = _semantic(data, source_ref=f"thesis:thesis/sivers_v4_lane_memo.md#{i + 1}",
                          disproof_ref=f"thesis:thesis/sivers_v4_lane_memo.md#{i + 1}")
        watch["status"] = "fired"
        watch["woken_by"] = {"kind": ew.SEMANTIC_KIND, "lead_id": f"{lead_prefix}{i}",
                             "at": f"2026-09-25T0{i % 10}:00:00+00:00"}


def _cfg(monkeypatch, segment_chars=60000, overlap=2000, fetch_minutes=6):
    base = ew.load_config()
    monkeypatch.setattr(ew, "load_config", lambda: {**base, "prescreen_segment_chars": segment_chars,
                                                    "prescreen_segment_overlap_chars": overlap,
                                                    "prescreen_fetch_minutes": fetch_minutes})


def test_prepare_has_no_count_cap_and_skips_pairs_already_flagged(tmp_path, monkeypatch) -> None:
    """9E.4：份數上限退役（每日硬上限改成 ⑩b 的分鐘數）——12 條醒著、3 條已標過叫醒它的那一份，其餘 9 對全進批次。"""
    _cfg(monkeypatch)
    data = _fresh()
    _fired_semantic(data, 12)
    for watch in data["watches"][:3]:                 # 稍早那一輪已標 3 對（舊形狀：只有 semantic_flag 一格）
        watch["semantic_flag"] = {"lead_id": watch["woken_by"]["lead_id"], "at": datetime.now(timezone.utc).isoformat(),
                                  "verdict": "cannot_tell"}
    leads = {f"L{i}": {"source": "mops:3105.TWO", "raw_text": f"全文 {i}"} for i in range(12)}
    batch = sp.prepare(data, leads, run_id="r", text_dir=tmp_path)
    assert len(batch["items"]) == 9 and batch["counts"]["candidates"] == 9
    assert "not_in_batch" not in batch["counts"] and "flags_today" not in batch["counts"]
    assert {i["lead_id"] for i in batch["items"]} == {f"L{i}" for i in range(3, 12)}


def test_retired_config_keys_raise_with_a_pointer(tmp_path, monkeypatch) -> None:
    """舊鍵還寫在設定裡就報錯指路，不默默忽略（9E.4 第 5 點）。"""
    base = json.loads(ew.CONFIG_PATH.read_text(encoding="utf-8"))
    assert not set(base) & set(ew.RETIRED_CONFIG_KEYS)
    for key, value in (("semantic_screen_daily_limit", 10), ("prescreen_text_max_chars", 60000)):
        path = tmp_path / f"{key}.json"
        path.write_text(json.dumps({**base, key: value}), encoding="utf-8")
        monkeypatch.setattr(ew, "CONFIG_PATH", path)
        with pytest.raises(ew.EventWatchError, match=key):
            ew.load_config()


def test_no_fetcher_sources_are_counted_not_batched(tmp_path, monkeypatch) -> None:
    _cfg(monkeypatch)
    data = _fresh()
    _fired_semantic(data, 12)
    # 2026-10-27（#96）起 harvest 登記的一手 feed 同主機新聞頁有 fetcher——這裡用沒登記的來源代表「沒有 fetcher」
    leads = {f"L{i}": ({"source": "acme:press", "url": "https://www.acme.example/press/x"}
                       if i < 10 else {"source": "mops:3105.TWO", "raw_text": "全文"}) for i in range(12)}
    batch = sp.prepare(data, leads, run_id="r", text_dir=tmp_path)
    assert batch["counts"]["no_fetcher"] == 10 and len(batch["items"]) == 2


def test_fetch_time_limit_stops_new_fetches_but_stored_text_is_still_used(tmp_path, monkeypatch) -> None:
    """抓全文有時限：到了不再抓新的一份（計數、下一輪重排），已存檔的照用。"""
    _cfg(monkeypatch, fetch_minutes=1)
    data = _fresh()
    _fired_semantic(data, 3)
    (tmp_path / "L2.txt").write_text("已存檔的全文", encoding="utf-8")
    ticks = iter([0.0, 0.0, 120.0, 120.0, 120.0, 120.0])
    fetched: list[str] = []

    def fetcher(lead):
        return lambda: fetched.append(lead["id"]) or f"抓到 {lead['id']}"

    leads = {f"L{i}": {"source": "x", "id": f"L{i}"} for i in range(3)}
    batch = sp.prepare(data, leads, run_id="r", text_dir=tmp_path, fetcher=fetcher, clock=lambda: next(ticks))
    assert fetched == ["L0"]
    assert batch["counts"]["fetch_time_limit"] == 1 and batch["counts"]["reused_text"] == 1
    assert {i["lead_id"] for i in batch["items"]} == {"L0", "L2"}


def test_fetch_failure_is_counted_and_never_replaced_by_the_title(tmp_path, monkeypatch) -> None:
    _cfg(monkeypatch)
    data = _fresh()
    _fired_semantic(data, 1)
    batch = sp.prepare(data, {"L0": {"source": "x", "title": "標題"}}, run_id="r", text_dir=tmp_path,
                       fetcher=lambda lead: (lambda: None))
    assert batch["items"] == [] and batch["counts"]["no_text"] == 1


def test_stored_text_is_reused_without_network_and_long_text_is_segmented_not_truncated(tmp_path, monkeypatch) -> None:
    _cfg(monkeypatch, segment_chars=10, overlap=2)
    data = _fresh()
    _fired_semantic(data, 1)
    text = "已存檔的全文，超過十個字的長度"
    (tmp_path / "L0.txt").write_text(text, encoding="utf-8")

    def boom():
        raise AssertionError("不得重抓")

    batch = sp.prepare(data, {"L0": {"source": "x"}}, run_id="r", text_dir=tmp_path, fetcher=lambda lead: boom)
    assert batch["counts"]["reused_text"] == 1 and batch["counts"]["segmented"] == 1
    items = batch["items"]
    assert [i["segment"] for i in items] == [1, 2] and all(i["segments"] == 2 for i in items)
    assert [i["doc_key"] for i in items] == ["L0#1", "L0#2"]
    # 每一個字都在某一段裡（不截斷）；相鄰兩段重疊 2 字
    assert items[0]["start"] == 0 and items[-1]["end"] == len(text)
    assert items[0]["end"] - items[1]["start"] == 2


def test_segment_spans_cover_everything_with_the_declared_overlap() -> None:
    assert sp.segment_spans(5, 10, 2) == [(0, 5)]
    assert sp.segment_spans(10, 10, 2) == [(0, 10)]
    spans = sp.segment_spans(25, 10, 2)
    assert spans == [(0, 10), (8, 18), (16, 25)]


def test_segmented_prompt_shows_only_that_segment_and_echoes_the_segment_number(tmp_path, monkeypatch) -> None:
    from crons import llm_step

    _cfg(monkeypatch, segment_chars=10, overlap=2)
    data = _fresh()
    _fired_semantic(data, 1)
    (tmp_path / "L0.txt").write_text("AAAAAAAAAABBBBBBBBBB", encoding="utf-8")
    batch = sp.prepare(data, {"L0": {"source": "x"}}, run_id="r", text_dir=tmp_path,
                       fetcher=lambda lead: (lambda: None))
    second = [i for i in batch["items"] if i["segment"] == 2]
    prompt = llm_step.compose_prescreen_prompt(second)
    assert "第 2／3 段" in prompt and "segment: 2" in prompt
    assert "AAAAAAAAAA" not in prompt and "AABBBBBBBB" in prompt


def test_edgar_url_parsing_and_ownership_paths_are_explicit_absence() -> None:
    assert sp.parse_edgar_url("https://www.sec.gov/Archives/edgar/data/1045810/000104581026000073/q2.htm") == (
        "1045810", "000104581026000073", "q2.htm")
    assert sp.parse_edgar_url(
        "https://www.sec.gov/Archives/edgar/data/1633978/000171491026000003/xslF345X06/form4.xml") is None
    assert sp.parse_edgar_url("https://example.com/Archives/edgar/data/1/2/x.htm") is None
    assert sp.fetcher_for({"url": "https://www.sivers-semiconductors.com/press/x"}) is None


def test_xbrl_header_is_stripped_from_the_cover_page_on() -> None:
    text = "mrvl-20260801 false 2027 Q2 http://fasb.org/us-gaap/2026#X UNITED STATES SECURITIES AND EXCHANGE COMMISSION Form 10-Q"
    assert sp.strip_xbrl_header(text).startswith("UNITED STATES SECURITIES AND EXCHANGE COMMISSION")
    assert sp.strip_xbrl_header("no cover here") == "no cover here"
    # 2026-10-08 起 EDGAR 走共用文字化：封面兩個段落各自一行（failure log #5）——字間空白不拘
    split = "ix:header taxonomy junk\nUNITED STATES\nSECURITIES AND EXCHANGE COMMISSION\nWashington, D.C."
    assert sp.strip_xbrl_header(split).startswith("UNITED STATES\nSECURITIES AND EXCHANGE COMMISSION")


def test_mfn_text_only_talks_to_mfn_and_never_fetches_attachments(monkeypatch) -> None:
    import fetchers.mfn as mfn

    hosts: list[str] = []

    class Session:
        def get(self, url, timeout=None):
            from urllib.parse import urlsplit

            hosts.append(urlsplit(url).netloc)

            class Resp:
                text = "<html>page</html>"

                def raise_for_status(self):
                    return None

            return Resp()

    monkeypatch.setattr(mfn, "parse_release_page", lambda html: {"text": "公告正文", "attachments": ["x.pdf"]})
    monkeypatch.setattr("fetchers.utils.rate_sleep", lambda *a, **k: None)
    assert sp.fetch_mfn_text("https://mfn.se/cis/a/sivers-semiconductors/q3-abc12345", session=Session()) == "公告正文"
    assert hosts == ["mfn.se"]
    with pytest.raises(ValueError):
        sp.fetch_mfn_text("https://mb.cision.com/x.pdf", session=Session())


# ---------------------------------------------------------------------------
# 預篩：apply
# ---------------------------------------------------------------------------

def _apply_setup(tmp_path, n=2):
    data = _fresh()
    _fired_semantic(data, n)
    items = []
    for i in range(n):
        path = tmp_path / f"L{i}.txt"
        path.write_text("The CW DFB laser array\nentered   volume production in Q3.", encoding="utf-8")
        items.append({"watch_id": data["watches"][i]["watch_id"], "lead_id": f"L{i}", "text_path": str(path)})
    return data, {"run_id": "r1", "items": items}


def _flag(item, verdict="likely_touches", quote="entered volume production", **over):
    return {"watch_id": item["watch_id"], "lead_id": item["lead_id"], "verdict": verdict, "quote": quote,
            "note": "x", "session_id": "s1", **over}


def test_apply_writes_only_the_flag_and_never_changes_status(tmp_path) -> None:
    data, batch = _apply_setup(tmp_path)
    result = {"run_id": "r1", "flags": [_flag(batch["items"][0]),
                                        _flag(batch["items"][1], verdict="cannot_tell", quote=None)]}
    summary = sp.apply(data, batch, result, run_id="r1")
    assert summary["flagged"] == 2 and summary["by_verdict"] == {"likely_touches": 1, "likely_unrelated": 0,
                                                                 "cannot_tell": 1}
    assert all(w["status"] == "fired" for w in data["watches"]), "預篩只標旗、不改狀態（G7）"
    assert data["watches"][0]["semantic_flag"]["session_id"] == "s1"


@pytest.mark.parametrize("mutate, reason", [
    (lambda f: f.update(quote=None), "缺引文"),
    (lambda f: f.update(quote="went bankrupt"), "逐字"),
    (lambda f: f.update(verdict="maybe"), "字彙"),
    (lambda f: f.pop("verdict"), "缺"),
    (lambda f: f.update(watch_id=""), "缺"),
    (lambda f: f.update(lead_id="L_other"), "not_in_batch"),
])
def test_apply_rejects_bad_proposals(tmp_path, mutate, reason) -> None:
    data, batch = _apply_setup(tmp_path, n=1)
    proposal = _flag(batch["items"][0])
    mutate(proposal)
    summary = sp.apply(data, batch, {"run_id": "r1", "flags": [proposal]}, run_id="r1")
    assert summary["flagged"] == 0 and summary["rejected"] == 1
    assert reason in summary["rejections"][0]["reason"]
    assert "semantic_flag" not in data["watches"][0]


def test_whitespace_only_differences_in_the_quote_still_match(tmp_path) -> None:
    data, batch = _apply_setup(tmp_path, n=1)
    summary = sp.apply(data, batch, {"run_id": "r1", "flags": [_flag(batch["items"][0], quote="laser array entered volume\nproduction")]},
                       run_id="r1")
    assert summary["flagged"] == 1


def test_duplicate_pairs_are_all_rejected(tmp_path) -> None:
    data, batch = _apply_setup(tmp_path, n=1)
    item = batch["items"][0]
    summary = sp.apply(data, batch, {"run_id": "r1", "flags": [_flag(item), _flag(item, verdict="cannot_tell", quote=None)]},
                       run_id="r1")
    assert summary["flagged"] == 0 and summary["rejected"] == 2


# ---------------------------------------------------------------------------
# 9E.4：預篩的單位是 (等待, 文件) 配對（#209 向前修）
# ---------------------------------------------------------------------------

def _two_docs(at_same_moment=True):
    """兩則一手文件比中同一條語意等待。同一刻（同一次 check_watches）或第二份在醒著之後才到。"""
    data = _fresh()
    watch = _semantic(data)
    leads = {"L1": _lead(), "L2": _lead(title="Sivers capital markets day", first_seen="2026-09-25T07:00:00+00:00")}
    if at_same_moment:
        ew.check_watches(data, leads=leads, today=date(2026, 9, 25))
    else:
        ew.check_watches(data, leads={"L1": leads["L1"]}, today=date(2026, 9, 25))
    return data, watch, leads


def test_one_document_returns_are_unchanged() -> None:
    """約束①：只有一份文件時，標旗與放行的回傳與 9E.4 之前逐字相同（legacy `semantic_flag` 那一格照寫）。"""
    data = _fresh()
    watch = _semantic(data)
    ew.check_watches(data, leads={"L1": _lead()}, today=date(2026, 9, 25))
    assert ew.episode_leads(watch) == ["L1"] and ew.current_lead(watch) == "L1"
    assert ew.flag_for_current(watch) is None
    entry = ew.flag(data, watch["watch_id"], lead_id="L1", verdict="cannot_tell", session_id="s")
    assert ew.flag_for_current(watch) == entry == watch["semantic_flag"] == watch["semantic_flags"]["L1"]


def test_old_records_are_read_as_they_are_and_not_rewritten() -> None:
    """約束②：9E.4 之前的紀錄（沒有 `matched`、只有一格 `semantic_flag`）照它的 lead_id 讀回去，不改寫。"""
    watch = {"watch_id": "ew_old", "status": "fired", "kind": ew.SEMANTIC_KIND, "consumed_leads": ["L1", "L2"],
             "woken_by": {"kind": ew.SEMANTIC_KIND, "lead_id": "L1", "at": "2026-12-01T00:00:00+00:00"},
             "semantic_flag": {"lead_id": "L1", "verdict": "likely_unrelated", "quote": None}}
    before = json.dumps(watch, sort_keys=True)
    assert ew.flag_for_current(watch)["verdict"] == "likely_unrelated"
    assert ew.pending_leads(watch) == ["L1"]          # 落地前就在 consumed_leads 的 L2 不是今天的候選（9E.5 回補的事）
    assert [p["lead_id"] for p in sp.screen_pairs({"watches": [watch]}, {})] == []    # L1 已標過
    assert json.dumps(watch, sort_keys=True) == before


def test_same_moment_documents_are_not_counted_as_seen() -> None:
    """約束④：同一刻比中、沒有標旗也沒有判定的那一份，不因為進了 consumed_leads 就算看過——判完叫醒它的那一則照舊醒著。"""
    data, watch, leads = _two_docs()
    waker = watch["woken_by"]["lead_id"]
    other = ({"L1", "L2"} - {waker}).pop()
    assert set(watch["consumed_leads"]) == {"L1", "L2"}                 # 叫醒過
    assert ew.pending_leads(watch) == [waker, other]                   # 但都還沒對過條件
    assert [(p["lead_id"], p["pair"]) for p in sp.screen_pairs(data, leads)] == [(waker, "current"), (other, "episode")]
    ew.judge(data, watch["watch_id"], touches=False, note="叫醒它的那一則無關")
    assert watch["status"] == "fired" and ew.current_lead(watch) == other
    assert [p["lead_id"] for p in sp.screen_pairs(data, leads)] == [other]
    ew.judge(data, watch["watch_id"], touches=False, note="第二份也無關")
    assert watch["status"] == "active"
    assert [j["lead_id"] for j in watch["judgments"]] == [waker, other]
    assert ew.check_watches(data, leads=leads, today=date(2026, 9, 26)) == []      # 兩份都叫醒過，不再醒


def test_flags_are_kept_per_pair_and_the_next_document_is_recognised_as_flagged() -> None:
    """約束③：一條等待同時留著好幾份文件的標旗；判完第一份輪到下一份時，認得出它早就標過（判定佇列不需要再同步）。"""
    data, watch, leads = _two_docs()
    waker = watch["woken_by"]["lead_id"]
    other = ({"L1", "L2"} - {waker}).pop()
    ew.flag(data, watch["watch_id"], lead_id=waker, verdict="likely_unrelated")
    ew.flag(data, watch["watch_id"], lead_id=other, verdict="cannot_tell")
    assert set(watch["semantic_flags"]) == {"L1", "L2"}
    assert ew.flag_for_current(watch)["verdict"] == "likely_unrelated"
    first = ew.judge(data, watch["watch_id"], touches=False, note="無關")
    assert first["lead_id"] == waker and first["prescreen_verdict"] == "likely_unrelated"
    assert ew.flag_for_current(watch)["verdict"] == "cannot_tell"      # 不是「這一次叫醒沒排進預篩」
    assert sp.screen_pairs(data, leads) == []                         # 兩對都標過，不重排
    second = ew.judge(data, watch["watch_id"], touches=False, note="也無關")
    assert second["lead_id"] == other and second["prescreen_verdict"] == "cannot_tell"


def test_a_document_arriving_while_fired_is_screened_and_joins_the_wake(tmp_path) -> None:
    """醒著之後才到、此刻比得到的那一份＝extra 配對：⑩a 列進批次、⑩c 標旗時併進這一次醒來；判完不再叫醒。"""
    data, watch, leads = _two_docs(at_same_moment=False)
    assert ew.episode_leads(watch) == ["L1"] and [lid for lid, _ in ew.fresh_matches(watch, leads)] == ["L2"]
    pairs = sp.screen_pairs(data, leads)
    assert [(p["lead_id"], p["pair"]) for p in pairs] == [("L1", "current"), ("L2", "extra")]
    batch = sp.prepare(data, leads, run_id="r", text_dir=tmp_path, fetcher=lambda lead: (lambda: "全文 " + lead["title"]))
    result = {"run_id": "r", "flags": [
        {"watch_id": i["watch_id"], "lead_id": i["lead_id"], "segment": None, "verdict": "likely_unrelated",
         "quote": None, "note": "無關", "session_id": "s"} for i in batch["items"]]}
    summary = sp.apply(data, batch, result, run_id="r")
    assert summary["flagged"] == 2 and watch["status"] == "fired"
    assert ew.episode_leads(watch) == ["L1", "L2"] and "L2" in watch["consumed_leads"]
    ew.judge(data, watch["watch_id"], touches=False, note="L1 無關")
    assert watch["status"] == "fired"                                 # L2 還沒判
    ew.judge(data, watch["watch_id"], touches=False, note="L2 無關")
    assert watch["status"] == "active" and ew.check_watches(data, leads=leads, today=date(2026, 9, 26)) == []


def test_judge_can_take_a_named_document_that_arrived_while_fired() -> None:
    data, watch, leads = _two_docs(at_same_moment=False)
    with pytest.raises(ew.EventWatchError, match="沒有待判的"):
        ew.judge(data, watch["watch_id"], touches=False, note="x", lead_id="L9", leads=leads)
    judgment = ew.judge(data, watch["watch_id"], touches=False, note="L2 無關", lead_id="L2", leads=leads)
    assert judgment["lead_id"] == "L2" and judgment["prescreen_verdict"] is None
    assert watch["status"] == "fired" and ew.current_lead(watch) == "L1"
    with pytest.raises(ew.EventWatchError, match="沒有待判的"):          # 一份文件一筆判定
        ew.judge(data, watch["watch_id"], touches=False, note="again", lead_id="L2", leads=leads)
    ew.judge(data, watch["watch_id"], touches=False, note="L1 無關")
    assert watch["status"] == "active"


def test_touches_on_any_document_consumes_with_that_documents_quote() -> None:
    data, watch, leads = _two_docs()
    waker = watch["woken_by"]["lead_id"]
    other = ({"L1", "L2"} - {waker}).pop()
    ew.judge(data, watch["watch_id"], touches=False, note="無關")
    judgment = ew.judge(data, watch["watch_id"], touches=True, note="量產了", quote="entered volume production")
    assert watch["status"] == "consumed" and judgment["lead_id"] == other


# ---- 分段合併（9E.4 第 6 點；規則寫死）---------------------------------------------------

def _v(verdict, quote=None):
    return {"verdict": verdict, "quote": quote, "session_id": "s", "note": "n"}


def test_segment_merge_rule() -> None:
    assert sp.merge_segments({1: _v("likely_unrelated"), 2: _v("likely_touches", "q")}, 2)["verdict"] == "likely_touches"
    assert sp.merge_segments({1: _v("likely_touches", "q")}, 3)["verdict"] == "likely_touches"   # 任一段觸及＝觸及
    merged = sp.merge_segments({1: _v("likely_unrelated"), 2: _v("likely_unrelated")}, 2)
    assert merged["verdict"] == "likely_unrelated" and "2 段都判無關" in merged["note"]
    assert sp.merge_segments({1: _v("likely_unrelated"), 2: _v("cannot_tell")}, 2)["verdict"] == "cannot_tell"
    # 一段說無關、另一段沒回：不是整份無關（不標，下一輪重排）
    assert sp.merge_segments({1: _v("likely_unrelated")}, 2) is None
    assert sp.merge_segments({None: _v("likely_unrelated")}, 1)["verdict"] == "likely_unrelated"


def test_apply_merges_segments_and_leaves_incomplete_pairs_unflagged(tmp_path) -> None:
    data = _fresh()
    _fired_semantic(data, 2)
    text = tmp_path / "doc.txt"
    text.write_text("part one about governance. part two: entered volume production.", encoding="utf-8")
    items = []
    for i, watch in enumerate(data["watches"]):
        for k in (1, 2):
            items.append({"watch_id": watch["watch_id"], "lead_id": f"L{i}", "segment": k, "segments": 2,
                          "text_path": str(text), "doc_key": f"L{i}#{k}"})
    batch = {"run_id": "r", "items": items}
    w0, w1 = (w["watch_id"] for w in data["watches"])
    flags = [{"watch_id": w0, "lead_id": "L0", "segment": 1, "verdict": "likely_unrelated", "quote": None, "note": "a"},
             {"watch_id": w0, "lead_id": "L0", "segment": 2, "verdict": "likely_touches",
              "quote": "entered volume production", "note": "b"},
             {"watch_id": w1, "lead_id": "L1", "segment": 1, "verdict": "likely_unrelated", "quote": None, "note": "c"}]
    summary = sp.apply(data, batch, {"run_id": "r", "flags": flags,
                                     "unsent": [{"watch_id": w1, "lead_id": "L1", "segment": 2,
                                                 "reason": "dropped:timeout"}]}, run_id="r")
    assert summary["flagged"] == 1 and summary["partial_segments"] == 1 and summary["segmented_pairs"] == 2
    assert data["watches"][0]["semantic_flags"]["L0"]["verdict"] == "likely_touches"
    assert "semantic_flags" not in data["watches"][1]


def test_apply_counts_unsent_pairs_apart_from_unanswered(tmp_path) -> None:
    data, batch = _apply_setup(tmp_path, n=3)
    items = batch["items"]
    result = {"run_id": "r1", "flags": [_flag(items[0])],
              "unsent": [{"watch_id": items[1]["watch_id"], "lead_id": "L1", "segment": None,
                          "reason": "not_run:time_limit"}]}
    summary = sp.apply(data, batch, result, run_id="r1")
    assert summary["unsent"] == 1 and summary["unsent_by_reason"] == {"not_run:time_limit": 1}
    assert summary["not_answered"] == 1 and summary["unanswered"] == [f"{items[2]['watch_id']}／L2"]


@pytest.mark.parametrize("kind", ["run_id_param", "stale_result", "missing_file", "bad_json"])
def test_cmd_apply_writes_nothing_when_the_run_does_not_match(tmp_path, monkeypatch, kind) -> None:
    data, batch = _apply_setup(tmp_path, n=1)
    saved: list = []
    monkeypatch.setattr(ew, "load_watches", lambda *a, **k: data)
    monkeypatch.setattr(ew, "save_watches", lambda *a, **k: saved.append(1))
    batch_path = tmp_path / "batch.json"
    batch_path.write_text(json.dumps(batch), encoding="utf-8")
    result_path = tmp_path / "result.json"
    result = {"run_id": "r1", "flags": [_flag(batch["items"][0])]}
    run_id = "r1"
    if kind == "run_id_param":
        run_id = "r2"
    elif kind == "stale_result":
        result["run_id"] = "earlier-same-day"
    if kind == "bad_json":
        result_path.write_text("{nope", encoding="utf-8")
    elif kind != "missing_file":
        result_path.write_text(json.dumps(result), encoding="utf-8")
    code = sp.cmd_apply(result_path=result_path, batch_path=batch_path, run_id=run_id)
    assert code != 0 and not saved and "semantic_flag" not in data["watches"][0]


def test_prescreen_schema_verdicts_equal_the_closed_vocabulary() -> None:
    root = Path(__file__).resolve().parents[1]
    schema = json.loads((root / "crons" / "prescreen_schema.json").read_text(encoding="utf-8"))
    item = schema["properties"]["flags"]["items"]
    assert tuple(item["properties"]["verdict"]["enum"]) == ew.PRESCREEN_VERDICTS
    assert item["additionalProperties"] is False and set(item["required"]) == set(item["properties"])
    assert item["properties"]["quote"]["type"] == ["string", "null"]

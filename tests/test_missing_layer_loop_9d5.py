"""Phase 9D Step 9D.5：缺層閉環——過門檻才鑄 pq2（同時 ≤ 2）、drop 不換號重生、go 不代做研究、拆完的「不養」、
每日頁與短版 ③ 沒過門檻的只計數、`todo sync` 最後一步。全部只寫 tmp_path（不碰真的 lead 登記、待辦池、缺層帳）。
"""
from __future__ import annotations

import copy
import json
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from engine_b import decompose_proposals as dp
from engine_b import missing_layers as ml
from engine_b import todo

NOW = datetime(2026, 12, 13, 5, 30, tzinfo=timezone.utc)
LATER = datetime(2026, 12, 14, 5, 30, tzinfo=timezone.utc)
CFG = ml.load_threshold()


def _lead(name: str, *, source: str, first_seen: str = "2026-12-01T00:00:00Z", published_at: str | None = None,
          url: str | None = None, status: str = "parked", title: str = "T", source_class: str | None = None,
          refs: dict | None = None) -> dict:
    r = {"missing_layer_name": name, **(refs or {})}
    if url:
        r["primary_url"] = url
    lead = {"status": status, "first_seen": first_seen, "source": source, "title": title, "refs": r}
    if published_at:
        lead["published_at"] = published_at
    if source_class:
        lead["source_class"] = source_class
    return lead


def _two_family_leads(name: str = "探針卡") -> dict:
    return {
        "lead_aaaaaaaa0001": _lead(name, source="x:Alpha", url="https://x.com/Alpha/status/1",
                                   published_at="2026-11-01T00:00:00Z", title="alpha 說探針卡缺"),
        "lead_aaaaaaaa0002": _lead(name, source="x:beta", url="https://x.com/beta/status/2",
                                   first_seen="2026-12-02T00:00:00Z", published_at="2026-12-02T00:00:00Z",
                                   title="beta 也說"),
    }


def _loop(pool, leads, ledger, *, snapshot=None, now=NOW, cfg=CFG):
    rows, problems = ml.load(ledger)
    assert not problems
    return dp.layer_loop(pool, leads=leads, decision_rows=rows, decisions_path=ledger, cfg=cfg,
                         snapshot=snapshot if snapshot is not None else dp.snapshot_from([], []),
                         burden=dp.Burden(readings=12, watches=345), now=now)


def _rows(leads: dict, name: str) -> list:
    return ml.parked_groups(leads)[ml.layer_key(name)]["rows"]


def _resolve(item: dict, verb: str, at: datetime) -> None:
    """模擬使用者的處置（drop 走批次；go 由研究 session 帶收據結案）——只改池裡那一筆的結案欄位。"""
    item.update(resolved_at=at.isoformat(), resolution=verb, reason="t")


# ---------------------------------------------------------------- 門檻（純函式）


def test_two_source_families_pass_and_one_family_does_not() -> None:
    leads = _two_family_leads()
    result = ml.gate(_rows(leads, "探針卡"), CFG)
    assert result["passed"] and result["rule"] == "families"
    assert result["families"] == {"x:alpha": ["lead_aaaaaaaa0001"], "x:beta": ["lead_aaaaaaaa0002"]}
    assert result["lead_ids"] == ["lead_aaaaaaaa0001", "lead_aaaaaaaa0002"]
    # 同一個帳號（大小寫不分）講兩次＝一家
    leads["lead_aaaaaaaa0002"]["source"] = "x:alpha"
    one = ml.gate(_rows(leads, "探針卡"), CFG)
    assert not one["passed"] and one["rule"] is None and list(one["families"]) == ["x:alpha"]
    assert ml.gate_text(one).startswith("沒過")


def test_x_handle_spellings_are_one_family_and_status_urls_without_a_handle_do_not_invent_one() -> None:
    """R2 F4：「x:@Alpha」「x: alpha」「x:alpha」是同一家（與發現地圖同一個寫法）；x.com/i/status 看不出帳號，不當成帳號 i。"""
    fam = [ml.source_family({"source": s}, CFG) for s in ("x:@Alpha", "x: alpha", "x:alpha")]
    assert fam == ["x:alpha"] * 3
    assert ml.source_family({"source": "web_radar:x", "url": "https://x.com/i/status/123"}, CFG) == "web:x.com"
    assert ml.source_family({"source": "web_radar:x", "url": "https://x.com/@Beta/status/9"}, CFG) == "x:beta"


def test_same_normalized_url_counts_once_and_research_questions_do_not_count() -> None:
    leads = {
        "lead_bbbbbbbb0001": _lead("探針卡", source="web_radar:digitimes", url="https://www.digitimes.com/news/a1/"),
        # 另一個帳號轉貼同一篇（正規化後同網址）：不算第二家
        "lead_bbbbbbbb0002": _lead("探針卡", source="x:relay", url="http://digitimes.com/news/a1",
                                   first_seen="2026-12-03T00:00:00Z"),
        # 我們自己登記的研究題：不算來源
        "lead_bbbbbbbb0003": _lead("探針卡", source="decompose:missing_layer_2026-12-10", first_seen="2026-12-04T00:00:00Z"),
        "lead_bbbbbbbb0004": _lead("探針卡", source="directed:user", first_seen="2026-12-05T00:00:00Z"),
    }
    result = ml.gate(_rows(leads, "探針卡"), CFG)
    assert not result["passed"]
    assert result["same_url"] == ["lead_bbbbbbbb0002"] and result["families"] == {"web:digitimes.com": ["lead_bbbbbbbb0001"]}
    assert result["internal"] == ["lead_bbbbbbbb0003", "lead_bbbbbbbb0004"]


def test_buyer_capex_primary_passes_alone_and_disposal_or_securities_do_not() -> None:
    def mops(subject: str) -> dict:
        return {"lead_cccccccc0001": _lead("載板設備", source="mops:3037.TW", source_class="primary",
                                           title=f"3037.TW 欣興 重訊 2026-10-29：{subject}")}

    result = ml.gate(_rows(mops("本公司取得機器設備之相關資料"), "載板設備"), CFG)
    assert result["passed"] and result["rule"] == "buyer_capex" and result["lead_ids"] == ["lead_cccccccc0001"]
    assert "買方資本承諾的一手" in ml.gate_text(result)
    for subject in ("本公司處分機器設備之相關資料", "代子公司公告取得有價證券", "本公司董事會決議召開股東會"):
        assert not ml.gate(_rows(mops(subject), "載板設備"), CFG)["passed"], subject
    # 「取得」這一道自己也擋：設定的排除字被拿掉，處分照樣不算（兩道是各自的防線，不是同一道）
    loose = {**CFG, "buyer_capex": {**CFG["buyer_capex"], "exclude_words": []}}
    assert not ml.gate(_rows(mops("本公司處分機器設備之相關資料"), "載板設備"), loose)["passed"]
    # 不是一手（沒有 source_class=primary）就不認
    leads = mops("本公司取得機器設備之相關資料")
    leads["lead_cccccccc0001"].pop("source_class")
    assert not ml.gate(_rows(leads, "載板設備"), CFG)["passed"]


def test_threshold_config_fails_closed(tmp_path) -> None:
    bad = tmp_path / "t.json"
    for raw in ({**CFG, "min_source_families": 1}, {k: v for k, v in CFG.items() if k != "buyer_capex"},
                {**CFG, "buyer_capex": {**CFG["buyer_capex"], "asset_words": []}}):
        bad.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
        with pytest.raises(ValueError):
            ml.load_threshold(bad)


# ---------------------------------------------------------------- 鑄號（第二條路）


def test_passed_layer_mints_once_with_the_hint_the_user_needs(tmp_path) -> None:
    pool, ledger, leads = todo.empty_pool(), tmp_path / "d.jsonl", _two_family_leads()
    before = copy.deepcopy(leads)
    out = _loop(pool, leads, ledger)
    assert out["minted"] == [{"n": 1, "name": "探針卡"}] and pool["next_n"] == 2
    item = pool["items"][0]
    assert item["type"] == "manual" and item["ref_id"] == dp.layer_ref(ml.layer_key("探針卡"))
    assert item["ref_id"].startswith("decompose:layer_") and item["source"] == dp.LAYER_SOURCE
    assert item["missing_layer_key"] == "探針卡" and item["title"].startswith("拆層提案「探針卡」：")
    hint = item["hint"]
    for needle in ("不同來源 2 家", "lead_aaaaaaaa0001 2026-11-01 x:Alpha", "lead_aaaaaaaa0002",
                   "最早點名：x:alpha（2026-11-01）", "樣本不足 5", "讀圖 12 層、在盯的等待 345 條、已排研究還沒到終局 0 層",
                   "不含入圖、不含 onboard、不含提高 evidence tier、不含 live", "drop＝記「不拆」"):
        assert needle in hint, needle
    # 冪等：再跑一次不鑄第二個號、不寫帳；程式不動 lead 登記（不在使用者 go 之前登記研究題）
    again = _loop(pool, leads, ledger)
    assert again["minted"] == [] and again["already_open"] == [{"n": 1, "name": "探針卡"}]
    assert pool["next_n"] == 2 and len(pool["items"]) == 1 and not ledger.exists() and leads == before


def test_cap_full_does_not_mint_and_names_the_layer(tmp_path) -> None:
    pool, ledger = todo.empty_pool(), tmp_path / "d.jsonl"
    for slug in ("power-a", "cooling-b"):       # 第一條路的兩題開著：上限共用
        todo.upsert(pool, item_type="manual", ref_id=f"decompose:{slug}", title=slug, source=dp.SOURCE)
    out = _loop(pool, _two_family_leads(), ledger)
    assert out["minted"] == [] and out["capped"] == ["探針卡"] and pool["next_n"] == 3
    assert "過門檻但上限滿 探針卡" in dp.loop_line(out)


def test_single_source_in_graph_and_unknown_snapshot_do_not_mint(tmp_path) -> None:
    pool, ledger = todo.empty_pool(), tmp_path / "d.jsonl"
    leads = _two_family_leads()
    leads["lead_aaaaaaaa0002"]["source"] = "x:alpha"
    assert _loop(pool, leads, ledger)["below"] == ["探針卡"] and pool["items"] == []
    leads = _two_family_leads()
    in_graph = _loop(pool, leads, ledger, snapshot=dp.snapshot_from(["tech:probe_card"], ["探針卡"]))
    assert in_graph["in_graph"] == ["探針卡"] and pool["items"] == []
    rows, _ = ml.load(ledger)
    no_snap = dp.layer_loop(pool, leads=leads, decision_rows=rows, decisions_path=ledger, cfg=CFG, snapshot=None,
                            burden=dp.Burden(None, None), now=NOW)
    assert no_snap["no_snapshot"] == ["探針卡"] and pool["items"] == [] and "圖快照讀不到" in dp.loop_line(no_snap)


def test_drop_records_decline_and_is_not_regenerated_until_a_new_lead(tmp_path) -> None:
    pool, ledger, leads = todo.empty_pool(), tmp_path / "d.jsonl", _two_family_leads()
    _loop(pool, leads, ledger)
    todo.resolve(pool, 1, "drop", reason="不需要", at=NOW.isoformat())         # 批次的 drop
    out = _loop(pool, leads, ledger, now=LATER)
    assert out["declined_by_drop"] == ["探針卡"] and out["minted"] == []
    rows, _ = ml.load(ledger)
    assert [(r["decision"], r["why"]) for r in rows] == [("不拆", "使用者 drop 拆層提案 [1]（2026-12-13）")]
    # 再跑：不重記、不換號重生
    again = _loop(pool, leads, ledger, now=LATER)
    assert again["declined_by_drop"] == [] and again["minted"] == [] and len(ml.load(ledger)[0]) == 1
    assert pool["next_n"] == 2
    # 新線索點名同一層（不拆之後才首見）：重問——鑄新的號
    leads["lead_aaaaaaaa0003"] = _lead("探針卡", source="x:gamma", first_seen="2026-12-20T00:00:00Z")
    fresh = _loop(pool, leads, ledger, now=datetime(2026, 12, 21, tzinfo=timezone.utc))
    assert fresh["minted"] == [{"n": 2, "name": "探針卡"}] and "lead_aaaaaaaa0003" in pool["items"][-1]["hint"]


def test_dropped_before_without_new_lead_blocks_even_if_ledger_was_undone(tmp_path) -> None:
    """第二道防線：帳上被撤回（回到等你說）而沒有新線索，`dropped_before` 照樣不重生。"""
    pool, ledger, leads = todo.empty_pool(), tmp_path / "d.jsonl", _two_family_leads()
    _loop(pool, leads, ledger)
    todo.resolve(pool, 1, "drop", reason="x", at=NOW.isoformat())
    _loop(pool, leads, ledger, now=LATER)
    ml.record("探針卡", "撤回", "測試", path=ledger, now=LATER)
    out = _loop(pool, leads, ledger, now=datetime(2026, 12, 15, tzinfo=timezone.utc))
    assert out["dropped_no_new"] == ["探針卡"] and out["minted"] == [] and pool["next_n"] == 2


def test_go_is_not_reminted_and_reported_until_the_research_session_records_split(tmp_path) -> None:
    pool, ledger, leads = todo.empty_pool(), tmp_path / "d.jsonl", _two_family_leads()
    before = copy.deepcopy(leads)
    _loop(pool, leads, ledger)
    _resolve(pool["items"][0], "go", NOW)
    out = _loop(pool, leads, ledger, now=LATER)
    assert out["go_unclaimed"] == [{"n": 1, "name": "探針卡"}] and out["minted"] == [] and pool["next_n"] == 2
    assert not ledger.exists() and leads == before                         # go 不代做研究、不寫帳
    assert ml.proposal_marks(pool["items"], {}) == {"探針卡": {"go_unclaimed": 1}}
    # 研究 session 照 system-decompose Step 5 登記研究題、記「拆」：接上了
    leads["lead_dddddddd0001"] = {"status": "triaged_go", "first_seen": LATER.isoformat(), "source": "decompose:x",
                                  "refs": {}}
    ml.record("探針卡", "拆", "使用者 go 拆層提案 [1]", path=ledger, now=LATER, leads=["lead_dddddddd0001"])
    done = _loop(pool, leads, ledger, now=LATER)
    assert done["go_unclaimed"] == [] and done["minted"] == [] and done["closed"] == []
    assert ml.proposal_marks(pool["items"], ml.latest_by_key(ml.load(ledger)[0])) == {}


def test_split_before_go_receipt_is_claimed_and_open_decided_is_reported(tmp_path) -> None:
    """研究 session 的實際順序：先記「拆」、再寫 go 收據結案——不得被當成 go 了沒人接；記了拆而沒結案的要現形。"""
    pool, ledger, leads = todo.empty_pool(), tmp_path / "d.jsonl", _two_family_leads()
    _loop(pool, leads, ledger)
    leads["lead_dddddddd0001"] = {"status": "triaged_go", "first_seen": LATER.isoformat(), "source": "decompose:x",
                                  "refs": {}}
    ml.record("探針卡", "拆", "使用者 go 拆層提案 [1]", path=ledger, now=LATER, leads=["lead_dddddddd0001"])
    pending = _loop(pool, leads, ledger, now=LATER)
    assert pending["open_decided"] == [{"n": 1, "name": "探針卡"}] and "開著但帳上已決定" in dp.loop_line(pending)
    _resolve(pool["items"][0], "go", datetime(2026, 12, 14, 6, 0, tzinfo=timezone.utc))
    out = _loop(pool, leads, ledger, now=LATER)
    assert out["go_unclaimed"] == [] and out["open_decided"] == [] and out["minted"] == []


# ---------------------------------------------------------------- 拆完的終局：不養


def _split_layer(tmp_path, research: dict) -> tuple:
    ledger = tmp_path / "d.jsonl"
    ml.record("玻纖布織機", "拆", "使用者 12-10", path=ledger, now=NOW, leads=["lead_eeeeeeee0001"])
    leads = {"lead_eeeeeeee0009": _lead("玻纖布織機", source="x:a"),
             "lead_eeeeeeee0001": {"source": "decompose:m", "first_seen": NOW.isoformat(), **research}}
    return ledger, leads


@pytest.mark.parametrize("research, stuck", [
    ({"status": "triaged_go", "refs": {}}, "還在 triaged_go"),
    ({"status": "researching", "refs": {}}, "還在 researching"),
    ({"status": "parked", "refs": {"trace_next_trigger": "臺慶科 2026 年報"}}, "停放還在等"),
    ({"status": "parked", "refs": {"trace_requires_user": "true", "trace_trigger_kind": "none"}}, "等你給文件"),
    ({"status": "parked", "refs": {"research_action_id": "ra_x", "trace_trigger_kind": "none"}}, "入圖或備包"),
    ({"status": "applied", "refs": {}}, "入圖或備包"),
])
def test_split_layer_is_not_closed_while_any_research_question_is_open(tmp_path, research, stuck) -> None:
    ledger, leads = _split_layer(tmp_path, research)
    ok, ids, why = ml.closable("玻纖布織機", ml.latest_by_key(ml.load(ledger)[0])["玻纖布織機"], leads)
    assert not ok and stuck in why and ids == ["lead_eeeeeeee0001"]
    out = _loop(todo.empty_pool(), leads, ledger)
    # 研究題入圖＝這一層到了圖上（發現地圖的 in_graph）：不收成不養，也不算進「已排研究還沒到終局」（R2 F3）
    landed = research["status"] == "applied"
    assert out["closed"] == [] and out["queued_open"] == (0 if landed else 1) and len(ml.load(ledger)[0]) == 1


def test_split_layer_with_all_research_settled_is_closed_once_and_reasks_on_a_new_lead(tmp_path) -> None:
    ledger, leads = _split_layer(tmp_path, {"status": "parked", "refs": {
        "trace_trigger_kind": "none", "trace_status": "not_pursued", "parked_reason": "只有私有新創，沒有可買的座位"}})
    out = _loop(todo.empty_pool(), leads, ledger)
    assert out["closed"] == ["玻纖布織機"] and out["queued_open"] == 0
    rows, _ = ml.load(ledger)
    assert rows[-1]["decision"] == "不養" and rows[-1]["leads"] == ["lead_eeeeeeee0001"]
    assert "lead_eeeeeeee0001：只有私有新創" in rows[-1]["why"]
    assert ml.standing(rows[-1], _rows(leads, "玻纖布織機")) == ("closed", 0)
    # 冪等：再跑不再追加；收起來的層不算進「已排研究還沒到終局」（系統負擔那一格）
    second = _loop(todo.empty_pool(), leads, ledger)
    assert second["closed"] == [] and second["queued_open"] == 0 and len(ml.load(ledger)[0]) == 2
    # 等待到期（watch_expired）＝終局，同樣能收
    ledger2, leads2 = _split_layer(tmp_path / "b", {"status": "parked", "refs": {
        "trace_next_trigger": "x 年報", "trace_status": "watch_expired", "trace_trigger_kind": "none"}})
    assert _loop(todo.empty_pool(), leads2, ledger2)["closed"] == ["玻纖布織機"]
    # 之後有新線索點名：照「不拆」的規則重問
    leads["lead_eeeeeeee0010"] = _lead("玻纖布織機", source="x:b", first_seen="2026-12-20T00:00:00Z")
    assert ml.standing(ml.load(ledger)[0][-1], _rows(leads, "玻纖布織機"))[0] == "reask"


@pytest.mark.parametrize("refs", [{}, {"trace_status": "partial"}, {"trace_status": "awaiting_named_disclosure"},
                                  {"trace_status": "不在字彙裡"}])
def test_parked_without_a_terminal_trace_status_is_not_closed(tmp_path, refs) -> None:
    """R2 F2：停放而沒有追源結論（沒寫、非終局而沒有等待＝unwatched、要人處置）不是終局，不得記「不養」。"""
    ledger, leads = _split_layer(tmp_path, {"status": "parked", "refs": refs})
    ok, ids, why = ml.closable("玻纖布織機", ml.latest_by_key(ml.load(ledger)[0])["玻纖布織機"], leads)
    assert not ok and "追源狀態不是終局" in why and ids == ["lead_eeeeeeee0001"]
    out = _loop(todo.empty_pool(), leads, ledger)
    assert out["closed"] == [] and out["queued_open"] == 1 and len(ml.load(ledger)[0]) == 1


def test_burden_does_not_count_a_split_layer_that_reached_the_graph(tmp_path) -> None:
    """R2 F3：「已排研究還沒到終局」不算已入圖的層（圖快照有、或點名它的線索入圖）。"""
    ledger, leads = _split_layer(tmp_path, {"status": "triaged_go", "refs": {}})
    assert _loop(todo.empty_pool(), leads, ledger)["queued_open"] == 1
    on_graph = _loop(todo.empty_pool(), leads, ledger, snapshot=dp.snapshot_from([], ["玻纖布織機"]))
    assert on_graph["queued_open"] == 0 and on_graph["closed"] == []
    leads["lead_eeeeeeee0009"]["status"] = "applied"
    assert _loop(todo.empty_pool(), leads, ledger)["queued_open"] == 0


def test_drop_is_dated_at_the_drop_so_a_lead_seen_before_the_next_sync_reasks(tmp_path) -> None:
    """R2 F1：「不拆」記在 drop 的那一刻——drop 之後、下一次 sync 之前才首見的線索不得被無聲吞掉（INV-3）。"""
    pool, ledger, leads = todo.empty_pool(), tmp_path / "d.jsonl", _two_family_leads()
    _loop(pool, leads, ledger)                                              # NOW 鑄 [1]
    dropped = datetime(2026, 12, 13, 7, 30, tzinfo=timezone.utc)
    todo.resolve(pool, 1, "drop", reason="不需要", at=dropped.isoformat())
    leads["lead_aaaaaaaa0003"] = _lead("探針卡", source="x:gamma", first_seen="2026-12-13T08:30:00+00:00")
    out = _loop(pool, leads, ledger, now=LATER)                             # 隔天才 sync
    rows, _ = ml.load(ledger)
    assert [(r["decision"], r["at"]) for r in rows] == [("不拆", dropped.isoformat())]
    assert out["declined_by_drop"] == ["探針卡"] and out["minted"] == [{"n": 2, "name": "探針卡"}]
    assert "lead_aaaaaaaa0003" in pool["items"][-1]["hint"]
    # 寫帳那一支收到的時刻就是 drop 的那一刻（唯讀預覽的替身照它記 at）
    seen = []
    dp.layer_loop(copy.deepcopy(pool), leads=leads, decision_rows=[], decisions_path=ledger, cfg=CFG,
                  snapshot=dp.snapshot_from([], []), burden=dp.Burden(readings=1, watches=1), now=LATER,
                  record=lambda name, decision, why, **kw: seen.append(kw.get("now")) or
                  {"name": name, "decision": decision, "why": why, "at": kw["now"].isoformat()})
    assert seen == [dropped]


# ---------------------------------------------------------------- 真帳那一支：唯讀預覽與讀不懂就不動


def _real_disk(monkeypatch, tmp_path, leads: dict, ledger_text: str | None = None):
    from engine_b import leads as leads_mod

    ledger = tmp_path / "decisions.jsonl"
    if ledger_text is not None:
        ledger.write_text(ledger_text, encoding="utf-8")
    monkeypatch.setattr(ml, "DECISIONS_PATH", ledger)
    monkeypatch.setattr(leads_mod, "load", lambda *a, **k: {"leads": copy.deepcopy(leads)})
    monkeypatch.setattr(dp, "load_snapshot", lambda: dp.snapshot_from([], []))
    from engine_b import disproof

    monkeypatch.setattr(disproof, "current_readings", lambda: {})          # 不讀真的讀圖帳
    return ledger


def test_preview_writes_nothing(tmp_path, monkeypatch) -> None:
    ledger, leads = _split_layer(tmp_path, {"status": "parked", "refs": {"trace_trigger_kind": "none",
                                                                         "trace_status": "not_pursued"}})
    leads.update(_two_family_leads())
    text = ledger.read_text(encoding="utf-8")
    _real_disk(monkeypatch, tmp_path, leads, text)
    pool = todo.empty_pool()
    out = dp.run_layer_loop(pool, now=NOW, dry_run=True, watches=3)
    assert out["minted"] == [{"n": 1, "name": "探針卡"}] and out["closed"] == ["玻纖布織機"]
    assert pool == todo.empty_pool() and (tmp_path / "decisions.jsonl").read_text(encoding="utf-8") == text


def test_unreadable_ledger_row_or_empty_registry_skips_the_whole_step(tmp_path, monkeypatch) -> None:
    _real_disk(monkeypatch, tmp_path, _two_family_leads(), '{"name": "探針卡", "decision": "拆", "why": "x"}\n')
    pool = todo.empty_pool()
    out = dp.run_layer_loop(pool, now=NOW, watches=0)
    assert "缺層帳有 1 行讀不懂" in out["skipped"] and pool["items"] == []
    assert dp.loop_line(out).startswith("缺層閉環這一輪不鑄、不記")
    _real_disk(monkeypatch, tmp_path, {}, "")
    assert "0 則" in dp.run_layer_loop(pool, now=NOW, watches=0)["skipped"]


# ---------------------------------------------------------------- todo sync：最後一步、只在預設池


def _patch_sync(monkeypatch, calls: list):
    monkeypatch.setattr(todo, "retire_legacy_pq1_items", lambda pool: calls.append("retire") or 0)
    monkeypatch.setattr(todo, "_reconcile_disproof", lambda: calls.append("reconcile") or None)
    monkeypatch.setattr(todo, "collect_all_with_health",
                        lambda: calls.append("collect") or SimpleNamespace(rows=[], healthy=set()))

    def fake_sync(pool, rows, **_kw):
        calls.append("sync")
        return {"added": 0, "active": 0, "watch_counters": {"active": 7}}

    monkeypatch.setattr(todo, "sync", fake_sync)
    real_save = todo.save
    monkeypatch.setattr(todo, "save", lambda pool, path: calls.append("save") or real_save(pool, path))

    def fake_loop(pool, **kw):
        calls.append(("loop", kw.get("watches")))
        return {"minted": [], "closed": []}

    monkeypatch.setattr(dp, "run_layer_loop", fake_loop)


def test_todo_sync_runs_the_loop_last_and_only_on_the_default_pool(tmp_path, monkeypatch, capsys) -> None:
    calls: list = []
    _patch_sync(monkeypatch, calls)
    default = tmp_path / "todo_pool.json"
    monkeypatch.setattr(todo, "DEFAULT_POOL_PATH", default)
    assert todo.main(["--pool", str(default), "sync", "--json"]) == 0
    assert calls == ["retire", "reconcile", "collect", "sync", ("loop", 7), "save"]
    assert json.loads(capsys.readouterr().out)["missing_layer_loop"] == {"minted": [], "closed": []}
    # 別的池（測試、暫存回放）：不碰真的缺層帳
    calls.clear()
    other = tmp_path / "other.json"
    assert todo.main(["--pool", str(other), "sync", "--json"]) == 0
    assert calls == ["retire", "reconcile", "collect", "sync", "save"]
    assert "不碰真的缺層帳" in json.loads(capsys.readouterr().out)["missing_layer_loop"]["skipped"]


def test_todo_sync_survives_a_failing_loop(tmp_path, monkeypatch, capsys) -> None:
    calls: list = []
    _patch_sync(monkeypatch, calls)
    default = tmp_path / "todo_pool.json"
    monkeypatch.setattr(todo, "DEFAULT_POOL_PATH", default)

    def boom(pool, **_kw):
        raise RuntimeError("壞了")

    monkeypatch.setattr(dp, "run_layer_loop", boom)
    assert todo.main(["--pool", str(default), "sync"]) == 0
    assert calls[-1] == "save" and "缺層閉環沒跑（RuntimeError: 壞了）" in capsys.readouterr().out


# ---------------------------------------------------------------- 每日頁與短版 ③：沒過門檻的只計數


def test_daily_block_counts_below_threshold_and_marks_minted_and_closed(tmp_path) -> None:
    from webapp.daily import missing_layer_block

    pool, ledger, leads = todo.empty_pool(), tmp_path / "d.jsonl", _two_family_leads()
    leads["lead_ffffffff0001"] = _lead("單一來源層", source="x:solo", first_seen="2026-12-05T00:00:00Z")
    ledger2, closed_leads = _split_layer(tmp_path / "c", {"status": "parked", "refs": {"trace_trigger_kind": "none"}})
    leads.update(closed_leads)
    ml.record("玻纖布織機", "不養", "研究題都到終局", path=ledger, now=NOW, leads=["lead_eeeeeeee0001"])
    _loop(pool, leads, ledger)
    decisions = ml.latest_by_key(ml.load(ledger)[0])
    block = missing_layer_block(leads, layer_names={}, decisions=decisions, gate_cfg=CFG, proposals=pool["items"])
    assert [g["name"] for g in block["groups"]] == ["探針卡"] and block["below_threshold"] == 1
    assert block["groups"][0]["pq2"] == 1 and block["groups"][0]["gate"].startswith("不同來源 2 家")
    assert "單一來源層" not in json.dumps(block, ensure_ascii=False)                  # 沒過門檻的不列名
    assert block["declined"] == [{"name": "玻纖布織機", "count": 1, "at": "2026-12-13", "why": "研究題都到終局",
                                  "decision": "不養"}]
    # 門檻讀不到：全部照列並說一句
    loose = missing_layer_block(leads, layer_names={}, decisions=decisions, gate_cfg=None, gate_problem="ValueError",
                                proposals=pool["items"])
    assert {g["name"] for g in loose["groups"]} == {"探針卡", "單一來源層"} and "門檻設定讀不到" in loose["note"]


def test_brief_lists_only_passed_unminted_and_counts_below() -> None:
    from crons.daily_brief import missing_layer_lines

    assert missing_layer_lines([], below=3) == [
        "- 圖上還沒有的層：沒過門檻 3 層只計數（不同來源不到 2 家、也沒有買方資本承諾的一手；細節在 APP 每日頁）"]
    assert missing_layer_lines([], below=0) == []
    line = missing_layer_lines([{"name": "探針卡", "count": 2, "reask": None}], below=4)[0]
    assert "1 層等你說拆不拆" in line and "同時最多 2 題而還沒鑄號" in line and "沒過門檻 4 層只計數" in line


def test_brief_does_not_ask_again_for_minted_or_goed_proposals() -> None:
    from crons.daily_brief import brief_layer_rows

    split = {"passed": [{"name": "甲", "pq2": 7}, {"name": "乙", "go_unclaimed": 8}, {"name": "丙"}], "below": []}
    assert [r["name"] for r in brief_layer_rows(split)] == ["丙"]


def test_awaiting_split_is_the_same_judgement_the_page_uses(tmp_path) -> None:
    pool, ledger, leads = todo.empty_pool(), tmp_path / "d.jsonl", _two_family_leads()
    leads["lead_ffffffff0001"] = _lead("單一來源層", source="x:solo", first_seen="2026-12-05T00:00:00Z")
    split = ml.awaiting_split(leads, {}, CFG, [])
    assert [r["name"] for r in split["passed"]] == ["探針卡"] and [r["name"] for r in split["below"]] == ["單一來源層"]
    assert "pq2" not in split["passed"][0]
    _loop(pool, leads, ledger)
    assert ml.awaiting_split(leads, {}, CFG, pool["items"])["passed"][0]["pq2"] == 1

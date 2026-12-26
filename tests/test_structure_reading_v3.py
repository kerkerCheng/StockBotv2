"""讀圖契約 v3（Phase 2 Step 2.3，plan 2026-09-25-001 §4、amendment A1／A2）。

守四件事：
1. **舊 id 一個字都不能變**：v1／v2 的 `reading_id` 用新程式重算必須逐字相同——Phase 1 登記的語意 watch
   與 audit `Orphans` 以 reading_id 指回來源（plan 不可越線 2）。下面的 golden 值是**改動前的程式**算的。
2. **單位是新欄位，不是判讀字彙的新值**（A1）：`unit ∈ {layer, socket}`；v1／v2 一律解析成 `layer`。
3. **判讀指得回原文**（A2，L18）：moat／volume 兩半各至少一段引用；插槽的護城河另需一段不是供應商自己的來源（L8）。
4. **反證有出處**：v3 每條 `disproof` 帶 `source`（`self` 或同節點既有的 `sr_*`）。
"""
from __future__ import annotations

from datetime import date, datetime, timezone

import pytest

from alpha.errors import ContractViolation
from alpha.structure_reading.contracts import (
    READING_KINDS, READING_UNITS, RECORD_VERSION, new_reading_id, parse_structure_reading_record,
    select_reading, select_readings, structure_reading_record,
)

_BASE = {
    "node": "tech:cw_dfb_laser", "result_digest": "d" * 64, "kind": "volume",
    "reading": "供給側大家差不多，賭的是產能一時補不上（golden 測試用）",
    "created_at": "2026-09-18T15:24:18.445462+00:00", "author": "session", "expires": "2026-10-18",
    "tickers": ["COHR", "LITE"], "supersedes_id": None, "retracted": False,
}
_V2_DISPROOF = [{"condition": "任一需求側客戶在正式文件宣布改用不經這個節點的替代路徑並量產",
                 "entities": ["co:coherent"], "check_frequency": "每季", "action_48h": "重讀這個節點"}]


def test_v1_and_v2_ids_are_byte_for_byte_unchanged() -> None:
    """golden 值由 2026-09-25 改動前的 `new_reading_id` 算出（Step 2.3 動手前先寫這條並讓它綠）。"""
    v1 = dict(_BASE, record_version="structure-reading/v1")
    v2 = dict(_BASE, record_version="structure-reading/v2", disproof=_V2_DISPROOF)
    assert new_reading_id(v1) == "sr_dd4533fcc300da2f"
    assert new_reading_id(v2) == "sr_c01a938cf2085c67"
    # 沒有 record_version 的舊紀錄照 v1 算
    assert new_reading_id(dict(_BASE)) == "sr_dd4533fcc300da2f"


# ---------------------------------------------------------------------------
# 夾具：一個插槽（prod:supernova）與一個層（tech:cw_dfb_laser）的快照＋同一次查詢的逐字
# ---------------------------------------------------------------------------

SOCKET = "prod:supernova"
LAYER = "tech:cw_dfb_laser"
SIVERS = "co:sivers_semiconductors"
NOW = datetime(2026, 9, 25, 3, 0, tzinfo=timezone.utc)
TODAY = date(2026, 9, 25)
LATER = date(2026, 12, 24)

DEMAND_Q = "TeraPHY optical chiplet relies on the SuperNova multi-wavelength light source"
SUPPLY_Q = "Sivers supplies the laser array for the SuperNova light source in volume"
CUSTOMER_Q = "Ayar Labs selected Sivers as the laser array supplier for SuperNova"


def _structure(node: str) -> dict:
    return {
        "node": node, "result_digest": "e" * 64, "anchor_chain": None,
        "angles": {
            "demand_side": [{"src": "prod:teraphy_chiplet", "relation": "depends_on", "dst": node,
                             "substitutability": 5, "sole_source": None, "qualification_status": None,
                             "evidence": "needs_review", "documents": 1}],
            "supply_side": [{"src": SIVERS, "relation": "supplies_to", "dst": node,
                             "substitutability": None, "sole_source": None, "qualification_status": "designed_in",
                             "evidence": "needs_review", "documents": 1}],
            "next_layer": [], "counter_path": [],
        },
    }


def _quotes(node: str, *, supply_origin: str = "Sivers Semiconductors") -> dict:
    return {
        ("prod:teraphy_chiplet", "depends_on", node): [
            {"quote": DEMAND_Q + "，並寫進產品規格", "doc": "doc_demand", "origin": "Ayar Labs"}],
        (SIVERS, "supplies_to", node): [
            {"quote": SUPPLY_Q, "doc": "doc_supply", "origin": supply_origin},
            {"quote": CUSTOMER_Q, "doc": "doc_customer", "origin": "Ayar Labs"}],
    }


def _cite(angle: str, quote: str, source_id: str, node: str, *, independent: bool = False) -> dict:
    edge = (["prod:teraphy_chiplet", "depends_on", node] if angle == "demand_side"
            else [SIVERS, "supplies_to", node])
    return {"angle": angle, "edge": edge, "quote": quote, "source_id": source_id, "independent": independent}


def _two_halves(node: str) -> list[dict]:
    return [_cite("demand_side", DEMAND_Q, "doc_demand", node), _cite("supply_side", SUPPLY_Q, "doc_supply", node)]


def _disproof(source: str = "self") -> list[dict]:
    return [{"condition": "Ayar Labs 的一手文件具名另一家雷射陣列供應商進入 SuperNova 量產",
             "entities": [SIVERS, "co:ayar_labs"], "check_frequency": "每季", "action_48h": "重讀這個插槽",
             "source": source}]


def _v3(node: str = SOCKET, *, unit: str = "socket", kind: str = "volume", citations=None, disproof=None,
        **kw) -> dict:
    params = dict(node=node, structure=_structure(node), unit=unit, kind=kind,
                  reading="插槽讀圖測試：需求側繞不過，供給側只有一家、證據只有一篇——判讀寫清楚缺哪一格。",
                  expires=LATER, created_at=NOW, author="test",
                  citations=_two_halves(node) if citations is None else citations,
                  disproof=_disproof() if disproof is None else disproof)
    params.update(kw)
    return structure_reading_record(**params)


# ---------------------------------------------------------------------------
# A1：單位
# ---------------------------------------------------------------------------

def test_units_are_a_closed_vocabulary_separate_from_kinds() -> None:
    assert set(READING_UNITS) == {"layer", "socket"}
    assert set(READING_KINDS) == {"moat", "volume", "neither", "undecided"}, "判讀字彙不動（A1）"


def test_v1_and_v2_parse_as_layer_and_v3_must_declare_its_unit() -> None:
    v2 = dict(_BASE, record_version="structure-reading/v2", disproof=_V2_DISPROOF, angles={}, anchor_chain=None,
              unit="socket")
    v2["reading_id"] = new_reading_id(v2)
    assert parse_structure_reading_record(v2).unit == "layer", "v1／v2 一律是層讀圖，檔內多寫的 unit 不算"
    record = _v3()
    assert record["record_version"] == RECORD_VERSION and record["unit"] == "socket"
    missing = dict(record)
    missing.pop("unit")
    with pytest.raises(ContractViolation, match="unit"):
        parse_structure_reading_record(missing)
    with pytest.raises(TypeError):
        structure_reading_record(node=LAYER, structure=_structure(LAYER), kind="undecided",
                                 reading="沒有宣告單位的讀圖——不讓程式替寫的人補預設值。",
                                 expires=LATER, created_at=NOW)


def test_socket_unit_only_on_product_nodes_and_layer_never_on_companies() -> None:
    with pytest.raises(ContractViolation, match="prod"):
        _v3(LAYER, unit="socket")
    with pytest.raises(ContractViolation, match="公司"):
        _v3("co:sivers_semiconductors", unit="layer", kind="undecided", citations=[], disproof=[])


def test_selection_is_per_unit_and_select_reading_has_no_default_unit() -> None:
    layer = parse_structure_reading_record(_v3(SOCKET, unit="layer"))
    socket = parse_structure_reading_record(_v3(SOCKET, unit="socket", created_at=NOW.replace(hour=4)))
    records = [layer, socket]
    assert select_reading(records, unit="layer", today=TODAY).reading_id == layer.reading_id
    assert select_reading(records, unit="socket", today=TODAY).reading_id == socket.reading_id
    assert {u: r.reading_id for u, r in select_readings(records, today=TODAY).items()} == {
        "layer": layer.reading_id, "socket": socket.reading_id}, "較新的插槽讀圖不得蓋掉層讀圖"
    with pytest.raises(TypeError):
        select_reading(records, today=TODAY)


# ---------------------------------------------------------------------------
# A2：契約層的拒收規則（不查圖）
# ---------------------------------------------------------------------------

def test_volume_or_moat_missing_one_half_is_rejected() -> None:
    with pytest.raises(ContractViolation, match="supply_side"):
        _v3(citations=[_cite("demand_side", DEMAND_Q, "doc_demand", SOCKET)])
    with pytest.raises(ContractViolation, match="demand_side"):
        _v3(kind="moat", citations=[_cite("supply_side", CUSTOMER_Q, "doc_customer", SOCKET, independent=True)])
    # undecided／neither 不強制引用（判不出來才誠實）
    assert _v3(kind="undecided", citations=[], disproof=[])["kind"] == "undecided"


def test_socket_moat_needs_an_independent_supply_side_citation() -> None:
    with pytest.raises(ContractViolation, match="independent"):
        _v3(kind="moat")   # 兩半都有，但供給側只有供應商自己的原文
    ok = _v3(kind="moat", citations=[_cite("demand_side", DEMAND_Q, "doc_demand", SOCKET),
                                     _cite("supply_side", CUSTOMER_Q, "doc_customer", SOCKET, independent=True)])
    assert ok["kind"] == "moat"
    # 層的護城河不需要 independent（L8 的這條只綁插槽，plan R-1）
    assert _v3(LAYER, unit="layer", kind="moat")["kind"] == "moat"


def test_v3_disproof_must_state_its_source() -> None:
    bad = _disproof()
    bad[0].pop("source")
    with pytest.raises(ContractViolation, match="source"):
        _v3(disproof=bad)
    with pytest.raises(ContractViolation, match="source"):
        _v3(disproof=_disproof(source="somewhere"))


def test_short_quotes_cannot_identify_a_passage() -> None:
    with pytest.raises(ContractViolation, match="至少"):
        _v3(citations=[_cite("demand_side", "sole source", "doc_demand", SOCKET),
                       _cite("supply_side", SUPPLY_Q, "doc_supply", SOCKET)])


# ---------------------------------------------------------------------------
# A2：寫入端核對（對同一份快照的逐字）
# ---------------------------------------------------------------------------

def test_a_legal_v3_reading_appends_and_registers_its_watches(tmp_path, set_watch_time) -> None:
    from alpha.providers.structure_readings import append_reading_record, read_reading_records, register_reading_watches

    record = _v3()
    append_reading_record(record, directory=tmp_path, quotes=_quotes(SOCKET))
    records, errors = read_reading_records(SOCKET, directory=tmp_path)
    assert not errors and records[0].unit == "socket" and len(records[0].citations) == 2
    set_watch_time(NOW)
    summary = register_reading_watches(record, directory=tmp_path)   # R2-b N3：不讀真實 ledger
    assert len(summary["registered"]) == 1, "v3 的反證照樣登記成語意 watch（G7）"


def test_citation_edge_must_be_in_this_snapshot(tmp_path) -> None:
    from alpha.providers.structure_readings import append_reading_record

    stray = _cite("supply_side", SUPPLY_Q, "doc_supply", SOCKET)
    stray["edge"] = ["co:coherent", "supplies_to", SOCKET]
    record = _v3(citations=[_cite("demand_side", DEMAND_Q, "doc_demand", SOCKET), stray])
    with pytest.raises(ContractViolation, match="不在這次快照"):
        append_reading_record(record, directory=tmp_path, quotes=_quotes(SOCKET))


def test_citation_quote_must_be_verbatim_from_that_source(tmp_path) -> None:
    from alpha.providers.structure_readings import append_reading_record

    invented = _v3(citations=[_cite("demand_side", DEMAND_Q, "doc_demand", SOCKET),
                              _cite("supply_side", "Sivers is the only supplier that can ever make this part", "doc_supply", SOCKET)])
    with pytest.raises(ContractViolation, match="任何一段逐字"):
        append_reading_record(invented, directory=tmp_path, quotes=_quotes(SOCKET))
    wrong_doc = _v3(citations=[_cite("demand_side", DEMAND_Q, "doc_demand", SOCKET),
                               _cite("supply_side", SUPPLY_Q, "doc_customer", SOCKET)])
    with pytest.raises(ContractViolation, match="任何一段逐字"):
        append_reading_record(wrong_doc, directory=tmp_path, quotes=_quotes(SOCKET))


def test_citations_without_the_same_snapshot_quotes_fail_closed(tmp_path) -> None:
    from alpha.providers.structure_readings import append_reading_record

    with pytest.raises(ContractViolation, match="quotes"):
        append_reading_record(_v3(), directory=tmp_path)


def test_independent_citation_from_the_supplier_itself_is_rejected(tmp_path) -> None:
    from alpha.providers.structure_readings import append_reading_record

    self_claim = _v3(kind="moat", citations=[_cite("demand_side", DEMAND_Q, "doc_demand", SOCKET),
                                             _cite("supply_side", SUPPLY_Q, "doc_supply", SOCKET, independent=True)])
    with pytest.raises(ContractViolation, match="自己"):
        append_reading_record(self_claim, directory=tmp_path, quotes=_quotes(SOCKET))


def test_independent_citation_whose_origin_does_not_resolve_is_rejected(tmp_path) -> None:
    """SuperNova 現況：唯一的原文是一篇 substack（origin 解析不到）——依 A2 它**不能**讀成護城河。"""
    from alpha.providers.structure_readings import append_reading_record

    record = _v3(kind="moat", citations=[_cite("demand_side", DEMAND_Q, "doc_demand", SOCKET),
                                         _cite("supply_side", SUPPLY_Q, "doc_supply", SOCKET, independent=True)])
    with pytest.raises(ContractViolation, match="解析不到"):
        append_reading_record(record, directory=tmp_path, quotes=_quotes(SOCKET, supply_origin="Silicon Matter"))


def test_independent_on_a_socket_excludes_every_supplier_of_that_socket(tmp_path) -> None:
    """plan 待決 #12（Step 2.5 定案）：`prod:els_8ch_module` 實測——同插槽另一家供應商 Enablence 發的聯合新聞稿，
    舊規則（只排除那條邊的主詞）放行了一份 Sivers 的插槽護城河。插槽排除該插槽所有供應商；層不變。"""
    from alpha.providers.structure_readings import append_reading_record

    partner_q = "O-Net will serve as the OEM partner, integrating Sivers laser arrays and the Enablence coupler"
    structure = _structure(SOCKET)
    structure["angles"]["supply_side"].append(
        {"src": "co:enablence_technologies", "relation": "supplies_to", "dst": SOCKET, "substitutability": None,
         "sole_source": None, "qualification_status": "designed_in", "evidence": "self_reported", "documents": 1})
    quotes = _quotes(SOCKET)
    quotes[(SIVERS, "supplies_to", SOCKET)].append(
        {"quote": partner_q, "doc": "doc_partner", "origin": "Enablence Technologies"})
    cites = [_cite("demand_side", DEMAND_Q, "doc_demand", SOCKET),
             _cite("supply_side", partner_q, "doc_partner", SOCKET, independent=True)]

    socket = _v3(kind="moat", structure=structure, citations=cites)
    with pytest.raises(ContractViolation, match="另一家供應商"):
        append_reading_record(socket, directory=tmp_path, quotes=quotes)
    layer = _v3(unit="layer", kind="moat", structure=structure, citations=cites)
    append_reading_record(layer, directory=tmp_path, quotes=quotes)   # 層：另一家供應商是競爭者，不是聯合公告方


def test_a_maker_that_also_supplies_the_socket_is_the_customer_not_a_supplier(tmp_path) -> None:
    """plan 待決 #22（[654] 入圖後成立）：O-Net 對 ELS 同時 supplies_to（賣模組）與 develops（整合者）——
    它是雷射那一格的客戶。製造者由同一次查詢的逐字鍵（develops 邊）得知；沒有那條逐字就照舊排除（更嚴，不放寬）。"""
    from alpha.providers.structure_readings import append_reading_record

    structure = _structure(SOCKET)
    structure["angles"]["supply_side"].append(
        {"src": "co:ayar_labs", "relation": "supplies_to", "dst": SOCKET, "substitutability": None,
         "sole_source": None, "qualification_status": None, "evidence": "self_reported", "documents": 1})
    cites = [_cite("demand_side", DEMAND_Q, "doc_demand", SOCKET),
             _cite("supply_side", CUSTOMER_Q, "doc_customer", SOCKET, independent=True)]
    socket = _v3(kind="moat", structure=structure, citations=cites)

    without_maker = _quotes(SOCKET)
    with pytest.raises(ContractViolation, match="另一家供應商"):
        append_reading_record(socket, directory=tmp_path, quotes=without_maker)
    with_maker = dict(without_maker)
    with_maker[("co:ayar_labs", "develops", SOCKET)] = [
        {"quote": "Ayar Labs develops the SuperNova light source", "doc": "doc_customer", "origin": "Ayar Labs"}]
    append_reading_record(socket, directory=tmp_path, quotes=with_maker)


def test_socket_view_counts_the_makers_own_quotes_as_customer_side() -> None:
    from identity.registry import get_registry
    from query.structure import build_socket_view

    edges = _canonical([_row(SIVERS, "supplies_to", SOCKET), _row("co:ayar_labs", "supplies_to", SOCKET),
                        _row("co:ayar_labs", "develops", SOCKET)])
    quotes = {(SIVERS, "supplies_to", SOCKET): [
        {"quote": CUSTOMER_Q, "doc": "ayar_pr", "tier": 1, "origin": "Ayar Labs"}]}
    view = build_socket_view(SOCKET, edges, quotes, registry=get_registry())
    assert [q["company"] for q in view.customer_quotes] == ["co:ayar_labs"]
    assert view.makers[0]["also_supplies"] is True and view.makers[0]["label"] == "製造者（不是零件供應商）"


def test_disproof_source_must_be_an_existing_reading_of_this_node(tmp_path) -> None:
    from alpha.providers.structure_readings import append_reading_record

    first = _v3()
    append_reading_record(first, directory=tmp_path, quotes=_quotes(SOCKET))
    with pytest.raises(ContractViolation, match="沒有這一份"):
        append_reading_record(_v3(disproof=_disproof(source="sr_0000000000000000"), created_at=NOW.replace(hour=5)),
                              directory=tmp_path, quotes=_quotes(SOCKET))
    carried = _v3(disproof=_disproof(source=first["reading_id"]), supersedes_id=first["reading_id"],
                  created_at=NOW.replace(hour=6))
    append_reading_record(carried, directory=tmp_path, quotes=_quotes(SOCKET))


# ---------------------------------------------------------------------------
# 消費端：單位不得讓讀圖安靜消失
# ---------------------------------------------------------------------------

def test_reading_cannot_register_a_disproof_on_its_expiry_date(tmp_path, set_watch_time) -> None:
    from alpha.providers.structure_readings import register_reading_watches
    from engine_b import event_watch as ew

    set_watch_time(datetime.combine(LATER, NOW.timetz()))
    with pytest.raises(ew.EventWatchError, match="expires 必須晚於建立日"):
        register_reading_watches(_v3(), directory=tmp_path)
    assert not ew.load_watches()["watches"]


def test_a_new_socket_reading_does_not_close_the_layer_readings_watches(tmp_path, monkeypatch, set_watch_time) -> None:
    from alpha.providers import structure_readings as sr
    from engine_b import event_watch as ew

    monkeypatch.setattr(sr, "STRUCTURE_READING_DIR", tmp_path)
    set_watch_time(NOW)
    layer = _v3(SOCKET, unit="layer")
    sr.append_reading_record(layer, quotes=_quotes(SOCKET))
    assert len(sr.register_reading_watches(layer)["registered"]) == 1
    socket = _v3(SOCKET, unit="socket", created_at=NOW.replace(hour=4))
    set_watch_time(NOW.replace(hour=4))
    sr.append_reading_record(socket, quotes=_quotes(SOCKET))
    summary = sr.register_reading_watches(socket)
    assert summary["consumed"] == [], "新的插槽讀圖不得收掉層讀圖還在盯的條件"
    still = [w for w in ew.load_watches()["watches"]
             if str(w.get("source_ref", "")).startswith(f"reading:{layer['reading_id']}")]
    assert still and all(w["status"] == "active" for w in still)


def test_v3_disproof_is_counted_as_structured_not_as_v1_prose() -> None:
    """2026-09-25 前反證計數用 `endswith("/v2")` 判斷結構化——v3 會被誤算成 v1 散文、它的條件變成「未盯」。"""
    from engine_b import disproof

    reading = parse_structure_reading_record(_v3())
    counts = disproof.disproof_counts([], lifecycle={}, readings={(SOCKET, "socket"): reading}, briefs=())
    assert counts["v1_prose_readings"] == 0
    assert counts["unwatched"] == 1, "這份讀圖的一條反證還沒登記 watch——要算成未盯，不是散文"


# ---------------------------------------------------------------------------
# Step 2.4：分單位的 staleness ＋ 插槽視角
# ---------------------------------------------------------------------------

def _after_with_supply_evidence(node: str, evidence: str) -> dict:
    after = _structure(node)
    after["angles"]["supply_side"][0]["evidence"] = evidence
    after["result_digest"] = "f" * 64
    return after


def test_supply_evidence_change_is_high_for_a_socket_and_low_for_a_layer() -> None:
    """客戶第一次具名（evidence 由待判定升成外部印證）：插槽賭注的確認事件＝高等級；層讀圖不變＝低級。"""
    from alpha.structure_reading.staleness import reading_status
    from query.bottleneck import EVIDENCE_RANK

    after = _after_with_supply_evidence(SOCKET, "externally_corroborated")
    socket = parse_structure_reading_record(_v3(SOCKET, unit="socket"))
    layer = parse_structure_reading_record(_v3(SOCKET, unit="layer"))
    s = reading_status(socket, after, today=TODAY, evidence_rank=EVIDENCE_RANK)
    l_ = reading_status(layer, after, today=TODAY, evidence_rank=EVIDENCE_RANK)
    assert s["status"] == "stale" and s["highest_grade"] == "high"
    assert [c["kind"] for c in s["changes"]] == ["supply_evidence"]
    assert l_["status"] == "stale_low" and [c["kind"] for c in l_["changes"]] == ["evidence"], "層的分級一字不動"


# ---------------------------------------------------------------------------
# Phase 6 Step 6.1：插槽的供貨邊證據「同級互換」算低等級（rank 由呼叫端注入，唯一 owner 是 EVIDENCE_RANK）
# ---------------------------------------------------------------------------

def test_a_same_rank_swap_on_a_socket_supply_edge_is_low() -> None:
    """待判定 ↔ 媒體轉述 rank 都是 1：證據強度沒變，只是換了標籤——不得把插槽讀圖推進重讀佇列。

    事發（Phase 4 Step 4.3）：拆出媒體轉述讓 `prod:supernova` 的插槽讀圖被標 stale high。變異檢查：
    把 `_evidence_change` 的 rank 比較拿掉（一律 supply_evidence）→ 這條紅。"""
    from alpha.structure_reading.staleness import needs_reread, reading_status
    from query.bottleneck import EVIDENCE_RANK

    assert EVIDENCE_RANK["needs_review"] == EVIDENCE_RANK["media_relay"], "夾具的前提：兩者同級"
    after = _after_with_supply_evidence(SOCKET, "media_relay")
    socket = parse_structure_reading_record(_v3(SOCKET, unit="socket"))
    status = reading_status(socket, after, today=TODAY, evidence_rank=EVIDENCE_RANK)
    assert status["status"] == "stale_low" and status["highest_grade"] == "low"
    assert [c["kind"] for c in status["changes"]] == ["evidence"]
    assert "同級互換" in status["changes"][0]["detail"], "同級互換要說出來，不是安靜地降級"
    assert not needs_reread(status)
    layer = parse_structure_reading_record(_v3(SOCKET, unit="layer"))
    assert reading_status(layer, after, today=TODAY, evidence_rank=EVIDENCE_RANK)["status"] == "stale_low"


def test_a_label_missing_from_the_rank_table_counts_as_a_cross_rank_change() -> None:
    """rank 表查不到的標籤分不出是不是同級——照跨級算（多叫一次重讀）並說出來，不靜默當成同級（INV-3）。"""
    from alpha.structure_reading.staleness import reading_status
    from query.bottleneck import EVIDENCE_RANK

    after = _after_with_supply_evidence(SOCKET, "some_future_label")
    socket = parse_structure_reading_record(_v3(SOCKET, unit="socket"))
    status = reading_status(socket, after, today=TODAY, evidence_rank=EVIDENCE_RANK)
    assert status["status"] == "stale" and [c["kind"] for c in status["changes"]] == ["supply_evidence"]
    assert "不在 rank 表" in status["changes"][0]["detail"]


def test_reading_status_has_no_default_rank_table() -> None:
    """rank 沒有預設：漏傳就丟例外——不在 alpha 抄一份 rank，也不悄悄退回舊的「一律高等級」（L16）。"""
    from alpha.structure_reading.staleness import reading_status

    socket = parse_structure_reading_record(_v3(SOCKET, unit="socket"))
    with pytest.raises(TypeError):
        reading_status(socket, _after_with_supply_evidence(SOCKET, "media_relay"), today=TODAY)  # type: ignore[call-arg]


def _canonical(rows):
    from query.bottleneck import collapse_assertions

    return list(collapse_assertions(rows).values())


def _row(src, relation, dst, origin="Someone"):
    return {"src": src, "relation": relation, "dst": dst, "attributes": {}, "confidence": 0.8,
            "origin": origin, "source_type": "press_release", "source_doc_id": f"doc_{src}", "published_at": None}


def test_socket_view_says_out_loud_when_the_graph_cannot_tell_maker_from_supplier() -> None:
    from identity.registry import get_registry
    from query.structure import SOCKET_NO_CUSTOMER_QUOTE, SOCKET_NO_MAKER, build_socket_view

    edges = _canonical([_row(SIVERS, "supplies_to", SOCKET), _row("prod:teraphy_chiplet", "depends_on", SOCKET)])
    quotes = {(SIVERS, "supplies_to", SOCKET): [
        {"quote": SUPPLY_Q, "doc": "substack_post", "tier": 3, "origin": "silicon_matter_substack"}]}
    view = build_socket_view(SOCKET, edges, quotes, registry=get_registry())
    assert view.makers == [] and view.maker_absence == SOCKET_NO_MAKER
    assert view.customer_quotes == [] and view.customer_absence == SOCKET_NO_CUSTOMER_QUOTE
    # `resolved_as`（2026-10-01 Phase 4 Step 4.3）：silicon_matter_substack 登記為媒體（`config/publishers.json`），
    # 來源清單說「媒體轉述」而不是「解析不到」——三種缺席分開說（L12）。
    assert view.sources == [{"doc": "substack_post", "tier": 3, "origin": "silicon_matter_substack", "company": None,
                             "resolved_as": "媒體轉述"}], \
        "沒有客戶端原文時要列出現有來源的等級（例：SuperNova 只有一篇 tier 3 substack）"


def test_socket_view_names_the_maker_and_finds_customer_side_quotes() -> None:
    from identity.registry import get_registry
    from query.structure import build_socket_view

    edges = _canonical([_row(SIVERS, "supplies_to", SOCKET), _row("co:ayar_labs", "develops", SOCKET)])
    quotes = {(SIVERS, "supplies_to", SOCKET): [
        {"quote": SUPPLY_Q, "doc": "sivers_pr", "tier": 2, "origin": "Sivers Semiconductors"},
        {"quote": CUSTOMER_Q, "doc": "ayar_pr", "tier": 2, "origin": "Ayar Labs"}]}
    view = build_socket_view(SOCKET, edges, quotes, registry=get_registry())
    assert view.maker_absence is None
    assert view.makers == [{"company": "co:ayar_labs", "relation": "develops", "also_supplies": False,
                            "label": "製造者"}]
    assert [q["doc"] for q in view.customer_quotes] == ["ayar_pr"], "供應商自己的原文不算客戶端原文（L8）"
    both = build_socket_view(SOCKET, _canonical([_row("co:ayar_labs", "supplies_to", SOCKET),
                                                 _row("co:ayar_labs", "develops", SOCKET)]), {},
                             registry=get_registry())
    assert both.makers[0]["label"] == "製造者（不是零件供應商）"


def test_socket_segments_never_enter_the_digest() -> None:
    """多讀一份客戶端文件不得讓插槽讀圖 stale——逐字篇數是研究量的函數（AGENTS 已知會失焦的指標）。"""
    from identity.registry import get_registry
    from query.structure import build_socket_view, build_structure

    edges = _canonical([_row(SIVERS, "supplies_to", SOCKET), _row("prod:teraphy_chiplet", "depends_on", SOCKET)])
    before = build_structure(SOCKET, edges).result_digest()
    more = {(SIVERS, "supplies_to", SOCKET): [
        {"quote": CUSTOMER_Q, "doc": "ayar_pr", "tier": 2, "origin": "Ayar Labs"}]}
    assert build_socket_view(SOCKET, edges, more, registry=get_registry()).customer_quotes
    assert build_structure(SOCKET, edges).result_digest() == before


def test_socket_view_is_refused_on_non_product_nodes(capsys) -> None:
    from query.structure import main

    assert main(["tech:cw_dfb_laser", "--unit", "socket"]) == 2
    assert "prod:" in capsys.readouterr().err


# ---------------------------------------------------------------------------
# R2-b 處置（2026-09-25）
# ---------------------------------------------------------------------------

def test_deploys_is_a_deployer_not_a_maker() -> None:
    """R2-b B1：`deploys` 是部署方（營運者／客戶），不是製造者；只有它時仍要印「分不出製造者」。

    真實樣本：`prod:vera_verarubin` 的六家雲端 `deploys` 它，唯一的供給側是 `co:nvidia supplies_to`。
    """
    from identity.registry import get_registry
    from query.structure import SOCKET_NO_MAKER, build_socket_view

    node = "prod:vera_verarubin"
    edges = _canonical([_row("co:nvidia", "supplies_to", node), _row("co:coreweave", "deploys", node),
                        _row("co:oracle", "deploys", node)])
    view = build_socket_view(node, edges, {}, registry=get_registry())
    assert view.makers == [] and view.maker_absence == SOCKET_NO_MAKER
    assert view.deployers == ["co:coreweave", "co:oracle"]


def test_independent_must_be_a_real_boolean() -> None:
    """R2-b N7：字串 "false" 用 bool() 會變成真——只收 true／false。"""
    cites = _two_halves(SOCKET)
    cites[1]["independent"] = "false"
    with pytest.raises(ContractViolation, match="independent"):
        _v3(citations=cites)


def test_unknown_record_version_is_rejected_not_read_as_a_layer() -> None:
    """R2-b N7：拼錯的版本（例 `.../V3`）先前會靜默當成 v1 層讀圖、引用被丟掉。"""
    record = _v3()
    record["record_version"] = "structure-reading/V3"
    with pytest.raises(ContractViolation, match="record_version"):
        parse_structure_reading_record(record)


def test_a_fully_retracted_unit_still_gets_a_row_when_the_other_unit_is_current(tmp_path, monkeypatch) -> None:
    """R2-b N5：同一節點層仍現行、插槽全部撤回——插槽那一格也要出現一列，不得安靜消失（INV-3）。"""
    import query.structure as qs
    from alpha.providers import structure_readings as sr
    from webapp.materialize import materialize_structure_readings
    from webapp.store import StateArtifactStore

    monkeypatch.setattr(sr, "STRUCTURE_READING_DIR", tmp_path / "ledger")
    monkeypatch.setattr(qs, "_load_edges", lambda: _canonical([_row(SIVERS, "supplies_to", SOCKET)]))
    layer = _v3(SOCKET, unit="layer")
    socket = _v3(SOCKET, unit="socket", created_at=NOW.replace(hour=4))
    sr.append_reading_record(layer, quotes=_quotes(SOCKET))
    sr.append_reading_record(socket, quotes=_quotes(SOCKET))
    retract = structure_reading_record(node=SOCKET, structure=_structure(SOCKET), unit="socket", kind="volume",
                                       reading=socket["reading"], expires=LATER, created_at=NOW.replace(hour=5),
                                       author="test", supersedes_id=socket["reading_id"], retracted=True)
    sr.append_reading_record(retract)
    _path, payload = materialize_structure_readings(store=StateArtifactStore(tmp_path / "state"), as_of=TODAY)
    by_unit = {row["unit"]: row for row in payload["rows"]}
    assert set(by_unit) == {"layer", "socket"}
    assert by_unit["socket"]["reading_id"] is None and "撤回" in by_unit["socket"]["reason"]


# ---------------------------------------------------------------------------
# Step 2.7：讀圖頁與個股頁讀圖面板的輸入
# ---------------------------------------------------------------------------

def test_reading_rows_carry_citations_and_each_disproof_points_at_its_watch(tmp_path, monkeypatch) -> None:
    """讀圖頁要印得出「判讀憑哪一段原文」與「每條反證登記成哪一筆 watch」（L18）；沒登記到就是 None，照實印。"""
    import query.structure as qs
    from alpha.providers import structure_readings as sr

    monkeypatch.setattr(sr, "STRUCTURE_READING_DIR", tmp_path / "ledger")
    record = _v3(SOCKET, citations=_two_halves(SOCKET), disproof=_disproof())
    sr.append_reading_record(record, quotes=_quotes(SOCKET))
    edges = _canonical([_row(SIVERS, "supplies_to", SOCKET), _row("prod:teraphy_chiplet", "depends_on", SOCKET)])
    watch = {"watch_id": "ew_9", "status": "active", "source_ref": f"reading:{record['reading_id']}#1"}
    rows, errors = sr.reading_status_rows(edges, today=TODAY, watches=[watch])
    assert not errors and len(rows) == 1
    row = rows[0]
    assert [c["source_id"] for c in row["citations"]] == ["doc_demand", "doc_supply"]
    assert row["disproof"][0]["watch_id"] == "ew_9" and row["disproof"][0]["source"] == "self"
    unregistered, _ = sr.reading_status_rows(edges, today=TODAY, watches=[])
    assert unregistered[0]["disproof"][0]["watch_id"] is None


def test_a_reading_whose_own_node_was_merged_is_compared_against_the_canonical_node(tmp_path, monkeypatch) -> None:
    """批次二 E4（#75，FAU [730] 的形狀）：讀圖所在的節點被併掉、圖上已經沒有舊 id——查 canonical 那一個，
    換名後成員沒有增減；不換名時整個節點「消失」、每條邊都像換了一家。"""
    from alpha.providers import structure_readings as sr

    old = "prod:supernova_old"
    monkeypatch.setattr(sr, "STRUCTURE_READING_DIR", tmp_path / "ledger")
    sr.append_reading_record(_v3(old), quotes=_quotes(old))
    edges = _canonical([_row(SIVERS, "supplies_to", SOCKET), _row("prod:teraphy_chiplet", "depends_on", SOCKET)])
    membership = {"supply_added", "supply_removed", "demand_edges"}
    monkeypatch.setattr(sr, "entity_alias_map", lambda: {})
    plain, _ = sr.reading_status_rows(edges, today=TODAY)
    assert membership & {c["kind"] for c in plain[0]["changes"]}
    monkeypatch.setattr(sr, "entity_alias_map", lambda: {old: SOCKET})
    merged, _ = sr.reading_status_rows(edges, today=TODAY)
    assert not membership & {c["kind"] for c in merged[0]["changes"]}
    assert merged[0]["renamed"] == [f"{old}→{SOCKET}"]


def test_readings_input_is_sliced_by_the_company_seats_from_the_graph_not_by_ticker() -> None:
    """INV-1：由 `co:*` 在圖上 supplies_to／develops 的節點推，不靠讀圖紀錄裡的 ticker。"""
    from webapp.materialize import readings_input_for

    context = {"seats": {SIVERS: [SOCKET, LAYER]},
               "by_node": {SOCKET: [{"node": SOCKET, "unit": "socket"}], "mat:other": [{"node": "mat:other"}]}}
    sliced = readings_input_for(context, SIVERS)
    assert sliced["seats"] == [SOCKET, LAYER] and [r["node"] for r in sliced["readings"]] == [SOCKET]
    assert sliced["empty"]["kind"] == "not_yet_recorded"
    nobody = readings_input_for(context, "co:nobody")
    assert nobody["seats"] == [] and nobody["readings"] == []
    # 圖上沒有坐的層＝要先補圖，不是「讀圖還沒寫」（3.7 R1；L12）
    assert nobody["empty"]["kind"] == "upstream_unavailable" and "圖上沒有它供貨或開發的層" in nobody["empty"]["reason"]
    assert readings_input_for(context, None)["absence"]["kind"] == "upstream_unavailable"
    down = {"absence": {"kind": "upstream_unavailable", "reason": "讀不到圖"}}
    assert readings_input_for(down, SIVERS) == down


def test_readings_context_says_unavailable_instead_of_empty_when_the_graph_is_down(monkeypatch) -> None:
    import query.structure as qs
    from webapp.materialize import readings_context

    def boom():
        raise RuntimeError("neo4j down")

    monkeypatch.setattr(qs, "_load_edges", boom)
    context = readings_context(today=TODAY)
    assert context["absence"]["kind"] == "upstream_unavailable" and "seats" not in context


def test_readings_context_seats_are_supplies_and_develops_to_non_company_nodes(tmp_path, monkeypatch) -> None:
    import query.structure as qs
    from alpha.providers import structure_readings as sr
    from webapp.materialize import readings_context

    monkeypatch.setattr(sr, "STRUCTURE_READING_DIR", tmp_path / "ledger")
    sr.append_reading_record(_v3(SOCKET), quotes=_quotes(SOCKET))
    edges = _canonical([_row(SIVERS, "supplies_to", SOCKET), _row("co:ayar_labs", "develops", SOCKET),
                        _row(SIVERS, "supplies_to", "co:ayar_labs"), _row("prod:teraphy_chiplet", "depends_on", SOCKET)])
    monkeypatch.setattr(qs, "_load_edges", lambda: edges)
    context = readings_context(today=TODAY)
    assert context["seats"] == {SIVERS: [SOCKET], "co:ayar_labs": [SOCKET]}   # 公司對公司的邊不算「坐在」
    row = context["by_node"][SOCKET][0]
    assert row["unit_label"] == "插槽" and row["kind_label"].startswith("量的賭注") and row["status_label"]


# ---------------------------------------------------------------------------
# 盲點修法第 12 條（2026-11-03）：neither（換得掉）也要付證據
# ---------------------------------------------------------------------------

def _basis_cite(basis: str) -> dict:
    return dict(_cite("supply_side", CUSTOMER_Q, "doc_customer", LAYER), basis=basis)


def test_citation_basis_is_a_closed_vocabulary_and_absent_basis_keeps_old_ids() -> None:
    """basis 是封閉字彙（供應商自述不在裡面）；沒宣告時 as_dict 不寫這個鍵——舊紀錄重算 id 一個字都不變。"""
    from alpha.structure_reading.contracts import REPLACEABLE_BASES

    plain = _v3(LAYER, unit="layer", kind="neither", disproof=[])
    assert all("basis" not in c for c in plain["citations"])
    with pytest.raises(ContractViolation, match="basis 未登記"):
        _v3(LAYER, unit="layer", kind="neither", disproof=[], citations=[_basis_cite("supplier_says")])
    cited = _v3(LAYER, unit="layer", kind="neither", disproof=[], citations=[_basis_cite("buyer_fact")])
    assert cited["citations"][0]["basis"] == "buyer_fact" and cited["reading_id"] != plain["reading_id"]
    assert set(REPLACEABLE_BASES) == {"buyer_fact", "buyer_policy", "third_party", "media"}
    # 舊的 neither（沒有 basis）照讀：規則只在寫入端，解析不回溯
    assert parse_structure_reading_record(plain).kind == "neither"


def test_a_new_neither_reading_without_a_replaceable_basis_is_rejected_at_write(tmp_path) -> None:
    """寫入端擋（審查 research_quality-5：「換不掉」要付證據、「換得掉」免費）：新的 neither 至少一段引用標 basis；
    undecided 照舊不必；撤回不檢查。變異：拿掉寫入端那一條 → 紅。"""
    from alpha.providers.structure_readings import append_reading_record

    with pytest.raises(ContractViolation, match="換得掉"):
        append_reading_record(_v3(LAYER, unit="layer", kind="neither", disproof=[]), directory=tmp_path,
                              quotes=_quotes(LAYER))
    ok = _v3(LAYER, unit="layer", kind="neither", disproof=[], citations=[_basis_cite("buyer_fact")])
    append_reading_record(ok, directory=tmp_path, quotes=_quotes(LAYER))
    undecided = _v3(LAYER, unit="layer", kind="undecided", disproof=[], supersedes_id=ok["reading_id"])
    append_reading_record(undecided, directory=tmp_path, quotes=_quotes(LAYER))

"""Phase 9A Step 9A.2：拆除 100 億市值／12 家分析師邊緣硬門檻＋大買家／大型 Beta 權值隔離測試。"""
from __future__ import annotations

from datetime import date, datetime, timezone

from alpha.candidates import WIPEOUT_LINES
from alpha.closure import population_for
from alpha.edge import edge_state, is_mega_anchor
from alpha.narrative import RECORD_VERSION_V2, brief_record, parse_brief_record
from alpha.providers.candidates import _derive_row, no_narrative_reason
from alpha.providers.edge import load_edge_thresholds


def _open_brief(ticker: str = "COHR", cid: str = "co:coherent") -> object:
    ev = ["graph://source/doc1"]
    return parse_brief_record(brief_record(
        company_id=cid,
        ticker=ticker,
        record_version=RECORD_VERSION_V2,
        slots={
            "demand": {"text": "AI 機櫃光通訊放量。", "evidence_refs": ev},
            "position": {"text": "400mW CW 雷射供應商，營收年增 {in_numbers_latest}。", "evidence_refs": ev},
            "bottleneck": {"text": "六吋 InP 擴產需時間。", "evidence_refs": ev},
            "priced_in": {"text": "遠期 P/E 15.5x，2028 後長約未計價。", "evidence_refs": ev},
            "our_bet": {"text": "押外部光源與長約放量。", "evidence_refs": ev},
            "what_must_be_true": {"text": "400mW 良率達標、現金流轉正。", "evidence_refs": ev},
            "when": {"text": "2027 年 2 月季報核對。", "evidence_refs": ev},
        },
        created_at=datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc),
        author="test",
        rides=[{"node": "tech:cw_dfb_laser", "unit": "layer", "reading_id": "sr_" + "a" * 16}],
        disproof=[{"condition": "大客戶取消長約", "check_frequency": "每季", "action_48h": "重寫敘事",
                   "entities": [cid], "expires": "2027-06-30", "source": "self"}],
        answers={"priced_in": "no", "in_numbers": "yes"},
        # 修訂 A11：可開要先分軌、依據指得回某一格逐字（燈全綠，B 軌不必指卡的安全墊）
        candidate_state={"state": "open", "reason": "B 軌中型鑽石", "track": "b_track",
                         "track_basis": [{"slot": "our_bet", "quote": "押外部光源與長約放量"}]},
    ))


def _green_tq() -> dict:
    return {
        "will_it_die": [{"key": k, "value": "green", "absence_kind": None} for k in WIPEOUT_LINES],
        "priced_in": [{"key": "own_history_pctile", "value": 50.0, "absence_kind": None}],
        "in_numbers": [{"key": "in_numbers_series", "value": [{"yoy": 0.5}], "absence_kind": None}],
    }


def _reading_rows() -> dict:
    return {("tech:cw_dfb_laser", "layer"): {
        "node": "tech:cw_dfb_laser", "unit": "layer",
        "reading_id": "sr_" + "a" * 16, "status": "current", "kind": "volume",
    }}


def test_alpha_screen_config_disables_hard_gate_and_lists_mega_anchors() -> None:
    limits = load_edge_thresholds()
    assert limits["hard_gate_enabled"] is False
    assert is_mega_anchor("co:nvidia", limits) is True
    assert is_mega_anchor("co:microsoft", limits) is True
    assert is_mega_anchor("co:coherent", limits) is False


def test_midcap_diamond_cohr_enters_open_when_hard_gate_disabled() -> None:
    """市值 $48B、25 位分析師的 COHR 在拆除硬門檻後直接通過起始門進入 open 主組。"""
    limits = load_edge_thresholds()
    edge = edge_state(market_cap_usd=48.12e9, analyst_count=25, thresholds=limits)
    edge["is_mega_anchor"] = is_mega_anchor("co:coherent", limits)
    assert edge["state"] == "not_edge" and edge["hard_gate_enabled"] is False
    row = _derive_row(
        "COHR", "co:coherent", records=[_open_brief()], today=date(2026, 12, 6),
        reading_rows=_reading_rows(), watches=[], lifecycle={}, edge=edge,
        three_questions=_green_tq(), held={"status": "ok", "by_company": {}},
    )
    assert row is not None
    assert row["group"] == "open" and row["side"] is None and row["derived"] == "open"


def test_mega_anchor_nvda_is_isolated_from_alpha_open_group() -> None:
    """紅隊煞車 B2：需求錨大買家（NVDA）即使拆了市值門檻，仍隔離於 Alpha 做深主組之外。"""
    limits = load_edge_thresholds()
    edge = edge_state(market_cap_usd=3.4e12, analyst_count=55, thresholds=limits)
    edge["is_mega_anchor"] = is_mega_anchor("co:nvidia", limits)
    row = _derive_row(
        "NVDA", "co:nvidia", records=[_open_brief("NVDA", "co:nvidia")], today=date(2026, 12, 6),
        reading_rows=_reading_rows(), watches=[], lifecycle={}, edge=edge,
        three_questions=_green_tq(), held={"status": "ok", "by_company": {}},
    )
    assert row is not None
    assert row["side"] == "not_multiple" and row["derived"] == "not_multiple"
    assert "大買家" in (row["edge_note"] or "")
    assert "大買家" in no_narrative_reason(edge, [], today=date(2026, 12, 6))


def test_closure_population_respects_hard_gate_off_and_mega_anchor() -> None:
    assert population_for(held=False, has_thesis=False, candidate_state=None,
                          edge_state="not_edge", has_seat=True, hard_gate_enabled=False,
                          is_mega_anchor=False) == ("in", "seat")
    assert population_for(held=False, has_thesis=False, candidate_state=None,
                          edge_state="not_edge", has_seat=True, hard_gate_enabled=False,
                          is_mega_anchor=True) == ("non_multiple", "mega_anchor")
    # 舊模式相容
    assert population_for(held=False, has_thesis=False, candidate_state=None,
                          edge_state="not_edge", has_seat=True, hard_gate_enabled=True,
                          is_mega_anchor=False) == ("non_multiple", "not_edge")


def test_no_narrative_midcap_vs_mega_anchor_list_group_and_app_js(monkeypatch) -> None:
    """C1 回歸測試：硬門檻關閉時，無敘事中型股（如 LITE）歸 no_narrative，僅大買家錨點（如 NVDA）歸 not_edge_no_narrative。"""
    from dataclasses import asdict
    from pathlib import Path

    from alpha.providers import briefs as briefs_provider
    from alpha.providers.candidates import page_input
    from briefing.analyst_view.compose import _candidate_panel
    from webapp.materialize import _candidate_overview

    monkeypatch.setattr(briefs_provider, "read_brief_records", lambda _t: ([], []))
    limits = load_edge_thresholds()
    lite_edge = edge_state(market_cap_usd=18e9, analyst_count=18, thresholds=limits)
    lite_edge["is_mega_anchor"] = is_mega_anchor("co:lumentum", limits)
    nvda_edge = edge_state(market_cap_usd=3.4e12, analyst_count=55, thresholds=limits)
    nvda_edge["is_mega_anchor"] = is_mega_anchor("co:nvidia", limits)

    def _overview_for(ticker: str, cid: str, edge: dict) -> dict:
        ctx = {
            "today": date(2026, 12, 7),
            "held": {"status": "ok", "by_company": {}},
            "edges": {ticker: edge},
            "watches": [],
            "lifecycle": {},
            "reading_rows": {},
            "access": None,
        }
        cand = page_input(ctx, ticker, cid, three_questions=_green_tq())
        panel = asdict(_candidate_panel(cand))
        return _candidate_overview(panel)

    lite_ov = _overview_for("LITE", "co:lumentum", lite_edge)
    nvda_ov = _overview_for("NVDA", "co:nvidia", nvda_edge)
    assert lite_ov["list_group"] == "no_narrative"
    assert nvda_ov["list_group"] == "not_edge_no_narrative"

    # 舊 artifact（缺 hard_gate_enabled）維持向後相容
    legacy_panel = {"status": "missing", "absence_kind": "not_yet_recorded",
                    "lines": [{"key": "candidate:state", "datum": {"status": "missing", "absence_kind": "not_yet_recorded", "reason": "r"}}],
                    "context": {"edge_state": "not_edge", "buyable": True}}
    assert _candidate_overview(legacy_panel)["list_group"] == "not_edge_no_narrative"

    # 前端 app.js 兩處同步使用 hard_gate_enabled / is_mega_anchor 判定
    js = (Path(__file__).resolve().parent.parent / "webapp" / "static" / "app.js").read_text(encoding="utf-8")
    assert js.count("ctx.hard_gate_enabled !== false") >= 2
    assert js.count("Boolean(ctx.is_mega_anchor)") >= 2


def test_heartbeat_and_daily_brief_separate_mega_anchors_and_drop_edge_noise_when_hard_gate_off(tmp_path) -> None:
    """C2 回歸測試：硬門檻關閉後，心跳與短版把無敘事中大型股與大買家錨點分開，且不再印「邊緣無法量」噪音。"""
    from crons import daily_brief
    from crons import heartbeat as hb
    from webapp.materialize import build_candidates_artifact
    from webapp.store import StateArtifactStore

    limits = load_edge_thresholds()
    lite_edge = {**edge_state(market_cap_usd=18e9, analyst_count=18, thresholds=limits), "is_mega_anchor": False}
    nvda_edge = {**edge_state(market_cap_usd=3.4e12, analyst_count=55, thresholds=limits), "is_mega_anchor": True}
    unm_edge = {**edge_state(market_cap_usd=1.2e9, analyst_count=None, thresholds=limits), "is_mega_anchor": False}

    board = {
        "today": "2026-12-07",
        "counts": {"open": 2, "missing": 0, "pass": 0, "held": 1, "legacy": 0, "precondition_failed": 0,
                   "not_multiple": 0, "on_threshold": 0},
        "groups": {"open": [{"ticker": "AAA", "edge": unm_edge, "deadline_disproof": 1}], "missing": [], "pass": [], "held": []},
        "side_groups": {"edge_unmeasurable": [], "not_multiple": [], "legacy": [], "precondition_failed": []},
        "no_narrative": [
            {"ticker": "LITE", "edge": lite_edge, "access": {"buyable": True}},
            {"ticker": "NVDA", "edge": nvda_edge, "access": {"buyable": True}},
        ],
        "edge_hard_gate_enabled": False,
        "on_threshold": [],
        "on_threshold_band": None,
        "holdings": {"status": "ok"},
    }
    c = hb.candidate_counts(board)
    assert c["edge_hard_gate_enabled"] is False
    assert c["non_edge"] == 1          # 只有大買家 NVDA
    assert c["edge_gap"] == 1          # LITE 留在無敘事，不混入非倍率
    StateArtifactStore(tmp_path).write(build_candidates_artifact(board))
    hb_lines = hb._candidate_lines(tmp_path)
    assert "大買家錨點不寫 1" in hb_lines[0] and "無敘事 1" in hb_lines[0]
    assert "邊緣無法量" not in hb_lines[0] and not any("在門檻上" in line for line in hb_lines)
    brief_lines = daily_brief.candidate_short_lines(tmp_path)
    assert any("無敘事 1｜大買家錨點隔離 1" in line for line in brief_lines)
    assert not any("邊緣無法量" in line for line in brief_lines)

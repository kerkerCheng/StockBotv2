"""三條線快篩（Phase 9B Step 9B.1）：輸出鐵則、缺席語意、單位與幣別、取數層。

plan：`docs/plans/2026-12-07-001-feat-phase9b-three-lines-card-plan.md` §0 第 2 條（輸出鐵則 a–d，各一條測試）與 Step 9B.1。
兩個真資料形狀寫成測試（plan 的 L11-6 第④問）：IQE.L（報價便士、財報與共識用英鎊）與 SIVE.ST（明年共識 EPS 是負的）。
測試只用記憶體資料庫與 `tmp_path`，不讀寫任何真的私有帳本。
"""
from __future__ import annotations

import ast
import json
import random
import re
import sqlite3
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from alpha import three_lines as core
from alpha.absence import ABSENCE_KINDS
from alpha.providers import three_lines as provider

ROOT = Path(__file__).resolve().parents[1]
TODAY = date(2026, 12, 7)
YARDSTICK = {"low": 15, "high": 25, "basis": "user_anchor", "as_of": "2026-12-07", "review_by": "2027-03-07"}


# ---------------------------------------------------------------------------
# 觀測的樣板（數字取自 2026-12-07 的真資料形狀）
# ---------------------------------------------------------------------------

def iqe_inputs() -> dict:
    """IQE.L：provider 已把 27.1 便士換成 0.271 英鎊；財報與共識本來就是英鎊。"""
    return {
        "ticker": "IQE.L", "company_id": "co:iqe",
        "price": {"value": 0.271, "currency": "GBP", "as_of": "2026-12-04", "quote_unit": "GBp", "price_kind": "close"},
        "shares": {"value": 1_333_127_889, "fetched_on": "2026-12-05"},
        "cash": {"value": 41_596_000.0, "currency": "GBP", "fetched_on": "2026-12-05"},
        "debt": {"value": 53_939_000.0, "currency": "GBP", "lease_liabilities": 42_528_000.0},
        "revenue_next": {"value": 160_806_940.0, "currency": "GBP", "as_of": "2026-12-07", "fiscal_label": "FY2027",
                         "fiscal_period_end": "2027-12-31", "analyst_count": 3},
        "eps_next": {"value": 0.00003, "currency": "GBP", "as_of": "2026-12-07", "fiscal_label": "FY2027",
                     "fiscal_period_end": "2027-12-31", "analyst_count": 3},
        "bars_52w": {"last": 27.1, "high": 63.0, "last_date": "2026-12-04", "high_date": "2026-04-21", "bars": 253},
    }


def sive_inputs() -> dict:
    """SIVE.ST：明年共識 EPS −0.1 克朗——本益比沒有定義，其餘照算。"""
    return {
        "ticker": "SIVE.ST", "company_id": "co:sivers_semiconductors",
        "price": {"value": 12.61, "currency": "SEK", "as_of": "2026-12-04", "quote_unit": "SEK"},
        "shares": {"value": 343_867_416},
        "cash": {"value": 62_700_000.0, "currency": "SEK"},
        "debt": {"value": 181_800_000.0, "currency": "SEK", "lease_liabilities": 19_000_000.0},
        "revenue_next": {"value": 457_800_000.0, "currency": "SEK", "as_of": "2026-12-07", "fiscal_label": "FY2027",
                         "analyst_count": 1},
        "eps_next": {"value": -0.1, "currency": "SEK", "as_of": "2026-12-07", "fiscal_label": "FY2027", "analyst_count": 1},
        "bars_52w": {"last": 12.61, "high": 101.9, "last_date": "2026-12-04", "high_date": "2026-06-17", "bars": 250},
    }


def adr_inputs() -> dict:
    """存託憑證的形狀：美元報價、人民幣財報與共識。"""
    return {
        "ticker": "ADR", "company_id": "co:adr",
        "price": {"value": 8.07, "currency": "USD", "as_of": "2026-12-04"},
        "shares": {"value": 783_622_601},
        "cash": {"value": 32_859_340_800.0, "currency": "CNY"},
        "debt": {"value": 27_724_032_000.0, "currency": "CNY", "lease_liabilities": None},
        "revenue_next": {"value": 109_764_309_740.0, "currency": "CNY", "as_of": "2026-12-07", "fiscal_label": "FY2027"},
        "eps_next": {"value": 1.2, "currency": "CNY", "as_of": "2026-12-07", "fiscal_label": "FY2027"},
        "bars_52w": {"last": 8.07, "high": 20.0, "last_date": "2026-12-04"},
    }


def cells_of(inputs: dict, yardstick: dict = YARDSTICK) -> dict:
    return core.screen_row(inputs, yardstick)["cells"]


def kind(one: dict) -> str | None:
    return one["absence_kind"]


# ---------------------------------------------------------------------------
# 輸出鐵則 a–d
# ---------------------------------------------------------------------------

FROZEN_CELLS = ("price", "drawdown_52w", "market_cap", "net_cash_share", "ev_to_next_revenue", "pe_next",
                "asked_net_income", "asked_net_margin", "asked_vs_consensus")


def test_screen_cells_are_a_closed_list() -> None:
    """鐵則 a：欄位是封閉清單。加一欄必須同時改這個測試——那是刻意的一步。"""
    assert core.SCREEN_CELLS == FROZEN_CELLS
    assert set(core.SCREEN_LABELS) == set(core.SCREEN_SHORT) == set(core.SCREEN_PLAIN) == set(FROZEN_CELLS)
    # 白話那一句（2026-12-09 讀①「EV/共識營收能代表啥」）講意思、不寫數字與門檻（換算尺的倍數住設定檔，不抄進字彙）
    for key, text in core.SCREEN_PLAIN.items():
        assert text and not re.search(r"\d", text.replace("小於 1", "")), key
    for inputs in (iqe_inputs(), sive_inputs(), adr_inputs(), {"ticker": "EMPTY"}):
        assert tuple(cells_of(inputs)) == FROZEN_CELLS


def test_only_observed_price_and_operating_amounts_are_money() -> None:
    """鐵則 a：除了觀測到的現價，沒有每股價位、沒有「值多少」的金額欄——金額只有現價、市值（現價×股數）與要求的淨利（營業量）。"""
    cells = cells_of(iqe_inputs())
    money = {key for key, one in cells.items() if one["unit"] == core.UNIT_MONEY}
    assert money == {"price", "market_cap", "asked_net_income"}
    assert cells["price"]["value"] == 0.271  # 唯一的每股數字就是觀測到的現價本身
    per_share = [key for key, one in cells.items()
                 if key != "price" and not isinstance(one["value"], dict) and one["unit"] == core.UNIT_MONEY
                 and one["value"] < 1_000]
    assert per_share == []


#: 判定、分數、名次、合成一個數的欄名——快篩表的任何一層都不得出現。
VERDICT_WORDS = ("score", "rank", "odds", "verdict", "flag", "signal", "rating", "upside", "downside", "cheap", "expensive")


def _keys(node) -> set[str]:
    if isinstance(node, dict):
        return set(node) | {key for value in node.values() for key in _keys(value)}
    if isinstance(node, list):
        return {key for value in node for key in _keys(value)}
    return set()


def test_no_verdict_score_or_combined_number_anywhere_in_the_table() -> None:
    """鐵則 b：三條線並排、不相除——沒有單一的合成數字、沒有判定欄、沒有旗。"""
    table = core.screen_table([core.screen_row(i, YARDSTICK) for i in (iqe_inputs(), sive_inputs(), adr_inputs())],
                              YARDSTICK, today=TODAY)
    keys = _keys(json.loads(json.dumps(table)))
    assert [key for key in keys for word in VERDICT_WORDS if word in key.lower()] == []
    for row in table["rows"]:
        assert set(row) == {"ticker", "company_id", "cells", "consensus_context"}


def test_table_is_ordered_by_ticker_whatever_the_input_order() -> None:
    """鐵則 c：列序固定照代號；沒有可排序的總分或名次欄；artifact 帶 `this_is_not`。"""
    rows = [core.screen_row(i, YARDSTICK) for i in (sive_inputs(), adr_inputs(), iqe_inputs())]
    expected = core.screen_table(rows, YARDSTICK, today=TODAY)
    assert [row["ticker"] for row in expected["rows"]] == ["ADR", "IQE.L", "SIVE.ST"]
    shuffler = random.Random(9)
    for _ in range(5):
        shuffled = rows[:]
        shuffler.shuffle(shuffled)
        assert core.screen_table(shuffled, YARDSTICK, today=TODAY) == expected
    assert expected["this_is_not"] and all(note.startswith("不") or "機械口徑" in note for note in expected["this_is_not"])
    assert expected["schema_version"] == "three_lines_screen/1"


def test_reverse_lines_are_ranges_and_facts_are_points() -> None:
    """鐵則 d：反推行全部是區間（來自換算尺的區間），事實是單點——程式不取中點。"""
    cells = cells_of(iqe_inputs())
    cap = 0.271 * 1_333_127_889
    for key in ("asked_net_income", "asked_net_margin", "asked_vs_consensus"):
        value = cells[key]["value"]
        assert set(value) == {"low", "high"} and value["low"] < value["high"], key
    assert cells["asked_net_income"]["value"] == pytest.approx({"low": cap / 25, "high": cap / 15})
    assert cells["asked_net_margin"]["value"] == pytest.approx({"low": cap / 25 / 160_806_940, "high": cap / 15 / 160_806_940})
    for key in ("price", "drawdown_52w", "market_cap", "net_cash_share", "ev_to_next_revenue", "pe_next"):
        assert isinstance(cells[key]["value"], float), key


@pytest.mark.parametrize("bad", [{"low": 20, "high": 20}, {"low": 25, "high": 15}, {"low": 0, "high": 15},
                                 {"low": -1, "high": 15}, {"low": 15}, {}, None, {"low": True, "high": 25}])
def test_yardstick_must_be_a_real_range(bad) -> None:
    """單點的換算尺會讓反推行變成單點——直接拒絕，不默默照算。"""
    with pytest.raises(core.ThreeLinesInputError):
        core.screen_row(iqe_inputs(), bad)
    with pytest.raises(core.ThreeLinesInputError):
        core.screen_table([], bad, today=TODAY)


# ---------------------------------------------------------------------------
# 兩個真資料形狀
# ---------------------------------------------------------------------------

def test_iqe_shape_pence_already_in_pounds() -> None:
    """IQE.L 手算：市值 3.61 億英鎊（不是 361 億）；借款＝總債扣租賃；本益比 9,033 倍與快照的 pe_forward 相符。"""
    cells = cells_of(iqe_inputs())
    cap = 0.271 * 1_333_127_889
    assert cells["market_cap"]["value"] == pytest.approx(361_277_658, rel=1e-6)
    assert cells["market_cap"]["currency"] == "GBP"
    assert cells["net_cash_share"]["value"] == pytest.approx((41_596_000 - (53_939_000 - 42_528_000)) / cap)
    assert cells["net_cash_share"]["detail"]["lease_basis"] == "separated"
    assert cells["net_cash_share"]["detail"]["borrowings"] == pytest.approx(11_411_000)
    assert cells["ev_to_next_revenue"]["value"] == pytest.approx((cap + 11_411_000 - 41_596_000) / 160_806_940)
    assert cells["pe_next"]["value"] == pytest.approx(9033.33, rel=1e-4)
    assert cells["pe_next"]["detail"] == {"fiscal_label": "FY2027", "fiscal_period_end": "2027-12-31", "analyst_count": 3}
    assert cells["asked_vs_consensus"]["value"] == pytest.approx({"low": 9033.33 / 25, "high": 9033.33 / 15}, rel=1e-4)
    assert cells["drawdown_52w"]["value"] == pytest.approx(27.1 / 63.0 - 1)
    assert cells["price"]["detail"] == {"quote_unit": "GBp", "price_kind": "close"}


def test_sive_shape_negative_consensus_eps_is_method_not_applicable() -> None:
    """SIVE.ST：共識 EPS 是負的——本益比與「要求÷共識淨利」是方法不適用（已經有答案），不是缺資料；其餘照算。"""
    cells = cells_of(sive_inputs())
    cap = 12.61 * 343_867_416
    assert kind(cells["pe_next"]) == kind(cells["asked_vs_consensus"]) == "method_not_applicable"
    assert cells["pe_next"]["value"] is None and "≤ 0" in cells["pe_next"]["reason"]
    assert cells["pe_next"]["detail"]["fiscal_label"] == "FY2027"
    assert cells["net_cash_share"]["value"] == pytest.approx((62_700_000 - 162_800_000) / cap)
    assert cells["net_cash_share"]["value"] < 0  # 淨負債照印成負的比例，不歸零
    assert cells["ev_to_next_revenue"]["value"] == pytest.approx((cap + 162_800_000 - 62_700_000) / 457_800_000)
    assert cells["asked_net_margin"]["value"] == pytest.approx({"low": cap / 25 / 457_800_000, "high": cap / 15 / 457_800_000})
    assert cells["drawdown_52w"]["value"] == pytest.approx(12.61 / 101.9 - 1)


def test_iqe_shape_consensus_near_breakeven_is_method_not_applicable() -> None:
    """IQE.L 2026-12-19（使用者選 A）：共識 EPS 平均 0.00003、3 家從虧 0.0029 到賺 0.00173 英鎊——
    首頁印成本益比 10,000 倍。分母是打平附近的雜訊，倍數不印，改說「打平附近」與分析師的區間；其餘照算。"""
    inputs = iqe_inputs()
    inputs["eps_next"] = {**inputs["eps_next"], "estimate_low": -0.0029, "estimate_high": 0.00173}
    cells = cells_of(inputs)
    assert kind(cells["pe_next"]) == kind(cells["asked_vs_consensus"]) == "method_not_applicable"
    reason = cells["pe_next"]["reason"]
    assert reason == "FY2027 共識在打平附近（3 家從每股虧 0.0029 到賺 0.00173 GBP），倍數沒有意義"
    assert cells["asked_vs_consensus"]["reason"] == reason
    assert cells["pe_next"]["detail"] == {"fiscal_label": "FY2027", "fiscal_period_end": "2027-12-31", "analyst_count": 3,
                                          "estimate_avg": 0.00003, "estimate_low": -0.0029, "estimate_high": 0.00173}
    assert cells["market_cap"]["value"] == pytest.approx(361_277_658, rel=1e-6)
    assert cells["asked_net_margin"]["absence_kind"] is None  # 用的是共識營收，不受 EPS 影響


@pytest.mark.parametrize(("avg", "low", "high"), [
    (0.11307, -0.79, 0.65),   # LBRT 形狀：最低估虧，但平均離零約區間的 7.8%——照印倍數
    (0.00003, 0.0, 0.00173),  # 最低估計不是虧損
    (0.00003, None, None),    # 沒有高低估計：判不出來，照舊算
])
def test_consensus_away_from_breakeven_keeps_the_multiple(avg, low, high) -> None:
    inputs = iqe_inputs()
    spread = {k: v for k, v in (("estimate_low", low), ("estimate_high", high)) if v is not None}
    inputs["eps_next"] = {**inputs["eps_next"], "value": avg, **spread}
    cells = cells_of(inputs)
    assert kind(cells["pe_next"]) is None and cells["pe_next"]["value"] == pytest.approx(0.271 / avg)


# ---------------------------------------------------------------------------
# 缺席語意：有值與缺席二擇一、缺席不補 0
# ---------------------------------------------------------------------------

def test_cell_is_value_xor_absence() -> None:
    assert core.cell("price", value=0.0)["value"] == 0.0  # 0 是值，不是缺席
    with pytest.raises(core.ThreeLinesInputError):
        core.cell("price")
    with pytest.raises(core.ThreeLinesInputError):
        core.cell("price", value=1.0, absence_kind="provider_missing", reason="x")
    with pytest.raises(core.ThreeLinesInputError):
        core.cell("price", absence_kind="provider_missing")
    with pytest.raises(ValueError):
        core.cell("price", absence_kind="待查", reason="不在封閉字彙裡的缺席")


def test_every_cell_is_either_valued_or_declares_a_known_absence() -> None:
    for inputs in (iqe_inputs(), sive_inputs(), adr_inputs(), {"ticker": "EMPTY"}):
        for key, one in cells_of(inputs).items():
            if one["absence_kind"] is None:
                assert one["value"] is not None and one["basis"], key
            else:
                assert one["value"] is None and one["reason"] and one["absence_kind"] in ABSENCE_KINDS, key


@pytest.mark.parametrize("price", [None, {"value": None}, {"value": 0, "currency": "USD"}, {"value": -3, "currency": "USD"},
                                   {"value": float("nan"), "currency": "USD"}, {"value": True, "currency": "USD"},
                                   {"absence_kind": "upstream_unavailable", "reason": "名冊解析不到這個代號"}])
def test_missing_zero_or_negative_price_never_becomes_a_number(price) -> None:
    """缺值、0、負值、NaN 的現價都不拿去算——市值與所有靠它的格一起缺席，沒有任何一格變成 0。"""
    cells = cells_of({**iqe_inputs(), "price": price})
    assert kind(cells["price"]) in {"provider_missing", "upstream_unavailable"}
    for key in ("market_cap", "net_cash_share", "ev_to_next_revenue", "pe_next", "asked_net_income", "asked_net_margin",
                "asked_vs_consensus"):
        assert kind(cells[key]) == "upstream_unavailable" and cells[key]["value"] is None, key
    assert kind(cells["drawdown_52w"]) is None  # 日線自己有值，不被現價拖下水


def test_missing_debt_is_not_zero_debt() -> None:
    """總債缺值不是 0 債：淨現金與 EV 缺席並指名上游；不靠負債的格照算。"""
    cells = cells_of({**iqe_inputs(), "debt": None})
    for key in ("net_cash_share", "ev_to_next_revenue"):
        assert kind(cells[key]) == "upstream_unavailable" and cells[key]["detail"]["upstream"] == "總債", key
    for key in ("market_cap", "pe_next", "asked_net_income", "asked_net_margin", "asked_vs_consensus"):
        assert kind(cells[key]) is None, key
    negative = cells_of({**iqe_inputs(), "cash": {"value": -5.0, "currency": "GBP"}})
    assert kind(negative["net_cash_share"]) == "upstream_unavailable" and "負數" in negative["net_cash_share"]["reason"]


def test_zero_consensus_revenue_makes_the_ratios_undefined() -> None:
    cells = cells_of({**iqe_inputs(), "revenue_next": {"value": 0.0, "currency": "GBP", "fiscal_label": "FY2027"}})
    assert kind(cells["ev_to_next_revenue"]) == kind(cells["asked_net_margin"]) == "method_not_applicable"
    assert kind(cells["asked_net_income"]) is None


def test_lease_rule_is_the_debt_lights_rule() -> None:
    """借款的口徑與負債燈同一條（`alpha.wipeout`）：分不出租賃照總債；租賃比總債大照總債。"""
    from alpha.wipeout import LEASE_BASES

    seen = set()
    for lease, owed in ((42_528_000.0, 11_411_000.0), (None, 53_939_000.0), (99_000_000.0, 53_939_000.0)):
        detail = cells_of({**iqe_inputs(), "debt": {"value": 53_939_000.0, "currency": "GBP",
                                                    "lease_liabilities": lease}})["net_cash_share"]["detail"]
        assert detail["borrowings"] == pytest.approx(owed)
        seen.add(detail["lease_basis"])
    assert seen == set(LEASE_BASES)


def test_drawdown_carries_its_own_absence() -> None:
    short = {"absence_kind": "insufficient_evidence", "reason": "日線只涵蓋 120 天，不滿一年"}
    assert kind(cells_of({**iqe_inputs(), "bars_52w": short})["drawdown_52w"]) == "insufficient_evidence"
    for broken in (None, {}, {"last": 70.0, "high": 63.0}, {"last": 0.0, "high": 63.0}):
        assert kind(cells_of({**iqe_inputs(), "bars_52w": broken})["drawdown_52w"]) == "provider_missing"


# ---------------------------------------------------------------------------
# 幣別：對不上就宣告，不換算、不猜
# ---------------------------------------------------------------------------

def test_currency_mismatch_is_declared_never_converted() -> None:
    cells = cells_of(adr_inputs())
    for key in ("net_cash_share", "ev_to_next_revenue", "pe_next", "asked_net_margin", "asked_vs_consensus"):
        assert kind(cells[key]) == "inputs_incompatible" and cells[key]["value"] is None, key
        assert "不換算" in cells[key]["reason"]
    assert cells["net_cash_share"]["detail"]["currencies"] == {"市值": "USD", "帳上現金": "CNY", "總債": "CNY"}
    # 只用到市值的格照算，而且仍然是美元
    assert cells["asked_net_income"]["currency"] == "USD" and kind(cells["asked_net_income"]) is None
    table = core.screen_table([core.screen_row(adr_inputs(), YARDSTICK), core.screen_row(iqe_inputs(), YARDSTICK)],
                              YARDSTICK, today=TODAY)
    assert [item["ticker"] for item in table["incompatible"]] == ["ADR"]
    assert table["counts"]["net_cash_share"] == {"valued": 1, "absent": {"inputs_incompatible": 1}}
    assert "ADR：" in core.render_screen(table)


def test_undefined_method_is_reported_before_currency() -> None:
    """共識 EPS 是負的時候，幣別換對了本益比也沒有定義——報「方法不適用」，不報成待補的幣別問題。"""
    inputs = adr_inputs()
    inputs["eps_next"] = {**inputs["eps_next"], "value": -1.3122}
    assert kind(cells_of(inputs)["pe_next"]) == "method_not_applicable"


def test_undeclared_currency_is_incompatible_not_assumed() -> None:
    inputs = iqe_inputs()
    inputs["cash"] = {"value": 41_596_000.0, "currency": None}
    one = cells_of(inputs)["net_cash_share"]
    assert kind(one) == "inputs_incompatible" and "沒寫幣別" in one["reason"]


# ---------------------------------------------------------------------------
# 整張表：換算尺到期、過舊、文字版
# ---------------------------------------------------------------------------

def test_yardstick_review_due_line() -> None:
    rows = [core.screen_row(iqe_inputs(), YARDSTICK)]
    fresh = core.screen_table(rows, YARDSTICK, today=date(2027, 3, 7))
    assert fresh["yardstick_review_due"] is False and "過了重看日" not in core.render_screen(fresh)
    due = core.screen_table(rows, YARDSTICK, today=date(2027, 3, 8))
    assert due["yardstick_review_due"] is True and "過了重看日" in core.render_screen(due)
    for broken in ({**YARDSTICK, "review_by": None}, {**YARDSTICK, "review_by": "明年"}):
        assert core.screen_table(rows, broken, today=TODAY)["yardstick_review_due"] is True  # 沒有到期的等待不存在


def test_stale_cells_speak_up_without_blocking() -> None:
    rows = [core.screen_row(iqe_inputs(), YARDSTICK)]
    assert core.screen_table(rows, YARDSTICK, today=TODAY, stale_after_days=14)["stale_cells"] == 0
    later = core.screen_table(rows, YARDSTICK, today=TODAY + timedelta(days=30), stale_after_days=14)
    assert later["stale_cells"] == 8  # 淨現金那一格沒有資產負債表日，不在計數裡——其餘 8 格都舊了
    assert later["rows"][0]["cells"]["price"]["value"] == 0.271  # 舊資料不擋、照印


def test_render_prints_absences_by_kind_never_blank() -> None:
    table = core.screen_table([core.screen_row(i, YARDSTICK) for i in (iqe_inputs(), sive_inputs(), {"ticker": "EMPTY"})],
                              YARDSTICK, today=TODAY, source_note={"list": "指定代號"})
    text = core.render_screen(table)
    lines = {line.split("|")[1].strip(): line for line in text.splitlines() if line.startswith("| ") and "代號" not in line}
    assert set(lines) == {"EMPTY", "IQE.L", "SIVE.ST"}
    assert "—〔不適用〕" in lines["SIVE.ST"] and "0.2710 GBP" in lines["IQE.L"] and "3.61億 GBP" in lines["IQE.L"]
    assert "EPS FY2027·3家／營收 FY2027·3家" in lines["IQE.L"]
    assert lines["EMPTY"].count("—〔") == len(FROZEN_CELLS)  # 九格都缺席、每格都說是哪一種，沒有空白
    assert "| 0.00" not in lines["EMPTY"] and "||" not in lines["EMPTY"].replace(" ", "")
    assert "只印，不是門檻" in text and "列序固定照代號，不是名次" in text
    for note in core.THIS_IS_NOT:
        assert note in text


# ---------------------------------------------------------------------------
# 純度：計算核零 I/O
# ---------------------------------------------------------------------------

def test_core_imports_nothing_that_can_do_io() -> None:
    """空跑檢查：在 `alpha/three_lines.py` 加一行 `import sqlite3` 或 `from pathlib import Path` → 這條會紅。"""
    tree = ast.parse((ROOT / "alpha" / "three_lines.py").read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.add(("." * node.level) + (node.module or ""))
    assert imported <= {"__future__", "math", "re", "unicodedata", "datetime", "typing", "alpha.absence", "alpha.wipeout",
                        "alpha.narrative.story_page", "alpha.three_questions"}, imported
    called = {node.func.id for node in ast.walk(tree) if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)}
    assert not called & {"open", "print", "input", "exec", "eval", "__import__"}


def test_importing_the_core_loads_nothing_that_can_do_io() -> None:
    """上一條只看這個檔自己寫的 import；這一條看**整條鏈**：匯入計算核之後，行程裡不得出現資料庫、網路或取數層的模組。

    空跑檢查：在 `alpha/three_lines.py` 頂端加 `from alpha.providers import three_lines` → 這條會紅（上一條也會）。"""
    probe = ("import sys; import alpha.three_lines; "
             "bad = sorted(n for n in sys.modules if n.split('.')[0] in "
             "{'sqlite3', 'socket', 'requests', 'yfinance', 'neo4j', 'engine_b', 'engine_c', 'webapp', 'identity'} "
             "or n.startswith(('alpha.providers', 'urllib.request', 'http.client'))); print(bad)")
    done = subprocess.run([sys.executable, "-c", probe], cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "[]", done.stdout


# ---------------------------------------------------------------------------
# 取數層（記憶體資料庫＋假名冊）
# ---------------------------------------------------------------------------

class FakeRegistry:
    def __init__(self, companies: dict[str, tuple[str, str | None, str | None]]):
        self._companies = companies

    def company_id_for_ticker(self, ticker: str) -> str | None:
        return self._companies[ticker][0] if ticker in self._companies else None

    def company(self, company_id: str):
        for cid, unit, currency in self._companies.values():
            if cid == company_id:
                return SimpleNamespace(market_quote_unit=unit, market_currency=currency)
        return None


REGISTRY = FakeRegistry({"IQE.L": ("co:iqe", "GBp", "GBP"), "SIVE.ST": ("co:sive", "SEK", "SEK"),
                         "ODD": ("co:odd", "pence", "GBP"), "NOUNIT": ("co:nounit", None, None)})


@pytest.fixture()
def conn():
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE financial_snapshots (ticker TEXT, snapshot_date TEXT, bar_date TEXT, price_kind TEXT, price REAL,
            shares_outstanding INTEGER, cash_and_equivalents REAL, total_debt REAL, lease_liabilities REAL,
            financial_currency TEXT);
        CREATE TABLE consensus_estimates (ticker TEXT, snapshot_date TEXT, metric TEXT, relative_label TEXT,
            fiscal_period_end TEXT, fiscal_label TEXT, estimate_avg REAL, analyst_count INTEGER, currency TEXT,
            source TEXT, fetched_at TEXT, estimate_low REAL, estimate_high REAL);
        CREATE TABLE price_history (ticker TEXT, bar_date TEXT, close_raw REAL, close_adjusted REAL);
    """)
    yield db
    db.close()


def add_snapshot(db, ticker, *, price, shares=1_333_127_889, cash=41_596_000.0, debt=53_939_000.0, lease=42_528_000.0,
                 currency="GBP", snapshot_date="2026-12-05", bar_date="2026-12-04") -> None:
    db.execute("INSERT INTO financial_snapshots VALUES (?,?,?,?,?,?,?,?,?,?)",
               (ticker, snapshot_date, bar_date, "close", price, shares, cash, debt, lease, currency))


def add_consensus(db, ticker, metric, value, *, label="+1y", fiscal="FY2027", end="2027-12-31", analysts=3,
                  currency="GBP", snapshot_date="2026-12-07", low=None, high=None) -> None:
    db.execute("INSERT INTO consensus_estimates VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
               (ticker, snapshot_date, metric, label, end, fiscal, value, analysts, currency,
                f"yfinance.{metric}_estimate", f"{snapshot_date}T06:00:00", low, high))


def add_bars(db, ticker, closes: dict[str, float]) -> None:
    db.executemany("INSERT INTO price_history VALUES (?,?,?,?)", [(ticker, day, close, close) for day, close in closes.items()])


def seed_iqe(db) -> None:
    add_snapshot(db, "IQE.L", price=27.1)
    add_consensus(db, "IQE.L", "eps", 0.00003)
    add_consensus(db, "IQE.L", "revenue", 160_806_940.0)
    add_bars(db, "IQE.L", {"2025-12-05": 5.02, "2026-04-21": 63.0, "2026-12-04": 27.1})


def provider_table(db, tickers) -> dict:
    return provider.screen_table(tickers, today=TODAY, conn=db, registry=REGISTRY,
                                 config={"yardstick": YARDSTICK, "stale_after_days": 14})


def test_provider_converts_pence_to_pounds_through_the_registry(conn) -> None:
    """IQE.L：27.1 便士 → 0.271 英鎊。不換的話市值是 361 億英鎊、本益比 90 萬倍——差 100 倍。"""
    seed_iqe(conn)
    row = provider_table(conn, ["IQE.L"])["rows"][0]
    cells = row["cells"]
    assert row["company_id"] == "co:iqe"
    assert cells["price"]["value"] == pytest.approx(0.271) and cells["price"]["currency"] == "GBP"
    assert cells["price"]["detail"] == {"quote_unit": "GBp", "price_kind": "close"} and cells["price"]["as_of"] == "2026-12-04"
    assert cells["market_cap"]["value"] == pytest.approx(361_277_658, rel=1e-6)
    assert cells["pe_next"]["value"] == pytest.approx(9033.33, rel=1e-4)
    assert cells["drawdown_52w"]["value"] == pytest.approx(27.1 / 63.0 - 1)
    assert cells["drawdown_52w"]["detail"]["high_date"] == "2026-04-21"
    assert row["consensus_context"]["eps"]["fiscal_label"] == "FY2027"
    assert all(one["absence_kind"] is None for one in cells.values())


def test_provider_carries_the_estimate_range_so_breakeven_can_be_told(conn) -> None:
    """取數層把最低與最高估計一起帶上來；IQE.L 的真實區間判成打平附近（2026-12-19）。"""
    seed_iqe(conn)
    conn.execute("UPDATE consensus_estimates SET estimate_low=-0.0029, estimate_high=0.00173 WHERE metric='eps'")
    cells = provider_table(conn, ["IQE.L"])["rows"][0]["cells"]
    assert cells["pe_next"]["absence_kind"] == "method_not_applicable" and "打平附近" in cells["pe_next"]["reason"]


def test_provider_writes_nothing(conn) -> None:
    seed_iqe(conn)
    conn.commit()
    before = conn.total_changes
    provider_table(conn, ["IQE.L", "SIVE.ST", "GHOST"])
    assert conn.total_changes == before


def test_provider_fails_closed_on_identity_and_quote_unit(conn) -> None:
    """名冊解析不到、名冊沒有幣別、報價單位沒登記——現價一律缺席並說是哪一步，不猜（INV-1）。"""
    for ticker in ("GHOST", "ODD", "NOUNIT"):
        add_snapshot(conn, ticker, price=10.0, currency="USD")
    rows = {row["ticker"]: row["cells"] for row in provider_table(conn, ["GHOST", "ODD", "NOUNIT"])["rows"]}
    assert "名冊解析不到" in rows["GHOST"]["price"]["reason"]
    assert "沒登記" in rows["ODD"]["price"]["reason"]
    assert "market_currency" in rows["NOUNIT"]["price"]["reason"]
    for cells in rows.values():
        assert kind(cells["price"]) == "upstream_unavailable"
        assert kind(cells["market_cap"]) == kind(cells["asked_net_income"]) == "upstream_unavailable"


def test_provider_tells_no_row_from_null_column(conn) -> None:
    add_snapshot(conn, "IQE.L", price=None)
    cells = {row["ticker"]: row["cells"] for row in provider_table(conn, ["IQE.L", "SIVE.ST"])["rows"]}
    assert kind(cells["IQE.L"]["price"]) == "provider_missing"      # 有列、那一欄是空的
    assert kind(cells["SIVE.ST"]["price"]) == "not_yet_recorded"    # 根本沒有列
    assert kind(cells["SIVE.ST"]["drawdown_52w"]) == "not_yet_recorded"
    assert kind(cells["SIVE.ST"]["pe_next"]) == "upstream_unavailable"


def test_provider_shell_consensus_row_is_missing_not_zero(conn) -> None:
    """家數 0、估計值 0 的是 provider 的空殼列——當缺值，不是「共識營收 0」（否則會被讀成方法不適用）。"""
    add_snapshot(conn, "IQE.L", price=27.1)
    add_consensus(conn, "IQE.L", "revenue", 0.0, analysts=0)
    add_consensus(conn, "IQE.L", "eps", None)
    cells = provider_table(conn, ["IQE.L"])["rows"][0]["cells"]
    for key in ("ev_to_next_revenue", "asked_net_margin", "pe_next", "asked_vs_consensus"):
        assert kind(cells[key]) == "upstream_unavailable", key
    assert "空殼列" in cells["asked_net_margin"]["reason"]
    assert provider_table(conn, ["IQE.L"])["rows"][0]["consensus_context"] == {}


def test_provider_takes_latest_next_year_row_with_its_own_fiscal_label(conn) -> None:
    """「明年」是相對標籤：取最新一筆 +1y，會計年度、家數、幣別跟著那一列走；0y 不拿來冒充。"""
    add_snapshot(conn, "IQE.L", price=27.1)
    add_consensus(conn, "IQE.L", "revenue", 111.0, snapshot_date="2026-11-01", fiscal="FY2026", end="2026-12-31")
    add_consensus(conn, "IQE.L", "revenue", 160_806_940.0, snapshot_date="2026-12-07", fiscal="FY2027", analysts=3)
    add_consensus(conn, "IQE.L", "revenue", 137_040_810.0, label="0y", fiscal="FY2026", end="2026-12-31")
    add_consensus(conn, "IQE.L", "eps", -0.00895, label="0y", fiscal="FY2026", end="2026-12-31")
    row = provider_table(conn, ["IQE.L"])["rows"][0]
    assert row["cells"]["ev_to_next_revenue"]["detail"]["fiscal_label"] == "FY2027"
    assert row["cells"]["ev_to_next_revenue"]["as_of"] == "2026-12-07"
    assert row["consensus_context"]["revenue"] == {"fiscal_label": "FY2027", "fiscal_period_end": "2027-12-31",
                                                   "analyst_count": 3, "as_of": "2026-12-07", "currency": "GBP"}
    assert kind(row["cells"]["pe_next"]) == "upstream_unavailable"  # 只有 0y 的 EPS——不拿今年的冒充明年


def test_provider_drawdown_window_and_short_history(conn) -> None:
    add_snapshot(conn, "IQE.L", price=27.1)
    add_snapshot(conn, "SIVE.ST", price=12.61, currency="SEK")
    # 一年多以前的更高點不算；窗內最高 63.0
    add_bars(conn, "IQE.L", {"2025-10-01": 99.0, "2025-12-05": 5.02, "2026-04-21": 63.0, "2026-12-04": 27.1})
    add_bars(conn, "SIVE.ST", {"2026-06-17": 101.9, "2026-12-04": 12.61})  # 只有 170 天
    cells = {row["ticker"]: row["cells"] for row in provider_table(conn, ["IQE.L", "SIVE.ST"])["rows"]}
    assert cells["IQE.L"]["drawdown_52w"]["value"] == pytest.approx(27.1 / 63.0 - 1)
    assert cells["IQE.L"]["drawdown_52w"]["detail"]["first_date"] == "2025-12-05"
    assert kind(cells["SIVE.ST"]["drawdown_52w"]) == "insufficient_evidence"
    assert "不滿一年" in cells["SIVE.ST"]["drawdown_52w"]["reason"]


def test_provider_reporting_currency_follows_the_snapshot(conn) -> None:
    """財報幣別跟著快照的 `financial_currency` 走；沒寫就是沒寫——不拿交易幣別補。"""
    add_snapshot(conn, "SIVE.ST", price=12.61, shares=343_867_416, cash=62_700_000.0, debt=181_800_000.0, lease=None,
                 currency=None)
    one = provider_table(conn, ["SIVE.ST"])["rows"][0]["cells"]["net_cash_share"]
    assert kind(one) == "inputs_incompatible" and "沒寫幣別" in one["reason"]


# ---------------------------------------------------------------------------
# 名單與設定
# ---------------------------------------------------------------------------

def test_board_tickers_are_open_plus_held(monkeypatch) -> None:
    import webapp.store as store

    board = {"generated_at": "2026-12-07T06:10:00+08:00", "holdings": {"status": "ok"},
             "groups": {"open": [{"ticker": "SIVE.ST"}, {"ticker": "IQE.L"}], "held": [{"ticker": "COHR"}, {"ticker": "IQE.L"}],
                        "missing": [{"ticker": "NOPE"}], "pass": [{"ticker": "NAH"}]}}
    monkeypatch.setattr(store.StateArtifactStore, "read", lambda self, kind: (board, None))
    tickers, note = provider.board_tickers()
    assert tickers == ["COHR", "IQE.L", "SIVE.ST"]  # 缺 X 與不要不進快篩；重複的只算一次
    assert note["groups"] == {"open": 2, "held": 2} and note["board_generated_at"] == "2026-12-07T06:10:00+08:00"


def test_unreadable_board_is_an_error_not_an_empty_table(monkeypatch, tmp_path) -> None:
    """候選板讀不到＝整張表做不出來，raise；不得回一張 0 檔的表（那會被讀成「沒有候選」）。"""
    with pytest.raises(provider.ThreeLinesSourceError, match="候選板讀不到"):
        provider.board_tickers(tmp_path)
    with pytest.raises(provider.ThreeLinesSourceError):
        provider.screen_table(today=TODAY, registry=REGISTRY, config={"yardstick": YARDSTICK}, state_dir=tmp_path)


def test_tracked_config_loads_and_bad_config_is_refused(tmp_path) -> None:
    config = provider.load_config()
    assert config["schema_version"] == provider.CONFIG_SCHEMA
    assert core.check_yardstick(config["yardstick"]) == (15.0, 25.0)
    assert config["yardstick"]["basis"] == "user_anchor" and config["yardstick"]["review_by"]
    # 週期高峰利潤不亮燈、三個數並排（使用者讀過六張卡後 2026-12-08 選 C）：設定檔與引擎釘同一個字
    assert config["peak_margin_flag"] == {"mode": core.PEAK_MARGIN_MODE, "decided": "2026-12-08"}
    for name, payload in (("wrong_schema.json", {"schema_version": "x", "yardstick": YARDSTICK}),
                          ("point.json", {"schema_version": provider.CONFIG_SCHEMA, "yardstick": {"low": 20, "high": 20}})):
        path = tmp_path / name
        path.write_text(json.dumps(payload), encoding="utf-8")
        with pytest.raises(provider.ThreeLinesSourceError):
            provider.load_config(path)
    with pytest.raises(provider.ThreeLinesSourceError):
        provider.load_config(tmp_path / "missing.json")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def test_cli_screen_prints_the_table_in_both_formats(monkeypatch, capsys) -> None:
    from alpha import cli

    table = core.screen_table([core.screen_row(iqe_inputs(), YARDSTICK)], YARDSTICK, today=TODAY)
    seen = []
    monkeypatch.setattr(provider, "screen_table", lambda tickers=None: seen.append(tickers) or table)
    assert cli.main(["three-lines", "screen", "--format", "json"]) == 0
    assert json.loads(capsys.readouterr().out) == json.loads(json.dumps(table))
    assert cli.main(["three-lines", "screen"]) == 0
    assert capsys.readouterr().out.strip() == core.render_screen(table)
    assert seen == [None, None]  # 不給代號＝交給取數層讀候選板


def test_cli_screen_reports_a_source_error_as_exit_2(monkeypatch, capsys) -> None:
    from alpha import cli

    def boom(tickers=None):
        raise provider.ThreeLinesSourceError("候選板讀不到（candidates: 尚未 materialize）")

    monkeypatch.setattr(provider, "screen_table", boom)
    assert cli.main(["three-lines", "screen"]) == 2
    captured = capsys.readouterr()
    assert captured.out == "" and "候選板讀不到" in captured.err

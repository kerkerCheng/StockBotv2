"""追蹤表三條 lane（Phase 5 Step 5.2；plan §0.4 A1、§3）：live／paper／history 分印、分母分開，各自對主題等權組算超額。

夾具全部離線：trade_log 寫在 tmp、敘事紀錄與主題等權組直接注入、價格由注入的 loader 給（不連 yfinance、不開舊店）。
斷言的是**每一格的數字與缺席種類**，不是函式會動（L13）。
"""
from __future__ import annotations

import importlib.util
import json
import re
import sys
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from alpha.theme_cohort import CohortMember, ThemeCohort, cohort_return, series_return

ROOT = Path(__file__).resolve().parents[1]
TODAY = date(2026, 10, 2)


def _oist():
    spec = importlib.util.spec_from_file_location("oist_lanes", ROOT / "scripts" / "outcome_if_settled_today.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["oist_lanes"] = module
    spec.loader.exec_module(module)
    return module


OIST = _oist()


# ---------------------------------------------------------------------------
# 夾具
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class _State:
    state: str

    @property
    def effective(self) -> str:
        """同 `CandidateState.effective`（2026-11-03：舊的等回落讀成可開）——現行狀態照讀法、錨點照當時的字。"""
        from alpha.narrative.contracts import CANDIDATE_STATES_RETIRED

        return CANDIDATE_STATES_RETIRED.get(self.state, self.state)


@dataclass(frozen=True)
class _Brief:
    """敘事紀錄的最小形狀（`select_brief` 與 paper lane 讀到的欄位）。"""

    brief_id: str
    company_id: str
    created_at: datetime
    record_version: str = "investor-brief/v2"
    retracted: bool = False
    candidate_state: _State | None = field(default=None)
    rides: tuple = ()

    @property
    def created_on(self) -> date:
        return self.created_at.date()


def _at(day: str, hour: int = 5) -> datetime:
    return datetime.fromisoformat(f"{day}T{hour:02d}:46:00+00:00")


BRIEFS = {
    # 先有 v1、再有兩份 v2：錨點是**第一份 v2**（09-29），不是現行那份（10-01）
    "AAA": ([_Brief("ib_a1", "co:aaa", _at("2026-09-15"), record_version="investor-brief/v1"),
             _Brief("ib_a2", "co:aaa", _at("2026-09-29"), candidate_state=_State("priced_wait")),
             _Brief("ib_a3", "co:aaa", _at("2026-10-01"), candidate_state=_State("open"))], []),
    # 只有一份 v2；報價單位是 GBp（便士）
    "GGG.L": ([_Brief("ib_g1", "co:ggg", _at("2026-09-29"), candidate_state=_State("pass"))], []),
    # 只有 v1：不是 paper 列（filter 報告列出理由）
    "OLD": ([_Brief("ib_o1", "co:old", _at("2026-09-10"), record_version="investor-brief/v1")], []),
}

COHORT = ThemeCohort(
    cohort_id="tc_test", theme="測試題材",
    members=(CohortMember("AAA", "co:aaa", "成員"), CohortMember("MEM1", "co:mem1", "成員"),
             CohortMember("MEM2", "co:mem2", "成員")),
    excluded=(), reason="測試", decided_on=date(2026, 9, 30), pq2_ref=1,
    created_at=datetime(2026, 9, 30, tzinfo=timezone.utc))


def _series(start: date, values: list[float]) -> dict[date, float]:
    return {start + timedelta(days=i): v for i, v in enumerate(values)}


#: 09-25 起每天一根。AAA：09-29 收 100 → 10-02 收 120；MEM1：09-29 → 10-02 ＋10%；MEM2：＋0%（10-02 那根是 NaN，要被略過）
PRICES = {
    "AAA": _series(date(2026, 9, 25), [90, 95, 98, 99, 100, 105, 110, 120]),
    "GGG.L": _series(date(2026, 9, 25), [40, 41, 42, 43, 44, 45, 46, 55]),
    "MEM1": _series(date(2026, 9, 25), [10, 10, 10, 10, 10, 10.5, 10.8, 11]),
    "MEM2": {**_series(date(2026, 9, 25), [50, 50, 50, 50, 50, 50, 50]), date(2026, 10, 2): float("nan")},
    "LIVEX": _series(date(2026, 9, 25), [20, 21, 22, 23, 24, 25, 26, 30]),
    "EURX.F": _series(date(2026, 9, 25), [5, 5, 5, 5, 5, 5, 5, 6]),
}
UNITS = {"AAA": "USD", "GGG.L": "GBp", "MEM1": "USD", "MEM2": "USD", "LIVEX": "USD", "EURX.F": "USD"}
QUOTE_UNITS = {"co:aaa": "USD", "co:ggg": "GBp"}
BENCH = {"QQQ": _series(date(2026, 9, 1), [100.0] * 29 + [101.0] * 3),   # 09-29 收 100、09-30 起 101
         "SOXX": _series(date(2026, 9, 1), [200.0] * 32)}
BETA = {"QQQ", "LON:VWRA"}
#: 買得到嗎（盲點修法第 19 條；`identity.execution_access` 的形狀）：夾具兩個市場都買得到、沒有例外——不讀 repo 的 config
ACCESS = {"markets": {"US": {"channel": "IB", "basis": "夾具"}, "L": {"channel": "IB", "basis": "夾具"}}, "exceptions": {}}
NOT_BUYABLE = {"buyable": False, "why": "夾具：不在合資格名單上", "source": "夾具", "checked": "2026-09-01",
               "recheck_by": "2026-12-21"}
HOLDINGS = {"LIVEX": {"company_id": "co:livex", "research_ticker": "LIVEX", "source": "registry_ticker"},
            "BACKX": {"company_id": "co:livex", "research_ticker": "LIVEX", "source": "registry_ticker"},
            "EURX.F": {"company_id": "co:eurx", "research_ticker": "EURX", "source": "registry_ticker"}}
LEADS = {"L1": {"lead_id": "L1", "source": "x:someone", "first_seen": "2026-07-25T09:00:00+00:00",
                "published_at": "2026-07-24", "entities": {"company_ids": ["co:aaa"]}},
         "L0": {"lead_id": "L0", "source": "edgar:AAA", "first_seen": "2026-07-22T15:00:00+00:00",
                "published_at": None, "entities": {"company_ids": ["co:aaa"]}}}

RECEIPT = {"version": "research-receipt/v1", "narrative": "present", "narrative_label": "有現行 v2 敘事",
           "declared": {"brief_id": "ib_live", "candidate_state": {"state": "open"},
                        "answers": {"priced_in": "no", "in_numbers": "yes"}}}
EVENTS = [
    # 1 筆 alpha 有收據（之後被賣出）、1 筆 backfilled、1 筆 beta、1 筆賣出、1 筆幣別對不上
    {"trade_id": "t1", "symbol": "LIVEX", "side": "buy", "broker": "IB", "currency": "USD", "price": 20.0,
     "shares": 10, "executed_at": "2026-09-25T10:00:00-04:00", "research_receipt": RECEIPT},
    {"trade_id": "t2", "symbol": "BACKX", "side": "buy", "broker": "IB", "currency": "USD", "price": 24.0,
     "shares": 5, "executed_at": "2026-09-29T10:00:00-04:00",
     "research_receipt": {"narrative": "backfilled", "backfill_reason": "Sheet 已有、trade_log 沒有"}},
    {"trade_id": "t3", "symbol": "QQQ", "side": "buy", "broker": "IB", "currency": "USD", "price": 600.0,
     "shares": 1, "executed_at": "2026-09-26T10:00:00-04:00"},
    {"trade_id": "t4", "symbol": "LIVEX", "side": "sell", "broker": "IB", "currency": "USD", "price": 26.0,
     "shares": 10, "executed_at": "2026-10-01T10:00:00-04:00"},
    {"trade_id": "t5", "symbol": "EURX.F", "side": "buy", "broker": "IB", "currency": "EUR", "price": 5.0,
     "shares": 100, "executed_at": "2026-09-28T10:00:00+02:00"},
]


def _write_log(tmp_path: Path, events=EVENTS) -> Path:
    path = tmp_path / "trade_log.jsonl"
    path.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in events), encoding="utf-8")
    return path


def _loader(symbol: str, start: date):
    return dict(PRICES.get(symbol) or {}), UNITS.get(symbol)


def _resolve(row):
    return HOLDINGS.get(str(row.get("ticker")), {"company_id": None, "research_ticker": None, "source": None})


def _collect(tmp_path: Path, *, history=None, cohorts=None, events=EVENTS, **overrides):
    kwargs = dict(
        today=TODAY, price_loader=_loader, history_loader=lambda: (history or [], []),
        benchmark_loader=lambda symbols, start, end: {s: BENCH[s] for s in symbols},
        trade_log_path=_write_log(tmp_path, events), briefs=BRIEFS, leads=LEADS,
        cohorts=([COHORT], []) if cohorts is None else cohorts,
        is_beta=lambda s: s in BETA, resolve=_resolve, quote_unit_for=lambda cid, t: QUOTE_UNITS.get(cid),
        access_loader=lambda: ACCESS, reading_kinds_loader=lambda: {})
    kwargs.update(overrides)
    return OIST.collect(**kwargs)


@pytest.fixture()
def collected(tmp_path, monkeypatch):
    # 排程時區固定為台北（`_local_date` 讀排程設定；夾具不讀設定檔）
    import engine_b.event_watch as ew

    monkeypatch.setattr(ew, "_local_timezone", lambda: timezone(timedelta(hours=8)))
    return _collect(tmp_path)


def _row(collected, lane, ticker):
    return next(r for r in collected["lanes"][lane]["rows"] if r["ticker"] == ticker)


# ---------------------------------------------------------------------------
# 主題等權組報酬（追蹤表與計分表共用的那一支）
# ---------------------------------------------------------------------------

def test_cohort_return_excludes_the_row_itself_and_lists_missing_members() -> None:
    """排除本檔（以 company_id 或研究 ticker）；取不到的成員列出、不進平均；一個都取不到回 None 不是 0。

    變異：拿掉排除本檔 → members_total 變 3、平均混進 AAA 自己的 +20%，這條紅。"""
    result = cohort_return(COHORT, start=date(2026, 9, 29), end=date(2026, 10, 2), series=PRICES,
                           exclude_company="co:aaa")
    assert result["excluded"] == ["AAA"] and result["members_total"] == 2 and result["members_used"] == 2
    # MEM1 +10%、MEM2 0%（10-02 是 NaN → 用 10-01 那根）→ 等權 +5%
    assert result["return"] == pytest.approx(0.05)
    nothing = cohort_return(COHORT, start=date(2026, 9, 29), end=date(2026, 10, 2), series={},
                            exclude_ticker="aaa")
    assert nothing["return"] is None and nothing["missing"] == ["MEM1", "MEM2"] and nothing["excluded"] == ["AAA"]


def test_series_return_skips_nan_and_never_looks_ahead() -> None:
    """NaN 收盤不收（yfinance 的未完成 K 棒）；錨點只取那天或之前（INV-6）；起點晚於終點回 None。"""
    assert series_return(PRICES["MEM2"], date(2026, 9, 29), date(2026, 10, 2)) == pytest.approx(0.0)
    assert series_return(PRICES["AAA"], date(2026, 9, 20), date(2026, 10, 2)) is None   # 錨點前沒有收盤
    assert series_return(PRICES["AAA"], date(2026, 10, 2), date(2026, 9, 29)) is None


def test_an_inverted_window_is_none_even_when_both_ends_land_on_the_same_bar() -> None:
    """R2 F3：要求的起點（10-05）晚於終點（10-02），兩端都落在 10-02 那一根——舊的比法只比 K 棒日期，算出 0.0。

    變異：拿掉 `series_return` 的 `start > end` 檢查 → 這裡回 0.0，這條紅。"""
    assert series_return(PRICES["AAA"], date(2026, 10, 5), date(2026, 10, 2)) is None
    assert series_return(PRICES["AAA"], date(2026, 10, 3), date(2026, 10, 4)) == pytest.approx(0.0)   # 窗裡沒交易：真的是 0


def test_membership_is_by_company_id_only_and_every_absence_carries_its_label() -> None:
    """INV-1：ticker 不是 identity——ticker 對得上、company_id 對不上＝不是組員；沒有 company_id＝identity_unresolved（不拿 ticker 猜）。
    每一筆缺席都帶 SSOT 的短標籤（L16：消費端不另寫對照表）。

    變異：`cohort_for_row` 改成 ticker 也算組員 → 第一條紅；拿掉沒有 company_id 的那一支 → 第二條紅。"""
    from alpha.theme_cohort import ROW_COHORT_ABSENCE_LABELS, cohort_for_row

    cohort, absence = cohort_for_row([COHORT], company_id="co:someone_else_named_aaa")
    assert cohort is None and absence["kind"] == "not_in_any_cohort"
    cohort, absence = cohort_for_row([COHORT], company_id=None)
    assert cohort is None and absence["kind"] == "identity_unresolved"
    assert absence["label"] == ROW_COHORT_ABSENCE_LABELS["identity_unresolved"]
    assert cohort_for_row([COHORT], company_id="co:aaa") == (COHORT, None)


# ---------------------------------------------------------------------------
# 三條 lane
# ---------------------------------------------------------------------------

def test_live_lane_takes_alpha_buys_from_the_trade_log_and_counts_beta_separately(collected) -> None:
    live = collected["lanes"]["live"]
    assert [r["trade_id"] for r in live["rows"]] == ["t1", "t5", "t2"]          # 成交時間序，不是報酬序
    assert live["beta_events"] == 1 and live["unmatched_sells"] == [] and live["problems"] == []
    sold = _row(collected, "live", "LIVEX")
    # 有收據：照抄當時宣告，不讀今天的敘事
    assert sold["receipt"] == {"status": "present", "label": "有現行 v2 敘事", "brief_id": "ib_live",
                               "candidate_state": "open", "answers": {"priced_in": "no", "in_numbers": "yes"}}
    # 同 symbol＋broker 的賣出把它結掉：終點是賣出價（20 → 26）
    assert sold["closed"]["trade_id"] == "t4" and sold["realized"] is True
    assert sold["absolute_return"] == pytest.approx(0.30)
    assert sold["anchor_date"] == date(2026, 9, 25) and sold["current_date"] == date(2026, 10, 1)


def test_backfilled_receipt_is_labelled_and_never_borrows_todays_narrative(collected) -> None:
    back = next(r for r in collected["lanes"]["live"]["rows"] if r["trade_id"] == "t2")
    assert back["receipt"]["status"] == "backfilled" and "當時沒有收據" in back["receipt"]["label"]
    assert back["execution_symbol"] == "BACKX" and back["company_id"] == "co:livex"        # 解析走 resolve_holding
    assert back["absence_kind"] == "no_price_series"                                         # BACKX 沒有序列：缺席不是 0


def test_currency_mismatch_is_an_absence_not_a_guessed_fx(collected) -> None:
    """成交 EUR、provider 序列是 USD → `currency_mismatch`，不猜匯率、不進聚合。

    變異：拿掉幣別比對 → 這列會算出 +20%，這條紅。"""
    row = next(r for r in collected["lanes"]["live"]["rows"] if r["trade_id"] == "t5")
    assert row["absence_kind"] == "currency_mismatch" and row.get("absolute_return") is None
    summary = OIST.lane_summary(collected["lanes"]["live"]["rows"], lane="live")
    assert summary["n"] == 3 and summary["measured"] == 1


def test_paper_lane_anchors_on_the_first_v2_not_the_current_one(collected) -> None:
    rows = collected["lanes"]["paper"]["rows"]
    assert [r["ticker"] for r in rows] == ["AAA", "GGG.L"]
    report = collected["lanes"]["paper"]["filter"]
    assert report == {"input": 3, "accepted": 2,
                      "filtered": {"no_v2": ["OLD"], "ledger_unreadable": [], "not_buyable": []},
                      "access": {"computed": True, "problem": None, "why": {}, "expired": [], "unregistered": []},
                      "readings": {"computed": True, "problem": None}}
    aaa = _row(collected, "paper", "AAA")
    assert (aaa["brief_id"], aaa["anchor_date"], aaa["anchor_state"]) == ("ib_a2", date(2026, 9, 29), "priced_wait")
    assert (aaa["current_brief_id"], aaa["current_state"], aaa["v2_records"]) == ("ib_a3", "open", 2)
    assert aaa["earliest_v1"].startswith("2026-09-15")
    # 錨點＝09-29 收盤 100；終點＝10-02 收盤 120
    assert (aaa["anchor_raw"], aaa["current_raw"], aaa["absolute_return"]) == (100, 120, pytest.approx(0.20))
    # 首次點名它的 lead：first_seen 最早那則（edgar 07-22 早於 x 07-25）
    assert aaa["first_named_by"]["source"] == "edgar:AAA" and aaa["first_named_absence"] is None


def test_paper_lane_drops_what_the_user_cannot_buy_and_names_it(tmp_path) -> None:
    """盲點修法第 19 條（registration 2026-11-03）：買不到的不是 paper 列——過濾報告列名、附理由，追蹤表那一行印出來。

    變異：拿掉 `buyable is False` 那一支 → GGG.L 還在 rows，第一條紅；不記理由 → why 紅；render 不印買不到 → 最後一條紅。"""
    collected = _collect(tmp_path, access_loader=lambda: {**ACCESS, "exceptions": {"GGG.L": NOT_BUYABLE}})
    paper = collected["lanes"]["paper"]
    assert [r["ticker"] for r in paper["rows"]] == ["AAA"]
    report = paper["filter"]
    assert report["accepted"] == 1 and report["filtered"]["not_buyable"] == ["GGG.L"]
    assert report["access"]["why"] == {"GGG.L": "夾具：不在合資格名單上"}
    assert OIST.lane_summary(paper["rows"], lane="paper")["n"] == 1
    line = next(x for x in OIST.render_lanes(collected) if x.startswith("- 敘事 ledger"))
    assert "進 lane 1" in line and "買不到 1（GGG.L）" in line and "⚠" not in line


def test_expired_exception_and_unregistered_market_stay_in_the_lane_but_are_named(tmp_path) -> None:
    """例外過了重查日＝照市場規則算回來、列名要人重查（重問，不是丟；INV-2）；市場不在表上＝不知道，照收、列名（不猜）。

    變異：過期照樣排除 → GGG.L 不在 rows，第一段紅；不列過期 → expired 紅；市場沒登記當成買得到不列名 → unregistered 紅。"""
    stale = {**NOT_BUYABLE, "checked": "2026-08-01", "recheck_by": "2026-10-01"}       # TODAY＝10-02，過了一天
    collected = _collect(tmp_path, access_loader=lambda: {**ACCESS, "exceptions": {"GGG.L": stale}})
    report = collected["lanes"]["paper"]["filter"]
    assert [r["ticker"] for r in collected["lanes"]["paper"]["rows"]] == ["AAA", "GGG.L"]
    assert report["filtered"]["not_buyable"] == [] and report["access"]["expired"] == ["GGG.L"]
    line = next(x for x in OIST.render_lanes(collected) if x.startswith("- 敘事 ledger"))
    assert "例外過了重查日 1" in line and "GGG.L" in line
    on_the_day = {**NOT_BUYABLE, "recheck_by": "2026-10-02"}                              # 重查日當天仍有效
    same_day = _collect(tmp_path, access_loader=lambda: {**ACCESS, "exceptions": {"GGG.L": on_the_day}})
    assert same_day["lanes"]["paper"]["filter"]["filtered"]["not_buyable"] == ["GGG.L"]
    only_us = _collect(tmp_path, access_loader=lambda: {"markets": {"US": ACCESS["markets"]["US"]}, "exceptions": {}})
    report = only_us["lanes"]["paper"]["filter"]
    assert report["accepted"] == 2 and report["access"]["unregistered"] == ["GGG.L"]


def test_unreadable_access_config_is_not_computed_not_all_buyable(tmp_path) -> None:
    """config 讀壞只讓這一格沒算：paper 照舊全收、整條 lane 不缺席，過濾行寫明「沒算」（L12：沒算 ≠ 都買得到）。

    變異：讀壞時整條 lane 缺席 → absence 紅；computed 照寫 True → 第二條紅；render 不提 → 最後一條紅。"""
    def broken():
        raise ValueError("壞掉的 config")

    collected = _collect(tmp_path, access_loader=broken)
    paper = collected["lanes"]["paper"]
    assert paper["absence"] is None and [r["ticker"] for r in paper["rows"]] == ["AAA", "GGG.L"]
    assert paper["filter"]["access"]["computed"] is False and "壞掉的 config" in paper["filter"]["access"]["problem"]
    line = next(x for x in OIST.render_lanes(collected) if x.startswith("- 敘事 ledger"))
    assert "買得到嗎沒算" in line and "不是都買得到" in line


def test_the_paper_lane_is_also_summarised_by_current_state(collected) -> None:
    """批次二 E15（7.5 前置）：撤回的敘事仍以舊錨點留在 paper 聚合裡——依現行狀態各算一次；各組 n 加總＝paper 列數，既有鍵不變。"""
    rows = collected["lanes"]["paper"]["rows"]
    summary = OIST.lane_summary(rows, lane="paper")
    groups = summary["by_current_state"]
    assert sum(g["n"] for g in groups.values()) == len(rows) == summary["n"]
    assert groups["open"]["n"] == 1 and groups["open"]["aggregate"]["absolute"] == pytest.approx(0.20)
    assert "by_current_state" not in OIST.lane_summary(collected["lanes"]["live"]["rows"], lane="live")
    lines = OIST.render_lanes(collected)
    assert any(line.startswith("  - 現行狀態 open：1 列") for line in lines)


def test_the_paper_lane_is_also_summarised_by_anchor_state_with_a_small_sample_flag(collected) -> None:
    """盲點修法 §2 第 9 條（審查 measurement-2）：錨點那天的狀態另分一次——「照系統當時說的做會怎樣」；各組 n 加總＝paper 列數，
    n 不到 6 帶小樣本旗、只印不判。live／history 不分。"""
    rows = collected["lanes"]["paper"]["rows"]
    groups = OIST.lane_summary(rows, lane="paper")["by_anchor_state"]
    assert sum(g["n"] for g in groups.values()) == len(rows)
    assert set(groups) == {str(r.get("anchor_state") or "unknown") for r in rows}
    assert all(g["small_sample"] for g in groups.values())                      # 夾具每組都不到 6 列
    assert "by_anchor_state" not in OIST.lane_summary(collected["lanes"]["live"]["rows"], lane="live")
    lines = OIST.render_lanes(collected)
    assert any(x.startswith("  - 錨點那天的狀態 ") and x.endswith("🟠 小樣本（只印不判）") for x in lines)


def test_by_state_flags_small_groups_and_names_rows_without_the_field() -> None:
    rows = [{"anchor_state": "open", "absolute_return": 0.1}] * OIST.SMALL_SAMPLE_N + [{"absolute_return": 0.2}]
    groups = OIST._by_state(rows, key="anchor_state", missing="unknown", lane="paper")
    assert groups["open"]["n"] == OIST.SMALL_SAMPLE_N and groups["open"]["small_sample"] is False
    assert groups["unknown"]["n"] == 1 and groups["unknown"]["small_sample"] is True


def test_drawdown_counts_deep_rows_and_names_unread_disproof_states() -> None:
    """盲點修法 §2 第 10 條①（審查 strategy-4：反證找上贏家、輸家沉默）：自錨點跌 ≥30% 的列、其中名下反證曾被判觸及幾列；
    反證狀態讀不到的另計，不當成沒觸及（INV-3）。"""
    rows = [{"ticker": "A", "absolute_return": -0.35, "disproof_touched": True},
            {"ticker": "B", "absolute_return": -0.30, "disproof_touched": False},     # 恰在線上：算
            {"ticker": "C", "absolute_return": -0.50, "disproof_touched": None},      # 反證狀態讀不到
            {"ticker": "D", "absolute_return": -0.29, "disproof_touched": True},      # 沒跌到線
            {"ticker": "E", "absolute_return": None, "disproof_touched": True}]       # 量不到報酬
    assert OIST.drawdown_count(rows) == {"deep": 3, "touched": 1, "unknown": 1, "tickers": ["A", "B", "C"]}


def test_disproof_touched_reads_every_versions_rides_and_never_counts_a_confirm() -> None:
    """「曾」要認舊版騎過的讀圖（真資料：registry 僅有的 2 筆觸及都在 AXTI 換版前騎的讀圖上）；加碼條件觸及不是反證；
    ledger 有壞行、沒有 co:*、registry 或 lifecycle 讀不到 → None。"""
    from types import SimpleNamespace as NS

    from engine_b import event_watch as ew

    yes = {"touches": "yes"}
    watches = [{"watch_id": "w1", "source_ref": "reading:sr_old#4", "disproof_ref": "reading:sr_old#4", "judgment": yes},
               {"watch_id": "w2", "source_ref": "brief:ib_y#c1", "disproof_ref": "brief:ib_y#c1",
                "condition_role": ew.CONFIRM_ROLE, "judgment": yes}]
    briefs = {"X": ([NS(brief_id="ib_old", company_id="co:x", rides=(NS(reading_id="sr_old"),), disproof=()),
                     NS(brief_id="ib_new", company_id="co:x", rides=(NS(reading_id="sr_new"),), disproof=())], []),
              "Y": ([NS(brief_id="ib_y", company_id="co:y", rides=(), disproof=())], []),
              "Z": ([NS(brief_id="ib_z", company_id="co:z", rides=(), disproof=())], ["第 3 行壞了"])}

    def rows():
        return [{"ticker": t, "company_id": c} for t, c in (("X", "co:x"), ("Y", "co:y"), ("Z", "co:z"), ("Q", None))]

    marked = rows()
    OIST._apply_disproof_touched([marked], briefs=briefs, watches=watches, lifecycle={})
    assert [r["disproof_touched"] for r in marked] == [True, False, None, None]
    for kwargs in ({"watches": None, "lifecycle": {}}, {"watches": watches, "lifecycle": None}):
        unread = rows()
        OIST._apply_disproof_touched([unread], briefs=briefs, **kwargs)
        assert all(r["disproof_touched"] is None for r in unread)


def test_watchlist_benchmark_matches_the_registration_table_row_by_row() -> None:
    """第二基準的名單 SSOT 是 registration §5.2 那張表（T0 列、看任何價格之前列的 43 檔）；程式常數逐列對得上，之後追加的不併入。"""
    text = (ROOT / "docs" / "reports" / "phase7" / "registration.md").read_text(encoding="utf-8")
    section = text.split("### 5.2 AI 基礎設施觀察名單", 1)[1].split("### 5.3", 1)[0]
    tickers = [line.split("|")[2].strip() for line in section.splitlines() if re.match(r"^\| \d+ \|", line)]
    assert len(tickers) == 43 and tuple(tickers) == OIST.WATCHLIST_BENCHMARK


def test_second_benchmark_is_printed_beside_the_cohort_excess_and_excludes_the_row_itself(tmp_path, monkeypatch) -> None:
    """registration 2026-11-03「量測追加三條」②：每列同一個窗、對 §5.2 觀察名單等權（排除本檔）的超額，lane 摘要與報告並印；
    名單 T0 → 今天一行，取不到價的成員逐檔列出（INV-3）。"""
    import engine_b.event_watch as ew

    monkeypatch.setattr(ew, "_local_timezone", lambda: timezone(timedelta(hours=8)))
    monkeypatch.setattr(OIST, "WATCHLIST_BENCHMARK", ("AAA", "MEM1", "MEM2", "WLX"))
    monkeypatch.setattr(OIST, "WATCHLIST_T0", date(2026, 9, 29))
    calls: list[str] = []

    def counting(symbol: str, start: date):
        calls.append(symbol)
        return _loader(symbol, start)

    out = _collect(tmp_path, price_loader=counting)
    assert "WLX" in calls and "WLX" in out["price_budget"]["unpriced"]   # 名單每一檔都去抓；抓不到照列
    row = _row(out, "paper", "AAA")                          # 09-29 → 10-02 ＋20%；名單排除本檔：MEM1 ＋10%、MEM2 0%、WLX 沒價
    assert row["watchlist_return"] == pytest.approx(0.05) and row["excess_watchlist"] == pytest.approx(0.15)
    summary = OIST.lane_summary(out["lanes"]["paper"]["rows"], lane="paper")
    assert summary["watchlist_excess"]["n"] == sum(1 for r in out["lanes"]["paper"]["rows"] if "excess_watchlist" in r)
    whole = out["watchlist_benchmark"]                        # 不排除任何一檔：AAA ＋20%、MEM1 ＋10%、MEM2 0%
    assert whole["return"] == pytest.approx(0.10) and whole["members_used"] == 3 and whole["missing"] == ["WLX"]
    text = "\n".join(OIST.render_lanes(out))
    assert "第二基準 §5.2 觀察名單等權" in text and "取不到價：WLX" in text
    assert "  - 對 §5.2 觀察名單等權超額（第二基準，只並印）：" in text


def test_every_lane_prints_its_drawdown_line(collected) -> None:
    summary = OIST.lane_summary(collected["lanes"]["paper"]["rows"], lane="paper")
    assert set(summary["drawdown"]) == {"deep", "touched", "unknown", "tickers"}
    lines = OIST.render_lanes(collected)
    assert sum(1 for x in lines if x.startswith("- 自錨點跌 ≥30%：")) == sum(
        1 for lane in OIST.LANE_KEYS if collected["lanes"][lane]["rows"])


def test_quote_unit_is_settled_on_both_ends_gbp_pence_is_not_pounds(collected) -> None:
    ggg = _row(collected, "paper", "GGG.L")
    assert ggg["anchor_ccy"] == "GBP" and ggg["anchor_price"] == pytest.approx(0.44)   # 44 便士 → 0.44 英鎊
    assert ggg["absolute_return"] == pytest.approx(55 / 44 - 1)
    assert ggg["first_named_absence"] == "no_lead_named"


def test_each_row_compares_only_with_its_own_cohort_and_non_members_are_named(collected) -> None:
    """多主題等權組 S1（選項 A）：組員跟自己的組比（排除本檔）；不是組員的列印 `not_in_any_cohort`，不借別的題材的組。

    變異：把 `cohort_for_row` 改回「只有一組就每列都比」→ LIVEX 會有對組超額（三家都比），這條紅。"""
    aaa = _row(collected, "paper", "AAA")
    assert aaa["theme_cohort"]["members_total"] == 2 and aaa["theme_cohort_return"] == pytest.approx(0.05)
    assert aaa["theme_cohort"]["cohort_id"] == "tc_test"
    assert aaa["excess_theme_cohort"] == pytest.approx(0.20 - 0.05)
    assert aaa["excess_QQQ"] == pytest.approx(0.20 - 0.01)
    live_row = _row(collected, "live", "LIVEX")
    assert live_row["theme_cohort_absence"]["kind"] == "not_in_any_cohort"
    assert "excess_theme_cohort" not in live_row and "theme_cohort" not in live_row
    assert live_row["excess_QQQ"] is not None                                # QQQ／SOXX 的超額照印
    info = collected["theme_cohort"]
    assert info["mode"] == "per_row" and info["absence"] is None
    assert [(c["cohort_id"], c["decided_on"], c["missing_members"]) for c in info["cohorts"]] == [
        ("tc_test", "2026-09-30", [])]
    live = OIST.lanes_payload(collected)["live"]["theme_cohort_excess"]
    assert live["absent"] == {"not_in_any_cohort": ["LIVEX"]} and live["n"] == 0   # 缺席逐檔列名（INV-3）
    rendered = "\n".join(OIST.render_lanes(collected))
    assert "對組超額缺席 1 列（不是任何組的組員；not_in_any_cohort）：LIVEX" in rendered
    assert "缺席（不是任何組的組員）" in rendered                    # markdown 逐列那一格也印標籤，不印種類字串（R2 複審 non-blocking）


COHORT_COOLING = ThemeCohort(
    cohort_id="tc_cool", theme="散熱",
    members=(CohortMember("GGG.L", "co:ggg", "成員"), CohortMember("MEM3", "co:mem3", "成員")),
    excluded=(), reason="測試", decided_on=date(2026, 10, 1), pq2_ref=2,
    created_at=datetime(2026, 10, 1, tzinfo=timezone.utc))


def test_a_second_cohort_leaves_the_first_cohorts_rows_untouched(tmp_path, collected) -> None:
    """驗收①：加第二組之後，第一組的組員列逐列相同；第二組的組員用自己的組；兩組都不是的照舊缺席。

    變異：讓每一列都拿「第一組」比 → GGG.L 會變成對光通訊組的超額，這條紅。"""
    prices = {**PRICES, "MEM3": _series(date(2026, 9, 25), [8, 8, 8, 8, 8, 8.4, 8.8, 8.8])}   # 09-29 → 10-02 ＋10%
    both = _collect(tmp_path, cohorts=([COHORT, COHORT_COOLING], []),
                    price_loader=lambda symbol, start: (dict(prices.get(symbol) or {}), UNITS.get(symbol, "USD")))
    before, after = _row(collected, "paper", "AAA"), _row(both, "paper", "AAA")
    assert after["excess_theme_cohort"] == pytest.approx(before["excess_theme_cohort"])
    assert after["theme_cohort"] == before["theme_cohort"]
    ggg = _row(both, "paper", "GGG.L")
    assert ggg["theme_cohort"]["cohort_id"] == "tc_cool" and ggg["theme_cohort"]["excluded"] == ["GGG.L"]
    assert ggg["excess_theme_cohort"] == pytest.approx((55 / 44 - 1) - 0.10)
    assert "excess_theme_cohort" not in _row(collected, "paper", "GGG.L")     # 只有一組時它不是組員
    assert _row(both, "live", "LIVEX")["theme_cohort_absence"]["kind"] == "not_in_any_cohort"
    assert [c["cohort_id"] for c in both["theme_cohort"]["cohorts"]] == ["tc_test", "tc_cool"]


def test_lanes_keep_separate_denominators(tmp_path, monkeypatch) -> None:
    """三條 lane 各算各的：history 的等權與三量只看 history 的列。

    變異：把 paper 的列併進 history 的分母 → history 的 n 與等權都變，這條紅。"""
    import engine_b.event_watch as ew

    monkeypatch.setattr(ew, "_local_timezone", lambda: timezone(timedelta(hours=8)))
    history = [{"ticker": "HIST", "company_id": "co:hist", "anchor_date": date(2026, 8, 1),
                "current_date": date(2026, 10, 2), "absolute_return": -0.10, "peak_return": 0.05, "note": []}]
    collected = _collect(tmp_path, history=history)
    payload = OIST.lanes_payload(collected)
    assert payload["history"]["n"] == 1 and payload["history"]["aggregate"]["absolute"] == pytest.approx(-0.10)
    assert payload["paper"]["n"] == 2 and payload["paper"]["aggregate"]["absolute"] == pytest.approx(
        (0.20 + 55 / 44 - 1) / 2)
    assert payload["live"]["measured"] == 1
    assert payload["paper"]["measurement_start"] == "2026-09-29"
    # 錨點偏差跟著 lane 走：history 那句「錨點是入圖日」不得出現在 paper／live
    assert "入圖日" in payload["history"]["power_law"]["known_biases"][-1]
    assert "寫下判斷那天" in payload["paper"]["power_law"]["known_biases"][-1]
    assert "真實成交價" in payload["live"]["power_law"]["known_biases"][-1]


def test_missing_cohort_is_not_yet_recorded_and_excess_stays_absent(tmp_path, collected) -> None:
    empty = _collect(tmp_path, cohorts=([], []))
    assert empty["theme_cohort"]["absence"]["kind"] == "not_yet_recorded"
    assert all("excess_theme_cohort" not in r for r in empty["lanes"]["paper"]["rows"])
    assert {r["theme_cohort_absence"]["kind"] for r in empty["lanes"]["paper"]["rows"]} == {"not_yet_recorded"}


def _lane_balance(collected) -> dict:
    """每條 lane：有對組超額的列數＋各種缺席的列數，對分母（量得到報酬的列數）。"""
    out = {}
    for lane, summary in OIST.lanes_payload(collected).items():
        ex = summary["theme_cohort_excess"]
        out[lane] = (ex["n"] + sum(len(v) for v in ex["absent"].values()), ex["of"])
    return out


def test_every_measured_row_is_either_compared_or_named_absent(tmp_path, collected) -> None:
    """R2 C2：量得到報酬的列，不是有對組超額、就是具名缺席——每條 lane「有值＋缺席＝分母」。
    事發：組員 300308.SZ 的組員們都取不到價，它既不在 n、也不在缺席名單（paper 12＋45＝57，分母 58）。

    變異：拿掉 `theme_cohort_unpriced` 那一支 → 下面那一組的 lane 對不起來，這條紅。"""
    assert all(have == of for have, of in _lane_balance(collected).values())
    lonely = ThemeCohort(cohort_id="tc_lonely", theme="只有一個有價的組員",
                         members=(CohortMember("AAA", "co:aaa", "成員"), CohortMember("NOPX", "co:nopx", "成員")),
                         excluded=(), reason="測試", decided_on=date(2026, 9, 30), pq2_ref=4,
                         created_at=datetime(2026, 9, 30, tzinfo=timezone.utc))
    unpriced = _collect(tmp_path, cohorts=([lonely], []))
    aaa = _row(unpriced, "paper", "AAA")
    assert aaa["theme_cohort_absence"]["kind"] == "theme_cohort_unpriced" and "NOPX" in aaa["theme_cohort_absence"]["reason"]
    assert aaa["theme_cohort_absence"]["label"] == "組員都取不到價" and "excess_theme_cohort" not in aaa
    assert all(have == of for have, of in _lane_balance(unpriced).values())
    paper = OIST.lanes_payload(unpriced)["paper"]["theme_cohort_excess"]
    assert paper["absent"]["theme_cohort_unpriced"] == ["AAA"]
    assert paper["absent_labels"]["theme_cohort_unpriced"] == "組員都取不到價"


def test_a_narrative_written_after_the_last_close_is_not_yet_measurable_not_zero(tmp_path, monkeypatch) -> None:
    """R2 F3：敘事寫在最後一根收盤之後（錨點 10-03、序列停在 10-02）→ `no_close_since_anchor`，不是 0.0，也不進聚合；
    live 的對稱面：成交在最後一根收盤之後，同樣缺席。

    變異：拿掉 `_price_paper_row`（或 `_price_live_row`）那道檢查 → 那一列會算出報酬，這條紅。"""
    import engine_b.event_watch as ew

    monkeypatch.setattr(ew, "_local_timezone", lambda: timezone(timedelta(hours=8)))
    briefs = {**BRIEFS, "LATE": ([_Brief("ib_l1", "co:late", _at("2026-10-02", 22), candidate_state=_State("open"))], [])}
    prices = {**PRICES, "LATE": _series(date(2026, 9, 25), [10, 10, 10, 10, 10, 10, 10, 11])}
    events = EVENTS + [{"trade_id": "t6", "symbol": "LIVEX", "side": "buy", "broker": "IB", "currency": "USD",
                        "price": 31.0, "shares": 1, "executed_at": "2026-10-03T10:00:00-04:00", "research_receipt": RECEIPT}]
    late = _collect(tmp_path, briefs=briefs, events=events, today=date(2026, 10, 3),
                    price_loader=lambda symbol, start: (dict(prices.get(symbol) or {}), UNITS.get(symbol, "USD")))
    row = _row(late, "paper", "LATE")
    assert row["absence_kind"] == "no_close_since_anchor" and row.get("absolute_return") is None
    assert "還量不到" in row["note"][-1]
    t6 = next(r for r in late["lanes"]["live"]["rows"] if r["trade_id"] == "t6")
    assert t6["absence_kind"] == "no_close_since_anchor" and t6.get("absolute_return") is None
    summary = OIST.lane_summary(late["lanes"]["paper"]["rows"], lane="paper")
    assert summary["measured"] == 2 and summary["n"] == 3                  # LATE 在列，但不在「量得到報酬」的分母裡
    assert all(have == of for have, of in _lane_balance(late).values())


def test_a_member_of_two_cohorts_is_ambiguous_not_guessed(tmp_path, collected) -> None:
    """同一家公司同時是兩組的組員 → 那一列 `ambiguous_membership`（列出兩組 id），不猜；其他列不受影響。"""
    other = ThemeCohort(cohort_id="tc_other", theme="另一個題材",
                        members=(CohortMember("AAA", "co:aaa", "成員"), CohortMember("MEM2", "co:mem2", "成員")),
                        excluded=(), reason="測試", decided_on=date(2026, 9, 30), pq2_ref=3,
                        created_at=datetime(2026, 9, 30, tzinfo=timezone.utc))
    two = _collect(tmp_path, cohorts=([COHORT, other], []))
    aaa = _row(two, "paper", "AAA")
    assert aaa["theme_cohort_absence"]["kind"] == "ambiguous_membership"
    assert aaa["theme_cohort_absence"]["cohort_ids"] == ["tc_test", "tc_other"] and "excess_theme_cohort" not in aaa
    assert two["theme_cohort"]["absence"] is None


def test_unreadable_ledger_is_upstream_unavailable_on_every_row_not_not_in_any_cohort(tmp_path) -> None:
    """組 ledger 讀不到＝上游缺席：每一列照抄 `upstream_unavailable`，**不得**變成「不是組員」（L12：兩種沒有不同形）。"""
    class _Broken(tuple):
        def __getitem__(self, index):
            raise OSError("ledger unreadable")

    broken = _collect(tmp_path, cohorts=_Broken())
    assert broken["theme_cohort"]["absence"]["kind"] == "upstream_unavailable"
    assert {r["theme_cohort_absence"]["kind"] for r in broken["lanes"]["paper"]["rows"]} == {"upstream_unavailable"}


def test_every_wanted_symbol_is_priced_even_past_the_old_cap(tmp_path) -> None:
    """2026-10-29 使用者「抓價還有上限？這邊修掉吧」：原本 60 檔上限照代號截後段（美、歐掛牌先被截；F8）。
    比舊上限多的 paper 列也要每一檔都去抓——上限回來（或任何截斷）這條會紅。"""
    many = {**BRIEFS, **{f"T{i:02d}": ([_Brief(f"ib_t{i}", f"co:t{i}", _at("2026-09-29"), candidate_state=_State("pass"))], [])
                         for i in range(70)}}
    calls: list[str] = []

    def counting(symbol: str, start: date):
        calls.append(symbol)
        return _loader(symbol, start)

    out = _collect(tmp_path, briefs=many, price_loader=counting)
    budget = out["price_budget"]
    assert {f"T{i:02d}" for i in range(70)} <= set(calls)
    assert budget["requested"] == budget["fetched"] == len(calls) + 2               # ＋2 個基準（另一條路徑抓）
    assert "truncated" not in budget and "cap" not in budget
    assert not any(r.get("absence_kind") == "truncated" for r in out["lanes"]["paper"]["rows"])


def test_symbols_without_a_series_are_listed_not_silently_dropped(tmp_path, collected) -> None:
    """抓不到序列的逐檔列在 `price_budget.unpriced`（限流時 yfinance 只回空、不 raise——檔數一天突然變多就是取價出事）；
    那幾列各自是 no_price_series 缺席，不是 0（INV-3）。"""
    many = {**BRIEFS, "NOPX": ([_Brief("ib_n1", "co:nopx", _at("2026-09-29"), candidate_state=_State("pass"))], [])}
    out = _collect(tmp_path, briefs=many)

    def unpriced(o):                                     # 夾具不替第二基準的觀察名單給價（那 43 檔照樣被列進 unpriced）
        return [s for s in o["price_budget"]["unpriced"] if s not in OIST.WATCHLIST_BENCHMARK]

    assert unpriced(collected) == ["BACKX"]                                       # 夾具裡 BACKX（回填的成交代號）本來就沒有序列
    assert unpriced(out) == ["BACKX", "NOPX"]
    assert _row(out, "paper", "NOPX")["absence_kind"] == "no_price_series"


def test_rate_limited_symbols_are_counted_apart_from_missing_ones(tmp_path, monkeypatch) -> None:
    """被限流（YFRateLimitError）與「provider 沒有這檔」分開數：前者明天重抓會回來，後者不會（L12）。
    9D.7 起連外的只剩觀察名單裡本機沒有的成員——限流只會落在它們身上（夾具的本機沒有觀察名單，CRDO 走連外）。"""
    def fake(symbol, start, *, states=None, failures=None):
        if symbol == "CRDO":
            failures["CRDO"] = "YFRateLimitError"
            return {}, None
        return _loader(symbol, start)

    monkeypatch.setattr(OIST, "_provider_close_series", fake)
    out = _collect(tmp_path, price_loader=None, local_loader=_loader)
    budget = out["price_budget"]
    assert budget["rate_limited"] == ["CRDO"] and set(budget["unpriced"]) - set(OIST.WATCHLIST_BENCHMARK) == {"BACKX"}
    assert "被限流 1 檔" in "\n".join(OIST.render_lanes(out))


#: lane 與主題組的夾具代號（本機 `_loader` 有的、加上回填的成交代號 BACKX）——這幾檔一檔都不得連外
LANE_AND_COHORT = {"AAA", "GGG.L", "MEM1", "MEM2", "LIVEX", "EURX.F", "BACKX"}


def _recording_online(monkeypatch, *, prices=None):
    calls: list[str] = []

    def fake(symbol, start, *, states=None, failures=None):
        calls.append(symbol)
        return (dict((prices or {}).get(symbol) or {}), "USD")

    monkeypatch.setattr(OIST, "_provider_close_series", fake)
    return calls


def test_lanes_and_cohort_members_read_the_local_bars_and_never_go_online(tmp_path, monkeypatch) -> None:
    """Phase 9D Step 9D.7（9C 結案 §4 第 3 條）：成績單的三條 lane 與主題等權組讀本機日線；連外的只剩 §5.2 觀察名單裡
    本機沒有的成員（兩個基準另一條路徑）。報酬與對組超額跟「整段注入同一份價」算出來的一樣——換的是來源，不是算法。"""
    calls = _recording_online(monkeypatch)
    local = _collect(tmp_path, price_loader=None, local_loader=_loader)
    assert calls and set(calls) <= set(OIST.WATCHLIST_BENCHMARK) and not set(calls) & LANE_AND_COHORT
    assert local["price_budget"]["online"] == ["QQQ", "SOXX", *calls]
    injected = _collect(tmp_path)
    for lane, ticker in (("paper", "AAA"), ("paper", "GGG.L")):
        a, b = _row(local, lane, ticker), _row(injected, lane, ticker)
        for key in ("absolute_return", "excess_theme_cohort", "current_date", "absence_kind"):
            assert a.get(key) == b.get(key), (ticker, key)
    assert [r.get("absolute_return") for r in local["lanes"]["live"]["rows"]] == \
        [r.get("absolute_return") for r in injected["lanes"]["live"]["rows"]]


def test_a_lane_symbol_the_local_bars_do_not_have_is_absent_not_fetched(tmp_path, monkeypatch) -> None:
    """本機沒有的 lane 代號照缺席、逐檔列——**不連外補**（連外那支這裡什麼都抓得到，一補就會有報酬）；本機讀取出錯的另外數。"""
    many = {**BRIEFS, "NOPX": ([_Brief("ib_n1", "co:nopx", _at("2026-09-29"), candidate_state=_State("pass"))], [])}
    calls = _recording_online(monkeypatch, prices={"NOPX": PRICES["AAA"], "MEM1": PRICES["MEM1"]})

    def local(symbol, start):
        if symbol == "MEM1":
            raise OSError("夾具：本機讀不到")
        return _loader(symbol, start)

    out = _collect(tmp_path, briefs=many, price_loader=None, local_loader=local)
    assert "NOPX" not in calls and "MEM1" not in calls
    assert _row(out, "paper", "NOPX")["absence_kind"] == "no_price_series"
    assert "本機日線沒有" in _row(out, "paper", "NOPX")["note"][-1]
    budget = out["price_budget"]
    assert {"NOPX", "MEM1"} <= set(budget["unpriced"]) and budget["local_unreadable"] == ["MEM1"]


def test_local_close_series_reads_the_adjusted_close_from_start_to_as_of() -> None:
    """本機那一段：還原收盤（與 yfinance `history()` 預設同一種口徑）、≥ start、≤ as_of；沒有還原收盤的列不收；單位照名冊存的。"""
    import sqlite3

    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE price_history (ticker TEXT, bar_date TEXT, close_raw REAL, close_adjusted REAL, "
                 "quote_unit TEXT, settlement_currency TEXT)")
    conn.executemany("INSERT INTO price_history VALUES (?,?,?,?,?,?)", [
        ("GGG.L", "2026-09-24", 41.0, 40.0, "GBp", "GBP"),      # 早於 start
        ("GGG.L", "2026-09-25", 46.0, 45.0, "GBp", "GBP"),
        ("GGG.L", "2026-09-26", 47.0, None, "GBp", "GBP"),      # 沒有還原收盤
        ("GGG.L", "2026-09-29", 48.0, 47.5, "GBp", "GBP"),
        ("GGG.L", "2026-10-03", 50.0, 49.0, "GBp", "GBP"),      # 晚於 as_of
    ])
    series, unit = OIST._local_close_series("GGG.L", date(2026, 9, 25), conn=conn, as_of=date(2026, 10, 2))
    assert series == {date(2026, 9, 25): 45.0, date(2026, 9, 29): 47.5} and unit == "GBp"
    assert OIST._local_close_series("NOPE", date(2026, 9, 25), conn=conn, as_of=date(2026, 10, 2)) == ({}, None)


def test_the_history_lane_no_longer_fetches_one_ticker_at_a_time() -> None:
    """history lane 的取價改讀本機日線：那一段不再有逐檔連外的呼叫（原 `_provider_series` 已刪）。"""
    import inspect

    body = inspect.getsource(OIST._history_rows)
    assert "_local_close_series" in body
    for forbidden in ("yfinance", "yf.", "_provider_close_series", "_provider_series("):
        assert forbidden not in body, forbidden


def test_the_default_loader_records_the_exception_kind(monkeypatch) -> None:
    import types

    class YFRateLimitError(Exception):
        pass

    class _Ticker:
        def __init__(self, symbol):
            self.symbol = symbol

        def history(self, **kwargs):
            raise YFRateLimitError("Too Many Requests. Rate limited. Try after a while.")

    monkeypatch.setitem(sys.modules, "yfinance", types.SimpleNamespace(Ticker=_Ticker))
    failures: dict[str, str] = {}
    assert OIST._provider_close_series("AAA", date(2026, 9, 1), failures=failures) == ({}, None)
    assert failures == {"AAA": "YFRateLimitError"}


def test_empty_lanes_print_no_rows_yet_never_zero_percent(tmp_path, collected) -> None:
    none = _collect(tmp_path, events=[], briefs={})
    lines = "\n".join(OIST.render_lanes(none))
    assert "還沒有列——trade_log 還沒有任何 alpha 成交事件" in lines
    assert "還沒有列——還沒有任何一檔寫下 v2 敘事" in lines
    assert "beta 事件 0 不進 lane" in lines


# ---------------------------------------------------------------------------
# 聚合檔：既有四欄一字不動、`--no-benchmark` 不寫
# ---------------------------------------------------------------------------

def test_persist_keeps_the_four_fields_and_adds_lanes(tmp_path, monkeypatch, collected) -> None:
    monkeypatch.chdir(tmp_path)
    lanes = OIST.lanes_payload(collected)
    OIST._persist_aggregate(n=22, ew_abs=0.0866, ew_excess=0.0403, power={"n": 22}, lanes=lanes,
                            theme_cohort=collected["theme_cohort"])
    OIST._persist_aggregate(n=22, ew_abs=0.0870, ew_excess=0.0410, power={"n": 22}, lanes=lanes,
                            theme_cohort=collected["theme_cohort"])
    path = next(tmp_path.rglob("outcome_aggregate.jsonl"))                      # 腳本寫的相對路徑落在 tmp 底下
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 1                                                        # 同日去重照舊
    row = rows[0]
    assert {k: row[k] for k in ("n", "equal_weight_absolute", "equal_weight_excess", "benchmark")} == {
        "n": 22, "equal_weight_absolute": 0.0870, "equal_weight_excess": 0.0410, "benchmark": "QQQ"}
    assert set(row["lanes"]) == {"live", "paper", "history"} and row["lanes"]["paper"]["n"] == 2
    assert row["theme_cohort"] == {"mode": "per_row", "absence": None,
                                   "cohorts": [{"cohort_id": "tc_test", "theme": "測試題材", "decided_on": "2026-09-30"}]}


# ---------------------------------------------------------------------------
# 下游：positions artifact v2 與心跳段 4（數字出現在消費端，L13）
# ---------------------------------------------------------------------------

def _artifact(collected, **kw):
    from webapp.materialize import positions_lanes

    from test_webapp_positions import fake_positions_payload

    return fake_positions_payload(lanes=positions_lanes(OIST, collected), theme_cohort=collected["theme_cohort"],
                                  price_budget=collected["price_budget"], **kw)


def test_positions_artifact_v2_carries_the_three_lanes_verbatim(collected) -> None:
    from webapp.contracts import validate_state_artifact

    payload = _artifact(collected)
    validate_state_artifact("positions", payload)
    assert payload["schema_version"] == "stockbot-app/positions/3"
    lanes = payload["lanes"]
    assert set(lanes) == {"live", "paper", "history"} and lanes["history"]["rows_in"] == "rows"
    assert [r["ticker"] for r in lanes["paper"]["rows"]] == ["AAA", "GGG.L"]
    assert lanes["paper"]["rows"][0]["anchor_date"] == "2026-09-29"                # 日期序列化，值照抄
    assert lanes["live"]["beta_events"] == 1 and lanes["paper"]["filter"]["filtered"]["no_v2"] == ["OLD"]
    assert [c["cohort_id"] for c in payload["theme_cohort"]["cohorts"]] == ["tc_test"]
    assert lanes["live"]["rows"][0]["theme_cohort_absence"]["kind"] == "not_in_any_cohort"   # 非組員的理由跟著列走到 APP
    assert any("paper lane 的錨點是**我們寫下判斷那天**" in s for s in payload["this_is_not"])


def test_freshness_identity_follows_lane_membership_not_prices(collected) -> None:
    import copy

    base = _artifact(collected)
    moved = copy.deepcopy(collected)
    for row in moved["lanes"]["paper"]["rows"]:
        row["absolute_return"] = (row.get("absolute_return") or 0) + 0.5           # 價格變了：不算認知變化
    assert _artifact(moved)["freshness_identity"] == base["freshness_identity"]
    fewer = copy.deepcopy(collected)
    fewer["lanes"]["paper"]["rows"] = fewer["lanes"]["paper"]["rows"][:1]           # 少一檔 paper：算
    assert _artifact(fewer)["freshness_identity"] != base["freshness_identity"]


def test_heartbeat_section_four_prints_each_lane_and_snapshot_keys(tmp_path, collected) -> None:
    import crons.heartbeat as hb
    from webapp.store import StateArtifactStore

    state_dir = tmp_path / "state"
    state_dir.mkdir()
    StateArtifactStore(state_dir).write(_artifact(collected))
    text = "\n".join(hb.build_positions(state_dir=state_dir).lines)
    # 夾具的 history lane 是 0 列（舊店的列住 artifact 的 `rows`，由別的夾具給）
    assert "追蹤表 history 0｜paper 2｜live 3（beta 事件 1 不進 lane）｜主題等權組 1 組（每列只比自己的組）" in text
    assert "敘事前已漲（paper）" in text
    assert "paper（第一份 v2 敘事日起）：2 檔｜量測起始 2026-09-29" in text and "對主題等權組超額" in text
    assert text.count("｜對 §5.2 觀察名單超額 ") == 3                    # history 那一行＋paper／live 各一行（第二基準並印）
    assert hb._watchlist_excess_text({}) == "artifact 還沒有這一格"                       # 舊 artifact：沒算 ≠ 算了沒有
    assert hb._watchlist_excess_text({"watchlist_excess": {"n": 0, "of": 2, "mean": None}}) == "還沒有值（2 列量得到報酬）"
    # live 3 列只有 1 列算得出報酬（另兩列缺席）：三量的分母是 1，不是 3
    assert "live（trade_log 成交）：1 檔｜量測起始 2026-09-25" in text
    values = hb.collect_snapshot(now=datetime(2026, 10, 2, tzinfo=timezone.utc), state_dir=state_dir,
                                 leads_path=tmp_path / "none.json", thesis_path=tmp_path / "none.json",
                                 run_record_path=None, capture_dir=None)
    assert values["positions.lane.paper.n"] == 2 and values["positions.lane.live.n"] == 3
    assert values["positions.lane.paper.reached_2x_ever"] == 0


def test_heartbeat_says_absent_when_an_old_artifact_has_no_lanes(tmp_path) -> None:
    import crons.heartbeat as hb
    from webapp.store import StateArtifactStore

    from test_webapp_positions import fake_positions_payload

    state_dir = tmp_path / "state"
    state_dir.mkdir()
    StateArtifactStore(state_dir).write(fake_positions_payload())
    text = "\n".join(hb.build_positions(state_dir=state_dir).lines)
    assert "追蹤表三條 lane：這份 positions artifact 還沒有 lanes（下一次 materialize --positions 補上；不是 0）" in text


def test_a_lane_that_cannot_be_built_is_an_absence_and_history_still_runs(tmp_path, collected) -> None:
    """新 lane 讀壞（例：名冊解析丟例外）只讓那條 lane 缺席——history 照走、daily 步驟 05 不整步失敗（L13）；
    缺席帶理由，下游印它，**不印「還沒有列」**（L12）。變異：拿掉 live 的 try → 這條紅（collect 直接丟例外）。"""
    import crons.heartbeat as hb
    from webapp.store import StateArtifactStore

    def boom(row):
        raise RuntimeError("名冊讀不到")

    history = [{"ticker": "HIST", "company_id": "co:hist", "anchor_date": date(2026, 8, 1),
                "current_date": date(2026, 10, 2), "absolute_return": -0.10, "peak_return": 0.05, "note": []}]
    broken = _collect(tmp_path, history=history, resolve=boom)
    assert broken["lanes"]["live"]["absence"]["kind"] == "upstream_unavailable"
    assert broken["lanes"]["history"]["rows"][0]["ticker"] == "HIST" and broken["lanes"]["paper"]["rows"]
    lines = "\n".join(OIST.render_lanes(broken))
    assert "live lane 組不出來（RuntimeError: 名冊讀不到）" in lines and "不是 0，也不是「還沒有列」" in lines
    state_dir = tmp_path / "state"
    state_dir.mkdir()
    StateArtifactStore(state_dir).write(_artifact(broken))
    text = "\n".join(hb.build_positions(state_dir=state_dir).lines)
    assert "｜live 讀不到（" in text and "live（trade_log 成交）：live lane 組不出來" in text
    assert "還沒有列——trade_log" not in text
    values = hb.collect_snapshot(now=datetime(2026, 10, 2, tzinfo=timezone.utc), state_dir=state_dir,
                                 leads_path=tmp_path / "none.json", thesis_path=tmp_path / "none.json",
                                 run_record_path=None, capture_dir=None)
    assert values["positions.lane.live.n"] is None and values["positions.lane.paper.n"] == 2


def test_no_benchmark_diagnostic_run_never_writes_the_series(monkeypatch) -> None:
    """`--no-benchmark` 是診斷旗標：不寫聚合檔（否則當天那一行的超額被蓋成 null，plan §0.6 #1）。

    變異：讓 `--no-benchmark` 照樣 persist → 這條紅。"""
    calls: list[bool] = []
    monkeypatch.setattr(OIST, "collect", lambda **kw: {"kw": kw})
    monkeypatch.setattr(OIST, "_render", lambda collected, *, persist: calls.append(persist))
    monkeypatch.setattr(sys, "argv", ["outcome_if_settled_today.py", "--no-benchmark"])
    assert OIST.main() == 0
    monkeypatch.setattr(sys, "argv", ["outcome_if_settled_today.py"])
    assert OIST.main() == 0
    assert calls == [False, True]


def test_paper_rows_riding_a_neither_layer_get_their_own_line_with_a_small_sample_flag(tmp_path) -> None:
    """盲點修法第 12 條：騎在 neither 層上的列另印一行（只印、帶小樣本旗）；騎的那份查不到的逐一列名；讀圖判讀表讀不到＝
    沒算、不是 0。變異：旗永遠 False → 紅。"""
    from types import SimpleNamespace

    ride = SimpleNamespace(reading_id="sr_neither")
    briefs = {**BRIEFS, "GGG.L": ([_Brief("ib_g1", "co:ggg", _at("2026-09-29"), candidate_state=_State("pass"),
                                          rides=(ride,))], [])}
    collected = _collect(tmp_path, briefs=briefs, reading_kinds_loader=lambda: {"sr_neither": "neither"})
    assert _row(collected, "paper", "GGG.L")["rides_neither"] is True
    assert _row(collected, "paper", "AAA")["rides_neither"] is False                 # 沒騎讀圖
    group = OIST.lane_summary(collected["lanes"]["paper"]["rows"], lane="paper")["rides_neither"]
    assert (group["n"], group["tickers"], group["small_sample"], group["unknown"]) == (1, ["GGG.L"], True, [])
    assert any(x.startswith("  - 騎在 neither 層上（換得掉）：1 列（GGG.L）") and x.endswith("🟠 小樣本（只印不判）")
               for x in OIST.render_lanes(collected))
    missing = _collect(tmp_path, briefs=briefs, reading_kinds_loader=lambda: {})
    assert _row(missing, "paper", "GGG.L")["rides_neither"] is None
    assert any("⚠ 騎的讀圖查不到 1 列：GGG.L" in x for x in OIST.render_lanes(missing))

    def broken():
        raise OSError("disk")

    down = _collect(tmp_path, briefs=briefs, reading_kinds_loader=broken)
    assert any(x.startswith("  - 騎在 neither 層上（換得掉）：沒算（讀圖 ledger 讀不到（OSError")
               for x in OIST.render_lanes(down))


def test_reading_kinds_cover_superseded_readings_and_a_bad_ledger_is_not_computed(monkeypatch) -> None:
    """敘事騎的是寫的時候那一份——舊的（已被取代）也要查得到；任何一本有壞行就整張表不算（騎的那份可能就在壞行裡）。"""
    from types import SimpleNamespace

    from alpha.providers import structure_readings as sr

    books = {"tech:a": ([SimpleNamespace(reading_id="sr_old", kind="neither"),
                         SimpleNamespace(reading_id="sr_new", kind="volume")], []),
             "tech:b": ([SimpleNamespace(reading_id="sr_b", kind="undecided")], [])}
    monkeypatch.setattr(sr, "known_nodes", lambda: list(books))
    monkeypatch.setattr(sr, "read_reading_records", lambda node: books[node])
    assert OIST._reading_kinds() == {"sr_old": "neither", "sr_new": "volume", "sr_b": "undecided"}
    books["tech:b"] = (books["tech:b"][0], ["第 2 行壞了"])
    with pytest.raises(ValueError, match="壞行"):
        OIST._reading_kinds()

"""「最近一段日子」只有一份規則（Phase 9D Step 9D.7；9C.2 R2 F5）：個股頁頂端價格格的一年區間與三條線快篩的
「距 52 週高」，對同一段日線說同一件事——起點那一天算不算、蓋不蓋得到起點。"""
from __future__ import annotations

import sqlite3
from datetime import date

from alpha.providers.three_lines import _bars
from shared.price_window import START_SLACK_DAYS, window
from webapp.materialize import build_price_top

LAST = date(2026, 12, 4)


def test_the_start_day_counts_and_the_slack_is_ten_days() -> None:
    start, covered = window(date(2025, 12, 4), LAST, 365)
    assert start == date(2025, 12, 4) and covered
    assert START_SLACK_DAYS == 10
    assert window(date(2025, 12, 14), LAST, 365)[1] is True     # 晚 10 天：連假、農曆年
    assert window(date(2025, 12, 15), LAST, 365)[1] is False    # 晚 11 天：蓋不到


def _conn(closes: dict[str, float]) -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE price_history (ticker TEXT, bar_date TEXT, close_raw REAL, close_adjusted REAL)")
    conn.executemany("INSERT INTO price_history VALUES (?,?,?,?)", [("T", d, c, c) for d, c in closes.items()])
    return conn


def _top_year(closes: dict[str, float]) -> dict:
    rows = [{"session_date": d, "close": c, "close_raw": c} for d, c in closes.items()]
    return next(w for w in build_price_top({"source": "local", "rows": rows})["windows"] if w["key"] == "1y")


def test_both_count_the_close_on_the_start_day() -> None:
    """起點那一天的收盤正是一年最高點（真資料 FRMI 12-12 就是這樣）：兩邊都算它。"""
    closes = {"2025-12-04": 100.0, "2026-06-01": 50.0, "2026-12-04": 40.0}
    screen = _bars(_conn(closes), "T")
    top = _top_year(closes)
    assert (screen["high"], screen["high_date"]) == (100.0, "2025-12-04")
    assert (top["high"]["value"], top["high"]["date"]) == (100.0, "2025-12-04") and top["absence"] is None


def test_both_say_a_year_is_not_covered_when_the_first_bar_is_twelve_days_late() -> None:
    """日線只涵蓋 353 天（第一根晚起點 12 天；真資料 KSHINTL.NS 12-12）：舊快篩說量得到、頂端說蓋不到——現在兩邊都說蓋不到。"""
    closes = {"2025-12-16": 100.0, "2026-06-01": 50.0, "2026-12-04": 40.0}
    screen = _bars(_conn(closes), "T")
    assert screen["absence_kind"] == "insufficient_evidence" and "不滿一年" in screen["reason"]
    assert _top_year(closes)["absence"]["kind"] == "provider_missing"

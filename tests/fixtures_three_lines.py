"""三條線做深卡的測試夾具：四份匿名假設檔（CASE.A–D）。

假設（低谷情境、常態倍數、做滿情境）與現金三項取自 2026-12-06 使用者讀過的四張手工卡（對照組在私有區，不進 Git）；
公司名拿掉、逐年損益是編的。用途：`安全墊` 與 `現價已結帳` 兩行要重現手工卡的數字（plan Step 9B.2 第 4 點）。

市值照手工卡寫的數（億）反推股數——手工卡自己把市值捨到小數一位，照它的數才對得回它的結果。
共識 EPS 由手工卡寫的「共識淨利率」反推（EPS＝淨利率 × 共識營收 ÷ 稀釋後股數）。
"""
from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

YI = 100_000_000  # 億
BS_END = "2026-09-30"


def fact(text: str, scale: float, *, label: str, doc: str, currency: str | None = "USD",
         period_end: str | None = BS_END) -> dict[str, Any]:
    """一格事實；引文就是「標籤＋原字」，`write_docs` 會把它寫進出處檔。"""
    out: dict[str, Any] = {"text": text, "scale": scale, "source": {"doc": doc, "quote": f"{label} {text}"}}
    if currency is not None:
        out["currency"] = currency
    if period_end is not None:
        out["period_end"] = period_end
    return out


def none(where: str, reason: str, *, doc: str) -> dict[str, Any]:
    return {"none": {"searched": [{"doc": doc, "where": where}], "reason": reason}}


def absent(kind: str, where: str, reason: str, *, doc: str) -> dict[str, Any]:
    return {"absent": {"kind": kind, "searched": [{"doc": doc, "where": where}], "reason": reason}}


def assume(low: float, high: float, reason: str, *, scale: float | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {"low": low, "high": high, "reason": reason}
    if scale is not None:
        out["scale"] = scale
    return out


#: 手工卡的輸入（金額單位：億美元）。`history`＝（會計年度, 營收, 淨利），單位百萬、編的。
_CASES: dict[str, dict[str, Any]] = {
    "CASE.A": {
        "price": 244.30, "market_cap": 481.2, "cash": "1,750", "deposits": "333", "debt": "4,350",
        "floor": {"revenue": (95, 112), "margin": (0.14, 0.16), "multiple": (14, 14)},
        "normal": {"multiple": (15, 18), "margin": (0.20, 0.22)},
        "ceiling": [("長約滿載", (200, 220), (0.22, 0.25))],
        "consensus": {"revenue": 155.5, "margin": 0.20, "label": "FY2028", "end": "2028-06-30", "analysts": 22},
        "guidance": None, "track": "b_track",
        "history": [("FY2022", "3,317", "235"), ("FY2023", "5,160", "(259)"), ("FY2024", "4,708", "(156)"),
                    ("FY2025", "5,810", "49"), ("FY2026", "7,118", "420")],
    },
    "CASE.B": {
        "price": 51.43, "market_cap": 16.9, "cash": "105", "deposits": "10", "debt": None,
        "floor": {"revenue": (0.70, 1.0), "margin": (0.10, 0.15), "multiple": (15, 15)},
        "normal": {"multiple": (18, 22), "margin": (0.20, 0.26)},
        "ceiling": [("新機台放量", (5.0, 7.0), (0.26, 0.28))],
        "consensus": {"revenue": 2.30, "margin": 0.24, "label": "FY2028", "end": "2028-05-31", "analysts": 4},
        "guidance": ("150", "FY2027", "2027-05-31"), "track": "a_track",
        "history": [("FY2022", "51", "9"), ("FY2023", "65", "15"), ("FY2024", "66", "33"), ("FY2025", "59", "(4)"),
                    ("FY2026", "71", "(2)")],
    },
    "CASE.C": {
        "price": 168.85, "market_cap": 61.6, "cash": "861", "deposits": "579", "debt": None,
        "floor": {"revenue": (11.0, 12.5), "margin": (0.14, 0.15), "multiple": (14, 14)},
        "normal": {"multiple": (14, 18), "margin": (0.15, 0.18)},
        "ceiling": [("A 現有產能做滿", (20, 20), (0.18, 0.18)), ("B 擴廠完成", (25, 25), (0.19, 0.19))],
        "consensus": {"revenue": 19.44, "margin": 0.175, "label": "FY2028", "end": "2028-09-30", "analysts": 4},
        "guidance": None, "track": "pass_wait",
        "history": [("FY2022", "533", "14"), ("FY2023", "699", "55"), ("FY2024", "1,012", "150"), ("FY2025", "1,104", "181"),
                    ("FY2026", "1,256", "214")],
    },
    "CASE.D": {
        "price": 36.70, "market_cap": 24.12, "cash": "513", "deposits": "92.4", "debt": "90",
        "floor": {"revenue": (1.5, 2.5), "margin": (0.10, 0.18), "multiple": (10, 12)},
        "normal": {"multiple": (12, 15), "margin": (0.20, 0.28)},
        "ceiling": [("週期頂", (5.5, 6.5), (0.327, 0.338)), ("超預期", (7.3, 8.5), (0.30, 0.34))],
        "consensus": {"revenue": 5.01, "margin": 0.335, "label": "FY2027", "end": "2027-12-31", "analysts": 5},
        "guidance": None, "track": "cycle_timing",
        "history": [("FY2022", "141", "16"), ("FY2023", "76", "(18)"), ("FY2024", "99", "(12)"), ("FY2025", "174", "21"),
                    ("FY2026", "310", "92")],
    },
}

#: 手工卡上印的數（對照用）。安全墊＝約現價幾倍；已結帳＝要求的年營收（億）。
HAND: dict[str, dict[str, Any]] = {
    "CASE.A": {"floor": (0.39, 0.52), "paid_revenue_consensus": (134, 160), "digits": 0},
    "CASE.B": {"floor": (0.12, 0.19), "paid_revenue_consensus": (3.01, 3.68), "digits": 2},
    "CASE.C": {"floor": (0.40, 0.51), "paid_revenue_consensus": (18.7, 24.0), "digits": 1},
    "CASE.D": {"floor": (0.20, 0.36), "paid_revenue_consensus": (4.14, 5.18), "paid_revenue_normal": (5.0, 8.7), "digits": 2},
}


def case_names() -> list[str]:
    return sorted(_CASES)


def case_shares(name: str) -> int:
    case = _CASES[name]
    return round(case["market_cap"] * YI / case["price"])


def case_spec(name: str = "CASE.A") -> dict[str, Any]:
    """一份完整、合法的假設檔（每次回新的 dict，隨便改）。"""
    case = copy.deepcopy(_CASES[name])
    slug = name.lower().replace(".", "_")
    balance, annual = f"library/raw/{slug}_10q.md", f"library/raw/{slug}_10k.md"
    debt = (fact(case["debt"], 1e6, label="Total debt", doc=balance) if case["debt"]
            else none("Balance Sheets; Note 8 Debt", "沒有銀行借款與公司債", doc=balance))
    guidance = (fact(case["guidance"][0], 1e6, label=f"{case['guidance'][1]} revenue guidance at least", doc=annual,
                     period_end=case["guidance"][2]) | {"fiscal_label": case["guidance"][1]} if case["guidance"]
                else none("Outlook; earnings release", "公司不給全年營收指引", doc=annual))
    years = []
    for label, revenue, income in case["history"]:
        end = f"{label[2:]}-06-30"
        years.append({"fiscal_label": label, "period_end": end,
                      "revenue": fact(revenue, 1e6, label=f"{label} Revenues", doc=annual, period_end=end),
                      "net_income": fact(income, 1e6, label=f"{label} Net income (loss) attributable", doc=annual, period_end=end)})
    floor, normal = case["floor"], case["normal"]
    return {
        "schema_version": "three_lines_spec/1", "ticker": name, "brief_id": "ib_fixture", "currency": "USD",
        "balance_sheet_period_end": BS_END, "period_kind": "quarter",
        "cash": {
            "unrestricted_cash": fact(case["cash"], 1e6, label="Cash and cash equivalents", doc=balance),
            "short_term_investments": none("Balance Sheets", "資產負債表沒有短期投資科目", doc=balance),
            "restricted_cash": none("Balance Sheets; Note 2", "沒有受限現金", doc=balance),
            "customer_deposits": fact(case["deposits"], 1e6, label="Customer deposits and contract liabilities", doc=balance),
            "interest_bearing_debt": debt,
        },
        "ownership": {
            "basic_shares": fact(f"{case_shares(name):,}", 1, label="Shares of common stock outstanding", doc=balance,
                                 currency=None, period_end="2026-11-02"),
            "dilutive_shares": none("Note 12 Earnings per share", "稀釋股數已含在加權平均、沒有未轉換的可轉債", doc=balance),
            "attributable_share": none("Exhibit 21 Subsidiaries", "營運資產都在全資子公司", doc=annual),
            "redemption_terms": none("Note 11 Equity", "沒有可贖回的特別股或子公司股權", doc=annual),
        },
        "orders": {
            "top_customer_share": fact("12", 0.01, label="largest customer accounted for percent of revenue", doc=annual,
                                       currency=None, period_end=None),
            "top3_customer_share": absent("provider_missing", "Note 15 Concentration", "只揭露最大客戶，沒有前三大合計", doc=annual),
            "backlog": fact("2,700", 1e6, label="Backlog", doc=annual, period_end="2026-06-30"),
            "cancellability": {"value": "mixed", "source": {"doc": annual, "quote": "orders in backlog may be cancelled or rescheduled"}},
        },
        "margin_history": {"years": years},
        "normal": {"multiple": assume(*normal["multiple"], "成熟期同業長年的本益比區間"),
                   "net_margin": assume(*normal["margin"], "產能滿載、產品組合正常時的淨利率")},
        "floor": {"scenario": "新題材落空兩年，回到老本行的營收",
                  "revenue": assume(*floor["revenue"], "老本行前一輪低谷的營收", scale=YI),
                  "net_margin": assume(*floor["margin"], "低谷年的淨利率"),
                  "multiple": assume(*floor["multiple"], "景氣低點市場給的倍數")},
        "ceiling": [{"name": label, "requires": "新產能如期開出、客戶照約提貨", "by": "FY2029",
                     "revenue": assume(*revenue, "廠房做滿 × 目前單價", scale=YI),
                     "net_margin": assume(*margin, "做滿時的淨利率")} for label, revenue, margin in case["ceiling"]],
        "guidance": guidance,
        "supply_clock": {
            "rivals": [{"who": "對手甲", "date": "2027-10-01", "as_written": "by October 2027",
                        "source": {"doc": annual, "quote": "competitor capacity expansion is expected to be completed by October 2027"},
                        "watch_id": "w_fixture_rival"}],
            "own_qualification": {"what": "新產品通過客戶驗證", "date": "2027-12-31", "as_written": "by the end of 2027",
                                  "source": {"doc": annual, "quote": "we expect to complete customer qualification by the end of 2027"},
                                  "watch_id": "w_fixture_own"},
        },
        "track": {"value": case["track"], "reason": "夾具：照手工卡當時的歸類"},
    }


def case_market(name: str = "CASE.A") -> dict[str, Any]:
    """算卡當下的現價與共識（`alpha.providers.three_lines.screen_inputs` 的同一種觀測）。"""
    case = _CASES[name]
    consensus = case["consensus"]
    revenue = consensus["revenue"] * YI
    common = {"currency": "USD", "as_of": "2026-12-07", "fiscal_label": consensus["label"],
              "fiscal_period_end": consensus["end"], "analyst_count": consensus["analysts"]}
    return {"price": {"value": case["price"], "currency": "USD", "as_of": "2026-12-04"},
            "listed_unit": {"value": 1.0, "basis": "direct_listing", "source": None},  # 直接掛牌普通股
            "revenue_next": {"value": revenue, **common},
            "eps_next": {"value": consensus["margin"] * revenue / case_shares(name), **common}}


def sources(node: Any) -> list[dict[str, str]]:
    """假設檔裡所有的 `source`（遞迴）。"""
    if isinstance(node, dict):
        own = [node["source"]] if isinstance(node.get("source"), dict) else []
        return own + [found for value in node.values() for found in sources(value)]
    if isinstance(node, list):
        return [found for value in node for found in sources(value)]
    return []


def write_docs(root: Path, spec: dict[str, Any]) -> None:
    """把假設檔引用的每一句引文寫進它宣告的出處檔（放在 `root` 底下）——第一道核對才找得到。"""
    by_doc: dict[str, list[str]] = {}
    for source in sources(spec):
        by_doc.setdefault(source["doc"], []).append(source["quote"])
    for doc, quotes in by_doc.items():
        path = root / doc
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("# 節錄\n\n" + "\n\n".join(dict.fromkeys(quotes)) + "\n", encoding="utf-8")

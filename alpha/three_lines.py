"""三條線賠率卡的計算核（Phase 9B Step 9B.1，2026-12-07）——純函式，零 I/O、不連 DB。

取數在 `alpha/providers/three_lines.py`（Engine C 唯讀、名冊）；這裡只做算術與缺席語意。
plan：`docs/plans/2026-12-07-001-feat-phase9b-three-lines-card-plan.md`；詞彙：`CONCEPTS.md`「三條線賠率卡」。

## 這一檔回答什麼

**快篩**（本檔目前的全部；做深卡在 Step 9B.2 接在後面）：對一檔候選印**事實**（現價、距 52 週高點、市值、淨現金占市值、
EV／明年共識營收、明年共識本益比）與**反推行**——用一把泛用換算尺（本益比區間）把市值翻成「現價要求的淨利／淨利率」。

## 三條不可退讓的設計判準（plan §0 輸出鐵則；`tests/test_three_lines.py` 各有一條）

1. **只印、不判。** 沒有「高於／低於區間」的欄位、沒有旗、沒有分數、沒有名次。換算尺是單位換算：同業分組估值 2026-09-11 量過——
   同一組 7 檔的遠期本益比 9.9–33.2 倍，需求同源不代表估值可比——所以不拿個股倍數去對任何區間下結論。
2. **欄位是封閉清單**（`SCREEN_CELLS`）：除了觀測到的現價，沒有每股價位、沒有「值多少」的金額欄；反推行只講營業量（淨利、淨利率）
   與比例。要加一欄就得改這個常數和守它的測試——那是刻意的一步，不是順手。
3. **有值與缺席二擇一**（比照 `alpha.three_questions.line`，L12：燈滅與燈綠不同形）：每一格要嘛有 `value`，要嘛宣告
   `alpha.absence` 封閉字彙的 `absence_kind`＋一句理由。幣別對不上**不換算、不猜**（`inputs_incompatible`）；
   共識 EPS ≤ 0 時本益比是方法不適用，不是缺資料。

## 輸入的形狀

`screen_row(inputs, yardstick)` 的 `inputs` 由 provider 組好，每一項是一個**觀測**：`{value, currency?, as_of?, source?, ...}`
或 `{absence_kind, reason}`。本檔不知道 SQLite、不知道名冊，也不做任何單位換算——報價單位（便士）換成結算幣別是 provider 的事。

⚠ 整張表都由現價導出：做深蒐證中不要開它（`skills/detective`：寫之前不看價格）。
"""
from __future__ import annotations

import math
from datetime import date
from typing import Any, Iterable, Mapping, Sequence

SCREEN_SCHEMA = "three_lines_screen/1"

#: 快篩一列的欄位——**封閉清單**（設計判準 2）。順序就是呈現順序：先事實、後反推。
SCREEN_CELLS: tuple[str, ...] = (
    "price", "drawdown_52w", "market_cap", "net_cash_share", "ev_to_next_revenue", "pe_next",
    "asked_net_income", "asked_net_margin", "asked_vs_consensus",
)
SCREEN_LABELS: Mapping[str, str] = {
    "price": "現價",
    "drawdown_52w": "距 52 週高點",
    "market_cap": "市值",
    "net_cash_share": "淨現金占市值（機械口徑）",
    "ev_to_next_revenue": "EV／明年共識營收",
    "pe_next": "明年共識本益比",
    "asked_net_income": "現價要求的淨利",
    "asked_net_margin": "現價要求的淨利率（對明年共識營收）",
    "asked_vs_consensus": "現價要求的淨利是明年共識淨利的幾倍",
}
#: 文字表的欄名（短版；完整說法在 `SCREEN_LABELS` 與每格的 `basis`）。
SCREEN_SHORT: Mapping[str, str] = {
    "price": "現價", "drawdown_52w": "距52週高", "market_cap": "市值", "net_cash_share": "淨現金÷市值",
    "ev_to_next_revenue": "EV÷明年營收", "pe_next": "明年本益比", "asked_net_income": "要求淨利",
    "asked_net_margin": "要求淨利率", "asked_vs_consensus": "要求÷共識淨利",
}
#: 每一格的值是哪一種量——呈現端照它決定怎麼印，不用猜（L16：分類跟著資料走）。
UNIT_MONEY, UNIT_RATIO, UNIT_FRACTION = "money", "ratio", "fraction"

#: 這張表不是什麼——跟著 artifact 走，呈現端照印。
THIS_IS_NOT: tuple[str, ...] = (
    "不是估值結論：換算尺只是把市值翻成「現價要求的淨利」的單位換算，不代表這一檔應該值幾倍",
    "不排名、不挑一檔：列序固定照代號，沒有總分；拿任何一欄排序就變成訊號",
    "不是目標價：除了觀測到的現價，沒有每股價位，也沒有「值多少」的金額",
    "不是可開的前提：這張表不進候選狀態、不擋任何事",
    "淨現金是機械口徑：沒扣客戶預收款與受限現金——那要做深卡才扣",
)

#: 文字表裡缺席的短標（只給人看；JSON 帶的是 `alpha.absence` 的封閉字彙與一句理由）。
_ABSENCE_TAGS: Mapping[str, str] = {
    "upstream_unavailable": "上游缺", "inputs_incompatible": "口徑不合", "method_not_applicable": "不適用",
    "provider_missing": "來源無", "not_yet_recorded": "未記錄", "insufficient_evidence": "資料不足",
}


class ThreeLinesInputError(ValueError):
    """設定或輸入的形狀不對（不是缺資料——缺資料走 `absence_kind`）。"""


def _num(value: Any) -> float | None:
    """有限的數字才算數；布林不是數字。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None


def _iso(value: Any) -> str | None:
    if isinstance(value, date):
        return value.isoformat()
    return str(value)[:10] if value else None


def check_yardstick(yardstick: Mapping[str, Any] | None) -> tuple[float, float]:
    """換算尺必須是 0 < low < high 的區間——單點會讓反推行變成單點（輸出鐵則：全部是區間）。"""
    low, high = _num((yardstick or {}).get("low")), _num((yardstick or {}).get("high"))
    if low is None or high is None or not 0 < low < high:
        raise ThreeLinesInputError(f"換算尺必須是 0 < low < high 的區間，收到 {yardstick!r}")
    return low, high


def yardstick_review_due(yardstick: Mapping[str, Any], today: date) -> bool:
    """換算尺過了重看日沒有。沒寫或寫壞重看日＝一律當過期（每個等待都要有到期，INV-2）。"""
    review_by = _iso(yardstick.get("review_by"))
    if not review_by:
        return True
    try:
        return today > date.fromisoformat(review_by)
    except ValueError:
        return True


def cell(key: str, *, value: Any = None, unit: str | None = None, currency: str | None = None,
         source: str | None = None, as_of: Any = None, basis: str | None = None,
         absence_kind: str | None = None, reason: str | None = None,
         detail: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """一格。**有值與缺席二擇一**：有 `absence_kind` 就不得有 `value`，反之亦然。"""
    from alpha.absence import check_absence_kind

    if absence_kind is not None:
        check_absence_kind(absence_kind)
        if value is not None:
            raise ThreeLinesInputError(f"{key}：缺席的格不得帶 value")
        if not reason:
            raise ThreeLinesInputError(f"{key}：缺席必須說明理由（absence_kind 之外的一句話）")
    elif value is None:
        raise ThreeLinesInputError(f"{key}：沒有值的格必須宣告 absence_kind——缺席不得被壓成一句「無資料」")
    return {"key": key, "label": SCREEN_LABELS.get(key, key), "value": value, "unit": unit, "currency": currency,
            "source": source, "as_of": _iso(as_of), "basis": basis,
            "absence_kind": absence_kind, "reason": reason, "detail": dict(detail or {})}


# ---------------------------------------------------------------------------
# 觀測 → 格
# ---------------------------------------------------------------------------

def _sane(obs: Any, name: str, *, domain: str = "non_negative") -> Mapping[str, Any]:
    """把一個觀測整理成「有值」或「缺席」兩種形狀之一。

    provider 給了值域外的數（0 元的股價、負的現金）當缺值並說出來——不拿去算。`domain="any"` 不檢查正負：
    共識 EPS 與營收可以 ≤ 0，那是「方法不適用」，不是壞資料。"""
    if not isinstance(obs, Mapping):
        return {"absence_kind": "provider_missing", "reason": f"沒有{name}"}
    if obs.get("absence_kind") is not None:
        return obs
    value = _num(obs.get("value"))
    if value is None:
        return {"absence_kind": "provider_missing", "reason": f"沒有{name}"}
    if domain == "positive" and value <= 0:
        return {"absence_kind": "provider_missing", "reason": f"{name}不是正數（{value:g}），當缺值"}
    if domain == "non_negative" and value < 0:
        return {"absence_kind": "provider_missing", "reason": f"{name}是負數（{value:g}），當缺值"}
    return obs


def _absent(obs: Mapping[str, Any]) -> bool:
    return obs.get("absence_kind") is not None


def _consensus_detail(obs: Mapping[str, Any]) -> dict[str, Any]:
    """共識是哪一個會計年度、幾家——「明年」是相對標籤，會計年度要跟著數字走（公司一報完年報它就換一年）。"""
    return {k: obs.get(k) for k in ("fiscal_label", "fiscal_period_end", "analyst_count") if obs.get(k) is not None}


def _blocked(key: str, needs: Sequence[tuple[str, Mapping[str, Any]]], *,
             undefined_unless_positive: Sequence[tuple[str, Mapping[str, Any]]] = (),
             same_currency: bool = False) -> dict[str, Any] | None:
    """這一格算不出來的第一個理由；算得出來回 None。順序：上游缺席 → 方法沒有定義 → 幣別對不上。

    「方法沒有定義」排在幣別之前：共識 EPS 是負的時候，幣別換對了本益比也沒有定義——那是已經有答案的缺席，不是待補。"""
    for name, obs in needs:
        if _absent(obs):
            return cell(key, absence_kind="upstream_unavailable",
                        reason=f"缺{name}：{obs.get('reason') or obs['absence_kind']}",
                        detail={"upstream": name, "upstream_absence_kind": obs["absence_kind"]})
    for name, obs in undefined_unless_positive:
        if float(obs["value"]) <= 0:
            return cell(key, absence_kind="method_not_applicable", reason=f"{name} ≤ 0，這個比值沒有定義",
                        detail=_consensus_detail(obs))
    if same_currency:
        seen = {name: (str(obs["currency"]).upper() if obs.get("currency") else None) for name, obs in needs}
        if None in seen.values() or len(set(seen.values())) != 1:
            shown = "、".join(f"{name}＝{currency or '沒寫幣別'}" for name, currency in seen.items())
            return cell(key, absence_kind="inputs_incompatible", reason=f"幣別對不上（{shown}）——不換算、不猜",
                        detail={"currencies": seen})
    return None


def _range(low: float, high: float) -> dict[str, float]:
    return {"low": low, "high": high}


def screen_row(inputs: Mapping[str, Any], yardstick: Mapping[str, Any]) -> dict[str, Any]:
    """一檔的快篩列：`{ticker, company_id, cells, consensus_context}`；`cells` 的鍵與順序恆等於 `SCREEN_CELLS`。"""
    from alpha.wipeout import _borrowings  # 借款＝總債扣租賃負債：與負債燈同一條規則，不另寫一份（L16）

    low, high = check_yardstick(yardstick)
    price = _sane(inputs.get("price"), "現價", domain="positive")
    shares = _sane(inputs.get("shares"), "股數", domain="positive")
    cash = _sane(inputs.get("cash"), "帳上現金")
    debt = _sane(inputs.get("debt"), "總債")
    revenue = _sane(inputs.get("revenue_next"), "明年共識營收", domain="any")
    eps = _sane(inputs.get("eps_next"), "明年共識 EPS", domain="any")
    bars = inputs.get("bars_52w")
    cells: dict[str, dict[str, Any]] = {}

    # --- 事實 ---
    if _absent(price):
        cells["price"] = cell("price", absence_kind=price["absence_kind"], reason=price.get("reason") or "沒有現價")
    else:
        cells["price"] = cell("price", value=float(price["value"]), unit=UNIT_MONEY, currency=price.get("currency"),
                              source=price.get("source"), as_of=price.get("as_of"), basis="快照價，已由報價單位換成結算幣別",
                              detail={k: price.get(k) for k in ("quote_unit", "price_kind") if price.get(k) is not None})

    last, top = (_num(bars.get("last")), _num(bars.get("high"))) if isinstance(bars, Mapping) else (None, None)
    if isinstance(bars, Mapping) and _absent(bars):
        cells["drawdown_52w"] = cell("drawdown_52w", absence_kind=bars["absence_kind"],
                                     reason=bars.get("reason") or "沒有近一年日線")
    elif last is None or top is None or not 0 < last <= top:
        cells["drawdown_52w"] = cell("drawdown_52w", absence_kind="provider_missing",
                                     reason="沒有近一年日線，或日線的最後一根與最高點不成立")
    else:
        cells["drawdown_52w"] = cell(
            "drawdown_52w", value=last / top - 1.0, unit=UNIT_FRACTION, source=bars.get("source"),
            as_of=bars.get("last_date"), basis="近 365 天最高的調整後收盤 → 最後一根調整後收盤",
            detail={k: bars.get(k) for k in ("high_date", "first_date", "bars") if bars.get(k) is not None})

    blocked = _blocked("market_cap", [("現價", price), ("股數", shares)])
    if blocked is not None:
        cells["market_cap"] = blocked
        cap: Mapping[str, Any] = {"absence_kind": "upstream_unavailable", "reason": blocked["reason"]}
    else:
        market_cap = float(price["value"]) * float(shares["value"])
        cells["market_cap"] = cell(
            "market_cap", value=market_cap, unit=UNIT_MONEY, currency=price.get("currency"), source=shares.get("source"),
            as_of=price.get("as_of"), basis="現價 × 快照股數（未稀釋；多重股權或存託憑證可能只算到掛牌那一類）",
            detail={"shares": float(shares["value"]), "shares_fetched_on": _iso(shares.get("fetched_on"))})
        cap = {"value": market_cap, "currency": price.get("currency")}

    owed = 0.0
    debt_detail: dict[str, Any] = {}
    if not _absent(debt):
        owed, lease, lease_basis = _borrowings({"lease_liabilities": debt.get("lease_liabilities")}, float(debt["value"]))
        debt_detail = {"total_debt": float(debt["value"]), "lease_liabilities": lease, "borrowings": owed,
                       "lease_basis": lease_basis}
    balance_basis = "借款＝總債扣租賃負債（同負債燈；分不出租賃就照總債）；資產負債表日未記錄，只知道快照取得日"

    blocked = _blocked("net_cash_share", [("市值", cap), ("帳上現金", cash), ("總債", debt)], same_currency=True)
    if blocked is not None:
        cells["net_cash_share"] = blocked
    else:
        net_cash = float(cash["value"]) - owed
        cells["net_cash_share"] = cell(
            "net_cash_share", value=net_cash / float(cap["value"]), unit=UNIT_FRACTION, source=cash.get("source"),
            basis=f"（帳上現金 − 借款）÷ 市值；未扣客戶預收款與受限現金。{balance_basis}",
            detail={"cash": float(cash["value"]), "net_cash": net_cash, "currency": cash.get("currency"),
                    "fetched_on": _iso(cash.get("fetched_on")), **debt_detail})

    blocked = _blocked("ev_to_next_revenue", [("市值", cap), ("帳上現金", cash), ("總債", debt), ("明年共識營收", revenue)],
                       undefined_unless_positive=[("明年共識營收", revenue)], same_currency=True)
    if blocked is not None:
        cells["ev_to_next_revenue"] = blocked
    else:
        enterprise_value = float(cap["value"]) + owed - float(cash["value"])
        cells["ev_to_next_revenue"] = cell(
            "ev_to_next_revenue", value=enterprise_value / float(revenue["value"]), unit=UNIT_RATIO,
            source=revenue.get("source"), as_of=revenue.get("as_of"),
            basis=f"（市值 ＋ 借款 − 帳上現金）÷ 明年共識營收。{balance_basis}",
            detail={**_consensus_detail(revenue), "lease_basis": debt_detail.get("lease_basis")})

    blocked = _blocked("pe_next", [("現價", price), ("明年共識 EPS", eps)],
                       undefined_unless_positive=[("明年共識 EPS", eps)], same_currency=True)
    if blocked is not None:
        cells["pe_next"] = blocked
    else:
        cells["pe_next"] = cell(
            "pe_next", value=float(price["value"]) / float(eps["value"]), unit=UNIT_RATIO, source=eps.get("source"),
            as_of=eps.get("as_of"), basis="現價 ÷ 明年共識 EPS（會計年度跟著共識那一列走，不用相對標籤）",
            detail=_consensus_detail(eps))

    # --- 反推行（單一換算尺；只印、不判）---
    asked_basis = f"市值 ÷ 換算尺（{low:g}–{high:g} 倍）；出價用市值、未扣淨現金"
    blocked = _blocked("asked_net_income", [("市值", cap)])
    if blocked is not None:
        cells["asked_net_income"] = blocked
    else:
        cells["asked_net_income"] = cell(
            "asked_net_income", value=_range(float(cap["value"]) / high, float(cap["value"]) / low), unit=UNIT_MONEY,
            currency=cap.get("currency"), as_of=price.get("as_of"), basis=asked_basis)

    blocked = _blocked("asked_net_margin", [("市值", cap), ("明年共識營收", revenue)],
                       undefined_unless_positive=[("明年共識營收", revenue)], same_currency=True)
    if blocked is not None:
        cells["asked_net_margin"] = blocked
    else:
        sales = float(revenue["value"])
        cells["asked_net_margin"] = cell(
            "asked_net_margin", value=_range(float(cap["value"]) / high / sales, float(cap["value"]) / low / sales),
            unit=UNIT_FRACTION, source=revenue.get("source"), as_of=revenue.get("as_of"),
            basis=f"{asked_basis}，再 ÷ 明年共識營收", detail=_consensus_detail(revenue))

    forward = cells["pe_next"]
    if forward["absence_kind"] is not None:
        cells["asked_vs_consensus"] = cell("asked_vs_consensus", absence_kind=forward["absence_kind"],
                                           reason=forward["reason"], detail=forward["detail"])
    else:
        cells["asked_vs_consensus"] = cell(
            "asked_vs_consensus", value=_range(forward["value"] / high, forward["value"] / low), unit=UNIT_RATIO,
            source=forward["source"], as_of=forward["as_of"],
            basis=f"明年共識本益比 ÷ 換算尺（{low:g}–{high:g} 倍）＝現價要求的淨利 ÷ 明年共識淨利", detail=forward["detail"])

    if tuple(cells) != SCREEN_CELLS:  # 封閉清單：多一格、少一格、換順序都是程式錯
        raise ThreeLinesInputError(f"快篩欄位與 SCREEN_CELLS 不一致：{tuple(cells)}")
    context = {name: {**_consensus_detail(obs), "as_of": _iso(obs.get("as_of")), "currency": obs.get("currency")}
               for name, obs in (("eps", eps), ("revenue", revenue)) if not _absent(obs)}
    return {"ticker": inputs.get("ticker"), "company_id": inputs.get("company_id"), "cells": cells,
            "consensus_context": context}


# ---------------------------------------------------------------------------
# 整張表
# ---------------------------------------------------------------------------

def cell_counts(rows: Iterable[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    """每一格：幾檔有值、各種缺席各幾檔。**只印、不設門檻**——它是會自己出現的計數器，不是驗收線。"""
    counts: dict[str, dict[str, Any]] = {key: {"valued": 0, "absent": {}} for key in SCREEN_CELLS}
    for row in rows:
        for key in SCREEN_CELLS:
            kind = row["cells"][key].get("absence_kind")
            if kind is None:
                counts[key]["valued"] += 1
            else:
                counts[key]["absent"][kind] = counts[key]["absent"].get(kind, 0) + 1
    return counts


def stale_cells(rows: Iterable[Mapping[str, Any]], today: date, stale_after_days: int) -> int:
    """有值、但 `as_of` 比今天舊超過 `stale_after_days` 天的格數——舊資料不擋，但要自己說話。日期讀不懂也算舊。"""
    stale = 0
    for row in rows:
        for one in row["cells"].values():
            if one.get("absence_kind") is not None or not one.get("as_of"):
                continue
            try:
                age = (today - date.fromisoformat(str(one["as_of"])[:10])).days
            except ValueError:
                stale += 1
                continue
            if age > stale_after_days:
                stale += 1
    return stale


def incompatible_cells(rows: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """幣別對不上的格，逐檔列出（不換算、不猜——所以要讓人看得到是哪幾檔、哪幾格）。"""
    out = []
    for row in rows:
        hit = [one for one in row["cells"].values() if one.get("absence_kind") == "inputs_incompatible"]
        if hit:
            out.append({"ticker": row.get("ticker"), "cells": [one["key"] for one in hit],
                        "currencies": {name: cur for one in hit
                                       for name, cur in (one["detail"].get("currencies") or {}).items()}})
    return out


def screen_table(rows: Sequence[Mapping[str, Any]], yardstick: Mapping[str, Any], *, today: date,
                 stale_after_days: int = 14, source_note: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """整張快篩表。**列序固定照代號**（輸入順序不影響輸出）；沒有總分、沒有名次。"""
    low, high = check_yardstick(yardstick)
    ordered = sorted((dict(row) for row in rows), key=lambda row: str(row.get("ticker") or ""))
    return {
        "schema_version": SCREEN_SCHEMA,
        "as_of": today.isoformat(),
        "this_is_not": list(THIS_IS_NOT),
        "yardstick": {"low": low, "high": high, "basis": yardstick.get("basis"), "as_of": _iso(yardstick.get("as_of")),
                      "review_by": _iso(yardstick.get("review_by")), "note": yardstick.get("note")},
        "yardstick_review_due": yardstick_review_due(yardstick, today),
        "cell_order": list(SCREEN_CELLS),
        "labels": dict(SCREEN_LABELS),
        "rows": ordered,
        "counts": cell_counts(ordered),
        "incompatible": incompatible_cells(ordered),
        "stale_cells": stale_cells(ordered, today, stale_after_days),
        "stale_after_days": stale_after_days,
        "source_note": dict(source_note or {}),
    }


# ---------------------------------------------------------------------------
# 文字呈現（純字串；CLI 用）
# ---------------------------------------------------------------------------

def _fmt_number(value: float, unit: str | None) -> str:
    if unit == UNIT_FRACTION:
        return f"{value * 100:.1f}%"
    if unit == UNIT_RATIO:
        return f"{value:.1f}x"
    for size, suffix in ((1e12, "兆"), (1e8, "億"), (1e4, "萬")):
        if abs(value) >= size:
            return f"{value / size:,.2f}{suffix}"
    return f"{value:,.4f}" if abs(value) < 1 else f"{value:,.2f}"  # 不到 1 元的股價（便士股換成英鎊）多印兩位


def format_cell(one: Mapping[str, Any]) -> str:
    """一格印成一小段字；缺席印「—〔哪一種缺席〕」，不印空白、不印 0。"""
    if one.get("absence_kind") is not None:
        return f"—〔{_ABSENCE_TAGS.get(one['absence_kind'], one['absence_kind'])}〕"
    value, unit = one.get("value"), one.get("unit")
    suffix = f" {one['currency']}" if unit == UNIT_MONEY and one.get("currency") else ""
    if isinstance(value, Mapping):
        return f"{_fmt_number(float(value['low']), unit)}–{_fmt_number(float(value['high']), unit)}{suffix}"
    return f"{_fmt_number(float(value), unit)}{suffix}"


def _context_text(row: Mapping[str, Any]) -> str:
    bits = []
    for name, label in (("eps", "EPS"), ("revenue", "營收")):
        one = (row.get("consensus_context") or {}).get(name)
        if one:
            bits.append(f"{label} {one.get('fiscal_label') or '年度不明'}·{one.get('analyst_count', '?')}家")
    return "／".join(bits) or "—"


def render_screen(table: Mapping[str, Any]) -> str:
    """快篩表的文字版：先印「不是什麼」與換算尺，再一檔一列，最後印每格的有值／缺席計數與幣別對不上的檔。"""
    yardstick, order = table["yardstick"], table["cell_order"]
    lines = [f"三條線快篩｜{table['as_of']}｜{len(table['rows'])} 檔（列序固定照代號，不是名次）"]
    lines += [f"- ⚠ {note}" for note in table["this_is_not"]]
    lines.append(f"- 換算尺：本益比 {yardstick['low']:g}–{yardstick['high']:g} 倍（{yardstick.get('basis')}，"
                 f"{yardstick.get('as_of')} 定、{yardstick.get('review_by')} 重看）")
    if table.get("yardstick_review_due"):
        lines.append("- ⚠ 換算尺過了重看日——請重看 config/three_lines.json 的 yardstick")
    lines.append("")
    lines.append("| 代號 | 價格日 | " + " | ".join(SCREEN_SHORT[key] for key in order) + " | 共識年度·家數 |")
    lines.append("|---|---|" + "---|" * (len(order) + 1))
    for row in table["rows"]:
        cells = row["cells"]
        lines.append(f"| {row.get('ticker')} | {cells['price'].get('as_of') or '—'} | "
                     + " | ".join(format_cell(cells[key]) for key in order) + f" | {_context_text(row)} |")
    lines.append("")
    lines.append("每一格：有值檔數｜缺席（只印，不是門檻）")
    for key in order:
        count = table["counts"][key]
        absent = "、".join(f"{kind} {n}" for kind, n in sorted(count["absent"].items())) or "無"
        lines.append(f"- {table['labels'][key]}：{count['valued']}｜{absent}")
    if table.get("incompatible"):
        lines.append("幣別對不上的（不換算、不猜）：")
        for item in table["incompatible"]:
            shown = "、".join(f"{name}＝{cur or '沒寫'}" for name, cur in item["currencies"].items())
            lines.append(f"- {item['ticker']}：{'、'.join(SCREEN_SHORT[key] for key in item['cells'])}（{shown}）")
    else:
        lines.append("幣別對不上的：0 檔")
    lines.append(f"舊於 {table['stale_after_days']} 天的格：{table['stale_cells']}")
    return "\n".join(lines)


__all__ = [
    "SCREEN_CELLS", "SCREEN_LABELS", "SCREEN_SCHEMA", "SCREEN_SHORT", "THIS_IS_NOT", "ThreeLinesInputError",
    "UNIT_FRACTION", "UNIT_MONEY", "UNIT_RATIO",
    "cell", "cell_counts", "check_yardstick", "format_cell", "incompatible_cells", "render_screen", "screen_row",
    "screen_table", "stale_cells", "yardstick_review_due",
]

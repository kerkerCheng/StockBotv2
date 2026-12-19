"""三條線賠率卡的計算核（Phase 9B Step 9B.1–9B.2，2026-12-07）——純函式，零 I/O、不連 DB。

取數在 `alpha/providers/three_lines.py`（Engine C 唯讀、名冊）；這裡只做算術與缺席語意。
plan：`docs/plans/2026-12-07-001-feat-phase9b-three-lines-card-plan.md`；詞彙：`CONCEPTS.md`「三條線賠率卡」。

## 這一檔回答什麼

**快篩**（Step 9B.1，檔案前半）：對一檔候選印**事實**（現價、距 52 週高點、市值、淨現金占市值、
EV／明年共識營收、明年共識本益比）與**反推行**——用一把泛用換算尺（本益比區間）把市值翻成「現價要求的淨利／淨利率」。

**做深卡**（Step 9B.2，檔案後半，那一段開頭有假設檔四種寫法的說明）：假設檔的契約（`validate_spec`）→ 三條線與兩面警示旗
（`compute_card`）→ 文字版（`render_card`）。假設檔只有事實與假設、**沒有任何價格欄位**；現價與共識由取數層在算的當下給。
三條線每一條都是「約現價幾倍」的區間，並排、不相除。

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
import re
import unicodedata
from datetime import date
from typing import Any, Iterable, Mapping, Sequence

from alpha.narrative.story_page import Finding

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
#: 每一格是什麼意思（白話一句；2026-12-09 使用者讀①：「那些專業數字我可能沒全部了解 EV/共識營收能代表啥」）。
#: 個股頁快篩每格底下印這一句；算式住每格的 `basis`（給查核，不上人讀的那一面）。不寫任何一檔的數字、不寫門檻。
SCREEN_PLAIN: Mapping[str, str] = {
    "price": "最後一個收盤價",
    "drawdown_52w": "比一年內最高的收盤低多少",
    "market_cap": "現在把整家公司的股票全買下來要多少錢",
    "net_cash_share": "帳上現金扣掉借款，占市值幾成；負的＝借的比手上的現金多",
    "ev_to_next_revenue": "連它的借款一起買下整家公司，要付明年營收的幾年份（分析師估的營收）",
    "pe_next": "照分析師估的明年獲利，要幾年才賺回現在的股價",
    "asked_net_income": "照一般公司的本益比換算，現價等於要它一年賺這麼多",
    "asked_net_margin": "要賺到上一格那麼多，明年營收要有幾成變成淨利",
    "asked_vs_consensus": "上面那個要求，是分析師估的明年淨利的幾倍；小於 1＝分析師估的已經夠",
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


#: 共識平均離零不到「最低到最高估計」這段寬度的這個比例，而且最低估計是虧損 → 打平附近，比值沒有意義。
#: 2026-12-19 使用者選 A：IQE.L FY2027 平均 0.00003、虧 0.0029 到賺 0.00173 GBP（0.65%）印成本益比 10,000 倍。
#: 5% 是當天定的線：同日 242 檔裡平均為正、最低是虧損的 7 列，次近的 LBRT 約 7.8%，照印倍數。
NEAR_BREAKEVEN_SHARE = 0.05


def _near_breakeven(obs: Mapping[str, Any]) -> bool:
    low, high = _num(obs.get("estimate_low")), _num(obs.get("estimate_high"))
    if low is None or high is None or not low < 0 < high:
        return False
    return abs(float(obs["value"])) < NEAR_BREAKEVEN_SHARE * (high - low)


def _decimal(value: float) -> str:
    """不用科學記號的小數（0.00003，不是 3e-05）。"""
    text = f"{value:.6f}".rstrip("0").rstrip(".")
    return text if text not in ("", "-0") else "0"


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
        if _near_breakeven(obs):
            low, high = float(obs["estimate_low"]), float(obs["estimate_high"])
            label = obs.get("fiscal_label") or name
            who = f"{obs['analyst_count']} 家" if obs.get("analyst_count") else "分析師"
            unit = f" {obs['currency']}" if obs.get("currency") else ""
            return cell(key, absence_kind="method_not_applicable",
                        reason=f"{label} 共識在打平附近（{who}從每股虧 {_decimal(-low)} 到賺 {_decimal(high)}{unit}），倍數沒有意義",
                        detail={**_consensus_detail(obs), "estimate_avg": float(obs["value"]), "estimate_low": low,
                                "estimate_high": high})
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
    if value == 0:
        return "0"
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


# ===========================================================================
# 做深卡（Step 9B.2）：假設檔的契約 → 三條線 → 兩面警示旗
# ===========================================================================
#
# 假設檔由研究 session 填，**只有事實與假設、沒有任何價格欄位**；現價與共識由取數層在算的當下給。
# 每一格必居其一（不收空白、不收「待查」這類字串）：
#   事實  {"text": 文件上的原字, "scale": 倍率, "currency", "period_end", "source": {"doc", "quote"}}
#   沒有  {"none":   {"searched": [{"doc", "where"}], "reason"}}          ← 查過、確定沒有；算術上是 0
#   缺席  {"absent": {"kind", "searched": [{"doc", "where"}], "reason"}}  ← 查不到；算術上**不是 0**（見 `compute_card`）
#   假設  {"low", "high", "scale"?, "reason", "based_on"?}
# 事實另有一種寫法——**幾格相加** {"sum": [事實, 事實, …]}：財報把一個數拆成幾列（短期借款＋一年內到期＋長期借款；選擇權＋限制股的
# 稀釋增量）時，每一列各抄原字、各附出處，加總由程式做——不讓人把心算的合計填進 `text`。只有 `SUMMABLE` 列的那幾格收；
# 每一格照單格事實的全部規則核（引文、倍率、幣別、期末日），不收巢狀、不收 none／absent、同一列不得抄兩次。
#
# 這裡只看形狀與內部一致（純）；「引文在不在原文裡」「和 Engine C 對不對得上」是取數層的兩道機械核對。
# 內部一致包含兩件 R2（2026-12-07）之後補上的事：
# - **收下的每一個欄位都有人讀。** 唯一沒有形狀的欄位是 `note`（最上層與每一格事實各一個），只收一句話；欄名像價格的地方
#   整份另外掃一次（`price_keys`）——逐塊讀只看得到讀得到的那幾層。
# - **引文自帶單位字的事實，`scale` 要和它一致**（`unit_word_scale` → `E-SCALE`）："$583 million" 配 scale 1,000 就是差一千倍。

SPEC_SCHEMA = "three_lines_spec/1"
CARD_SCHEMA = "three_lines_card/1"
UNIT_COUNT = "count"

#: 假設檔的必填區塊：缺任一塊＝拒收（塊內允許誠實缺席）。前三塊就是財報三陷阱。
SPEC_BLOCKS: tuple[str, ...] = ("cash", "ownership", "orders", "margin_history", "normal", "floor", "ceiling",
                                "guidance", "supply_clock", "track")
SPEC_HEADER: tuple[str, ...] = ("schema_version", "ticker", "currency", "balance_sheet_period_end", "period_kind")
SPEC_OPTIONAL: tuple[str, ...] = ("brief_id", "explain", "note")

#: 軌別（CONCEPTS 四類）：研究 session 宣告並附一句理由，使用者可改判；**不進任何狀態、排序、尺寸**。
TRACKS: Mapping[str, str] = {"b_track": "B 軌", "a_track": "A 軌", "cycle_timing": "週期時間差", "pass_wait": "Pass・等條件"}
#: 在手訂單可否取消（封閉字彙）。
CANCELLABILITY: tuple[str, ...] = ("cancellable", "non_cancellable", "take_or_pay", "prepaid", "mixed", "not_disclosed")
#: 事實與假設的倍率（封閉；少寫一個 0 就不在裡面）：百分比、個、千、萬、百萬、億、十億。
SCALES: tuple[float, ...] = (0.01, 1.0, 1e3, 1e4, 1e6, 1e8, 1e9)
#: 收「幾格相加」（`{"sum": [...]}`）的格子——財報上真的會拆成幾列的那幾項（2026-12-07 四檔示範卡：AXTI 的借款是三列、
#: 稀釋增量是選擇權與限制股兩列；年報把前幾大客戶各寫一個百分比）。其餘的格子（歸屬比例、最大客戶、逐年營收與淨利、指引）
#: 財報上本來就是一個數，不收。
SUMMABLE: tuple[str, ...] = (
    "cash.unrestricted_cash", "cash.short_term_investments", "cash.restricted_cash", "cash.customer_deposits",
    "cash.interest_bearing_debt", "ownership.basic_shares", "ownership.dilutive_shares", "orders.top3_customer_share",
    "orders.backlog")
#: 欄名裡帶這些字的一律當成價格欄位拒收——假設檔沒有價格，做深蒐證才不必看價格。**整份假設檔每一層的欄名都掃**（`price_keys`）。
_PRICE_KEY_HINTS: tuple[str, ...] = ("price", "market_cap", "marketcap", "mktcap", "target", "valuation", "per_share", "worth")
#: `note` 只收一句話、最長這麼多字：自由欄位一收結構（object、清單、數字），價格就能夾在裡面寫進帳。
NOTE_MAX_CHARS = 600
#: 集中度那兩格的期間（Phase 9B Step 9B.4 定版，2026-12-08）：全年還是單季要印在卡上——同一家公司單季常比全年集中得多
#: （AEHR 全年最大客戶 26%、最近一季 47.5%；當時只寫在不印的 note 裡）。`fiscal_label` 在這兩格只收「年份＋期間」這一種寫法：
#: 卡面印它，自由文字會把價格夾帶進卡面。
CONCENTRATION_CELLS: tuple[str, ...] = ("orders.top_customer_share", "orders.top3_customer_share")
PERIOD_LABEL = re.compile(r"^(FY)?\d{4}\s?年?\s?(全年|上半年|下半年|前三季|前九個月|第[一二三四]季|Q[1-4])\s?(單季)?$")


def scale_text(scale: float) -> str:
    """倍率印給人看：1,000、1,000,000（不印 1e+06）；小於 1 的（百分比的 0.01）照原樣。"""
    return f"{scale:,.0f}" if scale >= 1 else f"{scale:g}"

CARD_THIS_IS_NOT: tuple[str, ...] = (
    "不是目標價：三條線只講「約現價的幾倍」與營業量（營收、淨利、淨利率），沒有每股價位、沒有「值多少」的金額",
    "三條線並排、不相除：沒有單一的賠率數字、沒有綜合分數",
    "不是可開的前提、不排名、不給尺寸：買不買、買多少由你判斷",
    "事實附逐字出處、假設是研究 session 填的（附理由）；全部加減乘除由程式做，改假設就是新的一版",
)

CARD_LABELS: Mapping[str, str] = {
    "own_net_cash": "自有淨現金", "cash_credit": "計入三條線的現金", "diluted_shares": "稀釋後股數（普通股）",
    "listed_units": "稀釋後的掛牌單位數", "diluted_market_cap": "稀釋後市值", "paid_base": "出價（稀釋後市值 − 計入的現金）",
    "floor": "安全墊（約現價幾倍）", "asked_net_income": "現價要求的淨利",
    "asked_revenue_normal_margin": "現價要求的營收（常態淨利率）",
    "asked_revenue_consensus_margin": "現價要求的營收（共識淨利率）",
    "consensus_net_margin": "明年共識淨利率", "versus": "現價要求的營收是它的幾倍", "ceiling": "做滿天花板（約現價幾倍）",
}

#: 負號的三種寫法：連字號、數學負號（U+2212）、en dash（U+2013）——瑞典年報的損益表把虧損印成「–195,782」
#: （2026-12-10 SIVE.ST 2020、2021 年報；只認前兩種時那兩年的虧損抄不進來）。
_MINUS = "-−–"
_NUMBER = re.compile(r"^\(?\s*[" + _MINUS + r"]?\d[\d,]*(?:\.\d+)?\s*\)?$")


def parse_number(text: Any) -> float:
    """文件上的數字原字 → 數。認得千分位與括號負數；其餘（單位、幣別符號、文字）一律拒絕——單位寫在 `scale`，不猜。

    括號裡貼著括號的空白照收：台灣財報的抽字把負數印成「( 651,195 )」（2026-12-08 富喬 2023 年的虧損抄不進來——
    當時只收得進不帶括號的 "651,195"，會把虧損年記成獲利；對稱的那一面是 `bracketed_in_quote`）。負號三種寫法見 `_MINUS`。
    """
    raw = unicodedata.normalize("NFKC", text).strip() if isinstance(text, str) else ""  # 日文、中文財報的全形數字照收
    if not _NUMBER.match(raw):
        raise ThreeLinesInputError(f"text 必須是文件上的數字原字（例：\"1,552,929\"、\"(12.3)\"、\"( 651,195 )\"），收到 {text!r}")
    if raw.startswith("(") != raw.endswith(")"):  # 只抄半邊括號＝正負號讀不出來（結案 R2 F3：「( 55」原本讀成 +55）
        raise ThreeLinesInputError(f"text 的括號要成對（負數連兩邊括號照原文抄：\"( 651,195 )\"），收到 {text!r}")
    inner = raw.strip("()").strip()
    negative = (raw.startswith("(") and raw.endswith(")")) or inner.startswith(tuple(_MINUS))
    return (-1.0 if negative else 1.0) * float(inner.lstrip(_MINUS).replace(",", ""))


def _spaced(text: str) -> str:
    """比對數字用：全半形（NFKC）＋空白收成一格。**不拿掉空白**——表格裡相鄰的兩個數會黏成一個。"""
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text)).strip()


def _whole_number(needle: str) -> str:
    """一個數的 regex，連同它前後的邊界：前面不接數字或小數點／千分位，後面不接數字、也不接「點或逗號＋數字」。"""
    return r"(?<![\d.,])" + re.escape(needle) + r"(?![\d]|[.,]\d)"


#: 括號裡貼在數字前的幣別符號：台灣財報抽字把負數印成「( $ 236,986 )」（2026-12-10 環宇 2025 年度損益表）——比對數字時拿掉
#: 符號、括號與空白照留，否則只抄數字擋不住（被當成正數）、連括號抄又對不上引文
_BRACKET_CURRENCY = re.compile(r"\((\s*)[$€£¥₩]\s*")


def _drop_bracket_currency(text: str) -> str:
    return _BRACKET_CURRENCY.sub(r"(\1", text)


def number_in_quote(text: str, quote: str) -> bool:
    """`text` 是不是以**完整的一個數**出現在引文裡（"17.5" 不算出現在 "117.5" 或 "17.52" 裡）。"""
    needle = _spaced(text)
    return bool(needle) and re.search(_whole_number(needle), _drop_bracket_currency(_spaced(quote))) is not None


def bracketed_in_quote(text: Any, quote: Any) -> bool:
    """引文裡這個數是不是**每一次出現**都被括號包著（財報的負數寫法：「(259)」「( 651,195 )」），而 `text` 沒把括號抄下來。

    `text` 自己帶括號或負號時不問（它已經是負數）；同一個數在引文裡有一次沒被包住就不算——寧可少擋，不替模稜兩可的引文下判斷。
    """
    needle = _spaced(text) if isinstance(text, str) else ""
    if not needle or not isinstance(quote, str) or needle.startswith(("(", *_MINUS)):
        return False
    body = _drop_bracket_currency(_spaced(quote))
    hits = [(hit.start(), hit.end()) for hit in re.finditer(_whole_number(needle), body)]
    return bool(hits) and all(re.search(r"\(\s*$", body[:start]) and re.match(r"\s*\)", body[end:]) for start, end in hits)


#: 引文裡**緊跟在數字後面**的單位字 → 倍率。只收不會認錯的寫法（單一字母的 m／k／b 不收）；組得出來但 `SCALES` 沒有的
#: （千萬、兆）當成沒寫單位——不拿一個填不進去的倍率擋人。
_UNIT_WORDS: Mapping[str, float] = {
    "billion": 1e9, "billions": 1e9, "bn": 1e9, "million": 1e6, "millions": 1e6, "mn": 1e6, "thousand": 1e3, "thousands": 1e3,
    "十億": 1e9, "十亿": 1e9, "億": 1e8, "亿": 1e8, "百萬": 1e6, "百万": 1e6, "萬": 1e4, "万": 1e4, "千": 1e3, "仟": 1e3,
}
_UNIT_AFTER = re.compile(r"\s*(?:([A-Za-z]+)|([十百千仟萬万億亿兆]+))")


def unit_word_scale(text: str, quote: str) -> float | None:
    """引文裡這個數後面緊跟著的單位字代表的倍率（"$ 333 million" → 1e6；「1,750 千元」→ 1e3）。

    沒有單位字、認不得、或同一個數在引文裡出現幾次而單位不一樣，都回 None（＝這一格的倍率沒有自帶的佐證）。
    表格裡的數通常不帶單位（單位寫在表頭）——那種靠「同一份出處檔的倍率要一致」與第二道對帳把關。
    """
    needle = _spaced(text) if isinstance(text, str) else ""
    if not needle or not isinstance(quote, str):
        return None
    body = _spaced(quote)
    found: set[float | None] = set()
    for hit in re.finditer(_whole_number(needle), body):
        tail = _UNIT_AFTER.match(body, hit.end())
        word = (tail.group(1) or tail.group(2)) if tail else None
        found.add(_UNIT_WORDS.get(word.lower()) if word else None)
    return next(iter(found)) if len(found) == 1 else None


#: 帶數字的那一段引文，數字以外至少要有這麼多個字母——只抄一格數字，指不出它是哪一列。漢字、韓文、日文假名這類全形字
#: 一個算兩個（`_context_letters`）：一個字就是一個詞素或音節，「營收」「매출액」已經指得出是哪一列
#: （2026-12-10 GIGAVIS 年報的「매출액」三個音節被擋——當初只照英文列名定這個數）。
QUOTE_CONTEXT_MIN = 4
_ELLIPSIS = re.compile(r"…|\.\.\.|⋯")


def _plain(text: str) -> str:
    """全半形（NFKC）＋彎引號拉直——和 `story_page.normalize_for_match` 同一套，但**留著空白**（數字的邊界靠它）。"""
    plain = unicodedata.normalize("NFKC", text)
    return plain.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')


def _flexible(text: str) -> str:
    """一段文字 → 逐字相符、字與字之間空白可有可無的 regex（原文斷行、表格對齊的空白不算差異）。"""
    return r"\s*".join(re.escape(ch) for ch in text if not ch.isspace())


def _context_letters(text: str) -> int:
    """引文裡數字以外的字母數：全形（East Asian Wide）的字一個算兩個，其餘字母一個算一個。"""
    return sum(2 if unicodedata.east_asian_width(ch) == "W" else 1 for ch in text if ch.isalpha())


def number_in_document(text: str, quote: str, document: str) -> bool:
    """`text` 是不是以完整的一個數、**連同引文裡它所在的那一段**逐字出現在出處全文裡。

    只查「引文在不在全文裡」不夠：引文把 "1,552,929" 抄短成 "1,552" 時，拿掉空白的全文照樣含有它，而這正是差一千倍的那種錯。
    這裡把數字前後的邊界一起比，所以抄短、抄長、少一位都對不上；數字還要和它的列名在同一段（刪節號「…」不得把兩者隔開），
    否則列名在第一頁、數字在第九頁也會過。
    """
    needle = _spaced(text)
    if not needle:
        return False
    body, whole = _drop_bracket_currency(_plain(document)), _whole_number(needle)
    for segment in _ELLIPSIS.split(_drop_bracket_currency(_plain(quote))):
        for found in re.finditer(whole, segment):
            before, after = segment[:found.start()], segment[found.end():]
            if _context_letters(before + after) < QUOTE_CONTEXT_MIN:
                continue
            pattern = ((_flexible(before) + r"\s*") if before.strip() else "") + whole + (
                (r"\s*" + _flexible(after)) if after.strip() else "")
            if re.search(pattern, body):
                return True
    return False


def _price_like(key: Any) -> bool:
    return any(hint in str(key).lower() for hint in _PRICE_KEY_HINTS)


def price_keys(node: Any, path: str = "", *, top: bool = True) -> list[str]:
    """整份假設檔裡**欄名像價格**的地方（任何一層，清單裡的 object 也算）→ 路徑清單。

    逐塊讀的時候只看得到「讀得到的那幾層」；一個沒被逐欄檢查的欄位（R2：`note`）底下塞什麼都不會被看到，所以整份另外掃一次。
    最上層 `explain` 的鍵不掃：它們是警告代號（"recon:cash"、"scale:<出處檔路徑>"），不是欄名。
    """
    out: list[str] = []
    if isinstance(node, Mapping):
        for key, value in node.items():
            if top and key == "explain":
                continue
            where = f"{path}.{key}" if path else str(key)
            if _price_like(key):
                out.append(where)
            out += price_keys(value, where, top=False)
    elif isinstance(node, list):
        for index, item in enumerate(node):
            out += price_keys(item, f"{path}[{index}]", top=False)
    return out


class _SpecReader:
    """假設檔 → 正規化的模型＋檢查結果（`Finding`：E 開頭拒收、W 開頭照印）。任何形狀都不 raise——全部變成一條 finding。"""

    def __init__(self, spec: Any, min_margin_years: int) -> None:
        self.findings: list[Finding] = []
        self.inputs: list[dict[str, Any]] = []
        self.min_years = int(min_margin_years)
        self.spec: Mapping[str, Any] = spec if isinstance(spec, Mapping) else {}
        self.currency: str | None = None
        self.bs_end: str | None = None
        if not isinstance(spec, Mapping):
            self.error("E-SHAPE", "假設檔必須是一個 JSON object")

    # ---- 小工具 ----
    def error(self, code: str, message: str) -> None:
        self.findings.append(Finding(code, message))

    def keys(self, node: Mapping[str, Any], allowed: Sequence[str], path: str) -> None:
        for key in node:
            if key in allowed or _price_like(key):  # 像價格的欄名：`read()` 開頭掃整份時已經報過 E-PRICE
                continue
            self.error("E-SHAPE", f"{path}.{key}：不認得的欄位" if path else f"{key}：不認得的欄位")

    def note(self, node: Mapping[str, Any], path: str) -> None:
        """`note` 是給人看的一句話：只收字串。object、清單、數字一律拒收——自由欄位一收結構，價格就能夾在裡面寫進帳。"""
        value, where = node.get("note"), f"{path}.note" if path else "note"
        if value is None:
            return
        if not isinstance(value, str):
            self.error("E-SHAPE", f"{where}：只收一句話（字串），收到 {type(value).__name__}——結構化的內容不放 note")
        elif len(value) > NOTE_MAX_CHARS:
            self.error("E-SHAPE", f"{where}：最長 {NOTE_MAX_CHARS} 個字，收到 {len(value)} 個字")

    def sentence(self, node: Any, key: str, path: str) -> str | None:
        value = node.get(key) if isinstance(node, Mapping) else None
        if not isinstance(value, str) or not value.strip():
            self.error("E-SHAPE", f"{path}.{key}：必填的一句話")
            return None
        return value.strip()

    def day(self, value: Any, path: str) -> str | None:
        try:
            if not isinstance(value, str):
                raise ValueError
            return date.fromisoformat(value).isoformat()
        except ValueError:
            self.error("E-SHAPE", f"{path}：要寫成 YYYY-MM-DD，收到 {value!r}")
            return None

    def source(self, node: Any, path: str) -> dict[str, str] | None:
        if not isinstance(node, Mapping) or not all(isinstance(node.get(k), str) and node[k].strip() for k in ("doc", "quote")):
            self.error("E-FACT", f"{path}.source：要有 doc（library/raw/ 節錄檔的相對路徑）與 quote（逐字引文）")
            return None
        self.keys(node, ("doc", "quote"), f"{path}.source")
        return {"doc": node["doc"].strip(), "quote": node["quote"]}

    def searched(self, body: Any, path: str) -> list[dict[str, str]]:
        rows = body.get("searched") if isinstance(body, Mapping) else None
        ok = isinstance(rows, list) and rows and all(
            isinstance(row, Mapping) and all(isinstance(row.get(k), str) and row[k].strip() for k in ("doc", "where"))
            for row in rows)
        if not ok:
            self.error("E-ABSENT", f"{path}：要寫 searched——查過哪份文件（doc）的哪一節（where）；沒查過不算「沒有」也不算「缺席」")
            return []
        for index, row in enumerate(rows):
            self.keys(row, ("doc", "where"), f"{path}.searched[{index}]")
        return [{"doc": row["doc"].strip(), "where": row["where"].strip()} for row in rows]

    def declared(self, node: Any, path: str, forms: Sequence[str], kind: str) -> dict[str, Any] | None:
        """`none`（查過、沒有）或 `absent`（查不到）的宣告；兩種都不是就回 None。"""
        from alpha.absence import ABSENCE_KINDS

        if not isinstance(node, Mapping) or not ({"none", "absent"} & set(node)):
            return None
        form = "absent" if "absent" in node else "none"
        self.keys(node, (form,), path)
        body = node[form]
        if not isinstance(body, Mapping):
            self.error("E-ABSENT", f"{path}.{form}：要是 object（searched、reason）")
            body = {}
        self.keys(body, ("kind", "searched", "reason") if form == "absent" else ("searched", "reason"), f"{path}.{form}")
        entry: dict[str, Any] = {"path": path, "kind": kind, "form": form, "value": 0.0 if form == "none" else None,
                                 "searched": self.searched(body, f"{path}.{form}"),
                                 "reason": self.sentence(body, "reason", f"{path}.{form}")}
        if form == "absent":
            entry["absence_kind"] = body.get("kind")
            if body.get("kind") not in ABSENCE_KINDS:
                self.error("E-ABSENT", f"{path}.absent.kind：{body.get('kind')!r} 不在缺席的封閉字彙裡（{sorted(ABSENCE_KINDS)}）")
        if form not in forms:
            self.error("E-SHAPE", f"{path}：這一格不能宣告 {form}")
        self.inputs.append(entry)
        return entry

    def invalid(self, path: str, kind: str, message: str) -> dict[str, Any]:
        self.error("E-SHAPE", f"{path}：{message}")
        entry = {"path": path, "kind": kind, "form": "invalid", "value": None}
        self.inputs.append(entry)
        return entry

    def fact(self, node: Any, path: str, *, kind: str, forms: Sequence[str] = ("fact", "none", "absent"),
             period_end: str | None = None, domain: str = "non_negative") -> dict[str, Any]:
        """一格事實（或它的 none／absent 宣告）。`kind`：money（金額）｜count（股數）｜fraction（比例）。"""
        entry = self.declared(node, path, forms, kind)
        if entry is not None:
            return entry
        if not isinstance(node, Mapping):
            return self.invalid(path, kind, "要嘛是事實（text＋scale＋source），要嘛宣告 none 或 absent（帶 searched）——不收空白或「待查」這類字串")
        if "sum" in node:
            if path not in SUMMABLE:
                return self.invalid(path, kind, "這一格不收 sum（幾格相加）——抄財報上的那一個數"
                                                if ".sum[" not in path else "sum 裡不能再放 sum")
            return self.summed(node, path, kind=kind, period_end=period_end, domain=domain)
        self.keys(node, ("text", "scale", "currency", "period_end", "source", "fiscal_label", "note"), path)
        self.note(node, path)
        label = node.get("fiscal_label")
        concentration = path.split(".sum[")[0] in CONCENTRATION_CELLS
        if label is not None and not (isinstance(label, str) and label.strip()):
            self.error("E-SHAPE", f"{path}.fiscal_label：要是一句話（字串），收到 {type(label).__name__}")
        elif label is not None and concentration and not PERIOD_LABEL.match(label.strip()):
            self.error("E-SHAPE", f"{path}.fiscal_label：集中度的期間只收「2025 全年」「FY2026 全年」「2026Q3 單季」「2026 前三季」"
                                  f"這類寫法（卡面會印它），收到 {label!r}")
        entry = {"path": path, "kind": kind, "form": "fact", "value": None, "text": node.get("text"),
                 "scale": node.get("scale"), "currency": node.get("currency"), "period_end": None,
                 "source": self.source(node.get("source"), path)}
        if concentration and isinstance(label, str) and PERIOD_LABEL.match(label.strip()):
            entry["fiscal_label"] = label.strip()
        self.inputs.append(entry)
        scale = _num(node.get("scale"))
        if scale is None or scale not in SCALES:
            self.error("E-FACT", f"{path}.scale：{node.get('scale')!r} 不在允許的倍率裡（{'、'.join(scale_text(s) for s in SCALES)}）")
            scale = None
        try:
            number = parse_number(node.get("text"))
        except ThreeLinesInputError as exc:
            self.error("E-FACT", f"{path}.text：{exc}")
            number = None
        if number is not None and scale is not None:
            entry["value"] = number * scale
        # 金額在引文裡是括號包著的（財報的負數寫法），text 卻沒抄括號＝正負號反了：虧損年會被記成獲利
        if kind == "money" and number is not None and entry["source"] and bracketed_in_quote(node.get("text"), entry["source"]["quote"]):
            self.error("E-FACT", f"{path}.text：引文裡這個數是括號包著的（財報的負數寫法），text 卻抄成正數——"
                                 "連括號照原文抄（例：\"( 651,195 )\"）")
        # 引文自己寫了單位（"$583 million"、「3.5 億元」）就照它核 scale：這是唯一不必問第二個來源就能抓到「差一千倍」的地方
        word = unit_word_scale(node.get("text"), entry["source"]["quote"]) if entry["source"] and kind != "fraction" else None
        if word is not None:
            entry["unit_word_scale"] = word
            if scale is not None and word != scale:
                self.error("E-SCALE", f"{path}.scale：引文裡這個數後面寫的單位是 ×{scale_text(word)}，scale 卻填 {scale_text(scale)}"
                                      "——照原文的單位填")
        if node.get("period_end") is not None or kind == "money":
            entry["period_end"] = self.day(node.get("period_end"), f"{path}.period_end")
        if kind == "money":
            if self.currency and node.get("currency") != self.currency:
                self.error("E-CURRENCY", f"{path}.currency：{node.get('currency')!r} 和這張卡的幣別 {self.currency} 不一樣——一張卡一個幣別，不換算")
            if period_end and entry["period_end"] and entry["period_end"] != period_end:
                self.error("E-PERIOD", f"{path}.period_end：{entry['period_end']} 和同一塊的期末日 {period_end} 不一樣——不同期的數不相加減")
        elif node.get("currency") is not None:
            self.error("E-FACT", f"{path}.currency：{kind} 不是金額，不該有幣別")
        value = entry["value"]
        if value is not None:
            if kind == "fraction" and not 0 <= value <= 1:
                self.error("E-FACT", f"{path}：比例要在 0 到 1 之間（百分比的 scale 寫 0.01），算出來是 {value:g}")
            elif domain == "positive" and value <= 0:
                self.error("E-FACT", f"{path}：要是正數，算出來是 {value:g}")
            elif domain == "non_negative" and value < 0:
                self.error("E-FACT", f"{path}：不該是負數，算出來是 {value:g}")
        return entry

    def summed(self, node: Mapping[str, Any], path: str, *, kind: str, period_end: str | None, domain: str) -> dict[str, Any]:
        """幾格相加的事實（`SUMMABLE` 的格子才收）：每一格各抄原字、各附出處，加總由程式做。

        每一格走 `fact()` 的全部規則（所以引文、倍率、幣別、期末日逐格核，取數層的兩道核對也是逐格）；另外三條只有相加才有的：
        兩格以上、期末日要一樣（不同期的數不相加）、同一列不得抄兩次（重複計算）。任一格不成立＝合計沒有值，不拿剩下的幾格湊。
        「同一列」＝同一份出處檔、同一個數、引文一樣或一段包住另一段（多抄、少抄幾個字還是同一列）。寧可錯擋：兩列同額、
        列名又一個是另一個的結尾（"Loans 500"／"Other loans 500"）會被擋下，把兩段引文各自多抄一點、抄到互不包含就過。
        ⚠ 機械上擋不住的兩種重複：把小計和它的組成一起列進來（「短期借款」已含「一年內到期的長期借款」）；同一個數從文件的兩個地方
        各抄一次（資產負債表一次、附註一次，引文互不包含）。有 Engine C 可比的格子（現金、短期投資、有息負債、基本股數）靠第二道對帳的
        總額把關；沒有的（客戶預收款、在手訂單、稀釋股數、前三大占比）只靠人看——卡上那一格印「N 格相加」就是為了這個。
        """
        self.keys(node, ("sum", "note"), path)
        self.note(node, path)
        entry: dict[str, Any] = {"path": path, "kind": kind, "form": "fact", "value": None, "parts": [],
                                 "currency": self.currency if kind == "money" else None, "period_end": None}
        self.inputs.append(entry)  # 合計排在它的各格前面：讀的人先看到總數，再看組成
        rows = node.get("sum")
        if not (isinstance(rows, list) and len(rows) >= 2):
            self.error("E-FACT", f"{path}.sum：要是兩格以上的事實清單（每一格各有 text、scale、source）——只有一格就直接寫成事實")
            return entry
        parts = []
        for index, row in enumerate(rows):
            part = self.fact(row, f"{path}.sum[{index}]", kind=kind, forms=("fact",), period_end=period_end, domain=domain)
            part["part_of"] = path
            parts.append(part)
        entry["parts"] = [part["path"] for part in parts]
        facts = [part for part in parts if part.get("form") == "fact"]  # 不是事實的那幾格（none／absent／形狀不對）已經各自報過錯
        ends = sorted({str(part.get("period_end")) for part in facts})
        if len(ends) > 1:
            self.error("E-PERIOD", f"{path}.sum：各格的期末日不一樣（{'、'.join(ends)}）——不同期的數不相加")
        elif facts:
            entry["period_end"] = facts[0].get("period_end")
        labels = {part.get("fiscal_label") for part in facts}
        if path in CONCENTRATION_CELLS and len(labels) == 1 and None not in labels:  # 各格同一個期間，合計才帶它
            entry["fiscal_label"] = labels.pop()
        marks = []  # 每一格的（出處檔, 數）與去掉空白、不分大小寫的引文
        for part in facts:
            source = part.get("source") or {}
            amount = part.get("value") if part.get("value") is not None else part.get("text")
            marks.append(((str(source.get("doc") or "").replace("\\", "/"), amount),
                          "".join(str(source.get("quote") or "").split()).casefold()))
        twice = [(a, b) for a in range(len(marks)) for b in range(a + 1, len(marks))
                 if marks[a][0] == marks[b][0] and (marks[a][1] in marks[b][1] or marks[b][1] in marks[a][1])]
        for a, b in twice:
            self.error("E-FACT", f"{path}.sum：同一列抄了兩次（第 {a + 1} 格與第 {b + 1} 格：出處檔與數字一樣，引文一樣或一段包住另一段）"
                                 "——重複計算；真的是兩列同額的不同東西，就把兩段引文各自多抄一點（列名、同一列的隔壁欄），"
                                 "抄到互不包含、分得出是哪一列")
        values = [part.get("value") for part in facts]
        if len(facts) == len(parts) and len(ends) == 1 and not twice and all(value is not None for value in values):
            total = float(sum(values))
            if kind == "fraction" and total > 1:
                self.error("E-FACT", f"{path}.sum：比例加起來要在 0 到 1 之間，算出來是 {total:g}")
            else:
                entry["value"] = total
        return entry

    def assumption(self, node: Any, path: str, *, positive: bool = True, at_most_one: bool = False) -> tuple[float, float] | None:
        """一格假設：`{low, high, scale?, reason, based_on?}`，low ≤ high。回（下限, 上限）；形狀不對回 None。"""
        if not isinstance(node, Mapping):
            self.error("E-RANGE", f"{path}：假設要寫成 {{low, high, reason}}")
            return None
        self.keys(node, ("low", "high", "scale", "reason", "based_on"), path)
        low, high, scale = _num(node.get("low")), _num(node.get("high")), node.get("scale", 1.0)
        reason = self.sentence(node, "reason", path)
        if _num(scale) is None or _num(scale) not in SCALES:
            self.error("E-RANGE", f"{path}.scale：{scale!r} 不在允許的倍率裡")
            return None
        if low is None or high is None or low > high:
            self.error("E-RANGE", f"{path}：要有 low ≤ high 兩個數，收到 low={node.get('low')!r}、high={node.get('high')!r}")
            return None
        low, high = low * float(scale), high * float(scale)
        if low < 0 or (positive and low <= 0):
            self.error("E-RANGE", f"{path}：下限要{'大於 0' if positive else '不小於 0'}，收到 {low:g}")
            return None
        if at_most_one and high > 1:
            self.error("E-RANGE", f"{path}：淨利率寫成小數（0.18＝18%），上限不得超過 1，收到 {high:g}")
            return None
        based_on = node.get("based_on")
        if based_on is not None and not (isinstance(based_on, list) and all(isinstance(b, str) for b in based_on)):
            self.error("E-RANGE", f"{path}.based_on：要是字串清單（指向用到的事實）")
        self.inputs.append({"path": path, "kind": "assumption", "form": "assumption", "low": low, "high": high,
                            "reason": reason, "based_on": based_on if isinstance(based_on, list) else []})
        return low, high

    def block(self, name: str, allowed: Sequence[str]) -> Mapping[str, Any]:
        node = self.spec.get(name)
        if not isinstance(node, Mapping):
            self.error("E-SHAPE", f"{name}：要是 object")
            return {}
        self.keys(node, allowed, name)
        return node

    def reason_of(self, path: str) -> str | None:
        return next((entry.get("reason") for entry in self.inputs if entry["path"] == path), None)

    # ---- 逐塊 ----
    def read(self) -> dict[str, Any] | None:
        """讀完整份假設檔。缺區塊就停在那裡回 None（模型不成形，逐格再報只是噪音）；其餘問題全部收進 `findings`。"""
        from alpha.three_questions import PERIOD_KINDS

        spec = self.spec
        for where in price_keys(spec):
            self.error("E-PRICE", f"{where}：假設檔不得有價格、市值欄位——現價由程式在算的當下取")
        self.keys(spec, SPEC_HEADER + SPEC_OPTIONAL + SPEC_BLOCKS, "")
        self.note(spec, "")
        missing = [name for name in SPEC_BLOCKS if name not in spec]
        for name in missing:
            self.error("E-SHAPE", f"缺 {name} 這一塊——必填區塊缺一不可（塊內可以誠實宣告 none 或 absent）")
        if spec.get("schema_version") != SPEC_SCHEMA:
            self.error("E-SHAPE", f"schema_version 要是 {SPEC_SCHEMA!r}，收到 {spec.get('schema_version')!r}")
        ticker = self.sentence(spec, "ticker", "spec")
        currency = spec.get("currency")
        if isinstance(currency, str) and re.fullmatch(r"[A-Z]{3}", currency):
            self.currency = currency
        else:
            self.error("E-CURRENCY", f"currency 要是三個大寫字母的幣別代碼，收到 {currency!r}")
        self.bs_end = self.day(spec.get("balance_sheet_period_end"), "balance_sheet_period_end")
        if spec.get("period_kind") not in PERIOD_KINDS:
            self.error("E-SHAPE", f"period_kind 要是 {sorted(PERIOD_KINDS)} 之一，收到 {spec.get('period_kind')!r}")
        explain = spec.get("explain", {})
        if not (isinstance(explain, Mapping) and all(isinstance(v, str) and v.strip() for v in explain.values())):
            self.error("E-SHAPE", "explain 要是「警告代號 → 一句說明」的 object")
            explain = {}
        if spec.get("brief_id") is not None and not isinstance(spec.get("brief_id"), str):
            self.error("E-SHAPE", "brief_id 要是字串（寫的時候對著哪一版敘事——只當紀錄，不是綁定鍵）")
        if missing:
            return None

        cash_node = self.block("cash", ("unrestricted_cash", "short_term_investments", "restricted_cash",
                                        "customer_deposits", "interest_bearing_debt"))
        cash = {name: self.fact(cash_node.get(name), f"cash.{name}", kind="money", period_end=self.bs_end,
                                forms=("fact", "absent") if name == "unrestricted_cash" else ("fact", "none", "absent"))
                for name in ("unrestricted_cash", "short_term_investments", "restricted_cash", "customer_deposits",
                             "interest_bearing_debt")}

        own_node = self.block("ownership", ("basic_shares", "dilutive_shares", "attributable_share", "redemption_terms"))
        ownership = {
            "basic_shares": self.fact(own_node.get("basic_shares"), "ownership.basic_shares", kind="count",
                                      forms=("fact", "absent"), domain="positive"),
            "dilutive_shares": self.fact(own_node.get("dilutive_shares"), "ownership.dilutive_shares", kind="count"),
            "attributable_share": self.fact(own_node.get("attributable_share"), "ownership.attributable_share",
                                            kind="fraction", domain="positive"),
            "redemption_terms": self.quoted(own_node.get("redemption_terms"), "ownership.redemption_terms"),
        }

        orders_node = self.block("orders", ("top_customer_share", "top3_customer_share", "backlog", "cancellability"))
        orders = {
            "top_customer_share": self.fact(orders_node.get("top_customer_share"), "orders.top_customer_share", kind="fraction"),
            "top3_customer_share": self.fact(orders_node.get("top3_customer_share"), "orders.top3_customer_share", kind="fraction"),
            "backlog": self.fact(orders_node.get("backlog"), "orders.backlog", kind="money"),
            "cancellability": self.cancellability(orders_node.get("cancellability")),
        }

        history_node = self.block("margin_history", ("years", "short_reason"))
        years = self.margin_years(history_node)

        normal_node = self.block("normal", ("multiple", "net_margin"))
        normal = {"multiple": self.assumption(normal_node.get("multiple"), "normal.multiple"),
                  "net_margin": self.assumption(normal_node.get("net_margin"), "normal.net_margin", at_most_one=True),
                  "multiple_reason": self.reason_of("normal.multiple"),
                  "net_margin_reason": self.reason_of("normal.net_margin")}

        floor_node = self.block("floor", ("scenario", "revenue", "net_margin", "multiple"))
        floor = {"scenario": self.sentence(floor_node, "scenario", "floor"),
                 "revenue": self.assumption(floor_node.get("revenue"), "floor.revenue", positive=False),
                 "net_margin": self.assumption(floor_node.get("net_margin"), "floor.net_margin", positive=False, at_most_one=True),
                 "multiple": self.capped_multiple(floor_node.get("multiple"), "floor.multiple", normal["multiple"], cap="low")}

        ceiling = self.ceiling(spec.get("ceiling"), normal["multiple"])
        guidance = self.fact(spec.get("guidance"), "guidance", kind="money", domain="positive")
        if guidance["form"] == "fact":
            guidance["fiscal_label"] = self.sentence(spec.get("guidance"), "fiscal_label", "guidance")
        clock = self.supply_clock()

        track_node = self.block("track", ("value", "reason"))
        if track_node.get("value") not in TRACKS:
            self.error("E-SHAPE", f"track.value 要是 {sorted(TRACKS)} 之一，收到 {track_node.get('value')!r}")
        track = {"value": track_node.get("value"), "reason": self.sentence(track_node, "reason", "track")}

        return {"ticker": ticker, "currency": self.currency, "balance_sheet_period_end": self.bs_end,
                "period_kind": spec.get("period_kind"), "brief_id": spec.get("brief_id"), "explain": dict(explain),
                "cash": cash, "ownership": ownership, "orders": orders, "margin_years": years, "normal": normal,
                "floor": floor, "ceiling": ceiling, "guidance": guidance, "supply_clock": clock, "track": track}

    def quoted(self, node: Any, path: str) -> dict[str, Any]:
        """只有引文、沒有數字的事實（贖回條款）：`{summary, source}`，或宣告 none／absent。"""
        entry = self.declared(node, path, ("fact", "none", "absent"), "text")
        if entry is not None:
            return entry
        if not isinstance(node, Mapping):
            return self.invalid(path, "text", "要嘛寫 summary＋source，要嘛宣告 none 或 absent（帶 searched）")
        self.keys(node, ("summary", "source"), path)
        entry = {"path": path, "kind": "text", "form": "fact", "value": None,
                 "summary": self.sentence(node, "summary", path), "source": self.source(node.get("source"), path)}
        self.inputs.append(entry)
        return entry

    def cancellability(self, node: Any) -> dict[str, Any]:
        path = "orders.cancellability"
        entry = self.declared(node, path, ("fact", "absent"), "vocabulary")
        if entry is not None:
            return entry
        if not isinstance(node, Mapping):
            return self.invalid(path, "vocabulary", "要寫 value（封閉字彙）＋source，或宣告 absent（帶 searched）")
        value = node.get("value")
        self.keys(node, ("value", "searched") if value == "not_disclosed" else ("value", "source"), path)
        if value not in CANCELLABILITY:
            self.error("E-SHAPE", f"{path}.value 要是 {list(CANCELLABILITY)} 之一，收到 {value!r}")
        entry = {"path": path, "kind": "vocabulary", "form": "fact", "value": None, "choice": value}
        if value == "not_disclosed":  # 「公司沒揭露」也要說查過哪裡——它不是預設值
            entry["searched"] = self.searched(node, path)
        else:
            entry["source"] = self.source(node.get("source"), path)
        self.inputs.append(entry)
        return entry

    def margin_years(self, node: Mapping[str, Any]) -> list[dict[str, Any]]:
        rows = node.get("years") if node else None
        if node and not isinstance(rows, list):
            self.error("E-SHAPE", "margin_history.years：要是逐年的清單")
        out: list[dict[str, Any]] = []
        for index, row in enumerate(rows if isinstance(rows, list) else []):
            path = f"margin_history.years[{index}]"
            if not isinstance(row, Mapping):
                self.error("E-SHAPE", f"{path}：要是 object")
                continue
            self.keys(row, ("fiscal_label", "period_end", "revenue", "net_income"), path)
            end = self.day(row.get("period_end"), f"{path}.period_end")
            out.append({"fiscal_label": self.sentence(row, "fiscal_label", path), "period_end": end,
                        "revenue": self.fact(row.get("revenue"), f"{path}.revenue", kind="money", forms=("fact",),
                                             period_end=end, domain="positive"),
                        "net_income": self.fact(row.get("net_income"), f"{path}.net_income", kind="money", forms=("fact",),
                                                period_end=end, domain="any")})
        ends = [row["period_end"] for row in out if row["period_end"]]
        if ends != sorted(set(ends)):
            self.error("E-SHAPE", "margin_history.years：要照期末日由舊到新、不重複")
        short = node.get("short_reason") if node else None  # 寫了就一定讀（年數夠的時候也讀）——不留一格沒人檢查的欄位
        reason = None if short is None else self.declared(short, "margin_history.short_reason", ("absent",), "text")
        if short is not None and reason is None:
            self.error("E-ABSENT", "margin_history.short_reason：要寫成 absent 的宣告（kind、searched、reason）")
        elif node and len(out) < self.min_years and reason is None:
            self.error("E-ABSENT", f"margin_history：只有 {len(out)} 年、不到 {self.min_years} 年——要在 short_reason 宣告 absent"
                                   "（查過哪裡、為什麼沒有更早的年度）")
        return out

    def capped_multiple(self, node: Any, path: str, normal: tuple[float, float] | None, *, cap: str) -> tuple[float, float] | None:
        """情境自帶的倍數：**只能往保守調**。安全墊的上限不得高於常態區間下緣；天花板的上限不得高於常態區間上緣。"""
        if node is None:
            return None
        own = self.assumption(node, path)
        if own is not None and normal is not None:
            limit = normal[0] if cap == "low" else normal[1]
            if own[1] > limit:
                self.error("E-MULTIPLE", f"{path}：上限 {own[1]:g} 倍高過常態區間的{'下緣' if cap == 'low' else '上緣'} {limit:g} 倍——"
                                         "倍數只能往保守調，不准假設倍數擴張")
        return own

    def ceiling(self, node: Any, normal: tuple[float, float] | None) -> list[dict[str, Any]]:
        if "ceiling" in self.spec and not (isinstance(node, list) and node):
            self.error("E-SHAPE", "ceiling：要是一個以上的做滿情境")
        out: list[dict[str, Any]] = []
        for index, row in enumerate(node if isinstance(node, list) else []):
            path = f"ceiling[{index}]"
            if not isinstance(row, Mapping):
                self.error("E-SHAPE", f"{path}：要是 object")
                continue
            self.keys(row, ("name", "requires", "by", "revenue", "net_margin", "multiple"), path)
            out.append({"name": self.sentence(row, "name", path), "requires": self.sentence(row, "requires", path),
                        "by": self.sentence(row, "by", path),
                        "revenue": self.assumption(row.get("revenue"), f"{path}.revenue"),
                        "net_margin": self.assumption(row.get("net_margin"), f"{path}.net_margin", at_most_one=True),
                        "multiple": self.capped_multiple(row.get("multiple"), f"{path}.multiple", normal, cap="high")})
        names = [row["name"] for row in out if row["name"]]
        if len(names) != len(set(names)):
            self.error("E-SHAPE", "ceiling：情境的 name 不得重複")
        return out

    def clock_item(self, node: Any, path: str, who_key: str) -> dict[str, Any]:
        if not isinstance(node, Mapping):
            return self.invalid(path, "date", "要是 object（日期、原文怎麼寫、出處、watch_id）")
        self.keys(node, (who_key, "date", "as_written", "source", "watch_id"), path)
        entry = {"path": path, "kind": "date", "form": "fact", "value": None, who_key: self.sentence(node, who_key, path),
                 "date": self.day(node.get("date"), f"{path}.date"), "as_written": self.sentence(node, "as_written", path),
                 "source": self.source(node.get("source"), path), "watch_id": node.get("watch_id")}
        if not isinstance(node.get("watch_id"), str) or not node["watch_id"].strip():
            self.error("E-WATCH", f"{path}.watch_id：日期寫下的那一刻就要登記等待——先登記 watch，再把編號填進來")
        self.inputs.append(entry)
        return entry

    def supply_clock(self) -> dict[str, Any]:
        block = self.block("supply_clock", ("rivals", "own_qualification"))
        rivals_node = block.get("rivals")
        declared = self.declared(rivals_node, "supply_clock.rivals", ("fact", "none", "absent"), "date")
        rivals: list[dict[str, Any]] = []
        if declared is None:
            if not (isinstance(rivals_node, list) and rivals_node):
                self.error("E-SHAPE", "supply_clock.rivals：要是對手新產能的清單，或宣告 none／absent（帶 searched）")
            for index, row in enumerate(rivals_node if isinstance(rivals_node, list) else []):
                rivals.append(self.clock_item(row, f"supply_clock.rivals[{index}]", "who"))
        own_node = block.get("own_qualification")
        own = self.declared(own_node, "supply_clock.own_qualification", ("fact", "none", "absent"), "date")
        if own is None:
            own = self.clock_item(own_node, "supply_clock.own_qualification", "what")
        return {"rivals": rivals, "rivals_declared": declared, "own_qualification": own}


def validate_spec(spec: Any, *, min_margin_years: int = 5) -> list[Finding]:
    """假設檔的形狀與內部一致（純）。回 `Finding` 清單：E 開頭＝拒收，W 開頭＝照印。"""
    reader = _SpecReader(spec, min_margin_years)
    reader.read()
    return reader.findings


def spec_inputs(spec: Any, *, min_margin_years: int = 5) -> list[dict[str, Any]]:
    """假設檔裡的每一格（事實／假設／none／absent），照閱讀順序——取數層拿它逐格核引文，卡片拿它印「哪些是事實、哪些是假設」。"""
    reader = _SpecReader(spec, min_margin_years)
    reader.read()
    return reader.inputs


def _known(entry: Mapping[str, Any]) -> float | None:
    """算術上用的值：事實用它的值、`none` 是 0、缺席（或形狀不對）是 None——**缺席不是 0**。"""
    return entry.get("value") if entry.get("form") in ("fact", "none") else None


def _span(low: float, high: float, *, unit: str, key: str, currency: str | None = None, basis: str | None = None,
          as_of: Any = None, detail: Mapping[str, Any] | None = None) -> dict[str, Any]:
    one = cell(key, value=_range(low, high), unit=unit, currency=currency, basis=basis, as_of=as_of, detail=detail)
    one["label"] = CARD_LABELS.get(key, key)
    return one


def _gone(key: str, absence_kind: str, reason: str, detail: Mapping[str, Any] | None = None) -> dict[str, Any]:
    one = cell(key, absence_kind=absence_kind, reason=reason, detail=detail)
    one["label"] = CARD_LABELS.get(key, key)
    return one


#: 週期高峰利潤那一塊的作法（2026-12-08 使用者選 C；`config/three_lines.json` 的 `peak_margin_flag.mode` 釘著同一個字）
PEAK_MARGIN_MODE = "numbers_only"


def _peak_margin(years: Sequence[Mapping[str, Any]], consensus_next: Mapping[str, Any]) -> dict[str, Any]:
    """週期高峰利潤：**不亮燈，三個數並排**——最新完整年度的淨利率、分析師估明年的淨利率（`consensus_next`，和 ② 同一個數）、
    之前各年的中位數；另附逐年淨利率、最新對中位數的倍數與差幾個百分點。

    2026-12-08 使用者選 C（plan Step 9B.4）：「在高峰是事實 不過我們原本就是買那件事吧」——押的就是獲利不回到從前，
    門檻燈分不出高峰和新常態、押對的反而最會亮；是不是高峰由故事「夢醒」那一節判斷。所以這一塊永遠沒有 `raised`。"""
    series = [{"fiscal_label": row["fiscal_label"], "period_end": row["period_end"],
               "net_margin": row["net_income"]["value"] / row["revenue"]["value"]} for row in years]
    out: dict[str, Any] = {"status": PEAK_MARGIN_MODE, "series": series, "consensus_next": dict(consensus_next),
                           "rule": "最新一年的淨利率，對「卡上列出的其餘年度」的中位數（不含最新一年）；分析師估明年的並排、不比門檻"}
    if series:
        out["latest"] = series[-1]
    if len(series) < 2:
        return {**out, "absence_kind": "insufficient_evidence", "reason": f"只有 {len(series)} 年，比不出高低"}
    latest, base = series[-1], sorted(row["net_margin"] for row in series[:-1])
    middle = len(base) // 2
    median = base[middle] if len(base) % 2 else (base[middle - 1] + base[middle]) / 2
    out.update(latest=latest, baseline_median=median, baseline_years=len(base),
               diff_pp=(latest["net_margin"] - median) * 100)
    if median > 0:
        out["multiple_of_baseline"] = latest["net_margin"] / median
    else:
        out.update(multiple_of_baseline=None, multiple_reason="基期虧損（中位數 ≤ 0），倍數沒有定義")
    return out


def _supply_clock(clock: Mapping[str, Any]) -> dict[str, Any]:
    """供給時鐘撞車：最早的對手落地日 ≤ 本檔驗證日。**任一邊缺席＝這面旗缺席，不是沒亮。**"""
    rule = "最早的對手新產能落地日 ≤ 本檔的驗證日"
    declared, own, rivals = clock.get("rivals_declared"), clock.get("own_qualification") or {}, clock.get("rivals") or []
    if declared is not None and declared["form"] == "absent":
        return {"raised": None, "rule": rule, "absence_kind": declared.get("absence_kind"),
                "reason": f"對手新產能查不到：{declared.get('reason')}"}
    if own.get("form") == "absent":
        return {"raised": None, "rule": rule, "absence_kind": own.get("absence_kind"),
                "reason": f"本檔的驗證日查不到：{own.get('reason')}"}
    if own.get("form") == "none":
        return {"raised": None, "rule": rule, "absence_kind": "method_not_applicable",
                "reason": f"本檔沒有待驗證的日子（{own.get('reason')}）——沒有東西可以比"}
    if declared is not None:  # none：查過、沒有對手新產能
        return {"raised": False, "rule": rule, "reason": f"查過、沒有同層對手的新產能：{declared.get('reason')}",
                "own_qualification": {k: own.get(k) for k in ("what", "date", "as_written", "watch_id")}}
    dated = [row for row in rivals if row.get("date")]
    if not dated or not own.get("date"):
        return {"raised": None, "rule": rule, "absence_kind": "upstream_unavailable", "reason": "日期的形狀不對，比不了"}
    first = min(dated, key=lambda row: row["date"])
    return {"raised": first["date"] <= own["date"], "rule": rule,
            "earliest_rival": {k: first.get(k) for k in ("who", "date", "as_written", "watch_id")},
            "own_qualification": {k: own.get(k) for k in ("what", "date", "as_written", "watch_id")},
            "rivals": len(dated)}


def compute_card(spec: Any, market: Mapping[str, Any], *, min_margin_years: int = 5) -> dict[str, Any]:
    """假設檔＋當下的現價與共識 → 三條線、兩面警示旗、口徑與財報三陷阱。**全部區間對區間；程式不取中點。**

    算式（口徑也印在卡上）：
    - 自有淨現金＝（不受限現金＋短期投資 − 客戶預收款 − 有息負債）× 歸屬比例；受限現金不算。
    - 稀釋後市值＝現價 × （基本股數＋稀釋股數）÷ 一個掛牌單位代表的普通股數；計入的現金＝max(自有淨現金, 0)；出價＝稀釋後市值 − 計入的現金。
      （財報與假設檔的股數是**普通股**，現價是**掛牌單位**的——掛的是存託憑證時兩者差一個比率。比率由取數層從名冊帶進來
      （`market["listed_unit"]`）；沒有它三條線一律不算，不當成 1。共識 EPS 也是每個掛牌單位的，所以共識淨利率用掛牌單位數乘。）
    - 安全墊＝（低谷營收 × 低谷淨利率 × 低谷倍數 ＋ 計入的現金）÷ 稀釋後市值。
    - 現價已結帳＝出價 ÷ 常態倍數 → 要求的淨利；用「常態淨利率」「共識淨利率」各換成要求的營收，再對共識營收、指引、做滿營收算比例。
    - 做滿天花板＝每個情境（做滿營收 × 淨利率 × 常態倍數 ＋ 計入的現金）÷ 稀釋後市值。

    **缺席怎麼算（不補 0、也不讓缺席幫卡片加分）：** 減項（客戶預收款、有息負債）或現金本身查不到 → 自有淨現金算不出來，
    三條線一律不計現金；加項（短期投資）查不到 → 不加；稀釋與歸屬比例查不到 → 照基本股數／全數歸屬算，並在卡頭寫明偏樂觀。

    **合理性提醒（只印、不擋）：** 計入的現金比稀釋後市值還大 → 卡頭多一行，請讀卡的人回頭核現金各格的倍率。
    """
    reader = _SpecReader(spec, min_margin_years)
    model = reader.read()
    errors = [finding for finding in reader.findings if finding.is_error]
    if errors:
        raise ThreeLinesInputError("假設檔不符合契約，不算：" + "；".join(finding.line() for finding in errors[:5]))

    currency = model["currency"]
    cash, own, normal = model["cash"], model["ownership"], model["normal"]
    multiple, margin = normal["multiple"], normal["net_margin"]
    caveats: list[str] = []
    price = _sane(market.get("price"), "現價", domain="positive")
    revenue = _sane(market.get("revenue_next"), "明年共識營收", domain="any")
    eps = _sane(market.get("eps_next"), "明年共識 EPS", domain="any")

    # --- 口徑：自有淨現金 ---
    unknown = [label for name, label in (("unrestricted_cash", "不受限現金"), ("customer_deposits", "客戶預收款"),
                                         ("interest_bearing_debt", "有息負債")) if _known(cash[name]) is None]
    attribution = own["attributable_share"]
    share = attribution["value"] if attribution["form"] == "fact" else 1.0
    if attribution["form"] == "absent":
        caveats.append("歸屬比例查不到：自有淨現金當成全數歸母公司（偏樂觀）")
    components = {name: _known(entry) for name, entry in cash.items()}
    if unknown:
        net_cash = None
        credit = 0.0
        caveats.append(f"{'、'.join(unknown)}查不到，自有淨現金算不出來：三條線都不計現金（保守）")
        net_cash_cell = _gone("own_net_cash", "upstream_unavailable", f"{'、'.join(unknown)}查不到",
                              {"components": components, "attributable_share": share})
    else:
        investments = _known(cash["short_term_investments"])
        if investments is None:
            caveats.append("短期投資查不到：不計入自有淨現金（保守）")
        net_cash = (components["unrestricted_cash"] + (investments or 0.0) - components["customer_deposits"]
                    - components["interest_bearing_debt"]) * share
        credit = max(net_cash, 0.0)
        if net_cash < 0:
            caveats.append("自有淨現金是負的（淨負債）：三條線照定案的口徑不把淨負債加進出價，也不從安全墊與天花板扣——對有負債的公司偏樂觀")
        net_cash_cell = cell("own_net_cash", value=net_cash, unit=UNIT_MONEY, currency=currency,
                             as_of=model["balance_sheet_period_end"],
                             basis="（不受限現金 ＋ 短期投資 − 客戶預收款 − 有息負債）× 歸屬比例；受限現金不算",
                             detail={"components": components, "attributable_share": share})
        net_cash_cell["label"] = CARD_LABELS["own_net_cash"]
    credit_cell = cell("cash_credit", value=credit, unit=UNIT_MONEY, currency=currency,
                       basis="max(自有淨現金, 0)；自有淨現金算不出來時是 0（不計現金）")
    credit_cell["label"] = CARD_LABELS["cash_credit"]

    # --- 口徑：稀釋後股數（普通股）→ 掛牌單位數、稀釋後市值、出價 ---
    basic, dilutive = _known(own["basic_shares"]), _known(own["dilutive_shares"])
    if own["dilutive_shares"]["form"] == "absent":
        caveats.append("稀釋股數查不到：市值照基本股數算，三條線的比例偏樂觀")
    listed = _sane(market.get("listed_unit"), "掛牌單位比率（一個掛牌單位＝幾股普通股）", domain="positive")
    why_not: tuple[str, str] | None = None
    if basic is None:
        why_not = ("upstream_unavailable", "基本股數查不到")
    elif _absent(price):
        why_not = ("upstream_unavailable", f"缺現價：{price.get('reason') or price['absence_kind']}")
    elif str(price.get("currency") or "").upper() != currency:
        why_not = ("inputs_incompatible", f"現價的幣別（{price.get('currency') or '沒寫'}）和財報幣別（{currency}）不一樣——不換算、不猜")
    elif _absent(listed):
        why_not = ("inputs_incompatible" if listed["absence_kind"] == "inputs_incompatible" else "upstream_unavailable",
                   f"股數換不成掛牌單位：{listed.get('reason') or listed['absence_kind']}")
    shares = None if basic is None else basic + (dilutive or 0.0)
    if shares is None:
        shares_cell = _gone("diluted_shares", "upstream_unavailable", "基本股數查不到")
    else:
        shares_cell = cell("diluted_shares", value=shares, unit=UNIT_COUNT, basis="基本股數 ＋ 稀釋股數（可轉債、權證、選擇權、RSU）；普通股",
                           detail={"basic": basic, "dilutive": dilutive, "dilution": own["dilutive_shares"]["form"]})
        shares_cell["label"] = CARD_LABELS["diluted_shares"]
    units = None if shares is None or _absent(listed) else shares / float(listed["value"])
    if units is None:
        units_cell = _gone("listed_units", "upstream_unavailable" if shares is None or listed["absence_kind"] != "inputs_incompatible"
                           else "inputs_incompatible",
                           "基本股數查不到" if shares is None else str(listed.get("reason") or "沒有掛牌單位比率"))
    else:
        units_cell = cell("listed_units", value=units, unit=UNIT_COUNT, source=listed.get("source"),
                          basis="稀釋後股數（普通股）÷ 一個掛牌單位代表的普通股數",
                          detail={"ordinary_per_listed_unit": float(listed["value"]), "ratio_basis": listed.get("basis")})
        units_cell["label"] = CARD_LABELS["listed_units"]

    def blank(key: str, detail: Mapping[str, Any] | None = None) -> dict[str, Any]:
        return _gone(key, why_not[0], why_not[1], detail)

    floor_model, ceilings = model["floor"], model["ceiling"]
    floor_multiple = floor_model["multiple"] or (multiple[0], multiple[0])
    floor_detail = {"scenario": floor_model["scenario"], "revenue": _range(*floor_model["revenue"]),
                    "net_margin": _range(*floor_model["net_margin"]), "multiple": _range(*floor_multiple),
                    "multiple_basis": "情境自帶、不高於常態下緣" if floor_model["multiple"] else "常態區間下緣"}
    lines: dict[str, Any] = {}
    if why_not is not None:
        cap_cell, base_cell = blank("diluted_market_cap"), blank("paid_base")
        lines["floor"] = blank("floor", floor_detail)
        lines["paid_for"] = {"asked_net_income": blank("asked_net_income"),
                             "asked_revenue_normal_margin": blank("asked_revenue_normal_margin"),
                             "asked_revenue_consensus_margin": blank("asked_revenue_consensus_margin"), "versus": []}
        lines["ceiling"] = [{"name": row["name"], "requires": row["requires"], "by": row["by"], "ratio": blank("ceiling")}
                            for row in ceilings]
    else:
        when = price.get("as_of")
        cap = float(price["value"]) * units
        base = cap - credit
        if credit > cap:  # 合理性提醒（只印）：真的有這種公司，但更常見的是現金某一格的 scale 多寫了三個 0
            caveats.append("計入的現金比稀釋後市值還大（安全墊因此超過 1 倍、「現價已結帳」反推不了）——很少見，先回頭核現金各格的倍率（scale）")
        cap_cell = cell("diluted_market_cap", value=cap, unit=UNIT_MONEY, currency=currency, as_of=when,
                        basis="現價 × 稀釋後的掛牌單位數（稀釋後股數 ÷ 一個掛牌單位代表的普通股數）")
        base_cell = cell("paid_base", value=base, unit=UNIT_MONEY, currency=currency, as_of=when,
                         basis="稀釋後市值 − 計入的現金（自有淨現金是負的就不扣、也不加淨負債）")
        cap_cell["label"], base_cell["label"] = CARD_LABELS["diluted_market_cap"], CARD_LABELS["paid_base"]

        # ① 安全墊
        low_rev, low_margin = floor_model["revenue"], floor_model["net_margin"]
        lines["floor"] = _span((low_rev[0] * low_margin[0] * floor_multiple[0] + credit) / cap,
                               (low_rev[1] * low_margin[1] * floor_multiple[1] + credit) / cap, unit=UNIT_RATIO, key="floor",
                               as_of=when, basis="（低谷營收 × 低谷淨利率 × 低谷倍數 ＋ 計入的現金）÷ 稀釋後市值",
                               detail=floor_detail)

        # ② 現價已結帳
        lines["paid_for"] = _paid_for(base, multiple, margin, currency=currency, when=when, units=units, revenue=revenue,
                                      eps=eps, guidance=model["guidance"], ceilings=ceilings)

        # ③ 做滿天花板
        lines["ceiling"] = []
        for row in ceilings:
            used = row["multiple"] or multiple
            full, rate = row["revenue"], row["net_margin"]
            lines["ceiling"].append({
                "name": row["name"], "requires": row["requires"], "by": row["by"],
                "ratio": _span((full[0] * rate[0] * used[0] + credit) / cap, (full[1] * rate[1] * used[1] + credit) / cap,
                               unit=UNIT_RATIO, key="ceiling", as_of=when,
                               basis="（做滿營收 × 淨利率 × 常態倍數 ＋ 計入的現金）÷ 稀釋後市值",
                               detail={"revenue": _range(*full), "net_margin": _range(*rate), "multiple": _range(*used),
                                       "multiple_basis": "情境自帶、不高於常態上緣" if row["multiple"] else "常態區間"})})

    price_cell = (cell("price", absence_kind=price["absence_kind"], reason=price.get("reason") or "沒有現價") if _absent(price)
                  else cell("price", value=float(price["value"]), unit=UNIT_MONEY, currency=price.get("currency"),
                            source=price.get("source"), as_of=price.get("as_of"), basis="快照價，已由報價單位換成結算幣別"))
    orders = model["orders"]
    return {
        "ticker": model["ticker"], "brief_id": model["brief_id"], "price": price_cell,
        "track": {"value": model["track"]["value"], "label": TRACKS[model["track"]["value"]], "reason": model["track"]["reason"]},
        "caveats": caveats,
        "basis": {"currency": currency, "balance_sheet_period_end": model["balance_sheet_period_end"],
                  "period_kind": model["period_kind"], "own_net_cash": net_cash_cell, "cash_credit": credit_cell,
                  "diluted_shares": shares_cell, "listed_units": units_cell, "diluted_market_cap": cap_cell,
                  "paid_base": base_cell,
                  "normal_multiple": {**_range(*multiple), "reason": normal["multiple_reason"]},
                  "normal_net_margin": {**_range(*margin), "reason": normal["net_margin_reason"]},
                  "net_margin_definition": "歸屬母公司的淨利 ÷ 營收"},
        "lines": lines,
        "flags": {"supply_clock": _supply_clock(model["supply_clock"]),
                  "peak_margin": _peak_margin(model["margin_years"], _consensus_next(revenue, eps, units, currency))},
        "traps": {"cash": {name: _trap(entry) for name, entry in cash.items()},
                  "ownership": {name: _trap(entry) for name, entry in own.items()},
                  "orders": {name: _trap(entry) for name, entry in orders.items()}},
        "inputs": [{k: v for k, v in entry.items() if v is not None} for entry in reader.inputs],
    }


def _trap(entry: Mapping[str, Any]) -> dict[str, Any]:
    """財報三陷阱的一格：是事實、查過沒有、還是查不到——三種不同形。"""
    keep = ("form", "kind", "value", "currency", "period_end", "fiscal_label", "choice", "summary", "reason", "absence_kind")
    out = {key: entry[key] for key in keep if entry.get(key) is not None}
    if entry.get("parts"):
        out["summed"] = len(entry["parts"])  # 這個數是幾格相加來的——卡上要看得出來它不是財報上的一個原字
    return out


def _consensus_rate(key: str, revenue: Mapping[str, Any], eps: Mapping[str, Any], units: float | None, currency: str
                    ) -> tuple[float | None, dict[str, Any] | None]:
    """明年共識淨利率＝共識 EPS × 稀釋後的掛牌單位數 ÷ 共識營收——三個都要有、同一個幣別、同一個會計年度，而且是正的。

    回 (淨利率, None) 或 (None, 這一格為什麼算不出來)。② 的反推與週期高峰利潤那一塊用同一個函式，兩處不各算一次。
    （共識 EPS 和現價一樣是「每個掛牌單位」的；用普通股數乘，掛存託憑證的公司會差一個比率）不需要現價。"""
    blocked = _blocked(key, [("明年共識營收", revenue), ("明年共識 EPS", eps)],
                       undefined_unless_positive=[("明年共識營收", revenue), ("明年共識 EPS", eps)])
    if blocked is None:
        seen = {"財報": currency, "明年共識營收": str(revenue.get("currency") or "").upper() or None,
                "明年共識 EPS": str(eps.get("currency") or "").upper() or None}
        if len(set(seen.values())) != 1:
            shown = "、".join(f"{name}＝{cur or '沒寫幣別'}" for name, cur in seen.items())
            blocked = _gone(key, "inputs_incompatible", f"幣別對不上（{shown}）——不換算、不猜", {"currencies": seen})
        elif revenue.get("fiscal_period_end") != eps.get("fiscal_period_end"):
            blocked = _gone(key, "inputs_incompatible",
                            f"共識營收（{revenue.get('fiscal_label')}）和共識 EPS（{eps.get('fiscal_label')}）不是同一個會計年度——不相除")
        elif units is None:
            blocked = _gone(key, "upstream_unavailable", "稀釋後的掛牌單位數算不出來（股數或掛牌單位比率查不到）")
    if blocked is not None:
        return None, blocked
    return float(eps["value"]) * float(units) / float(revenue["value"]), None


def _consensus_next(revenue: Mapping[str, Any], eps: Mapping[str, Any], units: float | None, currency: str) -> dict[str, Any]:
    """週期高峰利潤那一塊的「分析師估明年」：`{net_margin, fiscal_label, fiscal_period_end, analyst_count}`，
    或 `{absence_kind, reason}`（算不出來就說為什麼，不補 0）。"""
    rate, blocked = _consensus_rate("consensus_net_margin", revenue, eps, units, currency)
    if blocked is not None or rate is None:
        return {"absence_kind": (blocked or {}).get("absence_kind") or "upstream_unavailable",
                "reason": (blocked or {}).get("reason") or "共識淨利率算不出來"}
    return {"net_margin": rate, **_consensus_detail(eps)}


def _paid_for(base: float, multiple: tuple[float, float], margin: tuple[float, float], *, currency: str, when: Any,
              units: float, revenue: Mapping[str, Any], eps: Mapping[str, Any], guidance: Mapping[str, Any],
              ceilings: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """現價已結帳：出價 ÷ 常態倍數 → 要求的淨利 → 兩個淨利率口徑各換成要求的營收 → 對共識營收、指引、做滿營收的比例。"""
    if base <= 0:
        why = "計入的現金已經不小於稀釋後市值——出價 ≤ 0，反推沒有定義"
        return {**{key: _gone(key, "method_not_applicable", why) for key in (
            "asked_net_income", "asked_revenue_normal_margin", "asked_revenue_consensus_margin")}, "versus": []}
    asked = (base / multiple[1], base / multiple[0])
    by_normal = (asked[0] / margin[1], asked[1] / margin[0])
    out: dict[str, Any] = {
        "asked_net_income": _span(*asked, unit=UNIT_MONEY, key="asked_net_income", currency=currency, as_of=when,
                                  basis=f"出價 ÷ 常態倍數（{multiple[0]:g}–{multiple[1]:g} 倍）"),
        "asked_revenue_normal_margin": _span(*by_normal, unit=UNIT_MONEY, key="asked_revenue_normal_margin", currency=currency,
                                             as_of=when, basis=f"要求的淨利 ÷ 常態淨利率（{margin[0]:.1%}–{margin[1]:.1%}）"),
    }

    rate, blocked = _consensus_rate("asked_revenue_consensus_margin", revenue, eps, units, currency)
    by_consensus: tuple[float, float] | None = None
    if blocked is not None or rate is None:
        blocked = blocked or _gone("asked_revenue_consensus_margin", "upstream_unavailable", "共識淨利率算不出來")
        blocked["label"] = CARD_LABELS["asked_revenue_consensus_margin"]
        out["asked_revenue_consensus_margin"] = blocked
    else:
        by_consensus = (asked[0] / rate, asked[1] / rate)
        out["asked_revenue_consensus_margin"] = _span(
            *by_consensus, unit=UNIT_MONEY, key="asked_revenue_consensus_margin", currency=currency, as_of=when,
            basis="要求的淨利 ÷ 明年共識淨利率（共識 EPS × 稀釋後的掛牌單位數 ÷ 共識營收）",
            detail={"consensus_net_margin": rate, **_consensus_detail(eps)})

    references: list[tuple[str, str, tuple[float, float]]] = []
    if not _absent(revenue) and float(revenue["value"]) > 0 and str(revenue.get("currency") or "").upper() == currency:
        tail = f"{revenue.get('fiscal_label') or '年度不明'}·{revenue.get('analyst_count', '?')}家"
        references.append(("consensus_revenue", f"明年共識營收（{tail}）", (float(revenue["value"]),) * 2))
    if guidance.get("form") == "fact" and guidance.get("value"):
        references.append(("guidance", f"公司指引（{guidance.get('fiscal_label')}）", (guidance["value"],) * 2))
    references += [(f"ceiling:{row['name']}", f"做滿：{row['name']}", row["revenue"]) for row in ceilings]
    out["versus"] = []
    for key, label, (low, high) in references:
        entry = {"reference": key, "label": label, "reference_value": {**_range(low, high), "currency": currency},
                 "normal_margin": _span(by_normal[0] / high, by_normal[1] / low, unit=UNIT_RATIO, key="versus", as_of=when,
                                        basis="現價要求的營收（常態淨利率）÷ 這個參考營收")}
        if by_consensus is not None:
            entry["consensus_margin"] = _span(by_consensus[0] / high, by_consensus[1] / low, unit=UNIT_RATIO, key="versus",
                                              as_of=when, basis="現價要求的營收（共識淨利率）÷ 這個參考營收")
        if key == "consensus_revenue":  # 「明年」是哪個會計年度、到哪一天——頁上講「現價買到哪一年」照這個（2026-12-09 讀①）
            entry.update(_consensus_detail(revenue))
        out["versus"].append(entry)
    return out


# ---------------------------------------------------------------------------
# 做深卡的文字呈現（純字串；CLI `three-lines show` 用）
# ---------------------------------------------------------------------------

def _money(value: float, currency: str | None) -> str:
    return f"{_fmt_number(value, UNIT_MONEY)}{' ' + currency if currency else ''}"


def _span_text(span: Mapping[str, Any], unit: str) -> str:
    """區間印成「下限–上限」；上下限相等（輸入本身是單點）就只印一個數。"""
    if unit == UNIT_RATIO:
        low, high, tail = f"{span['low']:.2f}", f"{span['high']:.2f}", " 倍"
    elif unit == UNIT_FRACTION:
        low, high, tail = f"{span['low']:.1%}", f"{span['high']:.1%}", ""
    elif unit == "multiple":
        low, high, tail = f"{span['low']:g}", f"{span['high']:g}", " 倍"
    else:
        low, high, tail = _fmt_number(span["low"], unit), _fmt_number(span["high"], unit), ""
    return f"{low}{tail}" if span["low"] == span["high"] else f"{low}–{high}{tail}"


def _line_text(one: Mapping[str, Any]) -> str:
    """一條線的一格：區間照單位印；缺席印「算不出來（哪一種缺席）：理由」。"""
    if one.get("absence_kind") is not None:
        return f"算不出來（{one['absence_kind']}）：{one.get('reason')}"
    value, unit = one["value"], one.get("unit")
    text = _span_text(value, unit) if isinstance(value, Mapping) else _fmt_number(float(value), unit)
    if unit == UNIT_COUNT:
        return f"{text} 股"
    return f"{text}{' ' + one['currency'] if unit == UNIT_MONEY and one.get('currency') else ''}"


def _trap_text(label: str, trap: Mapping[str, Any], currency: str | None) -> str:
    form = trap.get("form")
    if form == "none":
        return f"{label}：查過、沒有（{trap.get('reason')}）"
    if form == "absent":
        return f"{label}：查不到（{trap.get('absence_kind')}：{trap.get('reason')}）"
    tail = f"（{trap['summed']} 格相加）" if trap.get("summed") else ""
    if trap.get("kind") == "money":
        return f"{label} {_money(trap['value'], currency)}{tail}"
    if trap.get("kind") == "fraction":
        when = f"（{trap['fiscal_label']}）" if trap.get("fiscal_label") else ""
        return f"{label} {trap['value']:.1%}{when}{tail}"
    if trap.get("kind") == "count":
        return f"{label} {_fmt_number(trap['value'], UNIT_COUNT)} 股{tail}"
    return f"{label}：{trap.get('choice') or trap.get('summary')}"


def check_notes(summary: Any) -> list[str]:
    """寫卡時的兩道核對留下了什麼要讓讀卡的人知道：**寫了說明才收**的差異（對帳對不上、倍率有疑問），與沒有第二個來源可核的項。

    `summary`＝帳上那一列的 `check_summary`（寫入當下凍結的，不是現在重核）。差異有說明就能寫進帳——所以卡上要看得到那句說明，
    不然「寫了一句話就過」和「核過、對得上」在卡上長得一樣（R2 F4）。讀不懂的形狀回空清單。
    """
    if not isinstance(summary, Mapping):
        return []
    notes: list[str] = []
    unchecked: list[str] = []
    rows = summary.get("reconciliation")
    for row in rows if isinstance(rows, list) else ():
        if not isinstance(row, Mapping):
            continue
        label = str(row.get("label") or row.get("item"))
        if row.get("status") == "mismatch":
            gap = (row.get("best") or {}).get("rel_diff") if isinstance(row.get("best"), Mapping) else None
            size = f"差 {gap:.0%}" if isinstance(gap, (int, float)) else "差多少沒記"
            notes.append(f"寫卡時{label}對不上 Engine C（{size}）、寫了說明才收：{row.get('explain') or '（帳上沒有說明）'}")
        elif row.get("status") == "not_checked" and row.get("has_number", True):
            unchecked.append(label)  # 這一格自己沒有數（宣告缺席）的不列——它沒有倍率可言，缺口已經寫在「這張卡的缺口」；沒記的當有數
    explained = summary.get("explained")
    for key, text in (explained.items() if isinstance(explained, Mapping) else ()):
        if str(key).startswith("scale:"):
            notes.append(f"寫卡時倍率有疑問（{str(key)[len('scale:'):]}）、寫了說明才收：{text}")
        elif str(key).startswith("revenue_multiple:"):  # Phase 9C Step 9C.2：情境營收對最新完整年度的倍數在界外
            notes.append(f"寫卡時營收假設對最新一年的倍數在界外（{str(key)[len('revenue_multiple:'):]}）、寫了說明才收：{text}")
        elif str(key).startswith("revenue_order:"):  # 9C.2 R2 條件修正：低谷的營收上緣高過這個做滿情境的下緣
            notes.append(f"寫卡時低谷的營收比做滿（{str(key)[len('revenue_order:'):]}）還多、寫了說明才收：{text}")
    if unchecked:
        notes.append(f"寫卡時沒有第二個來源可核的項：{'、'.join(unchecked)}——這幾格的倍率（scale）只有引文一個依據")
    return notes


_TRAP_LABELS: Mapping[str, str] = {
    "unrestricted_cash": "不受限現金", "short_term_investments": "短期投資", "restricted_cash": "受限現金（不計）",
    "customer_deposits": "客戶預收款／合約負債", "interest_bearing_debt": "有息負債", "basic_shares": "基本股數",
    "dilutive_shares": "稀釋股數", "attributable_share": "歸屬比例", "redemption_terms": "贖回條款",
    "top_customer_share": "最大客戶占比", "top3_customer_share": "前三大占比", "backlog": "在手訂單",
    "cancellability": "可否取消",
}


def render_card(view: Mapping[str, Any]) -> str:
    """做深卡的文字版——先印「不是什麼」與卡頭的提醒，再印口徑、三條線、警示旗、財報三陷阱。"""
    basis, lines, flags = view["basis"], view["lines"], view["flags"]
    currency = basis["currency"]
    price = view["price"]
    head = [f"三條線賠率卡｜{view.get('ticker')}"]
    if view.get("revision") is not None:
        head.append(f"第 {view['revision']} 版（{str(view.get('created_at') or '')[:10]}）")
    head.append(f"現價 {_line_text(price)}（{price.get('as_of') or '日期不明'}）" if price.get("absence_kind") is None
                else f"現價{_line_text(price)}")
    head.append(f"軌別：{view['track']['label']}——{view['track']['reason']}")
    out = ["｜".join(head)]
    out += [f"- ⚠ {note}" for note in view.get("this_is_not") or CARD_THIS_IS_NOT]
    out += [f"- ⚠ 這張卡的缺口：{note}" for note in view["caveats"]]
    out += [f"- ⚠ {note}" for note in check_notes(view.get("check_summary"))]
    stale = view.get("stale") or {}
    if stale.get("state") and stale["state"] != "fresh":
        out.append(f"- ⚠ 可能過期（{stale['state']}）：{stale.get('detail')}")
    old_price = stale.get("price") or {}
    if old_price.get("stale"):
        when = (f"是 {old_price['age_days']} 天前（{old_price.get('as_of')}）的舊價，超過 {old_price.get('stale_after_days')} 天"
                if old_price.get("age_days") is not None else "沒有日期，不知道它多舊")
        out.append(f"- ⚠ 現價{when}——卡上每一個比例都照它算")
    if view.get("revision_reason"):
        out.append(f"- 這一版改了什麼：{view['revision_reason']}")

    out.append("")
    out.append(f"口徑（財報幣別 {currency}、資產負債表日 {basis['balance_sheet_period_end']}；淨利率＝{basis['net_margin_definition']}）")
    units = basis["listed_units"]
    ratio = (units.get("detail") or {}).get("ordinary_per_listed_unit")
    unit_text = ""  # 直接掛牌普通股（比率 1）不多印一格；掛存託憑證、或比率查不到時才印
    if units.get("absence_kind") is not None:
        unit_text = f"｜掛牌單位數 {_line_text(units)}"
    elif ratio != 1:
        unit_text = f"｜掛牌單位數 {_line_text(units)}（1 個掛牌單位＝{ratio:g} 股普通股）"
    out.append(f"- 稀釋後市值 {_line_text(basis['diluted_market_cap'])}｜稀釋後股數 {_line_text(basis['diluted_shares'])}{unit_text}"
               f"｜自有淨現金 {_line_text(basis['own_net_cash'])} → 計入的現金 {_line_text(basis['cash_credit'])}"
               f"｜出價 {_line_text(basis['paid_base'])}")
    out.append(f"- 常態倍數 {_span_text(basis['normal_multiple'], 'multiple')}（{basis['normal_multiple']['reason']}）"
               f"｜常態淨利率 {_span_text(basis['normal_net_margin'], UNIT_FRACTION)}（{basis['normal_net_margin']['reason']}）")

    floor = lines["floor"]
    out.append("")
    out.append(f"① 安全墊：約現價 {_line_text(floor)}")
    detail = floor.get("detail") or {}
    if detail:
        out.append(f"   情境：{detail.get('scenario')}｜低谷營收 {_span_text(detail['revenue'], UNIT_MONEY)} × 淨利率 "
                   f"{_span_text(detail['net_margin'], UNIT_FRACTION)} × {_span_text(detail['multiple'], 'multiple')}"
                   f"〔{detail.get('multiple_basis')}〕＋ 計入的現金")

    paid = lines["paid_for"]
    out.append(f"② 現價已結帳：現價要求的淨利 {_line_text(paid['asked_net_income'])}")
    out.append(f"   換成營收——常態淨利率：{_line_text(paid['asked_revenue_normal_margin'])}")
    by_consensus = paid["asked_revenue_consensus_margin"]
    rate = (by_consensus.get("detail") or {}).get("consensus_net_margin")
    out.append(f"   換成營收——共識淨利率{f'（{rate:.1%}）' if rate is not None else ''}：{_line_text(by_consensus)}")
    for item in paid["versus"]:
        ref = item["reference_value"]
        shown = _money(ref["low"], currency) if ref["low"] == ref["high"] else f"{_span_text(ref, UNIT_MONEY)} {currency}"
        legs = [f"常態口徑 {_line_text(item['normal_margin'])}"]
        if item.get("consensus_margin"):
            legs.append(f"共識口徑 {_line_text(item['consensus_margin'])}")
        out.append(f"   - 對{item['label']} {shown}：現價要求的營收是它的 {'｜'.join(legs)}")

    out.append("③ 做滿天花板：")
    for row in lines["ceiling"]:
        out.append(f"   - {row['name']}（要成立：{row['requires']}；看 {row['by']}）：約現價 {_line_text(row['ratio'])}")
        detail = row["ratio"].get("detail") or {}
        if detail:
            out.append(f"     做滿營收 {_span_text(detail['revenue'], UNIT_MONEY)} × 淨利率 {_span_text(detail['net_margin'], UNIT_FRACTION)}"
                       f" × {_span_text(detail['multiple'], 'multiple')}〔{detail.get('multiple_basis')}〕＋ 計入的現金")

    out.append("")
    out.append("警示旗（只印、不擋；不是會死嗎那四盞燈）")
    clock = flags["supply_clock"]
    state = {True: "亮", False: "沒亮", None: "缺席"}[clock.get("raised")]
    bits = [f"- 供給時鐘撞車：{state}（{clock['rule']}）"]
    if clock.get("earliest_rival"):
        rival = clock["earliest_rival"]
        bits.append(f"對手最早 {rival['date']}（{rival.get('who')}：{rival.get('as_written')}；watch {rival.get('watch_id')}）")
    if clock.get("own_qualification"):
        mine = clock["own_qualification"]
        bits.append(f"本檔 {mine.get('date')}（{mine.get('what')}：{mine.get('as_written')}；watch {mine.get('watch_id')}）")
    if clock.get("reason"):
        bits.append(str(clock["reason"]))
    out.append("｜".join(bits))
    peak = flags["peak_margin"]
    nxt = peak.get("consensus_next") or {}
    if nxt.get("net_margin") is not None:
        count = f"·{nxt['analyst_count']} 家" if nxt.get("analyst_count") is not None else ""
        guess = f"分析師估 {nxt.get('fiscal_label') or '明年'} {nxt['net_margin']:.1%}（共識 EPS 口徑{count}）"
    else:
        guess = f"分析師估明年：算不出來（{nxt.get('reason') or '沒有共識'}）"
    if peak.get("absence_kind"):
        out.append(f"- 週期高峰利潤（不亮燈，三個數並排）：之前各年比不出來（{peak['reason']}）｜{guess}")
    else:
        times = (f"{peak['multiple_of_baseline']:.2f} 倍" if peak.get("multiple_of_baseline") is not None
                 else str(peak.get("multiple_reason")))
        out.append(f"- 週期高峰利潤（不亮燈，三個數並排）：最新 {peak['latest']['fiscal_label']} 淨利率 {peak['latest']['net_margin']:.1%}"
                   f"｜{guess}｜之前 {peak['baseline_years']} 年的中位數 {peak['baseline_median']:.1%}"
                   f"｜最新對中位數 {times}｜差 {peak['diff_pp']:+.1f} 個百分點")
    series = "、".join(f"{row['fiscal_label']} {row['net_margin']:.1%}" for row in peak["series"])
    out.append(f"  逐年淨利率：{series or '（沒有）'}")

    out.append("")
    out.append("財報三陷阱")
    for group, title in (("cash", "現金"), ("ownership", "股權"), ("orders", "訂單")):
        parts = [_trap_text(_TRAP_LABELS[name], trap, currency) for name, trap in view["traps"][group].items()]
        out.append(f"- {title}：" + "｜".join(parts))
    forms: dict[str, int] = {}
    for entry in view["inputs"]:
        if entry.get("parts"):  # 幾格相加的合計不另算一格——算的是它底下各附出處的那幾格
            continue
        forms[entry["form"]] = forms.get(entry["form"], 0) + 1
    out.append(f"這張卡用了：事實 {forms.get('fact', 0)} 格（附逐字出處）、假設 {forms.get('assumption', 0)} 格（附理由）、"
               f"查過沒有 {forms.get('none', 0)} 格、查不到 {forms.get('absent', 0)} 格——逐格明細用 --format json")
    return "\n".join(out)


__all__ = [
    "CANCELLABILITY", "CARD_SCHEMA", "CARD_THIS_IS_NOT", "NOTE_MAX_CHARS", "QUOTE_CONTEXT_MIN", "SCALES", "SCREEN_CELLS",
    "SCREEN_LABELS", "SCREEN_SCHEMA", "SCREEN_SHORT", "SPEC_BLOCKS", "SPEC_SCHEMA", "SUMMABLE", "THIS_IS_NOT", "TRACKS",
    "ThreeLinesInputError", "UNIT_COUNT", "UNIT_FRACTION", "UNIT_MONEY", "UNIT_RATIO",
    "bracketed_in_quote", "cell", "cell_counts", "check_notes", "check_yardstick", "compute_card", "format_cell", "incompatible_cells",
    "number_in_document", "number_in_quote", "parse_number", "price_keys", "render_card", "render_screen", "scale_text",
    "screen_row", "screen_table", "spec_inputs", "stale_cells", "unit_word_scale", "validate_spec", "yardstick_review_due",
]

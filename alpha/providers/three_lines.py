"""三條線快篩的取數層（Phase 9B Step 9B.1，2026-12-07）——**唯讀、零網路**。

算術與缺席語意在 `alpha/three_lines.py`（純函式）；這裡只把 Engine C 與名冊的資料組成它要的「觀測」。

## 三件這一層必須做對的事

1. **報價單位 → 結算幣別一律問名冊**（`identity/registry.py` 的 `market_quote_unit`／`market_currency` ＋ `identity/currency.py`）：
   IQE.L 報便士、財報與共識用英鎊，不換就差 100 倍。名冊解析不到、或報價單位沒登記 → 現價缺席（fail closed，不猜）。
   比照 `market_normalization.normalized_market_cap`，但**停在結算幣別、不換美元、不打外部**——快篩不跨檔比大小，
   每一檔自己跟自己除；財報幣別和交易幣別不同的檔（存託憑證）由計算核宣告「幣別對不上」，不在這裡偷換。
2. **「明年」是相對標籤**（`engine_c/estimates.py`：公司一報完年報它就換一個會計年度）：共識取 `consensus_estimates` 最新一筆 `+1y`，
   連同它自己的 `fiscal_label`、`fiscal_period_end`、`analyst_count`、`currency` 一起帶走。家數 0 且估值也是 0 的是 provider 的空殼列，當缺值
   （同 `market_normalization.coverage_counts`）。
3. **名單取候選板 artifact 的可開＋已持有**；讀不到就說讀不到，不猜一份名單（INV-3）。

⚠ 日線的調整後收盤對台股減資與面額變更不還原（2026-11 H17 覆核）——「距 52 週高點」只當脈絡。

## 做深卡（Step 9B.2）

- **帳本** `library/private/alpha/three_line_cards.jsonl`：一列一版、只追加；**現行卡＝這家公司在帳上的最後一列**。
  帳上**只存假設檔（事實與假設）**，不存任何算好的結果、也沒有價格——三條線每次看的時候用當天的現價重算（`card_view`）。
  它是研究判斷（A3）：不決定候選狀態、不擋任何別的寫入、不入圖。`brief_id` 只記「寫的時候對著哪一版敘事」，不是綁定鍵。
- **兩道機械核對**（`check_spec`）：①每個事實的引文逐字在出處檔的原文裡（出處檔只收 `library/raw/` 的一手節錄；節錄檔裡我們自己寫的
  檔頭與 NOTE 段不算原文——分類與判法沿用敘事逐句核對的那一份）、`text` 以完整的一個數連同列名出現；
  ②現金、短期投資、有息負債、股數和 Engine C 對帳（同期的 `fundamental_history`，沒有就取最新快照並標明），差超過容忍就要在假設檔寫一句
  `explain` 才收——`scale` 填錯差一千倍但算式照跑，這一道就是為它存在的。Engine C 沒有的金額（客戶預收款）看倍率有沒有旁證；
  另有三條不靠 Engine C 的倍率檢查：引文自帶的單位字要和 `scale` 一致（契約，`E-SCALE`）、同一份出處檔的金額倍率要一致、
  稀釋股數不該比基本股數多（後兩條同樣寫了說明才收）。Phase 9C Step 9C.2 再加一條：低谷與每個做滿情境的營收假設 ÷ 同一份假設檔
  最新完整年度的營收，落在 `revenue_multiple_bounds`（設定檔）以外也要寫了說明才收（`W-REVMULT`）；沒有可比的年度營收＝印「這條核對做不了」。
  倍率界寬 200 倍，真實倍數在 2 倍以下的情境（低谷多半是）錯一級落不到界外——所以同一步（R2 條件修正）再加：低谷的營收上緣高過任何一個
  做滿情境的下緣，也要寫了說明才收（`W-REVORDER`）。兩條合起來仍擋不住所有錯一級（2026-12-09 帳上六張卡 17 個情境列逐列試：
  多一個 0 溜過 2 列＝真實倍數 2 倍以下的做滿、少一個 0 溜過 3 列＝低谷——都還在界內、也沒有顛倒低谷與做滿）。
- **掛牌單位比率推定為 1 的要有佐證**（`_unit_doubt`）：申報類別判不出來、名冊也沒登記的，只有假設檔的基本股數對得上快照的股數才算；
  對不上＝拒收（`E-UNIT`，explain 救不了），看卡的時候站不住＝三條線宣告算不出來。
- **寫入只有一個入口**（`add_card`）：有 ERROR 整筆拒收、改版必附理由、無人值守的排程研究不得寫（做深不在它的範圍）。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from alpha import three_lines as core
from alpha.errors import ContractViolation
from alpha.narrative.story_page import Finding, normalize_for_match, quote_found

_ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = _ROOT / "config" / "three_lines.json"
CONFIG_SCHEMA = "three_lines_config/1"
CARDS_PATH = _ROOT / "library" / "private" / "alpha" / "three_line_cards.jsonl"
#: 改版理由的最短字數（「改了哪個假設、為什麼」寫不到這麼短）。
REVISION_REASON_MIN = 8
#: 寫入鎖身分的環境變數（`scripts/writer_guard.py` 同一個名字）；排程研究的行程與它的子行程都帶著。
OWNER_ENV = "STOCKBOT_WRITER_OWNER"

#: 候選板上進快篩的兩組（plan §1 Step 9B.1：可開＋已持有）。
BOARD_GROUPS: tuple[str, ...] = ("open", "held")
#: 「52 週」的窗。起點與蓋不蓋得到（不滿就宣告資料不足，不拿半年的高點冒充一年的）只有 `shared.price_window` 那一份——
#: 個股頁頂端價格格的一年區間呼叫同一支（9D.7：原本這裡另寫「涵蓋 ≥ 335 天、不含起點那天」，兩邊說法會不同）。
WINDOW_DAYS = 365

_SNAPSHOT_SOURCE = "engine_c.financial_snapshots"
_BARS_SOURCE = "engine_c.price_history"


class ThreeLinesSourceError(RuntimeError):
    """名單或設定讀不到——不是某一格缺資料（那走 `absence_kind`），是整張表做不出來。"""


def load_config(path: Path | None = None) -> dict[str, Any]:
    """`config/three_lines.json`。版本不對、換算尺不成區間都直接拒絕——設定錯不得靜默退回預設。"""
    target = path or CONFIG_PATH
    try:
        config = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ThreeLinesSourceError(f"{target.name} 讀不到或不是 JSON：{exc}") from None
    if config.get("schema_version") != CONFIG_SCHEMA:
        raise ThreeLinesSourceError(f"{target.name} 的 schema_version 是 {config.get('schema_version')!r}，預期 {CONFIG_SCHEMA!r}")
    try:
        core.check_yardstick(config.get("yardstick"))
    except core.ThreeLinesInputError as exc:
        raise ThreeLinesSourceError(f"{target.name}：{exc}") from None
    if revenue_bounds(config) is None:
        raise ThreeLinesSourceError(f"{target.name} 的 revenue_multiple_bounds 要是 {{low, high}} 且 0 < low < high，"
                                    f"收到 {config.get('revenue_multiple_bounds')!r}")
    return config


def revenue_bounds(config: Mapping[str, Any]) -> tuple[float, float] | None:
    """設定檔的營收倍率界（low, high）；沒有或不成區間回 None——呼叫端說「這條核對做不了」，不退回一個猜的預設。"""
    node = config.get("revenue_multiple_bounds")
    if not isinstance(node, Mapping):
        return None
    low, high = core._num(node.get("low")), core._num(node.get("high"))
    if low is None or high is None or not 0 < low < high:
        return None
    return low, high


def open_readonly() -> sqlite3.Connection:
    """Engine C 正式庫的唯讀連線（不經 `get_conn()`，以免在讀取路徑上跑建表）。"""
    from engine_c.db import sqlite_path

    conn = sqlite3.connect(f"file:{sqlite_path().as_posix()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def board_tickers(state_dir: Path | None = None) -> tuple[list[str], dict[str, Any]]:
    """候選板 artifact 上的可開＋已持有 →（代號, 名單的出處）。讀不到 raise——不猜一份名單。"""
    from webapp.store import ArtifactUnavailable, StateArtifactStore

    try:
        board, _freshness = StateArtifactStore(state_dir).read("candidates")
    except ArtifactUnavailable as exc:
        raise ThreeLinesSourceError(f"候選板讀不到（{exc}）——名單不猜；先物化候選板，或直接給代號") from None
    groups = board.get("groups") or {}
    per_group = {group: [str(row["ticker"]) for row in groups.get(group) or () if row.get("ticker")]
                 for group in BOARD_GROUPS}
    note = {"list": "候選板（可開＋已持有）", "board_generated_at": board.get("generated_at"),
            "groups": {group: len(names) for group, names in per_group.items()},
            "holdings_status": (board.get("holdings") or {}).get("status")}
    return sorted({ticker for names in per_group.values() for ticker in names}), note


def _missing(kind: str, reason: str) -> dict[str, Any]:
    return {"absence_kind": kind, "reason": reason}


def _price(ticker: str, snapshot: Any, registry: Any) -> tuple[dict[str, Any], str | None]:
    """（現價觀測, company_id）。報價單位與結算幣別只問名冊；任何一步答不出來就缺席並說是哪一步。"""
    from identity.currency import resolve_quote_unit

    company_id = registry.company_id_for_ticker(ticker)
    if not company_id:
        return _missing("upstream_unavailable", "名冊解析不到這個代號（不猜公司身分）"), None
    company = registry.company(company_id)
    raw_unit, settlement = getattr(company, "market_quote_unit", None), getattr(company, "market_currency", None)
    if not raw_unit or not settlement:
        return _missing("upstream_unavailable", "名冊沒有可解析的 market_currency，判斷不了報價單位"), company_id
    unit = resolve_quote_unit(raw_unit)
    if unit is None:
        return _missing("upstream_unavailable", f"報價單位 {raw_unit!r} 沒登記在 currency_units.json"), company_id
    if snapshot is None:
        return _missing("not_yet_recorded", "financial_snapshots 沒有這一檔的列"), company_id
    if snapshot["price"] is None:
        return _missing("provider_missing", "快照沒有 price"), company_id
    raw = float(snapshot["price"])
    return {"value": unit.to_settlement(raw) if unit.is_minor_unit else raw, "currency": str(settlement).upper(),
            "as_of": snapshot["bar_date"], "quote_unit": str(raw_unit), "price_kind": snapshot["price_kind"],
            "source": _SNAPSHOT_SOURCE}, company_id


def _snapshot_field(snapshot: Any, column: str, name: str, **extra: Any) -> dict[str, Any]:
    if snapshot is None:
        return _missing("not_yet_recorded", "financial_snapshots 沒有這一檔的列")
    if snapshot[column] is None:
        return _missing("provider_missing", f"快照沒有{name}（{column}）")
    return {"value": float(snapshot[column]), "fetched_on": snapshot["snapshot_date"], "source": _SNAPSHOT_SOURCE, **extra}


def _consensus(conn: sqlite3.Connection, ticker: str, metric: str) -> dict[str, Any]:
    """最新一筆 `+1y` 共識，連同它自己的會計年度、家數與幣別。"""
    row = conn.execute(
        "SELECT snapshot_date, fiscal_period_end, fiscal_label, estimate_avg, estimate_low, estimate_high, analyst_count, "
        "currency, source FROM consensus_estimates WHERE ticker=? AND metric=? AND relative_label='+1y' "
        "ORDER BY snapshot_date DESC, fetched_at DESC LIMIT 1", (ticker, metric)).fetchone()
    if row is None:
        return _missing("provider_missing", f"consensus_estimates 沒有 +1y 的 {metric} 列")
    if row["estimate_avg"] is None:
        return _missing("provider_missing", f"+1y 的 {metric} 共識沒有估計值")
    if row["analyst_count"] is not None and int(row["analyst_count"]) == 0 and not row["estimate_avg"]:
        return _missing("provider_missing", f"+1y 的 {metric} 共識是空殼列（家數 0、估計值 0）")
    spread = {k: float(row[k]) for k in ("estimate_low", "estimate_high") if row[k] is not None}  # 判「打平附近」用
    return {"value": float(row["estimate_avg"]), "currency": row["currency"], "as_of": row["snapshot_date"],
            "fiscal_label": row["fiscal_label"], "fiscal_period_end": row["fiscal_period_end"],
            "analyst_count": row["analyst_count"], "source": f"engine_c.consensus_estimates（{row['source']}）", **spread}


def _bars(conn: sqlite3.Connection, ticker: str) -> dict[str, Any]:
    """近 365 天（含起點那天）的調整後收盤：最後一根與最高點。日線蓋不到起點 → 資料不足（不拿半年的高點冒充）。"""
    from shared import price_window

    span = conn.execute("SELECT MIN(bar_date) AS first, MAX(bar_date) AS last FROM price_history "
                        "WHERE ticker=? AND close_adjusted IS NOT NULL", (ticker,)).fetchone()
    if span is None or span["last"] is None:
        return _missing("not_yet_recorded", "price_history 沒有這一檔的日線")
    last_day = date.fromisoformat(str(span["last"])[:10])
    first_day = date.fromisoformat(str(span["first"])[:10])
    start, covered = price_window.window(first_day, last_day, WINDOW_DAYS)
    if not covered:
        return _missing("insufficient_evidence", f"日線只涵蓋 {(last_day - first_day).days} 天（{span['first']}～{span['last']}），"
                                                 f"不滿一年（蓋不到起點 {start.isoformat()}）")
    rows = conn.execute(
        "SELECT bar_date, close_adjusted FROM price_history WHERE ticker=? AND close_adjusted IS NOT NULL "
        "AND bar_date >= ? ORDER BY bar_date", (ticker, start.isoformat())).fetchall()
    top = max(rows, key=lambda row: row["close_adjusted"])
    return {"last": float(rows[-1]["close_adjusted"]), "high": float(top["close_adjusted"]),
            "last_date": rows[-1]["bar_date"], "high_date": top["bar_date"], "first_date": rows[0]["bar_date"],
            "bars": len(rows), "source": _BARS_SOURCE}


def _latest_snapshot(conn: sqlite3.Connection, ticker: str) -> Any:
    return conn.execute(
        "SELECT snapshot_date, bar_date, price_kind, price, shares_outstanding, cash_and_equivalents, total_debt, "
        "lease_liabilities, financial_currency FROM financial_snapshots WHERE ticker=? "
        "ORDER BY COALESCE(bar_date, snapshot_date) DESC, snapshot_date DESC LIMIT 1", (ticker,)).fetchone()


def listed_unit(ticker: str, company_id: str | None, conn: sqlite3.Connection, registry: Any, day: date) -> dict[str, Any]:
    """一個掛牌單位＝幾股普通股。財報與假設檔的股數是**普通股**，現價與共識 EPS 是**掛牌單位**的——掛存託憑證的公司兩者差一個比率
    （HIMX：1 ADS＝2 股；不換，市值差一倍）。

    規則沿用 `alpha.three_questions.own_history`（2026-11-03 批次三 E）：名冊登記了（`ordinary_per_listed_unit`，帶出處）就用 `day`
    那天生效的那一段；沒登記而申報人是 20-F／40-F（掛牌的可能是 ADS）＝不算、不猜；認得出是 10-Q／日韓定期申報人的＝1
    （`basis: "direct_listing"`）。

    **申報類別判不出來（`unknown`）的不算認得**——`classify_filer` 對它的說法是「不猜，消費端記缺席」。這裡回 1 但標成
    `basis: "assumed"`：這個 1 只是推定，要有佐證才能拿去算（`_unit_doubt`：假設檔的基本股數對得上快照的掛牌單位數）。
    R2 F3：以前它和 `direct_listing` 同形，沒登記的存託憑證只要在假設檔寫一句 explain 就能照比率 1 算出差一倍的市值。
    """
    company = registry.company(company_id) if company_id else None
    if company is None:
        return _missing("upstream_unavailable", "名冊解析不到這個代號（不猜公司身分）")
    if tuple(getattr(company, "ordinary_per_listed_unit", ()) or ()):
        hit = company.ordinary_per_listed_unit_on(day)
        if hit is None:
            return _missing("inputs_incompatible", f"{day.isoformat()} 早於名冊第一段掛牌單位比率的生效日——那天一個掛牌單位是幾股普通股沒登記，不猜")
        return {"value": float(hit.ordinary_shares), "basis": "registry", "source": f"名冊 ordinary_per_listed_unit：{hit.source}"}
    try:
        from engine_c.history_backfill import filer_class

        klass, _why = filer_class(conn, ticker, today=day)
    except sqlite3.OperationalError:  # 沒有 fundamental_history 表＝沒有申報紀錄可以判
        klass = "unknown"
    if klass == "foreign_annual":
        return _missing("inputs_incompatible", "20-F／40-F 發行人：財報的股數是普通股，掛牌的可能是 ADS——名冊沒有登記一個掛牌單位＝幾股普通股"
                                               "（`ordinary_per_listed_unit`），不猜")
    return {"value": 1.0, "basis": "assumed" if klass == "unknown" else "direct_listing", "source": None, "filer_class": klass}


def _unit_doubt(unit: Mapping[str, Any], basic: float | None, snapshot: Any, tolerance: float) -> tuple[str, str] | None:
    """推定的掛牌單位比率（`basis: "assumed"`）站不站得住。回 None＝站得住，或比率本來就不是推定的。

    唯一的佐證：假設檔的基本股數（普通股）對得上快照的股數（掛牌單位數）——掛的若是存託憑證，兩者會差一個比率（至少一倍）。
    站不住時回（哪一種, 理由）：`mismatch`＝兩邊都有、對不上；`unverifiable`＝沒有東西可以比。兩種都**不拿這個 1 去算**。
    """
    if unit.get("absence_kind") is not None or unit.get("basis") != "assumed":
        return None
    listed = snapshot["shares_outstanding"] if snapshot is not None else None
    if basic is None or listed is None:
        return "unverifiable", "沒有快照的股數（或假設檔的基本股數缺席）可以佐證「一個掛牌單位＝1 股普通股」"
    gap = _relative_gap(basic, float(listed))
    if gap > tolerance:
        return "mismatch", (f"假設檔的基本股數 {basic:,.0f} 和快照的掛牌單位數 {float(listed):,.0f} 差 {gap:.0%}"
                            f"（容忍 {tolerance:.0%}）")
    return None


def market_inputs(ticker: str, conn: sqlite3.Connection, registry: Any, *, today: date | None = None) -> dict[str, Any]:
    """做深卡在算的當下要的觀測：現價（結算幣別）、一個掛牌單位＝幾股普通股、明年的共識營收與共識 EPS。假設檔裡沒有這些——它們會變。"""
    price, company_id = _price(ticker, _latest_snapshot(conn, ticker), registry)
    day = today or date.today()
    try:
        day = date.fromisoformat(str(price.get("as_of"))[:10])  # 比率取現價那一天生效的
    except ValueError:
        pass
    return {"ticker": ticker, "company_id": company_id, "price": price,
            "listed_unit": listed_unit(ticker, company_id, conn, registry, day),
            "revenue_next": _consensus(conn, ticker, "revenue"), "eps_next": _consensus(conn, ticker, "eps")}


def screen_inputs(ticker: str, conn: sqlite3.Connection, registry: Any) -> dict[str, Any]:
    """一檔的觀測（`alpha.three_lines.screen_row` 的輸入）。"""
    snapshot = _latest_snapshot(conn, ticker)
    price, company_id = _price(ticker, snapshot, registry)
    reporting = snapshot["financial_currency"] if snapshot is not None else None
    lease = snapshot["lease_liabilities"] if snapshot is not None else None
    return {
        "ticker": ticker, "company_id": company_id, "price": price,
        "shares": _snapshot_field(snapshot, "shares_outstanding", "股數"),
        "cash": _snapshot_field(snapshot, "cash_and_equivalents", "帳上現金", currency=reporting),
        "debt": _snapshot_field(snapshot, "total_debt", "總債", currency=reporting, lease_liabilities=lease),
        "revenue_next": _consensus(conn, ticker, "revenue"),
        "eps_next": _consensus(conn, ticker, "eps"),
        "bars_52w": _bars(conn, ticker),
    }


def screen_table(tickers: Sequence[str] | None = None, *, today: date | None = None,
                 conn: sqlite3.Connection | None = None, registry: Any = None,
                 config: Mapping[str, Any] | None = None, state_dir: Path | None = None) -> dict[str, Any]:
    """整張快篩表（`three_lines_screen/1`）。`tickers` 不給＝候選板的可開＋已持有。唯讀、零網路、不寫任何東西。"""
    config = dict(config) if config is not None else load_config()
    if tickers is None:
        names, note = board_tickers(state_dir)
    else:
        names, note = sorted({str(t) for t in tickers}), {"list": "指定代號"}
    if registry is None:
        from identity.registry import get_registry

        registry = get_registry()
    own = conn is None
    conn = open_readonly() if own else conn
    try:
        rows = [core.screen_row(screen_inputs(ticker, conn, registry), config["yardstick"]) for ticker in names]
    finally:
        if own:
            conn.close()
    return core.screen_table(rows, config["yardstick"], today=today or date.today(),
                             stale_after_days=int(config.get("stale_after_days", 14)), source_note=note)


# ---------------------------------------------------------------------------
# 做深卡（Step 9B.2）：兩道機械核對
# ---------------------------------------------------------------------------

WatchLoader = Callable[[], Mapping[str, Any]]

#: 出處檔只收一手節錄——和敘事逐句核對同一條分類（`alpha.narrative.fact_check.classify_ref` 的 `raw`；L16 不另造第二套）：
#: `library/private/` 底下是自家筆記（敘事、故事頁、蒐證包、手工卡）與只指路的私有文件（券商報告），都不算原文。
#: 原文只在私有區有全文的，把那幾頁存成 `library/raw/` 的文字節錄再引用。
EVIDENCE_DIR = "library/raw"
#: 一句引文拿掉空白後至少這麼長（太短的引文在哪份文件都找得到）。
QUOTE_MIN_CHARS = 8
#: 第二道對帳的五項（照卡上的閱讀順序）。`explain` 的鍵＝"recon:<項>"；**只收真的對不上的項**（對得上還寫 explain＝預先豁免，拒收）。
RECON_ITEMS: Mapping[str, str] = {"cash": "現金", "short_term_investments": "短期投資", "customer_deposits": "客戶預收款",
                                  "debt": "有息負債", "shares": "股數"}
#: 對帳一項的四種結果：對上｜對不上（寫了說明才收）｜沒有第二個來源可核（印 W-NOCHECK）｜金額沒得比、但倍率有旁證。
RECON_STATUS: tuple[str, ...] = ("matched", "mismatch", "not_checked", "scale_only")
#: 倍率的旁證（`scale_only` 那幾列）：引文自帶單位字；或和一筆**對過帳的**金額出自同一份出處檔、同一個倍率。
SCALE_EVIDENCE: Mapping[str, str] = {"unit_word": "引文自帶單位字", "same_doc": "和對過帳的金額同一份出處檔、同一個倍率"}
#: 「寫了說明才收」的四種警告；`explain` 的鍵分別是 "recon:<項>"、"scale:<出處檔或欄位>"、"revenue_multiple:<情境的營收那一格>"、
#: "revenue_order:<做滿情境的營收那一格>"（鍵的前綴照 `EXPLAIN_PREFIXES`，命令列與卡上的說明都讀這一份）。
EXPLAINABLE: tuple[str, ...] = ("W-RECON", "W-SCALE", "W-REVMULT", "W-REVORDER")
#: 營收倍率把關（Phase 9C Step 9C.2；使用者 2026-12-09 第 5 題）：低谷與每個做滿情境的營收假設 ÷ 同一份假設檔最新完整年度的營收，
#: 落在 `config/three_lines.json` 的 `revenue_multiple_bounds` 以外＝寫了說明才收。不判情境合不合理。
#: ⚠ 界寬 200 倍：只擋得到真實倍數約 2 倍以上的情境多一個 0、約 1 倍以下的少一個 0（9C.2 R2 F1：六張卡 17 個情境列，單一情境多一個 0
#: 溜過 7 列、少一個 0 溜過 14 列）——加上下一條後是 2 列與 3 列。
REVENUE_MULTIPLE_PREFIX = "revenue_multiple:"
#: 低谷不比做滿多（9C.2 R2 條件修正）：低谷情境營收的上緣高過某個做滿情境的下緣＝寫了說明才收；鍵是那個做滿情境的營收那一格。
#: 擋的是低谷多一個 0、做滿少一個 0；不需要年度營收、不讀設定檔。
REVENUE_ORDER_PREFIX = "revenue_order:"
EXPLAIN_PREFIXES: tuple[str, ...] = ("recon:", "scale:", REVENUE_MULTIPLE_PREFIX, REVENUE_ORDER_PREFIX)
_YEAR_REVENUE = re.compile(r"^margin_history\.years\[\d+\]\.revenue$")
_SCENARIO_REVENUE = re.compile(r"^(?:floor|ceiling\[\d+\])\.revenue$")
#: `card_view` 的三種回答（給 9C 的契約）：有卡、還沒有卡、帳上那一版讀不懂。
CARD_VIEW_STATUS: tuple[str, ...] = ("ok", "no_card", "unreadable")
#: 過期判定的三種回答：沒過期、Engine C 已有更新一期的財報數字、資產負債表日太舊。
STALE_STATES: tuple[str, ...] = ("fresh", "newer_filing", "period_age")
_ELLIPSIS = ("…", "...", "⋯")


@dataclass
class SpecReport:
    """一份假設檔的檢查結果：契約（形狀）＋第一道（引文）＋第二道（對帳）。不寫任何東西。"""
    ticker: str
    company_id: str | None
    findings: list[Finding] = field(default_factory=list)
    reconciliation: list[dict[str, Any]] = field(default_factory=list)
    quotes_checked: int = 0
    explain: dict[str, str] = field(default_factory=dict)
    tolerance: float = 0.0

    @property
    def errors(self) -> list[Finding]:
        return [f for f in self.findings if f.is_error]

    @property
    def warnings(self) -> list[Finding]:
        return [f for f in self.findings if not f.is_error]

    @property
    def unexplained(self) -> list[Finding]:
        """對帳對不上、或倍率有疑問，假設檔又沒寫 `explain` 的那幾條——有任何一條就不收。"""
        return [f for f in self.warnings if f.code in EXPLAINABLE and not any(key in self.explain for key in f.samples)]

    def summary(self) -> dict[str, Any]:
        """記在帳上那一列的摘要：當時核了什麼、差多少、哪幾條是寫了說明才收的。"""
        return {"errors": len(self.errors), "warnings": [f.line() for f in self.warnings],
                "quotes_checked": self.quotes_checked, "tolerance": self.tolerance,
                "reconciliation": self.reconciliation,
                "explained": {key: text for key, text in self.explain.items()}}

    def as_dict(self) -> dict[str, Any]:
        return {"ticker": self.ticker, "company_id": self.company_id, "quotes_checked": self.quotes_checked,
                "tolerance": self.tolerance, "reconciliation": self.reconciliation,
                "errors": [f.as_dict() for f in self.errors], "warnings": [f.as_dict() for f in self.warnings],
                "unexplained": [f.as_dict() for f in self.unexplained]}


def _default_watches() -> Mapping[str, Any]:
    from engine_b.event_watch import load_watches

    return load_watches()


def _evidence_file(doc: str, root: Path) -> tuple[Path | None, str | None]:
    """出處檔 →（檔案, 不收的理由）。只收一手節錄：`library/raw/` 底下的文字檔（見 `EVIDENCE_DIR`）。"""
    from alpha.narrative.fact_check import classify_ref
    from alpha.providers.fact_checks import MAX_TEXT_BYTES, TEXT_SUFFIXES

    text = str(doc).replace("\\", "/")
    raw = Path(text)
    if raw.is_absolute() or raw.drive or text.startswith("/") or ".." in raw.parts:
        return None, "要寫成庫內的相對路徑（不收絕對路徑與 ..）"
    target = (root / raw).resolve()
    if classify_ref(text) != "raw" or (root.resolve() / EVIDENCE_DIR).resolve() not in target.parents:
        return None, (f"不是 {EVIDENCE_DIR}/ 的一手節錄——library/private 底下是自家筆記與只指路的私有文件，不算原文；"
                      f"把原文那幾頁存成 {EVIDENCE_DIR}/ 的文字節錄再引用")
    if not target.is_file():
        return None, "找不到這個檔"
    if target.suffix.lower() not in TEXT_SUFFIXES or target.stat().st_size > MAX_TEXT_BYTES:
        return None, f"不是文字節錄（{target.suffix or '無副檔名'}）——這裡核不了，把那幾頁存成文字節錄再引用"
    return target, None


def _excerpt_text(target: Path) -> tuple[str, str]:
    """（原文, 整份）。原文＝節錄檔裡**不是我們自己寫的**行：檔頭的出處與日期行、`NOTE:` 段、`Research excerpt` 改寫、
    宣告整份是改寫的檔，都是我們的話（判法只有一份：`alpha.providers.fact_checks.file_lines`，2026-11-12／13 用全目錄校準過；
    那兩段裡引號內的字照慣例是逐字原文，照收）。引文只對原文——從我們自己的註記抄來的數，工具拿註記當原文就一定對得上（L18）。
    """
    from alpha.providers.fact_checks import file_lines

    original = "\n".join(line.text for line in file_lines(target, target.name) if not line.own)
    return original, target.read_text(encoding="utf-8", errors="replace")


def _quote_parts(quote: str) -> list[str]:
    parts = [quote]
    for mark in _ELLIPSIS:
        parts = [piece for part in parts for piece in part.split(mark)]
    return [normalize_for_match(part) for part in parts]


def _check_quotes(inputs: Sequence[Mapping[str, Any]], root: Path) -> tuple[list[Finding], int]:
    """第一道：每個事實的引文逐字在出處檔的**原文**裡、數字以完整的一個數連同列名出現、時鐘的日期寫法在引文裡。"""
    findings: list[Finding] = []
    texts: dict[Path, tuple[str, str]] = {}

    def read(target: Path) -> tuple[str, str]:
        if target not in texts:
            texts[target] = _excerpt_text(target)
        return texts[target]

    checked = 0
    for entry in inputs:
        path = entry["path"]
        for row in entry.get("searched") or ():
            _target, why = _evidence_file(row["doc"], root)
            if why is None:
                continue
            if entry.get("form") == "none":  # 「查過、沒有」在算術上是 0——查的那份文件不在庫裡，這個 0 沒有人能複核
                findings.append(Finding("E-SEARCHED", f"{path}：宣告「查過、沒有」，但查的那份 {row['doc']} {why}——先把它存進庫"))
            else:
                findings.append(Finding("W-SEARCHED", f"{path}：searched 寫的 {row['doc']} {why}——這一格沒有人能複核"))
        source = entry.get("source")
        if not isinstance(source, Mapping):
            continue
        checked += 1
        doc, quote = str(source["doc"]), str(source["quote"])
        target, why = _evidence_file(doc, root)
        if target is None:
            findings.append(Finding("E-QUOTE", f"{path}：出處檔 {doc} {why}"))
            continue
        parts = _quote_parts(quote)
        if max((len(part) for part in parts), default=0) < QUOTE_MIN_CHARS:
            findings.append(Finding("E-QUOTE", f"{path}：引文太短（連續的一段拿掉空白不到 {QUOTE_MIN_CHARS} 個字）——要帶得出它是哪一句、哪一列",
                                    (quote[:80],)))
            continue
        body, whole = read(target)
        if not quote_found(quote, normalize_for_match(body)):
            if quote_found(quote, normalize_for_match(whole)):
                findings.append(Finding("E-QUOTE", f"{path}：引文只出現在 {doc} 裡我們自己寫的行（檔頭的標示行、NOTE 段、Research excerpt 改寫）"
                                                   f"——那不是原文；抄原文的那一列", (quote[:80],)))
            else:
                findings.append(Finding("E-QUOTE", f"{path}：引文不在 {doc} 裡（逐字比對，只忽略空白與全半形；刪節號隔開的每一段都要找得到）",
                                        (quote[:80],)))
            continue
        text = entry.get("text")
        if entry.get("kind") in ("money", "count", "fraction") and isinstance(text, str):
            if not core.number_in_quote(text, quote):
                findings.append(Finding("E-QUOTE", f"{path}：text {text!r} 沒有以完整的一個數出現在引文裡（不收抄短、抄長、換過單位的數）",
                                        (quote[:80],)))
            elif not core.number_in_document(text, quote, body):
                findings.append(Finding("E-QUOTE", f"{path}：{text!r} 在 {doc} 裡不是以完整的一個數、連同它的列名出現——"
                                                   f"引文要把列名和這個數抄在同一段（中間不放刪節號），而且數字不能抄短", (quote[:80],)))
        written = entry.get("as_written")
        if entry.get("kind") == "date" and isinstance(written, str) and normalize_for_match(written) not in normalize_for_match(quote):
            findings.append(Finding("E-QUOTE", f"{path}：as_written {written!r} 不在引文裡——日期要照原文怎麼寫抄下來", (quote[:80],)))
    return findings, checked


#: 等待 registry 裡已經關掉的狀態（`engine_b.event_watch.WATCH_STATUSES` 的後兩個）：卡指著它＝那個日期沒人等了。
CLOSED_WATCH_STATUSES: tuple[str, ...] = ("consumed", "expired")


def _check_watches(inputs: Sequence[Mapping[str, Any]], watch_loader: WatchLoader | None) -> list[Finding]:
    """供給時鐘的每個日期都要對得到等待 registry 的一筆——日期寫下的那一刻就登記（AGENTS：等待不得消失）。"""
    wanted = sorted({str(entry["watch_id"]).strip() for entry in inputs
                     if isinstance(entry.get("watch_id"), str) and entry["watch_id"].strip()})
    if not wanted:
        return []
    try:
        data = (watch_loader or _default_watches)()
    except Exception as exc:  # noqa: BLE001 — registry 讀不到是「沒核」，不是「不存在」
        return [Finding("W-WATCH", f"等待 registry 讀不到（{type(exc).__name__}）——watch_id 沒核，不是通過", tuple(wanted))]
    rows = {str(row.get("watch_id")): row for row in data.get("watches") or () if isinstance(row, Mapping)}
    missing = [watch for watch in wanted if watch not in rows]
    closed = [f"{watch}（{rows[watch].get('status')}）" for watch in wanted
              if watch in rows and rows[watch].get("status") in CLOSED_WATCH_STATUSES]
    findings = []
    if missing:
        findings.append(Finding("E-WATCH", "supply_clock 的 watch_id 在等待 registry 找不到：" + "、".join(missing)
                                + "——先登記等待，再把編號填進來"))
    if closed:  # 找得到不等於還在等（2026-12-10 SILEX.ST：喚醒敘事的日期 watch 一換版就被收掉，卡還指著它）
        findings.append(Finding("E-WATCH", "supply_clock 的 watch_id 已經收掉：" + "、".join(closed)
                                + "——日期不再有人等。重登；可開／不要的敘事別用喚醒敘事的日期 watch（那是缺 X 在等的事，"
                                  "敘事一換版就收掉），寫成敘事的反證或加碼條件、卡指向它的 watch"))
    return findings


def _relative_gap(left: float, right: float) -> float:
    biggest = max(abs(left), abs(right))
    return 0.0 if biggest == 0 else abs(left - right) / biggest


def _history_rows(conn: sqlite3.Connection, ticker: str, metric: str, period_end: str | None = None) -> list[Any]:
    """`fundamental_history` 的列：給期末日＝那一期的全部申報（最晚申報的在前）；不給＝全部期別。表不存在回空——呼叫端印「沒核」。"""
    try:
        if period_end is None:
            return conn.execute(
                "SELECT period_end, filed, form, value, unit_scale, currency FROM fundamental_history "
                "WHERE ticker=? AND metric=? ORDER BY period_end, filed", (ticker, metric)).fetchall()
        return conn.execute(
            "SELECT period_end, filed, form, value, unit_scale, currency FROM fundamental_history "
            "WHERE ticker=? AND metric=? AND period_end=? ORDER BY filed DESC", (ticker, metric, period_end)).fetchall()
    except sqlite3.OperationalError:
        return []


def _amount(value: float) -> str:
    return f"{value:,.0f}"


def _written_explain(spec: Mapping[str, Any]) -> dict[str, str]:
    """假設檔 `explain` 裡**算數的**說明：一句話、夠長（和改版理由同一個下限）。寫「ok」不算說明。"""
    raw = spec.get("explain") if isinstance(spec.get("explain"), Mapping) else {}
    return {str(key): text.strip() for key, text in raw.items()
            if isinstance(text, str) and len(text.strip()) >= REVISION_REASON_MIN}


def _doc_key(doc: Any) -> str:
    return str(doc).replace("\\", "/").strip()


def _bare_money(entry: Mapping[str, Any]) -> tuple[str, float] | None:
    """（出處檔, 倍率）——只給**引文沒有自帶單位字**的金額事實，其餘回 None。

    自帶單位字的那幾格各憑自己的引文（契約已經核過它和 `scale` 一致）；表格裡的數不帶單位，倍率寫在表頭——同一份檔的這種數才互相比。
    """
    source, scale = entry.get("source"), entry.get("scale")
    if (entry.get("kind") != "money" or entry.get("form") != "fact" or not isinstance(source, Mapping)
            or entry.get("unit_word_scale") is not None or isinstance(scale, bool) or not isinstance(scale, (int, float))):
        return None
    return _doc_key(source.get("doc")), float(scale)


def _reconcile(spec: Mapping[str, Any], inputs: Sequence[Mapping[str, Any]], ticker: str, conn: sqlite3.Connection,
               tolerance: float, unit: Mapping[str, Any],
               bounds: tuple[float, float] | None = None) -> tuple[list[dict[str, Any]], list[Finding]]:
    """第二道：假設檔的現金、短期投資、客戶預收款、有息負債、股數，對 Engine C 的同一個東西；順帶核倍率（`scale`）自己一不一致。

    兩邊的口徑本來就不完全一樣（Engine C 的快照現金含短期投資、總債含租賃），所以每一項都列出**幾種合理的加總**互比，
    最接近的那一對差在容忍內就算對上；全部對不上才是 WARN——那多半是 `scale` 少寫或多寫了三個 0。
    `unit`＝`listed_unit()` 的回答：快照的股數是掛牌單位，乘上比率換回普通股才和假設檔比；比率查不到就不拿快照比。

    「最接近的一對」有一個洞（R2 F1）：現金那一項只要「不受限現金」自己對得上就過，短期投資的倍率錯一千倍它看不到；
    客戶預收款 Engine C 根本沒有。所以這兩格各自成一項——短期投資對快照的「現金含短期投資」；客戶預收款金額沒得比，
    只看它的倍率有沒有旁證（`SCALE_EVIDENCE`），沒有就印「沒核」。另外兩條不靠 Engine C 的倍率檢查：同一份出處檔的金額倍率要一致
    （Engine C 沒有的金額靠這一條）、稀釋股數不該比基本股數多。

    幾格相加（`sum`）的格子：合計當一個數去比；倍率的旁證逐格看（`cells`）、同檔倍率一致也是逐格比。
    """
    by_path = {entry["path"]: entry for entry in inputs}
    explain = _written_explain(spec)
    declared = spec.get("explain") if isinstance(spec.get("explain"), Mapping) else {}
    currency, bs_end = spec.get("currency"), spec.get("balance_sheet_period_end")
    snapshot = _latest_snapshot(conn, ticker)
    reporting = str(snapshot["financial_currency"]).upper() if snapshot is not None and snapshot["financial_currency"] else None
    findings: list[Finding] = []
    rows: list[dict[str, Any]] = []
    issues: set[str] = set()  # 這一份**真的有**的差異——explain 只收這幾個鍵
    anchors: set[tuple[str, float]] = set()  # 和 Engine C 對上的金額事實：它的（出處檔, 倍率）可以借給同一份檔的其他金額當旁證
    if snapshot is not None and reporting and isinstance(currency, str) and reporting != currency:
        findings.append(Finding("W-CURRENCY", f"假設檔的財報幣別是 {currency}，Engine C 快照的財報幣別是 {reporting}——"
                                              "快照的現金與負債不拿來對帳（不換算）"))

    def known(path: str) -> float | None:
        entry = by_path.get(path) or {}
        return entry.get("value") if entry.get("form") in ("fact", "none") else None

    def history(metric: str, name: str, **tags: Any) -> list[dict[str, Any]]:
        """同一期、同一個幣別、最晚申報的那一筆（更正申報蓋過原申報）。"""
        for row in _history_rows(conn, ticker, metric, bs_end if isinstance(bs_end, str) else ""):
            if str(row["currency"]).upper() == currency:
                return [{"source": f"engine_c.fundamental_history.{metric}", "same_period": True,
                         "label": f"同期 {row['period_end']}（{row['form']}，{name}）",
                         "value": float(row["value"]) * float(row["unit_scale"] or 1), **tags}]
        return []

    def snapshot_money(column: str, name: str, minus: str | None = None) -> list[dict[str, Any]]:
        if snapshot is None or snapshot[column] is None or (reporting and reporting != currency):
            return []
        fetched = snapshot["snapshot_date"]
        out = [{"source": f"{_SNAPSHOT_SOURCE}.{column}", "same_period": False,
                "label": f"最新快照（抓取日 {fetched}，期別不明；{name}）", "value": float(snapshot[column])}]
        if minus and snapshot[minus] is not None:
            out.append({"source": f"{_SNAPSHOT_SOURCE}.{column}−{minus}", "same_period": False,
                        "label": f"最新快照（抓取日 {fetched}，期別不明；{name}扣租賃負債）",
                        "value": float(snapshot[column]) - float(snapshot[minus])})
        return out

    def flag(code: str, key: str, message: str) -> str | None:
        """一條「寫了說明才收」的差異（`EXPLAINABLE`）。回假設檔寫的那句說明——夠長才算，沒有回 None。"""
        issues.add(key)
        said = explain.get(key)
        ask = (f"確認無誤的話，在假設檔的 explain 加一句 \"{key}\"（{REVISION_REASON_MIN} 字以上：差在哪裡、為什麼沒錯）"
               + ("——現在寫的那句太短，不算" if key in declared else ""))
        findings.append(Finding(code, message + (f"已寫說明：{said}" if said else ask), (key,)))
        return said

    def cells(path: str) -> list[Mapping[str, Any]]:
        """這一格底下真的附出處的格子：單格事實是它自己；幾格相加（`sum`）是它的各格——倍率的旁證逐格看。"""
        entry = by_path.get(path) or {}
        return [by_path.get(part) or {} for part in entry.get("parts") or ()] or [entry]

    def scale_evidence(path: str) -> str | None:
        """這一格的倍率有沒有旁證。幾格相加的要**每一格**都有——有一格沒有，合計就沒有。"""
        proofs: list[str | None] = []
        for one in cells(path):
            if one.get("form") == "fact" and one.get("unit_word_scale") is not None:
                proofs.append("unit_word")
            else:
                bare = _bare_money(one)
                proofs.append("same_doc" if bare is not None and bare in anchors else None)
        if None in proofs:
            return None
        return "same_doc" if "same_doc" in proofs else "unit_word"

    def missing(path: str, name: str) -> str:
        """這一格沒有數可比的理由：宣告缺席；或沒讀成——那一格自己已經報了 ERROR，不把它說成「宣告缺席」。"""
        form = (by_path.get(path) or {}).get("form")
        return f"假設檔的{name}宣告缺席" if form == "absent" else f"假設檔的{name}沒有讀成（見這一格自己的 ERROR）"

    def settle(item: str, variants: list[dict[str, Any]], comparands: list[dict[str, Any]], why_not: str | None, *,
               own: float | None, evidence: str | None = None, fatal: str | None = None) -> dict[str, Any]:
        """一項的結果（`RECON_STATUS`）。`own`＝假設檔**這一格自己**的數（None＝沒有數：宣告缺席或沒讀成）；
        `evidence`＝沒得比的時候，改看哪一格的倍率有沒有旁證；`fatal`＝對不上時不收說明、直接拒收的理由。

        `own` 不能用 `variants` 是不是空的代替（R2）：短期投資是連同現金一起比的，現金缺席時它沒有可比的組合，
        但它自己有數、倍率照樣沒人把關——這種要印「沒核」；只有這一格自己沒有數，才沒有倍率可言。
        """
        key, label = f"recon:{item}", RECON_ITEMS[item]
        row: dict[str, Any] = {"item": item, "label": label, "spec": variants, "engine": comparands, "tolerance": tolerance,
                               "has_number": own is not None}
        rows.append(row)
        if why_not is None and not comparands:
            why_not = "Engine C 沒有可以比的數（同期的財報數字與最新快照都沒有）"
        if why_not is not None:
            proof = scale_evidence(evidence) if evidence else None
            if proof is not None:
                row.update(status="scale_only", reason=why_not, scale_evidence=proof)
                return row
            row.update(status="not_checked", reason=why_not)
            hint = "（引文沒有自帶單位字，也沒有和對過帳的金額出自同一份出處檔、同一個倍率）" if evidence else ""
            tail = f"——這一項的 scale 沒有第二個來源把關{hint}" if own is not None else ""  # 這一格自己沒有數，也就沒有倍率可言
            findings.append(Finding("W-NOCHECK", f"{label}沒對帳：{why_not}{tail}", (key,)))
            return row
        # 有「非對上不可」的對照（股數：現在的掛牌單位數）就只認它——別的對照對上了也救不回來
        pool = [c for c in comparands if c.get("required")] or comparands
        # 同期的現金及約當現金不含短期投資：不拿它去配「現金＋短期投資」（現金少寫三個 0、短期投資剛好補上，會湊成一對）
        pairs = [(v, c) for v in variants for c in pool if not (c.get("plain_only") and v.get("with_investments"))]
        gap, ours, theirs = min(((_relative_gap(v["value"], c["value"]), v, c) for v, c in pairs), key=lambda found: found[0])
        row.update(status="matched" if gap <= tolerance else "mismatch",
                   best={"spec": ours["label"], "spec_value": ours["value"], "engine": theirs["label"],
                         "engine_value": theirs["value"], "same_period": theirs["same_period"], "rel_diff": gap,
                         "with_investments": bool(ours.get("with_investments"))})
        if gap > tolerance:
            shown = (f"{label}對不上 Engine C：假設檔 " + "／".join(f"{v['label']} {_amount(v['value'])}" for v in variants)
                     + "；Engine C " + "／".join(f"{c['label']} {_amount(c['value'])}" for c in pool)
                     + ("（只認這一個；" + "／".join(f"{c['label']} {_amount(c['value'])}" for c in comparands if c not in pool)
                        + " 不拿來判定）" if len(pool) < len(comparands) else "")
                     + f"；最接近的一對也差 {gap:.0%}（容忍 {tolerance:.0%}）。")
            if fatal is not None:
                issues.add(key)
                row.update(explained=False, explain=None)
                findings.append(Finding("E-UNIT", shown + fatal, (key,)))
            else:
                said = flag("W-RECON", key, shown + "scale 填錯會差一千倍——先回頭看原文；")
                row.update(explained=said is not None, explain=said)
        return row

    def anchor(row: Mapping[str, Any], path: str) -> None:
        """對上 Engine C 的金額，它的（出處檔, 倍率）可以借給同一份檔的其他金額當旁證。

        幾格相加的合計對上了，只在**每一格都出自同一份檔、同一個倍率**時才借得出去：合計差在容忍內擋不住其中一小格倍率錯
        （88 裡的 5.7 少三個 0，合計只差 6%）——各格同檔同倍率時這種錯不存在，分散在幾份檔時就不替任何一份作保。
        ⚠ 那一小格自己的錯不另外印警告（各格不同檔時，「同一份出處檔倍率要一致」也看不到它）：它留在合計裡，誤差上限就是容忍度。
        """
        bares = [_bare_money(one) for one in cells(path)]
        if row["status"] == "matched" and None not in bares and len(set(bares)) == 1:
            anchors.add(bares[0])

    # 現金：假設檔的幾種加總 × Engine C 的同期現金／快照現金
    cash = known("cash.unrestricted_cash")
    investments, restricted = known("cash.short_term_investments"), known("cash.restricted_cash")
    variants: list[dict[str, Any]] = []
    if cash is not None:
        variants.append({"label": "不受限現金", "value": cash})
        if investments:
            variants.append({"label": "不受限現金＋短期投資", "value": cash + investments, "with_investments": True})
        if restricted:
            variants.append({"label": "不受限現金＋受限現金", "value": cash + restricted})
        if investments and restricted:
            variants.append({"label": "不受限現金＋短期投資＋受限現金", "value": cash + investments + restricted,
                             "with_investments": True})
    no_cash = missing("cash.unrestricted_cash", "不受限現金")
    cash_row = settle("cash", variants, history("cash", "現金及約當現金", plain_only=True)
                      + snapshot_money("cash_and_equivalents", "含短期投資"),
                      None if cash is not None else no_cash, own=cash)
    anchor(cash_row, "cash.unrestricted_cash")

    # 有息負債
    debt = known("cash.interest_bearing_debt")
    anchor(settle("debt", [{"label": "有息負債", "value": debt}] if debt is not None else [],
                  history("total_debt", "長期借款") + snapshot_money("total_debt", "總債含租賃", "lease_liabilities"),
                  None if debt is not None else missing("cash.interest_bearing_debt", "有息負債"), own=debt),
           "cash.interest_bearing_debt")

    # 短期投資：能比的只有快照的「現金含短期投資」。現金那一項最接近的一對若已經把短期投資算進去，那一列就是它的結果，不重複比。
    if investments and not (cash_row.get("best") or {}).get("with_investments"):
        with_them = [v for v in variants if v.get("with_investments")]
        snap = snapshot_money("cash_and_equivalents", "含短期投資")
        settle("short_term_investments", with_them, snap,
               None if with_them and snap else (f"{no_cash}（短期投資是連同現金一起比的）" if not with_them
                                                else "能比的只有快照的「現金含短期投資」，這一檔沒有可用的快照"),
               own=investments, evidence="cash.short_term_investments")

    # 客戶預收款：Engine C 沒有這一項，金額沒得比——只看它的倍率有沒有旁證
    deposits = known("cash.customer_deposits")
    if deposits:
        settle("customer_deposits", [{"label": "客戶預收款", "value": deposits}], [],
               "Engine C 沒有客戶預收款（合約負債）這一項，金額沒得比", own=deposits, evidence="cash.customer_deposits")

    # 股數：財報封面的股數（取離假設檔那個日子最近的一筆）與快照股數。
    # 有快照就**只認快照**：卡片是拿「現價 × 現在的掛牌單位數」當市值，假設檔的股數要對得上現在的數——封面日之後分割過、
    # 大幅增資、或掛的是存託憑證而名冊沒登記比率，封面股數照樣對得上（它本來就是從同一份財報抄的），只有快照會說話。
    shares = known("ownership.basic_shares")
    comparands: list[dict[str, Any]] = []
    target = (by_path.get("ownership.basic_shares") or {}).get("period_end") or (bs_end if isinstance(bs_end, str) else None)
    covers = _history_rows(conn, ticker, "shares_outstanding_cover")
    if covers and target:
        try:
            wanted = date.fromisoformat(str(target))
            nearest = min(covers, key=lambda row: (abs((date.fromisoformat(str(row["period_end"])[:10]) - wanted).days),
                                                   str(row["filed"])))
            comparands.append({"source": "engine_c.fundamental_history.shares_outstanding_cover", "same_period": False,
                               "label": f"財報封面股數（{nearest['period_end']}，{nearest['form']}）",
                               "value": float(nearest["value"]) * float(nearest["unit_scale"] or 1)})
        except ValueError:
            pass
    if snapshot is not None and snapshot["shares_outstanding"] is not None and unit.get("absence_kind") is None:
        ratio = float(unit["value"])  # 快照的股數是掛牌單位（HIMX：ADS 數），乘上比率才是普通股
        comparands.append({"source": f"{_SNAPSHOT_SOURCE}.shares_outstanding", "same_period": False, "required": True,
                           "label": f"最新快照（抓取日 {snapshot['snapshot_date']}" + (f"；掛牌單位 × {ratio:g}" if ratio != 1 else "") + "）",
                           "value": float(snapshot["shares_outstanding"]) * ratio})
    # 比率是推定的 1（R2 F3）：股數對不上時分不出是股數錯還是比率不是 1——explain 救不了，要名冊說話
    hunch = _unit_doubt(unit, shares, snapshot, tolerance)
    settle("shares", [{"label": "基本股數", "value": shares}] if shares is not None else [], comparands,
           None if shares is not None else missing("ownership.basic_shares", "基本股數"), own=shares,
           fatal=("掛牌單位比率是推定的 1（申報類別判不出來、名冊也沒登記 `ordinary_per_listed_unit`），分不出是股數錯還是比率不是 1："
                  "掛的是存託憑證就先在名冊登記比率（附出處）；直接掛普通股就登記 1，再回頭核股數的 scale。這一條寫 explain 沒有用")
           if hunch is not None and hunch[0] == "mismatch" else None)
    if hunch is not None and hunch[0] == "unverifiable":
        findings.append(Finding("W-UNIT", f"掛牌單位比率是推定的 1、還沒有佐證：{hunch[1]}——三條線會宣告算不出來，"
                                          "直到快照有股數可比、或名冊登記了 `ordinary_per_listed_unit`"))

    # 倍率自己一不一致（不靠 Engine C）
    groups: dict[str, dict[float, list[str]]] = {}
    for entry in inputs:
        bare = _bare_money(entry)
        if bare is not None:
            groups.setdefault(bare[0], {}).setdefault(bare[1], []).append(str(entry["path"]))
    for doc, by_scale in sorted(groups.items()):
        if len(by_scale) > 1:
            shown = "；".join(f"×{core.scale_text(scale)}：{'、'.join(paths)}" for scale, paths in sorted(by_scale.items()))
            flag("W-SCALE", f"scale:{doc}", f"同一份出處檔 {doc} 的金額用了不一樣的倍率（{shown}）——同一張表通常只有一個單位，"
                                            "差的可能就是三個 0；先回頭看原文的表頭。")
    dilutive = known("ownership.dilutive_shares")
    if shares and dilutive and dilutive > shares:
        flag("W-SCALE", "scale:ownership.dilutive_shares",
             f"稀釋股數（基本股數以外的增量）{_amount(dilutive)} 比基本股數 {_amount(shares)} 還多——真有這麼多可轉債、認股權的公司不多，"
             "更常見的是 scale 多寫了三個 0，或把「稀釋後的總股數」填成了增量；先回頭看原文。")

    # 營收倍率（Phase 9C Step 9C.2）：情境的營收假設 ÷ 最新完整年度營收（margin_history 最後一年、附出處的事實）。
    # 基準取同一份假設檔，不取 Engine C——Engine C 的營收口徑與幣別未必和假設檔一樣，拿來除會冒出假的「錯一級」
    years = [entry for entry in inputs
             if _YEAR_REVENUE.match(str(entry.get("path"))) and entry.get("form") == "fact" and entry.get("value")]
    scenarios = [entry for entry in inputs
                 if _SCENARIO_REVENUE.match(str(entry.get("path"))) and entry.get("form") == "assumption"]
    if scenarios and bounds is None:
        findings.append(Finding("W-NOCHECK", "營收倍率沒核（這條核對做不了）：設定檔沒有可用的 revenue_multiple_bounds——不當通過、也不擋",
                                (f"{REVENUE_MULTIPLE_PREFIX}config",)))
    elif scenarios and not years:
        findings.append(Finding("W-NOCHECK", "營收倍率沒核（這條核對做不了）：假設檔沒有可比的完整年度營收（margin_history 沒有一年是附出處的事實）"
                                             "——不當通過、也不擋", (f"{REVENUE_MULTIPLE_PREFIX}base",)))
    elif scenarios and bounds is not None:
        base, (floor_x, ceiling_x) = years[-1], bounds
        base_value = float(base["value"])
        for entry in scenarios:
            low, high = float(entry["low"]) / base_value, float(entry["high"]) / base_value
            if low < floor_x or high > ceiling_x:
                flag("W-REVMULT", f"{REVENUE_MULTIPLE_PREFIX}{entry['path']}",
                     f"{entry['path']} 的營收假設 {_amount(entry['low'])}–{_amount(entry['high'])} 是最新完整年度"
                     f"（{base.get('period_end') or base['path']}）營收 {_amount(base_value)} 的 {low:.3g}–{high:.3g} 倍，"
                     f"在 {floor_x:g}–{ceiling_x:g} 倍以外——最常見的是 scale 錯一級，先回頭看假設的倍率。")
    # 低谷不比做滿多（R2 條件修正）：倍率界擋不到低谷多一個 0（低谷的真實倍數多在 0.5–2 倍，乘十還在界內）
    floor_entry = next((entry for entry in scenarios if entry["path"] == "floor.revenue"), None)
    for entry in scenarios if floor_entry is not None else ():
        if entry is not floor_entry and float(floor_entry["high"]) > float(entry["low"]):
            flag("W-REVORDER", f"{REVENUE_ORDER_PREFIX}{entry['path']}",
                 f"低谷情境的營收上緣 {_amount(floor_entry['high'])} 高過 {entry['path']} 的下緣 {_amount(entry['low'])}——"
                 "低谷不該比做滿還多，最常見的是其中一格的 scale 錯一級，先回頭看兩格的倍率。")

    for key in declared:
        if key not in issues:
            findings.append(Finding("E-EXPLAIN", f"explain 的 {key!r} 沒有對應的差異——explain 只收真的對不上的那幾項"
                                                 f"（{'、'.join(sorted(issues)) or '這一份沒有'}），不收預先寫好的豁免"))
    order = list(RECON_ITEMS)
    return sorted(rows, key=lambda row: order.index(row["item"])), findings


def check_spec(spec: Any, *, root: Path | None = None, conn: sqlite3.Connection | None = None, registry: Any = None,
               watch_loader: WatchLoader | None = None, config: Mapping[str, Any] | None = None,
               today: date | None = None) -> SpecReport:
    """一份假設檔的全部檢查：契約（純）＋第一道（引文）＋等待有沒有登記＋第二道（對帳）。唯讀、零網路、不寫任何東西。

    ⚠ 這裡**不算三條線、不讀現價**——蒐證與填假設的時候跑它不會看到價格。
    """
    config = dict(config) if config is not None else load_config()
    min_years = int(config.get("margin_history_min_years", 5))
    tolerance = float(config.get("cross_check_tolerance", 0.10))
    body: Mapping[str, Any] = spec if isinstance(spec, Mapping) else {}
    ticker = str(body.get("ticker") or "").strip()
    if registry is None:
        from identity.registry import get_registry

        registry = get_registry()
    company_id = registry.company_id_for_ticker(ticker) if ticker else None
    report = SpecReport(ticker=ticker, company_id=company_id, tolerance=tolerance,
                        findings=list(core.validate_spec(spec, min_margin_years=min_years)),
                        explain=_written_explain(body))
    if ticker and company_id is None:
        report.findings.append(Finding("E-IDENTITY", f"{ticker} 不在名冊（config/company_identity.json）——先補名冊，不從公司名猜（INV-1）"))
    elif company_id is not None and registry.research_ticker(company_id) != ticker:
        report.findings.append(Finding("E-IDENTITY", f"ticker 要寫名冊上的 research_ticker {registry.research_ticker(company_id)!r}"
                                                     f"（收到 {ticker!r}）——Engine C 的列是照它存的"))
    inputs = core.spec_inputs(spec, min_margin_years=min_years)
    quote_findings, report.quotes_checked = _check_quotes(inputs, root or _ROOT)
    report.findings += quote_findings
    report.findings += _check_watches(inputs, watch_loader)
    if company_id is not None and all(name in body for name in core.SPEC_BLOCKS):  # 缺區塊時模型不成形，沒得對
        own = conn is None
        conn = open_readonly() if own else conn
        try:
            unit = listed_unit(ticker, company_id, conn, registry, today or date.today())
            report.reconciliation, recon_findings = _reconcile(body, inputs, ticker, conn, tolerance, unit,
                                                               revenue_bounds(config))
            if unit.get("absence_kind") is not None:
                recon_findings.append(Finding("W-UNIT", f"股數換不成掛牌單位：{unit['reason']}——三條線會宣告算不出來，先補名冊"))
            company = registry.company(company_id)
            settlement = str(getattr(company, "market_currency", "") or "").upper()
            if settlement and isinstance(body.get("currency"), str) and settlement != body["currency"]:
                recon_findings.append(Finding(
                    "W-CURRENCY", f"現價的結算幣別是 {settlement}，假設檔的財報幣別是 {body['currency']}——"
                                  "三條線會宣告「幣別對不上、算不出來」（不換算、不猜）"))
        finally:
            if own:
                conn.close()
        report.findings += recon_findings
    return report


# ---------------------------------------------------------------------------
# 做深卡的帳（append-only）與寫入
# ---------------------------------------------------------------------------

_CARD_REQUIRED = ("card_id", "company_id", "ticker", "created_at")


def card_id(company_id: str, revision: int, spec: Mapping[str, Any]) -> str:
    canonical = json.dumps({"company_id": company_id, "revision": revision, "spec": spec}, sort_keys=True, ensure_ascii=False)
    return "tl_" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def read_cards(*, path: Path | None = None) -> tuple[list[dict[str, Any]], list[str]]:
    """帳上全部的列（檔案順序）；讀不懂的行回在第二個 list——不靜默丟（INV-3）。"""
    target = path or CARDS_PATH
    if not target.is_file():
        return [], []
    records: list[dict[str, Any]] = []
    errors: list[str] = []
    for number, line in enumerate(target.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            raw = json.loads(line)
            if not isinstance(raw, dict):
                raise ValueError("這一行不是 object")
            for key in _CARD_REQUIRED:
                if not isinstance(raw.get(key), str) or not raw[key].strip():
                    raise ValueError(f"缺 {key}")
            if not isinstance(raw.get("spec"), dict):
                raise ValueError("缺 spec")
            if not isinstance(raw.get("revision"), int) or isinstance(raw["revision"], bool) or raw["revision"] < 1:
                raise ValueError("revision 要是從 1 起算的整數")
            records.append(raw)
        except ValueError as exc:
            errors.append(f"{target.name}:{number}: {str(exc)[:120]}")
    return records, errors


def current_cards(*, path: Path | None = None) -> tuple[dict[str, dict[str, Any]], list[str]]:
    """每家公司的現行卡（帳上最後一列）與讀不懂的行。"""
    records, errors = read_cards(path=path)
    return {record["company_id"]: record for record in records}, errors


def card_history(company_id: str, *, path: Path | None = None) -> list[dict[str, Any]]:
    """一家公司的版本史（舊到新）。"""
    records, _errors = read_cards(path=path)
    return [record for record in records if record["company_id"] == company_id]


def _append(record: Mapping[str, Any], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    from engine_b.writer_lock import append_ledger
    with append_ledger(path) as handle:
        handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")


def add_card(spec: Any, *, reason: str | None = None, path: Path | None = None, root: Path | None = None,
             conn: sqlite3.Connection | None = None, registry: Any = None, watch_loader: WatchLoader | None = None,
             config: Mapping[str, Any] | None = None, now: datetime | None = None,
             author: str = "session") -> tuple[dict[str, Any], SpecReport]:
    """唯一的寫入入口：先 `check_spec`；有 ERROR、或對帳對不上又沒寫說明，就整筆拒收（什麼都不寫）。

    帳上存的是假設檔本身＋當時的核對摘要——**沒有價格、沒有算好的三條線**。改版＝新的一列，必附一句理由。
    """
    from engine_b.writer_lock import BORROW_ENV, INTERACTIVE_OWNER
    from shared.redaction import sensitive_payload_path

    owner = os.environ.get(OWNER_ENV, "").strip()
    scheduled = bool(os.environ.get(BORROW_ENV) or (owner and owner != INTERACTIVE_OWNER))
    if scheduled:
        from engine_b import writer_lock
        try:
            writer_lock.env_owner((writer_lock.DRAIN_OWNER,))
            writer_lock.require_writer()
        except RuntimeError as exc:
            raise ContractViolation(f"寫入身分是 {owner!r}：無人值守的排程（daily、排程研究）不得寫三條線卡，除非本輪已登記做深") from exc
    report = check_spec(spec, root=root, conn=conn, registry=registry, watch_loader=watch_loader, config=config,
                        today=(now or datetime.now(timezone.utc)).date())
    if report.errors:
        raise ContractViolation("假設檔拒收（沒寫）：\n  - " + "\n  - ".join(f.line() for f in report.errors))
    if report.unexplained:
        raise ContractViolation("對帳對不上或倍率有疑問、又沒寫說明（沒寫）：\n  - " + "\n  - ".join(f.line() for f in report.unexplained))
    body = json.loads(json.dumps(spec, ensure_ascii=False))
    ledger = path or CARDS_PATH
    current, errors = current_cards(path=ledger)
    if errors:
        raise ContractViolation(f"三條線卡的帳有 {len(errors)} 行讀不懂（{errors[0]}）——先查是怎麼回事，不在壞帳上追加")
    head = current.get(str(report.company_id))
    if head is not None and head["spec"] == body:
        raise ContractViolation(f"跟現行那一版（{head['card_id']}，第 {head['revision']} 版）一樣——不必再寫")
    note = (reason or "").strip()
    if head is not None and len(note) < REVISION_REASON_MIN:
        raise ContractViolation(f"改版要附一句理由（{REVISION_REASON_MIN} 字以上）：改了哪個假設、為什麼——用 --reason")
    revision = int(head["revision"]) + 1 if head is not None else 1
    stamp = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat()
    record: dict[str, Any] = {
        "card_id": card_id(str(report.company_id), revision, body), "company_id": report.company_id,
        "ticker": report.ticker, "brief_id": body.get("brief_id"), "created_at": stamp, "author": author,
        "writer_owner": owner or None, "revision": revision, "revision_reason": note or None,
        "supersedes_id": head["card_id"] if head is not None else None, "spec": body,
        "check_summary": {**report.summary(), "checked_at": stamp},
    }
    if sensitive_payload_path(record, "three_line_cards") is not None:
        raise ContractViolation("內容像密鑰，拒收")
    if scheduled:
        from engine_b.auto_deep import require_assignment
        try:
            require_assignment(report.ticker, report.company_id, body.get("brief_id"))
        except (RuntimeError, ValueError) as exc:
            raise ContractViolation(f"排程寫卡拒收：{exc}") from exc
    _append(record, ledger)
    return record, report


# ---------------------------------------------------------------------------
# 做深卡的 view（Phase 9C 的介面：`three_lines_card/1`）
# ---------------------------------------------------------------------------

def stale_state(ticker: str, spec: Mapping[str, Any], conn: sqlite3.Connection, today: date) -> dict[str, Any]:
    """這張卡的資產負債表是不是舊了。兩條規則：Engine C 已經有更新一期的財報數字；或資產負債表日離今天太久。

    只印、不擋、不改任何狀態——過期的卡照樣印三條線，卡頭多一行提醒。
    """
    from alpha.three_questions import PERIOD_KINDS

    period_end, kind = str(spec.get("balance_sheet_period_end") or ""), str(spec.get("period_kind") or "")
    try:
        newest = conn.execute("SELECT MAX(period_end) FROM fundamental_history WHERE ticker=? "
                              "AND metric<>'shares_outstanding_cover'", (ticker,)).fetchone()[0]
    except sqlite3.OperationalError:
        newest = None
    out: dict[str, Any] = {"balance_sheet_period_end": period_end, "newest_period_end": newest}
    if newest and str(newest)[:10] > period_end:
        return {**out, "state": "newer_filing",
                "detail": f"Engine C 已經有 {str(newest)[:10]} 這一期的財報數字，這張卡用的是 {period_end}——現金三項與股數該重查"}
    try:
        age = (today - date.fromisoformat(period_end)).days
        limit = int(PERIOD_KINDS[kind]["max_age"])
    except (ValueError, KeyError):
        return {**out, "state": "fresh", "detail": None}
    if age > limit:
        return {**out, "state": "period_age", "age_days": age,
                "detail": f"資產負債表日 {period_end} 距今 {age} 天，超過這種期間（{kind}）該有新一期的 {limit} 天"}
    return {**out, "state": "fresh", "age_days": age, "detail": None}


def _no_card(ticker: str, company_id: str | None, status: str, absence_kind: str, reason: str,
             errors: Sequence[str]) -> dict[str, Any]:
    return {"schema_version": core.CARD_SCHEMA, "status": status, "ticker": ticker, "company_id": company_id,
            "absence_kind": absence_kind, "reason": reason, "this_is_not": list(core.CARD_THIS_IS_NOT),
            "ledger_errors": list(errors)}


def card_view(ticker: str, *, today: date | None = None, path: Path | None = None,
              conn: sqlite3.Connection | None = None, registry: Any = None,
              config: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """一檔現行的三條線卡（`three_lines_card/1`）：帳上的假設檔＋**當下**的現價與共識，現算。唯讀、零網路、不寫任何東西。

    `status`：`ok`｜`no_card`（還沒有卡，`absence_kind: not_yet_recorded`）｜`unreadable`（帳上那一版已不符合契約，
    `absence_kind: invalidated`）。⚠ `ok` 的內容由現價導出——做深蒐證中不要看。

    `stale`＝`stale_state` 的回答（財報舊了沒）＋`price`（現價是哪一天的、幾天前、超過設定檔 `stale_after_days` 沒有）。
    兩個都只印提醒、不擋；現價缺席時 `price.stale` 是 False——缺席那一格自己會說話。
    """
    config = dict(config) if config is not None else load_config()
    today = today or date.today()
    if registry is None:
        from identity.registry import get_registry

        registry = get_registry()
    company_id = registry.company_id_for_ticker(ticker)
    current, errors = current_cards(path=path)
    record = current.get(str(company_id)) if company_id else None
    if record is None:
        why = "這一檔還沒有三條線卡" if company_id else "名冊解析不到這個代號（不猜公司身分）"
        return _no_card(ticker, company_id, "no_card", "not_yet_recorded" if company_id else "upstream_unavailable", why, errors)
    own = conn is None
    conn = open_readonly() if own else conn
    min_years = int(config.get("margin_history_min_years", 5))
    try:
        market = market_inputs(record["ticker"], conn, registry, today=today)
        # 推定的比率（1）每次看都要重新站得住：寫卡之後快照的股數會變，名冊也可能還沒補（R2 F3）
        basic = next((entry.get("value") for entry in core.spec_inputs(record["spec"], min_margin_years=min_years)
                      if entry["path"] == "ownership.basic_shares" and entry.get("form") == "fact"), None)
        hunch = _unit_doubt(market["listed_unit"], basic, _latest_snapshot(conn, record["ticker"]),
                            float(config.get("cross_check_tolerance", 0.10)))
        if hunch is not None:
            market["listed_unit"] = _missing("inputs_incompatible", f"掛牌單位比率是推定的 1、站不住：{hunch[1]}——"
                                                                    "先在名冊登記 `ordinary_per_listed_unit`（附出處），不猜")
        try:
            card = core.compute_card(record["spec"], market, min_margin_years=min_years)
        except core.ThreeLinesInputError as exc:
            return {**_no_card(record["ticker"], company_id, "unreadable", "invalidated", str(exc), errors),
                    "card_id": record["card_id"], "revision": record["revision"], "created_at": record["created_at"]}
        stale = stale_state(record["ticker"], record["spec"], conn, today)
    finally:
        if own:
            conn.close()
    # 現價有多舊（整張卡的比例都跟著它）：超過設定的天數就在卡頭說——抓價的排程停了，卡不會自己知道
    limit, as_of = int(config.get("stale_after_days", 14)), card["price"].get("as_of")
    try:
        age = (today - date.fromisoformat(str(as_of)[:10])).days
    except ValueError:
        age = None
    stale["price"] = {"as_of": as_of, "age_days": age, "stale_after_days": limit,
                      "stale": card["price"].get("absence_kind") is None and (age is None or age > limit)}
    return {"schema_version": core.CARD_SCHEMA, "status": "ok", "company_id": company_id, "generated_on": today.isoformat(),
            "card_id": record["card_id"], "revision": record["revision"], "revision_reason": record.get("revision_reason"),
            "supersedes_id": record.get("supersedes_id"), "created_at": record["created_at"], "author": record.get("author"),
            "this_is_not": list(core.CARD_THIS_IS_NOT), "stale": stale, "check_summary": record.get("check_summary"),
            "ledger_errors": list(errors), **card}


def priced_in_states(tickers: Sequence[str], *, today: date | None = None, path: Path | None = None,
                     conn: sqlite3.Connection | None = None, registry: Any = None,
                     config: Mapping[str, Any] | None = None) -> dict[str, dict[str, Any]]:
    """一批代號的「已定價嗎」（Phase 9C 修訂 A9：唯一來源是三條線卡的 ②，`alpha.three_lines_page.priced_in_line`）。
    只有帳上有卡的才現算一次卡（`card_view`）；沒卡的不連 Engine C。一檔算不出來只讓那一檔說「讀不到」（不擋整批）。
    帳本身讀不到 → 拋出，由呼叫端記成整批缺席（「沒有卡」與「讀不到」不同形，L12）。"""
    from alpha.three_lines_page import priced_in_line

    today = today or date.today()
    if registry is None:
        from identity.registry import get_registry

        registry = get_registry()
    current, _errors = current_cards(path=path)
    out: dict[str, dict[str, Any]] = {}
    with_card = []
    for ticker in tickers:
        company_id = registry.company_id_for_ticker(str(ticker))
        if company_id and str(company_id) in current:
            with_card.append(str(ticker))
        else:
            out[str(ticker)] = priced_in_line({"status": "no_card"})
    if not with_card:
        return out
    config = dict(config) if config is not None else load_config()
    own = conn is None
    conn = open_readonly() if own else conn
    try:
        for ticker in with_card:
            try:
                view = card_view(ticker, today=today, path=path, conn=conn, registry=registry, config=config)
            except Exception as exc:  # noqa: BLE001 — 一檔算不出來只讓那一檔讀不到
                view = {"status": "unreadable", "reason": f"這一輪算不出來（{type(exc).__name__}: {str(exc)[:120]}）"}
            out[ticker] = priced_in_line(view)
    finally:
        if own:
            conn.close()
    return out


def list_cards(*, today: date | None = None, path: Path | None = None,
               conn: sqlite3.Connection | None = None) -> dict[str, Any]:
    """每家公司的現行卡：第幾版、哪一天寫的、資產負債表日、軌別、過期了沒。**沒有價格、沒有三條線**——蒐證中可以看。"""
    today = today or date.today()
    current, errors = current_cards(path=path)
    own = conn is None
    conn = (open_readonly() if own else conn) if current else conn
    try:
        rows = [{"ticker": record["ticker"], "company_id": record["company_id"], "card_id": record["card_id"],
                 "revision": record["revision"], "created_at": record["created_at"], "brief_id": record.get("brief_id"),
                 "balance_sheet_period_end": record["spec"].get("balance_sheet_period_end"),
                 "track": (record["spec"].get("track") or {}).get("value"),
                 "stale": stale_state(record["ticker"], record["spec"], conn, today)}
                for record in sorted(current.values(), key=lambda record: record["ticker"])]
    finally:
        if own and conn is not None:
            conn.close()
    return {"cards": rows, "ledger_errors": list(errors), "generated_on": today.isoformat()}


__all__ = ["BOARD_GROUPS", "CARDS_PATH", "CARD_VIEW_STATUS", "CONFIG_PATH", "CONFIG_SCHEMA", "EVIDENCE_DIR", "EXPLAINABLE",
           "OWNER_ENV", "QUOTE_MIN_CHARS", "RECON_ITEMS", "RECON_STATUS", "REVENUE_MULTIPLE_PREFIX", "REVENUE_ORDER_PREFIX",
           "EXPLAIN_PREFIXES", "REVISION_REASON_MIN",
           "SCALE_EVIDENCE", "revenue_bounds",
           "STALE_STATES", "SpecReport",
           "ThreeLinesSourceError", "add_card", "board_tickers", "card_history", "card_id", "card_view", "check_spec",
           "current_cards", "list_cards", "listed_unit", "load_config", "market_inputs", "open_readonly", "priced_in_states",
           "read_cards",
           "screen_inputs", "screen_table", "stale_state"]

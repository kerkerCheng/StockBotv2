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
"""
from __future__ import annotations

import json
import sqlite3
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Mapping, Sequence

from alpha import three_lines as core

_ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = _ROOT / "config" / "three_lines.json"
CONFIG_SCHEMA = "three_lines_config/1"

#: 候選板上進快篩的兩組（plan §1 Step 9B.1：可開＋已持有）。
BOARD_GROUPS: tuple[str, ...] = ("open", "held")
#: 「52 週」的窗，與日線至少要涵蓋多長才算量得到（不滿就宣告資料不足，不拿半年的高點冒充一年的）。
WINDOW_DAYS = 365
MIN_HISTORY_DAYS = 335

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
    return config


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
        "SELECT snapshot_date, fiscal_period_end, fiscal_label, estimate_avg, analyst_count, currency, source "
        "FROM consensus_estimates WHERE ticker=? AND metric=? AND relative_label='+1y' "
        "ORDER BY snapshot_date DESC, fetched_at DESC LIMIT 1", (ticker, metric)).fetchone()
    if row is None:
        return _missing("provider_missing", f"consensus_estimates 沒有 +1y 的 {metric} 列")
    if row["estimate_avg"] is None:
        return _missing("provider_missing", f"+1y 的 {metric} 共識沒有估計值")
    if row["analyst_count"] is not None and int(row["analyst_count"]) == 0 and not row["estimate_avg"]:
        return _missing("provider_missing", f"+1y 的 {metric} 共識是空殼列（家數 0、估計值 0）")
    return {"value": float(row["estimate_avg"]), "currency": row["currency"], "as_of": row["snapshot_date"],
            "fiscal_label": row["fiscal_label"], "fiscal_period_end": row["fiscal_period_end"],
            "analyst_count": row["analyst_count"], "source": f"engine_c.consensus_estimates（{row['source']}）"}


def _bars(conn: sqlite3.Connection, ticker: str) -> dict[str, Any]:
    """近 365 天的調整後收盤：最後一根與最高點。日線不滿約一年 → 資料不足（不拿半年的高點冒充）。"""
    span = conn.execute("SELECT MIN(bar_date) AS first, MAX(bar_date) AS last FROM price_history "
                        "WHERE ticker=? AND close_adjusted IS NOT NULL", (ticker,)).fetchone()
    if span is None or span["last"] is None:
        return _missing("not_yet_recorded", "price_history 沒有這一檔的日線")
    last_day = date.fromisoformat(str(span["last"])[:10])
    covered = (last_day - date.fromisoformat(str(span["first"])[:10])).days
    if covered < MIN_HISTORY_DAYS:
        return _missing("insufficient_evidence", f"日線只涵蓋 {covered} 天（{span['first']}～{span['last']}），不滿一年")
    rows = conn.execute(
        "SELECT bar_date, close_adjusted FROM price_history WHERE ticker=? AND close_adjusted IS NOT NULL "
        "AND bar_date > ? ORDER BY bar_date", (ticker, (last_day - timedelta(days=WINDOW_DAYS)).isoformat())).fetchall()
    top = max(rows, key=lambda row: row["close_adjusted"])
    return {"last": float(rows[-1]["close_adjusted"]), "high": float(top["close_adjusted"]),
            "last_date": rows[-1]["bar_date"], "high_date": top["bar_date"], "first_date": rows[0]["bar_date"],
            "bars": len(rows), "source": _BARS_SOURCE}


def screen_inputs(ticker: str, conn: sqlite3.Connection, registry: Any) -> dict[str, Any]:
    """一檔的觀測（`alpha.three_lines.screen_row` 的輸入）。"""
    snapshot = conn.execute(
        "SELECT snapshot_date, bar_date, price_kind, price, shares_outstanding, cash_and_equivalents, total_debt, "
        "lease_liabilities, financial_currency FROM financial_snapshots WHERE ticker=? "
        "ORDER BY COALESCE(bar_date, snapshot_date) DESC, snapshot_date DESC LIMIT 1", (ticker,)).fetchone()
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


__all__ = ["BOARD_GROUPS", "CONFIG_PATH", "CONFIG_SCHEMA", "ThreeLinesSourceError", "board_tickers", "load_config",
           "open_readonly", "screen_inputs", "screen_table"]

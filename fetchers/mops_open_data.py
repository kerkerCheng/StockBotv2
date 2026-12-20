"""
mops_open_data.py — 公開資訊觀測站（MOPS）的**結構化開放資料**：每月營收與重大訊息。

與 `fetchers/mops.py` 的分工（兩者都叫 MOPS，但拿的東西不同）：

- `mops.py` 抓**電子書 PDF**（年報／財報／議事錄），輸出 `library/raw/*.txt` 接 extract
  pipeline，最後走 RA 入圖。
- **本檔**抓的是**已經結構化的數字與公告**，不經 LLM 抽取：月營收是帶時戳的財務觀測，
  依 A1「圖不含時變數字」直接進 Engine C；重訊是 Engine B 的 lead 原料。

六個來源（1–4 於 2026-09-17、5 於 2026-10-05、6 於 2026-11-10 實測過，不是照文件抄的）：

1. 當期月營收（上市）`https://openapi.twse.com.tw/v1/opendata/t187ap05_L`
2. 當期月營收（上櫃）`https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap05_O`
3. 歷史月營收        `https://mopsov.twse.com.tw/nas/t21/{sii|otc}/t21sc03_{roc_year}_{month}_0.html`
4. 當日重大訊息      `.../t187ap04_L`（上市）與 `.../mopsfin_t187ap04_O`（上櫃）
5. 資產負債表彙總    `https://mopsov.twse.com.tw/mops/web/ajax_t163sb05`（POST；一季一份、全市場；UTF-8）——
   台股**歷史股數**唯一的機械來源（換算與交叉核對在 `engine_c.tw_share_capital`）
6. 歷史重大訊息      `https://mopsov.twse.com.tw/mops/web/ajax_t05st01`（POST；一家公司一個年月一頁；UTF-8）——
   重訊**唯一**補得回來的來源（failure log #148）。列表只有主旨，「說明」要拿列上「詳細資料」按鈕的參數再打一次
   `step=2`；查無資料、公司不存在都回 200（見 `parse_announcement_history`）

**五個坑，每一個都實測撞過：**

1. **兩個交易所的 JSON 欄位名不一樣。** 上市用中文鍵（`公司代號`、`主旨 `——注意
   `主旨 ` 尾端那個空格是官方欄名的一部分，不是筆誤），上櫃用英文鍵
   （`SecuritiesCompanyCode`、`CompanyName`、`Date`）。只照一份鍵名寫死，另一邊會
   **靜默回空集合**——而空集合與「今天真的沒有重訊」同形（L13-2）。
2. **兩個 opendata endpoint 都只有「當期」**：月營收是最新一個月、重訊是最近一兩天。
   要**序列**只能走來源 3（一個年月一個 HTML 檔）；重訊要回補走來源 6（一家公司一個年月一頁）。
3. **歷史頁是 big5（cp950），且上市版比上櫃版多一個前置欄位。** 欄位不能按位置數，
   要先找到「4 位數字代號」那一格再往後對齊。
4. **單位是新台幣千元，不是元。** 差 1000 倍。本檔一律原樣回傳千元，並由呼叫端把
   `unit_scale=1000` 寫進 authority——不在這裡先乘開，避免精度與語意各丟一次。
5. **`出表日期` 是 MOPS 產表的日期，不是公司的公告日。** 依 `AGENTS.md`（不得用
   ingest／retrieval 日期冒充 `published_at`）本檔把它命名為 `report_date`，
   **絕不寫進 `published_at`**。真正的公告日這三個來源都沒有，留 null；
   可機械推導的只有法定公告期限（次月 10 日，見 `disclosure_deadline`）。

用法::

    python -m fetchers.mops_open_data --revenue --market tpex
    python -m fetchers.mops_open_data --revenue --market tpex --year 2026 --month 7
    python -m fetchers.mops_open_data --announcements
    python -m fetchers.mops_open_data --history 8358.TWO --year 2026 --month 10 --with-detail
"""
from __future__ import annotations

import argparse
import html
import json
import re
import sys
import unicodedata
from datetime import date
from pathlib import Path
from typing import Any, Iterable, Mapping

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

try:
    import requests
except ImportError:  # pragma: no cover - 環境問題，非邏輯
    print("需要 requests 套件: pip install requests", file=sys.stderr)
    sys.exit(1)

from fetchers.utils import build_headers, rate_sleep

#: 兩個市場的封閉字彙。`.TW` → 上市（sii）、`.TWO` → 上櫃（otc）。
#: 這不是 taxonomy——台灣只有這兩個板，新增第三個要先有一個真的板。
MARKETS: tuple[str, ...] = ("twse", "tpex")

_SUFFIX_MARKET: dict[str, str] = {".TW": "twse", ".TWO": "tpex"}
_MARKET_SUFFIX: dict[str, str] = {"twse": ".TW", "tpex": ".TWO"}
_MARKET_SEGMENT: dict[str, str] = {"twse": "sii", "tpex": "otc"}

REVENUE_CURRENT_URL: dict[str, str] = {
    "twse": "https://openapi.twse.com.tw/v1/opendata/t187ap05_L",
    "tpex": "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap05_O",
}
ANNOUNCEMENT_URL: dict[str, str] = {
    "twse": "https://openapi.twse.com.tw/v1/opendata/t187ap04_L",
    "tpex": "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap04_O",
}
REVENUE_HISTORY_URL = "https://mopsov.twse.com.tw/nas/t21/{segment}/t21sc03_{year}_{month}_{kind}.html"

BALANCE_SHEET_URL = "https://mopsov.twse.com.tw/mops/web/ajax_t163sb05"

ANNOUNCEMENT_HISTORY_URL = "https://mopsov.twse.com.tw/mops/web/ajax_t05st01"
#: 歷史重訊（來源 6）每打一次之後停幾秒。這台主機同時服務月營收、季報股數與年報下載，而無人值守每天要逐檔打一輪
#: （harvest 的每輪上限住 `crons.harvest_leads.MOPS_HISTORY_LIMITS`）——太密被擋的話，被擋的不只重訊。
#: 2026-11-10 以 3 秒節流連打 28 檔各 4 個月的列表沒被擋（8 分半、連線逾時 1 次）。
HISTORY_PACE_SECONDS = 3.0
#: 歷史查詢回 200 的兩種非列表頁（2026-11-10 實測）：「這個月沒有重訊」與「代號不存在」。其餘認不得的頁一律 raise——
#: **不回空集合**（L13-2：「沒有重訊」與「抓不到」不得同形）。
_HISTORY_NO_DATA = "查無需求資料"
_HISTORY_NO_COMPANY = "之公司不存在"
#: 列上「詳細資料」按鈕寫進表單的五個參數（`document.t05st01_fm.<欄>.value='…'`）——step=2 照原樣送回去。
_HISTORY_KEY_FIELDS: tuple[str, ...] = ("seq_no", "spoke_time", "spoke_date", "co_id", "TYPEK")
_HISTORY_ONCLICK = re.compile(r"\.(seq_no|spoke_time|spoke_date|co_id|TYPEK)\.value='([^']*)'")
#: 說明頁是「標籤格、值格」交錯排列；只認這幾個標籤。
_DETAIL_LABELS = frozenset({"序號", "發言日期", "發言時間", "發言人", "發言人職稱", "發言人電話", "主旨", "符合條款",
                            "事實發生日", "說明"})

#: 資產負債表彙總（t163sb05）一季一份回應、每個產業版型一張表。**只收已登記的兩種版型**——表頭逐字相同才算
#: （2026-10-05 實測：上市／上櫃 112Q1 與 115Q2 的表頭一字不差，MOPS 用現行版型重出舊季）。
#: 銀行、金控、保險、證券期貨的半年報法定期限與一般業不同，套一般業期限會**提早**看到（INV-6），所以拒收、
#: 回報裡列出，不猜。表頭變了的新版型同樣拒收（L16：字彙有行為後果就要強制）。
BALANCE_SHEET_TEMPLATES: dict[str, tuple[str, ...]] = {
    "general": (
        "公司代號", "公司名稱", "流動資產", "非流動資產", "資產總計", "流動負債", "非流動負債", "負債總計", "股本",
        "權益─具證券性質之虛擬通貨", "資本公積", "保留盈餘", "其他權益", "庫藏股票", "歸屬於母公司業主之權益合計",
        "共同控制下前手權益", "合併前非屬共同控制股權", "非控制權益", "權益總計", "待註銷股本股數（單位：股）",
        "預收股款（權益項下）之約當發行股數（單位：股）", "母公司暨子公司所持有之母公司庫藏股股數（單位：股）", "每股參考淨值"),
    "conglomerate": (
        "公司代號", "公司名稱", "流動資產", "非流動資產", "資產總計", "流動負債", "非流動負債", "負債總計", "股本",
        "權益－具證券性質之虛擬通貨", "資本公積", "保留盈餘", "其他權益", "庫藏股票", "歸屬於母公司業主之權益合計",
        "共同控制下前手權益", "非控制權益", "權益總額", "待註銷股本股數（單位：股）",
        "預收股款（權益項下）之約當發行股數（單位：股）", "母公司暨子公司所持有之母公司庫藏股股數（單位：股）", "每股參考淨值"),
}
#: 欄位 → 已登記版型裡的欄名（兩種版型只差「權益總計／權益總額」）。單位：股本與權益是千元、庫藏股是股、每股淨值是元。
_BALANCE_SHEET_COLUMNS: dict[str, tuple[str, ...]] = {
    "share_capital": ("股本",),
    "equity_parent": ("歸屬於母公司業主之權益合計",),
    "equity_total": ("權益總計", "權益總額"),
    "non_controlling": ("非控制權益",),
    "treasury_shares": ("母公司暨子公司所持有之母公司庫藏股股數（單位：股）",),
    "bvps": ("每股參考淨值",),
}

#: 歷史頁末尾那個數字是**註冊地**，不是流水號：`0` 本國企業、`1` 外國企業（KY 股）。
#: 事發（2026-09-17）：只抓 `_0` 時 4971.TWO（IET-KY）在 24 個月回補裡一筆都沒有，
#: 而當期 API 有它——**同一家公司在兩個來源一個有一個沒有**，正是 L17「機制只認得
#: 我當初那個案例」的形狀。兩份都抓，合併後由呼叫端過濾。
REVENUE_HISTORY_KINDS: tuple[str, ...] = ("0", "1")

_CODE = re.compile(r"^\d{4,6}$")
_CELL = re.compile(r"<t[dh][^>]*>(.*?)</t[dh]>", re.IGNORECASE | re.DOTALL)
_ROW = re.compile(r"<tr[^>]*>(.*?)</tr>", re.IGNORECASE | re.DOTALL)
_TABLE = re.compile(r"<table[^>]*>(.*?)</table>", re.IGNORECASE | re.DOTALL)
_TAG = re.compile(r"<[^>]+>")


class MopsOpenDataError(RuntimeError):
    """來源拿不到或回傳的形狀不是我們認得的。**不靜默回空集合。**"""


class MopsHistoryError(MopsOpenDataError):
    """歷史重訊（來源 6）回了 200 但不是能用的東西——帶 harvest_log 要記的 `result`／`failure_class`：
    版型認不得（parse_failed／parse_error）與代號不存在（parse_failed／not_found）是兩件事，也都不是「沒有重訊」。"""

    def __init__(self, message: str, *, result: str = "parse_failed", failure_class: str = "parse_error") -> None:
        super().__init__(message)
        self.result = result
        self.failure_class = failure_class


# ---------------------------------------------------------------------------
# identity / 單位 / 日期
# ---------------------------------------------------------------------------

def market_for_ticker(ticker: str) -> str | None:
    """`3081.TWO` → `tpex`。認不出來回 None，**不猜**（INV-1）。"""

    symbol = str(ticker or "").strip().upper()
    for suffix, market in _SUFFIX_MARKET.items():
        if symbol.endswith(suffix):
            return market
    return None


def company_code(ticker: str) -> str | None:
    """`3081.TWO` → `3081`。"""

    symbol = str(ticker or "").strip().upper()
    for suffix in _SUFFIX_MARKET:
        if symbol.endswith(suffix):
            code = symbol[: -len(suffix)].strip()
            return code if _CODE.fullmatch(code) else None
    return None


def ticker_for(market: str, code: str) -> str | None:
    """`tpex` + `3081` → `3081.TWO`。市場不認得就回 None。"""

    suffix = _MARKET_SUFFIX.get(str(market or "").strip().lower())
    cleaned = str(code or "").strip()
    if suffix is None or not _CODE.fullmatch(cleaned):
        return None
    return f"{cleaned}{suffix}"


def roc_date_to_iso(value: Any) -> str | None:
    """民國日期 `1150917` → `2026-09-17`。長度或內容不對一律 None。"""

    text = str(value or "").strip()
    if not text.isdigit() or len(text) not in (6, 7):
        return None
    year = int(text[:-4]) + 1911
    month = int(text[-4:-2])
    day = int(text[-2:])
    try:
        return date(year, month, day).isoformat()
    except ValueError:
        return None


def roc_month_to_iso(value: Any) -> str | None:
    """民國年月 `11508` → `2026-08`。"""

    text = str(value or "").strip()
    if not text.isdigit() or len(text) not in (5, 6):
        return None
    year = int(text[:-2]) + 1911
    month = int(text[-2:])
    if not 1 <= month <= 12:
        return None
    return f"{year:04d}-{month:02d}"


def _text(value: Any) -> str:
    """去 tag、去 &nbsp;、NFC 正規化（`mops.py` 坑 5：相容表意文字害逐字比對失敗）。"""

    raw = _TAG.sub("", str(value or ""))
    raw = raw.replace("&nbsp;", " ").replace("\xa0", " ")
    return unicodedata.normalize("NFC", raw).strip()


def _html_text(fragment: Any) -> str:
    """HTML 格 → 文字：先去 tag、再還原 entity（`&nbsp;`、`&amp;`；順序反過來 `&lt;` 會被當成 tag 吃掉）、NFC。
    **保留換行**——長主旨在當日批次與歷史頁都斷在同一處（`\\r\\n`），而主旨是去重鍵的一部分
    （`crons.harvest_leads.announcements_to_leads`）。"""

    raw = html.unescape(_TAG.sub("", str(fragment or ""))).replace("\xa0", " ")
    return unicodedata.normalize("NFC", raw).strip()


def _roc_slash_date(value: Any) -> str | None:
    """`115/10/16` → `2026-10-16`（歷史頁的寫法）；不合法回 None。"""

    parts = str(value or "").strip().split("/")
    if len(parts) != 3 or not all(part.isdigit() for part in parts):
        return None
    return roc_date_to_iso(f"{parts[0]}{int(parts[1]):02d}{int(parts[2]):02d}")


def _clock(value: Any) -> str | None:
    """`144930`（當日批次）或 `14:49:30`（歷史頁）→ `14:49:30`；不合法回 None。兩個來源共用這一個寫法——
    發言時刻是去重鍵的一部分，各寫一份就會在某個邊角算出兩把鑰匙。"""

    raw = _text(value).replace(":", "")
    if not raw.isdigit() or len(raw) > 6:
        return None
    padded = raw.zfill(6)
    hour, minute, second = padded[:2], padded[2:4], padded[4:]
    if int(hour) < 24 and int(minute) < 60 and int(second) < 60:
        return f"{hour}:{minute}:{second}"
    return None


def _int(value: Any) -> int | None:
    """`"  520,469 "` → `520469`；`-`／空字串 → None（缺料不是 0）。"""

    text = _text(value).replace(",", "")
    if not text or text in {"-", "--"}:
        return None
    try:
        return int(float(text))
    except ValueError:
        return None


def _float(value: Any) -> float | None:
    text = _text(value).replace(",", "").replace("%", "")
    if not text or text in {"-", "--"}:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _first(row: Mapping[str, Any], *keys: str) -> Any:
    """兩個交易所的鍵名不同（坑 1），逐個試；`主旨 ` 的尾空格也在候選裡。"""

    for key in keys:
        if key in row:
            return row[key]
    return None


# ---------------------------------------------------------------------------
# 抓取
# ---------------------------------------------------------------------------

def _get(url: str, *, timeout: int = 40) -> requests.Response:
    try:
        response = requests.get(url, headers=build_headers(), timeout=timeout)
    except requests.RequestException as exc:  # pragma: no cover - 網路
        raise MopsOpenDataError(f"{url} 取得失敗：{type(exc).__name__}: {exc}") from exc
    if response.status_code != 200:
        raise MopsOpenDataError(f"{url} 回應 {response.status_code}")
    # backfill 會連打幾十個歷史頁；對公開站台維持與其他抓取器一致的節流。
    rate_sleep(0.5)
    return response


def _post(url: str, data: Mapping[str, str], *, timeout: int = 60, pace: float = 0.5) -> requests.Response:
    try:
        response = requests.post(url, data=dict(data), headers=build_headers(), timeout=timeout)
        # 歷史重訊列表與說明都是唯讀查詢。僅暫時性閘道故障重試一次，限流或拒絕不重送。
        if (url == ANNOUNCEMENT_HISTORY_URL and response.status_code in (502, 503, 504)
                and not response.headers.get("Retry-After")):
            print(f"[mops] 歷史重訊 {data.get('co_id')} 回應 {response.status_code}，稍後重試一次", file=sys.stderr)
            rate_sleep(2 * pace)
            response = requests.post(url, data=dict(data), headers=build_headers(), timeout=timeout)
    except requests.RequestException as exc:  # pragma: no cover - 網路
        raise MopsOpenDataError(f"{url} 取得失敗：{type(exc).__name__}: {exc}") from exc
    if response.status_code != 200:
        raise MopsOpenDataError(f"{url} 回應 {response.status_code}")
    rate_sleep(pace)
    return response


def _validate_market(market: str) -> str:
    cleaned = str(market or "").strip().lower()
    if cleaned not in MARKETS:
        raise MopsOpenDataError(f"未知市場：{market}（只有 {'／'.join(MARKETS)}）")
    return cleaned


def _revenue_row(
    row: Mapping[str, Any],
    *,
    market: str,
    source_url: str,
    fallback_month: str | None = None,
    report_date: str | None = None,
) -> dict[str, Any] | None:
    code = _text(_first(row, "公司代號", "SecuritiesCompanyCode", "Code"))
    if not _CODE.fullmatch(code):
        return None
    data_month = roc_month_to_iso(_first(row, "資料年月", "YearMonth")) or fallback_month
    if not data_month:
        return None
    stamped = report_date or roc_date_to_iso(_first(row, "出表日期", "Date"))
    return {
        "market": market,
        "company_code": code,
        "ticker": ticker_for(market, code),
        "company_name": _text(_first(row, "公司名稱", "CompanyName")),
        "data_month": data_month,
        "revenue_current": _int(_first(row, "營業收入-當月營收", "RevenueOfCurrentMonth")),
        "revenue_prev_month": _int(_first(row, "營業收入-上月營收", "RevenueOfLastMonth")),
        "revenue_year_ago": _int(
            _first(row, "營業收入-去年當月營收", "RevenueOfLastYearMonth")),
        "change_mom_pct": _float(
            _first(row, "營業收入-上月比較增減(%)", "ComparedRateOfLastMonth")),
        "change_yoy_pct": _float(
            _first(row, "營業收入-去年同月增減(%)", "ComparedRateOfLastYearMonth")),
        "cumulative_current": _int(
            _first(row, "累計營業收入-當月累計營收", "AccumulatedRevenueOfCurrentMonth")),
        "cumulative_year_ago": _int(
            _first(row, "累計營業收入-去年累計營收", "AccumulatedRevenueOfLastYearMonth")),
        "change_cumulative_pct": _float(
            _first(row, "累計營業收入-前期比較增減(%)", "ComparedRateOfAccumulatedRevenue")),
        "note": _text(_first(row, "備註", "Remark")) or None,
        "report_date": stamped,
        "source_url": source_url,
    }


def fetch_monthly_revenue_current(market: str) -> list[dict[str, Any]]:
    """當期（最新一個月）全市場月營收。**只有一期**，序列要走 `fetch_monthly_revenue_month`。"""

    market = _validate_market(market)
    url = REVENUE_CURRENT_URL[market]
    payload = _get(url).json()
    if not isinstance(payload, list):
        raise MopsOpenDataError(f"{url} 回傳的不是陣列")
    rows = [_revenue_row(item, market=market, source_url=url)
            for item in payload if isinstance(item, Mapping)]
    return [row for row in rows if row is not None]


def fetch_monthly_revenue_month(market: str, year: int, month: int) -> list[dict[str, Any]]:
    """歷史月營收（一個年月一份 HTML）。這是**唯一**能建序列的來源（坑 2）。"""

    market = _validate_market(market)
    if not 1 <= int(month) <= 12:
        raise MopsOpenDataError(f"月份不合法：{month}")
    roc_year = int(year) - 1911
    if roc_year <= 0:
        raise MopsOpenDataError(f"年份不合法：{year}")
    data_month = f"{int(year):04d}-{int(month):02d}"
    out: list[dict[str, Any]] = []
    failures: list[str] = []
    for kind in REVENUE_HISTORY_KINDS:
        url = REVENUE_HISTORY_URL.format(
            segment=_MARKET_SEGMENT[market], year=roc_year, month=int(month), kind=kind)
        try:
            body = _get(url).content.decode("cp950", errors="replace")
        except MopsOpenDataError as exc:
            failures.append(str(exc))
            continue
        for raw_row in _ROW.findall(body):
            cells = [_text(cell) for cell in _CELL.findall(raw_row)]
            # 坑 3：上市版多一個前置欄位，所以先找代號那一格再往後對齊，不按位置數。
            index = next((i for i, cell in enumerate(cells) if _CODE.fullmatch(cell)), None)
            if index is None or len(cells) - index < 10:
                continue
            window = cells[index:index + 11]
            out.append({
                "market": market,
                "company_code": window[0],
                "ticker": ticker_for(market, window[0]),
                "company_name": window[1],
                "data_month": data_month,
                "revenue_current": _int(window[2]),
                "revenue_prev_month": _int(window[3]),
                "revenue_year_ago": _int(window[4]),
                "change_mom_pct": _float(window[5]),
                "change_yoy_pct": _float(window[6]),
                "cumulative_current": _int(window[7]),
                "cumulative_year_ago": _int(window[8]),
                "change_cumulative_pct": _float(window[9]),
                "note": (window[10] if len(window) > 10 and window[10] not in {"-", ""} else None),
                # 歷史頁沒有出表日期欄位——**留 null，不拿抓取日期頂替**（坑 5）。
                "report_date": None,
                "source_url": url,
            })
    if not out:
        detail = "；".join(failures) or "版型可能變了"
        raise MopsOpenDataError(
            f"{market} {data_month} 兩份歷史頁都解析不到任何公司列（{detail}）")
    return out


def parse_balance_sheet(body: str, *, market: str, year: int, quarter: int,
                        source_url: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """一份 t163sb05 回應 → `(已登記版型的列, 拒收的列)`。拒收的列只帶身分與版型（欄數），不帶數字。"""

    rows: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    for table in _TABLE.findall(body):
        trs = _ROW.findall(table)
        if not trs:
            continue
        head = tuple(_text(cell) for cell in _CELL.findall(trs[0]))
        template = next((name for name, sig in BALANCE_SHEET_TEMPLATES.items() if head == sig), None)
        index = {name: i for i, name in enumerate(head)}
        for tr in trs[1:]:
            cells = [_text(cell) for cell in _CELL.findall(tr)]
            if not cells or not _CODE.fullmatch(cells[0]):
                continue
            base = {"market": market, "company_code": cells[0], "ticker": ticker_for(market, cells[0]),
                    "company_name": cells[1] if len(cells) > 1 else None, "fiscal_year": int(year),
                    "quarter": int(quarter), "source_url": source_url}
            if template is None or len(cells) != len(head):
                rejected.append({**base, "template": (f"unregistered:{len(head)}欄" if template is None
                                                      else f"{template}:欄數 {len(cells)}≠{len(head)}")})
                continue

            def pick(field: str) -> str | None:
                name = next((n for n in _BALANCE_SHEET_COLUMNS[field] if n in index), None)
                return cells[index[name]] if name is not None else None

            rows.append({**base, "template": template,
                         "share_capital": _int(pick("share_capital")), "equity_parent": _int(pick("equity_parent")),
                         "equity_total": _int(pick("equity_total")), "non_controlling": _int(pick("non_controlling")),
                         "treasury_shares": _int(pick("treasury_shares")), "bvps": _float(pick("bvps"))})
    return rows, rejected


def fetch_balance_sheet_quarter(market: str, year: int, quarter: int
                                ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """資產負債表彙總（一季一張、全市場）→ `(已登記版型的列, 拒收的列)`。股數不在表上——換算住
    `engine_c.tw_share_capital`（面額、庫藏股、交叉核對），這裡只把數字搬過來（千元原樣，不先乘開）。"""

    market = _validate_market(market)
    if int(quarter) not in (1, 2, 3, 4):
        raise MopsOpenDataError(f"季別不合法：{quarter}")
    roc_year = int(year) - 1911
    if roc_year <= 0:
        raise MopsOpenDataError(f"年份不合法：{year}")
    segment = _MARKET_SEGMENT[market]
    data = {"encodeURIComponent": "1", "step": "1", "firstin": "1", "off": "1", "isQuery": "Y",
            "TYPEK": segment, "year": str(roc_year), "season": f"{int(quarter):02d}"}
    source = f"{BALANCE_SHEET_URL}（POST TYPEK={segment}&year={roc_year}&season={int(quarter):02d}）"
    body = _post(BALANCE_SHEET_URL, data).content.decode("utf-8", errors="replace")
    rows, rejected = parse_balance_sheet(body, market=market, year=year, quarter=quarter, source_url=source)
    if not rows:
        # 「這一季還沒出表」「版型變了」「一般業那張表不見了」都在這裡——不回空集合（L13-2）。
        raise MopsOpenDataError(f"{market} {year}Q{quarter} 解析不到已登記版型的公司列"
                                f"（拒收 {len(rejected)} 列；可能還沒出表或版型變了）")
    return rows, rejected


def _announcement_row(
    row: Mapping[str, Any], *, market: str, source_url: str,
) -> dict[str, Any] | None:
    code = _text(_first(row, "公司代號", "SecuritiesCompanyCode", "Code"))
    if not _CODE.fullmatch(code):
        return None
    spoke_date = roc_date_to_iso(_first(row, "發言日期", "SpokenDate"))
    spoke_time = _clock(_first(row, "發言時間", "SpokenTime"))
    return {
        "market": market,
        "company_code": code,
        "ticker": ticker_for(market, code),
        "company_name": _text(_first(row, "公司名稱", "CompanyName")),
        # 坑 1：上市的欄名是 `主旨 `（尾端有一個空格），上櫃是 `主旨`。
        "subject": _text(_first(row, "主旨 ", "主旨", "Subject")),
        "clause": _text(_first(row, "符合條款", "Clause")) or None,
        "fact_date": roc_date_to_iso(_first(row, "事實發生日", "FactDate")),
        "spoke_date": spoke_date,
        "spoke_time": spoke_time,
        "detail": _text(_first(row, "說明", "Description")) or None,
        "report_date": roc_date_to_iso(_first(row, "出表日期", "Date")),
        "source_url": source_url,
    }


def fetch_material_announcements(market: str) -> list[dict[str, Any]]:
    """當日重大訊息。**只有當天那一批**——漏抓一天就真的漏了（坑 2）。"""

    market = _validate_market(market)
    url = ANNOUNCEMENT_URL[market]
    payload = _get(url).json()
    if not isinstance(payload, list):
        raise MopsOpenDataError(f"{url} 回傳的不是陣列")
    rows = []
    for item in payload:
        row = _announcement_row(item, market=market, source_url=url) if isinstance(item, Mapping) else None
        # 代號解析不出來的列不丟（INV-3；2026-11-03 盲點修法 §1 第 4 條）：留一列空代號，`select_tickers` 才數得到
        # 「代號解析不出」——丟在這裡，那一格恆為 0，版型變了也看不見（L14-4）
        code = _text(_first(item, "公司代號", "SecuritiesCompanyCode", "Code")) if isinstance(item, Mapping) else ""
        rows.append(row if row is not None else {"market": market, "company_code": code, "ticker": "",
                                                 "source_url": url})
    return rows


def parse_announcement_history(body: str, *, ticker: str) -> list[dict[str, Any]]:
    """一頁歷史重訊列表（來源 6）→ 重訊列：形狀與 `_announcement_row` 相同（`detail` 留 None，待 step=2 補），另帶
    `detail_key`（列上按鈕的五個參數；缺任何一個就是 None）。

    ⚠ `source_url` 刻意填**當日批次**的 endpoint：lead 的 URL 是去重鍵（`announcements_to_leads`），同一則重訊
    回補與每日抓到必須算出同一把——2026-11-10 拿池裡 20 則現有重訊重組，逐字相同 20／20（含主旨斷行、含 `&`）。
    實際從哪裡抓的記在 lead 的 refs（`mops_history_query`）。

    查無資料回 `[]`；代號不存在、認不得的頁 raise `MopsHistoryError`。"""

    market, code = market_for_ticker(ticker), company_code(ticker)
    if market is None or code is None:
        raise MopsHistoryError(f"{ticker} 認不出交易所或代號", failure_class="not_found")
    rows: list[dict[str, Any]] = []
    for raw_row in _ROW.findall(body):
        cells = [_html_text(cell) for cell in _CELL.findall(raw_row)[:5]]
        if len(cells) < 5 or cells[0] != code:
            continue
        spoke_date = _roc_slash_date(cells[2])
        if spoke_date is None:
            continue
        key = dict(_HISTORY_ONCLICK.findall(raw_row))
        rows.append({
            "market": market,
            "company_code": code,
            "ticker": ticker_for(market, code),
            "company_name": cells[1],
            "subject": cells[4],
            "clause": None,
            "fact_date": None,
            "spoke_date": spoke_date,
            "spoke_time": _clock(cells[3]),
            "detail": None,
            "report_date": None,
            "source_url": ANNOUNCEMENT_URL[market],
            "detail_key": key if all(key.get(field) for field in _HISTORY_KEY_FIELDS) else None,
        })
    if rows:
        return rows
    text = _html_text(body)
    if _HISTORY_NO_DATA in text:
        return []
    if _HISTORY_NO_COMPANY in text:
        raise MopsHistoryError(f"MOPS 說 {code} 這家公司不存在", failure_class="not_found")
    raise MopsHistoryError(f"{ticker} 的歷史重訊頁認不得（不是列表、不是查無資料）：{text[:80]}")


def fetch_announcement_history(ticker: str, year: int, month: int) -> list[dict[str, Any]]:
    """一家公司一個年月（西元）的歷史重訊列表（還沒有說明；說明走 `fetch_announcement_detail`）。"""

    code = company_code(ticker)
    if code is None or market_for_ticker(ticker) is None:
        raise MopsHistoryError(f"{ticker} 認不出交易所或代號", failure_class="not_found")
    if not 1 <= int(month) <= 12 or int(year) - 1911 <= 0:
        raise MopsOpenDataError(f"年月不合法：{year}-{month}")
    data = {"encodeURIComponent": "1", "step": "1", "firstin": "1", "off": "1", "queryName": "co_id",
            "inpuType": "co_id", "TYPEK": "all", "co_id": code, "year": str(int(year) - 1911),
            "month": f"{int(month):02d}"}
    body = _post(ANNOUNCEMENT_HISTORY_URL, data, pace=HISTORY_PACE_SECONDS).content.decode("utf-8", errors="replace")
    return parse_announcement_history(body, ticker=ticker)


def parse_announcement_detail(body: str) -> dict[str, Any]:
    """一則重訊的說明頁（step=2）→ `{spoke_date, spoke_time, subject, clause, fact_date, detail}`。
    找不到「說明」這個標籤＝版型認不得，raise——不回空說明（說明是空的那種公告，標籤照樣在、值是空字串）。"""

    cells = [_html_text(cell) for cell in _CELL.findall(body)]
    values: dict[str, str] = {}
    for index, cell in enumerate(cells[:-1]):
        if cell in _DETAIL_LABELS and cell not in values:
            values[cell] = cells[index + 1]
    if "說明" not in values:
        raise MopsHistoryError(f"說明頁認不得（找不到「說明」）：{_html_text(body)[:80]}")
    return {
        "spoke_date": _roc_slash_date(values.get("發言日期")),
        "spoke_time": _clock(values.get("發言時間")),
        "subject": values.get("主旨") or None,
        "clause": re.sub(r"\s+", " ", values.get("符合條款") or "").strip() or None,
        "fact_date": _roc_slash_date(values.get("事實發生日")),
        "detail": values.get("說明") or None,
    }


def fetch_announcement_detail(row: Mapping[str, Any]) -> dict[str, Any]:
    """替 `parse_announcement_history` 的一列補說明（step=2）→ 補好 `detail`／`clause`／`fact_date` 的新列，另帶
    `history_query`（重抓**這一則**的確切參數——回補 lead 的 URL 只是去重鍵，點進去不會有這則）。
    **說明頁的發言日期與時刻必須和列相同**——對不上就 raise，不把別則的說明掛到這則的 lead 上。主旨照列上的
    （它是去重鍵的一部分），不拿說明頁的蓋。"""

    key = row.get("detail_key")
    if not isinstance(key, Mapping) or not all(key.get(field) for field in _HISTORY_KEY_FIELDS):
        raise MopsHistoryError("列上沒有「詳細資料」按鈕的參數，抓不到說明")
    spoke = str(key["spoke_date"])
    if len(spoke) != 8 or not spoke.isdigit():
        raise MopsHistoryError(f"按鈕的發言日期認不得：{spoke}")
    data = {"step": "2", "firstin": "true", "off": "1", **{field: str(key[field]) for field in _HISTORY_KEY_FIELDS},
            "year": str(int(spoke[:4]) - 1911), "month": spoke[4:6], "b_date": "", "e_date": ""}
    body = _post(ANNOUNCEMENT_HISTORY_URL, data, pace=HISTORY_PACE_SECONDS).content.decode("utf-8", errors="replace")
    parsed = parse_announcement_detail(body)
    if (parsed["spoke_date"], parsed["spoke_time"]) != (row.get("spoke_date"), row.get("spoke_time")):
        raise MopsHistoryError(f"說明頁的發言時刻 {parsed['spoke_date']} {parsed['spoke_time']} 對不上列的 "
                               f"{row.get('spoke_date')} {row.get('spoke_time')}")
    out = dict(row)
    out.update(clause=parsed["clause"], fact_date=parsed["fact_date"], detail=parsed["detail"],
               history_query=f"{ANNOUNCEMENT_HISTORY_URL}（POST step=2&"
                             + "&".join(f"{field}={key[field]}" for field in _HISTORY_KEY_FIELDS) + "）")
    return out


def select_tickers(
    rows: Iterable[Mapping[str, Any]], tickers: Iterable[str],
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """在全市場列中挑出我們追蹤的標的，並回報 INV-3 的四個計數。

    回傳 `(accepted, report)`，`report` 含 `input`／`accepted`／`filtered`／
    `filtered_not_watched`／`filtered_unresolved_ticker`——**「沒有你的公司」與
    「代號解析不出來」是兩件事**，壓成一個數字就看不出來源版型變了。
    """

    watched = {str(t or "").strip().upper() for t in tickers if str(t or "").strip()}
    accepted: list[dict[str, Any]] = []
    unresolved = 0
    not_watched = 0
    total = 0
    for row in rows:
        total += 1
        ticker = str(row.get("ticker") or "").strip().upper()
        if not ticker:
            unresolved += 1
            continue
        if ticker not in watched:
            not_watched += 1
            continue
        accepted.append(dict(row))
    return accepted, {
        "input": total,
        "accepted": len(accepted),
        "filtered": total - len(accepted),
        "filtered_not_watched": not_watched,
        "filtered_unresolved_ticker": unresolved,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="MOPS 開放資料：月營收與重大訊息")
    parser.add_argument("--revenue", action="store_true", help="抓月營收")
    parser.add_argument("--announcements", action="store_true", help="抓當日重大訊息")
    parser.add_argument("--history", metavar="TICKER",
                        help="一家公司一個年月的歷史重大訊息（要配 --year --month；--with-detail 逐則補說明，一則多打一次）")
    parser.add_argument("--with-detail", action="store_true", help="搭配 --history：逐則抓說明")
    parser.add_argument("--market", choices=MARKETS, help="不給就兩個市場都抓")
    parser.add_argument("--year", type=int, help="歷史月營收的西元年（要配 --month）")
    parser.add_argument("--month", type=int, help="歷史月營收的月份")
    parser.add_argument("--ticker", action="append", default=[], help="只印這些標的（可重複）")
    args = parser.parse_args(argv)

    if args.history:
        if not (args.year and args.month):
            parser.error("--history 要配 --year 與 --month")
        rows = fetch_announcement_history(args.history.strip().upper(), args.year, args.month)
        if args.with_detail:
            rows = [fetch_announcement_detail(row) for row in rows]
        print(json.dumps({"history": rows}, ensure_ascii=False, indent=2))
        return 0
    if not args.revenue and not args.announcements:
        parser.error("至少要有 --revenue、--announcements 或 --history")
    markets = [args.market] if args.market else list(MARKETS)
    out: dict[str, Any] = {}
    for market in markets:
        if args.revenue:
            if args.year and args.month:
                rows = fetch_monthly_revenue_month(market, args.year, args.month)
            elif args.year or args.month:
                parser.error("--year 與 --month 必須同時給")
            else:
                rows = fetch_monthly_revenue_current(market)
            if args.ticker:
                rows, report = select_tickers(rows, args.ticker)
                print(f"[{market}] revenue filter {report}", file=sys.stderr)
            out.setdefault("revenue", {})[market] = rows
        if args.announcements:
            rows = fetch_material_announcements(market)
            if args.ticker:
                rows, report = select_tickers(rows, args.ticker)
                print(f"[{market}] announcement filter {report}", file=sys.stderr)
            out.setdefault("announcements", {})[market] = rows
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

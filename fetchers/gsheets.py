"""
gsheets.py — 從 Google Sheets 讀取使用者投資組合資料。

使用 GCP Service Account（JSON 金鑰）或 OAuth2 存取 Google Sheets API v4。
輸出標準化的 portfolio dict，供 investment-research skill 做倉位建議用。

用法:
    python fetchers/gsheets.py                        # 印出整個 portfolio
    python fetchers/gsheets.py --ticker COHR          # 查單一標的
    python fetchers/gsheets.py --summary              # 印 bucket 匯總

Env vars（任選一種認證方式）:
    GSHEETS_SERVICE_ACCOUNT_JSON  — Service Account 金鑰 JSON 的檔案路徑
    GSHEETS_SPREADSHEET_ID        — Google Sheets 的 spreadsheet ID（URL 中段）
    GSHEETS_SHEET_NAME            — 工作表名稱，預設 "Portfolio"
    GSHEETS_CAPITAL_SHEET_NAME    — cash floor／貸款工作表，預設 "Capital Authority"

工作表欄位格式（第一列為標題）:
    ticker/symbol | company(可選) | bucket | shares | avg_cost | currency | notes
    COHR          | Coherent      | CORE   | 100    | 45.00    | USD      | CPO thesis

ticker 欄名可為 "ticker" 或 "symbol"（自動偵測）。
bucket 值可為中文（CORE、大盤、槓桿、觀察）或英文（core、index、leverage、ai_theme、cash）；
summarize_buckets() 會透過 _BUCKET_ALIASES 正規化成後者 ——「觀察」= 個股高信念持倉 = ai_theme。
其他額外欄位（broker、cash_twd、market_usd 等）會原樣保留在 dict 中。
跨掛牌 ticker（如圖裡的 SIVE.ST vs. portfolio 的 FRA:2DG）由 _TICKER_ALIASES 處理。
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Mapping

# 允許文件所列的 ``python fetchers/gsheets.py`` 直接入口；模組入口仍可照常使用。
_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from identity.execution import get_execution_aliases as _neutral_execution_aliases
from identity.symbols import canonical_symbol as _canonical_symbol

try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
except ImportError:
    pass

SPREADSHEET_ID = os.environ.get("GSHEETS_SPREADSHEET_ID", "")
SHEET_NAME = os.environ.get("GSHEETS_SHEET_NAME", "Portfolio")
CAPITAL_AUTHORITY_SHEET_NAME = os.environ.get(
    "GSHEETS_CAPITAL_SHEET_NAME", "Capital Authority"
)
SERVICE_ACCOUNT_FILE = os.environ.get("GSHEETS_SERVICE_ACCOUNT_JSON", "")

# 讀取用唯讀 scope；寫入另外要求 read/write，兩者分開建立 client。
# 分開的理由：日常 routine（daily brief、beta snapshot、Engine D）全部只讀，
# 不應該在流程中持有可寫 token。只有明確的人工記帳動作才走 WRITE_SCOPES。
SCOPES = ["https://www.googleapis.com/auth/spreadsheets.readonly"]
WRITE_SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]

CAPITAL_AUTHORITY_HEADERS = (
    "record_id",
    "as_of",
    "capital_type",
    "currency",
    "amount",
    "limit_amount",
    "drawn_amount",
    "annual_rate_pct",
    "interest_accrual",
    "facility_term_years",
    "repayment_structure",
    "notes",
)

# Neutral registry research ticker → actual portfolio
# ticker, for names cross-listed on a different exchange than the graph uses.
# Sivers: graph tracks SIVE.ST (Stockholm), portfolio holds the Frankfurt listing.
_TICKER_ALIASES: dict[str, str] = _neutral_execution_aliases()


def get_execution_aliases() -> dict[str, str]:
    """回傳 copy，避免 consumer 改寫 Google Sheet 的 execution alias authority。"""

    return _neutral_execution_aliases()

# Portfolio bucket labels (whatever the sheet actually uses) → canonical bucket
# used for allocation math. "觀察" (watchlist / high-conviction individual picks)
# is this portfolio's alpha/thesis bucket — treated as "ai_theme" for sizing advice.
_BUCKET_ALIASES: dict[str, str] = {
    "觀察": "ai_theme", "ai_theme": "ai_theme", "watch": "ai_theme",
    "core": "core", "大盤": "index", "index": "index",
    "槓桿": "leverage", "leverage": "leverage",
    "cash": "cash",
}

#: Sheet 沒填 `company` 欄時給人看的名稱——**只給名字、不給身分**：ETF 與名冊沒有的代號才住這裡；
#: 名冊解析得到的列（FRA:2DG、NVDA、GOOGL、MU、TSLA…）改讀名冊的 `display_name`（`_display_name_for`）。
#: ⚠ 2026-10-01（Phase 4 Step 4.1d）之前這張表叫 `_TICKER_ENRICHMENT`，還替 FRA:2DG 注入 `neo4j_id`——
#: 一張寫死的表在替持股決定身分（INV-1）。身分解析只住 `portfolio/holdings.py`（execution 別名反查＋registry 嚴格比對）。
_TICKER_NAMES: dict[str, str] = {
    "LON:VWRA":   "Vanguard FTSE All-World UCITS ETF (Acc)",
    "00981A.TW":  "主動統一台股增長 ETF (統一投信)",
    "00631L.TW":  "元大台灣50正2 ETF",
    "006208.TW":  "富邦台50 ETF",
    "0050.TW":    "元大台灣50 ETF",
    "2330.TW":    "台灣積體電路製造 (TSMC)",
    "DRAM":       "Roundhill Memory ETF",
    "QQQ":        "Invesco QQQ Trust (Nasdaq-100)",
    "SOXX":       "iShares Semiconductor ETF",
    "TQQQ":       "ProShares UltraPro QQQ (3x)",
}


def _display_name_for(ticker: str) -> str:
    """名冊解析得到 → `display_name`；否則查 `_TICKER_NAMES`；都沒有 → 空字串（不猜）。"""
    from identity.registry import get_registry
    from portfolio.holdings import resolve_holding

    company_id = resolve_holding({"ticker": ticker})["company_id"]
    company = get_registry().company(company_id) if company_id else None
    if company is not None and company.display_name:
        return company.display_name
    return _TICKER_NAMES.get(ticker, "")


def _get_service(*, writable: bool = False):
    """Build the Google Sheets API service object.

    `writable=True` 才要求 read/write scope。預設唯讀，確保任何忘記標註的
    呼叫端拿到的都是不能寫的 token。
    """
    if writable:
        from engine_b.writer_lock import require_interactive_owner

        require_interactive_owner()
    try:
        from google.oauth2 import service_account
        from googleapiclient.discovery import build
    except ImportError:
        raise ImportError(
            "需要 google-auth 和 google-api-python-client:\n"
            "  pip install google-auth google-auth-httplib2 google-api-python-client"
        )

    if not SERVICE_ACCOUNT_FILE:
        raise ValueError(
            "請設定 GSHEETS_SERVICE_ACCOUNT_JSON 環境變數，"
            "指向 Service Account 金鑰 JSON 檔路徑。\n"
            "參考：https://cloud.google.com/iam/docs/creating-managing-service-accounts"
        )

    if not Path(SERVICE_ACCOUNT_FILE).exists():
        raise FileNotFoundError(f"Service Account JSON 不存在: {SERVICE_ACCOUNT_FILE}")

    creds = service_account.Credentials.from_service_account_file(
        SERVICE_ACCOUNT_FILE, scopes=WRITE_SCOPES if writable else SCOPES
    )
    return build("sheets", "v4", credentials=creds)


def _column_letter(index: int) -> str:
    """0-based 欄索引 → A1 欄字母。讀取範圍是 A:Z，超過即拒絕。"""
    if not 0 <= index < 26:
        raise ValueError(f"欄索引 {index} 超出 A:Z 範圍")
    return chr(ord("A") + index)


def read_portfolio_values(*, formulas: bool = False, sheet: str | None = None) -> list[list[Any]]:
    """一次讀整張分頁（A:Z 的原始格）。

    `record_trade.py` 一筆成交只讀這一次，同一份交給定位、硬擋與研究收據（2026-09-30 使用者定案，
    plan §14 #38）——三份不同時間點的快照會讓「收據的持有」與「硬擋的 NAV」不是同一份。
    寫入前的逐格重讀（`write_portfolio_cells`）是另一件事：它防的是使用者同時手改，照留。
    `formulas=True` 讀公式原文，只給新建倉比對公式形狀用，不拿來做任何數字決定。"""
    if not SPREADSHEET_ID:
        raise ValueError("請設定 GSHEETS_SPREADSHEET_ID 環境變數（Google Sheets URL 中段的 ID）。")
    service = _get_service()
    extra = {"valueRenderOption": "FORMULA"} if formulas else {}
    return (
        service.spreadsheets()
        .values()
        .get(spreadsheetId=SPREADSHEET_ID, range=f"{sheet or SHEET_NAME}!A:Z", **extra)
        .execute()
        .get("values", [])
    )


def locate_portfolio_cells(
    requests: list[dict[str, Any]], *, sheet: str | None = None,
    values: list[list[Any]] | None = None,
) -> list[dict[str, Any]]:
    """依「欄名 + 列比對條件」定位儲存格，回傳 A1 位址與目前值。

    **絕不使用欄位位置索引** —— 使用者會調整欄序（2026-08-01 實際發生過），
    位置索引會讓寫入靜默落到錯的欄。列同樣以內容比對（ticker／broker＋bucket）
    定位，不用列號。

    request 格式：``{"match": {"ticker": "QQQ"}, "column": "shares"}``

    `sheet` 預設 Portfolio；Capital Authority 等其他分頁的人工記帳寫入
    可指定分頁名，回傳的 A1 位址已含分頁前綴，`write_portfolio_cells`
    不需要知道分頁。
    """
    sheet_name = sheet or SHEET_NAME
    # `values`：呼叫端已讀好的同一份（`read_portfolio_values()`）；沒給才自己讀一次。
    rows = values if values is not None else read_portfolio_values(sheet=sheet_name)
    if not rows:
        raise ValueError(f"{sheet_name} 工作表是空的")
    headers = [h.strip().lower() for h in rows[0]]
    located: list[dict[str, Any]] = []
    for request in requests:
        column = str(request["column"]).strip().lower()
        if column not in headers:
            raise ValueError(f"找不到欄位 {column!r}；現有欄位：{headers}")
        col_index = headers.index(column)
        match = {str(k).strip().lower(): str(v) for k, v in request["match"].items()}
        hits = []
        for offset, row in enumerate(rows[1:], start=2):
            padded = row + [""] * (len(headers) - len(row))
            item = dict(zip(headers, padded))
            if all(
                str(item.get(key, "")).strip().casefold() == value.strip().casefold()
                for key, value in match.items()
            ):
                hits.append((offset, padded))
        if len(hits) != 1:
            raise ValueError(
                f"比對條件 {match} 命中 {len(hits)} 列，必須恰好 1 列才可寫入"
            )
        row_number, padded = hits[0]
        located.append(
            {
                "a1": f"{sheet_name}!{_column_letter(col_index)}{row_number}",
                "column": column,
                "match": match,
                "current": padded[col_index],
            }
        )
    return located


class StaleCellError(ValueError):
    """寫入前逐格重讀，現值和預期不符——**一格都沒寫**（先全部比對才寫）。

    專用型別（R2 覆核 2026-09-30）：呼叫端只有接到它才能斷定「沒寫進去」；其他 ValueError（例如伺服器已套用、
    回應本體不是 JSON 的 JSONDecodeError）都可能已經寫了，要回讀才知道。"""


def write_portfolio_cells(writes: list[dict[str, Any]]) -> dict[str, Any]:
    """逐格寫入，且寫入前必須通過「現值仍等於 expected」檢查。

    這道檢查是為了讓人工編輯與程式寫入安全共存：若使用者在定位與寫入之間
    改動了同一格，整批中止而不是覆蓋。**只寫指定儲存格，永不寫整列或範圍**
    ——批次覆蓋範圍會把使用者手填的欄位一併清掉。
    """
    if not writes:
        return {"status": "noop", "written": []}
    service = _get_service(writable=True)
    values = service.spreadsheets().values()
    # 先全部重讀確認，再全部寫入；任何一格不符即中止且不寫任何一格。
    for write in writes:
        current = values.get(
            spreadsheetId=SPREADSHEET_ID, range=write["a1"]
        ).execute().get("values", [[""]])
        actual = (current[0][0] if current and current[0] else "")
        if str(actual).strip() != str(write["expected"]).strip():
            raise StaleCellError(
                f"{write['a1']} 現值為 {actual!r}，與預期的 {write['expected']!r} 不符"
                "——可能是同時被手動編輯過。整批中止，未寫入任何儲存格。"
            )
    written = []
    for write in writes:
        values.update(
            spreadsheetId=SPREADSHEET_ID,
            range=write["a1"],
            valueInputOption="USER_ENTERED",
            body={"values": [[write["value"]]]},
        ).execute()
        written.append({"a1": write["a1"], "from": write["expected"], "to": write["value"]})
    return {"status": "written", "written": written}


# ---------------------------------------------------------------------------
# 首次建倉：在 Portfolio 分頁新增一列（2026-09-30 使用者定案；資本路徑）
#
# 這張表有三種公式欄（2026-09-30 唯讀實測）：市值（GOOGLEFINANCE 抓價×匯率）、`market_value_base`（＝市值）、
# `nav_base`（`=SUM($I$2:$I$25)`，**範圍寫死**）。新列若接在最後一列之後，NAV 不會算到它——5% 硬擋就用錯的分母。
# 所以：①插在資料範圍**內部**（第一個 CASH 列上面；Sheets 會把跨過插入點的範圍自動撐大）；②公式從同券商的
# 上一列複製（相對列號跟著移）；③插列、複製、填值在**同一個原子請求**裡（不會留下半列）；只寫新插的那一列，不碰任何既有列；
# ④寫完立刻回讀驗證（公式形狀、NAV 範圍涵蓋新列、整張表照樣讀得過、新列市值 > 0），不過就刪掉那一列還原。
# 公式只換算 USD／TWD／EUR／JPY，其他幣別乘數是 0——「市值 > 0」這一條就是在防它被安靜地吃成 0。
# ---------------------------------------------------------------------------

_NAV_RANGE = re.compile(r"SUM\(\$([A-Z]{1,2})\$(\d+):\$([A-Z]{1,2})\$(\d+)\)")
_REQUIRED_FORMULA_COLUMNS = ("market_value_base", "nav_base")


def _formula_shape(text: Any, row: int) -> str:
    """公式把「指向自己這一列」的相對列號換成 #，其餘（絕對列號、字串）照留——不同列的同一個公式形狀相同。"""
    return re.sub(rf"(?<![A-Za-z0-9$])(\$?[A-Z]{{1,2}}){row}(?![0-9])", r"\1#", str(text))


def _absolute_rows_loose(shape: str) -> str:
    """驗證用：`$I$2` 這類絕對列號也換成 #（插列會撐大範圍，列號變了不代表公式錯）。"""
    return re.sub(r"(\$[A-Z]{1,2}\$)\d+", r"\1#", shape)


def _cell(rows: list[list[Any]], headers: list[str], row: int, column: str) -> Any:
    line = rows[row - 1] if 0 < row <= len(rows) else []
    index = headers.index(column)
    return line[index] if index < len(line) else ""


#: Sheet 抓價公式認得的幣別（market_usd／market_twd 的換算只寫了這四種；其他幣別乘數是 0）。
SHEET_PRICED_CURRENCIES: frozenset[str] = frozenset({"USD", "TWD", "EUR", "JPY"})


#: 建倉接受的代號寫法 → 必須的幣別（白名單；R2 覆核 2026-09-30：只擋「認得出的錯」會漏——裸 4 碼台股配 USD、
#: LON: 的 GBX 股票、.ST／.PA 這類公式轉不出的寫法都會安靜算錯）。**認不得的寫法一律拒收，走手動建列。**
#: 對齊 Sheet 市值公式：有冒號照原字串抓價；幣別 TWD 或 4 碼數字 → TPE:；JPY 且 `數字.T` → TYO:；其餘照原字串。
#: 台股、日股的寫法＝公司名冊（`config/company_identity.json`）的 research ticker 寫法（`.TW`、`.T`）——
#: 2026-09-30 使用者定案：Sheet 改用名冊的寫法，不為 Sheet 另做一套別名（原本 Sheet 寫 `TYO:7803`，已改成 `7803.T`）。
_SYMBOL_CURRENCY = (
    (re.compile(r"[0-9]{4,6}[A-Z]?\.TW"), "TWD", "台股"),
    (re.compile(r"[0-9]{4}\.T"), "JPY", "日股"),
    (re.compile(r"(?:FRA|ETR|EPA|AMS):[A-Z0-9]{1,6}"), "EUR", "歐元區交易所"),
    (re.compile(r"[A-Z]{1,5}(?:\.[AB])?"), "USD", "美股"),      # 後綴只收股別 .A／.B（VOD.L 這類是別的交易所）
)


#: 比對同一檔的正規化（規則與理由見 `identity/symbols.py`；2026-11-03 批次三 D 搬家——資本硬擋也要用同一條，
#: `risk/` 不為一條字串規則 import I/O 層）。這裡是同一個函式物件。
canonical_symbol = _canonical_symbol


def display_matches(display: Any, value: float) -> bool:
    """Sheet 讀回的**顯示值**（FORMATTED_VALUE）是不是 `value` 四捨五入後的樣子（2026-11-03 批次三 D，成交紀錄遺留 ①④）。

    容許的誤差＝顯示到最後一位的半個單位：`0.33` 容 0.005、`100` 容 0.5、`1.2E+03` 容 50。分數股在 Sheet 顯示兩位時，
    寫進去的 0.3333 讀回是 `0.33`——用 1e-9 比就認不出自己剛寫的值（④）。千分位逗號照去；**讀不成數字一律不算**
    （`$3,000`、`Loading...`、空字串——不猜它是什麼，交給呼叫端當「認不得」）。"""
    from decimal import Decimal, InvalidOperation

    text = str(display if display is not None else "").replace(",", "").strip()
    try:
        shown = Decimal(text)
    except InvalidOperation:
        return False
    if not shown.is_finite():
        return False
    exponent = shown.as_tuple().exponent
    return abs(float(shown) - float(value)) <= 0.5 * 10.0 ** int(exponent) + 1e-9


def manual_formula_columns(values: list[list[Any]], formulas: list[list[Any]], *, row: int) -> list[str] | None:
    """第 `row` 列在「公式欄」裡寫的是手寫值的那幾欄（2026-11-03 批次三 D，成交紀錄遺留 ⑥）。

    公式欄＝持股列（非 CASH）裡 ≥ 三分之二是公式的欄——與 `plan_new_position` 判標準公式同一條多數規則。
    手寫市值的列改了股數、市值不跟著變，NAV 與 5% 都量錯；呼叫端拿到非空 list 就拒絕改股數。
    回 None＝**沒能確認**（兩次讀取欄位對不上、那一列不在表裡、那一列是 CASH）——不是「沒有手寫值」。"""
    if not values or not formulas:
        return None
    headers = [str(h).strip().lower() for h in values[0]]
    if [str(h).strip().lower() for h in formulas[0]] != headers or "bucket" not in headers:
        return None
    if not 1 < row <= len(values) or row > len(formulas):
        return None
    if str(_cell(values, headers, row, "bucket")).strip().upper() == "CASH":
        return None
    # 值與公式是兩次讀取：中間有人插列或刪列，公式表的第 row 列就是別的列（R2 覆核 N3）——代號與券商對不上就是沒能確認。
    if any(str(_cell(values, headers, row, c)).strip() != str(_cell(formulas, headers, row, c)).strip()
           for c in ("symbol", "broker", "bucket") if c in headers):
        return None
    positions = [r for r in range(2, len(values) + 1) if str(_cell(values, headers, r, "bucket")).strip().upper() != "CASH"]
    formula_columns = [h for h in headers
                       if sum(str(_cell(formulas, headers, r, h)).startswith("=") for r in positions) * 3 >= len(positions) * 2]
    return [h for h in formula_columns if not str(_cell(formulas, headers, row, h)).startswith("=")]


def _symbol_currency_problem(symbol: str, currency: str) -> str | None:
    """代號寫法與幣別對不上就回理由（R2 2026-09-30 blocking：台股代號配 USD，公式照樣抓台幣價、乘上 USD 的 1，
    市值高估約 31 倍，而且市值 > 0 所以回讀驗證抓不到）。白名單以外的寫法一律拒收。"""
    s, cur = symbol.strip().upper(), currency.strip().upper()
    if cur not in SHEET_PRICED_CURRENCIES:
        return f"Sheet 的抓價公式只換算 {sorted(SHEET_PRICED_CURRENCIES)}；{cur} 會被當成 0——要先改 Sheet 公式或手動建列"
    if cur == "JPY" and re.fullmatch(r"(?:TYO:)?[0-9]{4}", s):
        # 日股（含裸 4 碼配 JPY）：提示名冊寫法——裸 4 碼若照台股的提示改成 .TW，會再被幣別擋一次（R2 覆核 C4）。
        # 台股與東證的 4 碼重疊：裸碼也可能是台股配錯幣別，兩條路都寫出來（第二次覆核 N3），不替人猜。
        code = s.removeprefix("TYO:")
        also = "" if s.startswith("TYO:") else f"；如果是台股，幣別改 TWD、寫成 {code}.TW"
        return f"日股代號請寫成公司名冊的寫法 {code}.T（Sheet 的日股一律用名冊的 .T 寫法）{also}"
    if re.fullmatch(r"(?:TPE:)?[0-9]{4,6}[A-Z]?", s):
        return f"台股代號請寫成 Sheet 既有的寫法 {canonical_symbol(s)}（別的寫法公式也當台股，但 Sheet 的慣例是 .TW）"
    if re.fullmatch(r"TYO:[0-9]{4}", s):
        return f"日股代號請寫成公司名冊的寫法 {canonical_symbol(s)}（TYO: 公式也當日股，但 Sheet 一律用名冊的 .T）"
    if symbol != s:
        # 寫進 Sheet 的是原字串：公式的 REGEXMATCH／SUBSTITUTE 分大小寫，`6324.t` 轉不成 TYO:、`2330.tw` 轉成 TPE:2330.tw，
        # 抓價會失敗（R2 覆核 JP-CASE-1）。只收緊：不自動改寫，請照 Sheet 的寫法重給。
        return f"代號請用大寫、不含空白：{s}（Sheet 公式分大小寫，{symbol!r} 抓不到價）"
    for pattern, need, label in _SYMBOL_CURRENCY:
        if pattern.fullmatch(s):
            return None if cur == need else f"{symbol} 是{label}代號，幣別應該是 {need}（給的是 {cur}）"
    return (f"{symbol} 的寫法 Sheet 的抓價公式認不得（建倉只收台股 .TW、日股 XXXX.T、歐元區 FRA:／ETR:／EPA:／AMS:、"
            "美股裸代號；上櫃 .TWO、LON:、.ST／.PA 等請手動建列）")


def plan_new_position(values: list[list[Any]], formulas: list[list[Any]], *, broker: str,
                      symbol: str, currency: str | None = None, allow_other_broker: bool = False) -> dict[str, Any]:
    """純函式：決定新列插在哪、公式從哪一列複製；任何一項沒把握就 raise（不猜）。

    `currency`：給了就先驗代號與幣別對不對得上、公式認不認得這個幣別（寫入前擋，不要寫完才被回讀驗證刪掉）。
    `allow_other_broker`：這個代號已在別家券商有列時預設拒收——多半是 `--broker` 沒給對，不是在新券商建倉。"""
    if currency is not None:
        problem = _symbol_currency_problem(symbol, currency)
        if problem:
            raise ValueError(problem)
    if not values or not formulas:
        raise ValueError("Portfolio 分頁是空的")
    headers = [str(h).strip().lower() for h in values[0]]
    if [str(h).strip().lower() for h in formulas[0]] != headers:
        raise ValueError("兩次讀取之間欄位變了（可能正被手動編輯）——中止")
    needed = {"broker", "bucket", "symbol", "shares", "avg_cost", "currency", *_REQUIRED_FORMULA_COLUMNS}
    if needed - set(headers):
        raise ValueError(f"找不到欄位 {sorted(needed - set(headers))}；現有欄位：{headers}")
    last = len(values)

    def val(r: int, c: str) -> str:
        return str(_cell(values, headers, r, c)).strip()

    other_brokers: list[str] = []
    for r in range(2, last + 1):
        if canonical_symbol(val(r, "symbol")) != canonical_symbol(symbol):
            continue
        if val(r, "broker").casefold() == broker.strip().casefold():
            raise ValueError(f"第 {r} 列已經是 {symbol}（{broker}）——不是首次建倉，不要加 --open-position")
        other_brokers.append(val(r, "broker"))
    if other_brokers and not allow_other_broker:
        raise ValueError(f"{symbol} 已在 {'、'.join(sorted(set(other_brokers)))} 有列——是不是 --broker 給錯了？"
                         "真的是在新券商建倉才加 --also-at-other-broker")
    cash_rows = [r for r in range(2, last + 1) if val(r, "bucket").upper() == "CASH"]
    if not cash_rows:
        raise ValueError("找不到 CASH 列——新列要插在第一個 CASH 列上面，才落在 NAV 加總範圍內部")
    insert_at = min(cash_rows)
    positions = [r for r in range(2, insert_at) if val(r, "bucket").upper() != "CASH"]
    if not positions:
        raise ValueError("第一個 CASH 列上面沒有任何持股列可以複製公式")
    # 標準公式＝持股列裡的多數形狀；少數列是使用者的手動例外（2026-09-30 實測：7803——當時代號寫 TYO:7803——抓不到價，手寫市值），
    # 照實列出、不中止——但範本只從標準列挑。多數不到三分之二就不猜，中止。
    all_positions = [r for r in range(2, last + 1) if val(r, "bucket").upper() != "CASH"]
    formula_columns = [h for h in headers
                       if sum(str(_cell(formulas, headers, r, h)).startswith("=") for r in all_positions)
                       * 3 >= len(all_positions) * 2]
    missing = [c for c in _REQUIRED_FORMULA_COLUMNS if c not in formula_columns]
    if missing:
        raise ValueError(f"持股列的 {missing} 多數不是公式——不知道新列的市值／NAV 怎麼算，中止")
    shapes: dict[str, str] = {}
    exceptions: dict[int, list[str]] = {}
    for column in formula_columns:
        counts: dict[str, list[int]] = {}
        for r in all_positions:
            counts.setdefault(_formula_shape(_cell(formulas, headers, r, column), r), []).append(r)
        shape, rows_ = max(counts.items(), key=lambda kv: len(kv[1]))
        if len(rows_) * 3 < len(all_positions) * 2:
            raise ValueError(f"{column} 各持股列的公式沒有一種占三分之二以上（{len(counts)} 種）——不猜要複製哪一種，中止")
        shapes[column] = shape
        for r in all_positions:
            if r not in rows_:
                exceptions.setdefault(r, []).append(column)
    # 插在同券商最後一列持股的下一列（Sheet 照券商分組）；沒有同券商持股才插在第一個 CASH 列上面。
    same_any = [r for r in positions if val(r, "broker").casefold() == broker.strip().casefold()]
    insert_at = (max(same_any) + 1) if same_any else insert_at
    # 範本只從插入點**以上**的標準列挑——插列後 API 照字面取來源索引，範本在下面就會複製到錯的一列（R2 non-blocking）。
    standard = [r for r in positions if r not in exceptions and r < insert_at]
    if not standard:
        raise ValueError("插入點上面沒有公式是標準形狀的持股列可以當範本，中止")
    same = [r for r in standard if val(r, "broker").casefold() == broker.strip().casefold()]
    template = max(same) if same else max(standard)
    match = _NAV_RANGE.search(str(_cell(formulas, headers, template, "nav_base")))
    if not match:
        raise ValueError("nav_base 不是 SUM($X$a:$X$b) 形狀——插入後範圍會不會撐大無法判斷，中止")
    first, end = int(match.group(2)), int(match.group(4))
    if end < last or first > 2:
        raise ValueError(f"nav_base 加總第 {first}–{end} 列、資料在第 2–{last} 列——Sheet 的 NAV 本來就漏列，先修 Sheet")
    if not first < insert_at <= end:
        raise ValueError(f"新列位置第 {insert_at} 列不在 NAV 加總範圍（{first}–{end}）內部——插入後範圍不會自動撐大，中止")
    template_values = {h: _cell(values, headers, template, h) for h in headers if h not in formula_columns}
    return {"headers": headers, "insert_at": insert_at, "template": template, "formula_columns": formula_columns,
            "shapes": shapes, "nav_range": (match.group(1), first, end), "last_row": last,
            "template_values": template_values,
            "manual_exceptions": {r: exceptions[r] for r in sorted(exceptions)},
            "other_brokers": sorted(set(other_brokers)),
            "buckets": sorted({val(r, "bucket") for r in all_positions if val(r, "bucket")})}


def _user_entered(value: Any) -> dict[str, Any]:
    if value is None or (isinstance(value, str) and not value.strip()):
        return {}
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return {"userEnteredValue": {"numberValue": float(value)}}
    return {"userEnteredValue": {"stringValue": str(value)}}


def _sheet_id(service: Any, title: str) -> int:
    meta = service.spreadsheets().get(spreadsheetId=SPREADSHEET_ID,
                                      fields="sheets(properties(sheetId,title))").execute()
    for sheet in meta.get("sheets", []):
        if sheet["properties"]["title"] == title:
            return int(sheet["properties"]["sheetId"])
    raise ValueError(f"找不到分頁 {title!r}")


def open_position_row(plan: Mapping[str, Any], fill: Mapping[str, Any]) -> dict[str, Any]:
    """**一個** batchUpdate：插一列 → 從範本列貼上（公式與格式）→ 把每個非公式欄寫成 `fill` 的值（沒給的清空）。

    原子：任何一步失敗整批不生效，不會留下一列範本的複本。"""
    headers = list(plan["headers"])
    service = _get_service(writable=True)
    sheet_id = _sheet_id(service, SHEET_NAME)
    row0, tpl0 = int(plan["insert_at"]) - 1, int(plan["template"]) - 1
    width = len(headers)
    requests: list[dict[str, Any]] = [
        {"insertDimension": {"range": {"sheetId": sheet_id, "dimension": "ROWS", "startIndex": row0,
                                       "endIndex": row0 + 1}, "inheritFromBefore": True}},
        {"copyPaste": {"source": {"sheetId": sheet_id, "startRowIndex": tpl0, "endRowIndex": tpl0 + 1,
                                  "startColumnIndex": 0, "endColumnIndex": width},
                       "destination": {"sheetId": sheet_id, "startRowIndex": row0, "endRowIndex": row0 + 1,
                                       "startColumnIndex": 0, "endColumnIndex": width},
                       "pasteType": "PASTE_NORMAL"}},
    ]
    written = []
    for index, column in enumerate(headers):
        if column in plan["formula_columns"]:
            continue
        value = fill.get(column, "")
        requests.append({"updateCells": {
            "range": {"sheetId": sheet_id, "startRowIndex": row0, "endRowIndex": row0 + 1,
                      "startColumnIndex": index, "endColumnIndex": index + 1},
            "rows": [{"values": [_user_entered(value)]}], "fields": "userEnteredValue"}})
        written.append({"a1": f"{SHEET_NAME}!{_column_letter(index)}{plan['insert_at']}", "from": "", "to": value})
    service.spreadsheets().batchUpdate(spreadsheetId=SPREADSHEET_ID, body={"requests": requests}).execute()
    return {"status": "opened", "row": int(plan["insert_at"]), "sheet_id": sheet_id, "written": written}


def verify_new_position(plan: Mapping[str, Any], fill: Mapping[str, Any], *, attempts: int = 6,
                        delay: float = 2.0, sleep: Any = None) -> list[str]:
    """寫完之後回讀：新列在、公式形狀同範本、NAV 範圍涵蓋到最後一列、整張表照樣讀得過、新列市值 > 0。

    抓價公式剛寫完可能還在 Loading，所以重試幾次（間隔倍增，上限 8 秒，合計約 30 秒）；回空 list＝通過。
    ⚠ 讀取本身丟例外（網路、429／5xx）會往外拋——呼叫端必須接住並還原（R2 2026-09-30 blocking）。"""
    import time

    sleep = sleep or time.sleep
    row = int(plan["insert_at"])
    problems: list[str] = []
    for attempt in range(attempts):
        problems = []
        values, formulas = read_portfolio_values(), read_portfolio_values(formulas=True)
        headers = [str(h).strip().lower() for h in (values[0] if values else [])]
        if headers != list(plan["headers"]):
            return ["欄位在寫入後變了——不確定新列落在哪，請手動檢查 Sheet"]
        if str(_cell(values, headers, row, "symbol")).strip() != str(fill.get("symbol", "")).strip():
            return [f"第 {row} 列不是剛寫的 {fill.get('symbol')}——可能有人同時插了列，請手動檢查 Sheet"]
        for column in plan["formula_columns"]:
            # 絕對列號也正規化：插列後 `SUM($I$2:$I$25)` 會撐成 `$I$26`——那是預期，範圍涵蓋另外一條驗。
            if _absolute_rows_loose(_formula_shape(_cell(formulas, headers, row, column), row)) \
                    != _absolute_rows_loose(plan["shapes"][column]):
                problems.append(f"新列的 {column} 公式形狀和其他持股列不同")
        nav = _NAV_RANGE.search(str(_cell(formulas, headers, row, "nav_base")))
        if not nav or int(nav.group(2)) > int(plan["nav_range"][1]) or int(nav.group(4)) < len(values):
            problems.append("NAV 加總範圍沒有涵蓋到最後一列（新列可能沒被算進 NAV）")
        try:
            parsed = parse_portfolio(values, strict_operational=True)
            mine = [p for p in parsed if p["ticker"] == str(fill.get("symbol", "")).strip().upper()
                    and str(p.get("broker", "")).strip().casefold() == str(fill.get("broker", "")).strip().casefold()]
            if len(mine) != 1:
                problems.append(f"新列解析後找到 {len(mine)} 列 {fill.get('symbol')}（應該恰好 1 列）")
            elif not mine[0]["market_value_base"] > 0:
                problems.append("新列市值是 0——Sheet 的抓價公式不認得這個代號或幣別（公式只換算 USD／TWD／EUR／JPY）")
        except ValueError as exc:
            problems.append(f"整張表讀不過（抓價可能還在載入）：{exc}")
        if not problems:
            return []
        if attempt + 1 < attempts:
            sleep(min(delay * (2 ** attempt), 8.0))
    return problems


def read_cell_value(a1: str) -> str:
    """唯讀：一格的現值（寫入丟例外後確認「到底寫進去沒有」用）。"""
    service = _get_service()
    got = service.spreadsheets().values().get(spreadsheetId=SPREADSHEET_ID, range=a1).execute().get("values", [[""]])
    return str(got[0][0]) if got and got[0] else ""


def _is_our_row(values: list[list[Any]], row: int, fill: Mapping[str, Any]) -> bool:
    """第 `row` 列是不是剛寫的那一列：代號、券商、股數都要對（R2 覆核 2026-09-30 blocking：只比代號，
    `--also-at-other-broker` 時插入點可能正是別家券商的同代號既有列，會被當成新列刪掉）。"""
    headers = [str(h).strip().lower() for h in (values[0] if values else [])]
    if not {"symbol", "broker", "shares"} <= set(headers) or not 1 < row <= len(values):
        return False
    # 股數比**顯示值**（2026-11-03 成交紀錄遺留 ④）：Sheet 讀回的是格式化後的字串，分數股顯示兩位時 0.3333 讀回 `0.33`，
    # 原本比 1e-9 就認不出自己剛寫的那一列——開列失敗後的回讀判成「不是我們的」，該刪的新列留在 Sheet。
    try:
        shares_ok = display_matches(_cell(values, headers, row, "shares"), float(fill.get("shares") or 0))
    except (TypeError, ValueError):
        return False
    return (str(_cell(values, headers, row, "symbol")).strip() == str(fill.get("symbol", "")).strip()
            and str(_cell(values, headers, row, "broker")).strip().casefold()
            == str(fill.get("broker", "")).strip().casefold()
            and shares_ok)


def new_row_state(plan: Mapping[str, Any], fill: Mapping[str, Any]) -> str:
    """唯讀：開列請求丟例外時確認「到底有沒有套用」——client 逾時不等於伺服器沒套用（R2 2026-09-30）。

    三值（R2 第二次覆核：只給兩值時，已套用又碰上使用者同時加列，會被說成「沒改動」）：
    `landed`＝插入點那一列的代號＋券商＋股數都是剛寫的，而且列數至少多一列（要還原）；
    `absent`＝列數和寫入前一樣、整張表沒有任何一列是這個代號＋這家券商（此刻沒套用）；
    `unknown`＝其他（例：使用者同時改了列數）——不猜，請人看。"""
    values = read_portfolio_values()
    last = int(plan["last_row"])
    if len(values) >= last + 1 and _is_our_row(values, int(plan["insert_at"]), fill):
        return "landed"
    headers = [str(h).strip().lower() for h in (values[0] if values else [])]
    if len(values) == last and {"symbol", "broker"} <= set(headers):
        mine = [r for r in range(2, len(values) + 1)
                if canonical_symbol(str(_cell(values, headers, r, "symbol"))) == canonical_symbol(str(fill.get("symbol", "")))
                and str(_cell(values, headers, r, "broker")).strip().casefold()
                == str(fill.get("broker", "")).strip().casefold()]
        if not mine:
            return "absent"
    return "unknown"


def delete_position_row(opened: Mapping[str, Any], fill: Mapping[str, Any], *,
                        expect: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """還原：刪掉剛新增的那一列——先確認那一列的代號、券商、股數都是剛寫的，不是就不刪（避免刪到別人的列）。

    刪完回讀：列數回到寫入前、NAV 範圍終點回到原值才回 `verified=True`（`expect` 帶 plan 的 last_row 與
    nav_range）；不對就照實回 False，呼叫端不得說「回到寫入前」。"""
    values = read_portfolio_values()
    row = int(opened["row"])
    if not _is_our_row(values, row, fill):
        raise ValueError(f"要還原的第 {row} 列已不是剛寫的 {fill.get('symbol')}（{fill.get('broker')}）——不刪，請手動檢查 Sheet")
    service = _get_service(writable=True)
    sheet_id = opened.get("sheet_id")
    sheet_id = int(sheet_id) if sheet_id is not None else _sheet_id(service, SHEET_NAME)
    service.spreadsheets().batchUpdate(spreadsheetId=SPREADSHEET_ID, body={"requests": [
        {"deleteDimension": {"range": {"sheetId": sheet_id, "dimension": "ROWS",
                                       "startIndex": row - 1, "endIndex": row}}}]}).execute()
    if not expect:
        return {"verified": False, "detail": "沒有寫入前的列數可比對"}
    after, formulas = read_portfolio_values(), read_portfolio_values(formulas=True)
    heads = [str(h).strip().lower() for h in (after[0] if after else [])]
    nav = _NAV_RANGE.search(str(_cell(formulas, heads, 2, "nav_base"))) if "nav_base" in heads else None
    ok = len(after) == int(expect["last_row"]) and nav is not None and int(nav.group(4)) == int(expect["nav_range"][2])
    return {"verified": ok,
            "detail": (f"列數 {len(after)}（寫入前 {expect['last_row']}）、NAV 範圍終點 "
                       f"{nav.group(4) if nav else '讀不到'}（寫入前 {expect['nav_range'][2]}）")}


def fetch_portfolio(
    *, strict_operational: bool = False, values: list[list[Any]] | None = None,
) -> list[dict[str, Any]]:
    """
    讀取 Google Sheets 工作表，回傳 list of dicts。
    每個 dict 包含：ticker, company, bucket, shares, avg_cost, currency, notes

    strict_operational=True 時優先要求 market_value_base、nav_base、base_currency；
    舊表可完整退回 market_usd（逐列 mark-to-market），由 adapter 統一成 USD NAV。
    兩種契約都會嚴格驗證，欄位半套或格式錯誤直接失敗。
    `values`：呼叫端已讀好的同一份原始格（`read_portfolio_values()`）；沒給才自己讀一次。
    """
    rows = values if values is not None else read_portfolio_values()
    return parse_portfolio(rows, strict_operational=strict_operational)


def parse_portfolio(rows: list[list[Any]], *, strict_operational: bool = False) -> list[dict[str, Any]]:
    """把原始格（第一列是標題）轉成持股 dict——純函式，不連網（`fetch_portfolio` 與新建倉驗證共用）。"""
    if not rows:
        return []

    # First row = headers; normalise to lowercase
    headers = [h.strip().lower() for h in rows[0]]

    operational_mode: str | None = None
    if strict_operational:
        canonical_fields = {"market_value_base", "nav_base", "base_currency"}
        present_canonical = canonical_fields.intersection(headers)
        if present_canonical == canonical_fields:
            operational_mode = "canonical"
        elif not present_canonical and "market_usd" in headers:
            operational_mode = "legacy_market_usd"
        else:
            raise ValueError(
                "Google Sheet operational holdings 欄位不完整：需完整提供 "
                "market_value_base/nav_base/base_currency，或提供 market_usd"
            )

    # Accept "symbol" as an alias for "ticker"
    ticker_col = "ticker" if "ticker" in headers else "symbol"

    portfolio = []
    for row in rows[1:]:
        padded = row + [""] * (len(headers) - len(row))
        item = dict(zip(headers, padded))

        # Normalise ticker — works whether column is named ticker or symbol
        ticker = item.get(ticker_col, "").strip().upper()
        if not ticker:
            continue
        item["ticker"] = ticker

        # 只補給人看的名稱；**不注入任何身分欄位**（Phase 4 Step 4.1d，見 `_TICKER_NAMES`）。
        if "company" not in item or not item.get("company"):
            item["company"] = _display_name_for(ticker)

        # Type conversions
        try:
            item["shares"] = float(item.get("shares", 0) or 0)
        except (TypeError, ValueError):
            if strict_operational:
                raise ValueError("Google Sheet shares 欄位格式錯誤") from None
            item["shares"] = 0.0
        try:
            item["avg_cost"] = float(item.get("avg_cost", 0) or 0)
        except (TypeError, ValueError):
            if strict_operational:
                raise ValueError("Google Sheet avg_cost 欄位格式錯誤") from None
            item["avg_cost"] = 0.0

        if strict_operational:
            assert operational_mode is not None
            numeric_fields = (
                ("market_value_base", "nav_base")
                if operational_mode == "canonical"
                else ("market_usd",)
            )
            for field in numeric_fields:
                try:
                    item[field] = float(item.get(field, ""))
                except (TypeError, ValueError):
                    raise ValueError(f"Google Sheet {field} 欄位格式錯誤") from None
            item["currency"] = str(item.get("currency") or "").strip().upper()
            if operational_mode == "legacy_market_usd":
                item["market_value_base"] = item["market_usd"]
                item["base_currency"] = "USD"
            else:
                item["base_currency"] = str(
                    item.get("base_currency") or ""
                ).strip().upper()
            if (
                len(item["currency"]) != 3
                or len(item["base_currency"]) != 3
                or item["market_value_base"] < 0
                or (
                    operational_mode == "canonical"
                    and item["nav_base"] <= 0
                )
            ):
                raise ValueError("Google Sheet operational holdings 欄位格式錯誤")

        portfolio.append(item)

    if strict_operational and operational_mode == "legacy_market_usd":
        nav_base = sum(item["market_value_base"] for item in portfolio)
        if nav_base <= 0:
            raise ValueError("Google Sheet market_usd 合計必須大於 0")
        for item in portfolio:
            item["nav_base"] = nav_base

    return portfolio


def fetch_capital_authority() -> list[dict[str, Any]]:
    """唯讀取得 cash floor 與貸款資料；schema 不完整時拒絕猜測。"""

    if not SPREADSHEET_ID:
        raise ValueError(
            "請設定 GSHEETS_SPREADSHEET_ID 環境變數（Google Sheets URL 中段的 ID）。"
        )
    service = _get_service()
    range_name = f"{CAPITAL_AUTHORITY_SHEET_NAME}!A:L"
    result = (
        service.spreadsheets()
        .values()
        .get(spreadsheetId=SPREADSHEET_ID, range=range_name)
        .execute()
    )
    rows = result.get("values", [])
    if not rows:
        raise ValueError("Capital Authority 工作表為空或不存在")
    headers = tuple(str(value).strip().lower() for value in rows[0])
    if headers != CAPITAL_AUTHORITY_HEADERS:
        raise ValueError("Capital Authority 欄位不符合 shared-cash-pool exact schema")

    records: list[dict[str, Any]] = []
    for row in rows[1:]:
        if len(row) > len(headers):
            raise ValueError("Capital Authority 資料列超出 schema")
        padded = list(row) + [""] * (len(headers) - len(row))
        if not any(str(value).strip() for value in padded):
            continue
        record = dict(zip(headers, padded))
        if not str(record.get("record_id") or "").strip():
            raise ValueError("Capital Authority 非空資料列缺少 record_id")
        records.append(record)
    if not records:
        raise ValueError("Capital Authority 沒有 authority records")
    return records


def get_position(ticker: str) -> dict[str, Any] | None:
    """
    回傳單一 ticker 的持倉資料，找不到回傳 None。
    接受圖裡的 canonical ticker（如 SIVE.ST），會自動轉換成 portfolio 實際
    掛牌的 ticker（如 FRA:2DG）再查詢——見 _TICKER_ALIASES。
    """
    portfolio = fetch_portfolio()
    ticker = ticker.upper()
    lookup_ticker = _TICKER_ALIASES.get(ticker, ticker)
    for item in portfolio:
        if item.get("ticker") == lookup_ticker:
            return item
    return None


def summarize_buckets(portfolio: list[dict] | None = None) -> dict[str, Any]:
    """
    回傳各 bucket 的匯總（以持股成本計算）：
    {
        "buckets": {
            "ai_theme": {"count": 3, "cost_basis_usd": 15000, "tickers": ["COHR", "LITE", "SIVE.ST"]},
            "core": {...},
        },
        "total_cost_basis_usd": 50000,
        "ai_theme_utilization": 0.30,  # 佔總成本的比例
    }
    """
    if portfolio is None:
        portfolio = fetch_portfolio()

    buckets: dict[str, dict] = {}
    for item in portfolio:
        raw_bucket = item.get("bucket", "unknown").strip()
        bucket = _BUCKET_ALIASES.get(raw_bucket, _BUCKET_ALIASES.get(raw_bucket.lower(), raw_bucket))
        cost = item["shares"] * item["avg_cost"]
        if bucket not in buckets:
            buckets[bucket] = {"count": 0, "cost_basis": 0.0, "tickers": []}
        buckets[bucket]["count"] += 1
        buckets[bucket]["cost_basis"] += cost
        buckets[bucket]["tickers"].append(item["ticker"])

    total = sum(b["cost_basis"] for b in buckets.values())
    ai_theme_cost = buckets.get("ai_theme", {}).get("cost_basis", 0.0)

    return {
        "buckets": buckets,
        "total_cost_basis": total,
        "ai_theme_pct": (ai_theme_cost / total) if total > 0 else 0.0,
    }


def format_position_for_advice(ticker: str) -> str:
    """
    回傳給投資建議 skill 用的持倉摘要文字。
    若無持倉，說明當前 ai_theme bucket 使用率。
    """
    try:
        portfolio = fetch_portfolio()
    except Exception as e:
        return f"⚠ 無法讀取 Google Sheets 持倉資料：{e}\n投資建議將不包含個人倉位資訊。"

    ticker_upper = ticker.upper()
    lookup_ticker = _TICKER_ALIASES.get(ticker_upper, ticker_upper)
    position = None
    for item in portfolio:
        if item.get("ticker") == lookup_ticker:
            position = item
            break

    summary = summarize_buckets(portfolio)
    ai_pct = summary["ai_theme_pct"]
    ai_bucket = summary["buckets"].get("ai_theme", {})

    lines = ["## 持倉資料（Google Sheets）"]

    if position:
        cost_basis = position["shares"] * position["avg_cost"]
        lines.append(f"**{ticker_upper} 已持倉**")
        lines.append(f"- 股數：{position['shares']:.0f}")
        lines.append(f"- 平均成本：{position['avg_cost']:.2f} {position.get('currency', 'USD')}")
        lines.append(f"- 成本基礎：{cost_basis:,.0f} {position.get('currency', 'USD')}")
        lines.append(f"- Bucket：{position.get('bucket', 'unknown')}")
        if position.get("notes"):
            lines.append(f"- 備註：{position['notes']}")
    else:
        lines.append(f"**{ticker_upper} 尚未持倉**")

    lines.append(f"\nAI 主題 bucket 使用率：{ai_pct:.0%}（{ai_bucket.get('count', 0)} 檔，"
                 f"成本基礎 {ai_bucket.get('cost_basis', 0):,.0f}）")
    lines.append(f"目前 ai_theme 持倉：{', '.join(ai_bucket.get('tickers', [])) or '(無)'}")

    return "\n".join(lines)


def main() -> int:
    import argparse
    ap = argparse.ArgumentParser(description="Google Sheets Portfolio Reader")
    ap.add_argument("--ticker", help="查詢單一 ticker 持倉")
    ap.add_argument("--summary", action="store_true", help="印 bucket 匯總")
    args = ap.parse_args()

    try:
        if args.ticker:
            pos = get_position(args.ticker)
            if pos:
                print(json.dumps(pos, ensure_ascii=False, indent=2))
            else:
                print(f"找不到 {args.ticker.upper()} 的持倉記錄")
        elif args.summary:
            s = summarize_buckets()
            print(json.dumps(s, ensure_ascii=False, indent=2))
        else:
            portfolio = fetch_portfolio()
            print(json.dumps(portfolio, ensure_ascii=False, indent=2))
    except Exception as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""engine_b/source_scout.py — 找帳號（Phase 9D Step 9D.4，2026-12-12）。

使用者 12-12：SNS 不算一手，但那裡的新 finding 是 alpha 來源；現有五個帳號是當初手挑的，要有一套機制找新的人。
使用者同日核准付費上限：一次性 10 美元、每月 15 美元（稽核編號 [1045]；上限住 `crons/harvest_config.json` 的 `x_scout`）。

**五條路：**
- `backfill` 倒著找：從一手已證實的事出發（已入圖的線索、判過觸及的等待；一件事＝一個來源 × 它對到的一層），
  搜一手發布日前 `window_days_before_primary` 天到前 1 天誰先講。先計數（便宜），0 就記「沒有人先講」（計數那一列本身就是資料），
  大於 0 才讀，最多 `max_posts_per_query` 則。
- `gap` 從缺口找：`gap_queries` 的字搜近 90 天；命中另標 `has_checkable`（含數字加單位或連結——**只標不濾**）。
  2026-12-13 起記每月那一桶（使用者選 A：一次性那一桶到上限後，剩下的缺口字改記每月、上限不動）；只有互動 session 下命令才送。
- `trail` 順藤摸瓜：指定帳號最近 N 則貼文的引用與回覆對象。
- `weekly` 影子試用：`shadow_accounts` 每週拉一次新貼文到 `shadow_posts.jsonl`（記每月那一桶）。
  **不再順便倒著找**（2026-12-13 使用者同意關掉）：那一段用機械組的搜尋字，第一輪回推已知搜不到東西；倒著找只留手動的 `backfill --plan`。
- `nominate` 提名單：每筆命中由人 `--mark` 判讀（yes／partial／no，追加不覆寫）；**沒判過的不進計數**。
  「在 2 件以上不同事件早於一手」的列在前段，其餘只計數；段內照帳號字母序，**沒有分數、不排名**（G1）。
`spend` 印兩桶已花與上限；心跳段 1 的那一行由 `heartbeat_line` 組（零網路）。

**花錢的紀律（plan §0、§1 9D.4；第 2、4、7 點是 R2 條件修正）：**
1. 每一次 API 呼叫追加兩列到 `runs.jsonl`：送之前一列 `reserved`（照最壞花費佔位），送完一列結果（`ok` 記實際花費、`error` 記最壞），
   兩列同一個 `call_id`；欄位有端點、查詢字原文與雜湊、回幾個資源、花費、哪一桶、時刻。
2. 送之前算最壞花費；該桶已花＋最壞 > 上限就不送、記 `budget_exhausted`（fail closed）。一次性那一桶從頭累計，每月那一桶照 UTC 月份。
   **佔位沒有結果列（行程送出後被砍）照最壞算進已花**——錢可能已經花了，寧可多記。
3. 單價還沒用電表核過（`unit_prices_verified=false`）時，會花錢的子命令要帶 `--confirm-unverified-prices` 才送（只有 9D.10 的探針用）；
   無人值守的 `weekly` 單價沒核過就一律不送。
4. 送了但出錯照**最壞**花費記帳（不知道對方算了幾次，寧可多記，上限只會更早擋）；任何例外（含 Ctrl-C）都一樣。
5. 憑證只經 `fetchers.x_api.bearer_token()` 從環境變數讀（真的傳輸層第一次被拿的時候把 repo 的 `.env` 載進環境，與 harvest 同一個做法）；
   本模組不留、不印 token，錯誤訊息只有 `XApiError` 的穩定代碼。**憑證讀不到就不佔位、不送、不記帳**（`CredentialMissing`；9D.10）。
6. 查詢字會送到外部：不得含信箱樣式與設定的禁字（`query_forbidden_terms`），擋下的那一件計數、不送。
7. **帳有讀不懂的行就不送**（上限算不準）；「查上限＋記佔位」包在跨行程的帳鎖裡（`runs.lock`），兩個行程不會同時看見同一個餘額。
8. **無人值守的身分只送得了每週那一步**（`STOCKBOT_WRITER_OWNER` 不是互動身分時，`backfill`／`gap`／`trail` 在 `Session.call` 被擋：
   不送、不佔位、不記帳；改判讀 `nominate --mark` 也拒收）。研究的一輪只能讀候選、記去向（`nominate --unlanded`／`--land`）。

**判成「是」之後（2026-12-13／14）：** 從缺口找與順藤摸瓜判成「是」的每一則要有去向（`landings.jsonl`，只追加）：登記成線索／庫裡已有／不追，
各帶依據。還沒有去向的則數是待做清單的一格（`todo.scout_landing`），研究的一輪清——排程的與互動的都清。

**影子貼文不進 lead registry**：本模組不 import 任何 lead registry 的寫入函式；`shadow_posts.jsonl` 只給發現地圖的 `shadow` 區讀，
不叫醒等待、不進 triage。輸出全是 `library/private/source_scout/` 的 derived 檔，不是 authority。

用法：
    python -m engine_b.source_scout spend
    python -m engine_b.source_scout meter                                   # X API 餘額與近 14 天用量（唯讀、不花錢、不記帳）
    python -m engine_b.source_scout backfill --dry-run [--limit N]          # 只列會搜的事件與搜尋字，不送
    python -m engine_b.source_scout backfill --confirm-unverified-prices [--limit N]
    python -m engine_b.source_scout backfill --plan <清單.json> [--dry-run]  # 只搜清單上的事件、用清單的字（機械的那一串照記）
    python -m engine_b.source_scout gap [--dry-run] [--confirm-unverified-prices]
    python -m engine_b.source_scout trail <handle> [--max N] --confirm-unverified-prices
    python -m engine_b.source_scout weekly                                  # daily ①a；關著或不是那一天只印原因、exit 0
    python -m engine_b.source_scout nominate [--mark <candidate_id> yes|partial|no [--by <誰>]]   # 判讀只在互動 session
    python -m engine_b.source_scout nominate --unlanded [候選編號 ...]      # 目前待核清單，給編號只讀指定的收件原文
    python -m engine_b.source_scout nominate --land <candidate_id> lead|have|skip <依據>
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import secrets
import sys
import time
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, Mapping, Sequence

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SCOUT_DIR = ROOT / "library" / "private" / "source_scout"
CONFIG_PATH = ROOT / "crons" / "harvest_config.json"
NODE_LABELS_ZH = ROOT / "config" / "node_labels_zh.json"

BUCKETS: tuple[str, ...] = ("one_time", "monthly")
ROUTES: tuple[str, ...] = ("backfill", "gap", "trail", "weekly")
MARKS: tuple[str, ...] = ("yes", "partial", "no")
#: 判成「是」的候選要有**去向**（INV-3／INV-4：判讀的下游指得出來；使用者 2026-12-13：「我在意的是flow 不漏」）。封閉字彙：
#: lead＝登記成線索（依據＝lead id）；have＝線索庫裡已經有這件事（依據＝哪一筆或怎麼查到的）；skip＝不追（依據＝一句理由）。
LANDINGS: tuple[str, ...] = ("lead", "have", "skip")
#: 要記去向的路：沒有事件的兩條。倒著找的「是」對的是已經在帳上的事件——它的去向就是那個事件，不用另記。
LANDING_ROUTES: frozenset[str] = frozenset({"gap", "trail"})
#: 一則該記去向的「是」所在的狀態（待做清單的涵蓋登記表列舉這一份：`engine_b.todo_ledger.COVERAGE` 的 `scout_landing:*`）。
LANDING_STATES: tuple[str, ...] = ("unlanded", *LANDINGS)
#: 寫入身分的環境變數（與 `scripts/writer_guard.py`、`crons/scheduled_drain.py` 的 `OWNER_ENV` 同一個名字）。
OWNER_ENV = "STOCKBOT_WRITER_OWNER"
#: 無人值守的身分下也准送的路——只有 daily ①a 的每週那一步。倒著找、從缺口找、順藤摸瓜要人挑字、挑人，只在互動 session
#: （使用者 2026-12-14「go A」：研究的一輪清去向，換來的收緊是它一毛錢都花不了、也改不了判讀——L15 放行與收緊同時發生）。
UNATTENDED_ROUTES: frozenset[str] = frozenset({"weekly"})
PRICE_KEYS: tuple[str, ...] = ("post_read", "user_read", "counts_request")
REQUIRED_KEYS: tuple[str, ...] = (
    "enabled", "unit_prices_verified", "one_time_cap_usd", "monthly_cap_usd", "unit_prices",
    "window_days_before_primary", "max_posts_per_query", "weekly_weekday", "shadow_accounts", "gap_queries",
    "query_forbidden_terms",
)
#: 每條路記在哪一桶：回推與順藤摸瓜記一次性，每週那一步與從缺口找記每月（plan §1 9D.4 第 4 點；
#: 從缺口找 2026-12-13 由一次性改記每月——使用者選 A）。⚠ 每一列在寫入時記下自己的桶：改這張表不會回頭搬舊帳。
ROUTE_BUCKET: Mapping[str, str] = {"backfill": "one_time", "gap": "monthly", "trail": "one_time", "weekly": "monthly"}
GAP_WINDOW_DAYS = 90
#: 一個事件最多帶幾個公司寫法進查詢字（plan：最多 3 個）。
MAX_COMPANY_FORMS = 3
#: 全歷史搜尋查詢字上限（docs.x.com：1,024 字元）。
MAX_QUERY_CHARS = 1024
#: 兩次請求之間至少隔幾秒（全歷史搜尋 1 次／秒）。
PACE_SECONDS = 1.1
#: 帳鎖：等多久就放棄（不送）、鎖檔多舊算持有的行程已經死了。鎖只包住「查上限＋記一列」，正常只有幾毫秒。
LOCK_WAIT_SECONDS = 10.0
LOCK_STALE_SECONDS = 60.0
#: 每個帳號首輪頁數。其餘頁數逐帳輪流用，全週最多 25 頁。
SHADOW_MAX_PAGES = 5
SHADOW_WEEKLY_LIMIT = 25
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_HANDLE = re.compile(r"^[A-Za-z0-9_]{1,15}$")
_CHECKABLE = re.compile(
    # 只標不濾：寬一點寧可多標（800G、1.6T、3nm、20%、$5、5 億元、文件連結）
    r"https?://|\d[\d,.]*\s?(?:%|nm|μm|um|mm|ghz|gbps|tbps|gb|tb|gw|mw|kw|g|t|w|k|m|b|bn|億|萬|兆|美元|元|usd)(?![A-Za-z])|\$\s?\d",
    re.IGNORECASE)
_EPS = 1e-9


class ScoutStop(Exception):
    """這一輪該停下（不是故障）。"""


class BudgetExhausted(ScoutStop):
    def __init__(self, bucket: str, spent: float, worst: float, cap: float):
        super().__init__(f"{bucket} 那一桶已花 ${spent:.2f}＋這一次最壞 ${worst:.2f} > 上限 ${cap:.2f}")
        self.bucket = bucket


class PricesUnverified(ScoutStop):
    pass


class WeeklyPagesExhausted(ScoutStop):
    """當週可讀頁數已用完，和月費餘額分開。"""


class LedgerUnreadable(ScoutStop):
    """花費帳有讀不懂的行：上限算不準，不送（R2 F2）。"""


class LedgerBusy(ScoutStop):
    """花費帳被另一個行程鎖著：不送（R2 F5）。"""


class CredentialMissing(ScoutStop):
    """憑證讀不到：沒有送、沒有佔位、沒有記帳（9D.10：原本是佔了位、送出時才發現沒有憑證，照最壞記一筆沒發生的花費）。"""


class UnattendedRefused(ScoutStop):
    """無人值守的身分碰互動專用的動作（付費的三條路、改判讀）：沒有送、沒有佔位、沒有記帳、沒有寫。"""


class QueryRefused(ValueError):
    pass


def unattended_owner() -> str | None:
    """寫入身分不是互動 session 時回那個身分；沒標（你自己在終端機跑）或互動回 None。
    白名單（與三條線卡寫入端同一個判法）：daily、排程研究、任何認不得的身分都算無人值守。"""
    from engine_b.writer_lock import INTERACTIVE_OWNER

    owner = os.environ.get(OWNER_ENV, "").strip()
    return owner if owner and owner != INTERACTIVE_OWNER else None


# ---------------------------------------------------------------- 設定


def _check_route_owner(route: str) -> None:
    from engine_b.writer_lock import SCHEDULED_OWNER

    owner = unattended_owner()
    if owner and (owner != SCHEDULED_OWNER or route not in UNATTENDED_ROUTES):
        raise UnattendedRefused(f"寫入身分是 {owner!r}：無人值守的排程不得送 {route} 這條付費的路——"
                                "只有 Daily 可跑每週那一步（沒有送、沒有記帳）")


def load_config(path: Path | str | None = None) -> dict[str, Any]:
    """`x_scout` 段；缺段、缺鍵、型別錯、越界一律 ValueError（fail closed——沒有上限的付費來源不得開跑）。"""
    data = json.loads(Path(path or CONFIG_PATH).read_text(encoding="utf-8"))
    section = data.get("x_scout") if isinstance(data, dict) else None
    if not isinstance(section, dict):
        raise ValueError("harvest_config 沒有 x_scout 段（找帳號的上限與開關）——沒有上限的付費來源不得開跑")
    missing = [key for key in REQUIRED_KEYS if key not in section]
    if missing:
        raise ValueError(f"x_scout 缺鍵：{'、'.join(missing)}")
    for key in ("enabled", "unit_prices_verified"):
        if not isinstance(section[key], bool):
            raise ValueError(f"x_scout.{key} 必須是 boolean（字串 \"false\" 會被讀成開）")
    for key in ("one_time_cap_usd", "monthly_cap_usd"):
        value = section[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 < float(value) <= 100:
            raise ValueError(f"x_scout.{key} 必須是 0–100 的數（寫的是 {value!r}）")
    prices = section["unit_prices"]
    if not isinstance(prices, dict) or set(prices) != set(PRICE_KEYS):
        raise ValueError(f"x_scout.unit_prices 必須剛好有 {'、'.join(PRICE_KEYS)}")
    for key, value in prices.items():
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 < float(value) <= 1:
            raise ValueError(f"x_scout.unit_prices.{key} 必須是 0–1 美元的數（寫的是 {value!r}）")
    for key, low, high in (("window_days_before_primary", 1, 365), ("max_posts_per_query", 10, 100),
                           ("weekly_weekday", 1, 7)):
        value = section[key]
        if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
            raise ValueError(f"x_scout.{key} 必須是 {low}–{high} 的整數（寫的是 {value!r}）")
    shadow = section["shadow_accounts"]
    if not isinstance(shadow, list) or not all(isinstance(h, str) and _HANDLE.fullmatch(h.lstrip("@")) for h in shadow):
        raise ValueError("x_scout.shadow_accounts 必須是 X 帳號字串的 list")
    forbidden = section["query_forbidden_terms"]
    if not isinstance(forbidden, list) or not all(isinstance(t, str) and t.strip() for t in forbidden):
        raise ValueError("x_scout.query_forbidden_terms 必須是非空字串的 list")
    gaps = section["gap_queries"]
    if not isinstance(gaps, list) or not all(isinstance(q, str) and q.strip() for q in gaps):
        raise ValueError("x_scout.gap_queries 必須是非空字串的 list")
    cfg = {key: section[key] for key in REQUIRED_KEYS}
    cfg["shadow_accounts"] = [h.lstrip("@").lower() for h in shadow]
    for query in gaps:
        check_query(query, cfg)                      # 設定裡的字也會送到外部：寫進去的那一刻就擋
    return cfg


def own_handles(path: Path | str | None = None) -> set[str]:
    """現有正式帳號（`x_accounts.handles`）；命中照記、另標 `own_account`（它同時在驗現有帳號）。"""
    try:
        data = json.loads(Path(path or CONFIG_PATH).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    return {str(h).lstrip("@").lower() for h in ((data.get("x_accounts") or {}).get("handles") or ())}


def check_query(query: str, cfg: Mapping[str, Any]) -> str:
    """查詢字送出前的最後一關：信箱樣式、設定的禁字、長度。"""
    text = str(query or "")
    if not text.strip():
        raise QueryRefused("查詢字是空的")
    if _EMAIL.search(text):
        raise QueryRefused("查詢字含信箱樣式——不送")
    lowered = text.lower()
    hit = [t for t in cfg.get("query_forbidden_terms") or () if t.lower() in lowered]
    if hit:
        raise QueryRefused(f"查詢字含設定的禁字（{len(hit)} 個）——不送")
    if len(text) > MAX_QUERY_CHARS:
        raise QueryRefused(f"查詢字 {len(text)} 字元，超過 {MAX_QUERY_CHARS}")
    return text


def query_hash(query: str) -> str:
    return hashlib.sha256(query.encode("utf-8")).hexdigest()[:16]


# ---------------------------------------------------------------- 帳（append-only 的 derived 檔）


def _read_jsonl(path: Path) -> tuple[list[dict[str, Any]], int]:
    """(讀得懂的列, 讀不懂的行數)。檔不存在＝還沒有任何一列。

    只照 `\\n` 切行，不用 `splitlines()`：貼文原文會帶 U+2028／U+2029／U+0085，`json.dumps(ensure_ascii=False)` 不轉義它們，
    `splitlines()` 會把那一列從中間切開、兩半都讀不懂（2026-12-13 回推 537 筆裡實際撞到）。"""
    if not path.exists():
        return [], 0
    rows, bad = [], 0
    for line in path.read_text(encoding="utf-8").split("\n"):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except ValueError:
            bad += 1
            continue
        if isinstance(row, dict):
            rows.append(row)
        else:
            bad += 1
    return rows, bad


def _append(path: Path, row: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
        handle.flush()
        os.fsync(handle.fileno())        # 行程被砍時少留一行寫到一半的（寫到一半的那一行會讓帳停下，見 Session.call）


def _settled_ids(rows: Iterable[Mapping[str, Any]]) -> set[str]:
    return {str(r["call_id"]) for r in rows if r.get("call_id") and r.get("result") != "reserved"}


def spent(rows: Iterable[Mapping[str, Any]], bucket: str, *, now: datetime) -> float:
    """一桶已花多少：一次性從頭累計；每月照 UTC 月份（與 X 的計費週期無關——寧可早一點歸零也不晚）。
    送之前先記的預扣（`reserved`，最壞花費）在同一個 `call_id` 記到結果之後就不算，換成結果那一列的花費；
    **沒記到結果的預扣照最壞算**（行程被砍、Ctrl-C、例外逃出——R2 F1）。"""
    rows = list(rows)
    settled = _settled_ids(rows)
    month = now.astimezone(timezone.utc).strftime("%Y-%m")
    total = 0.0
    for row in rows:
        if row.get("bucket") != bucket:
            continue
        if bucket == "monthly" and str(row.get("at") or "")[:7] != month:
            continue
        if row.get("result") == "reserved" and str(row.get("call_id")) in settled:
            continue
        total += float(row.get("cost_usd") or 0)
    return round(total, 6)


def unsettled(rows: Iterable[Mapping[str, Any]]) -> int:
    """送出後沒記到結果的請求數（照最壞記帳；心跳那一行照印）。"""
    rows = list(rows)
    settled = _settled_ids(rows)
    return sum(1 for r in rows if r.get("result") == "reserved" and str(r.get("call_id")) not in settled)


def read_shadow_posts(scout_dir: Path | None = None) -> tuple[list[dict[str, Any]], int]:
    """影子貼文（發現地圖 `shadow` 區讀）。"""
    return _read_jsonl((scout_dir or SCOUT_DIR) / "shadow_posts.jsonl")


def _load_state(scout_dir: Path) -> dict[str, Any]:
    path = scout_dir / "state.json"
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _save_state(scout_dir: Path, state: Mapping[str, Any]) -> None:
    scout_dir.mkdir(parents=True, exist_ok=True)
    tmp = scout_dir / "state.json.tmp"
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(scout_dir / "state.json")


# ---------------------------------------------------------------- 一次呼叫：先擋、再送、一定記帳


def _default_client() -> Any:
    """真的傳輸層。先把 repo 的 `.env` 載進這個行程的環境（與 harvest 同一個做法：無人值守的行程不靠父 shell 注入；
    已經在環境裡的不覆蓋）——token 仍只經 `fetchers.x_api.bearer_token()` 從環境變數讀。關著、乾跑、被上限擋下都走不到這裡。"""
    try:
        from dotenv import load_dotenv
    except ImportError:
        pass
    else:
        load_dotenv(ROOT / ".env", override=False)
    from fetchers import x_api

    return x_api


@dataclass
class Session:
    cfg: Mapping[str, Any]
    scout_dir: Path = SCOUT_DIR
    client: Any = None
    confirm_unverified: bool = False
    now: Callable[[], datetime] = field(default=lambda: datetime.now(timezone.utc))
    #: 每次送之前等一下（全歷史搜尋限 1 次／秒；docs.x.com rate limits）。測試注入不等的。
    sleep: Callable[[float], None] = field(default=time.sleep)

    def api(self) -> Any:
        """真的傳輸層只在第一次要送的時候才拿（關著、乾跑、被上限擋下都碰不到它）。"""
        if self.client is None:
            self.client = _default_client()
        return self.client

    @property
    def runs_path(self) -> Path:
        return self.scout_dir / "runs.jsonl"

    def rows(self) -> list[dict[str, Any]]:
        return _read_jsonl(self.runs_path)[0]

    def price(self, key: str) -> float:
        return float(self.cfg["unit_prices"][key])

    @contextmanager
    def ledger_lock(self) -> Iterator[None]:
        """跨行程的帳鎖（O_EXCL 鎖檔；R2 F5）：查上限＋記預扣、記結果都在鎖裡——兩個行程不會同時通過同一個上限。
        只鎖幾毫秒；鎖檔超過 `LOCK_STALE_SECONDS` 秒＝持有的行程在那幾毫秒裡被砍，拿掉再拿（預扣已在帳上，花費不會少記）。"""
        path = self.scout_dir / ".runs.lock"
        path.parent.mkdir(parents=True, exist_ok=True)
        deadline = time.monotonic() + LOCK_WAIT_SECONDS
        while True:
            try:
                fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except (FileExistsError, PermissionError):
                # Windows：鎖檔正在被刪（delete pending）時再建會丟 PermissionError——當成「還有人拿著」等一下（R2 覆核 N2）
                try:
                    age = time.time() - path.stat().st_mtime
                except (FileNotFoundError, PermissionError):
                    if time.monotonic() > deadline:
                        raise LedgerBusy(f"花費帳的鎖檔拿不到（{path.name}）——不送；稍後再來") from None
                    time.sleep(0.05)
                    continue
                if age > LOCK_STALE_SECONDS:
                    path.unlink(missing_ok=True)
                    continue
                if time.monotonic() > deadline:
                    raise LedgerBusy(f"花費帳被另一個行程鎖著（{path.name}）——不送；它跑完再來") from None
                time.sleep(0.05)
                continue
            os.write(fd, f"{os.getpid()}\n".encode("ascii"))
            os.close(fd)
            break
        try:
            yield
        finally:
            path.unlink(missing_ok=True)

    def call(self, *, route: str, endpoint: str, worst: float, send: Callable[[], dict[str, Any]],
             cost: Callable[[dict[str, Any]], float], returned: Callable[[dict[str, Any]], dict[str, Any]],
             meta: Mapping[str, Any]) -> dict[str, Any]:
        """先擋、再預扣、再送、最後記結果。
        0. 無人值守的身分送每週那一步以外的路 → 不送、不佔位、不記帳（`UnattendedRefused`；每一條付費的路都經過這裡，
           所以不管從哪個入口進來都擋得到）。
        1. 單價沒核又沒帶旗標 → 不送。
        2. 鎖裡：帳有讀不懂的行 → 不送（上限算不準；R2 F2）；該桶已花（含沒記到結果的預扣）＋最壞 > 上限 → 記 `budget_exhausted`、不送；
           否則先記一列 `reserved`（最壞花費）。
        3. 送。結果（成功的實際花費／出錯照最壞）記一列，同一個 `call_id`；任何例外（含 Ctrl-C）都照最壞記了再丟出去；
           行程在送出後被砍就只剩預扣那一列——照最壞算（R2 F1）。"""
        _check_route_owner(route)
        if not self.cfg["unit_prices_verified"] and not self.confirm_unverified:
            raise PricesUnverified("單價還沒用電表核過（x_scout.unit_prices_verified=false）——要送請帶 --confirm-unverified-prices")
        bucket = ROUTE_BUCKET[route]
        cap = float(self.cfg[f"{bucket}_cap_usd"])
        at = self.now().astimezone(timezone.utc).isoformat()
        base = {"at": at, "route": route, "endpoint": endpoint, "bucket": bucket, "worst_usd": round(worst, 6),
                "call_id": secrets.token_hex(8), **meta}
        with self.ledger_lock():
            rows, bad = _read_jsonl(self.runs_path)
            if bad:
                raise LedgerUnreadable(f"花費帳有 {bad} 行讀不懂——上限算不準，不送（照 OPERATIONS「找帳號怎麼跑」修好帳再跑）")
            if route == "weekly" and endpoint == "user_posts":
                if len(_weekly_reservations(rows, self.now())) >= _weekly_limit(self.cfg):
                    raise WeeklyPagesExhausted("本週影子試收頁數已用完，保留續讀位置")
            used = spent(rows, bucket, now=self.now())
            if used + worst > cap + _EPS:
                _append(self.runs_path, {**base, "result": "budget_exhausted", "cost_usd": 0.0,
                                         "spent_before_usd": used, "cap_usd": cap})
                raise BudgetExhausted(bucket, used, worst, cap)
            self._require_credential()
            _append(self.runs_path, {**base, "result": "reserved", "cost_usd": round(worst, 6)})
        from fetchers.x_api import XApiError

        self.sleep(PACE_SECONDS)
        try:
            result = send()
            outcome = {"result": "ok", "returned": returned(result), "cost_usd": round(cost(result), 6)}
        except XApiError as exc:
            self._settle(base, {"result": "error", "error": str(exc), "cost_usd": round(worst, 6)})
            raise
        except BaseException as exc:
            # 例外訊息可能帶回應內容，只記型別
            self._settle(base, {"result": "error", "error": f"unhandled:{type(exc).__name__}", "cost_usd": round(worst, 6)})
            raise
        self._settle(base, outcome)
        return result

    def _require_credential(self) -> None:
        """佔位之前確認憑證在；不在就不佔位、不送——否則那一次會被照最壞記成花掉了，上限被沒發生的花費一筆一筆吃掉。
        只問「在不在」，拿到的值不留、不印；假的傳輸層沒有這一支就當作在。"""
        probe = getattr(self.api(), "bearer_token", None)
        if not callable(probe):
            return
        from fetchers.x_api import XApiError

        try:
            probe()
        except XApiError as exc:
            raise CredentialMissing(f"X API 憑證讀不到（{exc}）——沒有送、沒有記帳") from None

    def _settle(self, base: Mapping[str, Any], outcome: Mapping[str, Any]) -> None:
        """記結果那一列。鎖拿不到就留著預扣（照最壞算，只會多記）並說一聲，不帶走已經拿到的結果。"""
        try:
            with self.ledger_lock():
                _append(self.runs_path, {**base, **outcome})
        except (LedgerBusy, OSError) as exc:            # OSError：Windows 的鎖檔競態、磁碟滿（R2 覆核 N2）——不蓋掉已拿到的結果
            print(f"⚠ 結果沒記上（{type(exc).__name__}）：{base.get('call_id')} 照預扣的最壞花費算", file=sys.stderr)


# ---------------------------------------------------------------- 事件與查詢字


def scout_events(inputs: Any) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """倒著找的事件：已入圖的線索（`status=applied`）× 它對到的每一層、判過觸及的等待 × 它盯的那一層；由新到舊。
    一手發布日只從文件本身來（與發現地圖同一支：`trace_original_date`、SourceDoc 的 `published_at`、判觸及那則線索的 `published_at`）；
    讀不到日期或對不到層的照原因計數、不靜默丟（INV-3）。"""
    from engine_b import discovery_map as dm

    skipped: Counter[str] = Counter()
    events: list[dict[str, Any]] = []
    for lead_id, lead in sorted(inputs.leads.items()):
        if lead.get("status") != "applied":
            continue
        _doc, primary, _from = dm._route1_primary(lead.get("refs") or {}, inputs)  # noqa: SLF001 — 同一套日期規則，不另寫一份
        if not primary:
            days, undated = dm.research_action_days(lead.get("refs") or {}, inputs)
            # 入圖包裡文件日期不一（或有的沒日期）＝哪一份是一手要人判，和「完全讀不到」分開計（L12）
            skipped["admitted_lead_primary_date_ambiguous" if len(days) > 1 or (days and undated)
                    else "admitted_lead_no_primary_date"] += 1
            continue
        nodes = inputs.layers_of({**lead, "lead_id": lead_id}).nodes     # 與發現地圖同一支對照（build 也這樣帶）
        if not nodes:
            skipped["admitted_lead_no_layer"] += 1
            continue
        companies = sorted({str(c) for c in (lead.get("entities") or {}).get("company_ids") or () if str(c).startswith("co:")})
        for node in nodes:
            events.append({"event_id": f"lead:{lead_id}#{node}", "kind": "admitted_lead", "source_id": lead_id,
                           "node": str(node), "company_ids": companies, "primary_published_at": primary})
    for watch in inputs.watches:
        touched = [(home, entry) for home, entry in dm.touch_entries(watch) if entry.get("touches") == "yes"]
        if not touched:
            continue
        days = sorted(day for day in (dm._day((inputs.leads.get(str(entry.get("lead_id") or "")) or {}).get("published_at"))  # noqa: SLF001
                                      for home, entry in touched if home != "poll_hits") if day)
        if not days:
            skipped["touched_watch_no_primary_date"] += 1
            continue
        if not watch.get("node"):
            skipped["touched_watch_no_layer"] += 1
            continue
        companies = sorted({str(c) for c in watch.get("entities") or () if str(c).startswith("co:")})
        events.append({"event_id": f"watch:{watch.get('watch_id')}", "kind": "touched_watch",
                       "source_id": str(watch.get("watch_id")), "node": str(watch["node"]), "company_ids": companies,
                       "primary_published_at": days[0]})
    events.sort(key=lambda e: (e["primary_published_at"], e["event_id"]), reverse=True)
    return events, dict(sorted(skipped.items()))


@dataclass(frozen=True)
class Vocab:
    """查詢字的原料：節點英文名、中文標籤、公司寫法（名冊）。"""
    node_names: Mapping[str, str]
    zh_labels: Mapping[str, str]
    company_forms: Callable[[str], Sequence[str]]


def load_vocab(node_names: Mapping[str, str] | None) -> Vocab:
    from identity.registry import get_registry
    from query.bottleneck import company_name_forms

    try:
        labels = json.loads(NODE_LABELS_ZH.read_text(encoding="utf-8")).get("labels") or {}
    except (OSError, ValueError):
        labels = {}
    registry = get_registry()

    def forms(company_id: str) -> Sequence[str]:
        company = registry.company(company_id)
        return company_name_forms(company) if company else ()

    return Vocab(node_names=dict(node_names or {}), zh_labels=dict(labels), company_forms=forms)


def _term(text: str) -> str:
    cleaned = str(text).replace('"', " ").strip()
    return f'"{cleaned}"' if re.search(r"[^A-Za-z0-9_]", cleaned) else cleaned


def _or(terms: Sequence[str]) -> str:
    unique = list(dict.fromkeys(t for t in (str(x).replace('"', " ").strip() for x in terms) if len(t) >= 2))
    if not unique:
        return ""
    body = " OR ".join(_term(t) for t in unique)
    return f"({body})" if len(unique) > 1 else body


_PAREN = re.compile(r"\s*[（(]([^（）()]*)[）)]")


def layer_terms(name: str | None) -> list[str]:
    """一層的字：去掉括號的本名＋括號裡的短寫法（不含空白、最多 10 字；「AOI / AVI」拆成兩個）。
    9D.4 乾跑看到節點名像「Indium Phosphide (InP) epitaxial wafer (laser and photodetector epi)」——整串當精確片語
    幾乎沒有人照打，計數 0 會被誤記成「沒有人先講」。"""
    text = str(name or "").strip()
    if not text:
        return []
    base = re.sub(r"\s+", " ", _PAREN.sub("", text)).strip()
    shorts = [part.strip() for inner in _PAREN.findall(text) for part in re.split(r"[/,、，]", inner)]
    return list(dict.fromkeys(t for t in (base, *shorts) if t and (t == base or (len(t) <= 10 and " " not in t))))


def event_query(event: Mapping[str, Any], vocab: Vocab) -> str | None:
    """機械產生（plan：那一層的英文節點名＋中文標籤＋事件具名公司的名冊寫法最多 3 個）：(層) (公司) -is:retweet。
    層的字一個都沒有就回 None（不拿公司名單獨去搜——那會撈到公司的每一件事）。"""
    node = str(event["node"])
    layer = _or([*layer_terms(vocab.node_names.get(node)), *layer_terms(vocab.zh_labels.get(node))])
    if not layer:
        return None
    forms: list[str] = []
    for company_id in event.get("company_ids") or ():
        for form in sorted(vocab.company_forms(company_id), key=lambda f: (len(f), f)):
            if form not in forms:
                forms.append(form)
                break                                 # 每家公司取最短的那一個寫法
        if len(forms) >= MAX_COMPANY_FORMS:
            break
    company = _or(forms)
    return " ".join(part for part in (layer, company, "-is:retweet") if part)


def event_window(primary: str, days: int) -> tuple[str, str]:
    """一手發布日前 `days` 天的 00:00 到前 1 天的 23:59:59（UTC）——不含一手發布當天。"""
    day = date.fromisoformat(primary[:10])
    return (f"{(day - timedelta(days=days)).isoformat()}T00:00:00Z", f"{(day - timedelta(days=1)).isoformat()}T23:59:59Z")


def counts_pages(days: int) -> int:
    from fetchers.x_api import COUNTS_DAYS_PER_PAGE

    return max(1, math.ceil(days / COUNTS_DAYS_PER_PAGE))


def _done_keys(rows: Iterable[Mapping[str, Any]]) -> set[tuple[str, str, str]]:
    """已經查完的（查詢字雜湊, 起, 訖）：計數 0（而且沒有翻頁截斷）、或讀過那一頁。不重複付錢。"""
    done: set[tuple[str, str, str]] = set()
    for row in rows:
        if row.get("result") != "ok":
            continue
        key = (str(row.get("query_hash")), *[str(x) for x in (row.get("window") or ("", ""))])
        returned = row.get("returned") or {}
        if row.get("endpoint") == "search_all":
            done.add(key)
        elif (row.get("endpoint") == "counts_all" and int(returned.get("total") or 0) == 0
              and not returned.get("truncated")):
            done.add(key)
    return done


def _candidate_id(route: str, event_id: str | None, post_id: str | None, handle: str | None) -> str:
    raw = "|".join(str(x or "") for x in (route, event_id, post_id, handle))
    return "cand_" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]


def _known_candidates(session: Session) -> set[str]:
    return {str(c.get("candidate_id")) for c in _read_jsonl(session.scout_dir / "candidates.jsonl")[0]}


def _add_candidate(session: Session, known: set[str], row: Mapping[str, Any], counts: Counter[str]) -> None:
    """同一個 `candidate_id` 只寫一次（重跑不灌提名單；R2 F6）。"""
    if row["candidate_id"] in known:
        counts["hits_already_known"] += 1
        return
    known.add(str(row["candidate_id"]))
    _append(session.scout_dir / "candidates.jsonl", row)
    counts["hits"] += 1


def _days_early(primary: str | None, post_at: Any) -> int | None:
    try:
        post = datetime.fromisoformat(str(post_at).replace("Z", "+00:00")).date()
        return (date.fromisoformat(str(primary)[:10]) - post).days
    except (TypeError, ValueError):
        return None


def _search(session: Session, *, route: str, query: str, start: str, end: str, meta: Mapping[str, Any]) -> dict[str, Any] | None:
    """先計數、大於 0 才讀一頁。回 None＝沒有人講（計數那一列就是紀錄）。
    計數翻頁被截斷時 0 不算數（沒數完 ≠ 沒人講；R2 F4）——照樣讀一頁，讀到的那一頁才是答案。"""
    days = (date.fromisoformat(end[:10]) - date.fromisoformat(start[:10])).days + 1
    pages = counts_pages(days)
    qh = query_hash(query)
    common = {"query": query, "query_hash": qh, "window": [start, end], **meta}
    counted = session.call(
        route=route, endpoint="counts_all", worst=pages * session.price("counts_request"),
        send=lambda: session.api().count_all(query, start_time=start, end_time=end, max_pages=pages),
        cost=lambda r: int(r.get("requests") or 0) * session.price("counts_request"),
        returned=lambda r: {"total": int(r.get("total") or 0), "requests": int(r.get("requests") or 0),
                            "truncated": bool(r.get("truncated"))},
        meta=common)
    if int(counted.get("total") or 0) == 0 and not counted.get("truncated"):
        return None
    size = int(session.cfg["max_posts_per_query"])
    return session.call(
        route=route, endpoint="search_all",
        worst=size * session.price("post_read") + size * session.price("user_read"),
        send=lambda: session.api().search_all(query, start_time=start, end_time=end, max_results=size),
        cost=lambda r: (int(r.get("posts_returned") or 0) * session.price("post_read")
                        + int(r.get("users_returned") or 0) * session.price("user_read")),
        returned=lambda r: {"posts": int(r.get("posts_returned") or 0), "users": int(r.get("users_returned") or 0)},
        meta=common)


def load_plan(path: Path | str) -> list[dict[str, Any]]:
    """互動 session 給的清單（9D.10：機械產生的字太寬或太窄時，由讀過那件事的人換成更準的技術字眼）。
    JSON list，每列 `{"event_id": …, "query": …（省略＝照機械的）, "note": …（省略可）}`；形狀不對一律 ValueError。"""
    rows = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(rows, list) or not all(
            isinstance(r, dict) and isinstance(r.get("event_id"), str) and r["event_id"].strip()
            and (r.get("query") is None or (isinstance(r["query"], str) and r["query"].strip())) for r in rows):
        raise ValueError("清單必須是 list，每列有 event_id（字串），query 省略或是非空字串")
    return rows


def backfill(session: Session, events: Sequence[Mapping[str, Any]], vocab: Vocab, *, route: str = "backfill",
             dry_run: bool = False, limit: int | None = None, own: set[str] | None = None,
             plan: Sequence[Mapping[str, Any]] | None = None) -> dict[str, Any]:
    """倒著找。到上限（`BudgetExhausted`）往上丟，呼叫端印「停下等你」。
    給了 `plan` 就只搜清單上的事件、照清單的順序；清單寫了 `query` 的用它（機械產生的那一串照記在帳上 `query_mechanical`），
    清單上有而事件表沒有的計數、不靜默丟。"""
    own = own or set()
    window_days = int(session.cfg["window_days_before_primary"])
    done = _done_keys(session.rows())
    counts: Counter[str] = Counter()
    planned: list[dict[str, Any]] = []
    sent = 0
    known = _known_candidates(session)
    if plan is None:
        ordered: list[tuple[Mapping[str, Any], str | None]] = [(event, None) for event in events]
    else:
        by_id = {str(event["event_id"]): event for event in events}
        ordered = []
        for row in plan:
            event = by_id.get(str(row.get("event_id")))
            if event is None:
                counts["plan_event_unknown"] += 1
                continue
            words = str(row.get("query") or "").strip()
            ordered.append((event, (words if "-is:retweet" in words else f"{words} -is:retweet") if words else None))
    for event, override in ordered:
        mechanical = event_query(event, vocab)
        query = override or mechanical
        if query is None:
            counts["no_query_terms"] += 1
            continue
        meta: dict[str, Any] = {"event_id": event["event_id"]}
        if override and override != mechanical:
            meta["query_mechanical"] = mechanical       # 換過的字：原本機械產生的那一串照記（plan §1 9D.10 第 2 點）
            counts["query_overridden"] += 1
        try:
            check_query(query, session.cfg)
        except QueryRefused:
            counts["query_refused"] += 1
            continue
        start, end = event_window(str(event["primary_published_at"]), window_days)
        if (query_hash(query), start, end) in done:
            counts["already_searched"] += 1
            continue
        if limit is not None and sent >= limit:
            counts["over_limit"] += 1
            continue
        sent += 1
        if dry_run:
            planned.append({"event_id": event["event_id"], "primary_published_at": event["primary_published_at"],
                            "query": query, "window": [start, end]})
            continue
        found = _search(session, route=route, query=query, start=start, end=end, meta=meta)
        done.add((query_hash(query), start, end))
        if found is None:
            counts["no_one_earlier"] += 1
            continue
        counts["searched"] += 1
        for post in found.get("posts") or ():
            handle = str(post.get("username") or "").lower() or None
            _add_candidate(session, known, {
                "candidate_id": _candidate_id(route, str(event["event_id"]), post.get("id"), handle),
                "route": route, "event_id": event["event_id"], "node": event["node"],
                "primary_published_at": event["primary_published_at"], "query_hash": query_hash(query),
                "handle": handle, "post_id": post.get("id"), "post_published_at": post.get("created_at"),
                "text": post.get("text"), "days_early": _days_early(str(event["primary_published_at"]), post.get("created_at")),
                "own_account": bool(handle and handle in own), "found_at": session.now().astimezone(timezone.utc).isoformat()},
                counts)
    return {"counts": dict(sorted(counts.items())), "planned": planned}


def gap(session: Session, *, dry_run: bool = False, own: set[str] | None = None) -> dict[str, Any]:
    """從缺口找：`gap_queries` 每一組字搜近 90 個整天（UTC，到昨天 23:59:59）。
    窗口取整天，同一天重跑得到同一個窗口 → 由帳去重、不重複付錢（R2 F6）。"""
    own = own or set()
    today = session.now().astimezone(timezone.utc).date()
    start = f"{(today - timedelta(days=GAP_WINDOW_DAYS)).isoformat()}T00:00:00Z"
    end = f"{(today - timedelta(days=1)).isoformat()}T23:59:59Z"
    done = _done_keys(_read_jsonl(session.scout_dir / "runs.jsonl")[0])
    known = _known_candidates(session)
    counts: Counter[str] = Counter()
    planned: list[dict[str, Any]] = []
    for words in session.cfg["gap_queries"]:
        query = words if "-is:retweet" in words else f"{words} -is:retweet"
        try:
            check_query(query, session.cfg)
        except QueryRefused:
            counts["query_refused"] += 1
            continue
        if (query_hash(query), start, end) in done:
            counts["already_searched"] += 1
            continue
        if dry_run:
            planned.append({"query": query, "window": [start, end]})
            continue
        found = _search(session, route="gap", query=query, start=start, end=end, meta={"gap_words": words})
        if found is None:
            counts["no_one"] += 1
            continue
        counts["searched"] += 1
        for post in found.get("posts") or ():
            handle = str(post.get("username") or "").lower() or None
            text = str(post.get("text") or "")
            _add_candidate(session, known, {
                "candidate_id": _candidate_id("gap", words, post.get("id"), handle), "route": "gap", "event_id": None,
                "gap_words": words, "query_hash": query_hash(query), "handle": handle, "post_id": post.get("id"),
                "post_published_at": post.get("created_at"), "text": text, "days_early": None,
                "has_checkable": bool(_CHECKABLE.search(text)), "own_account": bool(handle and handle in own),
                "found_at": session.now().astimezone(timezone.utc).isoformat()}, counts)
    return {"counts": dict(sorted(counts.items())), "planned": planned}


def _user_id(session: Session, handle: str, *, route: str) -> str:
    state = _load_state(session.scout_dir)
    cached = (state.get("user_ids") or {}).get(handle)
    if cached:
        return str(cached)
    from fetchers.x_api import SCOUT_USER_AGENT

    user_id = session.call(
        route=route, endpoint="user_lookup", worst=session.price("user_read"),
        send=lambda: {"id": session.api().get_user_id(handle, user_agent=SCOUT_USER_AGENT)},
        cost=lambda _r: session.price("user_read"), returned=lambda _r: {"users": 1},
        meta={"handle": handle})["id"]
    state = _load_state(session.scout_dir)
    state.setdefault("user_ids", {})[handle] = str(user_id)
    _save_state(session.scout_dir, state)
    return str(user_id)


def trail(session: Session, handle: str, *, max_posts: int | None = None, own: set[str] | None = None) -> dict[str, Any]:
    """順藤摸瓜：`handle` 最近一頁貼文引用了誰的貼文、回覆了誰——每一個對象記一列候選。"""
    own = own or set()
    handle = handle.lstrip("@").lower()
    if not _HANDLE.fullmatch(handle):
        raise QueryRefused("帳號名不像 X 帳號")
    size = max(5, min(100, int(max_posts or session.cfg["max_posts_per_query"])))
    user_id = _user_id(session, handle, route="trail")
    # 最壞：一則貼文可以同時是回覆又引用 → 被引用的最多 2n 則；作者＝被引用的作者（≤2n）＋回覆對象（≤n）＝3n 位
    page = session.call(
        route="trail", endpoint="user_posts_with_references",
        worst=3 * size * session.price("post_read") + 3 * size * session.price("user_read"),
        send=lambda: session.api().get_user_posts_with_references(user_id, max_results=size),
        cost=lambda r: ((int(r.get("posts_returned") or 0) + int(r.get("referenced_returned") or 0)) * session.price("post_read")
                        + int(r.get("users_returned") or 0) * session.price("user_read")),
        returned=lambda r: {"posts": int(r.get("posts_returned") or 0), "referenced": int(r.get("referenced_returned") or 0),
                            "users": int(r.get("users_returned") or 0)},
        meta={"handle": handle})
    users = page.get("users") or {}
    refs = {str(p.get("id")): p for p in page.get("referenced") or ()}
    counts: Counter[str] = Counter()
    known = _known_candidates(session)
    found_at = session.now().astimezone(timezone.utc).isoformat()
    for post in page.get("posts") or ():
        for ref in post.get("referenced") or ():
            if ref.get("type") not in ("quoted", "replied_to"):
                continue
            target = refs.get(str(ref.get("id"))) or {}
            who = str(users.get(str(target.get("author_id") or "")) or "").lower() or None
            if who == handle:
                continue
            counts[str(ref.get("type"))] += 1
            _add_candidate(session, known, {
                "candidate_id": _candidate_id("trail", handle, ref.get("id"), who), "route": "trail", "event_id": None,
                "via": handle, "relation": ref.get("type"), "handle": who, "post_id": ref.get("id"),
                "post_published_at": target.get("created_at"), "text": target.get("text"), "days_early": None,
                "own_account": bool(who and who in own), "found_at": found_at}, counts)
    return {"counts": dict(sorted(counts.items()))}


def _stop_reason(exc: ScoutStop) -> str:
    if isinstance(exc, UnattendedRefused):
        return "無人值守的身分不得做這件事"
    if isinstance(exc, (BudgetExhausted, WeeklyPagesExhausted)):
        return "已達上限"
    if isinstance(exc, LedgerUnreadable):
        return "花費帳有讀不懂的行"
    if isinstance(exc, LedgerBusy):
        return "花費帳被另一個行程鎖著"
    if isinstance(exc, CredentialMissing):
        return "憑證讀不到"
    return "單價還沒用電表核過"


def _weekly_limit(cfg):
    return min(SHADOW_WEEKLY_LIMIT, len(set(cfg["shadow_accounts"])) * SHADOW_MAX_PAGES)


def _weekly_reservations(rows, now):
    """一次預扣就是一次讀頁機會。當週重跑、失敗和只有預扣的請求均佔用頁數。"""
    local = timezone(timedelta(hours=8))
    week = now.astimezone(local).isocalendar()[:2]
    used = []
    for row in rows:
        if row.get("route") != "weekly" or row.get("endpoint") != "user_posts" or row.get("result") != "reserved":
            continue
        try:
            stamp = datetime.fromisoformat(row["at"])
            if not stamp.tzinfo:
                raise ValueError
            if stamp.astimezone(local).isocalendar()[:2] == week:
                used.append(row["handle"])
        except (KeyError, ValueError, TypeError, OverflowError) as exc:
            raise LedgerUnreadable("試收預扣的週次或帳號未核，不再送請求") from exc
    return used


@dataclass
class _ShadowRead:
    handle: str
    catching_up: bool
    pending: str
    got: int = 0
    repeat: int = 0
    tokens: set[str] = field(default_factory=set)
    stalled: bool = False

    def checkpoint(self):
        return dict(catching_up=self.catching_up, pending=self.pending, got=self.got,
                    repeat=self.repeat, stalled=self.stalled)

    def line(self):
        label = f"影子試用 {self.handle}：新貼文 {self.got} 則"
        if self.stalled:
            label = f"⚠ {label}，分頁未前進，保留進度" + ("，本週尚未查新" if self.catching_up else "")
        elif self.pending == "續讀":
            label = f"⚠ {label}，還有更早的沒抓完，保留進度" + ("，本週尚未查新" if self.catching_up else "")
        elif self.pending:
            label = f"⚠ 影子試用 {self.handle}：本週尚未查新，已補讀 {self.got} 則"
        return label + (f"（之前抓過的 {self.repeat} 則不重寫）" if self.repeat else "")


def _newest_id(ids: Iterable[str | None]) -> str | None:
    real = [str(x) for x in ids if x]
    return max(real, key=lambda x: (len(x), x)) if real else None


def _shadow_page(session: Session, progress: _ShadowRead, have: set, *, today: date) -> None:
    """一頁只推進一次。換週續讀到尾頁後，另用新游標查新，不把續讀完成視為查新。"""
    handle = progress.handle
    from fetchers.x_api import SCOUT_USER_AGENT, XApiError

    user_id = _user_id(session, handle, route="weekly")
    size = int(session.cfg["max_posts_per_query"])
    state = _load_state(session.scout_dir)
    resume = (state.get("shadow_resume") or {}).get(handle) or {}
    if resume:
        since_id, start = resume.get("since_id"), resume.get("start_time")
        token, newest = resume.get("pagination_token"), resume.get("newest_id")
    else:
        since_id = (state.get("since_ids") or {}).get(handle)
        start = None if since_id else f"{(today - timedelta(days=7)).isoformat()}T00:00:00Z"
        token, newest = None, None
    try:
        page = session.call(
            route="weekly", endpoint="user_posts", worst=size * session.price("post_read"),
            send=lambda t=token: session.api().get_user_posts_page(
                user_id, since_id=since_id, start_time=start, pagination_token=t,
                max_results=size, user_agent=SCOUT_USER_AGENT),
            cost=lambda r: len(r.get("posts") or ()) * session.price("post_read"),
            returned=lambda r: {"posts": len(r.get("posts") or ()), "next_token": bool(r.get("next_token"))},
            meta={"handle": handle, "resumed": bool(token)})
    except XApiError as exc:
        # 暫時故障保留斷點。只有分頁參數遭拒才放棄 token，仍從原 since_id 或首次起點補。
        if token and str(exc) == "http_400":
            state = _load_state(session.scout_dir)
            if since_id:
                state["shadow_resume"].pop(handle, None)
            else:
                state.setdefault("shadow_resume", {})[handle] = dict(
                    since_id=None, start_time=start, pagination_token=None, newest_id=None)
            _save_state(session.scout_dir, state)
        raise
    posts = list(page.get("posts") or ())
    fetched_at = session.now().astimezone(timezone.utc).isoformat()
    for post in posts:
        key = (handle, str(post.get("id")))
        if key in have:
            progress.repeat += 1
            continue
        have.add(key)
        _append(session.scout_dir / "shadow_posts.jsonl", {
            "handle": handle, "post_id": post.get("id"), "published_at": post.get("created_at"),
            "text": post.get("text"), "fetched_at": fetched_at})
        progress.got += 1
    newest = _newest_id([newest, *(p.get("id") for p in posts)])
    if token:
        progress.tokens.add(token)
    token = page.get("next_token")
    state = _load_state(session.scout_dir)
    if token:
        state.setdefault("shadow_resume", {})[handle] = {
            "since_id": since_id, "start_time": start, "pagination_token": token, "newest_id": newest}
        progress.stalled = token in progress.tokens
        progress.pending = "" if progress.stalled else "續讀"
    else:
        (state.get("shadow_resume") or {}).pop(handle, None)
        if newest:
            state.setdefault("since_ids", {})[handle] = newest
        progress.pending = "查新" if progress.catching_up else ""
        progress.catching_up = False
        progress.tokens.clear()
    # 同一份狀態原子換版，斷點和查新進度不分開記。預算仍只認預扣帳。
    state["shadow_run"]["accounts"][handle] = progress.checkpoint()
    _save_state(session.scout_dir, state)


def weekly(session: Session, *, today: date) -> tuple[int, list[str]]:
    """daily ①a：只拉影子帳號的新貼文。(exit code, 要印的行)。
    關著／不是那一天／單價沒核過／這週跑過：只印原因、exit 0、**不送任何請求**。

    ⚠ 2026-12-13 起這一步不搜尋、不計數：原本順便「對上次之後新證實的事件倒著找」，用的是機械組的搜尋字，
    第一輪回推已知那種字搜不到東西（plan §0.6 第 34、45 條），使用者同意關掉。倒著找要跑就手動 `backfill --plan`。"""
    cfg = session.cfg
    if not cfg["enabled"]:
        return 0, ["找帳號每週那一步：關著（x_scout.enabled=false）——沒有送任何請求"]
    if today.isoweekday() != int(cfg["weekly_weekday"]):
        return 0, [f"找帳號每週那一步：今天不是設定的那一天（ISO 星期 {cfg['weekly_weekday']}）——沒有送任何請求"]
    if not cfg["unit_prices_verified"]:
        return 0, ["找帳號每週那一步：單價還沒用電表核過（9D.10）——無人值守不送"]
    try:
        _check_route_owner("weekly")
    except UnattendedRefused as exc:
        return 0, [f"⚠ {exc}"]
    state = _load_state(session.scout_dir)
    resumes = state.get("shadow_resume") or {}
    run = state.get("shadow_run") or {}
    prior = run["accounts"] if run.get("date") == today.isoformat() else {}
    accounts = [_ShadowRead(h, **prior[h]) if h in prior else
                _ShadowRead(h, h in resumes, "續讀" if h in resumes else "查新")
                for h in dict.fromkeys(cfg["shadow_accounts"])]
    if state.get("last_weekly") == today.isoformat():
        unfinished = [a.line() for a in accounts if a.pending or a.stalled] if prior else []
        return 0, [f"找帳號每週那一步：今天（{today.isoformat()}）已經跑過", *unfinished]
    # 尚未有成功頁也記得這週從哪裡開始。失敗後保留的首次起點不等於上週沒翻完。
    if accounts:
        # 先為全部首次試收戶保留最早起點。第一戶中斷也不能讓後面各戶整週消失。
        for acc in accounts:
            if acc.handle not in resumes and not (state.get("since_ids") or {}).get(acc.handle):
                state.setdefault("shadow_resume", {})[acc.handle] = dict(
                    since_id=None, start_time=f"{(today - timedelta(days=7)).isoformat()}T00:00:00Z",
                    pagination_token=None, newest_id=None)
        state["shadow_run"] = dict(date=today.isoformat(), accounts={a.handle: a.checkpoint() for a in accounts})
        _save_state(session.scout_dir, state)
    try:
        reservations = _weekly_reservations(session.rows(), session.now())
        used = Counter(reservations)
        left = _weekly_limit(cfg) - len(reservations)
        have = {(str(p.get("handle")), str(p.get("post_id"))) for p in read_shadow_posts(session.scout_dir)[0]}
        # 失敗也用掉一次輪次。排序、限額均取自相同預扣，不用「最後成功」猜。
        last = reservations[-1] if reservations else None
        # 首輪保留各帳原有額度。再分配時一帳一頁，每次只續讀還沒讀完或尚未查新的帳號。
        for acc in accounts:
            for _ in range(min(left, SHADOW_MAX_PAGES - used[acc.handle])):
                if not acc.pending:
                    break
                _shadow_page(session, acc, have, today=today)
                left -= 1
                last = acc.handle
        start = next((i + 1 for i, acc in enumerate(accounts) if acc.handle == last), 0)
        rotation = accounts[start:] + accounts[:start]
        while left > 0 and any(acc.pending for acc in accounts):
            for acc in rotation:
                if left and acc.pending:
                    _shadow_page(session, acc, have, today=today)
                    left -= 1
    except ScoutStop as exc:
        return 0, [acc.line() for acc in accounts if acc.got or acc.repeat] + [f"⚠ {_stop_reason(exc)}、停下等你：{exc}"]
    lines = [acc.line() for acc in accounts]
    state = _load_state(session.scout_dir)
    state["last_weekly"] = today.isoformat()
    _save_state(session.scout_dir, state)
    return 0, lines


def _load_map_inputs() -> Any:
    from engine_b import discovery_map as dm

    return dm.load_inputs()


# ---------------------------------------------------------------- 提名單


def nominations(candidates: Sequence[Mapping[str, Any]], judgments: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """判讀為 yes 的命中照帳號列。沒判過的只計數；段內照帳號字母序（沒有分數、不照件數排）。"""
    latest = _latest_marks(judgments)
    by_handle: dict[str, dict[str, Any]] = {}
    unjudged = judged_no_handle = 0
    seen: set[str] = set()
    for cand in candidates:
        cid = str(cand.get("candidate_id"))
        if cid in seen:                                # 同一筆寫了兩次（舊帳）只算一次（R2 F6）
            continue
        seen.add(cid)
        mark = latest.get(cid)
        if mark is None:
            unjudged += 1
            continue
        handle = str(cand.get("handle") or "")
        if not handle:
            judged_no_handle += 1                      # 判過但對不到帳號：計數、不靜默丟（INV-3）
            continue
        entry = by_handle.setdefault(handle, {"handle": handle, "own_account": bool(cand.get("own_account")),
                                              "yes": [], "partial": 0, "no": 0})
        if mark == "yes":
            entry["yes"].append({"event_id": cand.get("event_id"), "days_early": cand.get("days_early"),
                                 "text": cand.get("text"), "route": cand.get("route"), "candidate_id": cid})
        else:
            entry[mark] += 1
    front, rest = [], []
    for handle in sorted(by_handle):
        entry = by_handle[handle]
        early_events = {y["event_id"] for y in entry["yes"]
                        if y["event_id"] and isinstance(y["days_early"], int) and y["days_early"] > 0}
        entry["early_events"] = len(early_events)
        (front if len(early_events) >= 2 else rest).append(entry)
    return {"front": front, "rest": rest, "unjudged": unjudged, "judged_no_handle": judged_no_handle}


def mark(scout_dir: Path, candidate_id: str, verdict: str, *, by: str, now: datetime) -> None:
    """記一筆判讀（追加不覆寫）。**只在互動 session**：把「是」改判成別的，那一則就離開「還沒有去向」的計數而不留去向——
    研究的一輪要清那一格只能走 `land`（每一種去向都帶依據）。"""
    owner = unattended_owner()
    if owner:
        raise UnattendedRefused(f"寫入身分是 {owner!r}：無人值守的排程不得改判讀——判讀只在互動 session；"
                                "要清「還沒有去向」走 nominate --land（沒有寫）")
    if verdict not in MARKS:
        raise ValueError(f"判讀只收 {'／'.join(MARKS)}")
    known = {str(c.get("candidate_id")) for c in _read_jsonl(scout_dir / "candidates.jsonl")[0]}
    if candidate_id not in known:
        raise ValueError(f"沒有這一筆候選：{candidate_id}")
    _append(scout_dir / "judgments.jsonl", {"candidate_id": candidate_id, "mark": verdict, "by": by,
                                            "at": now.astimezone(timezone.utc).isoformat()})


# ---------------------------------------------------------------- 去向：判成「是」的不能停在判讀帳


def _latest_marks(judgments: Iterable[Mapping[str, Any]]) -> dict[str, str]:
    latest: dict[str, str] = {}
    for row in judgments:
        if row.get("mark") in MARKS:
            latest[str(row.get("candidate_id"))] = str(row["mark"])
    return latest


def unlanded(scout_dir: Path | None = None) -> tuple[list[dict[str, Any]], int]:
    """(判成「是」、該記去向而還沒記的候選——照候選帳的順序, 三份帳讀不懂的行數)。
    判讀後來改成不是「是」的不算；去向以帳上有一列為準（append-only，不回頭改）。"""
    scout_dir = scout_dir or SCOUT_DIR
    cands, bad_c = _read_jsonl(scout_dir / "candidates.jsonl")
    marks, bad_j = _read_jsonl(scout_dir / "judgments.jsonl")
    lands, bad_l = _read_jsonl(scout_dir / "landings.jsonl")
    latest = _latest_marks(marks)
    done = {str(r.get("candidate_id")) for r in lands if r.get("landing") in LANDINGS}
    waiting, seen = [], set()
    for cand in cands:
        cid = str(cand.get("candidate_id"))
        if cid in seen:
            continue
        seen.add(cid)
        if latest.get(cid) == "yes" and cand.get("route") in LANDING_ROUTES and cid not in done:
            waiting.append(cand)
    return waiting, bad_c + bad_j + bad_l


def land(scout_dir: Path, candidate_id: str, landing: str, ref: str, *, by: str, now: datetime) -> None:
    """記一筆候選的去向。只收判成「是」的（還沒判或判成別的，先去判）；每一種去向都要帶依據——沒有依據的「不追」就是靜默丟。"""
    if landing not in LANDINGS:
        raise ValueError(f"去向只收 {'／'.join(LANDINGS)}")
    ref = str(ref or "").strip()
    if not ref:
        raise ValueError("去向要帶依據：lead 帶 lead id、have 帶哪一筆或怎麼查到的、skip 帶一句理由")
    if landing == "lead" and not ref.startswith("lead_"):
        raise ValueError("lead 的依據要是線索帳的 lead id（lead_…）")
    cands = {str(c.get("candidate_id")): c for c in _read_jsonl(scout_dir / "candidates.jsonl")[0]}
    if candidate_id not in cands:
        raise ValueError(f"沒有這一筆候選：{candidate_id}")
    if _latest_marks(_read_jsonl(scout_dir / "judgments.jsonl")[0]).get(candidate_id) != "yes":
        raise ValueError(f"{candidate_id} 沒有判成 yes——只有「是」的要記去向")
    _append(scout_dir / "landings.jsonl", {"candidate_id": candidate_id, "landing": landing, "ref": ref, "by": by,
                                           "at": now.astimezone(timezone.utc).isoformat()})


# 「還沒有去向」的則數住待做清單（`engine_b.todo_ledger` 的 `todo.scout_landing`，研究的一輪清——使用者 2026-12-14「go A」）；
# 12-13 深夜加在心跳這一行尾巴與短版 ④ 的那兩處同日拿掉（同一件事只印一次）。

# ---------------------------------------------------------------- 心跳那一行（零網路）


def heartbeat_line(*, scout_dir: Path | None = None, config_path: Path | None = None, now: datetime | None = None) -> str:
    """心跳段 1：「找帳號：本月 $a／15｜一次性回推 $b／10｜影子試用 N 個帳號｜上次每週那一步 MM-DD」；
    任一桶最近一次是被上限擋下就印「⚠ 已達上限、停下等你」——只看**現在還記這一桶的路**：
    一條路改記別桶之後，它在舊桶留下的那一列「被擋下」已經由那個決定解掉，再亮就是恆亮（L14）。設定讀不到就說讀不到。"""
    scout_dir = scout_dir or SCOUT_DIR
    now = now or datetime.now(timezone.utc)
    try:
        cfg = load_config(config_path)
    except (OSError, ValueError) as exc:
        return f"找帳號：**設定讀不到**（{exc}）——不會送任何請求"
    rows, bad = _read_jsonl(scout_dir / "runs.jsonl")
    state = _load_state(scout_dir)
    last_weekly = state.get("last_weekly")
    text = (f"找帳號：本月 ${spent(rows, 'monthly', now=now):.2f}／{float(cfg['monthly_cap_usd']):g}"
            f"｜一次性回推 ${spent(rows, 'one_time', now=now):.2f}／{float(cfg['one_time_cap_usd']):g}"
            f"｜影子試用 {len(cfg['shadow_accounts'])} 個帳號"
            f"｜上次每週那一步 {str(last_weekly)[5:10] if last_weekly else '還沒跑過'}")
    run = state.get("shadow_run") or {}
    if run.get("date"):
        accounts = [run["accounts"].get(h, {}) for h in dict.fromkeys(cfg["shadow_accounts"])]
        late = sum(not a or a.get("pending") == "查新" or bool(a.get("catching_up")) for a in accounts)
        more = sum(bool(a.get("stalled") or a.get("pending") == "續讀") for a in accounts)
        if late or more:
            text += f"｜{run['date'][5:10]} 試收 {late} 戶尚未查新、{more} 戶未翻完"
    if not cfg["enabled"]:
        text += "（每週那一步關著）"
    if not cfg["unit_prices_verified"]:
        text += "｜單價還沒用電表核過"
    blocked = []
    month = now.astimezone(timezone.utc).strftime("%Y-%m")
    for bucket in BUCKETS:
        # 只看有結果的列（佔位不算）；每月那一桶只看本月——上個月被擋，這個月已經重新計（R2 F8）；
        # 那一列的路現在改記別桶的不看（沒記是哪條路的舊列照算，寧可多亮）
        mine = [r for r in rows if r.get("bucket") == bucket and r.get("result") != "reserved"
                and (bucket != "monthly" or str(r.get("at") or "")[:7] == month)
                and ROUTE_BUCKET.get(str(r.get("route")), bucket) == bucket]
        if mine and mine[-1].get("result") == "budget_exhausted":
            blocked.append("一次性" if bucket == "one_time" else "每月")
    open_calls = unsettled(rows)
    if open_calls:
        text += f"｜{open_calls} 次送出後沒記到結果（照最壞記帳）"
    if bad:
        text += f"｜⚠ 帳有 {bad} 行讀不懂（讀懂之前不送）"
    if blocked:
        return f"⚠ {text}｜**已達上限、停下等你**（{'、'.join(blocked)}）"
    return text


def page_summary(*, scout_dir: Path | None = None, config_path: Path | None = None) -> dict[str, Any]:
    """成績單頁「誰在指路」要的找帳號現況（唯讀、零網路；物化時讀一次，不在 request path）：
    影子試用哪幾個帳號、每週那一步開了沒與上次哪天跑、倒著查的判讀計數。**只計數、不排名**：
    `early_twice`＝在 2 件以上不同事件早於一手的帳號（照代號字母序）。設定或帳讀不到＝`absence`，不印成 0。"""
    scout_dir = scout_dir or SCOUT_DIR
    try:
        cfg = load_config(config_path)
    except (OSError, ValueError) as exc:
        return {"absence": f"找帳號的設定讀不到（{type(exc).__name__}）"}
    cands, bad_c = _read_jsonl(scout_dir / "candidates.jsonl")
    marks, bad_j = _read_jsonl(scout_dir / "judgments.jsonl")
    result = nominations(cands, marks)
    everyone = [*result["front"], *result["rest"]]
    back = [c for c in {str(c.get("candidate_id")): c for c in cands}.values() if c.get("route") == "backfill"]
    early = [(e["handle"], y["event_id"]) for e in everyone for y in e["yes"]
             if y["route"] == "backfill" and y["event_id"] and isinstance(y["days_early"], int) and y["days_early"] > 0]
    return {
        "enabled": bool(cfg["enabled"]), "weekly_weekday": int(cfg["weekly_weekday"]),
        "shadow_accounts": [str(h) for h in cfg["shadow_accounts"]],
        "last_weekly": _load_state(scout_dir).get("last_weekly"),
        "backfill": {"events": len({str(c.get("event_id")) for c in back if c.get("event_id")}),
                     "posts": len(back), "unjudged": result["unjudged"],
                     "events_with_early": len({event for _handle, event in early}),
                     "accounts_with_early": len({handle for handle, _event in early}),
                     "early_twice": [e["handle"] for e in result["front"]]},
        "unreadable_rows": bad_c + bad_j,
        "absence": None,
    }


# ---------------------------------------------------------------- 電表（唯讀；不記帳——讀它不花錢）

#: 餘額夠每日抓取再撐不到這幾天就加一句提醒（只是提醒的字，不擋任何東西）。
METER_LOW_DAYS = 14
METER_USAGE_DAYS = 14


def meter_lines(client: Any, *, post_price: float) -> list[str]:
    """餘額與近 14 天每天讀了幾個資源。「還能撐幾天」＝餘額 ÷（日均資源數 × 讀一則的單價）——粗估：
    每日抓取幾乎全是讀貼文；找帳號那幾天的用量也在裡面（會讓日均偏高、天數偏短），所以只當提醒。"""
    credits = client.get_credits()
    lines = [f"X API 餘額 ${credits['total_balance']:.2f}（儲值 ${credits['prepaid_balance']:.2f}、"
             f"贈送 ${credits['free_balance']:.2f}）"]
    usage = [row for row in client.get_daily_usage(METER_USAGE_DAYS)]
    if not usage:
        return [*lines, f"近 {METER_USAGE_DAYS} 天沒有用量紀錄"]
    total = sum(int(row["resources"]) for row in usage)
    average = total / len(usage)
    lines.append(f"近 {len(usage)} 天讀了 {total} 個資源（日均 {average:.0f}；{usage[0]['date']}～{usage[-1]['date']}，UTC 日）："
                 + " ".join(str(row["resources"]) for row in usage))
    burn = average * post_price
    if burn > 0:
        days = credits["total_balance"] / burn
        lines.append(f"照日均與讀一則 ${post_price:g} 粗估：一天約 ${burn:.2f}，餘額約可再撐 {days:.0f} 天"
                     + ("——**該儲值了**" if days < METER_LOW_DAYS else ""))
    return lines


# ---------------------------------------------------------------- CLI


def _print_nominations(result: Mapping[str, Any]) -> None:
    print(f"提名單（沒判過的 {result['unjudged']} 筆不計"
          + (f"；判過但對不到帳號 {result['judged_no_handle']} 筆" if result.get("judged_no_handle") else "") + "）")
    print("— 在 2 件以上不同事件早於一手：")
    for entry in result["front"] or ():
        print(f"  {entry['handle']}{'（現有帳號）' if entry['own_account'] else ''}：早於一手 {entry['early_events']} 件"
              f"｜yes {len(entry['yes'])}、partial {entry['partial']}、no {entry['no']}")
        for y in entry["yes"]:
            print(f"    · {y['event_id'] or '（沒有事件）'}｜早 {y['days_early']} 天｜{y['route']}｜{str(y['text'] or '')[:120]}")
    if not result["front"]:
        print("  （沒有）")
    named = [e for e in result["rest"] if e["yes"]]          # yes 0 的只印個數：第一輪 366 個帳號裡 329 個是 yes 0
    print("— 其餘（只計數）：" + ("、".join(f"{e['handle']} yes {len(e['yes'])}" for e in named) or "（沒有 yes）")
          + f"｜另有 {len(result['rest']) - len(named)} 個帳號 yes 0")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m engine_b.source_scout", description="找帳號（Phase 9D Step 9D.4）")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("spend", help="兩桶已花與上限")
    sub.add_parser("meter", help="X API 餘額與近 14 天用量（唯讀、不花錢、不記帳）")
    for name in ("backfill", "gap"):
        p = sub.add_parser(name)
        p.add_argument("--dry-run", action="store_true", help="只列會搜的與搜尋字，不送")
        p.add_argument("--confirm-unverified-prices", action="store_true")
        if name == "backfill":
            p.add_argument("--limit", type=int, default=None, help="這一輪最多送幾件事件")
            p.add_argument("--plan", default=None, help="只搜這份清單上的事件、照它的順序與搜尋字（JSON list）")
    p_trail = sub.add_parser("trail")
    p_trail.add_argument("handle")
    p_trail.add_argument("--max", type=int, default=None)
    p_trail.add_argument("--confirm-unverified-prices", action="store_true")
    sub.add_parser("weekly", help="daily ①a（關著或不是那一天只印原因）")
    p_nom = sub.add_parser("nominate")
    action = p_nom.add_mutually_exclusive_group()
    action.add_argument("--mark", nargs=2, metavar=("CANDIDATE_ID", "VERDICT"))
    action.add_argument("--land", nargs=3, metavar=("CANDIDATE_ID", "LANDING", "REF"),
                        help="記去向：lead <lead id>｜have <哪一筆與原文哪句是同一件事>｜skip <一句理由>")
    action.add_argument("--unlanded", nargs="*", metavar="CANDIDATE_ID",
                        help="列待核候選預覽。指定編號則只讀仍待核的收件原文（JSON）")
    p_nom.add_argument("--by", default=None, help="誰記的（預設＝寫入身分；沒標就是 interactive）")
    args = parser.parse_args(argv)

    now = datetime.now(timezone.utc)
    if args.command == "nominate":
        by = unattended_owner() or args.by or "interactive"   # 排程那一輪記的去向，帳上一定寫它的身分（--by 蓋不掉）
        if args.mark:
            try:
                mark(SCOUT_DIR, args.mark[0], args.mark[1], by=by, now=now)
            except UnattendedRefused as exc:
                print(f"✗ {exc}", file=sys.stderr)
                return 2
            print(f"✓ 判讀 {args.mark[0]} → {args.mark[1]}（{by}）")
            return 0
        if args.land:
            try:
                land(SCOUT_DIR, args.land[0], args.land[1], args.land[2], by=by, now=now)
            except ValueError as exc:
                print(f"✗ {exc}", file=sys.stderr)
                return 2
            print(f"✓ 去向 {args.land[0]} → {args.land[1]}（{args.land[2][:60]}）")
            return 0
        if args.unlanded is not None:
            waiting, bad = unlanded(SCOUT_DIR)
            if args.unlanded:
                # 與待做清單共用當下名單。不能用舊編號帶回別路、改判或已有去向的貼文。
                index = {row["candidate_id"]: row for row in waiting}
                requested = dict.fromkeys(args.unlanded)
                unavailable = [key for key in requested if key not in index]
                fields = ("candidate_id", "route", "handle", "post_id", "post_published_at", "found_at", "text")
                rows = [{k: index[key].get(k) for k in fields} for key in requested if key in index]
                print(json.dumps({"candidates": rows, "unavailable": unavailable, "unread": bad}, ensure_ascii=False))
                return 2 if unavailable or bad else 0
            for cand in waiting:
                text = str(cand.get("text") or "")
                preview = " ".join(text[:100].splitlines())
                if len(text) > 100:
                    preview += f"…〔預覽 100/{len(text)} 字〕"
                print(f"· {cand.get('candidate_id')}｜@{cand.get('handle')}｜{str(cand.get('post_published_at') or '')[:10]}"
                      f"｜{cand.get('route')}｜{preview}")
            print(f"判成「是」還沒有去向 {len(waiting)} 則" + (f"｜帳有 {bad} 行讀不懂" if bad else ""))
            return 0
        _print_nominations(nominations(_read_jsonl(SCOUT_DIR / "candidates.jsonl")[0],
                                       _read_jsonl(SCOUT_DIR / "judgments.jsonl")[0]))
        return 0
    if args.command == "spend":
        print(heartbeat_line(now=now))
        return 0
    try:
        cfg = load_config()
    except (OSError, ValueError) as exc:
        print(f"✗ x_scout 設定讀不到或不合法：{exc}——不送任何請求", file=sys.stderr)
        return 2
    session = Session(cfg=cfg, confirm_unverified=bool(getattr(args, "confirm_unverified_prices", False)))
    own = own_handles()
    from fetchers.x_api import XApiError

    if args.command == "meter":
        try:
            for line in meter_lines(session.api(), post_price=session.price("post_read")):
                print(line)
        except XApiError as exc:
            print(f"✗ 電表讀不到：{exc}（讀電表不花錢，沒有記帳）", file=sys.stderr)
            return 1
        return 0
    plan = None
    if getattr(args, "plan", None):
        try:
            plan = load_plan(args.plan)
        except (OSError, ValueError) as exc:
            print(f"✗ 清單讀不到或形狀不對：{exc}——不送任何請求", file=sys.stderr)
            return 2
    try:
        if args.command == "weekly":
            code, lines = weekly(session, today=datetime.now().date())
            for line in lines:
                print(line)
            return code
        if args.command == "trail":
            print(f"順藤摸瓜 {args.handle}：{trail(session, args.handle, max_posts=args.max, own=own)['counts']}")
            return 0
        if args.command == "gap":
            result = gap(session, dry_run=args.dry_run, own=own)
        else:
            inputs = _load_map_inputs()
            events, skipped = scout_events(inputs)
            print(f"事件 {len(events)} 件（跳過：{skipped or '無'}）")
            result = backfill(session, events, load_vocab(inputs.node_names), dry_run=args.dry_run,
                              limit=args.limit, own=own, plan=plan)
        for row in result["planned"]:
            print(f"· {row.get('event_id') or ''} {row.get('primary_published_at') or ''}｜{row['window'][0][:10]}～{row['window'][1][:10]}｜{row['query']}")
        print(f"{'（乾跑，沒有送）' if getattr(args, 'dry_run', False) else ''}{result['counts']}")
        return 0
    except (PricesUnverified, UnattendedRefused) as exc:
        print(f"✗ {exc}", file=sys.stderr)
        return 2
    except ScoutStop as exc:
        print(f"⚠ {_stop_reason(exc)}、停下等你：{exc}")
        return 0
    except QueryRefused as exc:
        print(f"✗ {exc}", file=sys.stderr)
        return 2
    except XApiError as exc:
        print(f"✗ X API 失敗：{exc}（已照最壞花費記帳）", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

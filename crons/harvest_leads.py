"""harvest_leads.py — 每日 harvest：RSS feeds ＋ EDGAR watch filings → pending leads。

零 LLM token（純 HTTP＋解析）。X 保存全文、media metadata 與 private 圖片快取；
EDGAR 不下載 filing 全文。此步不 triage、不入圖（那些分別由 signal-triage、
使用者點名 research、Research Action 核准負責）。

誠實降級（plan R4）：每個 source 各記一筆 harvest_log（ok／fetch_failed／
parse_failed）；解析失敗 ≠ 無新文，brief 會據此提示 fallback。

用法:
    python crons/harvest_leads.py               # 用預設 config 與 leads store
    python crons/harvest_leads.py --dry-run     # 只印會註冊什麼，不寫檔
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable
from urllib.error import URLError
from urllib.request import Request, urlopen
from xml.etree import ElementTree as ET
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from access_failures import classify_access_failure  # noqa: E402
from engine_b import leads  # noqa: E402

DEFAULT_CONFIG_PATH = ROOT / "crons" / "harvest_config.json"
DEFAULT_MEDIA_ROOT = ROOT / "library" / "private" / "lead_media"
#: MOPS 歷史重訊回補（`mops_watch.history`，failure log #148）四個數的上下限。**這是無人值守每天打 MOPS 的量的上限**
#: （sandbox impact review 的收緊住在這裡，不在設定檔的說明裡）：設定檔寫超過就 fail closed，不是夾到上限照跑。
MOPS_HISTORY_LIMITS: dict[str, tuple[int, int]] = {
    "lookback_days": (1, 31),
    "backfill_days": (7, 180),
    "backfill_tickers_per_run": (1, 10),
    "detail_fetch_per_run": (1, 200),
}
#: 連續幾檔的列表抓不到就停打這台主機（其餘照記失敗）——被擋時繼續逐檔打只會延長被擋。
MOPS_HISTORY_CONSECUTIVE_FAILURES = 3
MOPS_CALENDAR = ZoneInfo("Asia/Taipei")
_UA = "StockBotv2 daily-harvest (research)"   # 只抓 RSS，不需要聯絡信箱；個人信箱不寫進 repo（2026-11-23）
_X_STATUS_URL = re.compile(r"^https://x\.com/([^/]+)/status/(\d+)$")


def load_local_env(path: Path | str = ROOT / ".env") -> None:
    """載入 repo-local secrets，讓無人值守 process 不依賴父 shell 注入。"""
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv(Path(path), override=False)


load_local_env()


class HarvestParseError(Exception):
    """來源抓到了但內容無法解析（→ parse_failed，不是無新文）。"""


def load_config(path: Path | str = DEFAULT_CONFIG_PATH) -> dict:
    """讀 harvest config，缺必要欄位 fail closed（plan R3）。"""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("harvest config 必須是 JSON object")
    feeds = data.get("feeds", [])
    watch = data.get("edgar_watch", {})
    if not isinstance(feeds, list) or not isinstance(watch, dict):
        raise ValueError("harvest config：feeds 必須是 list、edgar_watch 必須是 object")
    for feed in feeds:
        if not isinstance(feed, dict) or not feed.get("source") or not feed.get("url"):
            raise ValueError("每個 feed 必須有 source 與 url")
        # Phase 1 Step 1.4（C2）：每個 feed 宣告「是誰的文件」與「是不是一手」。語意 watch 只認這個宣告，
        # 不看 triage 的 tier。兩欄都**必填**（聚合型 feed 的 company_id 明寫 null），寫錯 fail closed。
        if "company_id" not in feed or "source_class" not in feed:
            raise ValueError(f"feed {feed.get('source')} 必須宣告 company_id（聚合型寫 null）與 source_class")
        leads.validate_provenance(source_class=feed.get("source_class"),
                                  company_id=feed.get("company_id"), form_type=None)
    if watch:
        if not isinstance(watch.get("tickers"), list) or not isinstance(
            watch.get("forms"), list
        ):
            raise ValueError("edgar_watch 必須有 tickers 與 forms list")
        auto_no_go = watch.get("auto_no_go_forms", [])
        if not isinstance(auto_no_go, list) or not all(isinstance(x, str) for x in auto_no_go):
            raise ValueError("edgar_watch.auto_no_go_forms 必須是 string list")
        # 子集檢查：列了一個不在 forms 裡的 form，它永遠不會被 harvest 到，於是這條
        # 規則看起來生效、實際上是死設定（L16-3：字彙有行為後果就必須被強制）。
        orphan = sorted(set(auto_no_go) - set(watch.get("forms") or []))
        if orphan:
            raise ValueError(f"edgar_watch.auto_no_go_forms 不在 forms 裡：{orphan}")
        # 推導開關是行為開關：寫成字串 "false" 也會被讀成開（L16-3）
        for key in ("derive_from_tracked", "derive_from_narratives", "derive_from_waits"):
            if key in watch and not isinstance(watch[key], bool):
                raise ValueError(f"edgar_watch.{key} 必須是 boolean")
        ciks = watch.get("submission_ciks", {})
        if not isinstance(ciks, dict) or any(
                ticker not in watch["tickers"] or not isinstance(cik, str) or not re.fullmatch(r"[0-9]{10}", cik)
                for ticker, cik in ciks.items()):
            raise ValueError("edgar_watch.submission_ciks 須為監看清單代號及十位 SEC 編號")
    mops = data.get("mops_watch") or {}
    if mops:
        if not isinstance(mops.get("tickers"), list):
            raise ValueError("mops_watch 必須有 tickers list")
        if not isinstance(mops.get("derive_from_registry"), bool):
            raise ValueError("mops_watch.derive_from_registry 必須是 boolean")
        # 兩者同時是空的＝這個 watcher 存在但永遠監看 0 檔。那不是設定，是靜默停用
        # （L13-2：「跑了但沒東西」與「根本沒跑」不得同形）。
        if not mops["tickers"] and not mops["derive_from_registry"]:
            raise ValueError(
                "mops_watch 的 tickers 為空且 derive_from_registry=false——"
                "那會讓 watcher 永遠監看 0 檔卻每天回報成功")
        history = mops.get("history")
        if history is not None:
            if not isinstance(history, dict):
                raise ValueError("mops_watch.history 必須是 object")
            for key, (low, high) in MOPS_HISTORY_LIMITS.items():
                value = history.get(key)
                if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
                    raise ValueError(f"mops_watch.history.{key} 必須是 {low}–{high} 的整數（寫的是 {value!r}）")
            if history["lookback_days"] > history["backfill_days"]:
                raise ValueError("mops_watch.history.lookback_days 不得大於 backfill_days")
    x_section = data.get("x_accounts") or {}
    if x_section and not isinstance(x_section.get("handles"), list):
        raise ValueError("x_accounts 必須有 handles list")
    if x_section:
        page_size = int(x_section.get("max_results", 25))
        run_cap = int(x_section.get("max_posts_per_run", 200))
        if not 5 <= page_size <= 100:
            raise ValueError("x_accounts.max_results 必須介於 5–100")
        if not 5 <= run_cap <= 1000:
            raise ValueError("x_accounts.max_posts_per_run 必須介於 5–1000")
        # ROADMAP Phase 3（D5／§6）：每月 X 總花費上限。**必填**——未宣告不得預設無上限，
        # 那正是「未量測的機制不得享有默認信任」在花錢這一側的樣子（INV-5）。
        if "monthly_spend_cap_usd" not in x_section:
            raise ValueError(
                "x_accounts 必須宣告 monthly_spend_cap_usd（每月 X 總花費上限，美元）——"
                "沒有上限的付費來源會安靜地一直花下去")
        cap = float(x_section["monthly_spend_cap_usd"])
        if not 0 < cap <= 1000:
            raise ValueError("x_accounts.monthly_spend_cap_usd 必須介於 0–1000")
    return data


def _localname(tag: str) -> str:
    """去掉 XML namespace，只留 local tag 名。"""
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def parse_rss(content: bytes, source: str) -> list[dict]:
    """解析 RSS 2.0 或 Atom，回傳 [{url, title, published_at}]。

    格式非法 raise HarvestParseError（呼叫端轉 parse_failed）。
    """
    try:
        root = ET.fromstring(content)
    except ET.ParseError as exc:
        raise HarvestParseError(f"{source}: XML 解析失敗：{exc}") from exc

    items: list[dict] = []
    for elem in root.iter():
        tag = _localname(elem.tag)
        if tag not in ("item", "entry"):
            continue
        url = ""
        title = ""
        published_at = None
        for child in elem:
            ctag = _localname(child.tag)
            if ctag == "title" and child.text:
                title = child.text.strip()
            elif ctag == "link":
                # RSS：link 的 text；Atom：link 的 href 屬性
                href = child.get("href")
                url = (href or child.text or "").strip()
            elif ctag in ("pubDate", "published", "updated") and child.text:
                published_at = published_at or child.text.strip()
        if url:
            items.append({"url": url, "title": title, "published_at": published_at})
    return items


def fetch_url(url: str, *, timeout: int = 20) -> bytes:
    """抓 URL 原始 bytes；網路層失敗 raise URLError（呼叫端轉 fetch_failed）。"""
    req = Request(url, headers={"User-Agent": _UA})
    with urlopen(req, timeout=timeout) as resp:  # noqa: S310 (固定 https feed)
        return resp.read()


def filings_to_leads(ticker: str, cik: str, filings: list[dict]) -> list[dict]:
    """EDGAR filing metadata → lead dict list（純函式，只組 metadata）。"""
    out: list[dict] = []
    cik_int = str(int(cik))
    for f in filings:
        accession = f["accession"]
        primary = f.get("primary_doc") or ""
        base = f"https://www.sec.gov/Archives/edgar/data/{cik_int}/{accession}"
        url = f"{base}/{primary}" if primary else f"{base}/"
        out.append(
            {
                "source": f"edgar:{ticker.upper()}",
                "url": url,
                # ⚠ 同一天可能有多份同型 filing（實測 2026-09-09 的 TSM Form 4 有三份，
                # accession 各不相同）。只寫 ticker/form/date 會讓三筆長得一模一樣，
                # 看起來像去重失敗——去重其實是對的（鍵是 url），**是標題不足以區分**。
                "title": (f"{ticker.upper()} {f['form_type']} filed {f['filed_date']}"
                          f" [{accession[-6:]}]"),
                "published_at": f["filed_date"],
                # form_type 跟著 payload 走：下游要判「這一型要不要吃 pq1 預算」時，
                # 不必回頭 parse 標題去猜（L16：分類已有 SSOT 就讓它跟著資料送到）。
                "form_type": f["form_type"],
            }
        )
    return out


#: 機械 FILTER 的判斷者標記（Phase 1 Step 1.2a）：心跳的「分類層上次成功」要排除它——
#: 它每天都會寫 triage 時間，不代表分類層有跑（L12：一個欄位兩種語意）。
AUTO_NO_GO_DECIDED_BY = "harvest:auto_no_go_forms"
#: 自動 no-go 的理由句。寫死成一句而不是每次現組，讓「為什麼這批沒進 pq1」可以被
#: 一條 grep 全部撈出來。
AUTO_NO_GO_REASON = (
    "harvest 端自動 no_go：{form} 的歷史 graph delta 為 0（2026-09-10 實測 267 筆 lead："
    "applied 0、action_prepared 0），登記保留可 grep，但不佔 pq1 drain 預算。"
    "大額自主市場買賣若要當 disproof 證據，走 requeue-campaign 明確叫回。"
)


#: 要讀交易代碼的內部人持股申報型別（2026-11-03 盲點修法第 15 條後半；審查：分析師初評、指數納入、內部人公開市場買進是小型股
#: 重評價常見的觸發，Form 4 卻全部 auto no_go）——含 P（公開市場或私下買進）的留在 pending 交給分類層，其餘照舊 auto no_go。
INSIDER_CODE_FORMS = frozenset({"4", "4/A"})
INSIDER_PURCHASE_CODE = "P"


def _register_all(
    store: dict,
    source: str,
    items: list[dict],
    seen_at: str | None,
    *,
    auto_no_go_forms: frozenset[str] = frozenset(),
    provenance: dict | None = None,
    errors: list[str] | None = None,
    insider_codes: Callable[[str], list[str] | None] | None = None,
    insider_report: dict[str, int] | None = None,
) -> int:
    """`provenance`（Phase 1 Step 1.4）：這個來源的宣告（source_class、company_id）；`form_type` 取自 item。

    `insider_codes`（2026-11-03）：新的 Form 4 先讀交易代碼（`fetchers.edgar.fetch_form4_transaction_codes`）——代碼記進
    refs `insider_transaction_codes`；含 P 的不 auto no_go；讀不到照舊 auto no_go。`insider_report` 數新申報／買進／讀不到
    （呼叫端寫進 harvest log 的 `filter`；INV-3：這個 filter 也要報得出丟了什麼）。

    ⚠ 來源宣告驗證失敗**不得**走下面那條 `except ValueError: continue`——那會把整筆 lead 靜默跳過
    （INV-3）。它先被單獨接住：記進 `errors`（呼叫端寫進 harvest log 的 `provenance_errors`），
    lead 照樣登記、只是不帶宣告。"""
    new = 0
    base = dict(provenance or {})
    for item in items:
        declared = {**base, "form_type": item.get("form_type")}
        common = dict(
            source=source,
            url=item["url"],
            title=item.get("title", ""),
            raw_text=item.get("raw_text"),
            media=item.get("media"),
            published_at=item.get("published_at"),
            seen_at=seen_at,
        )
        try:
            try:
                lead_id, is_new = leads.register(store, **common, **declared)
            except leads.LeadProvenanceError as exc:
                if errors is not None:
                    errors.append(f"{item.get('url')}: {exc}")
                print(f"[harvest] {source} 來源宣告不合法（lead 照樣登記、不帶宣告）：{exc}",
                      file=sys.stderr)
                lead_id, is_new = leads.register(store, **common)
        except ValueError:
            continue  # 壞 URL 跳過，不讓單筆汙染整批
        if is_new:
            new += 1
            form = str(item.get("form_type") or "")
            if form and form in auto_no_go_forms and insider_codes is not None and form in INSIDER_CODE_FORMS:
                report = insider_report if insider_report is not None else {}
                report["form4_new"] = report.get("form4_new", 0) + 1
                codes = insider_codes(item["url"])
                if codes is None:
                    report["form4_unread"] = report.get("form4_unread", 0) + 1     # 照舊 auto no_go，但數得出來
                else:
                    if codes:
                        try:
                            leads.annotate_refs(store, lead_id, refs={"insider_transaction_codes": codes})
                        except ValueError as exc:
                            print(f"[harvest] {lead_id} 交易代碼沒記上：{exc}", file=sys.stderr)
                    if INSIDER_PURCHASE_CODE in codes:
                        report["form4_purchase"] = report.get("form4_purchase", 0) + 1
                        continue                                    # 公開市場買進：留在 pending，由分類層判
            if form and form in auto_no_go_forms:
                # 註冊後立刻 triage 成 triaged_no_go：記錄留著（可 grep、可
                # requeue-campaign 叫回），但不進 pending → 不進 triage 佇列 → 不吃 drain。
                try:
                    leads.triage(
                        store,
                        lead_id,
                        go=False,
                        tier=1,
                        reason=AUTO_NO_GO_REASON.format(form=f"Form {form}"),
                        decided_at=seen_at,
                        decided_by=AUTO_NO_GO_DECIDED_BY,
                    )
                except ValueError as exc:
                    # 單筆 triage 失敗不得讓整批 harvest 死掉——那會讓所有來源當天靜默停擺。
                    # 降級的結果是這一筆留在 pending（＝本改動之前的行為，安全但吃 drain
                    # 名額），而降級必須說話（INV-3）。
                    print(f"[harvest] auto no_go 失敗，{lead_id} 留在 pending：{exc}",
                          file=sys.stderr)
    return new


def harvest_feeds(config: dict, store: dict, *, seen_at: str | None = None) -> None:
    for feed in config.get("feeds", []):
        source = feed["source"]
        try:
            content = fetch_url(feed["url"])
        except (URLError, OSError) as exc:
            leads.record_run(store, source=source, result="fetch_failed", new=0,
                             run_at=seen_at, failure_class=classify_access_failure(exc))
            print(f"[harvest] {source} fetch_failed: {exc}", file=sys.stderr)
            continue
        try:
            items = parse_rss(content, source)
        except HarvestParseError as exc:
            leads.record_run(store, source=source, result="parse_failed", new=0,
                             run_at=seen_at, failure_class="parse_error")
            print(f"[harvest] {source} parse_failed: {exc}", file=sys.stderr)
            continue
        errors: list[str] = []
        new = _register_all(store, source, items, seen_at, errors=errors, provenance={
            "source_class": feed.get("source_class"), "company_id": feed.get("company_id")})
        leads.record_run(store, source=source, result="ok", new=new, run_at=seen_at,
                         provenance_errors=len(errors))
        print(f"[harvest] {source} ok: {new} new / {len(items)} items")


def _cache_x_media(
    post_media: list[dict],
    *,
    lead_id: str,
    section: dict,
    x_api,
    existing_media: list[dict] | None = None,
) -> list[dict]:
    """保存 media metadata；啟用時把圖片／影片預覽 fail-soft 快取到 private。"""
    output: list[dict] = []
    cache_enabled = bool(section.get("cache_media", False))
    default_max = getattr(x_api, "DEFAULT_MEDIA_MAX_BYTES", 20 * 1024 * 1024)
    max_bytes = int(section.get("media_max_bytes", default_max))
    old_by_key = {
        str(item.get("media_key")): dict(item)
        for item in (existing_media or [])
        if item.get("media_key")
    }
    for raw in post_media:
        item = dict(old_by_key.get(str(raw.get("media_key"))) or {})
        item.update(raw)
        source_url = (
            item.get("url")
            if item.get("type") == "photo"
            else item.get("preview_image_url") or item.get("url")
        )
        cached_path = str((item.get("cache") or {}).get("local_path") or "")
        cache_exists = bool(cached_path and Path(cached_path).is_file())
        if (
            cache_enabled
            and source_url
            and item.get("media_key")
            and not cache_exists
        ):
            try:
                cache = x_api.download_media_image(
                    source_url,
                    DEFAULT_MEDIA_ROOT / lead_id,
                    str(item["media_key"]),
                    max_bytes=max_bytes,
                )
                cache_path = Path(cache.pop("path")).resolve()
                cache["local_path"] = cache_path.relative_to(ROOT.resolve()).as_posix()
                item["cache"] = cache
            except (x_api.XApiError, OSError, ValueError) as exc:
                print(
                    f"[harvest] x media cache_failed: {lead_id} "
                    f"{item.get('media_key')} {exc}",
                    file=sys.stderr,
                )
        output.append(item)
    return output


def _x_post_item(
    handle: str,
    post: dict,
    section: dict,
    x_api,
    *,
    existing_media: list[dict] | None = None,
) -> dict:
    url = x_api.post_url(handle, post["id"])
    raw_text = str(post.get("text") or "")
    lead_id = leads.lead_id_for(url)
    return {
        "url": url,
        # title 是可搜尋／可排序的單行全文，不再做 140 字截斷。
        "title": " ".join(raw_text.split()),
        # raw_text 保存 X 回傳的逐字內容與換行，供後續 atomic claim 拆解。
        "raw_text": raw_text,
        "media": _cache_x_media(
            list(post.get("media") or []),
            lead_id=lead_id,
            section=section,
            x_api=x_api,
            existing_media=existing_media,
        ),
        "published_at": post.get("created_at"),
    }


def harvest_x(config: dict, store: dict, *, seen_at: str | None = None) -> None:
    """抓追蹤 X 帳號的原創貼文（pay-per-use：只抓 since_id 之後的新貼文）。

    每個帳號一筆 harvest_log；缺 token／API 失敗都記 fetch_failed 不拋例外
    （與其他來源一致：解析／抓取失敗 ≠ 無新文）。
    """
    section = config.get("x_accounts") or {}
    handles = section.get("handles") or []
    if not handles:
        return
    try:
        from fetchers import x_api
    except ImportError as exc:
        for handle in handles:
            leads.record_run(store, source=f"x:{handle}", result="fetch_failed",
                             new=0, run_at=seen_at, failure_class="dependency_missing")
        print(f"[harvest] x api unavailable: {exc}", file=sys.stderr)
        return

    try:
        token = x_api.bearer_token()
    except x_api.XApiError as exc:
        for handle in handles:
            leads.record_run(store, source=f"x:{handle}", result="fetch_failed",
                             new=0, run_at=seen_at, failure_class="credentials_missing")
        print(f"[harvest] x api: {exc}（請在 .env 設 X_BEARER_TOKEN）", file=sys.stderr)
        return

    # ⚠ `seen_at` 可以是 None（呼叫端不傳時由 record_run 自己補時戳）——月份要自己算，不能假設它有值。
    month = (seen_at or datetime.now(timezone.utc).isoformat())[:7]
    spend_cap = float(section.get("monthly_spend_cap_usd", 0) or 0)
    for handle in handles:
        source = f"x:{handle}"
        # ⚠ 每個 handle 抓之前都重算一次——同一輪裡前面的 handle 已經花掉的錢也要算進去，
        # 否則「上限」只在下一輪才生效（L13-2：要驗那個會因為真的成功而改變的東西）。
        spent = leads.monthly_spend_usd(store, month=month)
        if spend_cap and spent >= spend_cap:
            leads.record_run(store, source=source, result="budget_exhausted", new=0,
                             run_at=seen_at)
            print(f"[harvest] {source} 停止：本月 X 花費 ${spent:.2f} 已達上限 "
                  f"${spend_cap:.2f}——不抓，也不推進 since_id", file=sys.stderr)
            continue
        state = leads.get_source_state(store, source)
        try:
            user_id = state.get("user_id") or x_api.get_user_id(handle, token)
            page_size = int(section.get("max_results", x_api.DEFAULT_MAX_RESULTS))
            run_cap = int(section.get("max_posts_per_run", 200))
            since_id = state.get("since_id")
            frozen_since_id = state.get("x_pagination_since_id") or since_id
            if frozen_since_id:
                page = x_api.get_user_posts_since(
                    user_id,
                    since_id=str(frozen_since_id),
                    pagination_token=state.get("x_pagination_token"),
                    max_posts=run_cap,
                    page_size=page_size,
                    exclude_replies=bool(section.get("exclude_replies", True)),
                    exclude_retweets=bool(section.get("exclude_retweets", True)),
                    token=token,
                    with_meta=True,
                )
                posts = list(page["posts"])
            else:
                # Cold start 只抓一頁，維持既有成本上限；完整歷史另走 bounded backfill。
                posts = x_api.get_user_posts(
                    user_id,
                    max_results=page_size,
                    exclude_replies=bool(section.get("exclude_replies", True)),
                    exclude_retweets=bool(section.get("exclude_retweets", True)),
                    token=token,
                )
                page = {"posts": posts, "truncated": False, "next_token": None}
        except x_api.XApiError as exc:
            leads.record_run(store, source=source, result="fetch_failed", new=0,
                             run_at=seen_at,
                             failure_class=classify_access_failure(
                                 exc, default="provider_api_error"
                             ))
            print(f"[harvest] {source} fetch_failed: {exc}", file=sys.stderr)
            continue

        items = [_x_post_item(handle, post, section, x_api) for post in posts]
        # X 貼文是二手（轉述、評論）；語意 watch 不看它（C2）
        new = _register_all(store, source, items, seen_at, provenance={"source_class": "secondary"})
        newest = x_api.newest_id(posts)
        pending_high = state.get("x_pagination_high_watermark")
        high_watermark = max(
            (
                value
                for value in (pending_high, newest, state.get("since_id"))
                if str(value or "").isdigit()
            ),
            key=int,
            default=None,
        )
        leads.set_source_state(
            store, source,
            user_id=user_id,
            **(
                {
                    "x_pagination_since_id": str(frozen_since_id),
                    "x_pagination_token": page.get("next_token"),
                    "x_pagination_high_watermark": high_watermark,
                }
                if page.get("truncated")
                else {"since_id": high_watermark}
            ),
        )
        if not page.get("truncated"):
            live_state = store.setdefault("source_state", {}).setdefault(source, {})
            for key in (
                "x_pagination_since_id",
                "x_pagination_token",
                "x_pagination_high_watermark",
            ):
                live_state.pop(key, None)
        cost = len(posts) * 0.005
        leads.record_run(store, source=source, result="ok", new=new, run_at=seen_at,
                         cost_usd=cost)
        continuation = "；分頁待下輪續抓" if page.get("truncated") else ""
        print(
            f"[harvest] {source} ok: {new} new / {len(posts)} posts "
            f"(~${cost:.3f}){continuation}"
        )


def backfill_x_handle(
    config: dict,
    store: dict,
    handle: str,
    *,
    days: int = 30,
    max_posts: int = 200,
    campaign_id: str | None = None,
    requeue_no_go: bool = False,
    include_replies: bool = False,
    start_at: datetime | None = None,
    end_at: datetime | None = None,
) -> dict:
    """回補具名 X account 的 bounded 時間窗，不推進 daily since_id。"""
    section = config.get("x_accounts") or {}
    configured = {
        str(item).lstrip("@").lower() for item in (section.get("handles") or [])
    }
    cleaned_handle = str(handle or "").lstrip("@").strip()
    if cleaned_handle.lower() not in configured:
        raise ValueError(f"X handle 未列於 harvest config：{cleaned_handle}")
    if not 1 <= int(days) <= 90:
        raise ValueError("X backfill days 必須介於 1–90")
    if not 5 <= int(max_posts) <= 1000:
        raise ValueError("X backfill max_posts 必須介於 5–1000")

    from fetchers import x_api

    token = x_api.bearer_token()
    source = f"x:{cleaned_handle}"
    state = leads.get_source_state(store, source)
    user_id = state.get("user_id") or x_api.get_user_id(cleaned_handle, token)
    end = end_at or (datetime.now(timezone.utc) - timedelta(seconds=15))
    if end.tzinfo is None:
        raise ValueError("X backfill end_at 必須含 timezone")
    end = end.astimezone(timezone.utc)
    if start_at is not None and start_at.tzinfo is None:
        raise ValueError("X backfill start_at 必須含 timezone")
    start = (
        start_at.astimezone(timezone.utc)
        if start_at is not None
        else end - timedelta(days=int(days))
    )
    if start >= end:
        raise ValueError("X backfill start_at 必須早於 end_at")
    # X timeline 只接受 YYYY-MM-DDTHH:mm:ssZ；不得帶 microseconds。
    start_time = start.replace(microsecond=0).isoformat().replace("+00:00", "Z")
    end_time = end.replace(microsecond=0).isoformat().replace("+00:00", "Z")
    resolved_campaign = (
        str(campaign_id or "").strip()
        or f"x_{cleaned_handle}_{start:%Y%m%d}_{end:%Y%m%d}"
    )
    window = x_api.get_user_posts_window(
        user_id,
        start_time=start_time,
        end_time=end_time,
        max_posts=int(max_posts),
        page_size=int(section.get("backfill_page_size", 100)),
        exclude_replies=(
            False if include_replies else bool(section.get("exclude_replies", True))
        ),
        exclude_retweets=bool(section.get("exclude_retweets", True)),
        token=token,
        with_meta=True,
    )
    posts = list(window["posts"])

    new = 0
    requeued = 0
    for post in posts:
        url = x_api.post_url(cleaned_handle, post["id"])
        lead_id = leads.lead_id_for(url)
        existing = store.get("leads", {}).get(lead_id) or {}
        item = _x_post_item(
            cleaned_handle,
            post,
            section,
            x_api,
            existing_media=list(existing.get("media") or []),
        )
        registered_id, is_new = leads.register(
            store,
            source=source,
            url=item["url"],
            title=item["title"],
            raw_text=item["raw_text"],
            media=item["media"],
            published_at=item["published_at"],
        )
        new += int(is_new)
        leads.tag_campaign(store, registered_id, campaign_id=resolved_campaign)
        leads.annotate_refs(
            store,
            registered_id,
            refs={
                "campaign_window_start": start_time,
                "campaign_window_end": end_time,
            },
        )
        lead = store["leads"][registered_id]
        if requeue_no_go and lead["status"] == "triaged_no_go":
            leads.requeue_for_triage(
                store,
                registered_id,
                reason="使用者明確要求以新領域探索 campaign 重新 triage",
                campaign_id=resolved_campaign,
            )
            requeued += 1

    # 只補 user_id；歷史回補不得推進 daily since_id。
    leads.set_source_state(store, source, user_id=user_id)
    leads.record_run(store, source=source, result="ok", new=new)
    return {
        "campaign_id": resolved_campaign,
        "handle": cleaned_handle,
        "start_time": start_time,
        "end_time": end_time,
        "posts": len(posts),
        "new": new,
        "existing": len(posts) - new,
        "requeued_no_go": requeued,
        "include_replies": bool(include_replies),
        "estimated_post_read_cost_usd": round(len(posts) * 0.005, 3),
        "max_posts": int(max_posts),
        "truncated": bool(window.get("truncated")),
    }


def refresh_x_lead(config: dict, store: dict, lead_id: str) -> dict:
    """精準重抓一筆既有 X lead，補全文／media，不推進 since_id 或改狀態。"""
    lead = store.get("leads", {}).get(lead_id)
    if lead is None:
        raise ValueError(f"未知 lead：{lead_id}")
    match = _X_STATUS_URL.fullmatch(str(lead.get("url") or ""))
    if not match or not str(lead.get("source") or "").startswith("x:"):
        raise ValueError(f"不是可 refresh 的 X lead：{lead_id}")
    handle, post_id = match.groups()
    section = config.get("x_accounts") or {}

    from fetchers import x_api

    posts = x_api.get_posts_by_ids([post_id])
    if not posts:
        raise x_api.XApiError("post_not_found")
    item = _x_post_item(handle, posts[0], section, x_api)
    refreshed_id, _is_new = leads.register(
        store,
        source=lead["source"],
        url=item["url"],
        title=item["title"],
        raw_text=item["raw_text"],
        media=item["media"],
        published_at=item["published_at"],
    )
    if refreshed_id != lead_id:
        raise ValueError("refresh 後 lead identity 不一致")
    return store["leads"][lead_id]


def _edgar_watch_tickers(watch: dict) -> list[str]:
    """手動清單 ∪ tracked universe 的美股 ∪ 現行敘事的美股（見 routine_config.edgar_watch_scope）。

    derivation 的上游讀不到時 fail-safe：各來源各自降級（沒讀到的那一份印出來），全壞時回手動清單——
    少監看幾檔新標的可以事後補，靜默停止監看既有標的則不會有人發現。
    """
    try:
        from engine_b.routine_config import edgar_watch_scope

        tickers, failures = edgar_watch_scope(watch)
        for failure in failures:
            print(f"[harvest] edgar watch 少了一份推導（其餘照常）: {failure}", file=sys.stderr)
        return tickers
    except Exception as exc:  # noqa: BLE001 derivation 失敗不得讓既有監看歸零
        print(f"[harvest] edgar watch derivation failed, 退回手動清單: {exc}", file=sys.stderr)
        return sorted({str(t).strip().upper() for t in (watch.get("tickers") or []) if str(t).strip()})


def _registry_company(ticker: str) -> str | None:
    """ticker → registry 的 `co:*`；查不到回 None（INV-1：不憑名字猜）。"""
    try:
        from identity.registry import get_registry

        return get_registry().company_id_for_ticker(ticker)
    except Exception:  # noqa: BLE001 — registry 讀不到就不帶公司宣告，lead 照樣登記
        return None


def harvest_edgar(config: dict, store: dict, *, seen_at: str | None = None) -> None:
    watch = config.get("edgar_watch") or {}
    tickers = _edgar_watch_tickers(watch)
    forms = watch.get("forms") or []
    auto_no_go = frozenset(str(f) for f in (watch.get("auto_no_go_forms") or []))
    count = int(watch.get("lookback_count", 8))
    if not tickers:
        return
    try:
        from fetchers.edgar import (fetch_form4_transaction_codes, fetch_submissions, filings_from_submissions,
                                    get_cik, get_filings)
    except ImportError as exc:
        for ticker in tickers:
            leads.record_run(store, source=f"edgar:{ticker.upper()}",
                             result="fetch_failed", new=0, run_at=seen_at,
                             failure_class="dependency_missing")
        print(f"[harvest] edgar unavailable: {exc}", file=sys.stderr)
        return
    for ticker in tickers:
        source = f"edgar:{ticker.upper()}"
        company_id = _registry_company(ticker)
        try:
            cik = watch.get("submission_ciks", {}).get(ticker)
            if cik is not None:
                # 換代號後仍讀同一份 SEC 申報檔。核對現名或曾用名，不能退回同代號的另一家公司。
                from identity.registry import get_registry

                company = get_registry().company(company_id) if company_id else None
                data = fetch_submissions(cik)
                names = {data.get("name"), *(row.get("name") for row in data.get("formerNames", []))}
                if (not company or not company.display_name or company.display_name not in names
                        or str(data.get("cik", "")).zfill(10) != cik or not data.get("filings", {}).get("recent")):
                    raise ValueError(f"{ticker} 的 SEC 申報人或申報檔與監看設定不符")
                filings = filings_from_submissions(data, cik, forms, count)
            else:
                cik = get_cik(ticker)
                if not cik:
                    raise RuntimeError(f"找不到 CIK：{ticker}")
                filings = get_filings(cik, forms, count, raise_on_error=True)
        except Exception as exc:  # noqa: BLE001 網路／解析都算 fetch_failed
            leads.record_run(store, source=source, result="fetch_failed", new=0,
                             run_at=seen_at, failure_class=classify_access_failure(
                                 exc, default="parse_error" if isinstance(exc, ValueError) else "transport_failure"))
            print(f"[harvest] {source} fetch_failed: {exc}", file=sys.stderr)
            continue
        items = filings_to_leads(ticker, cik, filings)
        errors: list[str] = []
        insider_report: dict[str, int] = {}
        # EDGAR 天生一手；公司由 ticker 經 registry 解析（查不到＝null，不猜；INV-1）
        new = _register_all(store, source, items, seen_at,
                            auto_no_go_forms=auto_no_go, errors=errors,
                            provenance={"source_class": "primary", "company_id": company_id},
                            insider_codes=fetch_form4_transaction_codes, insider_report=insider_report)
        if ticker in watch.get("operating_reviews", {}) and ticker in watch.get("submission_ciks", {}):
            from engine_b import issuer_review
            issuer_review.refresh_periods(data, store, source, observed=seen_at or leads._now(),
                                          effective=watch["operating_reviews"][ticker]["effective"])
        leads.record_run(store, source=source, result="ok", new=new, run_at=seen_at,
                         provenance_errors=len(errors), filter_report=insider_report or None)
        print(f"[harvest] {source} ok: {new} new / {len(items)} filings")


def _mops_watch_tickers(watch: dict) -> list[str]:
    """手動清單 ∪ registry 裡的台股（見 routine_config.mops_watch_tickers）。"""
    try:
        from engine_b.routine_config import mops_watch_tickers

        registry_tickers: frozenset[str] = frozenset()
        if watch.get("derive_from_registry"):
            from engine_c.monthly_revenue import registry_taiwan_tickers

            registry_tickers = frozenset(registry_taiwan_tickers())
        return mops_watch_tickers(watch, registry_tickers=registry_tickers)
    except Exception as exc:  # noqa: BLE001 derivation 失敗不得讓既有監看歸零
        print(f"[harvest] mops watch derivation failed, 退回手動清單: {exc}", file=sys.stderr)
        return sorted({str(t).strip().upper() for t in (watch.get("tickers") or []) if str(t).strip()})


def announcements_to_leads(ticker: str, rows: list[dict]) -> list[dict]:
    """MOPS 重大訊息 → lead dict list（純函式，只組 metadata）。

    ⚠ **重訊沒有可構造的單則永久連結**，所以 URL 用 opendata endpoint 加上
    「公司＋發言時刻＋主旨指紋」當去重鍵——它點進去會回整批 JSON，指得到來源但不精確
    到單則。**真正的一手內容放在 `raw_text`**（主旨＋說明逐字），追源不依賴 URL 可達性。
    """
    out: list[dict] = []
    for row in rows:
        subject = str(row.get("subject") or "").strip()
        detail = str(row.get("detail") or "").strip()
        body = "\n\n".join(part for part in (subject, detail) if part)
        stamp = "T".join(part for part in (
            str(row.get("spoke_date") or ""), str(row.get("spoke_time") or "")) if part)
        fingerprint = hashlib.sha256(
            f"{row.get('company_code')}|{stamp}|{subject}".encode("utf-8")
        ).hexdigest()[:12]
        base = str(row.get("source_url") or "")
        out.append({
            "source": f"mops:{ticker.upper()}",
            "url": f"{base}?co_id={row.get('company_code')}&spoke={stamp}&ref={fingerprint}",
            # ticker 放在標題最前面：entity 解析走的是標題與內文比對，而台股的中文
            # 公司名對不上 registry 的 display_name（L16：分類要跟著資料走到需要它的地方）。
            "title": f"{ticker.upper()} {row.get('company_name') or ''} 重訊 "
                     f"{row.get('spoke_date') or '?'}：{subject}".strip(),
            "raw_text": body or None,
            "published_at": row.get("spoke_date"),
        })
    return out


def harvest_mops(config: dict, store: dict, *, seen_at: str | None = None) -> None:
    """台股重大訊息 watcher（ROADMAP Phase 6 / D15）。

    ⚠ **兩個 opendata endpoint 只有前一營業日那一批**（而且台北 05:30 抓的時候不一定齊）：漏的由這一批之後的
    `harvest_mops_history` 回補（failure log #148）。單一 ticker 的解析失敗仍不得吃掉整批——每個 market 抓一次、
    分派到各 ticker，fetch 失敗時該 market 的每一檔都記 `fetch_failed`，讓它在心跳第 1 段自己現形。
    """
    watch = config.get("mops_watch") or {}
    tickers = _mops_watch_tickers(watch)
    if not tickers:
        return
    try:
        from fetchers.mops_open_data import (
            MARKETS,
            fetch_material_announcements,
            market_for_ticker,
            select_tickers,
        )
    except ImportError as exc:
        for ticker in tickers:
            leads.record_run(store, source=f"mops:{ticker.upper()}",
                             result="fetch_failed", new=0, run_at=seen_at,
                             failure_class="dependency_missing")
        print(f"[harvest] mops unavailable: {exc}", file=sys.stderr)
        return
    by_market: dict[str, list[str]] = {market: [] for market in MARKETS}
    for ticker in tickers:
        market = market_for_ticker(ticker)
        if market in by_market:
            by_market[market].append(ticker)
        else:
            # 後綴解析不出市場：不猜（INV-1），但也不靜默丟掉（INV-3）。
            leads.record_run(store, source=f"mops:{ticker.upper()}",
                             result="parse_failed", new=0, run_at=seen_at,
                             failure_class="unresolved_market")
            print(f"[harvest] mops:{ticker} 認不出交易所後綴，跳過", file=sys.stderr)
    for market, market_tickers in by_market.items():
        if not market_tickers:
            continue
        try:
            rows = fetch_material_announcements(market)
        except Exception as exc:  # noqa: BLE001 網路／解析都算 fetch_failed
            for ticker in market_tickers:
                leads.record_run(store, source=f"mops:{ticker.upper()}",
                                 result="fetch_failed", new=0, run_at=seen_at,
                                 failure_class=classify_access_failure(exc))
            # 全市場那一批也記失敗：心跳段 1 只看每個市場最後一筆，失敗要蓋過上一輪的數（不比時間戳——正式排程不傳 seen_at）
            leads.record_run(store, source=f"{leads.MOPS_BATCH_SOURCE_PREFIX}{market}", result="fetch_failed", new=0,
                             run_at=seen_at, failure_class=classify_access_failure(exc))
            print(f"[harvest] mops {market} fetch_failed: {exc}", file=sys.stderr)
            continue
        for ticker in market_tickers:
            source = f"mops:{ticker.upper()}"
            mine, _report = select_tickers(rows, [ticker])
            items = announcements_to_leads(ticker, mine)
            errors: list[str] = []
            # MOPS 重訊天生一手；公司由 ticker 經 registry 解析
            new = _register_all(store, source, items, seen_at, errors=errors, provenance={
                "source_class": "primary", "company_id": _registry_company(ticker)})
            leads.record_run(store, source=source, result="ok", new=new, run_at=seen_at,
                             provenance_errors=len(errors))
            print(f"[harvest] {source} ok: {new} new / {len(items)} announcements")
        # 全市場的 INV-3 報告（盲點修法 §1 第 4 條）：名冊外幾則、代號解析不出幾則——逐檔各自的報告沒有意義，以前整份丟掉
        _accepted, report = select_tickers(rows, market_tickers)
        leads.record_run(store, source=f"{leads.MOPS_BATCH_SOURCE_PREFIX}{market}", result="ok", new=0,
                         run_at=seen_at, filter_report=report)
        print(f"[harvest] mops {market} 全市場：{report}")
    # 回補（#148）放在當日那一批之後：它出什麼事都不得改動上面已記的當日紀錄
    summary = harvest_mops_history(config, store, tickers, seen_at=seen_at)
    if summary:
        print(f"[harvest] mops 歷史重訊回補：{summary}")


def _iso_date(value: object) -> date | None:
    try:
        return date.fromisoformat(str(value or "")[:10])
    except ValueError:
        return None


def _months_between(start: date, end: date) -> list[tuple[int, int]]:
    """`start` 到 `end`（含）跨過的每個西元年月。"""
    months: list[tuple[int, int]] = []
    year, month = start.year, start.month
    while (year, month) <= (end.year, end.month):
        months.append((year, month))
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return months


def _mops_history_order(tickers: list[str]) -> list[str]:
    """90 天回補的先後：有現行敘事的先（研究正在讀它們——#148 的三則都是讀敘事時手查才發現漏了），其餘照代號。
    敘事讀不到只是沒有先後，不擋回補。"""
    try:
        from engine_b.routine_config import narrative_tickers

        first = narrative_tickers()
    except Exception as exc:  # noqa: BLE001 — 讀不到敘事只少一個排序鍵
        print(f"[harvest] mops 回補讀不到現行敘事（照代號排）：{exc}", file=sys.stderr)
        first = frozenset()
    return sorted(tickers, key=lambda ticker: (ticker not in first, ticker))


def _mops_history_plan(store: dict, tickers: list[str], section: dict,
                       today: date) -> list[tuple[str, date, str]]:
    """每檔這輪的 `(代號, 起日, 種類)`。種類：`routine`＝做過 90 天回補，回看幾天（上次完整補到的日子更早就從那天起）；
    `initial`＝這輪做 90 天回補；`waiting`＝還沒輪到 90 天回補，這輪先回看幾天。回看的排前面——說明額度先給最近漏的。"""
    lookback = timedelta(days=int(section["lookback_days"]))
    floor = today - timedelta(days=int(section["backfill_days"]))
    plan: list[tuple[str, date, str]] = []
    never: list[str] = []
    for ticker in tickers:
        state = leads.get_source_state(store, f"{leads.MOPS_HISTORY_SOURCE_PREFIX}{ticker}")
        if not state.get("backfill_from"):
            never.append(ticker)
            continue
        start = today - lookback
        covered = _iso_date(state.get("covered_through"))
        if covered is not None and covered - timedelta(days=1) < start:
            start = covered - timedelta(days=1)   # 中間有幾天沒補完（daily 沒跑、說明沒抓到）：從那天接著補
        plan.append((ticker, max(start, floor), "routine"))
    ordered = _mops_history_order(never)
    per_run = int(section["backfill_tickers_per_run"])
    plan += [(ticker, max(today - lookback, floor), "waiting") for ticker in ordered[per_run:]]
    return plan + [(ticker, floor, "initial") for ticker in ordered[:per_run]]


def _mops_history_ticker(store: dict, ticker: str, start: date, kind: str, today: date, *,
                         budget: list[int], seen_at: str | None) -> dict[str, int]:
    """一檔的回補：列出起日到**昨天**的每個月 → 窗內池裡沒有的抓說明、照每日那條路登記。回傳這檔的計數（寫進 `filter`）。
    列表抓不到就 raise（呼叫端記失敗）；說明沒抓到不 raise——算進計數，這檔這輪不算補完。`budget` 是整輪共用的說明額度。

    ⚠ 窗只到昨天：今天發的重訊是明天當日批次的份——回補先登記的話，明天那一批抓到時變成「池裡已有」，「補進每日漏抓的」
    就把還沒輪到的算成漏抓（L12：一個計數兩種意思）。今天的明天沒進池，後天的回看自己會補。"""
    from fetchers.mops_open_data import fetch_announcement_detail, fetch_announcement_history

    end = today - timedelta(days=1)
    rows = [row for year, month in _months_between(start, end)
            for row in fetch_announcement_history(ticker, year, month)]
    window = sorted((row for row in rows if start.isoformat() <= str(row.get("spoke_date") or "") <= end.isoformat()),
                    key=lambda row: (str(row.get("spoke_date")), str(row.get("spoke_time") or "")), reverse=True)
    counts = {"listed": len(rows), "in_window": len(window), "in_pool": 0, "registered": 0, "deferred": 0,
              "detail_failed": 0}
    errors: list[str] = []
    provenance = {"source_class": "primary", "company_id": _registry_company(ticker)}
    source = f"{leads.MOPS_HISTORY_SOURCE_PREFIX}{ticker}"
    for row in window:
        if leads.lead_id_for(announcements_to_leads(ticker, [row])[0]["url"]) in store["leads"]:
            counts["in_pool"] += 1     # 每日那條或前一輪回補登記過：同一把去重鍵，不抓說明、不重登
            continue
        if budget[0] <= 0:
            counts["deferred"] += 1
            continue
        budget[0] -= 1
        try:
            full = fetch_announcement_detail(row)
        except Exception as exc:  # noqa: BLE001 — 一則說明壞掉不吃掉這檔其他則
            counts["detail_failed"] += 1
            print(f"[harvest] {source} {row.get('spoke_date')} {row.get('spoke_time')} 說明沒抓到：{exc}",
                  file=sys.stderr)
            continue
        item = announcements_to_leads(ticker, [full])[0]
        if not _register_all(store, f"mops:{ticker}", [item], seen_at, errors=errors, provenance=provenance):
            continue
        counts["registered"] += 1
        try:
            leads.annotate_refs(store, leads.lead_id_for(item["url"]),
                                refs={"mops_history_query": full["history_query"]})
        except ValueError as exc:
            print(f"[harvest] {source} 重抓參數沒記上：{exc}", file=sys.stderr)
    complete = not counts["deferred"] and not counts["detail_failed"]
    if complete and kind != "waiting":
        fields = {"covered_through": end.isoformat()}
        if kind == "initial":
            fields["backfill_from"] = start.isoformat()
        leads.set_source_state(store, source, **fields)
    counts.update(window_days=(end - start).days + 1, initial=int(kind == "initial"),
                  awaiting_backfill=int(kind == "waiting" or (kind == "initial" and not complete)),
                  provenance_errors=len(errors))
    return counts


def harvest_mops_history(config: dict, store: dict, tickers: list[str], *, seen_at: str | None = None,
                         today: date | None = None) -> dict[str, int]:
    """台股重訊回補（failure log #148）。當日批次只有前一營業日——漏抓那天、或公司進監看範圍之前的，以前永久不在池裡
    （金居 9-14／10-16、高力 10-20 都是讀敘事時逐檔手查才找到）；MOPS 歷史重訊逐公司逐月永久可查（L10），所以：

    ①每檔每天回看 `lookback_days`（到昨天為止——今天的是明天當日批次的份）；上次完整補到的日子更早就從那天起，
      最多 `backfill_days`。
    ②還沒做過 `backfill_days` 回補的（新進範圍；上線那天是全部）每輪最多 `backfill_tickers_per_run` 檔、有現行敘事的先，
      其餘這輪先回看幾天、排下輪。
    ③窗內池裡已有的（同一把去重鍵）不抓說明、不重登；沒有的抓說明（每輪最多 `detail_fetch_per_run` 則）後照每日那條路
      登記（`mops:<代號>`、一手、公司由名冊解析），refs 記重抓參數。說明沒抓到的那檔這輪不算補完，下輪從同一天再來（INV-2）。

    每檔每輪記一筆 `mops-history:<代號>`：ok 帶計數（`filter`），抓不到記 fetch_failed／parse_failed——心跳段 1 的失敗清單
    自己點名、回補那一行加總計數。連續 `MOPS_HISTORY_CONSECUTIVE_FAILURES` 檔抓不到（代號不存在不算）就停打這台主機，
    其餘照記失敗、`filter.not_attempted=1`（「沒打」與「打了沒拿到」分開數，L12）。回傳本輪加總。"""
    section = (config.get("mops_watch") or {}).get("history")
    watched = sorted({str(t).strip().upper() for t in tickers or () if str(t).strip()})
    if not section or not watched:
        return {}
    from fetchers.mops_open_data import MopsHistoryError, MopsOpenDataError

    today = today or datetime.now(MOPS_CALENDAR).date()
    totals: Counter = Counter()
    try:
        plan = _mops_history_plan(store, watched, section, today)
    except Exception as exc:  # noqa: BLE001 — 排不出計畫也要每檔留一筆失敗，不得安靜跳過整段（INV-3）
        for ticker in watched:
            leads.record_run(store, source=f"{leads.MOPS_HISTORY_SOURCE_PREFIX}{ticker}", result="fetch_failed",
                             new=0, run_at=seen_at, failure_class="unknown")
        print(f"[harvest] mops 歷史重訊回補排不出計畫：{type(exc).__name__}: {exc}", file=sys.stderr)
        return {"failed": len(watched)}
    budget = [int(section["detail_fetch_per_run"])]
    streak, halted = 0, None
    for ticker, start, kind in plan:
        source = f"{leads.MOPS_HISTORY_SOURCE_PREFIX}{ticker}"
        if halted is not None:
            leads.record_run(store, source=source, result=halted[0], new=0, run_at=seen_at,
                             failure_class=halted[1], filter_report={"not_attempted": 1})
            totals["not_attempted"] += 1
            continue
        try:
            counts = _mops_history_ticker(store, ticker, start, kind, today, budget=budget, seen_at=seen_at)
        except Exception as exc:  # noqa: BLE001 — 網路、版型、代號都在這裡；記下來，不讓一檔吃掉整輪
            if isinstance(exc, MopsHistoryError):
                result, failure = exc.result, exc.failure_class
            else:   # 抓取層包好的網路錯誤是 transport；其他例外是程式自己的問題，不冒充網路
                result, failure = "fetch_failed", classify_access_failure(
                    exc, default="transport_failure" if isinstance(exc, (MopsOpenDataError, OSError)) else "unknown")
            leads.record_run(store, source=source, result=result, new=0, run_at=seen_at, failure_class=failure)
            print(f"[harvest] {source} {result}（{failure}）：{exc}", file=sys.stderr)
            totals["failed"] += 1
            streak = streak if failure == "not_found" else streak + 1
            if streak >= MOPS_HISTORY_CONSECUTIVE_FAILURES:
                halted = (result, failure)
                print(f"[harvest] MOPS 歷史重訊連續 {streak} 檔抓不到，本輪其餘不再打這台主機（照記失敗）",
                      file=sys.stderr)
            continue
        streak = 0
        errors = counts.pop("provenance_errors", 0)
        leads.record_run(store, source=source, result="ok", new=counts["registered"], run_at=seen_at,
                         provenance_errors=errors, filter_report=counts)
        for key in ("registered", "in_pool", "deferred", "detail_failed", "awaiting_backfill"):
            totals[key] += counts[key]
        totals["ok"] += 1
        print(f"[harvest] {source} ok（{kind} {start}～{today - timedelta(days=1)}）：補進 {counts['registered']}／窗內 "
              f"{counts['in_window']}（池裡已有 {counts['in_pool']}、說明待抓 {counts['deferred']}、"
              f"說明沒抓到 {counts['detail_failed']}）")
    return dict(totals)


def run(config: dict, store: dict, *, seen_at: str | None = None) -> dict:
    harvest_feeds(config, store, seen_at=seen_at)
    harvest_x(config, store, seen_at=seen_at)
    harvest_edgar(config, store, seen_at=seen_at)
    harvest_mops(config, store, seen_at=seen_at)
    return store


def main() -> int:
    ap = argparse.ArgumentParser(description="Daily harvest：RSS ＋ EDGAR watch → pending leads")
    ap.add_argument("--config", default=str(DEFAULT_CONFIG_PATH))
    ap.add_argument("--leads", default=str(leads.DEFAULT_LEADS_PATH))
    ap.add_argument("--dry-run", action="store_true", help="只印，不寫檔")
    ap.add_argument(
        "--refresh-x-lead",
        metavar="LEAD_ID",
        help="只重抓指定既有 X lead，補全文與圖片，不跑一般 harvest",
    )
    ap.add_argument(
        "--backfill-x-handle",
        metavar="HANDLE",
        help="分頁回補具名 X 帳號的 bounded 時間窗，不推進 daily since_id",
    )
    ap.add_argument("--days", type=int, default=30, help="X backfill 天數（1–90）")
    ap.add_argument(
        "--max-posts",
        type=int,
        default=200,
        help="X backfill 最多讀取貼文數＝成本硬上限（5–1000）",
    )
    ap.add_argument("--campaign-id", help="X backfill 研究 campaign ID")
    ap.add_argument("--start-at", help="覆寫 backfill 起點（RFC3339 UTC）")
    ap.add_argument("--end-at", help="覆寫 backfill 終點（RFC3339 UTC）")
    ap.add_argument(
        "--requeue-no-go",
        action="store_true",
        help="保留舊 triage receipt 後，把時間窗內 triaged_no_go 重新排入 triage",
    )
    ap.add_argument(
        "--include-replies",
        action="store_true",
        help="X backfill 納入 replies／thread continuations；仍排除 retweets",
    )
    args = ap.parse_args()

    if not args.dry_run:
        from engine_b.writer_lock import WriterOwnerRefused, official_path, require_writer

        # Daily 與互動補抓都必須已由外層取得鎖。缺少借用憑據時不得另開排程鎖。
        if official_path(Path(args.leads)):
            try:
                require_writer()
            except WriterOwnerRefused as exc:
                print(json.dumps({"status": "writer_lock_held", "reason": str(exc)},
                                 ensure_ascii=False), file=sys.stderr)
                return 3
    config = load_config(args.config)
    store = leads.load(args.leads)
    if args.refresh_x_lead:
        if args.dry_run:
            config.setdefault("x_accounts", {})["cache_media"] = False
        try:
            refreshed = refresh_x_lead(config, store, args.refresh_x_lead)
        except (ValueError, OSError, RuntimeError) as exc:
            print(f"[harvest] X lead refresh_failed: {exc}", file=sys.stderr)
            return 1
        if not args.dry_run:
            leads.save(store, args.leads)
        print(
            f"[harvest] X lead refreshed: {args.refresh_x_lead} "
            f"text={len(refreshed.get('raw_text') or '')} chars "
            f"media={len(refreshed.get('media') or [])}"
        )
        return 0

    if args.backfill_x_handle:
        if args.dry_run:
            config.setdefault("x_accounts", {})["cache_media"] = False
            print(
                "[harvest] 注意：X backfill --dry-run 仍會消耗 Post reads；"
                "僅不寫 leads／media。",
                file=sys.stderr,
            )
        try:
            start_at = (
                datetime.fromisoformat(args.start_at.replace("Z", "+00:00"))
                if args.start_at
                else None
            )
            end_at = (
                datetime.fromisoformat(args.end_at.replace("Z", "+00:00"))
                if args.end_at
                else None
            )
            receipt = backfill_x_handle(
                config,
                store,
                args.backfill_x_handle,
                days=args.days,
                max_posts=args.max_posts,
                campaign_id=args.campaign_id,
                requeue_no_go=args.requeue_no_go,
                include_replies=args.include_replies,
                start_at=start_at,
                end_at=end_at,
            )
        except (ValueError, OSError, RuntimeError) as exc:
            print(f"[harvest] X backfill_failed: {exc}", file=sys.stderr)
            return 1
        if not args.dry_run:
            leads.save(store, args.leads)
        print(json.dumps(receipt, ensure_ascii=False, sort_keys=True))
        return 0

    before = len(store["leads"])
    run(config, store)
    if not args.dry_run and Path(args.leads).resolve() == leads.DEFAULT_LEADS_PATH.resolve():
        from crons import threads_pilot
        require_writer()
        threads_pilot.harvest(store)
        require_writer()
        from engine_b import company_sweep, event_watch, watch_poll
        from identity.registry import get_registry
        try:
            recovered = company_sweep.receive(store, watch_poll.OUT_DIR, event_watch._today(), get_registry())
            print(f"[harvest] 公司公告輪查 {recovered}", file=sys.stderr)
        except (OSError, KeyError, TypeError, ValueError) as exc:
            print(f"[harvest] 公司公告輪查未完成 {exc}", file=sys.stderr)
        require_writer()
    added = len(store["leads"]) - before

    if args.dry_run:
        print(f"[harvest] dry-run：會新增 {added} 筆 lead（未寫檔）")
        return 0
    leads.save(store, args.leads)
    print(f"[harvest] 完成：新增 {added} 筆 lead，總計 {len(store['leads'])} 筆")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

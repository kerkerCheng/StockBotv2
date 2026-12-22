"""語意預篩（Phase 1 Step 1.4；C7）：daily 的 ⑩a／⑩c——程式抓全文、程式驗證 LLM 的標旗提議。

**預篩只標旗、不判定**（G7）：標旗不改 watch 狀態、不減少「未檢 N」，判定只在互動（`event_watch judge`）。
Phase 9E Step 9E.5 起判定佇列**預設不印**預篩結論（判定要獨立才算數），每一筆標旗多記一格「程式會不會歸位」（`settle`，
影子：只記、不做）。LLM（⑩b，`claude -p` 零工具）只看得到程式塞進 prompt 的條件原文與全文。

2026-10-27（failure log #96）起也預篩**擋下的追源／讀圖叫醒**（`event_watch.wake_screen`）：條件由 `wake_condition`
組（追源讀停放時寫的觸發條件、讀圖讀節點）。標旗只決定放不放行——標「可能觸及」「看不出」交給原 consumer，
標「無關」仍擋著等互動 `wake-judge` 確認；狀態照樣不在這裡改。

- ⑩a `prepare`：單位是 **(等待, 文件) 配對**（Phase 9E Step 9E.4；之前每條等待只看叫醒它的那一則，同一刻比中的
  其他文件進了 `consumed_leads` 就再也沒人看——failure log #209）：醒著的語意等待與擋下的追源／讀圖叫醒，這一次醒來
  還沒判、還沒標旗的每一份，加上醒著之後才到、此刻比得到的（`screen_pairs`）。照（醒來時間、文件）排，同一份文件的排在一起。
  沒有 fetcher 的計 `no_fetcher`；**沒有份數上限**（每日硬上限改成 ⑩b 的時限 `llm.prescreen_total_minutes`），
  抓全文有時限（`prescreen_fetch_minutes`，到了不再抓新的、計 `fetch_time_limit`）。
  抓不到計數 `no_text`、不進批次、**不拿標題充數**；全文存 `library/private/semantic_text/<lead_id>.txt`，
  存檔通過原件核對才重用；**不再截斷**——超過 `prescreen_segment_chars` 就切成重疊的幾段，一段一筆、各自呼叫，⑩c 照寫死的規則合併。
- 全文來源：EDGAR 主文件（`www.sec.gov`，URL 就是主文件；6-K／8-K 另照索引頁 Type 欄抓 EX-99.x 附件、放在前面——
  2026-10-27 failure log #105：主文件只是封面）、MFN 公告頁（`mfn.se`，
  **只取公告頁文字、不抓 `mb.cision.com` 的附件、不寫 `out_dir`**——`fetchers/mfn.py:fetch_release` 會做那些事，
  所以不用它；第 4 輪 N4-8）、harvest 登記的一手 feed **同主機**的公司新聞頁（2026-10-27 #96；不新增對外主機、
  UA 不帶聯絡信箱）。MOPS 重訊與 X 貼文本來就有 `raw_text`，直接用。
- ⑩c `apply`：批次與結果的 `run_id` 相同且等於參數，否則一則都不寫；壞 JSON、沒有結果檔 → 一則都不寫、exit 非零；
  逐則驗 `(watch_id, lead_id)` 在本批、不重複、verdict 在封閉字彙內、`likely_touches` 必帶 quote 且
  quote 是存檔全文的**逐字子字串**（兩邊用同一個空白正規化；L18：標籤要指得回原文）——不合格的拒收並計數。
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, NamedTuple
from urllib.parse import urlsplit

from engine_b import event_watch as ew

TEXT_DIR = Path("library/private/semantic_text")
#: 主文件常常只是封面、內容在附件 EX-99.x 的表單（failure log #105）；form_type 不明的也照抓附件。
EXHIBIT_FORMS = frozenset({"6-K", "8-K"})
_EDGAR_PATH = re.compile(r"^/Archives/edgar/data/(?P<cik>\d+)/(?P<acc>\d{10,20})/(?P<doc>[^/]+)$")


def normalize_whitespace(text: str | None) -> str:
    """引文比對的正規化——**只處理空白**（HTML 轉文字與 LLM 回的 quote 換行、空白數可能不同）。
    不做更寬的正規化：放寬解析 ≠ 放寬判準（L15）。"""
    return " ".join(str(text or "").split())


def parse_edgar_url(url: str) -> tuple[str, str, str] | None:
    """EDGAR lead URL（主文件）→ (cik, accession, primary_doc)。

    `xslF…` 路徑是持股申報的 XSL 呈現（Form 3／4／5），**明確缺席**：語意 watch 本來就排除持股申報，
    這裡再擋一次，不去抓一份 XML 樣式頁當全文。"""
    parts = urlsplit(str(url or ""))
    if parts.netloc != "www.sec.gov":
        return None
    path = parts.path
    if "/xslF" in path:
        return None
    match = _EDGAR_PATH.match(path)
    if not match:
        return None
    return match["cik"], match["acc"], match["doc"]


#: inline XBRL filing 轉文字後，前段是隱藏的 `ix:header`（taxonomy URL、context id）——2026-09-24 實測
#: 三份 10-Q 的封面分別在第 8.6k／23.9k／33.9k 字才開始，而預篩當時只取前 6 萬字（9E.4 起改分段、不截斷；表頭照樣先切掉）。
_COVER_START = "UNITED STATES SECURITIES AND EXCHANGE COMMISSION"
#: 同一串字、字之間容許任何空白：2026-10-08 起 EDGAR 走共用文字化（區塊元素各自一行，failure log #5），封面常是
#: 「UNITED STATES」「SECURITIES AND EXCHANGE COMMISSION」兩個段落——不放寬就會找不到、整段表頭留在預篩的字數裡。
_COVER_START_RE = re.compile(r"\s+".join(map(re.escape, _COVER_START.split())))


def strip_xbrl_header(text: str | None) -> str | None:
    """從封面（`UNITED STATES SECURITIES AND EXCHANGE COMMISSION`，字間空白不拘）起算；找不到就原樣回傳（不猜）。
    只切掉前面的機器表頭，不動正文——引文比對仍對存檔的這一份做。"""
    if not text:
        return text
    match = _COVER_START_RE.search(text)
    return text[match.start():] if match and match.start() > 0 else text


def fetch_mfn_text(url: str, *, session: Any = None) -> str:
    """MFN 公告頁 → 正文文字。**只連 `mfn.se`**、不抓附件、不寫檔。"""
    from fetchers.mfn import _session, parse_release_page
    from fetchers.utils import rate_sleep

    if urlsplit(url).netloc != "mfn.se":
        raise ValueError(f"不是 mfn.se 的公告頁：{url}")
    http = session or _session()
    resp = http.get(url, timeout=30)
    resp.raise_for_status()
    rate_sleep()
    return str(parse_release_page(resp.text)["text"])


#: 公司自家新聞頁的 User-Agent——**不帶聯絡信箱**（harvest 的 `_UA` 帶，這條路不沿用）。
PAGE_UA = "StockBotv2 research (contact via repo owner)"
HARVEST_CONFIG = Path("crons/harvest_config.json")


def primary_page_feeds(config_path: Path | None = None) -> dict[str, dict[str, Any]]:
    """取文與本機交接共用登記。僅接受能唯一核對的一手官網來源。"""
    try:
        config = json.loads(Path(config_path or HARVEST_CONFIG).read_text(encoding="utf-8"))
        feeds = config.get("feeds", [])
        if not isinstance(feeds, list):
            return {}
        out = {}
        seen = set()
        for feed in feeds:
            source = feed.get("source")
            if not isinstance(source, str) or not source:
                continue
            if source in seen:
                out.pop(source, None)
                continue
            seen.add(source)
            if feed.get("source_class") != "primary" or source.startswith(("mfn:", "edgar:", "mops:")):
                continue
            host = urlsplit(feed["url"]).netloc
            if host:
                out[source] = dict(host=host, company_id=feed.get("company_id"), url=feed["url"])
        return out
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def primary_feed_hosts(config_path: Path | None = None) -> dict[str, str]:
    """只連 harvest 本來就每天連的主機（#96）。"""
    return {key: feed["host"] for key, feed in primary_page_feeds(config_path).items()}


def fetch_page_text(url: str, *, opener: Callable[..., Any] | None = None) -> str:
    """公司新聞頁 → 文字（共用 `fetchers.utils.html_to_text`）。不抓附件、不寫 `out_dir`。"""
    from urllib.request import Request, urlopen

    from fetchers.utils import html_to_text, rate_sleep

    with (opener or urlopen)(Request(url, headers={"User-Agent": PAGE_UA}), timeout=30) as resp:
        if hasattr(resp, "geturl") and resp.geturl() != url:
            raise ValueError("官網回應已轉往不同原件")
        html = resp.read().decode("utf-8", errors="replace")
    rate_sleep()
    return html_to_text(html)


class _PageFetch(NamedTuple):
    """只有這個取文入口能證明抓的是登記官網，收件摘要不會經過它。"""
    url: str
    source: str

    def __call__(self):
        return fetch_page_text(self.url)


def _page_fetch(lead):
    from engine_b.research_handoff import _document

    url = str(lead.get("url") or "")
    address = urlsplit(url)
    if address.scheme != "https" or address.netloc in {"www.sec.gov", "mfn.se"}:
        return None
    feeds = primary_page_feeds()
    feed = feeds.get(lead.get("source"))
    if not feed or feed["host"] != address.netloc:
        return None
    fingerprint, _ = _document(lead, feeds, datetime.now(timezone.utc))
    return _PageFetch(url, fingerprint)


def _page_record(source, meta):
    from engine_b.lead_state import digest

    return digest(["primary_page", source, meta["lead_id"], meta["source_url"], meta["sha256"], meta["fetched_at"]])


def _page_receipt(path, source, text):
    """把這一批實際用到的取件收據綁進輸入。缺舊收據時不由文字重造。"""
    try:
        meta = path.with_suffix(".json")
        if not meta.is_symlink():
            info = json.loads(meta.read_text(encoding="utf-8"))
            if (info["sha256"] == hashlib.sha256(text.encode("utf-8")).hexdigest()
                    and info["primary_page"] == _page_record(source, info)):
                return info["primary_page"]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def inline_body(lead: Mapping[str, Any]) -> str | None:
    """只有取文路徑本身使用收件全文時才對 raw_text，網頁摘要不能取代申報書。"""
    text = str(lead.get("raw_text") or "")
    if not text.strip():
        return None
    source = str(lead.get("source") or "")
    if source.startswith("mops:"):
        return text
    url = urlsplit(str(lead.get("url") or ""))
    if url.netloc in ("www.sec.gov", "mfn.se"):
        return None
    host = primary_feed_hosts().get(source)
    return None if host and url.netloc == host and url.scheme == "https" else text


def fetcher_for(lead: Mapping[str, Any]) -> Callable[[], str | None] | None:
    """這則 lead 有沒有取全文的方法。None＝沒有 fetcher（計 `no_fetcher`、不佔名額）。

    順序：MOPS 重訊自帶全文 → EDGAR 主文件 → MFN 公告頁 → harvest 一手 feed 同主機的公司新聞頁 →
    其他自帶 `raw_text` 的（X 貼文本身就是全文；只有 `related_entity_signal` 的追源叫醒會用到——語意 watch 只認一手）。"""
    url = str(lead.get("url") or "")
    body = inline_body(lead)
    if body is not None:
        return lambda: body
    if urlsplit(url).netloc == "www.sec.gov":
        parsed = parse_edgar_url(url)
        if parsed is None:
            return None
        exhibits = wants_exhibits(lead)

        def edgar() -> str | None:
            from fetchers.edgar import fetch_filing_exhibits, fetch_filing_text

            main = strip_xbrl_header(fetch_filing_text(*parsed))
            if not exhibits:
                return main
            # 附件放前面：分類只看前幾千字（failure log #105：6-K 主文件只是封面，新聞稿在 EX-99.1）
            parts = [f"【附件 {kind}｜{doc}】\n{text}" for kind, doc, text in fetch_filing_exhibits(parsed[0], parsed[1])]
            if main and main.strip():
                parts.append(f"【主文件｜{parsed[2]}】\n{main}")
            return "\n\n".join(parts) or None

        return edgar
    if urlsplit(url).netloc == "mfn.se":
        return lambda: fetch_mfn_text(url)
    from engine_b.lead_state import original_limits_ok

    return _page_fetch(lead) if original_limits_ok(lead) else None


def _text_path(lead_id: str, text_dir: Path) -> Path:
    return Path(text_dir) / f"{lead_id}.txt"


def wants_exhibits(lead: Mapping[str, Any]) -> bool:
    """這則 lead 的全文要不要含 EX-99.x 附件：EDGAR 主文件、而且是 6-K／8-K 或 form_type 不明。"""
    if parse_edgar_url(str(lead.get("url") or "")) is None:
        return False
    form = str(lead.get("form_type") or "").upper().split("/")[0]
    return not form or form in EXHIBIT_FORMS


def cached_text(lead_id: str, lead: Mapping[str, Any], *, text_dir: Path = TEXT_DIR) -> str | None:
    """存檔的全文。沒存檔、或是 #105 之前只存了封面的 6-K／8-K（meta 沒有 `exhibits_checked`）回 None＝要重抓。

    2026-10-27 實測：GFS 10-14 6-K 的存檔 950 字，只有封面與「Exhibit 99.1 Press release」一行——預篩與分類讀到的都是它。
    重抓的新版仍逐字包含主文件（附件在前、主文件在後），已驗過的引文仍是子字串。"""
    path = _text_path(lead_id, text_dir)
    if not path.is_file():
        return None
    if wants_exhibits(lead):
        try:
            meta = json.loads(path.with_suffix(".json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            meta = {}
        if not meta.get("exhibits_checked"):
            return None
    body = inline_body(lead)
    if body is not None:
        # Windows 既有快取寫文字時會將 LF 轉成 CRLF。用原始位元組驗證，避免重複轉換。
        data = path.read_bytes()
        raw = body.encode("utf-8")
        return body if data in (raw, raw.replace(b"\n", b"\r\n")) else None
    if page := _page_fetch(lead):
        # 先核實取得方式再決定是否占用抓取時間。來源不明的舊檔不能替本輪省下一次取文。
        from engine_b.lead_state import original_limits_ok

        if not original_limits_ok(lead):
            return None
        return verified_body(Path(text_dir), lead_id, lead, page_source=page.source)
    return path.read_text(encoding="utf-8")


def load_or_fetch_text(lead_id: str, lead: Mapping[str, Any], *, text_dir: Path = TEXT_DIR,
                       fetch: Callable[[], str | None]) -> tuple[str | None, bool]:
    """(全文, 是否重用存檔)。已存檔（且不是只有封面的舊版，見 `cached_text`）就重用、不重抓；抓到空字串或失敗回 None。"""
    path = _text_path(lead_id, text_dir)
    cached = cached_text(lead_id, lead, text_dir=text_dir)
    if cached is not None:
        return cached, True
    try:
        text = fetch()
    except Exception as exc:  # noqa: BLE001 — 抓不到就是抓不到（計數），不得拿標題充數
        print(f"[prescreen] {lead_id} 抓全文失敗：{type(exc).__name__}: {exc}", file=sys.stderr)
        return None, False
    if not text or not str(text).strip():
        return None, False
    Path(text_dir).mkdir(parents=True, exist_ok=True)
    path.write_text(str(text), encoding="utf-8")
    meta = {"lead_id": lead_id, "source_url": lead.get("url"),
            "sha256": hashlib.sha256(str(text).encode("utf-8")).hexdigest(),
            "chars": len(str(text)), "fetched_at": datetime.now(timezone.utc).isoformat(),
            "exhibits_checked": wants_exhibits(lead)}
    if isinstance(fetch, _PageFetch) and fetch.url == meta["source_url"]:
        meta["primary_page"] = _page_record(fetch.source, meta)
    path.with_suffix(".json").write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n",
                                         encoding="utf-8")
    return str(text), False


def batch_text(data: bytes, expected: str) -> str:
    """同一份位元組供分段送出、逐字核引及交接核版。舊版 Windows 檔案可能寫了兩次 CR。"""
    lf = data.replace(b"\r\n", b"\n")
    for raw in (data, lf, lf.replace(b"\r", b"\n")):
        if raw.strip() and hashlib.sha256(raw).hexdigest() == expected:
            return raw.decode("utf-8")
    raise ValueError("全文與取文批次不符")


def read_batch_text(item):
    path = Path(str(item["text_path"]))
    if "text_sha256" in item:
        return batch_text(path.read_bytes(), item["text_sha256"])
    return path.read_text(encoding="utf-8")


def verified_body(directory, key, lead, expected=None, *, page_source=None, page_receipt=None):
    """核對存檔、原件與來源。給定指紋時嚴格限該版，否則讀已核的目前版本。"""

    if not re.fullmatch(r"lead_[0-9a-f]{32}", key):
        return None
    path = directory / f"{key}.txt"
    try:
        meta = path.with_suffix(".json")
        if path.is_symlink() or meta.is_symlink() or path.resolve().parent != directory.resolve():
            return None
        info = json.loads(meta.read_text(encoding="utf-8"))
        if (info.get("source_url") != lead.get("url") or info.get("lead_id") != key
                or wants_exhibits(lead) and info.get("exhibits_checked") is not True):
            return None
        if page_source is not None:
            from engine_b.lead_state import verified_first_seen

            fetched = datetime.fromisoformat(info["fetched_at"])
            if (info.get("primary_page") != _page_record(page_source, info)
                    or expected is not None and page_receipt != info["primary_page"]
                    or expected is not None and expected != info["sha256"]
                    or fetched > datetime.now(timezone.utc) or not verified_first_seen(lead, fetched)):
                return None
        data = path.read_bytes()
        # Windows 寫檔可能多轉一次 CRLF。只認還原後完全相同的原批雜湊。
        variants = (data, data.replace(b"\r\n", b"\n"))
        if not any(hashlib.sha256(v).hexdigest() == info.get("sha256") for v in variants):
            return None
        inline = inline_body(lead)
        if inline is not None and (inline.encode("utf-8") not in variants
                                   or hashlib.sha256(inline.encode("utf-8")).hexdigest() != info.get("sha256")):
            return None
        return batch_text(data, info["sha256"] if expected is None else expected)
    except (OSError, ValueError, AttributeError, KeyError, TypeError, OverflowError):
        pass
    return None


def judgment_digest(lead_id, lead, expected, quote=None):
    """查不到版本仍可研究，僅排除無法比較的量測。"""
    if not lead or lead.get("lead_id") != lead_id:
        return None
    # 先認同一版，含 Windows 已存檔的換行。否則核對目前原文，讓驗收分開列出換版。
    current = verified_body(TEXT_DIR, lead_id, lead, expected)
    if current is None and expected:
        current = verified_body(TEXT_DIR, lead_id, lead)
    if not current or (quote and normalize_whitespace(quote) not in normalize_whitespace(current)):
        return None
    return hashlib.sha256(current.encode("utf-8")).hexdigest()


def segment_spans(length: int, size: int, overlap: int) -> list[tuple[int, int]]:
    """全文的分段（Phase 9E Step 9E.4：不再截斷）：不超過 `size` 字就一段；超過就切成每段 `size` 字、相鄰段重疊 `overlap` 字。"""
    if length <= size:
        return [(0, length)]
    spans: list[tuple[int, int]] = []
    start = 0
    while True:
        end = min(start + size, length)
        spans.append((start, end))
        if end >= length:
            return spans
        start = end - overlap


def wake_condition(watch: Mapping[str, Any], leads: Mapping[str, Any]) -> str:
    """擋下的追源／讀圖叫醒在等什麼（#96）——給預篩看的條件。追源線索讀停放時寫的觸發條件（`trace_next_trigger`，
    沒寫就用 T2 的 query hint）；讀圖叫醒等的是「需求側客戶寫到這一層」。末句點名例行申報不算（誤醒的那幾型）。"""
    if watch.get("wake_lead"):
        lead = leads.get(str(watch["wake_lead"])) or {}
        waits = " ".join(str((lead.get("refs") or {}).get("trace_next_trigger")
                             or (watch.get("poll") or {}).get("query_hint") or "").split())
        title = " ".join(str(lead.get("title") or "").split())[:200]
        return (f"（停放中的追源線索在等的事）{waits or '（停放時沒寫觸發條件，只能看線索原題）'}｜線索原題：{title}｜"
                "這份新文件有沒有回答它在等的事；只是同一家公司的例行申報（治理、股權、董事、融資合約、會議通知、持股）不算")
    node = str(watch.get("wake_reading") or "")
    label = node.split(":", 1)[-1].replace("_", " ")
    return (f"（結構讀圖在等需求側客戶的新文件）讀圖節點 {node}（{label}）｜這份文件有沒有寫到這一層或這個產品的具體內容"
            "（用量、採購、供應商、認證、產能、規格、價格、技術路線）；只寫財務、治理、股權、融資合約的不算")


#: 配對的來處（Phase 9E Step 9E.4）：`current`＝現在輪到的那一份；`episode`＝同一刻比中、還沒輪到的；
#: `extra`＝醒著之後才到、此刻比得到的（標旗時一起併進這一次醒來）。
PAIR_KINDS = ("current", "episode", "extra")


def screen_pairs(data: Mapping[str, Any], leads: Mapping[str, Any]) -> list[dict[str, Any]]:
    """要預篩的 (等待, 文件) 配對（Phase 9E Step 9E.4：單位從「一條等待」改成「一對」）。

    醒著的語意等待：這一次醒來還沒判、也還沒標旗的每一份（`ew.pending_leads`）＋醒著之後才到、此刻比得到的
    （`ew.fresh_matches`，與 `check_watches` 同一套判準，L16）。擋下的追源／讀圖叫醒同理（追源只收 lead 仍停放的——
    在路上的 consume-fired 已直接回 active；同一刻比中、抓不到全文的那幾份不篩，輪到時照舊放行）。
    ⚠ 新舊以落地時刻切：9E.4 之前醒的沒有 `matched`，只有叫醒它的那一則——落地前就在 `consumed_leads` 的配對不在這裡。
    照（文件第一次出現的醒來時間、文件）排：同一份文件的排在一起，一次看完、全文只付一次。"""
    out: list[dict[str, Any]] = []
    for watch in data.get("watches") or []:
        if watch.get("status") != "fired":
            continue
        if watch.get("kind") == ew.SEMANTIC_KIND:
            condition, skip = str(watch.get("condition") or ""), set()
        elif ew.wake_screen(watch) in ew.WAKE_HELD_STATES:
            if watch.get("wake_lead") and (leads.get(str(watch["wake_lead"])) or {}).get("status") != "parked":
                continue
            condition = wake_condition(watch, leads)
            skip = {str(x) for x in (watch.get("woken_by") or {}).get("unfetchable") or ()}
        else:
            continue
        at = str((watch.get("woken_by") or {}).get("at") or "")
        now_lead = ew.current_lead(watch)
        for lead_id in ew.pending_leads(watch):
            if lead_id in skip or ew.pair_flag(watch, lead_id) is not None:
                continue
            out.append({"watch": watch, "condition": condition, "lead_id": lead_id, "at": at,
                        "pair": "current" if lead_id == now_lead else "episode", "shared": None})
        for lead_id, shared in ew.fresh_matches(watch, leads):
            out.append({"watch": watch, "condition": condition, "lead_id": lead_id, "at": at,
                        "pair": "extra", "shared": shared})
    first: dict[str, str] = {}
    for pair in out:
        first[pair["lead_id"]] = min(first.get(pair["lead_id"], pair["at"]), pair["at"])
    out.sort(key=lambda pair: (first[pair["lead_id"]], pair["lead_id"], pair["at"]))
    return out


def prepare(data: Mapping[str, Any], leads: Mapping[str, Any], *, run_id: str, text_dir: Path = TEXT_DIR,
            fetcher: Callable[[Mapping[str, Any]], Any] = fetcher_for,
            clock: Callable[[], float] | None = None) -> dict[str, Any]:
    """⑩a：每一對配對都進批次（**沒有份數上限**——每日硬上限改成 ⑩b 的時限，Phase 9E Step 9E.4）。
    抓全文有時限（`prescreen_fetch_minutes`）：到了就不再抓新的一份，已存檔的照用；沒抓的配對計 `fetch_time_limit`、下一輪重排。
    全文超過 `prescreen_segment_chars` 字就切成前後重疊的幾段（`segment_spans`），一段一筆、各自呼叫；不再截斷。"""
    import time

    cfg = ew.load_config()
    size, overlap = int(cfg["prescreen_segment_chars"]), int(cfg["prescreen_segment_overlap_chars"])
    budget = float(cfg["prescreen_fetch_minutes"]) * 60
    now = clock or time.monotonic
    started = now()
    pairs = screen_pairs(data, leads)
    counts = {"candidates": len(pairs), "no_fetcher": 0, "no_text": 0, "fetch_time_limit": 0,
              "reused_text": 0, "segmented": 0, "segments": 0, "documents": 0,
              "wakes": sum(1 for p in pairs if p["watch"].get("kind") != ew.SEMANTIC_KIND),
              **{f"pairs_{kind}": sum(1 for p in pairs if p["pair"] == kind) for kind in PAIR_KINDS}}
    items: list[dict[str, Any]] = []
    texts: dict[str, str | None] = {}
    from engine_b.research_handoff import snapshot
    handoff = snapshot(pairs, leads)
    for pair in pairs:
        watch, lead_id = pair["watch"], pair["lead_id"]
        lead = leads.get(lead_id) or {}
        fetch = fetcher(lead) if lead else None
        if fetch is None:
            counts["no_fetcher"] += 1
            continue
        if lead_id not in texts:
            if cached_text(lead_id, lead, text_dir=text_dir) is None and now() - started >= budget:
                counts["fetch_time_limit"] += 1          # 不記進 texts：同一份文件的其他配對也照數
                continue
            text, reused = load_or_fetch_text(lead_id, lead, text_dir=text_dir, fetch=fetch)
            texts[lead_id] = text
            if text is not None:
                # 登記、真正的取文方式和當時使用的原文都一致才留收據，一份只留一次。
                if isinstance(fetch, _PageFetch) and fetch.source == handoff["sources"][lead_id]:
                    if proof := _page_receipt(_text_path(lead_id, text_dir), fetch.source, text):
                        handoff.setdefault("pages", {})[lead_id] = proof
                counts["reused_text"] += int(reused)
                counts["segmented"] += int(len(text) > size)
        text = texts[lead_id]
        if text is None:
            counts["no_text"] += 1
            continue
        spans = segment_spans(len(text), size, overlap)
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        for k, (start, end) in enumerate(spans, 1):
            segment = k if len(spans) > 1 else None
            item = {"watch_id": watch["watch_id"], "lead_id": lead_id, "condition": pair["condition"],
                    "source_ref": watch.get("source_ref"), "text_path": str(_text_path(lead_id, text_dir)),
                    "text_sha256": digest, "pair": pair["pair"], "segment": segment, "segments": len(spans),
                    "start": start, "end": end, "doc_key": lead_id if segment is None else f"{lead_id}#{segment}",
                    # 9E.5：那一類公告（`ew.settle_class`）——⑩c 算「程式會不會歸位」時對退回清單用；不送進 prompt
                    "settle_class": ew.settle_class(lead)}
            if pair["pair"] == "extra":
                item["shared_entities"] = list(pair["shared"] or ())
            items.append(item)
    # 同一段（doc_key）的配對必須相鄰才同一批（daily 照 doc_key 分批）：先照文件、再照段排（穩定排序保住文件之間的先後）
    rank = {lead_id: n for n, lead_id in enumerate(dict.fromkeys(i["lead_id"] for i in items))}
    items.sort(key=lambda i: (rank[i["lead_id"]], i["segment"] or 0))
    counts["documents"] = len(rank)
    counts["segments"] = len({i["doc_key"] for i in items if i["segment"]})
    from engine_b.lead_state import digest as input_digest
    handoff["input_digest"] = input_digest([run_id, counts, items, handoff])
    return {"schema": "prescreen-batch-v2", "run_id": run_id,
            "run_date": datetime.now().astimezone().strftime("%Y-%m-%d"),
            "segment_chars": size, "overlap_chars": overlap, "items": items, "counts": counts,
            "handoff": handoff}


def cmd_prepare(*, run_id: str, out: Path) -> int:
    from engine_b.leads import load as load_leads

    out.unlink(missing_ok=True)
    data = ew.load_watches()
    batch = prepare(data, load_leads()["leads"], run_id=run_id)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(batch, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    c = batch["counts"]
    print(json.dumps({"status": "ok", "selected": len(batch["items"]), **c}, ensure_ascii=False))
    print(f"預篩批次 {len(batch['items'])} 筆（{c['documents']} 份文件；配對 {c['candidates']}：現在輪到的 {c['pairs_current']}、"
          f"同一刻比中的 {c['pairs_episode']}、醒著之後才到的 {c['pairs_extra']}；其中追源／讀圖叫醒 {c['wakes']}）"
          f"｜無 fetcher {c['no_fetcher']}｜無全文 {c['no_text']}｜抓全文時限到了沒抓 {c['fetch_time_limit']}"
          f"｜分段 {c['segmented']} 份（{c['segments']} 段）", file=sys.stderr)
    return 0


def merge_segments(verdicts: Mapping[int | None, Mapping[str, Any]], segments: int) -> dict[str, Any] | None:
    """一對配對各段的結論合併成一個標旗（Phase 9E Step 9E.4，規則寫死）：任一段可能觸及＝可能觸及（引文照舊逐字驗過）；
    每一段都說無關才是無關；其餘（有一段看不出）＝看不出。還有段沒回、也沒有一段說觸及 → None（這一對不標，下一輪重排）。"""
    ordered = [verdicts[k] for k in sorted(verdicts, key=lambda k: k or 0)]
    touched = next((v for v in ordered if v["verdict"] == "likely_touches"), None)
    if touched is not None:
        return dict(touched)
    if len(verdicts) < segments:
        return None
    if all(v["verdict"] == "likely_unrelated" for v in ordered):
        merged = dict(ordered[0])
        if segments > 1:
            merged["note"] = f"{merged.get('note') or ''}（{segments} 段都判無關）".strip()
        return merged
    return dict(next(v for v in ordered if v["verdict"] == "cannot_tell"))


def apply(data: dict[str, Any], batch: Mapping[str, Any], result: Mapping[str, Any], *,
          run_id: str, settle: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """驗證後只寫標旗（`ew.flag`，照配對存）。回傳摘要；`run_id` 不符 raise（一則都不寫）。
    分段的配對（9E.4）：一段一個提議（`segment` 照抄），逐段驗過再照 `merge_segments` 合成一個標旗。
    9E.5：每一筆標旗多記一格「程式會不會歸位」（`ew.settle_cell`；`settle` 沒給就讀設定檔）——**影子只記、不改任何狀態**。"""
    settle = settle if settle is not None else ew.load_config()["settle"]
    if not (result.get("run_id") == batch.get("run_id") == run_id):
        raise ValueError(f"run_id 不符：結果 {result.get('run_id')!r}／批次 {batch.get('run_id')!r}／參數 {run_id!r}")
    items = batch.get("items")
    flags = result.get("flags")
    if not isinstance(items, list) or not isinstance(flags, list):
        raise ValueError("批次的 items 或結果的 flags 不是 list")
    # 一段一筆：(watch_id, lead_id, 段號)；沒分段的段號是 None（9E.4 之前的批次沒有 segment 欄，照沒分段讀）
    in_batch: dict[tuple[str, str, int | None], Mapping[str, Any]] = {}
    for i in items:
        if isinstance(i, dict):
            in_batch[(str(i.get("watch_id")), str(i.get("lead_id")), i.get("segment") or None)] = i
    segments_of = {(w, l): int(i.get("segments") or 1) for (w, l, _s), i in in_batch.items()}

    def key_of(proposal: Mapping[str, Any]) -> tuple[str, str, int | None]:
        pair = (str(proposal.get("watch_id") or ""), str(proposal.get("lead_id") or ""))
        segment = proposal.get("segment")
        if segments_of.get(pair, 1) == 1:
            segment = None                      # 沒分段的那一對：段號不論回什麼都照一段讀
        return (*pair, segment if isinstance(segment, int) and not isinstance(segment, bool) else
                (None if segment is None else -1))

    seen: dict[tuple[str, str, int | None], int] = {}
    for proposal in flags:
        if isinstance(proposal, dict):
            seen[key_of(proposal)] = seen.get(key_of(proposal), 0) + 1
    by_verdict = {v: 0 for v in ew.PRESCREEN_VERDICTS}
    rejected: list[dict[str, str]] = []
    quote_rejected = 0
    accepted: dict[tuple[str, str], dict[int | None, dict[str, Any]]] = {}
    for proposal in flags:
        if not isinstance(proposal, dict):
            rejected.append({"pair": "?", "reason": "不是 object"})
            continue
        key = key_of(proposal)
        label = "／".join(str(k) for k in key if k is not None)
        verdict = proposal.get("verdict")
        if not key[0] or not key[1] or verdict is None:
            rejected.append({"pair": label, "reason": "缺 watch_id／lead_id／verdict"})
            continue
        if verdict not in ew.PRESCREEN_VERDICTS:
            rejected.append({"pair": label, "reason": f"verdict 不在字彙內：{verdict!r}"})
            continue
        if seen.get(key, 0) > 1:
            rejected.append({"pair": label, "reason": "duplicate"})
            continue
        item = in_batch.get(key)
        if item is None:
            rejected.append({"pair": label, "reason": "not_in_batch"})
            continue
        quote = proposal.get("quote")
        if verdict == "likely_touches" and not str(quote or "").strip():
            rejected.append({"pair": label, "reason": "likely_touches 缺引文"})
            quote_rejected += 1
            continue
        if str(quote or "").strip():
            try:
                text = read_batch_text(item)
            except (OSError, ValueError):
                text = ""
            if normalize_whitespace(quote) not in normalize_whitespace(text):
                rejected.append({"pair": label, "reason": "引文不是原文逐字"})
                quote_rejected += 1
                continue
        accepted.setdefault(key[:2], {})[key[2]] = {"verdict": str(verdict), "quote": quote or None,
                                                    "session_id": proposal.get("session_id"),
                                                    "note": proposal.get("note")}
    pairs = {(w, l): i for (w, l, _s), i in in_batch.items()}
    partial = 0
    settle_counts: dict[str, int] = {}
    for pair, verdicts in accepted.items():
        merged = merge_segments(verdicts, segments_of[pair])
        if merged is None:
            partial += 1
            continue
        item = pairs[pair]
        cell = ew.settle_cell(merged["verdict"], complete=len(verdicts) >= segments_of[pair],
                              cls=item.get("settle_class"), settle=settle)
        try:
            ew.flag(data, pair[0], lead_id=pair[1], verdict=merged["verdict"], quote=merged["quote"],
                    session_id=merged["session_id"], note=merged["note"],
                    attach=item.get("pair") == "extra", shared=item.get("shared_entities"), settle=cell,
                    text_sha256=item.get("text_sha256"))
        except ew.EventWatchError as exc:
            rejected.append({"pair": "／".join(pair), "reason": str(exc)})
            continue
        by_verdict[merged["verdict"]] += 1
        if cell is not None:
            settle_counts[cell["reason"]] = settle_counts.get(cell["reason"], 0) + 1
    answered = {key_of(p)[:2] for p in flags if isinstance(p, dict)}      # 回了（含被拒收的）就不算沒回，同 9E.4 之前
    # daily 沒送出去的（單批逾時／額度／壞 JSON 丟掉的那一批、時限到了沒跑的；daily_task 寫進結果檔 `unsent`）
    # 和「送了、模型沒回」分開數（INV-3）：兩種都留在還沒預篩、下一輪重排，原因不同
    unsent_reason: dict[tuple[str, str], str] = {}
    for u in result.get("unsent") or ():
        if isinstance(u, dict):
            unsent_reason.setdefault((str(u.get("watch_id")), str(u.get("lead_id"))), str(u.get("reason") or "?"))
    unsent = {p: r for p, r in unsent_reason.items() if p in pairs and p not in answered}
    not_answered = sorted("／".join(p) for p in set(pairs) - answered - set(unsent))
    unsent_by_reason: dict[str, int] = {}
    for reason in unsent.values():
        unsent_by_reason[reason] = unsent_by_reason.get(reason, 0) + 1
    return {"flagged": sum(by_verdict.values()), "by_verdict": by_verdict, "rejected": len(rejected),
            "quote_rejected": quote_rejected, "not_answered": len(not_answered), "partial_segments": partial,
            "segmented_pairs": sum(1 for n in segments_of.values() if n > 1),
            "unsent": len(unsent), "unsent_by_reason": unsent_by_reason,
            "settle_mode": settle.get("mode"), "settle_would": settle_counts.get("unrelated", 0),
            "settle_reasons": settle_counts,
            "rejections": rejected[:30], "unanswered": not_answered[:30]}


def cmd_apply(*, result_path: Path, batch_path: Path, run_id: str) -> int:
    def fail(message: str) -> int:
        print(json.dumps({"status": "error", "error": message}, ensure_ascii=False))
        print(f"prescreen-apply 一則都不寫：{message}", file=sys.stderr)
        return 1

    try:
        result = json.loads(result_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return fail(f"沒有結果檔：{result_path}")
    except (OSError, ValueError) as exc:
        return fail(f"結果檔讀不到或不是 JSON：{exc}")
    try:
        batch = json.loads(batch_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return fail(f"批次檔讀不到或不是 JSON：{exc}")
    if not isinstance(result, dict) or not isinstance(batch, dict):
        return fail("結果檔或批次檔不是 JSON object")
    data = ew.load_watches()
    try:
        summary = apply(data, batch, result, run_id=run_id)
    except (ValueError, ew.EventWatchError) as exc:      # 設定拒載（例如 settle.mode=on）也一則都不寫
        return fail(str(exc))
    ew.save_watches(data)
    counts = batch.get("counts") or {}
    v = summary["by_verdict"]
    print(json.dumps({"status": "ok", "summary": {**summary, "batch": len(batch.get("items") or []),
                                                    "no_text": counts.get("no_text"),
                                                    "no_fetcher": counts.get("no_fetcher"),
                                                    "segmented": counts.get("segmented"),
                                                    "fetch_time_limit": counts.get("fetch_time_limit")}},
                     ensure_ascii=False))
    print(f"預篩 {len(batch.get('items') or [])} 筆｜標旗 {summary['flagged']} 對（可能觸及 {v['likely_touches']}"
          f"／無關 {v['likely_unrelated']}／看不出 {v['cannot_tell']}）｜沒回 {summary['not_answered']} 對"
          f"｜沒送出 {summary['unsent']} 對（{summary['unsent_by_reason'] or '—'}，下一輪重排）"
          f"｜分段沒到齊 {summary['partial_segments']} 對｜無全文 {counts.get('no_text')}"
          f"｜無 fetcher {counts.get('no_fetcher')}｜分段 {counts.get('segmented')} 份｜拒收 {summary['rejected']}"
          f"｜抓全文時限到了沒抓 {counts.get('fetch_time_limit')}"
          f"｜歸位（{summary['settle_mode']}，只記不做）：程式會歸位 {summary['settle_would']} 對", file=sys.stderr)
    return 0

"""Pending leads 的封閉狀態機、URL-hash 去重、harvest 紀錄與 atomic 寫檔。

只依賴標準庫（Daily Approval Loop plan U1 的硬約束）。本機的
`library/leads/pending_leads.json` 是 authority；push 只是同步機制，cloud
routine 讀 pushed baseline、不回寫（plan KTD1／KTD4）。

不變式（plan R2）：任何 status 都不影響 evidence tier。狀態只是注意力
metadata，升格入圖仍走 lead-intake／source-trace／Research Action 核准。
"""
from __future__ import annotations

import sys as _sys

import hashlib
import json
import re
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping
from urllib.parse import urlsplit, urlunsplit

from access_failures import FAILURE_CLASSES
from engine_b.lead_refs import (
    PRIMARY_SOURCE_TIER,
    get_trace_status_registry,
    is_primary_source,
    validate_ref_updates,
)

SCHEMA_VERSION = "2"
_SUPPORTED_SCHEMA_VERSIONS = frozenset({"1", SCHEMA_VERSION})

_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_LEADS_PATH = _ROOT / "library" / "leads" / "pending_leads.json"

# 封閉狀態機（plan R2）。key = 現況，value = 允許轉移到的狀態集合。
#   pending → triaged_go | triaged_no_go
#   triaged_go → researching → action_prepared → applied
#   任何非終態 → parked；parked → pending（un-park 後重新 triage）
# applied 是終態（已入圖真相，不再轉出）。此處刻意不讓 applied → parked：
# 對「任何狀態可 parked」的字面唯一收窄，理由是 park 一筆已入圖的 lead 會
# 隱藏已完成事實；其餘所有狀態都可 park。
ALLOWED_TRANSITIONS: dict[str, frozenset[str]] = {
    "pending": frozenset({"triaged_go", "triaged_no_go", "parked"}),
    "triaged_go": frozenset({"researching", "parked"}),
    "researching": frozenset({"action_prepared", "parked"}),
    "action_prepared": frozenset({"applied", "parked"}),
    "triaged_no_go": frozenset({"parked"}),
    "applied": frozenset(),
    "parked": frozenset({"pending"}),
}

ALL_STATUSES: frozenset[str] = frozenset(ALLOWED_TRANSITIONS)

#: ⚠ `budget_exhausted` 刻意**不是** `fetch_failed`（2026-09-17，ROADMAP Phase 3）：
#: 它是「我們自己決定不抓」，不是「抓不到」。塞進 fetch_failed 會讓
#: `unresolved_harvest_failures` 把正常的預算保護當成待修復的故障，然後每天在健康段亮一次
#: ——一個永遠亮著的警報等於零鑑別力（L14-4「恆亮」）。
#: 它也**不是 ok**：ok 且 new=0 的意思是「抓了，沒有新東西」，而這裡根本沒抓
#: （L13-2：成功與沒發生不得在同一個訊號上同形）。
HARVEST_RESULTS: frozenset[str] = frozenset(
    {"ok", "fetch_failed", "parse_failed", "budget_exhausted"})
HARVEST_FAILURE_CLASSES: frozenset[str] = FAILURE_CLASSES
#: MOPS 全市場那一批的 harvest_log 來源前綴（2026-11-03 盲點修法 §1 第 4 條）：帶全市場的過濾報告（`filter`），
#: 心跳段 1 自己一行、不算一個來源。⚠ 不用 `mops:` 開頭——lead 來源判斷（`announcement_category` 等）認的是 `mops:`。
MOPS_BATCH_SOURCE_PREFIX = "mops-batch:"
#: MOPS 歷史重訊回補（failure log #148）的 harvest_log 來源前綴與 source_state 鍵前綴：每檔每輪一筆，帶回補的計數
#: （`filter`）。它算一個來源（抓不到要進段 1 的失敗清單），但回補登記的 lead 照樣是 `mops:<代號>`——同一則重訊不分
#: 每日抓到還是回補抓到。⚠ 同樣不用 `mops:` 開頭（理由同上）。
MOPS_HISTORY_SOURCE_PREFIX = "mops-history:"
#: 做深點名（使用者、互動或排程）共用同一種工單。
DEEP_DIVE_SOURCE = "directed:deep_dive"


class LeadStateError(ValueError):
    """非法狀態轉移或未知 lead。"""


#: lead 的來源宣告（Phase 1 Step 1.4；C2）：「這份文件是誰發的、是不是正式文件」在抓取那一刻就知道，
#: 由 harvest 的 feed 宣告（EDGAR／MOPS 由程式固定為 primary、公司由 ticker 經 registry 解析）寫成
#: lead **自己的頂層欄位**——不寫進 `entities`（那一欄會被兩條既有路徑只從文字重算並覆寫）、
#: **不看 triage 的 tier**（未 triage 一律不算一手、tier 是 LLM 給的、Form 4 因機械 FILTER 全帶 tier=1）。
#: 語意 watch（`semantic_condition`）只認這三欄；其他 kind 的判準一個字都不動。
SOURCE_CLASSES: tuple[str, ...] = ("primary", "secondary")


class LeadProvenanceError(ValueError):
    """來源宣告不合法（source_class 不在字彙內、company_id 不是 registry 解析得到的 co:*）。

    ⚠ 刻意是 `ValueError` 的子類，所以 harvest 的 `_register_all` 必須**在**泛用的
    `except ValueError: continue` 之前單獨接它——否則整批 lead 會被靜默跳過（INV-3）。"""


def validate_provenance(*, source_class: str | None, company_id: str | None,
                        form_type: str | None) -> dict[str, str]:
    out: dict[str, str] = {}
    if source_class is not None:
        if source_class not in SOURCE_CLASSES:
            raise LeadProvenanceError(f"source_class 必須是 {SOURCE_CLASSES} 之一：{source_class!r}")
        out["source_class"] = source_class
    if company_id is not None:
        from identity.registry import get_registry

        if not str(company_id).startswith("co:") or not get_registry().has_company(str(company_id)):
            raise LeadProvenanceError(f"company_id 不是 registry 解析得到的 co:*（INV-1，不憑名字猜）：{company_id!r}")
        out["company_id"] = str(company_id)
    if form_type is not None and str(form_type).strip():
        out["form_type"] = str(form_type).strip()
    return out


#: EDGAR lead 標題 `<TICKER> <FORM> filed <YYYY-MM-DD>[ [accession 末 6 碼]]`（`crons/harvest_leads.filings_to_leads`）。
#: FORM 可能帶空白（`SC 13G/A`），所以用非貪婪比對到 ` filed ` 為止。
_EDGAR_TITLE = re.compile(r"^(?P<ticker>\S+) (?P<form>.+?) filed \d{4}-\d{2}-\d{2}")


def edgar_form_from_title(title: str | None) -> str | None:
    """舊 EDGAR lead 沒存 `form_type`（harvest item 有、`register` 以前沒收）——回填時由標題取回。"""
    match = _EDGAR_TITLE.match(str(title or "").strip())
    return match.group("form").strip() if match else None


def backfill_provenance(store: dict[str, Any], *, feeds: Iterable[Mapping[str, Any]]) -> dict[str, int]:
    """替既有 lead 補來源宣告（Phase 1 Step 1.4；C2）。**冪等**：只補缺的欄位、不覆寫已有值。

    依據：feed 的宣告（`crons/harvest_config.json`）；`edgar:` 與 `mops:` 天生一手、公司由 ticker 經 registry
    解析（查不到留空，不猜；INV-1），EDGAR 另由標題取回 `form_type`；`x:` 為二手。其他來源（theme_scan／舊 weekly、decompose、
    手動…）沒有宣告可依，**不補**——它們不是 harvest 的 feed。回傳「每個來源補了幾筆」。
    """
    from identity.registry import get_registry

    registry = get_registry()
    declared = {str(f.get("source")): f for f in feeds if isinstance(f, Mapping)}
    counts: dict[str, int] = {}
    for lead in (store.get("leads") or {}).values():
        source = str(lead.get("source") or "")
        form = None
        if source in declared:
            klass, company = declared[source].get("source_class"), declared[source].get("company_id")
            bucket = source
        elif source.startswith("edgar:"):
            klass, company = "primary", registry.company_id_for_ticker(source.split(":", 1)[1])
            form = edgar_form_from_title(lead.get("title"))
            bucket = "edgar:*"
        elif source.startswith("mops:"):
            klass, company = "primary", registry.company_id_for_ticker(source.split(":", 1)[1])
            bucket = "mops:*"
        elif source.startswith("x:"):
            klass, company = "secondary", None
            bucket = "x:*"
        else:
            continue
        provenance = validate_provenance(source_class=klass, company_id=company, form_type=form)
        changed = False
        for key, value in provenance.items():
            if key not in lead:
                lead[key] = value
                changed = True
        if changed:
            lead["content_updated_at"] = _now()
            counts[bucket] = counts.get(bucket, 0) + 1
    return counts


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def normalize_url(url: str) -> str:
    """正規化 URL 供去重：小寫 scheme/host、去 fragment、去尾斜線。

    保留 path 與 query（EDGAR／RSS 常靠 query 或 accession 區分文件）。
    """
    cleaned = (url or "").strip()
    if not cleaned:
        raise ValueError("lead URL 不可為空")
    parts = urlsplit(cleaned)
    scheme = parts.scheme.lower()
    netloc = parts.netloc.lower()
    path = parts.path.rstrip("/")
    # fragment 丟棄；query 保留原樣
    return urlunsplit((scheme, netloc, path, parts.query, ""))


def lead_id_for(url: str) -> str:
    """URL content hash（正規化後 sha256），格式 lead_<32hex>。"""
    digest = hashlib.sha256(normalize_url(url).encode("utf-8")).hexdigest()
    return "lead_" + digest[:32]


def empty_store() -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "leads": {},
        "harvest_log": [],
        "source_state": {},
    }


def load(path: Path | str = DEFAULT_LEADS_PATH, *, require_existing: bool = False) -> dict[str, Any]:
    """登記第一筆可從空帳開始。交付盤點時缺帳不能算零。"""
    p = Path(path)
    from engine_b.registry_io import load as load_snapshot
    data = load_snapshot(p, {} if require_existing else empty_store())
    if require_existing and (not isinstance(data, dict) or not isinstance(data.get("leads"), dict)):
        raise ValueError("線索帳缺失或格式錯誤")
    if not isinstance(data, dict) or "leads" not in data:
        raise ValueError(f"leads store 格式非法：{p}")
    version = str(data.get("schema_version") or "1")
    if version not in _SUPPORTED_SCHEMA_VERSIONS:
        raise ValueError(f"leads store schema_version 不支援：{version}")
    # v2 只有 additive fields（raw_text／media），舊資料可 lazy migration。
    data["schema_version"] = SCHEMA_VERSION
    data.setdefault("leads", {})
    data.setdefault("harvest_log", [])
    # 各來源的增量抓取狀態（如 X 的 since_id／user_id 快取）。X API 是
    # pay-per-use（按回傳貼文數計費），since_id 讓每次只抓新貼文＝成本下限。
    data.setdefault("source_state", {})
    return data


def get_source_state(store: dict[str, Any], key: str) -> dict[str, Any]:
    return dict(store.setdefault("source_state", {}).get(key) or {})


def set_source_state(store: dict[str, Any], key: str, **fields: Any) -> dict[str, Any]:
    state = store.setdefault("source_state", {}).setdefault(key, {})
    state.update({k: v for k, v in fields.items() if v is not None})
    state["updated_at"] = _now()
    return state


def save(store: dict[str, Any], path: Path | str = DEFAULT_LEADS_PATH) -> None:
    """Atomic 寫檔（tempfile + fsync + os.replace），沿用 repo 慣例。"""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        dir=p.parent,
        prefix=f".{p.name}.stage-",
        suffix=".tmp",
        delete=False,
    )
    temp_path = Path(handle.name)
    try:
        with handle:
            # 每筆照舊獨立提交。避免整帳每個 JSON 片段各呼叫一次暫存檔的 write。
            handle.write(json.dumps(store, ensure_ascii=False, sort_keys=True, indent=2))
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        from engine_b.registry_io import replace
        replace(temp_path, p, store)
    finally:
        temp_path.unlink(missing_ok=True)


def register(
    store: dict[str, Any],
    *,
    source: str,
    url: str,
    title: str = "",
    raw_text: str | None = None,
    media: list[dict[str, Any]] | None = None,
    published_at: str | None = None,
    seen_at: str | None = None,
    source_class: str | None = None,
    company_id: str | None = None,
    form_type: str | None = None,
) -> tuple[str, bool]:
    """以 URL-hash upsert 一筆 lead；重抓只補內容，不覆寫狀態／triage。

    `source_class`／`company_id`／`form_type`（Phase 1 Step 1.4）：來源宣告，寫成頂層欄位；
    既有 lead 只補**缺的**，不覆寫已有值（冪等，與回填同一條規則）。驗證失敗 raise
    `LeadProvenanceError`——呼叫端必須單獨接（見該類別的說明）。

    回傳 (lead_id, is_new)。這是 harvest 去重的唯一入口——同一 URL 重複
    harvest 只註冊一次，狀態不倒退。X 等可取得全文的來源以 raw_text 保存
    原始換行，title 只做空白正規化；media 保存來源 metadata 與 private cache ref。
    """
    source = (source or "").strip()
    if not source:
        raise ValueError("lead 必須註明 source")
    lead_id = lead_id_for(url)
    leads = store["leads"]
    clean_title = (title or "").strip()
    clean_media = _clean_media(media)
    provenance = validate_provenance(source_class=source_class, company_id=company_id,
                                     form_type=form_type)
    if lead_id in leads:
        lead = leads[lead_id]
        # 舊件補登來源、公司或表單也會換掉交接原件，沿用一般補件的失效時間。
        enriched = any(key not in lead for key in provenance)
        for key, value in provenance.items():
            lead.setdefault(key, value)
        old_title = str(lead.get("title") or "")
        if (
            clean_title
            and len(clean_title) > len(old_title)
            and clean_title.startswith(old_title)
        ):
            lead["title"] = clean_title
            enriched = True
        if raw_text is not None:
            incoming_raw = str(raw_text)
            old_raw = lead.get("raw_text")
            if old_raw is None or (
                len(incoming_raw) > len(str(old_raw))
                and incoming_raw.startswith(str(old_raw))
            ):
                lead["raw_text"] = incoming_raw
                enriched = True
        if media is not None:
            merged = _merge_media(lead.get("media") or [], clean_media)
            if "media" not in lead or merged != lead.get("media"):
                lead["media"] = merged
                enriched = True
        if not lead.get("published_at") and published_at:
            lead["published_at"] = published_at
            enriched = True
        if enriched:
            lead["content_updated_at"] = _now()
            lead["entities"] = _entities_for(lead)
            lead["themes"] = _themes_for(lead)
        return lead_id, False
    lead = {
        "lead_id": lead_id,
        "source": source,
        "url": url.strip(),
        "title": clean_title,
        "published_at": published_at,
        "first_seen": seen_at or _now(),
        "status": "pending",
        "triage": None,
        "refs": {},
    }
    if raw_text is not None:
        lead["raw_text"] = str(raw_text)
    if media is not None:
        lead["media"] = clean_media
    lead.update(provenance)
    # 具名標的是 lead 之間唯一的確定性關聯鍵（URL hash 只認同一篇文章）。
    lead["entities"] = _entities_for(lead)
    lead["themes"] = _themes_for(lead)
    leads[lead_id] = lead
    return lead_id, True


def promote_search_title(lead, *, run_id, title, source, published_at, stamp):
    """同址的正式提議取代待查標題。先留舊版本，再用本次內容重建所有衍生欄位。"""
    from .lead_state import can_promote
    if not can_promote(lead) or not title.strip() or not run_id:
        raise LeadStateError("只能提升尚待查核且未補入其他原文的搜尋標題")
    lead["search_version"] = {k: lead[k] for k in ("title", "source", "published_at", "content_updated_at",
                                                  "entities", "themes") if k in lead}
    lead.update(title=title, source=source, published_at=published_at, content_updated_at=stamp,
                radar_promotion=run_id, radar_received_at=stamp)
    lead["entities"] = _entities_for(lead)
    lead["themes"] = _themes_for(lead)


def _entities_for(lead: dict[str, Any]) -> dict[str, list[str]]:
    from engine_b.entities import extract_entities

    return extract_entities(
        title=lead.get("title"),
        raw_text=lead.get("raw_text"),
        source=lead.get("source"),
    )


def _themes_for(lead: dict[str, Any]) -> dict[str, Any]:
    """第二層關聯鍵：已註冊主題的關鍵字比對（含反證詞）。"""
    from engine_b.themes import match_themes

    return match_themes(lead.get("title"), lead.get("raw_text"))


def _clean_media(media: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    if media is None:
        return []
    if not isinstance(media, list):
        raise ValueError("lead media 必須是 list")
    allowed = {
        "media_key", "type", "url", "preview_image_url", "alt_text",
        "width", "height", "duration_ms",
    }
    cache_allowed = {"local_path", "sha256", "bytes", "content_type"}
    cleaned: list[dict[str, Any]] = []
    for raw in media:
        if not isinstance(raw, dict) or not raw.get("media_key"):
            raise ValueError("每筆 media 必須有 media_key")
        item = {key: raw[key] for key in allowed if raw.get(key) is not None}
        item["media_key"] = str(raw["media_key"])
        cache = raw.get("cache")
        if cache is not None:
            if not isinstance(cache, dict):
                raise ValueError("media cache 必須是 object")
            item["cache"] = {
                key: cache[key] for key in cache_allowed if cache.get(key) is not None
            }
        cleaned.append(item)
    return cleaned


def _merge_media(
    existing: list[dict[str, Any]], incoming: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """依 media_key enrich，保留既有 cache，順序以最新 API attachments 為準。"""
    old_by_key = {str(item.get("media_key")): item for item in existing}
    merged: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in incoming:
        key = str(item["media_key"])
        combined = dict(old_by_key.get(key) or {})
        combined.update(item)
        merged.append(combined)
        seen.add(key)
    merged.extend(item for key, item in old_by_key.items() if key not in seen)
    return merged


def _require(store: dict[str, Any], lead_id: str) -> dict[str, Any]:
    lead = store["leads"].get(lead_id)
    if lead is None:
        raise LeadStateError(f"未知 lead：{lead_id}")
    return lead


def _stamp_source_routes_receipt(
    lead: Mapping[str, Any], cleaned_ref: dict[str, Any]
) -> None:
    """park 成「我沒拿到」型時，把「哪幾條路沒走」寫進 refs（2026-09-11 使用者定案）。

    事發：2026-09-11 一個 session 內三次把「我沒試」講成「拿不到」——深交所公告 API、
    pypdf、MOPS fetcher 都早就可用。三次都不是證據不夠。

    ⚠ **修法層級：顯形，不是根除——而且根除在構造上不存在。**
    沒有任何程式驗得了「我真的跑過那條路」，所以「沒試」無法被杜絕。能做到的上限是
    **讓它無法隱藏**：什麼都不做時，收據自動長成「已走=無；未走=szse(rung2),...」，
    這行字會留在 park 紀錄裡，下一個 session 一眼看得到。
    要造假得主動寫一份不實的 `--attempted`——那是另一種行為，不是沉默地略過。

    ⚠ 為什麼是自動補而不是 raise：第一版寫成缺收據就 raise，實測打紅 9 條測試，
    其中包含 `consume_fired` 這類**無人值守 routine 會走的路徑**。讓 daily 在 park
    時崩潰違反「不得用 broad permission 掩蓋整合缺口」的反面——它是用硬擋掩蓋設計問題。
    而且 raise 只會逼呼叫端塞一個假收據過關，等於又回到自陳。

    終局型 trace_status 不蓋章：`original_obtained`／`contradicts`／
    `tier_1_2_honest_passthrough` 代表拿到了，`not_pursued` 代表判定不研究。
    """
    refs = {**(lead.get("refs") or {}), **cleaned_ref}
    trace_status = str(refs.get("trace_status") or "").strip()
    if not trace_status or str(refs.get("source_routes_receipt") or "").strip():
        return
    try:
        from sourcing.routes import build_receipt
        from sourcing.routes import load as load_routes

        if not load_routes().requires_receipt(trace_status):
            return
        ticker = _lead_ticker_hint(lead)
        if not ticker:
            return
        cleaned_ref["source_routes_receipt"] = build_receipt(
            ticker, (), outcome=f"park/{trace_status}；未宣告已走路徑（自動蓋章）")
    except Exception:  # noqa: BLE001 — 路徑表壞掉不得讓 park 失敗；缺收據本身就會現形
        return


def _lead_ticker_hint(lead: Mapping[str, Any]) -> str | None:
    """lead 上最有把握的 ticker——沒有就回 None，不從標題猜（INV-1）。"""
    tickers = ((lead.get("entities") or {}).get("tickers")) or ()
    for raw in tickers:
        candidate = str(raw).strip().upper().lstrip("$")
        if candidate:
            return candidate
    return None


#: 「沒有要等的」的結構化寫法（2026-10-08，failure log #15）：`trace_trigger_kind=none`。
#: 終局 trace status 原本同時承載「追源結束、沒有要等的」與「追源結束、研究在等未來事件」兩義（L12）——
#: 拆開之後，寫了觸發條件就有 watch（不論終局與否），明確不等的寫這一格。
TRACE_NO_WAIT = "none"

#: 觸發條件文字的「不等」慣例（研究 session 一向寫「無；官方 Form 4 已取得…」；九月的舊停放寫成代碼
#: `no_retry_opinion_only`、`none_dated_observation`、`terminal_original_does_not_support_aaoi`——但 `no_retry_unless_…`
#: 是有條件的等）：只在**寫入當下**解析一次，落成上面那一格；之後的判斷一律讀那一格（L15 先解析這是什麼；
#: L16-3 自由字串不決定去留）。
_NO_WAIT_TRIGGER_RE = re.compile(
    r"^\s*(?:無\s*(?:$|[；;，,。.:：（(、])|(?:none|n/?a)\s*(?:$|[;,.:(])|[—–-]+\s*$"
    r"|no_retry(?!_unless)\w*$|none_\w+$|terminal_\w+$)",
    re.IGNORECASE)

#: 會蓋掉前次結論的 ref：trace_status 換值要明示（`replace_trace_status=True`），三格舊值一律進 `trace_history`
#: （failure log #2：2026-10-04 drain 三條的前次結論被同名 ref 覆寫，靠備份 zip 復原）。
_TRACE_CONCLUSION_KEYS = ("trace_status", "parked_reason", "trace_next_trigger", "research_change",
                          "early_question", "early_source", "early_disproof", "early_confirm", "trace_gap", "recall_outcome")


def trace_wait_plan(lead: Mapping[str, Any]) -> tuple[str, list[str]] | None:
    """這則停放在等什麼：`(kind, entities)`；不等回 None。只讀結構化欄位（停放時已由 `advance` 落好）。

    - 向你要文件（`trace_requires_user`）→ 不建 watch（使用者就是觸發，pq2 那端有生命週期）
    - `trace_trigger_kind=none` → 明確不等
    - lead 本身是持股申報（Form 4 等）→ 不等：它等的是下一份持股申報，而持股申報刻意不叫醒任何 watch
      （`event_watch` 的 `ownership_forms_excluded`），建了也醒不了——內部人交易由彙總觀測處理
    - 沒寫觸發條件 → 不等（終局）；非終局照舊用明示的標的（沒有就 None，由 `wake_state=unwatched` 現形）
    - 其餘 → 有標的等標的（預設只等一手），沒有標的等日子（`date`，觸發條件寫的日子或 TTL）
    """

    refs = lead.get("refs") or {}
    if str(refs.get("trace_requires_user") or "").strip().lower() in {"1", "true", "yes"}:
        return None
    kind = str(refs.get("trace_trigger_kind") or "").strip()
    if kind == TRACE_NO_WAIT or str(refs.get("trace_status") or "").strip() == "watch_expired":
        return None   # 明示不等，或這一輪已到期結案（A3：不無聲續等；再停放才是新的一輪）
    from engine_b import event_watch as ew

    form = str(lead.get("form_type") or "").strip().upper()
    if form and form in {str(f).strip().upper() for f in ew.load_config()["ownership_forms_excluded"]}:
        return None
    entities = sorted({str(e).strip() for e in refs.get("trace_trigger_entities") or () if str(e).strip()})
    if not str(refs.get("trace_next_trigger") or "").strip():
        trace_status = str(refs.get("trace_status") or "").strip()
        if trace_status and get_trace_status_registry().is_terminal(trace_status):
            return None
        return (kind or "entity_filing_signal", entities) if entities else None
    kind = "entity_filing_signal" if kind in ("", "primary_source_signal") else kind
    if kind == "date" or not entities:
        return ("date", [])
    return (kind, entities)


def _stale_trace_wake(lead: Mapping[str, Any], watch: Mapping[str, Any]) -> bool:
    """lead 停放時已明示不等（`trace_trigger_kind=none`），它上一輪留下的追源 watch 醒了也不排回（failure log #130：
    「終局」重停放後舊 watch 仍在盯，Lumentum 每份申報都把 OCS 那三條叫醒一次）。假說查核等非追源 watch 不在此列。"""
    from engine_b import event_watch as ew

    return ((lead.get("refs") or {}).get("trace_trigger_kind") == TRACE_NO_WAIT
            and watch.get("kind") in ew.TRACE_WATCH_KINDS)


def default_trace_trigger(lead: Mapping[str, Any], trigger: str, *, trace_status: str = "",
                          registry: Any = None) -> dict[str, Any]:
    """停放時沒有明示觸發標的，由觸發條件文字推一次（failure log #1、#15）。

    - 寫「無」（或舊代碼 `no_retry_…`）＝明確不等（`none`）。
    - 標的＝觸發條件**點名**的公司（`entities.trigger_entities`）；追源還沒結束的（非終局）另加這份文件的發文公司
      （`entities.lead_subject`）——「後續 10-Q 揭露實際出售股數」不寫主詞，主詞就是發文公司。
      **終局只認點名**：終局的觸發條件多是「同標的後續出現具名客戶……」這類重新打開的條件，加上發文公司會讓它的每一份
      申報都叫醒一次（2026-10-08 試跑：存量一次叫醒 97 則，多半是臨時股東會通知、法說邀請）。
    - 有標的預設**只等一手**（`entity_filing_signal`），沒有標的等日子（`date`：觸發條件寫的日子，沒寫就是 TTL）。

    之前的預設是「lead 的全部實體、任何提及就醒」：一則推文的 27 個 cashtag 全成了等待標的，
    2026-10-04～07 被排回的 11 次裡 9 次觸發跟原研究無關。
    """

    if _NO_WAIT_TRIGGER_RE.match(trigger):
        return {"trace_trigger_kind": TRACE_NO_WAIT, "trace_trigger_entities": []}
    from engine_b.entities import lead_subject, trigger_entities

    entities = set(trigger_entities(trigger, registry))
    status = str(trace_status or "").strip()
    if not (status and get_trace_status_registry().is_terminal(status)):
        entities |= set(lead_subject(dict(lead)))
    return {"trace_trigger_kind": "entity_filing_signal" if entities else "date",
            "trace_trigger_entities": sorted(entities)}


def sync_trace_watches(
    store: dict[str, Any],
    watch_data: dict[str, Any],
    *,
    registry: Any = None,
) -> dict[str, Any]:
    """每則停放的等待對齊現行規則（2026-10-08 failure log #1、#15；名冊變動後重跑——名冊多一個名字，觸發條件就多點名一家）。

    對每則 parked、寫了觸發條件、不是向你要文件的 lead：觸發標的由觸發文字重算（`default_trace_trigger`；
    舊值進 `trace_history`），然後依 `trace_wait_plan`：有在等的 watch 就跟著改（`retarget`，相同不動），沒有就建。
    **只改 pq1 狀態**（lead refs、watch registry），不寫任何 authority。呼叫端負責存檔。

    ⚠ 新條件**從現在起算**（`created_at`＝這一次對齊的時間），不回補：2026-10-08 試跑，從停放那天起算會一次叫醒 57 則
    （改標的的舊 watch 把當初被「已消化標的」擋掉的舊申報當成新事件，新建的把八月以來的每份申報都算進來），
    看得到的命中只有 CCXI S-4/A 那一則是它在等的。之前漏接的由研究 session 對著試跑清單處理，不灌進 pq1。
    到期仍從停放那天算（一輪等待的長度不因對齊而延長）。
    """

    from datetime import date as _date

    from engine_b import event_watch as ew

    if registry is None:
        from identity.registry import get_registry

        registry = get_registry()
    stamp = _now()
    today = ew._today()
    live = {str(w.get("wake_lead")): w for w in watch_data.get("watches", [])
            if w.get("wake_lead") and w.get("status") in ("active", "fired")}
    # 這一輪已到期結案的（A3：等滿一輪還沒出現就結案，不無聲續等）——不復活；再停放才是新的一輪
    rounds_over = {str(w.get("wake_lead")) for w in watch_data.get("watches", [])
                   if w.get("wake_lead") and w.get("status") == "expired"
                   and (w.get("expiry_resolution") or {}).get("kind") in ("trace_closed", "lead_already_terminal")}
    rounds_over -= set(live)
    receipt: dict[str, list[str]] = {key: [] for key in (
        "created_entity", "created_date", "retargeted", "unchanged", "no_wait_none", "no_wait_ownership",
        "no_wait_other", "requires_user", "round_over")}
    for lead_id, lead in sorted(store.get("leads", {}).items()):
        if lead.get("status") != "parked":
            continue
        refs = lead.setdefault("refs", {})
        trigger = str(refs.get("trace_next_trigger") or "").strip()
        if not trigger:
            continue
        if str(refs.get("trace_requires_user") or "").lower() in {"1", "true", "yes"}:
            receipt["requires_user"].append(lead_id)
            continue
        if (lead_id in rounds_over or str(refs.get("trace_status") or "") == "watch_expired"
                or refs.get("trace_trigger_kind") == TRACE_NO_WAIT):
            # 已結案的一輪與明示不等都不重算（重算會把「無」以外的不等——到期結案——蓋回在等）
            if refs.get("trace_trigger_kind") != TRACE_NO_WAIT:
                lead.setdefault("trace_history", []).append({
                    "at": stamp, "note": "trace_watch_sync：這一輪已到期結案，落成不等",
                    "trace_trigger_kind": refs.get("trace_trigger_kind")})
                refs["trace_trigger_kind"] = TRACE_NO_WAIT
            receipt["round_over" if lead_id in rounds_over or refs.get("trace_status") == "watch_expired"
                    else "no_wait_none"].append(lead_id)
            continue
        fresh = default_trace_trigger(lead, trigger, trace_status=str(refs.get("trace_status") or ""),
                                      registry=registry)
        old = {key: refs.get(key) for key in fresh if refs.get(key) not in (None, "", [])}
        if old and any(old.get(key) != value for key, value in fresh.items()):
            lead.setdefault("trace_history", []).append({"at": stamp, "note": "trace_watch_sync 重算觸發標的", **old})
        refs.update(fresh)
        plan = trace_wait_plan(lead)
        if plan is None:
            form = str(lead.get("form_type") or "").strip()
            key = ("no_wait_none" if refs.get("trace_trigger_kind") == TRACE_NO_WAIT
                   else "no_wait_ownership" if form else "no_wait_other")
            receipt[key].append(lead_id)
            continue
        existing = live.get(lead_id)
        before = (existing.get("kind"), sorted(existing.get("entities") or ())) if existing else None
        entered = last_entered_pq1_at(lead)
        try:
            # 一輪等待從停放那天起算（不是從今天）：存量各自停放在不同日子，到期與日期型的叫醒日自然錯開，
            # 不會在 TTL 後的同一天一次排回幾十則（2026-10-08 試跑：從今天起算，日期型 50 則同一天叫醒）。
            base = min(_date.fromisoformat(entered[:10]), today) if entered else today
        except ValueError:
            base = today
        watch = ew.ensure_trace_watch(
            lead_id,
            kind=plan[0],
            entities=plan[1],
            query_hint=trigger,
            note=f"trace_watch_sync 建立；trace_status={refs.get('trace_status') or 'unstructured'}",
            consumed_entities=refs.get("trace_requeue_consumed_entities") or (),
            created_at=stamp,
            today=base,
            retarget=True,
            data=watch_data,
        )
        if watch is None:
            receipt["no_wait_other"].append(lead_id)
        elif existing is None:
            receipt["created_date" if plan[0] == "date" else "created_entity"].append(lead_id)
            live[lead_id] = watch
        elif before != (watch.get("kind"), sorted(watch.get("entities") or ())):
            receipt["retargeted"].append(lead_id)
        else:
            receipt["unchanged"].append(lead_id)
    return {"at": stamp, "counts": {key: len(ids) for key, ids in receipt.items()}, **receipt}


def _record_trace_history(lead: dict[str, Any], updates: Mapping[str, Any], *, at: str) -> None:
    """會被蓋掉的前次結論（trace_status／parked_reason／trace_next_trigger）先存進 `trace_history`——覆蓋改聯集（L17-2）。"""
    refs = lead.get("refs") or {}
    before = {key: refs.get(key) for key in _TRACE_CONCLUSION_KEYS
              if key in updates and refs.get(key) not in (None, "") and refs.get(key) != updates.get(key)}
    # 沿用同一個等待時也要能核對換公司、改種類、排回後首次補題。初次停放不造舊版。
    if (lead.get("requeued") or refs.get("trace_status") or refs.get("trace_next_trigger")
            or {"trace_trigger_kind", "trace_trigger_entities"}.intersection(refs)
            or any(t.get("from") == "parked" for t in lead.get("transitions", ()))):
        for key in ("trace_next_trigger", "trace_trigger_kind", "trace_trigger_entities"):
            if key in updates and refs.get(key) != updates[key]:
                before[key] = refs.get(key)
        # 不重列另一份會換版的欄位。補原件、換發布主體、改權限都沿用交接本身的對版規則。
        from .research_handoff import changed_source
        if not any(k.startswith("trace_") for k in before) and (old := changed_source(lead, updates)):
            before["trace_source_version"] = old
    if before:
        lead.setdefault("trace_history", []).append({"at": at, **before})


# ---------------------------------------------------------------------------
# 有包的線索不停放（2026-12-14 使用者「改吧」）
# ---------------------------------------------------------------------------
# 事發：12-13 排程那一輪把 [1048] 的來源線索從 researching 直接停放（包已備好、等核准），complete-ra 把停放讀成
# 「我們決定不要」所以拒收——兩邊各自正確，合起來是一個洞（L12：停放一個字裝了「等事件」「判不入圖」「做完等核准」三種意思）。
# 同日盤點另有一則（Tower 7 月 6-K）：包 7 月就入圖，線索一直沒記 applied，11-04 被叫醒後又停回去。
# research-drain 的「產出入圖包 → advance action_prepared」早就寫著，排程沒照做——所以擋在寫入端，不靠段落。

#: Research Action 狀態（`intake.actions` 的封閉字彙）裡，內容已在圖上的。
RA_IN_GRAPH_STATES = frozenset({"applied", "committed_not_pushed", "pushed"})
#: 已備包、還沒入圖的。
RA_PREPARED_STATES = frozenset({"ready", "applying", "partial"})
#: 有「站」可對的線索狀態：applied 是終點；triaged_no_go 綁著包是別處自相矛盾，不在這裡改。
_RECONCILABLE_STATUSES = frozenset({"pending", "triaged_go", "researching", "action_prepared", "parked"})


def live_action_binding(
    refs: Mapping[str, Any] | None,
    *,
    action_state: str | None,
    pool_items: Iterable[Mapping[str, Any]] | None,
) -> dict[str, Any] | None:
    """線索綁的入圖包（`refs.research_action_id`）還有效嗎？有效就回它該在的站，沒有包或包已失效回 None。

    「停放」只留給沒有包的線索（在等事件，或判定不入圖）；綁著有效的包，站只能是 `action_prepared`（等核准）
    或 `applied`（已入圖）。機械判法，只讀 RA 自己的狀態與待辦池：
    ① 待辦池有這個包、還沒結 → 等核准，`action_prepared`（核准後 complete-ra 自己記成 applied）；
    ② RA 內容已在圖上 → `applied`；
    ③ 包被 drop → 沒有包（可以停放）；
    ④ 已備包、還沒鑄號（prepare 完、`todo sync` 前）→ `action_prepared`；
    ⑤ 其餘（過期、讀不到）→ 不算有效。
    """
    ra = str((refs or {}).get("research_action_id") or "").strip()
    if not ra:
        return None
    entries = [item for item in pool_items or ()
               if item.get("type") == "ra_admission" and item.get("ref_id") == ra]
    still_open = next((item for item in entries if not item.get("resolution")), None)
    if still_open is not None:
        return {"research_action_id": ra, "where": "awaiting", "target": "action_prepared",
                "pq2": still_open.get("n")}
    if action_state in RA_IN_GRAPH_STATES:
        return {"research_action_id": ra, "where": "in_graph", "target": "applied", "pq2": None}
    if any(item.get("resolution") == "drop" for item in entries):
        return None
    if action_state in RA_PREPARED_STATES:
        return {"research_action_id": ra, "where": "awaiting", "target": "action_prepared", "pq2": None}
    return None


def _action_facts(action_id: str) -> tuple[str | None, list[dict[str, Any]]]:
    """RA 自己的狀態＋待辦池項目（測試 monkeypatch 這一個）。讀不到的 RA 當成沒有有效的包——
    擋的是「明知有包還停放」，不是 RA 檔的健康（那由 complete-ra 與 Lifecycle 稽核各自管）。"""
    try:
        from intake.actions import read_action

        state = (read_action(action_id) or {}).get("state")
    except Exception:  # noqa: BLE001 — id 不合法、檔不在、壓縮過：都不是「有效的包」
        state = None
    try:
        from engine_b import todo

        items = list(todo.load().get("items") or [])
    except Exception:  # noqa: BLE001 — 待辦池讀不到時只剩 RA 狀態可判（②④ 照擋）
        items = []
    return state, items


def _refuse_parking_a_live_action(lead_id: str, refs: Mapping[str, Any]) -> None:
    ra = str(refs.get("research_action_id") or "").strip()
    if not ra:
        return
    state, items = _action_facts(ra)
    binding = live_action_binding(refs, action_state=state, pool_items=items)
    if binding is None:
        return
    if binding["where"] == "awaiting":
        number = f"[{binding['pq2']}]" if binding.get("pq2") else "還沒鑄號"
        where = f"還在等核准（{number}）"
        fix = (f"改 `advance {lead_id} action_prepared --ref research_action_id={ra}`，"
               "核准後 complete-ra 會把它記成 applied")
    else:
        where = "已入圖"
        fix = "它該是 applied：跑 `python -m engine_b.cli reconcile-action-leads`"
    raise LeadStateError(
        f"{lead_id} 綁著入圖包 {ra}（{where}）——有包的線索不停放：{fix}。"
        "還想等下一個事件，就登記成等待（敘事的反證或加碼條件），不靠停放")


#: 簿記改站寫進 `transitions` 時帶的 `via`——每日訊息的「研究到終局」與待做清單的處理數不把它算成研究（L14-5）。
RECONCILE_VIA = "reconcile_action_leads"


def reconcile_action_leads(
    store: dict[str, Any],
    *,
    facts: Callable[[str], tuple[str | None, list[dict[str, Any]]]] | None = None,
    at: str | None = None,
) -> dict[str, Any]:
    """線索的站跟著它綁的入圖包走：停放卻有包、或站不對的，改到 `live_action_binding` 說的那一站。

    純簿記——包的狀態是既成事實，不判斷、不動圖、不重寫 triage；原本的停放理由照留在 refs，
    每筆留 `reconciled` 收據並在 `transitions` 帶 `via`。這是刻意繞過 `ALLOWED_TRANSITIONS` 的唯一一條路
    （停放 → applied 不在表上），所以只准走到包決定的那一站。`audit invariants` 的 Lifecycle 對
    「停放卻綁著有效入圖包」報 FAIL，consumer 就是這一個（INV-4）。
    """
    lookup = facts or _action_facts
    stamp = at or _now()
    examined = 0
    moved: list[dict[str, Any]] = []
    for lead_id, lead in store["leads"].items():
        status = str(lead.get("status") or "")
        refs = lead.get("refs") or {}
        ra = str(refs.get("research_action_id") or "").strip()
        if status not in _RECONCILABLE_STATUSES or not ra:
            continue
        examined += 1
        state, items = lookup(ra)
        binding = live_action_binding(refs, action_state=state, pool_items=items)
        if binding is None or binding["target"] == status:
            continue
        move = {"at": stamp, "from": status, "to": binding["target"], "via": RECONCILE_VIA}
        lead["status"] = binding["target"]
        lead.setdefault("transitions", []).append(move)
        receipt = {**move, "research_action_id": ra, "where": binding["where"], "pq2": binding.get("pq2")}
        lead.setdefault("reconciled", []).append(receipt)
        moved.append({"lead_id": lead_id, **receipt})
    return {"at": stamp, "examined": examined, "moved": moved}


def _require_dive_classification(lead_id: str, lead: Mapping[str, Any]) -> None:
    """做深工單在停放或事後補追源收據時，不得留下隔天才報錯的分類缺口。"""
    if lead.get("source") == DEEP_DIVE_SOURCE and _missing_trace_classification(lead):
        raise LeadStateError(
            f"{lead_id} 做深工單缺分類，請先依 research-drain 做深登記執行 triage 再停放。"
            "已停放的舊工單用 backfill_lead_classification.py --from-json 補分類。")


def advance(
    store: dict[str, Any],
    lead_id: str,
    to_status: str,
    *,
    ref: dict[str, Any] | None = None,
    replace_trace_status: bool = False,
) -> dict[str, Any]:
    """一般性 guarded 轉移；非法轉移 raise LeadStateError。

    停放時（2026-10-08，failure log #1、#2、#15）：①沒有明示觸發標的就由觸發條件文字推（`default_trace_trigger`）；
    ②寫了觸發條件就建 watch，**終局 trace status 也一樣**（`trace_wait_plan`）；③被排回過的 lead 要把前次 trace_status
    換成不同的值，必須 `replace_trace_status=True`，否則拒收——前次結論一律先進 `trace_history`。
    """
    if to_status not in ALL_STATUSES:
        raise LeadStateError(f"未知狀態：{to_status}")
    cleaned_ref = validate_ref_updates(ref) if ref else {}
    if "coverage_check" in cleaned_ref:
        raise LeadStateError("漏件回查只用 annotate 獨立記錄")
    if "early_check" in cleaned_ref:
        raise LeadStateError("早期追查只用 annotate 獨立記錄")
    if "recall_outcome" in cleaned_ref:
        raise LeadStateError("歷史回閱用 annotate 留獨立收據")
    kind = cleaned_ref.get("trace_trigger_kind")
    if kind is not None and kind not in TRACE_TRIGGER_KINDS:
        raise LeadStateError(f"trace_trigger_kind 未登記：{kind!r}（{sorted(TRACE_TRIGGER_KINDS)}）")
    lead = _require(store, lead_id)
    from .lead_state import title_only
    if lead["status"] == "pending" and title_only(lead):
        raise LeadStateError("搜尋標題須經原件核查及 triage，受阻用 coverage_check 登記次日補查")
    refs_before = lead.get("refs") or {}
    previous = str(refs_before.get("trace_status") or "").strip()
    previous_query = str(refs_before.get("trace_next_trigger") or "").strip()
    incoming = str(cleaned_ref.get("trace_status") or "").strip()
    if (to_status == "parked" and previous and incoming and incoming != previous
            and refs_before.get("trace_requeued_at") and not replace_trace_status):
        raise LeadStateError(
            f"{lead_id} 被排回前的結論是 trace_status={previous}（停放理由：{str(refs_before.get('parked_reason') or '')[:80]}）；"
            f"這次要改成 {incoming}——確定前次結論不再成立就加 --replace-trace-status（舊值會留在 trace_history）")
    restored = None
    review = {}
    if to_status == "parked":
        merged = {**refs_before, **cleaned_ref}
        _refuse_parking_a_live_action(lead_id, merged)
        # 直接停回去改觸發條件時沿用解除停放前的收據。先驗預計寫入的狀態，再動原件。
        if lead["status"] == "pending" and not lead.get("triage"):
            last = (lead.get("triage_history") or [None])[-1]
            if isinstance(last, dict) and last.get("superseded_reason") == "un-park（advance pending）":
                restored = dict(last["triage"])
        _require_dive_classification(lead_id, {**lead, "refs": merged, "triage": restored or lead.get("triage")})
        trigger = str(merged.get("trace_next_trigger") or "").strip()
        explicit = {"trace_trigger_kind", "trace_trigger_entities"} & set(cleaned_ref)
        requires_user = str(merged.get("trace_requires_user") or "").strip().lower() in {"1", "true", "yes"}
        if trigger and not requires_user and _NO_WAIT_TRIGGER_RE.match(trigger):
            # 寫「無」就是不等，明示傳了空標的也一樣（failure log #130：明示 [] 跳過推斷，落成日期型 watch、到期白叫醒一次）
            if cleaned_ref.get("trace_trigger_entities") or cleaned_ref.get("trace_trigger_kind") not in (None, TRACE_NO_WAIT):
                raise LeadStateError(f"{lead_id} 觸發條件寫「無」卻明示了等待標的或種類——兩者擇一")
            status = str(merged.get("trace_status") or "").strip()
            if (not (status and get_trace_status_registry().is_terminal(status))
                    and not str(merged.get("pq2_ref") or "").strip()):
                # 寫入端的對稱面（2026-12-06 failure log #192 第 2 次）：非終局又不等＝沒有任何東西會叫它回來，
                # `parked_without_expiry`（⑤ 接不上的等待）隔天才抓得到；同一個判準在停放當下拒收。
                raise LeadStateError(
                    f"{lead_id} trace_status={status or '（沒寫）'} 不是終局，觸發條件卻寫「無」——停下去就沒有東西會叫它回來"
                    "（接不上的等待）。不再追就改終局（not_pursued／tier_1_2_honest_passthrough／original_obtained），"
                    "還要追就寫出等誰的什麼文件")
            cleaned_ref.update({"trace_trigger_kind": TRACE_NO_WAIT, "trace_trigger_entities": []})
        elif trigger and not explicit and not requires_user:
            cleaned_ref.update(default_trace_trigger(lead, trigger, trace_status=str(merged.get("trace_status") or "")))
        from engine_b.discovery import review_transition
        review = review_transition(cleaned_ref, {**merged, **cleaned_ref}, trigger=trigger, requires_user=requires_user)
        if (review.get("early") or review.get("trace_gap") in {"parse_failed", "fetch_failed"}) and not trace_wait_plan(
                {**lead, "refs": {**merged, **cleaned_ref}}):
            raise LeadStateError("早期問題或公開文件重試須有可登記的等待")
        _stamp_source_routes_receipt(lead, cleaned_ref)
    current = lead["status"]
    if to_status not in ALLOWED_TRANSITIONS[current]:
        raise LeadStateError(f"非法轉移：{current} → {to_status}")
    stamp = _now()
    lead["status"] = to_status
    # 轉移紀錄（2026-10-07 使用者：「Lead 抓了什麼 我們做了哪些處理的數字也要印」）：每日訊息①數「今天研究到終局幾條」
    # 讀的就是這裡。之前的轉移沒有時間戳，不補（不編時間，INV-6）——這個數從 10-07 起才有。
    lead.setdefault("transitions", []).append({"at": stamp, "from": current, "to": to_status})
    lead["transitions"][-1].update(review)
    if (cleaned_ref or {}).get("research_change"):
        lead["transitions"][-1]["research_change"] = cleaned_ref["research_change"]
    if to_status == "pending":
        # un-park：清掉舊 triage，回到待判斷——舊收據先移進 triage_history（與 `requeue_for_triage` 同一個形狀；
        # 2026-12-04 failure log #192：三則照「改觸發條件走解除停放→重新停放」指路，挑選理由與分類被清成 None）
        if lead.get("triage"):
            lead.setdefault("triage_history", []).append({
                "status": current, "triage": dict(lead["triage"]), "superseded_at": stamp,
                "superseded_reason": "un-park（advance pending）"})
        lead["triage"] = None
    elif restored is not None:
        lead["triage"] = restored
    if to_status == "parked":
        from engine_b.discovery import EARLY
        superseded = {k: None for k in (*EARLY, "early_confirm", "trace_gap") if k in refs_before and k not in cleaned_ref}
        _record_trace_history(lead, {**superseded, **cleaned_ref}, at=stamp)
        for key in superseded:
            lead["refs"].pop(key)
    elif cleaned_ref:
        _record_trace_history(lead, cleaned_ref, at=stamp)
    if cleaned_ref:
        lead["refs"].update(cleaned_ref)
    if lead["transitions"][-1].get("research_change"):
        # 後續 annotate 仍可補來源。這次結論只引用當時讀的版本，不借用事後換上的舊日期文件。
        from .early_research import public_research
        from .lead_state import research_version
        lead["transitions"][-1]["research_public"] = public_research(lead.get("refs") or {})
        lead["transitions"][-1]["research_evidence_version"] = research_version(lead)

    # [321] 入口端：park 成追源等待的當下就建 Event Watch，讓它有到期日。
    # 沒有這一步，遷移只修好存量，新 park 的立刻變回沒人管的等待（L13）。
    if to_status == "parked":
        refs = lead.get("refs") or {}
        trace_status = str(refs.get("trace_status") or "").strip()
        parked_reason = str(refs.get("parked_reason") or "").strip()
        has_trace = (bool(trace_status) or "trace" in parked_reason.lower()
                     or bool(str(refs.get("trace_next_trigger") or "").strip()))
        plan = trace_wait_plan(lead) if has_trace else None
        if plan is not None:
            from engine_b import event_watch as ew

            from engine_b.discovery import RETRY, register_wait

            register = (register_wait if review or refs.get("trace_requeue_trigger") == RETRY
                        else ew.ensure_trace_watch)
            from engine_b.early_research import public_access, public_text
            # 換題也可能在解除停放時就已記錄。找回被覆蓋的自動提示，手訂詞仍由原等待保管。
            question = str(refs.get("trace_next_trigger") or "").strip()
            if previous_query == question:
                previous_query = next((str(r["trace_next_trigger"] or "").strip()
                                       for r in reversed(lead.get("trace_history", ()))
                                       if "trace_next_trigger" in r), previous_query)
            revision = dict(public_query=public_access(refs) and public_text(question, for_search=True))
            if register is ew.ensure_trace_watch:
                revision["previous_query_hint"] = previous_query
            registered = register(
                lead_id,
                **revision,
                kind=plan[0],
                entities=plan[1],
                query_hint=str(refs.get("trace_next_trigger") or ""),
                note=f"park 時自動建立；trace_status={trace_status or 'unstructured'}",
                consumed_entities=refs.get("trace_requeue_consumed_entities") or (),
                # 最後一次進 pq1 的時間，不是原始 triage 時間：2.9b 起排回不改寫 triage，若拿 decided_at，
                # 剛觸發排回的那則 lead 比 watch 還新、會立刻再叫醒它（排回迴圈）。
                created_at=last_entered_pq1_at(lead) or None,
                # 觸發條件每次停放都重算（明示的照用）：沿用的 watch 跟著改，相同就不動。
                retarget=True,
            )
            if review.get("early"):
                from .lead_state import research_wait_version
                lead["transitions"][-1]["research_wait_version"] = research_wait_version(registered)
    return lead


def annotate_refs(
    store: dict[str, Any],
    lead_id: str,
    *,
    refs: dict[str, Any],
) -> dict[str, Any]:
    """補充 lead provenance metadata，但不改變狀態或 evidence tier。"""
    if not refs:
        raise ValueError("refs 不可為空")
    cleaned = validate_ref_updates(refs)
    lead = _require(store, lead_id)
    if "coverage_check" in cleaned:
        from . import coverage_review
        if len(cleaned) != 1:
            raise LeadStateError("漏件回查須獨立記錄")
        coverage_review.record(store, lead_id, cleaned["coverage_check"], now=datetime.now(timezone.utc))
        return lead
    if "early_check" in cleaned:
        from engine_b import early_research, event_watch
        if len(cleaned) != 1:
            raise LeadStateError("早期追查須獨立記錄")
        early_research.record(store, lead_id, cleaned["early_check"],
                              watches=event_watch.load_watches()["watches"], now=datetime.now(timezone.utc))
        return lead
    if lead["status"] == "parked":
        from engine_b.discovery import ACCESS, EARLY, GAPS
        end = (lead.get("transitions") or [{}])[-1]
        if "trace_gap" in cleaned and (cleaned["trace_gap"] not in GAPS or cleaned["trace_gap"] in ACCESS):
            raise LeadStateError("新增公開補查須重新停放並登記等待")
        if set((*EARLY, "early_confirm")).intersection(cleaned) or ((end.get("early") or end.get("trace_gap")) and any(
                k in cleaned and cleaned[k] != lead["refs"].get(k)
                for k in ("trace_next_trigger", "trace_trigger_kind", "trace_trigger_entities"))):
            raise LeadStateError("更改早期問題或觸發條件須重新停放並登記等待")
        _require_dive_classification(lead_id, {**lead, "refs": {**(lead.get("refs") or {}), **cleaned}})
    lead.setdefault("refs", {})
    trigger = str(cleaned.get("trace_next_trigger") or "").strip()
    if (lead.get("status") == "parked" and trigger
            and trigger != str(lead["refs"].get("trace_next_trigger") or "").strip()
            and str({**lead["refs"], **cleaned}.get("trace_requires_user") or "").lower() not in {"1", "true", "yes"}):
        # 等待種類與 watch 只在停放那一刻由觸發條件推；補標記改觸發條件不重算——舊的「不等」留著、新寫的「無」沒標成不等，
        # 兩種都落成接不上的等待（failure log #192，2026-12-04 兩則）。拒收、指路，不在這裡複製一份停放邏輯。
        raise LeadStateError(f"{lead_id} 已停放：改觸發條件要走 advance pending → advance parked（停放時才重算等待種類並建 watch）")
    stamp = _now()
    if "recall_outcome" in cleaned:
        from .history_review import manual
        if len(cleaned) != 1:
            raise LeadStateError("歷史回閱必須獨立記錄")
        manual(lead, cleaned["recall_outcome"], stamp)
    _apply_ref_updates(lead, cleaned, at=stamp)
    return lead


def _apply_ref_updates(lead: dict[str, Any], updates: Mapping[str, Any], *, at: str) -> None:
    """只接收各入口已核准的變更，先保留原結論再更新。"""
    _record_trace_history(lead, updates, at=at)
    lead.setdefault("refs", {}).update(updates)


def tag_campaign(
    store: dict[str, Any],
    lead_id: str,
    *,
    campaign_id: str,
) -> dict[str, Any]:
    """將 lead 納入具名研究 campaign；保留所有歷次 campaign。"""
    cleaned = str(campaign_id or "").strip()
    if not cleaned:
        raise ValueError("campaign_id 不可為空")
    lead = _require(store, lead_id)
    refs = lead.setdefault("refs", {})
    history = refs.get("campaign_ids") or []
    if not isinstance(history, list):
        raise ValueError("campaign_ids 必須是 list")
    refs["campaign_ids"] = list(dict.fromkeys([*history, cleaned]))
    return lead


def requeue_for_triage(
    store: dict[str, Any],
    lead_id: str,
    *,
    reason: str,
    campaign_id: str,
    requeued_at: str | None = None,
) -> dict[str, Any]:
    """明確 campaign 可重審舊 no-go，且不得抹掉先前 triage receipt。"""
    cleaned_reason = str(reason or "").strip()
    cleaned_campaign = str(campaign_id or "").strip()
    if not cleaned_reason or not cleaned_campaign:
        raise ValueError("requeue 必須附 reason 與 campaign_id")
    lead = _require(store, lead_id)
    if lead["status"] != "triaged_no_go":
        raise LeadStateError(
            f"campaign requeue 只允許 triaged_no_go；現況 {lead['status']}"
        )
    previous = lead.get("triage")
    if previous:
        history = lead.setdefault("triage_history", [])
        if not isinstance(history, list):
            raise ValueError("triage_history 必須是 list")
        history.append(
            {
                "status": lead["status"],
                "triage": dict(previous),
                "superseded_at": requeued_at or _now(),
                "superseded_reason": cleaned_reason,
                "campaign_id": cleaned_campaign,
            }
        )
    lead["status"] = "pending"
    lead["triage"] = None
    tag_campaign(store, lead_id, campaign_id=cleaned_campaign)
    return lead


#: 通過 triage 的狀態——代表「我們判斷過它值得研究」。`triaged_no_go` 與 `pending`
#: 刻意排除：前者已被判定不值得，後者還沒被判斷過，兩者都不該推動 onboarding。
_VETTED_STATUSES: frozenset[str] = frozenset(
    {"triaged_go", "researching", "action_prepared", "applied", "parked"}
)


def onboard_candidates(store: dict[str, Any], *, include_resolved: bool = False) -> list[dict[str, Any]]:
    """已通過 triage 的 lead 裡逐字點名、但 registry 沒有的標的。

    2026-10-08（ROADMAP「名冊候選分層與批次登記」A①；failure log #45）：人打的字串先用 `entities.resolve_manual_name`
    比名冊（寫出的代號剝交易所前綴、去後綴唯一對應、名冊名字）——對得到的**其實已登記**，不再算未登記
    （`include_resolved=True` 時以 `resolved_to` 列出，給 CLI 印「寫法對不上」那一段）。每列附 `suggested_tickers`：
    cashtag 就是它自己；人打字串是字串裡寫出的代號，寫不出就是空（呈現成「代號寫法待人工」）。

    **這裡補的是一個結構性黑洞。** pq2 的六個 collector 沒有一個負責
    「這家公司該不該註冊」：（2026-09-23 前）已有 cohort 但缺可交易 ticker 的走 Engine D 的
    identity_registration_pending（已隨研究側退役）；而**完全不在 registry 的公司，
    先前沒有任何機制會讓它浮出來**。2026-08-25 實測：
    一條 pq1 研究點名 Largan(3008)、FOCI(3363)、TFC 三家 FAU 供應商，
    registry 76 家裡一家都沒有，而「也許該 onboard Largan」這個判斷只活在
    private 研究筆記裡——沒有任何路徑會讓它再次出現（L13：管子只接一頭）。

    判準刻意是**確定性**的，不靠任何人記得標註：
    `entities.extract_entities` 已經把 cashtag 與結構化 source ticker 抽成
    `tickers`，並把能反查 registry 的放進 `company_ids`。**兩者的差集就是候選。**
    這也表示它不會因為研究者換人或那天忘了寫就消失。

    回傳按「被幾筆不同 lead 點名」排序——重複出現是確定性的注意力訊號，
    不是誰的主觀判斷。⚠ 它只回答「誰一直出現卻不在圖裡」，
    **不回答該不該 onboard**：那是使用者的決定，onboarding 會改 registry
    （authority），仍走 `skills/company-onboard`。
    """

    from engine_b.entities import extract_entities, resolve_manual_name

    try:
        from identity.registry import get_registry

        registry = get_registry()
        registered = {
            str(getattr(c, "research_ticker", "") or "").upper()
            for c in registry.companies
        }
        registered |= {
            ticker.split(".", 1)[0]
            for ticker in registered
            if "." in ticker
        }
        registered.discard("")
    except Exception:
        # 讀不到 registry 就不猜：回空集合，而不是把每個 ticker 都報成未登記。
        return []

    seen: dict[str, dict[str, Any]] = {}
    manual_cache: dict[str, tuple[str | None, tuple[str, ...]]] = {}
    for lead in store["leads"].values():
        if lead.get("status") not in _VETTED_STATUSES:
            continue
        # 研究中以純文字點名的公司。cashtag 抽取刻意是零幻覺的 regex（L6），
        # 代價是抓不到「Largan Precision (3008)」這種寫法——而那正是 2026-08-25
        # 促成本函式的實際案例。辨識公司名是語意任務，依 L15 由研究者解析、
        # 這裡只做 deterministic 的 registry 比對，不做模糊比對也不呼叫 LLM。
        for raw_name in (lead.get("refs") or {}).get("onboard_candidate_names") or ():
            name = str(raw_name).strip()
            if not name:
                continue
            if name not in manual_cache:
                manual_cache[name] = resolve_manual_name(name, registry)
            resolved_to, written = manual_cache[name]
            if resolved_to and not include_resolved:
                continue
            row = seen.setdefault(
                name,
                {
                    "ticker": name,
                    "detected_by": "manual",
                    "lead_count": 0,
                    "lead_ids": [],
                    "sample_title": "",
                    "suggested_tickers": list(written),
                    **({"resolved_to": resolved_to} if resolved_to else {}),
                },
            )
            row["lead_count"] += 1
            if len(row["lead_ids"]) < 5:
                row["lead_ids"].append(lead["lead_id"])
            if not row["sample_title"]:
                title = " ".join(str(lead.get("title") or "").split())
                row["sample_title"] = title[:120]
            seen_at = str(lead.get("first_seen") or "")
            if seen_at and (not row.get("first_seen") or seen_at < row["first_seen"]):
                row["first_seen"] = seen_at   # 首次點名（心跳的新點名雷達；Phase 1 Step 1.8）
        entities = extract_entities(
            title=lead.get("title"),
            raw_text=lead.get("raw_text"),
            source=lead.get("source"),
        )
        # company_ids 是已反查成功的；tickers 裡剩下的就是 registry 不認得的。
        if entities["company_ids"] and len(entities["company_ids"]) >= len(
            entities["tickers"]
        ):
            continue
        for ticker in entities["tickers"]:
            upper = str(ticker).upper()
            if upper in registered:
                continue
            if registry.company_id_for_ticker(upper):
                continue
            row = seen.setdefault(
                upper,
                {
                    "ticker": upper,
                    "detected_by": "cashtag",
                    "lead_count": 0,
                    "lead_ids": [],
                    "sample_title": "",
                    "suggested_tickers": [upper],
                },
            )
            row["lead_count"] += 1
            if len(row["lead_ids"]) < 5:
                row["lead_ids"].append(lead["lead_id"])
            if not row["sample_title"]:
                title = " ".join(str(lead.get("title") or "").split())
                row["sample_title"] = title[:120]
            seen_at = str(lead.get("first_seen") or "")
            if seen_at and (not row.get("first_seen") or seen_at < row["first_seen"]):
                row["first_seen"] = seen_at   # 首次點名（心跳的新點名雷達；Phase 1 Step 1.8）
    return sorted(
        seen.values(), key=lambda row: (-row["lead_count"], row["ticker"])
    )


#: 追源 backlog 裡「要有人當場處置」的等待狀態：停滯、到期、沒有 watch 在等它。watches artifact（原 APP「在等什麼」頁
#: 那一區；2026-10-28 頁面併進首頁）與心跳 watch 那一行共用這一份（L16）。
TRACE_NEEDS_ATTENTION_STATES: frozenset[str] = frozenset({"stalled", "expired", "unwatched"})


def trace_needs_attention(rows: Any) -> list[dict[str, Any]]:
    """`trace_backlog` 的列裡要有人當場處置的那幾筆（`TRACE_NEEDS_ATTENTION_STATES`）。"""
    return [dict(row) for row in rows or () if str(row.get("wake_state")) in TRACE_NEEDS_ATTENTION_STATES]


def trace_backlog(store: dict[str, Any], *, watch_data: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """列出 parked 的追源未果項目，避免規則書中的 backlog 變成黑洞。

    舊資料若只有 ``parked_reason`` 含 trace，也會列為 ``unstructured``；這讓
    routine 能顯示資料品質缺口，而不是因缺少新欄位就把歷史項目靜默漏掉。
    ``trace_requires_user`` 只表示需要 access／付費／優先權等人工 authority，
    不表示 claim 可信或可入圖。
    """

    from engine_b.entities import lead_entities
    from engine_b import event_watch as ew_mod

    # 等待狀態的單一 authority（[321]）：每筆 backlog 的「還會不會醒」只由這裡回答。
    if watch_data is None:
        watch_data = ew_mod.load_watches()
    watch_by_lead: dict[str, dict[str, Any]] = {}
    for watch in watch_data.get("watches", []):
        lead_ref = str(watch.get("wake_lead") or "")
        if not lead_ref or watch.get("status") == "consumed":
            continue
        # 同一 lead 若有多筆（重建過），以最新的為準。
        current = watch_by_lead.get(lead_ref)
        if current is None or str(watch.get("created_at")) >= str(current.get("created_at")):
            watch_by_lead[lead_ref] = watch

    rows: list[dict[str, Any]] = []
    for lead in store["leads"].values():
        if lead.get("status") != "parked":
            continue
        refs = lead.get("refs") or {}
        trace_status = str(refs.get("trace_status") or "").strip()
        parked_reason = str(refs.get("parked_reason") or "").strip()
        if not trace_status and "trace" not in parked_reason.lower():
            continue
        # terminal 值由 config/lead_trace_status.json 決定，不寫死在這裡。
        # 2026-08-25 之前這是硬編碼字串，而 trace_status 本身沒有字彙約束——
        # 寫成未登記的同義詞（`primary_source_obtained`）不會報錯，只會讓已完成的
        # lead 永遠掛在 backlog 且 auto_trigger_reachable=false。字彙一旦有行為
        # 後果就必須被強制（L15：解析可以寬鬆，判定必須 deterministic）。
        if get_trace_status_registry().is_terminal(trace_status):
            continue
        requires_user = str(refs.get("trace_requires_user") or "").lower() in {
            "1", "true", "yes",
        }
        full_title = " ".join(str(lead.get("title") or "").split())
        short_title = full_title[:197] + "..." if len(full_title) > 200 else full_title
        trigger_entities = set(refs.get("trace_trigger_entities") or ())
        if not trigger_entities and refs.get("trace_next_trigger"):
            trigger_entities = lead_entities(lead)

        # [321]：等待狀態的 authority 是 Event Watch registry，不再由本函式推導。
        # 舊 `auto_trigger_reachable` 只答「有沒有標的可比對」，卻被讀成「還會不會醒」——
        # 實測 10 筆標的已全數消化的 lead 一律回 true，安靜沉底（L12）。
        watch = watch_by_lead.get(lead["lead_id"])
        if requires_user:
            wake_state, reason = "pq2_manual", None
        elif watch is None:
            wake_state, reason = "unwatched", (
                "沒有對應的 Event Watch：不會被任何事件喚醒，也沒有到期日會讓它現形。"
                "需建立 watch 或改設 trace_requires_user"
            )
        elif watch.get("status") == "expired":
            wake_state, reason = "expired", (
                f"等待已到期（{watch.get('expires')}）——追源型由 daily ⑨ 轉終局 watch_expired 並計數（A3），"
                "不需要人決定；有新的一手文件會以新 lead 回來"
            )
        elif ew_mod.is_stalled(watch):
            wake_state, reason = "stalled", (
                f"具名標的已全部觸發過一輪，被動層短期不會再醒；"
                f"由到期日 {watch.get('expires')} 兜底現形"
                + ("，或由主動輪詢提前撈回" if (watch.get("poll") or {}).get("eligible") else "")
            )
        else:
            wake_state, reason = "watching", None

        rows.append({
            "lead_id": lead["lead_id"],
            "title": short_title,
            "url": lead.get("url") or "",
            "trace_status": trace_status or "unstructured",
            "next_trigger": refs.get("trace_next_trigger") or "unspecified",
            "attempts_ref": refs.get("trace_attempts_ref"),
            "requires_user": requires_user,
            "lane": "pq2_manual_authority" if requires_user else "event_or_scheduled_pq1",
            "wake_state": wake_state,
            "wake_state_reason": reason,
            "watch_id": watch.get("watch_id") if watch else None,
            "expires": watch.get("expires") if watch else None,
            "poll_eligible": bool((watch.get("poll") or {}).get("eligible")) if watch else False,
            # 相容欄位：語意收斂為「這筆現在還會不會被喚醒」，不再是「有沒有標的」。
            "auto_trigger_reachable": wake_state in {"pq2_manual", "watching"},
            "unreachable_reason": reason,
            "review_title": refs.get("trace_review_title"),
            "review_hint": refs.get("trace_review_hint"),
            # 缺 X 三分法 ④（2026-10-30）：公司、管道、搜尋字、日期區間、拿到能不能翻候選狀態——跟著 lead refs 走到待辦池
            "review_company": refs.get("trace_review_company"),
            "review_channel": refs.get("trace_review_channel"),
            "review_search": refs.get("trace_review_search"),
            "review_window": refs.get("trace_review_window"),
            "review_flips_state": refs.get("trace_review_flips_state"),
        })
    return sorted(rows, key=lambda row: (not row["requires_user"], row["lead_id"]))


def parked_without_expiry(store: dict[str, Any], *, watch_data: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """所有 parked lead 裡，**沒有任何機制會讓它回來**的那些（INV-2 的黑洞）。

    ⚠ 這不是 `trace_backlog` 的子集，而是它看不到的那一塊。`trace_backlog` 的入口條件是
    「有 `trace_status` 或 `parked_reason` 含 trace」——park 時**沒有留下任何追源標記**的
    lead 連進都進不去，於是它的 `wake_state=unwatched` 永遠數不到它們。
    `ensure_trace_watch` 的 docstring 逐字寫著「沒有具名標的就不假裝在等，由
    wake_state=unwatched 現形」，而那條路對這一批是走不到的——**管子只接了一頭**（L13-1）。
    事發（2026-09-17，ROADMAP Phase 6）：實測 479 筆 parked 裡有 4 筆屬於這一類，
    而 `trace_backlog` 回報的 `unwatched` 是 0。

    判準刻意**全部可機械驗證**，不讀任何自由文字（L16-3：自由字串不得決定去留）：

    - 有非 consumed 的 Event Watch → 會被事件或到期喚醒；
    - `refs.pq2_ref` 有值 → 球在待辦池那邊，pq2 編號自己有生命週期；
    - 待辦池有**未結案**的項目以 `ref_id` 指回這筆 lead → 同上（對稱面，2026-10-07 補：「向你要文件」型的
      `source_trace_review` 是收集器從 lead 推出來的，pq2 那端有 `ref_id`、lead 這端永遠不會回寫 `pq2_ref`——
      只看 lead 這端的話，每一筆開了口的都被算成黑洞，那天實測 3 筆全是這一型；L17-3）；
    - terminal `trace_status` **而且** `trace_wait_plan` 說不等 → 不需要回來（追源已有終局、也沒有在等的事）；
      2026-10-08 起終局但寫了觸發條件的算「在等」（failure log #15：終局值同時承載兩義，L12）——沒有 watch 就是黑洞；
    - 以上皆無 → **黑洞**。

    待辦池讀不到時當成「沒有任何項目指回來」——寧可多報黑洞，不可少報（INV-2／INV-3 的安全方向）。

    ⚠ `parked_reason` 刻意不採信：它是自由文字。一筆寫著「只是治理公告、無 thesis 內容」
    的 lead 讀起來像終局，但機器讀不到——要讓機器知道它是終局，正確做法是給它一個
    terminal `trace_status`，不是讓這個計數器去讀散文。
    """

    from engine_b import event_watch as ew_mod

    if watch_data is None:
        watch_data = ew_mod.load_watches()
    # 「在等」＝active／fired，或已到期但還沒處置（下一輪 daily ⑨ 會結案）。已處置的到期不算在等——
    # lead 在路上時到期、之後再 park 的那一型曾因此從所有計數器消失（R2-b NB-1）。
    watched = {
        str(watch.get("wake_lead") or "")
        for watch in watch_data.get("watches", [])
        if watch.get("wake_lead") and (
            watch.get("status") in ("active", "fired")
            or (watch.get("status") == "expired" and not watch.get("expiry_resolution")))
    }
    try:
        from engine_b import todo as todo_mod

        asked = {str(item.get("ref_id")) for item in todo_mod.active_items(todo_mod.load()) if item.get("ref_id")}
    except Exception:  # noqa: BLE001 — 讀不到就當沒有（多報不少報）
        asked = set()
    registry = get_trace_status_registry()
    holes: list[dict[str, Any]] = []
    for lead in store["leads"].values():
        if lead.get("status") != "parked":
            continue
        lead_id = str(lead.get("lead_id") or "")
        if lead_id in watched or lead_id in asked:
            continue
        refs = lead.get("refs") or {}
        if str(refs.get("pq2_ref") or "").strip():
            continue
        trace_status = str(refs.get("trace_status") or "").strip()
        if trace_status and registry.is_terminal(trace_status) and trace_wait_plan(lead) is None:
            continue
        title = " ".join(str(lead.get("title") or "").split())
        holes.append({
            "lead_id": lead_id,
            "source": lead.get("source") or "",
            "title": title[:197] + "..." if len(title) > 200 else title,
            "first_seen": lead.get("first_seen"),
            "trace_status": trace_status or None,
        })
    return sorted(holes, key=lambda row: (str(row["first_seen"]), row["lead_id"]))


def has_trace_receipt(lead: Mapping[str, Any]) -> bool:
    """停放的 lead 帶追源 receipt＝`requeue_trace` 叫得回來（排回資格與休眠分類缺口共用這一個定義，L16）。"""
    refs = lead.get("refs") or {}
    return bool(refs.get("trace_status")) or "trace" in str(refs.get("parked_reason") or "").lower()


def requeue_trace(
    store: dict[str, Any],
    lead_id: str,
    *,
    trigger: str,
    reason: str,
    requeued_at: str | None = None,
) -> dict[str, Any]:
    """把 exact trace review 從 parked 重新排入 pq1。**不寫 `triage`**——排回是重排，不是判斷。

    ⚠ 2026-09-26（Phase 2 Step 2.9b，Phase 1 待決 #14＋#17）：原本這裡把 `lead["triage"]` 整包重建
    （`decision: go`、`decided_at`＝排回時間、`reason`＝排回理由），看起來像剛 triage 過——心跳「分類層上次成功」
    與事件監看都得另寫判別把它排除（L12：一個欄位兩種語意）。現在只追加 `lead["requeued"]`（時間、觸發、
    理由、原狀態、叫醒它的 watch），`triage` 保持原始那一筆，「triage 的寫入者只有 `leads.triage()`」字面成立。
    原始 triage 沒有分類的，排回後由分類健康審查單獨計數並指出 consumer（`classification_gaps`，INV-4），
    **不重判 go／no_go**。使用者觸發（`user_go` 等）的優先旗標記在 `requeued` 那一筆，由排序讀。
    """

    cleaned_trigger = str(trigger or "").strip()
    cleaned_reason = str(reason or "").strip()
    if not cleaned_trigger or not cleaned_reason:
        raise ValueError("trace requeue 必須附 trigger 與 reason")
    lead = _require(store, lead_id)
    if lead["status"] != "parked":
        raise LeadStateError(f"trace requeue 只允許 parked；現況 {lead['status']}")
    if not has_trace_receipt(lead):
        raise LeadStateError("lead 沒有 trace backlog receipt")

    stamp = requeued_at or _now()
    requeued = lead.setdefault("requeued", [])
    if not isinstance(requeued, list):
        raise ValueError("requeued 必須是 list")
    watch_id = (cleaned_trigger.split(":", 1)[1]
                if cleaned_trigger.startswith("event_watch:") else None)
    requeued.append({
        "at": stamp,
        "from_status": lead["status"],
        "trigger": cleaned_trigger,
        "reason": cleaned_reason,
        "watch_id": watch_id,
        "user_requested": cleaned_trigger in USER_REQUEUE_TRIGGERS,
    })
    lead["status"] = "triaged_go"
    lead.setdefault("refs", {}).update({
        "trace_requeued_at": stamp,
        "trace_requeue_trigger": cleaned_trigger,
    })
    return lead


def last_entered_pq1_at(lead: Mapping[str, Any]) -> str:
    """這則 lead **最後一次進入 pq1** 的時間（ISO 字串；都沒有就回空字串）。

    ＝ triage 的時間與最後一次追源排回（`lead["requeued"]`）取較晚者。2026-09-26（Step 2.9b 的回歸修正）：
    排回不再改寫 `triage.decided_at` 之後，原本拿 `decided_at` 當「進佇列時間」的消費端（稽核 QueueLiveness、
    重新停放時建追源 watch 的 `created_at`）會把今天才排回的 lead 讀成幾週前——同一件事要有一個定義（L16）。
    """
    stamps = [str((lead.get("triage") or {}).get("decided_at") or "")]
    stamps += [str(r.get("at") or "") for r in lead.get("requeued") or () if isinstance(r, Mapping)]
    return max(stamps)


#: 使用者本人觸發的排回（給排序的「使用者指定」一鍵讀；`engine_b/priority.py::rank_lead`）。
#: `user_document`（2026-10-07）：向你要文件——使用者提供了文件才排回（`todo dispatch <n> --doc …`）。
USER_REQUEUE_TRIGGERS = frozenset({"user_go", "user_requested", "access_granted", "user_document"})


_PRIORITY_FLAG_KEYS = (
    "contradiction",
    "novelty",
    "independent_source",
    "user_requested",
)

#: PASS 的分類是誰下的（`triage.classification.classified_by`；封閉字彙——它有行為後果，同義詞也拒收，L16）。
#: `triage_semantic_v1`＝daily 的分類層（與舊資料同一個值）；`interactive:graph_walk`＝研究 session 從走圖問句
#: 起研究時自己鑄、自己 triage 的 lead（Phase 4 Step 4.5b）；`interactive:directed`＝研究 session 照使用者點名或
#: plan 指定的題目起研究、自己鑄自己 triage 的 lead——**不是走圖命中**（Phase 5 Step 5.1，#34：cw_dfb 那則來源是
#: `directed:`，卻只能標成 graph_walk，量測時會把它算成走圖的產出）。心跳的「分類層上次成功」與佇列段把
#: `interactive:*` 分開計：互動 session 下的判斷不是分類層跑過（L12：一個欄位兩種語意）。
#: `interactive:backfill`（Phase 9E Step 9E.1 第 9 點，2026-12-11）＝研究的一輪替 daily 補分（每日上限截掉、無內文、LLM 失敗
#: 留下的「未 triage」，9E.3 起排程輪與互動輪都做）——lead 是 daily 進來的、不是 session 起的研究，所以**不算進「互動起的研究
#: lead」**、也不算分類層跑過；**不得借用 `interactive:directed`**（那會把補分的算成使用者點名的，9E.6「點名的永不由程式停放」跟著錯）。
SEMANTIC_CLASSIFIER = "triage_semantic_v1"
BACKFILL_CLASSIFIER = "interactive:backfill"
CLASSIFIED_BY = frozenset({SEMANTIC_CLASSIFIER, "scheduled:deep_dive", "interactive:graph_walk", "interactive:directed", BACKFILL_CLASSIFIER})


def correct_classified_by(store: dict[str, Any], lead_id: str, value: str, *, pq2: int, reason: str,
                          at: str | None = None) -> dict[str, Any]:
    """更正一則已分類 lead 的 `triage.classification.classified_by`（Phase 6 Step 6.3f；**只在使用者對 pq2 go 之後呼叫**）。

    為什麼要有它：Phase 4 Step 4.5b 之前，互動 session 下的 PASS 一律記成 `triage_semantic_v1`（分類層的值），
    `interactive:directed` 在 Phase 5 Step 5.1 才進字彙——舊紀錄會讓心跳「分類層上次成功」與佇列段把互動判斷算成分類層的產出（L12）。
    只改這一個欄位；舊值與更正收據記在同一個 classification 上（`classified_by_correction`），不刪任何東西。
    值仍走封閉字彙 `CLASSIFIED_BY`（同義詞拒收）；沒有 classification 的 lead 拒收（那不是更正，是補分類）。
    """
    if value not in CLASSIFIED_BY:
        raise ValueError(f"classified_by 未登記：{value!r}（封閉字彙：{sorted(CLASSIFIED_BY)}）")
    if not (reason or "").strip():
        raise ValueError("更正必須附 reason")
    lead = _require(store, lead_id)
    classification = (lead.get("triage") or {}).get("classification")
    if not isinstance(classification, dict):
        raise LeadStateError(f"{lead_id} 沒有 classification——那不是更正 classified_by，是補分類")
    before = classification.get("classified_by")
    classification["classified_by"] = value
    classification["classified_by_correction"] = {"from": before, "to": value, "pq2": int(pq2),
                                                  "reason": reason.strip(), "at": at or _now()}
    return {"lead_id": lead_id, "from": before, "to": value}


def triage(
    store: dict[str, Any],
    lead_id: str,
    *,
    go: bool,
    tier: int,
    reason: str,
    priority_flags: Mapping[str, Any] | None = None,
    classification: Mapping[str, Any] | None = None,
    decided_at: str | None = None,
    decided_by: str | None = None,
    classified_by: str | None = None,
    covered_by: str | None = None,
) -> dict[str, Any]:
    """對 pending lead 下 triage 判斷，轉入 triaged_go／triaged_no_go。

    classified_by（可選，Phase 4 Step 4.5b）：PASS 分類是誰下的，封閉字彙 `CLASSIFIED_BY`；
    不給＝`triage_semantic_v1`（行為與舊版相同）。只對有 classification 的 PASS 有意義。

    decided_by（可選，Phase 1 Step 1.2a）：誰下的判斷——`harvest:auto_no_go_forms`（機械 FILTER）、
    `claude-p:<session_id>`（daily 的分類層，Step 1.3）。舊資料沒有這欄＝legacy，讀取端不得要求它。
    它讓「分類層上次分出東西是什麼時候」不必去 parse 理由散文（L16）。

    tier 只是 triage 的初步來源分級記錄，**不是** evidence tier，不影響入圖
    強度（plan R2 不變式）；真正 evidence tier 由 source-trace／lead-intake 決定。

    priority_flags（可選）記 signal-triage 五要素中的 boolean 訊號
    （contradiction／novelty／independent_source／user_requested），供 priority 計分用；不影響
    狀態機、不影響 evidence tier。

    classification 是 PASS 當下的結構化注意力語意。production CLI 對 PASS 強制
    必填；函式層保留 ``None`` 只為讀寫舊資料與低階測試相容，production drain 會
    將缺分類的 active lead 明列 withheld，不再以 unknown 參與排序。
    """
    if not (1 <= int(tier) <= 4):
        raise ValueError("triage tier 必須是 1–4")
    if not (reason or "").strip():
        raise ValueError("triage 必須附 reason（含 no-go 也要記原因）")
    if not go and classification is not None:
        raise ValueError("FILTER／no-go 不應寫 classification")
    if classified_by is not None and classified_by not in CLASSIFIED_BY:
        raise ValueError(f"classified_by 未登記：{classified_by!r}（封閉字彙：{sorted(CLASSIFIED_BY)}）")
    if classified_by is not None and classification is None:
        raise ValueError("classified_by 只能配 PASS 的 classification 一起寫")
    lead = _require(store, lead_id)
    from .lead_state import relay, covered, title_only, title_result, evidence_version
    linked = False
    checked_no_change = False
    if title_only(lead):
        result = title_result(lead, store)
        if not result:
            raise LeadStateError("搜尋標題未核原件，先補查或保留待處理")
        linked = result == "承接"
        checked_no_change = result == "無新增"
        if go != (result == "已核原文"):
            raise LeadStateError("讀到新增原文走 PASS，已有承接或無新增才排除")
    if not go:
        if covered_by or (relay({"reason": reason}) and not (linked or checked_no_change)):
            if not covered_by:
                covered_by = next((key for key in re.findall(r"lead_[0-9a-f]{32}", reason)
                                   if covered(lead, store["leads"].get(key))), None)
            if not covered(lead, store["leads"].get(covered_by)):
                raise LeadStateError("未核到同一事實的承接者，請先追原件或 PASS")
    target = "triaged_go" if go else "triaged_no_go"
    if target not in ALLOWED_TRANSITIONS[lead["status"]]:
        raise LeadStateError(f"只能對 pending lead triage；現況 {lead['status']}")
    flags = {
        key: bool((priority_flags or {}).get(key))
        for key in _PRIORITY_FLAG_KEYS
        if (priority_flags or {}).get(key)
    }
    stamp = decided_at or _now()
    classification_record: dict[str, Any] | None = None
    if go and classification is not None:
        from engine_b import priority

        classification_record = priority.validate_classification(classification)
        classification_record["classified_by"] = classified_by or SEMANTIC_CLASSIFIER
        classification_record["classified_at"] = stamp
        classification_record["reason"] = str(
            classification_record.get("reason") or reason
        ).strip()
        classification_record = priority.validate_classification(
            classification_record,
            require_receipt=True,
        )

    lead["status"] = target
    triage_record: dict[str, Any] = {
        "decision": "go" if go else "no_go",
        "tier": int(tier),
        "reason": reason.strip(),
        "decided_at": stamp,
        "priority_flags": flags,
    }
    if linked:
        triage_record["search_owner"] = lead["coverage_checks"][-1]["owner"]
    if not go and covered_by:
        triage_record["covered_by"] = covered_by
        triage_record["covered_version"] = evidence_version(store["leads"][covered_by])
        original = (store["leads"][covered_by].get("refs") or {}).get("trace_original_url")
        if original:
            triage_record["covered_original_url"] = original
        triage_record["filter_kind"] = "duplicate"
    if decided_by:
        triage_record["decided_by"] = str(decided_by)
    if classification_record is not None:
        triage_record["classification"] = classification_record
    lead["triage"] = triage_record
    if go:
        requeued = _requeue_related_trace_backlog(
            store,
            event_lead_id=lead_id,
            event_at=stamp,
        )
        if requeued:
            # receipt 掛在觸發 lead 的 triage 上，讓 routine 能說明本次額外
            # pq1 jobs 從哪個 event 來；它不是 claim／graph authority。
            lead["triage"]["related_trace_requeues"] = requeued
    return lead


# 寫入端接受的 trace 觸發類型（`trace_trigger_kind` ref 的合法值；`advance` 擋拼字錯誤）。
# ⚠ 判斷不在這裡：[321] 起等待條件由 Event Watch 判定，`primary_source_signal`
# 在建 watch 時映射到 `entity_filing_signal`（判準本就相同）——kind 的行為 SSOT 是 `event_watch.WATCH_KINDS`。
# 2026-10-08（failure log #1、#15）：補上停放預設會寫的 `entity_filing_signal`、`date`，與明確不等的 `none`
# （之前這份只有兩個值、而且沒人檢查——10-07 AAOI 那次明示寫入的 `entity_filing_signal` 就不在裡面）。
TRACE_TRIGGER_KINDS = frozenset({"related_entity_signal", "primary_source_signal", "entity_filing_signal",
                                 "date", TRACE_NO_WAIT})

# tier 判準的 SSOT 在 lead_refs（event_watch 也用同一份）。[321] 之前這裡與
# event_watch.py 各有一份字面值，L16 的教科書案例。
_is_primary_source = is_primary_source


def _requeue_related_trace_backlog(
    store: dict[str, Any],
    *,
    event_lead_id: str,
    event_at: str,
) -> list[str]:
    """新 triage PASS lead 以具名標的喚醒相關 trace backlog。

    [321] 起這只是 Event Watch 的**相容轉接層**：真正的等待條件住在
    `library/leads/event_watches.json`，由 `event_watch.check_watches` 判定。
    保留本函式是為了讓 triage 流程的自動化程度不變（PASS 當下就把相關 parked
    lead 排回 pq1），呼叫端不必改。

    舊路徑（掃 parked leads 的 refs 自行比對）只在 registry 尚未涵蓋該 lead 時
    作為 fallback——遷移完成後應為空集合，若持續非空代表有 lead 沒建 watch。
    """

    from engine_b.entities import lead_entities
    from engine_b import event_watch as ew

    event_lead = _require(store, event_lead_id)
    event_entities = lead_entities(event_lead)
    if not event_entities:
        return []

    requeued: list[str] = []
    #: 重排失敗而被跳過的（缺 trace receipt 的舊 parked lead）。**不得靜默丟掉**（INV-3）。
    skipped: list[dict[str, str]] = []
    # --- 主路徑：Event Watch registry ---
    watch_data = ew.load_watches()
    covered: set[str] = {
        str(w.get("wake_lead"))
        for w in watch_data.get("watches", [])
        if w.get("wake_lead")
    }
    if covered:
        fired = ew.check_watches(
            watch_data,
            leads={event_lead_id: event_lead},
        )
        touched = False
        for watch in fired:
            lead_id = watch.get("wake_lead")
            if not lead_id or lead_id not in store["leads"]:
                continue
            candidate = store["leads"][lead_id]
            # 日期型到期不是這則 lead 叫醒的：留 fired 交 consume-fired（同一輪 daily 的 ⑨；標 watch:<id>、叫醒過即 consume）。
            # 記成 related_triaged_lead 會讓人去讀不相干的觸發 lead（failure log #191：14 筆，共用標的都是空的）。
            if watch.get("kind") == "date" or (watch.get("until") and watch.get("kind") in ew.SCREENED_WAKE_KINDS):
                continue
            if candidate.get("status") != "parked":
                ew.reactivate(watch_data, watch["watch_id"])
                touched = True
                continue
            # #96：只比發文公司的叫醒先擋著（留 fired）——預篩標了觸及或看不出、或互動判定觸及，consume-fired 才排回；
            # 擋下的由 `event_watch wake-queue` 現形，不重排、不重停（停放理由與處置一筆都不動）。
            # 已明示不等的 lead 也留 fired，由 consume-fired 收掉並記理由（#130）。
            if _stale_trace_wake(candidate, watch) or not ew.wake_released(watch):
                continue
            shared = watch.get("woken_by", {}).get("shared_entities") or []
            try:
                requeue_trace(
                    store,
                    lead_id,
                    trigger=f"related_triaged_lead:{event_lead_id}",
                    reason=(
                        f"Event Watch {watch['watch_id']} 觸發：新 triage PASS lead "
                        f"{event_lead_id} 與等待中的追源共用具名標的 {', '.join(shared)}"
                        "；事件觸發 bounded pq1 重查"
                    ),
                    requeued_at=event_at,
                )
            except LeadStateError as exc:
                # ⚠⚠ **一筆壞掉的 parked lead 不得阻斷整個 triage**（2026-09-20 實測）。
                # 事發：triage 一條全新的 pending lead 時整個命令失敗，錯誤是
                # 「lead 沒有 trace backlog receipt」——**那條壞掉的不是被 triage 的那條**，
                # 是一條 entity 有交集的**舊 parked lead**（全庫實測 4 條缺 receipt）。
                # 分類層是 daily 排程在跑的，所以這等於一筆舊髒資料可以擋住每天的分流，
                # 而且錯誤訊息指向的是別條 lead——看的人會去檢查錯的東西。
                # ⚠ 改成 skip **並且計數**（INV-3：不得靜默）：跳過的進 `skipped` 回給呼叫端，
                # 由 `classification-health` 之類的常駐檢查現形，而不是讓它安靜消失。
                skipped.append({"lead_id": lead_id, "watch_id": watch["watch_id"],
                                "reason": str(exc)})
                # 不靜默：daily 的 stderr 末段（1500 字）進執行紀錄 `daily_run_<日期>.json` 的 `stderr_tail`
                # ——只是留痕，步驟成功時心跳不印它（還沒有常駐計數器，見本函式結尾）。
                print(f"警告：跳過重排 {lead_id}（{exc}）——該 parked lead 缺 trace receipt，"
                      "triage 本身照常完成", file=_sys.stderr)
                ew.reactivate(watch_data, watch["watch_id"],
                              note=f"重排失敗（{exc}）——待修 trace receipt 後再叫醒")
                touched = True
                continue
            # 稽核欄位：哪個事件把它叫醒的、由哪個 watch 判定。消化標記已移進 watch，
            # 但「誰觸發的」仍留在 lead 上——它是這筆 lead 的歷史，不是等待條件。
            candidate.setdefault("refs", {}).update({
                "trace_trigger_event_ref": f"lead:{event_lead_id}",
                "trace_trigger_watch_ref": watch["watch_id"],
            })
            # lead 型 watch 重查未果時等待條件依然成立，回 active 續等；
            # 標的已進 consumed，到期由 expires 收斂。
            ew.reactivate(watch_data, watch["watch_id"])
            touched = True
            requeued.append(lead_id)
        if touched or fired:
            ew.save_watches(watch_data)

    # 沒有 fallback 路徑。[321] 遷移後實測「未被 registry 涵蓋的 backlog」為 0 筆，
    # 留一份平行實作只會讓兩邊再度偏離（L16：重造品會開始偏離，而偏離不報錯）。
    # 未涵蓋的 lead 由 trace_backlog 以 wake_state=unwatched 現形，交人處置。
    # ⚠ `skipped` 刻意不併進回傳值（那會動 contract 與所有呼叫端）——它已在發生當下
    # 印到 stderr，而 daily 的 stderr 末段進執行紀錄的 `stderr_tail`。要讓它有常駐計數器是
    # 另一件事（開發項），不在這次的修復範圍：這次只保證**一筆壞資料不再擋住整個分類層**。
    return sorted(requeued)


def close_expired_trace_watches(store: dict[str, Any], watch_data: dict[str, Any]) -> list[dict[str, str]]:
    """追源型（`wake_lead`）watch 到期 → lead 的 `trace_status` 轉終局 `watch_expired`、watch 記處置（Phase 1 Step 1.7；A3）。

    ⚠ 這與 AGENTS「每筆有到期，到期是重問不是丟」、G7「到期＝進 pq2 重問」字面上有張力——使用者已核准（定案 #3）：
    **追源型的重問＝轉終局並計數現形，不佔 pq2**（AGENTS：lead 留在 pq1、不占 pq2 編號）；需要人決定的等待才鑄
    `watch_decision`。計數由心跳印「追源到期結案 N（今日 M）」。只動 parked 的 lead；已經在路上或終局的只記處置。"""
    from engine_b import event_watch as ew

    registry = get_trace_status_registry()
    # 同一 lead 已有還在等的 watch（研究完重新 park 建的新一輪）→ 這筆到期的是上一輪，不動 lead（NB-1）
    live = {str(w.get("wake_lead")) for w in watch_data.get("watches", [])
            if w.get("wake_lead") and w.get("status") in ("active", "fired")}
    closed: list[dict[str, str]] = []
    for watch in watch_data.get("watches", []):
        if watch.get("status") != "expired" or not watch.get("wake_lead") or watch.get("expiry_resolution"):
            continue
        lead_id = str(watch["wake_lead"])
        lead = store["leads"].get(lead_id)
        trace_status = str(((lead or {}).get("refs") or {}).get("trace_status") or "").strip()
        if lead_id in live:
            kind = "superseded_by_newer_watch"
        elif lead is None:
            kind = "lead_missing"
        elif lead.get("status") == "parked":
            # 本輪已到期且無新等待。一般補登不得改早期問題的觸發條件，
            # 到期處置則只能關閉這一次等待，保留已查得的終局（包括反證）。
            updates = {"trace_trigger_kind": TRACE_NO_WAIT}
            if trace_status and registry.is_terminal(trace_status):
                kind = "lead_already_terminal"
            else:
                updates["trace_status"] = "watch_expired"
                kind = "trace_closed"
            _require_dive_classification(lead_id, {**lead, "refs": {**(lead.get("refs") or {}), **updates}})
            _apply_ref_updates(lead, validate_ref_updates(updates), at=_now())
        elif lead.get("status") in ("applied", "triaged_no_go"):
            kind = "lead_closed"
        else:
            kind = "lead_in_flight"
        ew.resolve_expiry(watch_data, str(watch["watch_id"]), {
            "kind": kind, "lead_id": lead_id, "lead_status": (lead or {}).get("status")})
        closed.append({"watch_id": str(watch["watch_id"]), "lead_id": lead_id, "outcome": kind})
    return closed


def consume_fired_lead_watches(
    store: dict[str, Any],
    watch_data: dict[str, Any],
    *,
    at: str | None = None,
) -> dict[str, Any]:
    """把**所有**已 fired、喚醒對象是追源 lead 的 watch 消化掉（佇列段 1：fired_lead_requeue）。

    為什麼需要一個獨立的 consumer（2026-09-08 實測 34 筆卡死）：`check_watches` 有兩個
    呼叫端——triage PASS 路徑只處理 `wake_lead`、`todo sync` 只處理 `wake_pq2`——而
    check 的回傳只含**這一次**新觸發的 watch。A 端把 B 端該處理的 watch 標成 fired 存檔後，
    B 端再呼叫 check 時它已不是 active，永遠不會再出現在回傳清單裡。兩個 consumer
    各自正確，合起來是一個洞。本函式改掃 `status == "fired"` 本身，不依賴誰觸發的。

    三種處置，全部留 receipt（INV-3：每個 filter 都能報 accepted／filtered／reasons）：

    - lead 仍 `parked` → `requeue_trace` 回 pq1（沿用最近合法 triage receipt），watch 回 active
      續等（等待條件「拿到那份原文」在重查未果時依然成立；標的已進 consumed_entities）。
    - lead 已在路上（pending／triaged_go／researching／action_prepared）→ 只把 watch 回 active，
      不重複排隊。
    - lead 已終局（applied／triaged_no_go）或不存在 → watch 直接 consumed（沒有東西可醒）。
    - `requeue_trace` 拒絕（lead 沒有 trace receipt）→ **留在 fired 現形**並記 skipped 理由，
      不硬塞。
    - lead 仍 `parked`、但叫醒還沒過預篩（`event_watch.wake_screen` 擋下：還沒標旗，或標了無關）→ **留在 fired**、
      記進 `held`（failure log #96：只比發文公司的叫醒五次誤叫回 59 則）；由 `wake-queue` → `wake-judge` 互動判定。

    不改任何 authority：只動 lead 的 status／triage receipt 與 watch 的 status。
    """
    from engine_b import event_watch as ew

    stamp = at or _now()
    requeued: list[str] = []
    reactivated: list[str] = []
    consumed: list[dict[str, str]] = []
    skipped: list[dict[str, str]] = []
    held: list[dict[str, str]] = []
    for watch in watch_data.get("watches", []):
        if watch.get("status") != "fired" or not watch.get("wake_lead"):
            continue
        watch_id = str(watch["watch_id"])
        lead_id = str(watch["wake_lead"])
        woken = watch.get("woken_by") or {}
        lead = store["leads"].get(lead_id)
        if lead is None:
            ew.consume_fired(watch_data, watch_id)
            consumed.append({"watch_id": watch_id, "lead_id": lead_id, "reason": "lead 不存在"})
            continue
        status = str(lead.get("status") or "")
        if status == "parked" and _stale_trace_wake(lead, watch):
            ew.consume_fired(watch_data, watch_id)
            consumed.append({"watch_id": watch_id, "lead_id": lead_id, "reason": "lead 已明示不等（trace_trigger_kind=none）"})
            continue
        # 到日可重問，不能用尚未判完的文件擋住它。合併的是工作，文件本身仍然待判。
        dated = (watch.get("kind") in ew.SCREENED_WAKE_KINDS and bool(watch.get("until"))
                 and ew.due_with_event(watch, datetime.fromisoformat(stamp).astimezone(ew._local_timezone()).date()))
        if status == "parked" and watch.get("kind") in ew.SCREENED_WAKE_KINDS and watch.get("until"):
            from .research_handoff import same_date, same_target
            if (not trace_wait_plan(lead) or not same_target(lead, watch) or not same_date(lead, watch)
                    or (woken.get("kind") == "date" and not dated)):
                skipped.append({"watch_id": watch_id, "lead_id": lead_id, "reason": "回查日或原題未核"})
                continue
            if dated:
                ew.collect_recheck_files(watch, store["leads"], stamp)
                woken = watch["woken_by"]
        if status == "parked" and not dated and not ew.wake_released(watch):
            # 不帶 `wake_screen` 的結論（2026-12-11 R2 B1）：排程 drain 在判叫醒之前先跑 consume-fired、整份結果印出來——
            # 「標無關／還沒預篩」寫在這裡，判的人就先看到了預篩結論。擋著的原因由 `wake-queue` 判定時讀全文自己判。
            held.append({"watch_id": watch_id, "lead_id": lead_id, "trigger_lead": str(woken.get("lead_id") or "")})
            continue
        if status == "parked":
            shared = ", ".join(woken.get("shared_entities") or []) or "（未記錄）"
            trigger_lead = str(woken.get("lead_id") or "")
            if woken.get("kind") == "date":
                reason = f"Event Watch {watch_id} 到日 {watch['until']}，排回原題重查"
            elif woken.get("kind") == "poll_hit":
                # T2 輪詢命中、互動判定觸及（2026-10-06）：沒有觸發 lead，觸發的是那則網址與判定的理由
                reason = (f"Event Watch {watch_id} 由 T2 輪詢命中叫醒（{woken.get('url')}；互動判定觸及："
                          f"{woken.get('note')}）；由 consume-fired 排回 pq1 做 bounded 重查")
            else:
                current = ew.flag_for_current(watch)
                if woken.get("screen") == "judged":
                    screen = "；互動判定觸及"
                elif current:
                    screen = f"；預篩 {current.get('verdict')}" + (
                        f"（引文：{str(current.get('quote'))[:120]}）" if current.get("quote") else "")
                else:
                    screen = ""
                reason = (f"Event Watch {watch_id} 已觸發（{watch.get('kind')}；共用具名標的 {shared}"
                          f"{'；觸發 lead ' + trigger_lead if trigger_lead else ''}{screen}）"
                          "；由 consume-fired 排回 pq1 做 bounded 重查")
            try:
                requeue_trace(
                    store,
                    lead_id,
                    trigger=f"event_watch:{watch_id}",
                    reason=reason,
                    requeued_at=stamp,
                )
            except (LeadStateError, ValueError) as exc:
                skipped.append({"watch_id": watch_id, "lead_id": lead_id, "reason": str(exc)})
                continue
            lead.setdefault("refs", {}).update({
                "trace_trigger_event_ref": (
                    f"lead:{trigger_lead}" if trigger_lead else f"watch:{watch_id}"
                ),
                "trace_trigger_watch_ref": watch_id,
            })
            # 日期型等的是那一天，叫醒過就完成了（回 active 會每輪再醒）；再停放時建下一輪。
            if dated:
                woken["recheck_on"] = watch["until"]
            (ew.consume_fired if watch.get("kind") == "date" or dated else ew.reactivate)(watch_data, watch_id)
            requeued.append(lead_id)
        elif status in {"pending", "triaged_go", "researching", "action_prepared"}:
            if watch.get("kind") == "date" or dated:
                ew.consume_fired(watch_data, watch_id)
                consumed.append({"watch_id": watch_id, "lead_id": lead_id, "reason": f"日期到、lead 已在路上：{status}"})
                continue
            ew.reactivate(watch_data, watch_id)
            reactivated.append(lead_id)
        else:
            ew.consume_fired(watch_data, watch_id)
            consumed.append({"watch_id": watch_id, "lead_id": lead_id, "reason": f"lead 已終局：{status}"})
    return {
        "at": stamp,
        "requeued": sorted(requeued),
        "reactivated": sorted(reactivated),
        "consumed": consumed,
        "skipped": skipped,
        "held": held,
    }


def record_run(
    store: dict[str, Any],
    *,
    source: str,
    result: str,
    new: int,
    run_at: str | None = None,
    failure_class: str | None = None,
    cost_usd: float | None = None,
    provenance_errors: int | None = None,
    filter_report: Mapping[str, Any] | None = None,
) -> None:
    """記一次 harvest run 結果。

    `filter_report`（2026-11-03）：這一輪的過濾報告（例：MOPS 全市場 `select_tickers` 的 input／accepted／
    filtered_not_watched／filtered_unresolved_ticker），存成 `filter`——INV-3：每個 filter 都能報它丟了什麼。

    `provenance_errors`（Phase 1 Step 1.4）：這一輪有幾筆來源宣告驗證失敗（lead 仍登記、只是沒帶宣告）。
    只有非零才寫——它必須在 harvest log 上現形，不得被 `_register_all` 的泛用 ValueError 吞掉（INV-3）。parse_failed／fetch_failed 都必須誠實入帳
    （plan R4：解析失敗 ≠ 無新文）。

    `cost_usd`（2026-09-17，ROADMAP Phase 3）：這一輪付了多少錢。**只有付費來源會帶**，
    免費來源留空——`0` 與「這條來源不花錢」是兩件事，壓成同一格就沒辦法回答
    「這個月付費抓了多少」。月度上限靠它加總（`monthly_spend_usd`）。
    """
    if result not in HARVEST_RESULTS:
        raise ValueError(f"未知 harvest result：{result}")
    if failure_class is not None and failure_class not in HARVEST_FAILURE_CLASSES:
        raise ValueError(f"未知 harvest failure_class：{failure_class}")
    if result == "ok" and failure_class is not None:
        raise ValueError("successful harvest run cannot have failure_class")
    entry = {
        "run_at": run_at or _now(),
        "source": source,
        "result": result,
        "new": int(new),
    }
    if failure_class is not None:
        entry["failure_class"] = failure_class
    if cost_usd is not None:
        entry["cost_usd"] = round(float(cost_usd), 4)
    if provenance_errors:
        entry["provenance_errors"] = int(provenance_errors)
    if filter_report is not None:
        entry["filter"] = {str(k): int(v) for k, v in filter_report.items()}
    store["harvest_log"].append(entry)


def monthly_spend_usd(store: dict[str, Any], *, month: str, prefix: str = "x:") -> float:
    """某個月份（`YYYY-MM`）某類來源的付費總額。

    ⚠ 只加總**確實帶了 `cost_usd`** 的紀錄。舊紀錄沒有這個欄位，它們算 0——
    這會讓上限在剛上線時偏寬鬆，而那是正確的方向：寧可少擋，也不要拿一個猜出來的
    歷史花費去擋住今天該抓的東西。
    """
    total = 0.0
    for entry in store.get("harvest_log") or []:
        if not str(entry.get("source") or "").startswith(prefix):
            continue
        if str(entry.get("run_at") or "")[:7] != month:
            continue
        value = entry.get("cost_usd")
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            total += float(value)
    return round(total, 4)


def unresolved_harvest_failures(store: dict[str, Any]) -> list[dict[str, Any]]:
    """Return only sources whose latest recorded attempt still failed。"""

    latest: dict[str, dict[str, Any]] = {}
    for raw in store.get("harvest_log") or []:
        if not isinstance(raw, dict) or not str(raw.get("source") or "").strip():
            continue
        latest[str(raw["source"])] = dict(raw)
    return [
        latest[source]
        for source in sorted(latest)
        # `budget_exhausted` 不是失敗（見 HARVEST_RESULTS 的註解）：它是預算保護生效，
        # 要看的人是「這個月還能不能抓」，不是「這條來源壞了沒」。
        if latest[source].get("result") not in ("ok", "budget_exhausted")
    ]


def budget_halted_sources(store: dict[str, Any]) -> list[dict[str, Any]]:
    """最近一輪因為預算上限而沒抓的來源。**心跳第 1 段要印它**——
    否則「這個月不再抓了」會安靜地發生，而使用者以為系統還在看。"""
    latest: dict[str, dict[str, Any]] = {}
    for raw in store.get("harvest_log") or []:
        if isinstance(raw, dict) and str(raw.get("source") or "").strip():
            latest[str(raw["source"])] = dict(raw)
    return [latest[s] for s in sorted(latest) if latest[s].get("result") == "budget_exhausted"]


def status_counts(store: dict[str, Any]) -> dict[str, int]:
    """各狀態計數，給 session digest／brief 用。"""
    counts: dict[str, int] = {}
    for lead in store["leads"].values():
        counts[lead["status"]] = counts.get(lead["status"], 0) + 1
    return counts


CLASSIFICATION_REQUIRED_STATUSES: frozenset[str] = frozenset(
    {"triaged_go", "researching", "action_prepared"}
)


def classification_gaps(store: dict[str, Any]) -> list[dict[str, Any]]:
    """列出 active pq1 lead 的缺漏／非法 classification receipt。

    ``unknown`` 仍是歷史相容 sentinel，但 active queue 不得靠它排序。這個 health
    surface 只讀本機 leads authority，不讀 Neo4j、Sheet 或 private runtime。
    """

    from engine_b import priority

    rows: list[dict[str, Any]] = []
    for lead_id, lead in store["leads"].items():
        if lead.get("status") not in CLASSIFICATION_REQUIRED_STATUSES:
            continue
        record = priority.classification(lead)
        issue = "missing"
        if record:
            try:
                # 健康審查讀的是已落盤的舊 receipt：legacy 值（`ranking`）照常認得，不是缺口。
                priority.validate_classification(record, require_receipt=True, allow_legacy=True)
            except priority.ClassificationValidationError as exc:
                issue = str(exc)
            else:
                continue
        title = " ".join(str(lead.get("title") or "").split())
        # 排回的舊 lead 缺分類（Phase 1 待決 #14）：單獨標出並指出 consumer（INV-4），**不排除在審查外**。
        # 有歷史 receipt 的走確定性還原；沒有的要語意分類——互動 session 產 JSON 後套用，只補分類、不重判 go／no_go。
        requeued = bool(lead.get("requeued")) or bool((lead.get("refs") or {}).get("trace_requeued_at"))
        restorable = any(((e.get("triage") or {}).get("classification"))
                         for e in lead.get("triage_history") or () if isinstance(e, dict))
        consumer = ("python scripts/backfill_lead_classification.py --apply（history 還原，確定性）" if restorable else
                    "互動 session：依 skills/signal-triage 判準產 JSON → python scripts/backfill_lead_classification.py "
                    "--from-json <file> --apply（只補分類、不重判 go／no_go）")
        rows.append({
            "lead_id": lead_id,
            "status": lead.get("status"),
            "source": lead.get("source"),
            "title": title[:200],
            "issue": issue,
            "requeued": requeued,
            "restorable_from_history": restorable,
            "consumer": consumer,
        })
    return sorted(rows, key=lambda row: row["lead_id"])


def _missing_trace_classification(lead: Mapping[str, Any]) -> bool:
    from engine_b import priority

    return (has_trace_receipt(lead) and (lead.get("triage") or {}).get("decision") != "no_go"
            and not priority.classification(lead))


def dormant_classification_gaps(store: dict[str, Any]) -> list[dict[str, Any]]:
    """停放中、叫得回 pq1（`has_trace_receipt`）、卻沒有分類的 lead——排回那一刻就會變成 `classification_gaps`。

    2026-10-23 事發：10-17、10-20、10-22、10-23 的 daily 分類完整性檢查都紅，每次是不同的一則——全是分類欄位
    出現前（2026-07～08）就停放的舊 lead，被共用實體的 watch 叫回後才現形。8-27 的回填只補 active，停放的
    那一池（98＋6 則）每叫醒一則就紅一天；分類只在排回後才補得進去，等於讓 daily 替互動 session 排班。
    no_go 不算（FILTER 不寫 classification）；`applied` 是終局，叫不回來，也不算。
    """

    rows: list[dict[str, Any]] = []
    for lead_id, lead in store["leads"].items():
        if lead.get("status") != "parked" or not _missing_trace_classification(lead):
            continue
        rows.append({
            "lead_id": lead_id,
            "source": lead.get("source"),
            "title": " ".join(str(lead.get("title") or "").split())[:120],
            "issue": "missing_dormant",
        })
    return sorted(rows, key=lambda row: row["lead_id"])

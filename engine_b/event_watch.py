"""Event Watch 模組——系統裡所有「以後要回來看」的等待條件的統一 registry。

設計依 docs/brainstorms/2026-08-31-event-watch-module-requirements.md：
- 三層檢查成本階梯：T0 被動（新 triage PASS lead 具名標的比對，零 token）、
  T1 日期（sync 比對 until，零 token）、T2 主動輪詢（sweep 給出本輪該查的 K 個，
  由 agent 做 WebSearch；K 可調，調 0 即退回純被動且系統照常運作）。
- 喚醒是簿記：把 pq2 項的 waiting_on 翻回「等你決定」並留 woken_by 稽核，
  **不自動 go、不碰四個 authority gate**。
- 封閉字彙 kind（contract，不是 taxonomy）：`date`／`entity_filing_signal`／
  `fact_verification`／`related_entity_signal`。新增 kind＝承認有一類等待無法被表達，
  不是放寬既有 kind。
- 喚醒目標三選一：`wake_pq2`（翻醒待辦）／`hypothesis_ref`（假設對照）／
  `wake_lead`（把追源線索排回 pq1）。

2026-08-31（[321]）：trace 引擎併入本模組。原設計（brainstorm §動工切法 4）把它排在
最後並註明「那端現況健康，搬遷風險最高、收益最低」——**「現況健康」當時沒有被驗證過**。
實測推翻：50 筆非 terminal backlog 有 14 筆已不可能再被喚醒（10 筆標的全被 consumed-marker
消化、4 筆根本沒有具名標的），而 `auto_trigger_reachable` 對這 14 筆全回 true——它只答
「有沒有標的可比對」，不答「這些標的是不是都用完了」（L12 一個表示兩種語意）。

併入的真正收益不是整齊，是**讓 trace 繼承它缺的那道硬邊界：`expires` 必填**。
14 筆的死因是 consumed-marker（2026-08-12 為防止重複喚醒吃光 pq1 slot 而加的補丁）
沒有到期兜底，用完即靜默沉底。有 expires 之後，喚醒幾次都無所謂——等不到就會到期現形，
追源型轉終局 `watch_expired` 並計數（Phase 1 A3）；需要人決定的等待才進 pq2。consumed-marker 保留（它防的浪費是真的），只是不再是
唯一的終止條件。

同時消掉一組重複實作：`entity_filing_signal` 與 trace 的 `primary_source_signal` 判準
完全相同（tier ≤ 1 ＋ entities 交集），連 `PRIMARY_SOURCE_TIER = 1` 都各寫一份。
遷移時 `primary_source_signal` 一律映射到 `entity_filing_signal`（L16：分類要有單一 SSOT）。
"""

from __future__ import annotations

import json
import os
import sys
import re
import tempfile
from datetime import date, datetime, timedelta, timezone, tzinfo
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

WATCHES_PATH = Path("library/leads/event_watches.json")
CONFIG_PATH = Path("config/event_watch.json")

WATCH_KINDS = frozenset({
    "date",
    "entity_filing_signal",
    "fact_verification",
    "related_entity_signal",
    "semantic_condition",
})

#: 語意條件 watch（Phase 1 Step 1.4；G7、C2）：thesis／讀圖寫下的反證或確認條件，**原文逐字**。
#: T0 只做「一手文件、實體有交集、時間在建立之後」的機械比對——醒來＝待檢，**判定在互動 session**
#: （`semantic-queue` → `judge`）；daily 的預篩只標旗、不改狀態。喚醒目標恆為 `disproof_ref`
#: （＝`source_ref`，指回 memo 條目或讀圖）。「一手」與「是誰的文件」讀 lead 的來源宣告
#: （`source_class`／`company_id`／`form_type`，harvest 登記當下寫的），**不看 triage 的 tier 或 go**。
SEMANTIC_KIND = "semantic_condition"
SEMANTIC_MIN_CONDITION_CHARS = 20
#: 語意 watch 的來源（封閉）：thesis memo 條目、讀圖反證、敘事反證（Phase 3 Step 3.4，`brief:<brief_id>#<n>`）、
#: 層說明的主張（2026-10-07 個股頁 plan S4a，`layer_note:<note_id>#<n>`；到期走「重讀」，見 `expiry_class`）。
SEMANTIC_SOURCE_PREFIXES: tuple[str, ...] = ("thesis:", "reading:", "brief:", "layer_note:")
#: `wake_brief` 可以掛的 kind：敘事在等的日子（date）或某家公司的新文件（entity_filing／related_entity）。
WAKE_BRIEF_KINDS = frozenset({"date", "entity_filing_signal", "related_entity_signal"})
#: 語意 watch 的條件角色（Phase 7 Step 7.0d）：沒寫＝反證（既有紀錄一筆都不改）；`confirm`＝敘事的**加碼條件**
#: （「這件事發生＝結構被確認了」，來源鍵 `brief:<id>#c<n>`）。`disproof_ref` 照舊是「指回原文的來源鍵」，喚醒、佇列、
#: liveness 的管線不分角色；**分角色的只有「算不算反證」**——判斷只住 `is_confirm`，反證計數、downside、可開前提、
#: 判定佇列的標籤都問它（L16）。
CONFIRM_ROLE = "confirm"
CONDITION_ROLES: frozenset[str] = frozenset({CONFIRM_ROLE})


def is_confirm(watch: Mapping[str, Any]) -> bool:
    """這筆語意 watch 是加碼條件（不是反證）。唯一判斷——不解析來源鍵的 `#c`（L16）。"""
    return watch.get("condition_role") == CONFIRM_ROLE

#: watch 狀態的封閉字彙（contract；`audit` 的 Lifecycle 據此驗，Phase 1 Step 1.10）。
#: active → fired（被叫醒）→ consumed（處理完）；active → expired（到期，處置記在 `expiry_resolution`）。
WATCH_STATUSES = ("active", "fired", "consumed", "expired")

# 需要 tier-1 一手來源才觸發的 kind：「等某實體的正式文件」不該被任何一則提到該實體的
# 推文觸發。`related_entity_signal` 刻意不在此列——它等的就是「同一標的有任何新動靜」。
PRIMARY_ONLY_KINDS = frozenset({"entity_filing_signal", "fact_verification"})

# 會做具名標的比對的 kind（T0 被動層）。
ENTITY_MATCH_KINDS = frozenset({
    "entity_filing_signal", "fact_verification", "related_entity_signal",
})

#: 叫醒前要先過預篩的等待（failure log #96）：追源線索（`wake_lead`）與讀圖客戶重讀（`wake_reading`）的 entity 型 watch
#: 只比「發文的是不是這家公司」、不看文件寫了什麼——2026-10 五次把 13／1／1／19／25 則停放 lead 叫回 pq1（Sivers 股東會通知、
#: Jabil 10-K…），逐則重查全照原終局；10-27 Marvell 循環信用修約的 8-K 又叫醒三份讀圖的重讀。醒來時 `woken_by.screen` 記
#: `pending`（觸發 lead 抓得到全文）或 `unfetchable`（抓不到就照舊放行，不比修之前差）；`pending` 的要等預篩標旗：
#: 標「可能觸及」「看不出」放行，標「無關」或還沒標的**擋下待確認**（`wake-queue` → `wake-judge`，互動判定）。
#: 只標旗不判定（G7）：擋下≠判定無關——判定在互動，那一刻才回 active；預篩判無關的準確度沒量過（INV-5），不自動放掉。
#: 日期型與假說查核（`fact_verification`）不篩：前者等的是那一天，後者自己就是一筆對照。
SCREENED_WAKE_KINDS = frozenset({"entity_filing_signal", "related_entity_signal"})
#: `wake_screen` 的回傳（封閉）：放行、擋下等預篩、擋下等確認（預篩標無關）。
WAKE_SCREEN_STATES = ("pass", "held_unscreened", "held_unrelated")
WAKE_HELD_STATES = frozenset({"held_unscreened", "held_unrelated"})
#: 叫醒類判定記成看過預篩的原因（`saw_prescreen_why`；2026-12-11 R2 B1）：佇列的母體本身就透露預篩結論。
WAKE_QUEUE_POPULATION = "wake_queue_population"

# tier-1 判斷的 SSOT 在 lead_refs（leads 與 event_watch 共用，放低層才不循環 import）。
from engine_b.lead_refs import PRIMARY_SOURCE_TIER, is_primary_source  # noqa: F401


class EventWatchError(RuntimeError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@lru_cache(maxsize=1)
def _local_timezone() -> tzinfo:
    """排程時區（`config/daily_routine.json` 的 `schedule.timezone`，唯一來源；讀不到就 raise，不退回 UTC）。"""
    from zoneinfo import ZoneInfo

    from engine_b.routine_config import load_schedule

    return ZoneInfo(str(load_schedule()["timezone"]))


def _stamp_day(stamp: Any) -> date | None:
    """一個 UTC ISO 時間戳落在排程時區的哪一天；讀不成時間回 None（不猜）。"""
    try:
        moment = datetime.fromisoformat(str(stamp or ""))
    except ValueError:
        return None
    return _today(moment)


def _today(now: datetime | None = None) -> date:
    """到期判斷的「今天」＝**排程時區**的日期（2026-09-26 Phase 2 Step 2.9c，Phase 1 待決 #16）。

    原本是 UTC 日期：daily 在台北 05:30（UTC 前一天 21:30）跑，於是 daily 裡的到期判斷一律比本地日期晚一天、
    執行紀錄檔名卻用本地日期——同一輪兩個「今天」（L12）。⚠ **這是 contract 變更**：到期判斷比原本早一天生效
    （台北 00:00–08:00 之間尤其明顯）。時間戳（`_now()`、`created_at`、`fired_at`…）仍存 UTC ISO，PIT 不變。
    """
    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(_local_timezone()).date()


#: lead 的 `published_at` 是**發行方日曆**的日期：MOPS 重訊寫台北當天、EDGAR 的 filing date 寫美東當天。
#: 其餘來源沒有宣告日曆，維持 UTC（原行為）。「早於建立日的舊文件不叫醒」那道閘要把 watch 的 `created_at`（UTC）
#: 換算到同一本日曆再比，否則比的是兩本日曆。
PUBLISHED_AT_CALENDARS: dict[str, str] = {"mops": "Asia/Taipei", "edgar": "America/New_York"}


def _published_calendar(lead: Mapping[str, Any]) -> tzinfo:
    """這則 lead 的 `published_at` 寫在哪一本日曆上（來源宣告：`source` 前綴或 sec.gov 網址；認不出就 UTC）。"""
    from urllib.parse import urlsplit
    from zoneinfo import ZoneInfo

    source = str(lead.get("source") or "")
    if source.startswith("mops:"):
        return ZoneInfo(PUBLISHED_AT_CALENDARS["mops"])
    if source.startswith("edgar:") or urlsplit(str(lead.get("url") or "")).netloc == "www.sec.gov":
        return ZoneInfo(PUBLISHED_AT_CALENDARS["edgar"])
    return timezone.utc


def _created_day(created: Any, lead: Mapping[str, Any]) -> date | None:
    """watch 建立時刻落在這則 lead 的 `published_at` 日曆上的哪一天；讀不成時間回 None（不猜）。

    2026-11-01：原本取 `created_at[:10]`＝UTC 日期。停放時建的追源 watch 的 `created_at`＝lead 進 pq1 的時間，而 daily
    在台北 05:15–07:05 分類（UTC 前一天 21:15–23:05）：前一晚的 MOPS 重訊（台北 10-30）對 10-31 05:43 建的 watch 算
    「不早於建立日（UTC 10-30）」，同一場董事會的 sibling 重訊把剛建的追源 watch 全部叫醒（當天 16 次叫醒裡 5 次：
    ew_1919–1924）。反向：台北 08:00–12:00 建的 watch（UTC 當天、美東前一天）會把前一晚美東的 8-K 當回補舊文件靜默擋掉。
    同一本日曆上比，兩邊都消失；`_today()` 在 2026-09-26 為到期判斷修過同一類（L12：同一輪兩個「今天」）。
    """
    try:
        moment = datetime.fromisoformat(str(created or ""))
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(_published_calendar(lead)).date()


# 一個財報週期（90 天）＋緩衝。最常見的等待模式是「下一份季報會不會揭露」；
# 等滿一輪還沒出現就結案——追源型轉終局 `watch_expired` 並由心跳計數（A3，不佔 pq2、也不無聲續等）。
DEFAULT_TRACE_TTL_DAYS = 120


#: 持股申報（Form 3／4／5、144、SC 13D／13G 及其修正）：語意 watch 一律不比對——EDGAR lead 七成以上是它們，
#: 大公司的 watch 會被數十筆 Form 4 淹沒（2026-09-09 NVDA／TSM 同型事故）。config 缺席時用這份。
DEFAULT_OWNERSHIP_FORMS = ("3", "3/A", "4", "4/A", "5", "5/A", "144", "144/A",
                           "SC 13D", "SC 13D/A", "SC 13G", "SC 13G/A")


#: T2 輪詢每條等待每輪最多掛幾則命中（daily ⑩g 由程式截，超過的計數不寫）。
DEFAULT_POLL_HITS_PER_WATCH = 3


#: 預篩全文的分段（Phase 9E Step 9E.4）：超過 `prescreen_segment_chars` 字就切成前後重疊的幾段、各自呼叫，不再截斷。
#: 60000 是 9E.4 之前的截斷上限——那個量一份文件一段、每次呼叫最多 `prescreen_chunk_size` 段，實測放得下（每次 4–182 秒）。
DEFAULT_PRESCREEN_SEGMENT_CHARS = 60000
DEFAULT_PRESCREEN_SEGMENT_OVERLAP_CHARS = 2000
#: ⑩a 抓全文的時限（分鐘）：到了就不再抓新的一份（已存檔的照用），沒抓的配對照數照印、下一輪重排。
DEFAULT_PRESCREEN_FETCH_MINUTES = 6
#: 退役的鍵（Phase 9E Step 9E.4）：設定檔還寫著就報錯指路，不默默忽略——舊鍵留著會讓人以為它還在管事。
RETIRED_CONFIG_KEYS: dict[str, str] = {
    "semantic_screen_daily_limit": "每日份數上限已改成時限：config/daily_routine.json 的 llm.prescreen_total_minutes",
    "prescreen_text_max_chars": "全文不再截斷：超過 prescreen_segment_chars 就分段（重疊 prescreen_segment_overlap_chars）",
}

#: 程式歸位的模式（Phase 9E Step 9E.5；封閉字彙）：`off`＝不記；`shadow`＝預篩標旗時只記「程式會不會歸位」、不改任何狀態；
#: `on`＝真的歸位——**程式路徑要到 9E.10（使用者看過影子量測之後）才寫進來**，之前設定檔寫 `on` 一律拒載（fail closed，INV-5）。
SETTLE_MODES = ("off", "shadow", "on")
#: 「程式會不會歸位」的原因（封閉字彙；L16：有行為後果的字彙必須被強制）。只有 `unrelated` 是「會」。
SETTLE_REASONS: dict[str, str] = {
    "unrelated": "會——預篩結論無關",
    "likely_touches": "不會——預篩說可能觸及",
    "cannot_tell": "不會——預篩看不出",
    "segments_incomplete": "不會——分段沒看完",
    "class_reverted": "不會——這一類在退回清單",
    "class_unknown": "不會——分不出是哪一類公告",
}
#: #209 歷史回補（9E.5 第 5 點）每天最多叫醒幾份文件（0＝不回補）。
DEFAULT_BACKFILL_DOCS_PER_DAY = 40
SETTLE_OFF: dict[str, Any] = {"mode": "off", "shadow_from": None, "shadow_days": None, "sample_rate": 0.0,
                              "reverted_classes": []}


def _settle_config(raw: Any) -> dict[str, Any]:
    """`settle` 段（9E.5）：缺席＝`off`。`shadow` 的起日與天數必填（INV-2：每個等待都有到期）；`on` 在 9E.10 之前拒載。"""
    if raw is None:
        return dict(SETTLE_OFF)
    if not isinstance(raw, Mapping):
        raise EventWatchError("config/event_watch.json 的 settle 必須是 object")
    mode = raw.get("mode", "off")
    if mode not in SETTLE_MODES:
        raise EventWatchError(f"settle.mode 必須是 {SETTLE_MODES} 之一：{mode!r}")
    if mode == "on":
        raise EventWatchError("settle.mode=on 拒載：程式歸位要到 Phase 9E Step 9E.10（使用者看過影子量測、盲抽與退回同一個 change）"
                              "才寫進程式——在那之前只准 off／shadow（INV-5：先量測後放閘）")
    shadow_from, days = raw.get("shadow_from"), raw.get("shadow_days")
    if mode == "shadow":
        try:
            date.fromisoformat(str(shadow_from))
        except ValueError:
            raise EventWatchError(f"settle.shadow_from 必須是 YYYY-MM-DD（影子期的起日必填）：{shadow_from!r}") from None
        if not isinstance(days, int) or isinstance(days, bool) or days < 1:
            raise EventWatchError(f"settle.shadow_days 必須是正整數（影子期的天數必填）：{days!r}")
    rate = float(raw.get("sample_rate", 0.0))
    if not 0.0 <= rate <= 1.0:
        raise EventWatchError(f"settle.sample_rate 必須在 0 到 1 之間：{rate}")
    classes = raw.get("reverted_classes", [])
    if not isinstance(classes, list) or not all(isinstance(c, str) and c.strip() for c in classes):
        raise EventWatchError("settle.reverted_classes 必須是字串清單（類別寫法見 settle_class）")
    return {"mode": mode, "shadow_from": str(shadow_from) if shadow_from else None,
            "shadow_days": days if mode == "shadow" else (days if isinstance(days, int) else None),
            "sample_rate": rate, "reverted_classes": list(classes)}


def load_config() -> dict[str, Any]:
    """T2 力度旋鈕與預篩的分段。檔案缺席時 fail-soft 到保守預設（sweep 停用、歸位 off、不回補）；寫著退役的鍵 raise（指路到新鍵）。"""
    try:
        cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {
            "enabled": False, "sweep_budget_per_run": 0, "min_recheck_days": 3,
            "poll_hits_per_watch": DEFAULT_POLL_HITS_PER_WATCH,
            "trace_ttl_days": DEFAULT_TRACE_TTL_DAYS,
            "prescreen_segment_chars": DEFAULT_PRESCREEN_SEGMENT_CHARS,
            "prescreen_segment_overlap_chars": DEFAULT_PRESCREEN_SEGMENT_OVERLAP_CHARS,
            "prescreen_fetch_minutes": DEFAULT_PRESCREEN_FETCH_MINUTES,
            "ownership_forms_excluded": list(DEFAULT_OWNERSHIP_FORMS),
            "settle": dict(SETTLE_OFF), "backfill_docs_per_day": 0,
        }
    retired = sorted(set(cfg) & set(RETIRED_CONFIG_KEYS))
    if retired:
        raise EventWatchError("config/event_watch.json 還寫著退役的鍵："
                              + "；".join(f"{key}（{RETIRED_CONFIG_KEYS[key]}）" for key in retired))
    segment = int(cfg.get("prescreen_segment_chars", DEFAULT_PRESCREEN_SEGMENT_CHARS))
    overlap = int(cfg.get("prescreen_segment_overlap_chars", DEFAULT_PRESCREEN_SEGMENT_OVERLAP_CHARS))
    if segment < 1000 or not 0 <= overlap < segment // 2:
        raise EventWatchError(f"prescreen_segment_chars 至少 1000、重疊要小於一段的一半：{segment}／{overlap}")
    if not float(cfg.get("prescreen_fetch_minutes", DEFAULT_PRESCREEN_FETCH_MINUTES)) > 0:
        raise EventWatchError("prescreen_fetch_minutes 必須大於 0")
    backfill = cfg.get("backfill_docs_per_day", DEFAULT_BACKFILL_DOCS_PER_DAY)
    if not isinstance(backfill, int) or isinstance(backfill, bool) or backfill < 0:
        raise EventWatchError(f"backfill_docs_per_day 必須是 ≥0 的整數：{backfill!r}")
    return {
        "settle": _settle_config(cfg.get("settle")),
        "backfill_docs_per_day": backfill,
        "enabled": bool(cfg.get("enabled", True)),
        "sweep_budget_per_run": int(cfg.get("sweep_budget_per_run", 2)),
        "min_recheck_days": int(cfg.get("min_recheck_days", 3)),
        "poll_hits_per_watch": int(cfg.get("poll_hits_per_watch", DEFAULT_POLL_HITS_PER_WATCH)),
        "trace_ttl_days": int(cfg.get("trace_ttl_days", DEFAULT_TRACE_TTL_DAYS)),
        "prescreen_segment_chars": segment,
        "prescreen_segment_overlap_chars": overlap,
        "prescreen_fetch_minutes": float(cfg.get("prescreen_fetch_minutes", DEFAULT_PRESCREEN_FETCH_MINUTES)),
        "ownership_forms_excluded": [str(f) for f in cfg.get("ownership_forms_excluded",
                                                             DEFAULT_OWNERSHIP_FORMS)],
    }


def parse_published(raw: Any) -> date | None:
    """lead 的 `published_at` → 日期。**兩種格式**（第 2 輪 N-c）：RSS feed 是 RFC 822
    （`Tue, 30 Jun 2026 23:15:00 +0000`），EDGAR／MOPS 是 ISO 日期。**不得用字串比較**——
    `"Tue, …" > "2026-…"` 恆真，那道檢查會靜默失效。解析不到回 None（呼叫端計數，不猜）。"""
    text = str(raw or "").strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        pass
    try:
        from email.utils import parsedate_to_datetime

        stamp = parsedate_to_datetime(text)
    except (TypeError, ValueError, IndexError):
        return None
    if stamp is None:
        return None
    if stamp.tzinfo is not None:
        stamp = stamp.astimezone(timezone.utc)
    return stamp.date()


_CONDITION_DATE = re.compile(
    r"(?P<y>20\d{2})\s*[-/年]\s*(?P<m>\d{1,2})\s*[-/月]\s*(?P<d>\d{1,2})")


def condition_dates(text: str) -> list[date]:
    """條件原文裡寫出的完整日期（`2027-06-30`、`2027/6/30`、`2027 年 6 月 30 日`）——到期不得早於它們。"""
    out: list[date] = []
    for match in _CONDITION_DATE.finditer(str(text or "")):
        try:
            out.append(date(int(match["y"]), int(match["m"]), int(match["d"])))
        except ValueError:
            continue
    return out


#: 追源等待可以掛的 kind：等具名公司的文件（一手或任何提及），或——觸發條件沒有具名到任何已登記公司時——等一個日子。
TRACE_WATCH_KINDS = frozenset({"entity_filing_signal", "related_entity_signal", "date"})
#: 日期型追源等待：`until` 之後還有多久才算到期（T1 每天跑；這段只防「那幾天 daily 沒跑」）。
TRACE_DATE_GRACE_DAYS = 30


def recheck_date(text: str) -> date | None:
    """追源的回查日是題首獨立的 ISO 日期。相容舊題末尾明訂的兜底，正文日期不算約定。"""
    query = str(text or "").strip()
    field = query.split(maxsplit=1)[0] if query else ""
    if not re.fullmatch(r"20\d\d-\d\d-\d\d", field):
        tail = re.search(r"；(?:到 )?(20\d\d-\d\d-\d\d) (?:未出現就重問|重查|重問)$", query)
        if not tail:
            return None
        field = tail[1]
    try:
        return date.fromisoformat(field)
    except ValueError:
        return None


def next_declared_date(text: str, *, today: date) -> date | None:
    """登記、再停放和交接，都以這次設定條件時的下一個明示日期為準。"""
    promised = recheck_date(text)
    if promised and promised > today:
        return promised
    return min((d for d in condition_dates(text) if d > today), default=None)


def _trace_due(kind: str, text: str, today: date) -> date | None:
    if kind == "date":
        return next_declared_date(text, today=today)
    day = recheck_date(text)
    return day if kind in SCREENED_WAKE_KINDS and day and day > today else None


def trace_date_until(query_hint: str, *, today: date, ttl: int) -> date:
    """日期型追源等待哪天叫醒：觸發條件寫出的最早一個**未來**日期；沒寫就是等滿一輪（TTL）。"""
    return next_declared_date(query_hint, today=today) or today + timedelta(days=ttl)


def revise_trace_query(watch: dict[str, Any], query: str, *, today: date, update_hint: bool = True,
                       public_query: bool = False) -> bool:
    """同對象重停時只移動明示的新日期，保留舊收據。改文字不自動續期。"""
    kind = watch["kind"]
    from .early_research import public_text
    poll = watch.get("poll") or {}
    hint = poll.get("query_hint")
    update_hint = update_hint and public_text(query, for_search=bool(poll.get("eligible"))) and (
        not poll.get("eligible") or public_query)
    new_hint = query[:200] if update_hint else hint
    future = _trace_due(kind, query, today)
    until = future.isoformat() if future else (watch.get("until") if kind == "date" else None)
    if until == watch.get("until") and new_hint == hint:
        return False
    entities = sorted(watch.get("entities") or [])
    watch.setdefault("retargets", []).append({
        "at": _now(), "from_kind": kind, "to_kind": kind,
        "from_entities": entities, "to_entities": entities,
        "from_until": watch.get("until"), "to_until": until, "from_expires": watch.get("expires"),
        "from_query_hint": hint, "from_created_at": watch.get("created_at")})
    if until != watch.get("until"):
        watch["until"] = until
        if future:
            watch["expires"] = (future + timedelta(days=TRACE_DATE_GRACE_DAYS)).isoformat()
    if update_hint:
        watch.setdefault("poll", {})["query_hint"] = new_hint
    return True


def ensure_trace_watch(
    lead_id: str,
    *,
    kind: str,
    entities: Iterable[str],
    query_hint: str = "",
    previous_query_hint: str | None = None,
    public_query: bool = False,
    note: str = "",
    consumed_entities: Iterable[str] = (),
    created_at: str | None = None,
    today: date | None = None,
    retarget: bool = False,
    data: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """替一筆剛 park 的追源線索建立等待條件（沒有就建，有就沿用）。

    這是 [321] 的**入口端**：遷移只處理了既有 backlog，新 park 的若不建 watch，
    就會立刻變回沒有到期日、沒人管的等待——L13「管子只接了一頭」。

    `retarget`＝沿用的 watch 跟著新的觸發條件改，舊值留在 `retargets`（相同就不動）。
    沒有這步，沿用會把上一輪的寬條件帶下去——2026-10-07 AAOI 那條研究完改成只等 AAOI 自己的申報，
    沿用的 watch 仍是「AAOI／LITE 有任何新動靜」，下一則提到 LITE 的 CPO 新聞又會把它叫醒（L17 對稱面）。

    `kind="date"`（2026-10-08，failure log #15 ④）：觸發條件沒有具名到任何已登記公司時，等觸發條件寫的日子
    （沒寫就是 TTL）——叫醒＝重跑一次路線。之前這種停放回 None（`wake_state=unwatched`），套管那則要人手補日期 watch。
    `data`：呼叫端已載入的 registry（批次重算用，由呼叫端存檔）；沒給就自己讀寫。
    """
    kind = "entity_filing_signal" if kind == "primary_source_signal" else kind
    entities = [] if kind == "date" else sorted({str(e).strip() for e in entities if str(e).strip()})
    if kind != "date" and not entities:
        return None  # 實體型等待沒有具名標的就沒有觸發條件，不假裝在等（由 wake_state=unwatched 現形）
    own = data is None
    data = load_watches() if own else data
    today = today or _today()
    ttl = load_config()["trace_ttl_days"]
    until = (trace_date_until(query_hint, today=today, ttl=ttl) if kind == "date"
             else _trace_due(kind, query_hint, today))
    for watch in data.get("watches", []):
        # 只沿用還在等的（active／fired）。到期的那一筆代表**上一輪**等待——lead 研究完再 park 是新的一輪，
        # 沿用它會變成沒有到期的等待且不被任何計數器數到（R2-b NB-1）。
        if watch.get("wake_lead") == lead_id and watch.get("status") in ("active", "fired"):
            # 只改追源型：假說查核（fact_verification）掛在 lead 上的那兩條（ew_0068、ew_0069）等的是一個具體事實，
            # 不是觸發條件——停放重算不得把它改成等申報（R1，2026-10-08）
            if watch["status"] == "fired":
                return watch  # 已喚醒的收據要先消化，換主體也不能覆寫。
            if retarget and watch.get("kind") in TRACE_WATCH_KINDS and (
                    watch.get("kind"), sorted(watch.get("entities") or ())) != (kind, entities):
                if kind not in TRACE_WATCH_KINDS:
                    raise EventWatchError(f"追源 watch 只能改成 {sorted(TRACE_WATCH_KINDS)}，不能改成 {kind}")
                watch.setdefault("retargets", []).append({
                    "at": _now(), "from_kind": watch.get("kind"), "from_entities": list(watch.get("entities") or ()),
                    "from_until": watch.get("until"), "from_created_at": watch.get("created_at"),
                    "from_query_hint": (watch.get("poll") or {}).get("query_hint"),
                    "to_kind": kind, "to_entities": entities})
                watch["kind"], watch["entities"] = kind, entities
                watch["until"] = until.isoformat() if until else None
                if until and str(watch.get("expires") or "") < (until + timedelta(days=TRACE_DATE_GRACE_DAYS)).isoformat():
                    watch["expires"] = (until + timedelta(days=TRACE_DATE_GRACE_DAYS)).isoformat()
                # 新條件從這條線索最後一次進 pq1 起算：那之前的事研究時已經看過，不該立刻再叫醒它。
                watch["created_at"] = created_at or watch.get("created_at")
                from .early_research import public_text
                active_poll = bool((watch.get("poll") or {}).get("eligible"))
                if public_text(query_hint, for_search=active_poll) and (not active_poll or public_query):
                    watch.setdefault("poll", {})["query_hint"] = query_hint[:200]
                if own:
                    save_watches(data)
            elif retarget and previous_query_hint is not None and watch["kind"] in TRACE_WATCH_KINDS:
                # 只同步題文產生的提示。日期以實際等待核對，不能假定解除停放時未改題。
                poll = watch.get("poll") or {}
                automatic = (poll.get("query_hint") or "") == previous_query_hint[:200]
                if revise_trace_query(watch, query_hint, today=today, update_hint=automatic,
                                      public_query=public_query) and own:
                    save_watches(data)
            return watch
    expires = until + timedelta(days=TRACE_DATE_GRACE_DAYS) if until else today + timedelta(days=ttl)
    from .early_research import public_text
    watch = add_watch(
        data,
        kind=kind,
        wake_lead=lead_id,
        expires=expires.isoformat(),
        until=until.isoformat() if until else None,
        entities=entities,
        consumed_entities=consumed_entities,
        poll_query_hint=query_hint[:200] if public_text(query_hint) else "",
        note=note,
        # 等待從「這條線索被 park」那一刻起算，不是從 registry 寫入那一刻。
        # T0 比對用 `created_at` 判斷「這則 lead 是不是等待開始後才出現的」，
        # 用寫入時間會讓 park 當下已在佇列中的新 lead 被誤判成舊事件。
        created_at=created_at,
    )
    if own:
        save_watches(data)
    return watch


def load_watches(path: Path | None = None, *, require_existing: bool = False) -> dict[str, Any]:
    # 路徑在呼叫時解析而非用預設參數綁定——預設參數在 import 時就固定了，
    # 測試無法用 monkeypatch 導向暫存檔（見 tests/conftest.py 的自動隔離）。
    path = Path(path) if path else WATCHES_PATH
    from engine_b.registry_io import load as load_snapshot
    # 登記第一條等待允許空白起步。分配剩餘名額與逐題交接只能使用確實讀到的名冊。
    data = load_snapshot(path, {} if require_existing else {"schema_version": 1, "watches": []})
    if require_existing:
        if not isinstance(data, dict) or not isinstance(data.get("watches"), list):
            raise ValueError("等待名冊缺失或格式錯誤")
        ids = [w.get("watch_id") for w in data["watches"] if isinstance(w, dict)]
        if (len(ids) != len(data["watches"]) or any(not isinstance(i, str) or not i.strip() for i in ids)
                or len(set(ids)) != len(ids)):
            raise ValueError("等待識別缺失或重複")
        return data
    data.setdefault("watches", [])
    return data


def save_watches(data: Mapping[str, Any], path: Path | None = None) -> None:
    path = Path(path) if path else WATCHES_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, ensure_ascii=False, indent=2)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.stage-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload + "\n")
        from engine_b.registry_io import replace
        replace(tmp, path, data)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def add_watch(
    data: dict[str, Any],
    *,
    kind: str,
    wake_pq2: int | None = None,
    expires: str,
    until: str | None = None,
    entities: Iterable[str] = (),
    fact: str = "",
    fact_check_ref: str = "",
    poll_eligible: bool = False,
    poll_query_hint: str = "",
    hypothesis_ref: str = "",
    wake_lead: str = "",
    consumed_entities: Iterable[str] = (),
    note: str = "",
    created_at: str | None = None,
    disproof_ref: str = "",
    wake_reading: str = "",
    condition: str = "",
    source_ref: str = "",
    quote_locator: str = "",
    check_frequency: str = "",
    action_48h: str = "",
    node: str = "",
    today: date | None = None,
    wake_brief: str = "",
    condition_role: str = "",
) -> dict[str, Any]:
    if kind not in WATCH_KINDS:
        raise EventWatchError(f"未知 watch kind：{kind}（封閉字彙 {sorted(WATCH_KINDS)}）")
    if kind == "date" and not until:
        raise EventWatchError("kind=date 必須帶 until")
    # 呼叫端可以傳一次性的迭代器。先整理一次，驗證、寫帳與日後比對才會看到同一批主體。
    if not isinstance(entities, Iterable) or isinstance(entities, (str, bytes, Mapping)):
        raise EventWatchError("entities 必須是一組字串")
    entity_set = set()
    for value in entities:
        if not isinstance(value, str):
            raise EventWatchError("entities 每項必須是字串")
        if value.strip():
            entity_set.add(value.strip())
    subjects = sorted(entity_set)
    if kind in ENTITY_MATCH_KINDS and not subjects:
        raise EventWatchError(f"kind={kind} 必須帶 entities")
    if kind == "fact_verification" and not fact:
        raise EventWatchError("kind=fact_verification 必須帶 fact")
    if not expires:
        raise EventWatchError("expires 必填——無限期等待會腐爛成事實（brainstorm 硬邊界）")
    try:
        expiry = date.fromisoformat(expires)
        due = date.fromisoformat(until) if until else None
    except (TypeError, ValueError) as exc:
        raise EventWatchError("等待的到期日與喚醒日必須是有效日期") from exc
    if expiry.isoformat() != expires or (due and (due.isoformat() != until or due > expiry)):
        raise EventWatchError("日期請寫 YYYY-MM-DD，喚醒日不可晚於到期日")
    # 喚醒目標恰好擇一（[321] 由二選一擴充；Phase 1 Step 1.4 加 disproof_ref）：pq2 編號（翻醒 waiting 項）、
    # 假設 id（fact-check 到點）、lead id（追源線索排回 pq1）、或反證來源（語意條件，指回 memo／讀圖）。
    # Phase 1 Step 1.5 再加 wake_reading（讀圖節點：需求側客戶出了新一手文件 → 該節點列進 needs_reread）。
    # Phase 3 Step 3.4 再加 wake_brief（公司 co:*）：敘事宣告「缺 X」時在等的那件事（11-03 前「已定價等回落」的舊紀錄
    # 也帶著它，照舊等到期）——醒來或到期都進佇列段 `narrative_rewrite`（該重寫敘事），不鑄 pq2、不進假設對照。
    targets = [bool(wake_pq2), bool(hypothesis_ref), bool(wake_lead), bool(disproof_ref), bool(wake_reading),
               bool(wake_brief)]
    if sum(targets) != 1:
        raise EventWatchError(
            "wake_pq2／hypothesis_ref／wake_lead／disproof_ref／wake_reading／wake_brief 必須恰好擇一")
    if wake_brief:
        if kind not in WAKE_BRIEF_KINDS:
            raise EventWatchError(f"wake_brief 只用在 {sorted(WAKE_BRIEF_KINDS)}（敘事在等的日子或某家公司的新文件）")
        if not str(wake_brief).startswith("co:"):
            raise EventWatchError("wake_brief 必須是 co:*（敘事屬於哪一家公司；INV-1）")
        from identity.registry import get_registry

        if not get_registry().has_company(str(wake_brief)):
            raise EventWatchError(f"wake_brief {wake_brief} 不在 registry（INV-1，不猜）")
    if wake_reading and kind != "entity_filing_signal":
        raise EventWatchError("wake_reading 只用在 entity_filing_signal（等需求側客戶的一手文件）")
    if (kind == SEMANTIC_KIND) != bool(disproof_ref):
        raise EventWatchError("semantic_condition 的喚醒目標必須是 disproof_ref，其他 kind 不得用它")
    if condition_role:
        # 加碼條件只來自敘事（Phase 7 Step 7.0d）：thesis／讀圖寫的條件一律是反證
        if condition_role not in CONDITION_ROLES:
            raise EventWatchError(f"condition_role 未登記：{condition_role!r}（封閉字彙 {sorted(CONDITION_ROLES)}）")
        if kind != SEMANTIC_KIND or not str(source_ref).startswith("brief:"):
            raise EventWatchError("condition_role 只用在敘事來源（brief:…）的 semantic_condition")
    if kind == SEMANTIC_KIND:
        _validate_semantic(condition=condition, entities=subjects, source_ref=source_ref,
                           disproof_ref=disproof_ref, check_frequency=check_frequency,
                           action_48h=action_48h, expires=expires, today=today or _today())
        if str(source_ref).startswith(("reading:", "layer_note:")) and not str(node or "").strip():
            # 讀圖與層說明來源必帶節點（R2-b 第三輪 NB3-4）：重讀理由（reread_reasons）以節點認，沒有 node 只剩計數
            raise EventWatchError("讀圖或層說明來源的語意 watch 必須帶 node（--node <節點>）")
    watch = {
        "watch_id": f"ew_{len(data['watches']) + 1:04d}_{_today().isoformat()}",
        "created_at": created_at or _now(),
        "expires": expires,
        "kind": kind,
        "until": until,
        "entities": subjects,
        "fact": fact,
        "fact_check_ref": fact_check_ref,
        "wake_pq2": int(wake_pq2) if wake_pq2 else None,
        "hypothesis_ref": hypothesis_ref,
        "wake_lead": wake_lead,
        # 同一標的觸發過就不再重複（防 2026-08-12 的「5 個 pq1 slot 被同批重排吃光」）。
        # 它不再是終止條件——expires 才是；標的用完只代表暫時停滯，到期仍會現形。
        "consumed_entities": sorted(
            {str(e).strip().upper() for e in consumed_entities if str(e).strip()}
        ),
        "poll": {
            "eligible": bool(poll_eligible),
            "last_checked": None,
            "query_hint": poll_query_hint,
        },
        "note": note,
        "status": "active",
        "woken_by": None,
    }
    if wake_reading:
        watch["wake_reading"] = wake_reading
    if wake_brief:
        watch["wake_brief"] = str(wake_brief)
    if kind == SEMANTIC_KIND:
        watch.update({
            "disproof_ref": disproof_ref,
            "condition": condition,
            "source_ref": source_ref,
            "quote_locator": quote_locator,
            "check_frequency": check_frequency,
            "action_48h": action_48h,
            "node": node or None,
        })
        if condition_role:
            watch["condition_role"] = condition_role
    data["watches"].append(watch)
    return watch


def _validate_semantic(*, condition: str, entities: list[str], source_ref: str, disproof_ref: str,
                       check_frequency: str, action_48h: str, expires: str, today: date) -> None:
    """L7 三件套、實體（INV-1）、到期不早於條件自己寫的日期——缺一拒收。"""
    if len(str(condition or "").strip()) < SEMANTIC_MIN_CONDITION_CHARS:
        raise EventWatchError(f"condition 必須是原文逐字、至少 {SEMANTIC_MIN_CONDITION_CHARS} 字")
    if not str(check_frequency or "").strip() or not str(action_48h or "").strip():
        raise EventWatchError("L7 三件套缺件：check_frequency 與 action_48h 都必填")
    if not source_ref.startswith(SEMANTIC_SOURCE_PREFIXES) or "#" not in source_ref:
        raise EventWatchError(
            "source_ref 必須是 thesis:<memo 路徑>#<n>、reading:<reading_id>#<n>、brief:<brief_id>#<n> 或 layer_note:<note_id>#<n>")
    if disproof_ref != source_ref:
        raise EventWatchError("disproof_ref 必須等於 source_ref（喚醒時指回原文）")
    companies = [e for e in entities if str(e).startswith("co:")]
    if not companies:
        raise EventWatchError("entities 至少要有一個 co:*——feed 的 lead 只帶 co:*，只寫 ticker 永遠叫不醒（第 2 輪 N-b）")
    from identity.registry import get_registry

    registry = get_registry()
    unknown = [c for c in companies if not registry.has_company(c)]
    if unknown:
        raise EventWatchError(f"entities 有 registry 解析不到的 co:*（INV-1，不憑名字猜）：{unknown}")
    try:
        until = date.fromisoformat(str(expires))
    except ValueError as exc:
        raise EventWatchError(f"expires 不是 ISO 日期：{expires}") from exc
    if until <= today:
        raise EventWatchError("expires 必須晚於建立日")
    written = condition_dates(condition)
    if written and until < max(written):
        raise EventWatchError(f"expires {until} 早於條件自己寫的日期 {max(written)}——不得早於核查點或催化劑")


def _lead_stamp(lead: Mapping[str, Any]) -> str:
    triage = lead.get("triage") or {}
    return str(triage.get("decided_at") or lead.get("first_seen") or "")


def _is_primary(lead: Mapping[str, Any]) -> bool:
    try:
        return int((lead.get("triage") or {}).get("tier")) <= PRIMARY_SOURCE_TIER
    except (TypeError, ValueError):
        return False


def due_with_event(watch, today):
    if (watch.get("kind") not in SCREENED_WAKE_KINDS or not watch.get("wake_lead")
            or not watch.get("until") or not today):
        return False
    try:
        day = date.fromisoformat(watch["until"])
        return str(day) == watch["until"] and day <= today <= date.fromisoformat(watch["expires"])
    except (KeyError, TypeError, ValueError):
        return False


def align_trace_dates(data, leads, today):
    """舊版漏記的約定只從同題、同主體、仍在等的原件補入。不按歷史正文猜日期。"""
    from .leads import trace_wait_plan

    changed = []
    for w in data["watches"]:
        if (w.get("status") != "active" or w.get("kind") not in TRACE_WATCH_KINDS
                or not w.get("wake_lead") or w.get("date_alignment") or not w.get("expires")
                or w["wake_lead"] not in leads or past_expiry(w, today=today)):
            continue
        lead = leads.get(w["wake_lead"]) or {}
        q = str((lead.get("refs") or {}).get("trace_next_trigger") or "").strip()
        if (lead.get("status") != "parked" or lead.get("lead_id") != w["wake_lead"]
                or not q or (w.get("poll") or {}).get("query_hint") != q[:200]):
            continue
        day = recheck_date(q)
        if (not day or day < today or str(day) == w.get("until")
                or (w["kind"] != "date" and w.get("until"))
                or trace_wait_plan(lead) != (w["kind"], sorted(w.get("entities") or []))):
            continue
        if w["kind"] == "date" and w.get("until") not in {str(d) for d in condition_dates(q)}:
            continue
        w["date_alignment"] = {"at": _now(), "from_until": w.get("until"), "to_until": str(day),
                               "from_expires": w["expires"]}
        w["until"] = str(day)
        w["expires"] = max(w["expires"], str(day + timedelta(days=TRACE_DATE_GRACE_DAYS)))
        changed.append(w["watch_id"])
    return changed


def check_watches(
    data: dict[str, Any],
    *,
    leads: Mapping[str, Any] | None = None,
    today: date | None = None,
    stats: dict[str, int] | None = None,
) -> list[dict[str, Any]]:
    """跑 T0＋T1 檢查，回傳觸發清單（呼叫端負責喚醒 pq2 與存檔）。

    T1：until <= 今天 → 觸發（kind=date）。
    T0：kind=entity_filing_signal／fact_verification 的 watch，若有 watch 建立後
        新 triage PASS 且 tier-1 的 lead 與 entities 有交集 → 觸發。
    到期（expires < 今天）的 watch 標 `expired`，不觸發——過期歸檔留稽核。
    """

    today = today or _today()
    fired: list[dict[str, Any]] = []
    if leads:
        align_trace_dates(data, leads, today)
    mark_expired(data, today=today)
    ownership_excluded = {str(f).strip().upper() for f in load_config()["ownership_forms_excluded"]}
    for watch in data["watches"]:
        if watch.get("status") != "active":
            continue
        kind = watch["kind"]
        if kind == "date":
            try:
                due = date.fromisoformat(str(watch.get("until")))
            except (TypeError, ValueError):
                continue
            if due <= today:
                watch["status"] = "fired"
                watch["woken_by"] = {"kind": "date", "at": _now()}
                fired.append(dict(watch))
        elif kind == SEMANTIC_KIND and leads:
            hit = _semantic_matches(watch, leads, stats=stats)
            if not hit:
                continue
            lead_id, shared = hit[0]
            watch["status"] = "fired"
            # `matched`（9E.4）：這一刻比中的每一份（叫醒它的在前）——叫醒只用第一則，但每一份都是待判的配對
            watch["woken_by"] = {"kind": kind, "lead_id": lead_id, "shared_entities": shared,
                                 "at": _now(), "disproof_ref": watch.get("disproof_ref"),
                                 "matched": [lid for lid, _ in hit]}
            # 批次二 E2（#63）：重訊叫醒的附上主旨類別（從重訊自己的主旨機械判；佇列照（公司、類別）分組、一組判一次）
            from engine_b.announcement_category import lead_category

            announcement = lead_category(leads.get(lead_id) or {}) if isinstance(leads, Mapping) else None
            if announcement:
                watch["woken_by"]["announcement"] = announcement
            _absorb(watch, hit)
            fired.append(dict(watch))
        elif kind in ENTITY_MATCH_KINDS:
            matches = _entity_matches(watch, leads, ownership_excluded=ownership_excluded, stats=stats) if leads else []
            if not matches:
                # 單份初篩看不到其他文件，留給整批核對，以免搶先收掉同日的事件。
                if due_with_event(watch, today) and (not leads or watch["wake_lead"] in leads):
                    watch["status"] = "fired"
                    watch["woken_by"] = {"kind": "date", "at": _now(), "wake_lead": watch["wake_lead"]}
                    fired.append(dict(watch))
                continue
            lead_id, shared = matches[0]
            watch["status"] = "fired"
            woken: dict[str, Any] = {
                "kind": kind,
                "lead_id": lead_id,
                "shared_entities": shared,
                "at": _now(),
                "matched": [lid for lid, _sh in matches],      # 9E.4：這一刻比中的每一份都是待判的配對
            }
            # fact_verification 喚醒必帶對照欄位——醒來的人（agent）要直接
            # 拿 fact 去對觸發 lead 的一手數字，不必回頭翻 watch（L16：
            # 分類跟著資料走到消費端）。
            if kind == "fact_verification":
                woken["fact"] = watch.get("fact")
                woken["fact_check_ref"] = watch.get("fact_check_ref")
            if watch.get("hypothesis_ref"):
                woken["hypothesis_ref"] = watch["hypothesis_ref"]
            if watch.get("wake_lead"):
                woken["wake_lead"] = watch["wake_lead"]
            if is_screened_wake(watch):
                woken["screen"] = "pending" if _fetchable(leads.get(lead_id)) else "unfetchable"
                # 9E.4：同一刻比中、抓不到全文的另外幾份（輪到它們時照舊放行，不擋）
                others = [lid for lid, _sh in matches[1:] if not _fetchable(leads.get(lid))]
                if others:
                    woken["unfetchable"] = others
            _absorb(watch, matches)
            watch["woken_by"] = woken
            fired.append(dict(watch))
    return fired


def _absorb(watch: dict[str, Any], matches: Iterable[tuple[str, list[str]]]) -> None:
    """這幾份文件記成「叫醒過」：進 `consumed_leads`（同一份不再叫醒它）；追源型另記消化過的標的（`consumed_entities`）。
    `check_watches` 醒來時與 ⑩c 把醒著之後才到的文件併進這一次醒來（`flag(..., attach=True)`）走同一支（L16）。

    ⚠ **叫醒過不等於對過條件**（Phase 9E Step 9E.4；failure log #209）：對過條件的只有標旗（`semantic_flags`）與判定紀錄；
    同一刻比中、兩者都沒有的仍是待判的配對（`pending_leads`），不因為進了 `consumed_leads` 就算看過。"""
    matches = list(matches)
    watch["consumed_leads"] = sorted(set(watch.get("consumed_leads") or ()) | {lid for lid, _sh in matches})
    if watch.get("wake_lead") and watch.get("kind") in ENTITY_MATCH_KINDS:
        consumed = set(watch.get("consumed_entities") or ())
        watch["consumed_entities"] = sorted(consumed | {s.strip().upper() for _lid, sh in matches for s in sh})


def _entity_matches(watch: Mapping[str, Any], leads: Mapping[str, Any], *, ownership_excluded: set[str],
                    stats: dict[str, int] | None = None) -> list[tuple[str, list[str]]]:
    """entity 型 watch 的 T0：此刻每一則會命中的 lead（`check_watches` 與 `fresh_matches` 同一支；9E.4 從前者抽出、判準不變）。"""
    from engine_b.entities import lead_entities

    kind = watch["kind"]
    targets = set(watch.get("entities") or ())
    created = str(watch.get("created_at") or "")
    consumed = set(watch.get("consumed_entities") or ())
    consumed_leads = set(watch.get("consumed_leads") or ())
    # 先把**這一刻**所有會命中的 lead 收齊，再決定叫醒一次。
    # 叫醒只用第一則（woken_by），但全部命中的 lead 都進 consumed_leads：
    # 它們對這個 watch 而言都是「已經發生」的事件，被 consumer 回 active 之後
    # 不該再被其中任何一則逐輪叫醒。2026-09-09 實測：NVDA／TSM 的 entity_filing
    # watch 各有數十則歷史 Form 4 命中，逐則消化要跑數十輪 sync 才會收斂。
    matches: list[tuple[str, list[str]]] = []
    for lead_id, lead in leads.items():
        if (lead.get("triage") or {}).get("decision") != "go":
            continue
        # 同一則 lead 只能把同一個 watch 叫醒一次。fired watch 被 consumer 回 active
        # 之後（2026-09-09 起 lead 型會這樣做），沒有這條它會被同一則 lead 每輪再叫醒
        # 一次——對 PRIMARY_ONLY kind 尤其如此，因為那類刻意不用 entity 消化標記
        # （下一季的 10-Q 是新事件，但**同一份** 10-Q 不是）。
        if lead_id in consumed_leads:
            continue
        # 追源重排不是事件：requeue_trace 會把 triage receipt 整包重寫成今天，
        # 於是這則舊 lead 看起來像剛 PASS 的新 lead。2026-09-09 實測：35 筆重排後
        # 下一次 sync 又叫醒 21 個 watch，其中 7 個的觸發者就是重排回來的同一批。
        if _is_trace_requeue(lead):
            continue
        # `related_entity_signal` 等的是「同一標的有任何新動靜」，不限一手；
        # 其餘 kind 等的是正式文件，不該被任何一則提及觸發。
        # 2026-10-21：triage 的 tier 是 LLM 的判斷——一則引用 10-K 數字的 X 推文（lead_100060ce）被判 tier 1，就叫醒了
        # 「等需求側客戶的一手文件」的兩份讀圖；歷來 329 次喚醒或消化裡 63 次是 secondary（全是 X 帳號）。登記時宣告的
        # source_class 是二手就不算一手（與語意 watch 同一條判準；L16、L17 當下修）。
        if kind in PRIMARY_ONLY_KINDS and (str(lead.get("source_class") or "") == "secondary"
                                           or not is_primary_source(lead)):
            continue
        # 持股申報（Form 4 等）不是「某實體的正式文件」在等的那種文件：EDGAR 一手 lead 六成是它（2026-10-08 實測
        # 255 則裡 159 則），大公司的等待會被它一直叫醒——語意 watch 早就排除（2026-09-09），這裡補上對稱面（failure log #1）。
        if kind in PRIMARY_ONLY_KINDS and str(lead.get("form_type") or "").strip().upper() in ownership_excluded:
            continue
        if _lead_stamp(lead) <= created:
            continue
        # 回補的舊文件不是新事件：EDGAR lookback 與新 feed 首跑會把舊文件以今天的 first_seen 登記
        # （同語意 watch 的 ④；failure log #1）。published_at 讀不懂就只看 first_seen，並計數。
        # 建立日換算到 published_at 那本日曆（`_created_day`；2026-11-01 同日同源重訊叫醒剛建的追源 watch）。
        raw_published = lead.get("published_at")
        published = parse_published(raw_published)
        if raw_published and published is None and stats is not None:
            stats["published_at_unparsed"] = stats.get("published_at_unparsed", 0) + 1
        created_day = _created_day(created, lead)
        if published is not None and created_day is not None and published < created_day:
            continue
        shared = sorted(targets & lead_entities(lead))
        if not shared:
            continue
        # consumed-marker 只套用在 related_entity_signal：同一檔的第二則轉述
        # 不會帶來新事證。一手來源相反——下一季的 10-Q 本身就是新事件，
        # 故不以標的消化（沿用 leads._requeue_related_trace_backlog 的原判準）。
        if kind == "related_entity_signal":
            novel = [s for s in shared if s.strip().upper() not in consumed]
            if not novel:
                continue
            shared = novel
        matches.append((lead_id, shared))
    return matches


def fresh_matches(watch: Mapping[str, Any], leads: Mapping[str, Any]) -> list[tuple[str, list[str]]]:
    """此刻比得到、還不在 `consumed_leads` 的文件——`check_watches` 同一套判準（`_semantic_matches`／`_entity_matches`；L16）。
    醒著的等待 `check_watches` 不看，⑩a 與判定佇列用它看「醒著之後才到、還沒輪到的」（Phase 9E Step 9E.4）。"""
    if watch.get("kind") == SEMANTIC_KIND:
        return _semantic_matches(watch, leads)
    if watch.get("kind") in ENTITY_MATCH_KINDS:
        excluded = {str(f).strip().upper() for f in load_config()["ownership_forms_excluded"]}
        return _entity_matches(watch, leads, ownership_excluded=excluded)
    return []


#: 到期處置的封閉字彙（R2-b NB-6；L16：字彙有行為後果就必須被強制）——每一筆 expired 都落在其中一格。
#: 續等不在這裡：續等讓 watch 回 active、處置清空，歷史在 `renewals`。
EXPIRY_RESOLUTION_KINDS: dict[str, str] = {
    "requeued_to_pq2": "pq2 型：指向的未結案編號翻回球在你",
    "pq2_item_gone": "pq2 型：指向的編號已結案，無事可做",
    "trace_closed": "追源型：lead 轉終局 watch_expired",
    "lead_already_terminal": "追源型：lead 的 trace_status 早已是終局，不覆寫",
    "lead_in_flight": "追源型：lead 已在路上（之後再 park 會建新的等待）",
    "lead_closed": "追源型：lead 已 applied／no-go",
    "lead_missing": "追源型：lead 不存在",
    "superseded_by_newer_watch": "追源型：同一 lead 已有較新的等待",
    "reading_expiry": "讀圖型：由讀圖自己的到期重問",
    "source_superseded": "語意型：來源 memo／讀圖已不是現行",
    "narrative_rewritten": "敘事型（`rewrite`）：重寫敘事時在 `acknowledged_touched` 逐條處置（Phase 3 Step 3.4）",
    "dropped": "使用者 drop（watch_decision）",
    "touched": "使用者 go：研究結論＝條件已被觸及（watch_decision）",
}


def mark_expired(data: dict[str, Any], *, today: date | None = None, only: str | None = None) -> list[str]:
    """`expires < 今天` 的 active watch → `expired`，記 `expired_at`（Phase 1 Step 1.7）。回傳這一次轉到期的 id。

    到期不是丟（INV-2），處置依 `expiry_class`：thesis 來源的反證列進 thesis 複查、讀圖來源的列進節點重讀（A7）；
    假設型等沒有自己複查週期的由 `todo sync` 鑄 `watch_decision`；pq2 型把它指向的編號翻回「球在你」；
    追源型把 lead 轉終局 `watch_expired` 並計數；`wake_reading` 由讀圖自己的到期重問。"""
    today = today or _today()
    out: list[str] = []
    for watch in data["watches"]:
        if only is not None and watch.get("watch_id") != only:
            continue
        if watch.get("status") == "active" and past_expiry(watch, today=today):
            watch["status"] = "expired"
            watch["expired_at"] = _now()
            out.append(str(watch["watch_id"]))
    return out


def past_expiry(watch: Mapping[str, Any], *, today: date | None = None) -> bool:
    """`expires < 今天`（日期壞掉的不算——那是資料錯，由 audit 現形，不在這裡猜）。"""
    try:
        return date.fromisoformat(str(watch["expires"])) < (today or _today())
    except (KeyError, ValueError):
        return False


#: `expiry_class` 回得出的值（封閉；`engine_b.todo_ledger.COVERAGE` 逐一登記去處，測試比對這裡與函式本體——2026-10-22）。
EXPIRY_CLASSES: frozenset[str] = frozenset({"pq2", "trace", "reading", "rewrite", "thesis_review", "reread", "decision"})


def expiry_class(watch: Mapping[str, Any]) -> str:
    """到期要怎麼處置（Phase 1 Step 1.7；到期成批的設計 B，使用者 2026-09-24）：

    - `pq2`：它指向的編號翻回球在你｜`trace`：lead 轉終局並計數｜`reading`（`wake_reading`）：只記處置
    - `thesis_review`：thesis 來源的語意條件——**不鑄號**，列進那份 thesis 的複查項目，複查（go／drop）時續盯
    - `reread`：讀圖或層說明來源的語意條件——**不鑄號**，列進該節點的重讀理由，重讀（換版）時收掉換新
    - `decision`：其餘（假設型等**沒有自己複查週期**的等待）→ pq2 `watch_decision`
    """
    if watch.get("wake_pq2"):
        return "pq2"
    if watch.get("wake_lead"):
        return "trace"
    if watch.get("wake_reading"):
        return "reading"
    if watch.get("wake_brief"):
        return "rewrite"
    if watch.get("kind") == SEMANTIC_KIND:
        ref = str(watch.get("source_ref") or "")
        if ref.startswith("thesis:"):
            return "thesis_review"
        if ref.startswith(("reading:", "layer_note:")):
            # 層說明的主張到期＝那份層說明該重讀（2026-10-07 S4a）
            return "reread"
        if ref.startswith("brief:"):
            return "rewrite"
    return "decision"


def condition_label(text: Any, limit: int = 40) -> str:
    """給人讀的條件短句（NB2-9）：去掉 markdown 粗體、開頭的【…】標記、「…」省略前的逐字前導、
    「圖外三條要人看：」這類接在編號前的導語——標題要讓人不展開就知道主詞。"""
    import re

    s = " ".join(str(text or "").replace("**", "").split())
    s = re.sub(r"^【[^】]*】", "", s)
    if "…" in s:
        s = s.rsplit("…", 1)[1]
    s = re.sub(r"^[^：]{0,40}：(?=[①-⑳])", "", s)
    s = s.strip("：:；; ")
    return s if len(s) <= limit else s[:limit] + "…"


def renew(data: dict[str, Any], watch_id: str, *, until: str, n: int | None = None) -> dict[str, Any]:
    """續等（`watch_decision` 的 `pending --until`）：以新到期日回 `active`，歷史附加、不覆寫（Phase 1 Step 1.7）。

    等待只住 registry——續等不在 pq2 掛 `waiting_on`。"""
    until_day = date.fromisoformat(str(until))
    if until_day <= _today():
        raise EventWatchError(f"續等的新到期日必須晚於今天：{until}")
    for watch in data["watches"]:
        if watch["watch_id"] != watch_id:
            continue
        if watch.get("status") != "expired":
            raise EventWatchError(f"只能續等已到期的 watch：{watch_id}（現況 {watch.get('status')}）")
        watch["renewals"] = [*(watch.get("renewals") or []),
                             {"at": _now(), "previous_expires": watch["expires"],
                              "expired_at": watch.get("expired_at"), "until": until_day.isoformat(), "n": n}]
        watch["expires"] = until_day.isoformat()
        watch["status"] = "active"
        watch.pop("expired_at", None)
        watch.pop("expiry_resolution", None)
        return watch
    raise EventWatchError(f"watch 不存在：{watch_id}")


def extend(data: dict[str, Any], watch_id: str, *, until: str, n: int | None = None, note: str = "") -> dict[str, Any]:
    """還在等的（active／fired）watch 把到期往後延（A7：thesis 複查時一併續盯；R2-b 第三輪 NB3-3）。只延不縮，歷史附加。"""
    until_day = date.fromisoformat(str(until))
    for watch in data["watches"]:
        if watch["watch_id"] != watch_id:
            continue
        if watch.get("status") not in ("active", "fired"):
            raise EventWatchError(f"只能延長還在等的 watch：{watch_id}（現況 {watch.get('status')}）")
        if until_day.isoformat() <= str(watch.get("expires")):
            return watch
        watch["extensions"] = [*(watch.get("extensions") or []),
                               {"at": _now(), "previous_expires": watch["expires"], "until": until_day.isoformat(),
                                "n": n, "note": note or None}]
        watch["expires"] = until_day.isoformat()
        return watch
    raise EventWatchError(f"watch 不存在：{watch_id}")


def resolve_expiry(data: dict[str, Any], watch_id: str, resolution: Mapping[str, Any]) -> dict[str, Any]:
    """到期處置的收據（`expiry_resolution`）。只能寫在 expired 的 watch 上，寫過就不改；`kind` 必須在封閉字彙裡。"""
    kind = str(resolution.get("kind") or "")
    if kind not in EXPIRY_RESOLUTION_KINDS:
        raise EventWatchError(f"未知的到期處置 kind：{kind!r}（封閉字彙 {sorted(EXPIRY_RESOLUTION_KINDS)}）")
    for watch in data["watches"]:
        if watch["watch_id"] != watch_id:
            continue
        if watch.get("status") != "expired":
            raise EventWatchError(f"{watch_id} 不是 expired（現況 {watch.get('status')}）")
        if watch.get("expiry_resolution"):
            return watch
        watch["expiry_resolution"] = {**dict(resolution), "at": _now()}
        return watch
    raise EventWatchError(f"watch 不存在：{watch_id}")


#: 喚醒目標在 watch 醒來或到期**之前**就已消失時的收法（NB2-12）——與醒來／到期時的處置同一個結論，字彙沿用上表。
ORPHAN_CLOSE_KINDS = ("pq2_item_gone", "lead_closed")


def close_orphan(data: dict[str, Any], watch_id: str, *, kind: str, note: str, **ref: Any) -> dict[str, Any]:
    """active watch 的喚醒目標已不在（它要叫醒的 pq2 編號已結案、追源 lead 已 applied／no-go）→ `consumed`＋`closed`
    收據（Phase 1 Step 1.10；INV-4：producer 指得出 consumer）。醒來時 `consume_fired` 與到期時 `resolve_expiry`
    本來就會得到同一個結論；提早收是因為不收的話它在計數器裡算「在盯」，一年後才到期現形。"""
    if kind not in ORPHAN_CLOSE_KINDS:
        raise EventWatchError(f"未知的孤兒收法：{kind!r}（封閉字彙 {ORPHAN_CLOSE_KINDS}）")
    for watch in data["watches"]:
        if watch["watch_id"] != watch_id:
            continue
        if watch.get("status") != "active":
            raise EventWatchError(f"只收 active 的 watch：{watch_id}（現況 {watch.get('status')}）")
        watch["status"] = "consumed"
        watch["closed"] = {"at": _now(), "kind": kind, "note": note, **ref}
        return watch
    raise EventWatchError(f"watch 不存在：{watch_id}")


def record_touched(data: dict[str, Any], watch_id: str, *, quote: str, note: str, n: int,
                   receipt: str) -> dict[str, Any]:
    """`watch_decision` 的 go＝研究結論「條件已被觸及」（R2-b B2）——與 `judge(touches=True)` 同形，接手路徑才接得到。

    - 語意型：寫 `judgment`（`touches=yes`、`quote`、`handled=None`、`via=watch_decision:<n>`）→ thesis 來源由
      `thesis_lifecycle` 那一筆接住（`touched_disproof_by_thesis`）、讀圖來源列進 needs_reread（`reread_reasons`）。
    - 假設型：記 `woken_by`（`kind=watch_decision`）並**停在 fired** → 假設對照（`hypotheses verify` → consume）與
      個股頁的 `disproof_signal` 照原本的路接手（NB2-2）。
    語意型轉 `consumed`（同 judge）。兩者都記 `expiry_resolution: touched`。不改任何 authority。"""
    if not str(quote or "").strip():
        raise EventWatchError("條件已被觸及必須附原文（quote；L18）")
    watch = next((w for w in data["watches"] if w.get("watch_id") == watch_id), None)
    if watch is None:
        raise EventWatchError(f"watch 不存在：{watch_id}")
    resolve_expiry(data, watch_id, {"kind": "touched", "n": n, "receipt": receipt, "reason": note or None})
    stamp = _now()
    via = f"watch_decision:{n}"
    judgment = {"at": stamp, "touches": "yes", "note": note or "watch_decision 研究結論：條件已被觸及",
                "quote": quote, "handled": None, "via": via, "evidence": receipt, "lead_id": None}
    if watch.get("kind") != SEMANTIC_KIND:
        # 假設型：停在 fired、記 woken_by——走回原本的路（`hypotheses verify` 對照後 `event_watch consume`；
        # oa_* 由個股頁 disproof_signal 標 review_required）。直接 consumed 會繞過假設層（R2-b 重審 NB2-2）。
        watch["woken_by"] = {"kind": "watch_decision", "at": stamp, "n": n, "evidence": receipt, "quote": quote,
                             "note": note or None}
        watch["status"] = "fired"
        return watch
    watch["judgment"] = judgment
    watch["status"] = "consumed"
    return watch


def _semantic_matches(watch: Mapping[str, Any], leads: Mapping[str, Any], *,
                      stats: dict[str, int] | None = None) -> list[tuple[str, list[str]]]:
    """語意 watch 的 T0：①來源宣告 primary（**不看 triage**）②不是持股申報 ③實體有交集
    ④`first_seen` 晚於 watch 建立、且 `published_at`（有值時）不早於建立日——EDGAR `lookback_count`
    回補與新 feed 首跑會把舊文件以今天的 `first_seen` 登記 ⑤不在 consumed_leads、不是追源重排。
    `published_at` 解析不到就只用 `first_seen` 並計數 `published_at_unparsed`（INV-3）。"""
    from engine_b.entities import lead_entities

    excluded = {str(f).strip().upper() for f in load_config()["ownership_forms_excluded"]}
    targets = set(watch.get("entities") or ())
    created = str(watch.get("created_at") or "")
    consumed = set(watch.get("consumed_leads") or ())
    out: list[tuple[str, list[str]]] = []
    for lead_id, lead in leads.items():
        if lead_id in consumed or _is_trace_requeue(lead):
            continue
        if lead.get("source_class") != "primary":
            continue
        if str(lead.get("form_type") or "").strip().upper() in excluded:
            continue
        if str(lead.get("first_seen") or "") <= created:
            continue
        raw_published = lead.get("published_at")
        published = parse_published(raw_published)
        if raw_published and published is None and stats is not None:
            stats["published_at_unparsed"] = stats.get("published_at_unparsed", 0) + 1
        created_day = _created_day(created, lead)     # 建立日換算到 published_at 那本日曆（同 entity 型）
        if published is not None and created_day is not None and published < created_day:
            continue
        shared = sorted(targets & lead_entities(lead))
        if shared:
            out.append((lead_id, shared))
    return out


def _triage_written_by_requeue(lead: Mapping[str, Any]) -> bool:
    """這則 lead 目前的 triage receipt 是不是**舊式**追源重排寫的（2026-09-26 前 `requeue_trace` 會改寫 triage）。

    舊式重排把 `triage.decided_at` 與 `refs.trace_requeued_at` 寫成同一個 stamp；兩者相等＝那一筆不是分類層跑的。
    2026-09-26 起重排不再寫 triage，新資料這裡恆為 False——只剩舊資料會命中（心跳「分類層上次成功」用它）。
    """
    refs = lead.get("refs") or {}
    stamp = str(refs.get("trace_requeued_at") or "")
    return bool(stamp) and stamp == str((lead.get("triage") or {}).get("decided_at") or "")


def _is_trace_requeue(lead: Mapping[str, Any]) -> bool:
    """這則 lead 目前的動靜是**追源排回**，不是新的 triage——排回不是事件，不得叫醒任何 watch。

    兩種形狀都認：舊式（重排改寫了 triage，`_triage_written_by_requeue`）與新式（2026-09-26 起只追加
    `lead["requeued"]`：最後一次排回晚於 triage 的時間）。之後若真的被重新 triage（decided_at 晚於最後一次排回），
    那才是新事件。
    """
    if _triage_written_by_requeue(lead):
        return True
    stamps = [str(r.get("at") or "") for r in lead.get("requeued") or () if isinstance(r, Mapping)]
    if not stamps:
        return False
    return max(stamps) >= str((lead.get("triage") or {}).get("decided_at") or "")


def sweep_due(data: Mapping[str, Any], *, today: date | None = None,
              project: Callable[[Mapping[str, Any]], dict[str, Any] | None] = dict) -> list[dict[str, Any]]:
    """T2：回傳本輪該主動查的 watch（最多 sweep_budget_per_run 個）。

    只回清單不做查詢——WebSearch 是 agent 的工作；budget=0 或 enabled=false 時
    回空清單，系統退回 T0＋T1 純被動（退化路徑）。
    """

    cfg = load_config()
    if not cfg["enabled"] or cfg["sweep_budget_per_run"] <= 0:
        return []
    today = today or _today()
    selected = []
    for _, w in _t2_candidates(data, cfg, today):
        # 只有真正送查才用一格。不可外送的題不能每天卡住後面的等待。
        item = project(w)
        if item is not None:
            selected.append(item)
            if len(selected) == cfg["sweep_budget_per_run"]:
                break
    return selected


def _t2_candidates(data: Mapping[str, Any], cfg: Mapping[str, Any],
                   today: date) -> list[tuple[int, Mapping[str, Any]]]:
    """該主動查的 watch：active＋`poll.eligible`、且距上次查 ≥ `min_recheck_days`（沒查過的一律算）。
    回 (等了幾天, watch)，等最久的在前。`sweep_due` 與 `t2_status` 共用這一份（L16）。"""
    candidates = []
    for watch in data["watches"]:
        if watch.get("status") != "active" or not (watch.get("poll") or {}).get("eligible"):
            continue
        last = (watch.get("poll") or {}).get("last_checked")
        if last:
            try:
                days = (today - date.fromisoformat(str(last)[:10])).days
                if days < cfg["min_recheck_days"]:
                    continue
            except ValueError:
                pass
        waited = 0
        try:
            waited = (today - date.fromisoformat(str(watch["created_at"])[:10])).days
        except ValueError:
            pass
        candidates.append((waited, watch))
    candidates.sort(key=lambda pair: -pair[0])
    return candidates


def t2_status(data: Mapping[str, Any], *, today: date | None = None) -> dict[str, Any]:
    """T2 主動輪詢的常駐計數（心跳段 3）：可輪詢幾條、該查幾條、最久幾天沒查、最後一次是哪天、命中待檢幾則。

    ⚠ 2026-10-06 實測：1.2a 把 sweep 移出 daily 時，心跳一併拿掉了「本輪該查」——09-21 之後兩週沒人輪詢
    （Phase 7 cases.md），10-05 補跑時兩條在等的一手早已出現（NVDA 擔保 8-K 是 08-17，那則線索等了 49 天才接回）。
    「最後一次」＝任何 watch 的 `poll.last_checked` 最大值（只有 `mark_checked` 會寫它）。⚠ 每查一次就**覆寫**，
    registry 只留每條最後一次的日期，看不出空窗多長——歷史看 daily 的收據（`watch_poll_<日期>.json`）。
    `stale`＝有該查的、卻超過 `min_recheck_days` 沒有任何一次輪詢——輪詢沒在跑，不是配額不夠。
    """
    cfg = load_config()
    today = today or _today()
    due = _t2_candidates(data, cfg, today)

    def _day(raw: Any) -> date | None:
        try:
            return date.fromisoformat(str(raw)[:10])
        except (TypeError, ValueError):
            return None

    waits = [today - d for _, w in due
             if (d := _day((w.get("poll") or {}).get("last_checked") or w.get("created_at"))) is not None]
    checked = [d for w in data["watches"]
               if (d := _day((w.get("poll") or {}).get("last_checked"))) is not None]
    last_run = max(checked, default=None)
    last_run_days = None if last_run is None else (today - last_run).days
    enabled = bool(cfg["enabled"]) and cfg["sweep_budget_per_run"] > 0
    # 命中待檢（daily ⑩g 掛上、等互動判定）：數則數、條數、最老幾天——判定沒人做就是另一種「沒在跑」（INV-4）
    pending = [(w, h) for w in data["watches"] for h in pending_hits(w)]
    hit_days = [d for _, h in pending if (d := _stamp_day(h.get("at"))) is not None]
    return {
        "enabled": enabled,
        "budget": cfg["sweep_budget_per_run"],
        "min_recheck_days": cfg["min_recheck_days"],
        "eligible": sum(1 for w in data["watches"]
                        if w.get("status") == "active" and (w.get("poll") or {}).get("eligible")),
        "due": len(due),
        "oldest_due_days": max(waits).days if waits else None,
        "last_run": None if last_run is None else last_run.isoformat(),
        "last_run_days": last_run_days,
        "stale": enabled and bool(due) and (last_run_days is None or last_run_days > cfg["min_recheck_days"]),
        "hits_pending": len(pending),
        "hits_pending_watches": len({str(w.get("watch_id")) for w, _ in pending}),
        "oldest_hit_days": (today - min(hit_days)).days if hit_days else None,
    }


def mark_checked(data: dict[str, Any], watch_id: str, *, today: date | None = None) -> None:
    today = today or _today()
    for watch in data["watches"]:
        if watch["watch_id"] == watch_id:
            watch.setdefault("poll", {})["last_checked"] = today.isoformat()
            return
    raise EventWatchError(f"watch 不存在：{watch_id}")


# ---------------------------------------------------------------------------
# T2 輪詢命中（2026-10-06 使用者指示）：daily ⑩d–⑩g 查到的東西**只掛在那條等待上、不改狀態**；
# 判定只在互動 session（同語意預篩的「只標旗不判定」，G7）。協調端是 `engine_b/watch_poll.py`。
# ---------------------------------------------------------------------------

def _find_watch(data: Mapping[str, Any], watch_id: str) -> dict[str, Any]:
    for watch in data["watches"]:
        if watch["watch_id"] == watch_id:
            return watch
    raise EventWatchError(f"watch 不存在：{watch_id}")


def pending_hits(watch: Mapping[str, Any]) -> list[dict[str, Any]]:
    """還沒判定的 T2 命中。只算 active 的等待——醒了、收了、到期了的，命中已經沒有東西可叫醒。
    「待檢」的定義只住這裡：心跳、佇列段、稽核、互動 `queue` 都呼叫它（L16）。"""
    if watch.get("status") != "active":
        return []
    return [h for h in (watch.get("poll") or {}).get("hits") or () if isinstance(h, dict) and not h.get("judged")]


def record_poll_hit(data: dict[str, Any], watch_id: str, *, url: str, title: str, summary: str, why: str,
                    claimed_published_at: str | None, run_id: str, session_id: str | None = None) -> dict[str, Any]:
    """daily ⑩g 的唯一寫入：在 `poll.hits` 追加一則命中——**不改 status、不叫醒**。
    模型寫的幾格欄名就標明（`summary`／`why` 是模型的話，`claimed_published_at` 是模型說的日期——L18、INV-6）；
    `title` 取搜尋結果的標題（程式收的），不是模型寫的。"""
    watch = _find_watch(data, watch_id)
    if watch.get("status") != "active" or not (watch.get("poll") or {}).get("eligible"):
        raise EventWatchError(f"只能對 active 且可輪詢的等待掛命中：{watch_id}")
    entry = {"url": url, "title": title, "summary": summary, "why": why,
             "claimed_published_at": claimed_published_at, "run_id": run_id, "session_id": session_id,
             "at": _now()}
    watch["poll"].setdefault("hits", []).append(entry)
    return entry


def judge_poll_hit(data: dict[str, Any], watch_id: str, *, url: str, touches: bool, note: str,
                   quote: str | None = None) -> dict[str, Any]:
    """互動 session 判定一則 T2 命中（判定只在互動）。

    - `touches=False`：命中記 `judged`（no＋note），等待照舊 active。
    - `touches=True`：命中記 `judged`（yes＋note＋`quote`＝文件逐字，**必填**；L18），等待**叫醒**（fired，
      `woken_by.kind=poll_hit`）——之後照它的喚醒目標走既有的路：追源線索由 `consume-fired` 排回 pq1、
      pq2 型由 `todo sync` 翻回球在你、假設型進段 0b（對照後 consume／reactivate）。
    語意 watch 不走這裡（用 `judge`；它們的叫醒來源是一手 lead，不是搜尋結果）。
    """
    if not str(note or "").strip():
        raise EventWatchError("判定必須附 note（為什麼觸及／無關）")
    watch = _find_watch(data, watch_id)
    if watch.get("kind") == SEMANTIC_KIND:
        raise EventWatchError("語意 watch 用 judge 判定，不用 T2 命中判定")
    hit = next((h for h in pending_hits(watch) if h.get("url") == url), None)
    if hit is None:
        raise EventWatchError(f"{watch_id} 沒有待判定的這則命中：{url}")
    judgment: dict[str, Any] = {"at": _now(), "touches": "yes" if touches else "no", "note": note}
    if touches:
        if not str(quote or "").strip():
            raise EventWatchError("判定觸及必須附 --quote（文件逐字；L18）")
        judgment["quote"] = quote
        woken: dict[str, Any] = {"kind": "poll_hit", "url": url, "title": hit.get("title"),
                                 "at": judgment["at"], "note": note, "quote": quote}
        if watch.get("kind") == "fact_verification":
            woken["fact"] = watch.get("fact")
            woken["fact_check_ref"] = watch.get("fact_check_ref")
        for key in ("hypothesis_ref", "wake_lead"):
            if watch.get(key):
                woken[key] = watch[key]
        watch["status"] = "fired"
        watch["woken_by"] = woken
    hit["judged"] = judgment
    return judgment


def is_stalled(watch: Mapping[str, Any]) -> bool:
    """標的全被消化，短期內不會再被動觸發——但**沒有死**，到期仍會現形。

    [321] 之前這個狀態沒有名字：`auto_trigger_reachable` 只答「有沒有標的可比對」，
    對 10 筆標的已全數消化的 lead 一律回 true，於是它們安靜沉底、無人知道
    （L12：一個表示承載兩種語意，下游被迫二選一而兩邊都錯）。
    現在它有名字、有計數器，且有 `expires` 兜底——停滯不等於死亡。
    """
    if watch.get("kind") != "related_entity_signal":
        return False
    entities = {str(e).strip().upper() for e in (watch.get("entities") or ())}
    if not entities:
        return True
    consumed = {str(e).strip().upper() for e in (watch.get("consumed_entities") or ())}
    return not (entities - consumed)


def counters(data: Mapping[str, Any], *, coverage: frozenset[str] | None = None) -> dict[str, int | None]:
    """常駐計數器（L14：防呆要自己出現）。

    `coverage`（Phase 1 Step 1.4）：有一手來源會產出 lead 的實體集合（`primary_coverage()`）。
    沒給就不算 `semantic_unreachable`，回 None——「沒算」不是 0（INV-3）。"""

    active = [w for w in data["watches"] if w.get("status") == "active"]
    semantic = [w for w in data["watches"] if w.get("kind") == SEMANTIC_KIND]
    watching = [w for w in semantic if w.get("status") in ("active", "fired")]
    pending = [w for w in semantic if w.get("status") == "fired"]
    extra: dict[str, int | None] = {
        "semantic_active": sum(1 for w in semantic if w.get("status") == "active"),
        # 醒了、還沒判定＝待檢（有沒有預篩標旗都算；預篩只標旗、不減少未檢）
        "semantic_pending_check": len(pending),
        "semantic_flagged": sum(1 for w in pending if flag_for_current(w) is not None),
        # #96：追源／讀圖叫醒擋下待確認（還沒預篩＋預篩標無關）——互動 `wake-queue` → `wake-judge`
        "wake_held": sum(1 for w in data["watches"] if wake_screen(w) in WAKE_HELD_STATES),
        "wake_disproof": sum(1 for w in active if w.get("disproof_ref") and not is_confirm(w)),
        # Phase 7 Step 7.0d：加碼條件分開數——它不是反證
        "wake_confirm": sum(1 for w in active if is_confirm(w)),
        "wake_reading": sum(1 for w in active if w.get("wake_reading")),
        # Phase 3 Step 3.4：敘事宣告「缺 X」在等的事（醒來／到期＝該重寫敘事；舊的等回落紀錄也帶著）
        "wake_brief": sum(1 for w in active if w.get("wake_brief")),
        "semantic_unreachable": (None if coverage is None else
                                 sum(1 for w in watching if not is_reachable(w, coverage))),
        **expiry_counters(data),
    }
    return {**_base_counters(data, active), **extra}


def expiry_counters(data: Mapping[str, Any], *, today: date | None = None) -> dict[str, int]:
    """到期處置的計數（Phase 1 Step 1.7）：到期不是丟——每一筆 expired 都要落在某個處置裡，沒落的現形。

    - `expiry_decision_pending`：假設型等沒有自己複查週期的到期、還沒處置（＝待決 `watch_decision`）
    - `expiry_thesis_review_pending`／`expiry_reread_pending`：thesis／讀圖來源的條件到期、等複查／重讀（設計 B）
    - `trace_expired_closed`／`_today`：追源型到期、lead 轉終局 `watch_expired`（重問＝計數現形，不佔 pq2）
    - `expiry_unresolved`：任何型別 expired 且沒有 `expiry_resolution`（含 A3 之前的歷史到期）"""
    day = today or _today()
    expired = [w for w in data["watches"] if w.get("status") == "expired"]
    closed = [w for w in expired if (w.get("expiry_resolution") or {}).get("kind") == "trace_closed"]
    unresolved = [w for w in expired if not w.get("expiry_resolution")]
    return {
        "expiry_decision_pending": sum(1 for w in unresolved if expiry_class(w) == "decision"),
        "expiry_thesis_review_pending": sum(1 for w in unresolved if expiry_class(w) == "thesis_review"),
        "expiry_reread_pending": sum(1 for w in unresolved if expiry_class(w) == "reread"),
        "expiry_rewrite_pending": sum(1 for w in unresolved if expiry_class(w) == "rewrite"),
        "trace_expired_closed": len(closed),
        # 時間戳存 UTC；「是哪一天」用排程時區換算（Step 2.9c）——拿 UTC 前 10 碼比本地的今天，daily（台北 05:30）
        # 那一輪結案的會被算成昨天，「今日」恆少算。
        "trace_expired_closed_today": sum(1 for w in closed if _stamp_day(w["expiry_resolution"].get("at")) == day),
        "expiry_unresolved": sum(1 for w in expired if not w.get("expiry_resolution")),
    }


def _base_counters(data: Mapping[str, Any], active: list[Mapping[str, Any]]) -> dict[str, int]:
    return {
        "active": len(active),
        "t1_date": sum(1 for w in active if w["kind"] == "date"),
        "t0_passive": sum(1 for w in active if w["kind"] in ENTITY_MATCH_KINDS),
        "t2_pollable": sum(1 for w in active if (w.get("poll") or {}).get("eligible")),
        # 喚醒目標分佈：使用者的「在等什麼」有三種去處，混在一起看不出比例。
        "wake_pq2": sum(1 for w in active if w.get("wake_pq2")),
        "wake_lead": sum(1 for w in active if w.get("wake_lead")),
        "wake_hypothesis": sum(1 for w in active if w.get("hypothesis_ref")),
        # 停滯＝被動層短期不會再觸發，只剩 expires 與 T2 輪詢能救它。
        # 這個數字若持續攀升，代表被動喚醒的涵蓋率不足，不是「大家都在等」。
        "stalled": sum(1 for w in active if is_stalled(w)),
        "fired_unconsumed": sum(1 for w in data["watches"] if w.get("status") == "fired"),
        "expired": sum(1 for w in data["watches"] if w.get("status") == "expired"),
    }


def consume_fired(data: dict[str, Any], watch_id: str) -> None:
    """喚醒動作完成後把 fired 收掉（稽核保留）。"""

    for watch in data["watches"]:
        if watch["watch_id"] == watch_id and watch.get("status") == "fired":
            watch["status"] = "consumed"
            return
    raise EventWatchError(f"沒有待消化的 fired watch：{watch_id}")


def reactivate(data: dict[str, Any], watch_id: str, *, note: str | None = None) -> None:
    """fired watch 對照後判定「與等待條件無關」→ 回 active 繼續等，不是 consume。

    與 `consume_fired` 的差別：`consume` 說的是「這個等待結束了」；`reactivate` 說的是
    「觸發它的那則 lead 不是它在等的東西，等待條件依然成立」。兩者都把觸發 lead 留在
    `consumed_leads` 裡（fire 時就寫好了），所以同一則不會再叫醒第二次；到期仍由
    expires 收斂。

    ⚠ 兩個用途都真實存在：①lead 型 watch 排回 pq1 後回到等待——同一份文件可能要等
    好幾輪才出現；②假說型（`fact_verification`）被**無關的** tier-1 lead 以 entity
    交集誤觸——2026-09-09 實測 ew_0005／0007／0057 三個都是（COHR 8-K 是 RSU、
    AAOI 8-K 是租賃）。當時沒有這個命令，只能直接改 JSON。

    `note` 進 `reactivations`（append，不覆蓋 `note` 那格建 watch 時寫的原始理由）——
    「為什麼判定無關」是稽核要看的東西，不得只活在某個 session 的 transcript 裡。

    ⚠ 語意等待這一次醒來還有沒判的文件就拒收（2026-12-11 R2 S1；failure log #209 的對稱面）：回 active 會把那幾份留在
    `consumed_leads`／`reactivations` 裡、之後不再叫醒也不回補——沒人對過條件的文件被算成看過。逐份 `judge`，全部判完自己回 active。
    追源／讀圖的叫醒放行時其餘文件一起收掉是放行本身的語意，不擋。
    """
    for watch in data["watches"]:
        if watch["watch_id"] == watch_id and watch.get("status") == "fired":
            pending = pending_leads(watch) if watch.get("kind") == SEMANTIC_KIND else []
            if pending:
                raise EventWatchError(
                    f"{watch_id} 這一次醒來還有 {len(pending)} 份文件沒判（{', '.join(pending[:3])}）——逐份 "
                    f"`judge {watch_id} --lead <lead_id> --touches no|yes`，全部判完會自己回 active")
            watch["status"] = "active"
            entry: dict[str, Any] = {"at": _now(), "woken_by": watch.get("woken_by")}
            if note:
                entry["note"] = note
            watch["reactivations"] = [*(watch.get("reactivations") or []), entry]
            watch["woken_by"] = None
            return
    raise EventWatchError(f"沒有待消化的 fired watch：{watch_id}")


def judged_leads(watch: Mapping[str, Any]) -> set[str]:
    """有判定紀錄的文件（語意的 `judgments`／`judgment`、叫醒的 `wake_judgments`，各帶自己的 `lead_id`）。"""
    entries = [*(watch.get("judgments") or []), *(watch.get("wake_judgments") or []),
               *([watch["judgment"]] if isinstance(watch.get("judgment"), Mapping) else [])]
    return {str(e["lead_id"]) for e in entries if isinstance(e, Mapping) and e.get("lead_id")}


def episode_leads(watch: Mapping[str, Any]) -> list[str]:
    """這一次醒來牽涉的文件：叫醒它的那一則在前，接著同一刻比中的（`woken_by.matched`）與後來併進來的。
    **新舊以落地時刻切**（Phase 9E Step 9E.4）：之前醒的沒有 `matched`，只算叫醒它的那一則——落地前就在
    `consumed_leads` 而沒有紀錄的配對不在這裡（那是 9E.5 分天回補的事，不在今天一次倒進預篩）。"""
    woken = watch.get("woken_by") or {}
    out: list[str] = [str(woken["lead_id"])] if woken.get("lead_id") else []
    for lead in woken.get("matched") or ():
        if str(lead) not in out:
            out.append(str(lead))
    return out


def pending_leads(watch: Mapping[str, Any]) -> list[str]:
    """這一次醒來還沒有判定紀錄的文件（照 `episode_leads` 的順序）。標旗不算判定：標過旗的仍在這裡，等互動判。"""
    judged = judged_leads(watch)
    return [lead for lead in episode_leads(watch) if lead not in judged]


def current_lead(watch: Mapping[str, Any]) -> str | None:
    """這一次醒來「現在輪到」的文件＝第一份還沒判的；都判過了（或舊資料）就是叫醒它的那一則。
    只有一份文件時恆為叫醒它的那一則——`flag_for_current`／`wake_screen`／`wake_released` 的回傳與 9E.4 之前逐字相同。"""
    pending = pending_leads(watch)
    if pending:
        return pending[0]
    lead = (watch.get("woken_by") or {}).get("lead_id")
    return str(lead) if lead else None


def pair_flag(watch: Mapping[str, Any], lead_id: str | None) -> dict[str, Any] | None:
    """(這條等待, 這份文件) 的預篩標旗。9E.4 起照配對存在 `semantic_flags`；之前只有一格 `semantic_flag`
    （下一次叫醒就蓋掉）——舊紀錄不改寫，照它的 `lead_id` 對回去。"""
    if not lead_id:
        return None
    flags = watch.get("semantic_flags")
    if isinstance(flags, Mapping) and isinstance(flags.get(lead_id), dict):
        return flags[lead_id]
    flag = watch.get("semantic_flag")
    if isinstance(flag, dict) and flag.get("lead_id") and flag.get("lead_id") == lead_id:
        return flag
    return None


def flag_for_current(watch: Mapping[str, Any]) -> dict[str, Any] | None:
    """預篩標旗——只算**現在輪到的那份文件**（`current_lead`）的標旗；別份的舊標旗不算。"""
    return pair_flag(watch, current_lead(watch))


#: 預篩 verdict 的封閉字彙（`crons/prescreen_schema.json` 的 enum 由測試斷言等於它）。
PRESCREEN_VERDICTS = ("likely_touches", "likely_unrelated", "cannot_tell")


def settle_class(lead: Mapping[str, Any] | None) -> str | None:
    """「那一類公告」的機械定義（Phase 9E §0.1 第 4 條；放手後漏判退回、盲抽都照它分類）：MOPS 重訊照主旨類別
    （`engine_b.announcement_category`，同一支）、EDGAR 照 `form_type`、其餘照 `source` 的前綴。分不出＝None（不歸位）。"""
    source = str((lead or {}).get("source") or "").strip()
    if not source:
        return None
    prefix = source.split(":", 1)[0].lower()
    if prefix == "mops":
        from engine_b.announcement_category import category_of, subject_of

        return f"mops:{category_of(subject_of(lead or {}))}"
    if prefix == "edgar":
        form = str((lead or {}).get("form_type") or "").strip().upper()
        return f"edgar:{form}" if form else None
    return f"source:{prefix}"


def settle_cell(verdict: str, *, complete: bool, cls: str | None,
                settle: Mapping[str, Any]) -> dict[str, Any] | None:
    """一對配對的「程式會不會歸位」（Phase 9E Step 9E.5 第 2 點；`off` 不記）。**只記、不做**：`shadow` 下沒有任何一條路
    讀它去改狀態——歸位的程式路徑要到 9E.10 才寫進來。原因是封閉字彙 `SETTLE_REASONS`，只有 `unrelated` 是「會」。"""
    if settle.get("mode") not in ("shadow",):
        return None
    if verdict == "likely_touches":
        reason = "likely_touches"
    elif verdict == "cannot_tell":
        reason = "cannot_tell"
    elif not complete:
        reason = "segments_incomplete"
    elif not cls:
        reason = "class_unknown"
    elif cls in set(settle.get("reverted_classes") or ()):
        reason = "class_reverted"
    else:
        reason = "unrelated"
    return {"would": reason == "unrelated", "reason": reason, "class": cls, "mode": settle["mode"]}


def _fetchable(lead: Mapping[str, Any] | None) -> bool:
    """觸發 lead 抓得到全文嗎（預篩用同一個 fetcher 判斷；L16）。lead 不在手上就當抓不到——照舊放行，不擋。"""
    if not lead:
        return False
    from engine_b.semantic_prescreen import fetcher_for

    return fetcher_for(lead) is not None


def is_screened_wake(watch: Mapping[str, Any]) -> bool:
    """這筆是要先過預篩才放行的叫醒嗎（#96；見 `SCREENED_WAKE_KINDS`）。"""
    return watch.get("kind") in SCREENED_WAKE_KINDS and bool(watch.get("wake_lead") or watch.get("wake_reading"))


def wake_screen(watch: Mapping[str, Any]) -> str | None:
    """fired 的追源／讀圖叫醒現在放不放行——**唯一判斷**，consume-fired、triage 的同步重排、讀圖該重讀、佇列段都問它（L16）。

    None＝不需要篩（不是 fired、不是篩的那幾種，或修之前醒的——沒有 `screen` 欄，照舊放行，不把已在路上的卡住）。
    `pass`：抓不到全文（`unfetchable`）、互動判定觸及（`judged`）、預篩標「可能觸及」或「看不出」。
    `held_unscreened`：抓得到全文但還沒標旗。`held_unrelated`：預篩標「無關」——等互動確認，不自動回 active（INV-5）。
    """
    if watch.get("status") != "fired" or not is_screened_wake(watch):
        return None
    woken = watch.get("woken_by") or {}
    screen = woken.get("screen")
    if screen is None:
        return None
    if screen in ("unfetchable", "judged"):
        return "pass"
    # 9E.4：叫醒它的那一則判過無關、輪到同一刻比中的下一份——那一份抓不到全文就照舊放行（同叫醒它的那一則抓不到）
    lead = current_lead(watch)
    if lead and lead != woken.get("lead_id") and lead in (woken.get("unfetchable") or ()):
        return "pass"
    current = flag_for_current(watch)
    if current is None:
        return "held_unscreened"
    return "held_unrelated" if current.get("verdict") == "likely_unrelated" else "pass"


def wake_released(watch: Mapping[str, Any]) -> bool:
    """fired 的叫醒可以交給它的 consumer 了嗎（排回 pq1、列進該重讀）。"""
    return wake_screen(watch) not in WAKE_HELD_STATES


def _attach(watch: dict[str, Any], lead_id: str, shared: Iterable[str] | None) -> None:
    """把醒著之後才到的一份文件併進這一次醒來（9E.4）：進 `woken_by.matched` 成為待判的配對，並記成叫醒過（`_absorb`）。"""
    if lead_id in set(watch.get("consumed_leads") or ()):
        raise EventWatchError(f"{watch.get('watch_id')} 早已叫醒過 {lead_id}（不在這一次醒來的文件裡）——不重併")
    woken = dict(watch.get("woken_by") or {})
    woken["matched"] = [*(episode_leads(watch) or []), lead_id]
    watch["woken_by"] = woken
    _absorb(watch, [(lead_id, list(shared or ()))])


def collect_recheck_files(watch, leads, stamp):
    """逐件初篩可能只交來第一份。到日收掉等待前，合併此刻仍可比中的所有一手文件。"""
    wake = watch["woken_by"]
    if wake["kind"] not in SCREENED_WAKE_KINDS and wake["kind"] != "date":
        return
    matches = fresh_matches(watch, leads)
    for lid, shared in matches:
        if lid != watch["wake_lead"] and lid not in episode_leads(watch):
            _attach(watch, lid, shared)
            if wake["kind"] == "date":
                wake = watch["woken_by"]
                wake.update(kind=watch["kind"], lead_id=lid, shared_entities=shared,
                            date_at=wake["at"], at=stamp)


def flag(data: dict[str, Any], watch_id: str, *, lead_id: str, verdict: str,
         quote: str | None = None, session_id: str | None = None, note: str | None = None,
         attach: bool = False, shared: Iterable[str] | None = None,
         settle: Mapping[str, Any] | None = None, text_sha256: str | None = None) -> dict[str, Any]:
    """預篩標旗（C7；只由 ⑩c `prescreen-apply` 呼叫）：**只寫標旗，不改狀態**（G7：只標旗不判定）。

    對象：fired 的語意 watch，與 fired 的追源／讀圖叫醒（#96：標旗決定放不放行，擋下的仍由互動判定）。
    `note`＝模型一句理由（判定佇列預設不印它，9E.5）。
    Phase 9E Step 9E.4 起**照配對存**（`semantic_flags[lead_id]`；`semantic_flag` 照舊寫最近一筆給舊讀法）：`lead_id` 是這一次醒來
    的任一份文件（`episode_leads`）；`attach=True`＝⑩a 列的「醒著之後才到」的那一份，標旗時一起併進這一次醒來（`_attach`）。
    `settle`（9E.5）＝`settle_cell` 算好的「程式會不會歸位」，原樣存進這一筆標旗；**影子：只記，這裡與任何地方都不照它改狀態**。"""
    if verdict not in PRESCREEN_VERDICTS:
        raise EventWatchError(f"verdict 必須是 {PRESCREEN_VERDICTS} 之一：{verdict!r}")
    for watch in data["watches"]:
        if watch["watch_id"] != watch_id:
            continue
        if watch.get("status") != "fired" or not (watch.get("kind") == SEMANTIC_KIND or is_screened_wake(watch)):
            raise EventWatchError(f"只能對 fired 的語意 watch 或追源／讀圖叫醒標旗：{watch_id}")
        in_episode = lead_id in episode_leads(watch)
        if not in_episode and not attach:
            raise EventWatchError(f"{watch_id} 不是被 {lead_id} 叫醒的（也不在這一次醒來的文件裡）")
        if verdict == "likely_touches" and not str(quote or "").strip():
            raise EventWatchError("likely_touches 必須附文件逐字引文（L18）")
        if not in_episode:
            _attach(watch, lead_id, shared)
        entry = {"lead_id": lead_id, "at": _now(), "verdict": verdict, "quote": quote,
                 "session_id": session_id}
        if text_sha256 is not None:
            entry["text_sha256"] = text_sha256
        if str(note or "").strip():
            entry["note"] = str(note).strip()
        if settle is not None:
            if settle.get("reason") not in SETTLE_REASONS:
                raise EventWatchError(f"settle.reason 不在字彙內：{settle.get('reason')!r}")
            entry["settle"] = dict(settle)
        watch["semantic_flag"] = entry
        watch["semantic_flags"] = {**(watch.get("semantic_flags") or {}), lead_id: entry}
        return entry
    raise EventWatchError(f"watch 不存在：{watch_id}")


def _judged_lead(watch: dict[str, Any], lead_id: str | None, leads: Mapping[str, Any] | None) -> str:
    """判定的是哪一份文件：沒給就是現在輪到的那一份；給了要在這一次醒來還沒判的文件裡，或是醒著之後才到、
    此刻比得到的（`fresh_matches`，要帶 `leads`）——後者判定時一起併進這一次醒來（9E.4；一份文件一筆判定紀錄）。"""
    problem = judge_target_error(watch, lead_id, leads)
    if problem:
        raise EventWatchError(problem)
    lead = str(lead_id or current_lead(watch))
    if lead not in pending_leads(watch):
        _attach(watch, lead, dict(fresh_matches(watch, leads or {}))[lead])
    return lead


def judge_target_error(watch: Mapping[str, Any], lead_id: str | None, leads: Mapping[str, Any] | None) -> str | None:
    """判得了這一份嗎（不寫任何東西；CLI 一組先全部驗過再寫用它）。None＝可以。"""
    lead = lead_id or current_lead(watch)
    if not lead:
        return f"{watch.get('watch_id')} 沒有叫醒它的文件"
    if lead in pending_leads(watch):
        return None
    if lead_id and leads is not None and lead in dict(fresh_matches(watch, leads)):
        return None
    return f"{watch.get('watch_id')} 這一次醒來沒有待判的 {lead}（判過了、或不是它比得到的文件）"


def comparison_issue(entry, flag=None):
    """原件同版才可評斷當時的預篩。舊判定沿用當時口徑，不用今日快取回填。"""
    if "judged_text_sha256" not in entry and "text_sha256" not in (flag or {}):
        return None
    before = entry.get("prescreen_text_sha256")
    after = entry.get("judged_text_sha256")
    if not all(isinstance(x, str) and re.fullmatch(r"[a-f0-9]{64}", x) for x in (before, after)):
        return "version_unverified"
    if flag is not None and before != flag.get("text_sha256"):
        return "version_unverified"
    return "version_changed" if before != after else None


def _judgment_prescreen(watch: Mapping[str, Any], lead: str, leads=None, quote=None) -> dict[str, Any]:
    """判定紀錄裡和預篩有關的三格（`judge`、`judge_wake` 同一支，L16）：那一對當時的預篩結論、「程式會不會歸位」
    （9E.5；沒標旗或標旗時是 off ＝ None），與這一筆判定之前那一對的預篩結論有沒有被印給判的人看過（`prescreen_shown`，
    佇列加 `--show-prescreen` 時記下）。**`saw_prescreen` 這個鍵在不在＝是不是 9E.5 之後的判定**；量測只數 False 的那幾筆。

    ⚠ 叫醒類（追源／讀圖，`judge_wake`）一律記成看過（2026-12-11 R2 B1）：叫醒佇列的母體本來就只有「還沒預篩」與
    「預篩說無關」兩種（標可能觸及或看不出的已經自己放行），全文存檔在不在也透露有沒有預篩過——判的人結構上看得到結論，
    不是獨立判定；`saw_prescreen_why` 記這個原因，量測不計。獨立量測只剩語意等待。"""
    flagged = pair_flag(watch, lead) or {}
    out = {"prescreen_verdict": flagged.get("verdict"), "prescreen_settle": flagged.get("settle"),
           "saw_prescreen": lead in (watch.get("prescreen_shown") or {})}
    if watch.get("kind") in SCREENED_WAKE_KINDS:
        out.update(saw_prescreen=True, saw_prescreen_why=WAKE_QUEUE_POPULATION)
    elif flagged:
        from engine_b.semantic_prescreen import judgment_digest

        out["prescreen_text_sha256"] = flagged.get("text_sha256")
        out["judged_text_sha256"] = judgment_digest(lead, (leads or {}).get(lead), flagged.get("text_sha256"), quote)
    return out


def mark_prescreen_shown(watch: dict[str, Any], leads: Iterable[str]) -> list[str]:
    """佇列 `--show-prescreen` 印了這幾對的預篩結論 → 記下來（只記第一次的時刻）；之後判這幾對，判定紀錄記「看過預篩」、量測不計。
    沒標旗的那一對印出來也只是「還沒標」——照樣記（看得到有沒有標，本身就是提示）。回傳這一次新記的。"""
    shown = dict(watch.get("prescreen_shown") or {})
    new = [str(lead) for lead in leads if str(lead) not in shown]
    for lead in new:
        shown[lead] = _now()
    if new:
        watch["prescreen_shown"] = shown
    return new


def _after_unrelated(data: dict[str, Any], watch: dict[str, Any], note: str) -> None:
    """判無關之後：這一次醒來還有沒判的文件就**照舊醒著**（現在輪到下一份，判完不需要再跑一次同步）；全部判完才回 active。
    醒著之後才到、判定時併進來的那一份也記成叫醒過（`_attach` 已寫），回 active 後不會再叫醒。"""
    if not pending_leads(watch):
        reactivate(data, watch["watch_id"], note=note)


def judge_wake(data: dict[str, Any], watch_id: str, *, touches: bool, note: str,
               quote: str | None = None, lead_id: str | None = None,
               leads: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """互動 session 判定擋下的追源／讀圖叫醒（#96；G7：判定只在互動）。

    - `touches=False` → 這一次醒來的文件都判完了才回 active 續等（`reactivate`，理由進 `reactivations`）：觸發 lead 已在
      consumed_leads，不會再叫醒；lead 照舊停放、讀圖不列該重讀——**不重排、不重停**，所以停放理由與處置一筆都不動。
      還有沒判的（同一刻比中的，9E.4）就照舊擋著、輪到下一份。
    - `touches=True` → `woken_by.screen = judged`（放行；`quote`＝文件逐字，必填，L18），由原本的 consumer 接手
      （consume-fired 排回 pq1／讀圖列進該重讀）。
    每次判定 append 進 `wake_judgments`（一份文件一筆，`lead_id`＝判的那一份），附那一對的預篩 verdict——量「預篩判無關」
    準不準用（INV-5：先量測後放閘）。`lead_id` 沒給＝現在輪到的那一份（只有一份文件時就是叫醒它的那一則）。
    """
    if not str(note or "").strip():
        raise EventWatchError("wake-judge 必須附 note（為什麼判定觸及／無關）")
    for watch in data["watches"]:
        if watch["watch_id"] != watch_id:
            continue
        if wake_screen(watch) not in WAKE_HELD_STATES:
            raise EventWatchError(f"只能判定擋下待確認的追源／讀圖叫醒：{watch_id}")
        if touches and not str(quote or "").strip():
            raise EventWatchError("判定觸及必須附 --quote（文件逐字）")
        lead = _judged_lead(watch, lead_id, leads)
        judgment = {"at": _now(), "touches": "yes" if touches else "no", "note": note,
                    "lead_id": lead, **_judgment_prescreen(watch, lead, leads, quote if touches else None)}
        if touches:
            judgment["quote"] = quote
            watch["wake_judgments"] = [*(watch.get("wake_judgments") or []), judgment]
            woken = dict(watch.get("woken_by") or {})
            woken["screen"] = "judged"
            watch["woken_by"] = woken
        else:
            watch["wake_judgments"] = [*(watch.get("wake_judgments") or []), judgment]
            _after_unrelated(data, watch, f"叫醒擋下、互動確認無關：{note}")
        return judgment
    raise EventWatchError(f"watch 不存在：{watch_id}")


def wake_screen_counts(data: Mapping[str, Any], *, days: int = 30, today: date | None = None) -> dict[str, int]:
    """叫醒擋下的常駐計數（#96）＋預篩判無關的量測：近 N 天互動判定裡，預篩標無關的有幾筆被判無關（一致）、幾筆被判觸及（擋錯）。

    9E.5 起一致／擋錯**只數沒看過預篩的判定**（`saw_prescreen` 為 False）——看得到提示時的判定不是獨立量測；
    9E.5 之前的（沒有那個鍵）與看過預篩的另列（`legacy_*`、`saw_prescreen`），不併進主數。"""
    since = ((today or _today()) - timedelta(days=days)).isoformat()
    fired = [w for w in data["watches"] if w.get("status") == "fired"]
    states = [wake_screen(w) for w in fired]
    judgments = [j for w in data["watches"] for j in (w.get("wake_judgments") or []) if str(j.get("at") or "") >= since]
    blind = [j for j in judgments if j.get("saw_prescreen") is False]
    legacy = [j for j in judgments if "saw_prescreen" not in j]

    def unrelated(entries: list[Mapping[str, Any]], touches: str) -> int:
        return sum(1 for j in entries if j.get("prescreen_verdict") == "likely_unrelated" and j.get("touches") == touches)

    return {
        "held_unscreened": states.count("held_unscreened"),
        "held_unrelated": states.count("held_unrelated"),
        "days": days,
        "judged": len(judgments),
        "judged_unrelated": sum(1 for j in judgments if j.get("touches") == "no"),
        "blind": len(blind),
        "prescreen_unrelated_agreed": unrelated(blind, "no"),
        "prescreen_unrelated_wrong": unrelated(blind, "yes"),
        "saw_prescreen": sum(1 for j in judgments if j.get("saw_prescreen") is True),
        "legacy": len(legacy),
        "legacy_unrelated_agreed": unrelated(legacy, "no"),
        "legacy_unrelated_wrong": unrelated(legacy, "yes"),
    }


def judge(data: dict[str, Any], watch_id: str, *, touches: bool, note: str,
          quote: str | None = None, lead_id: str | None = None,
          leads: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """互動 session 的判定（G7：判定只在互動）。

    - `touches=False` → 這一次醒來的文件都判完了才 `reactivate`（note 必填）：觸發 lead 已在 consumed_leads，不會再叫醒；
      到期仍由 expires 收斂。還有沒判的（同一刻比中的，9E.4）就照舊醒著、輪到下一份。
    - `touches=True` → consume＋寫 `judgment`（`quote`＝文件逐字，**必填**；L18：標籤要指得回原文）。
      **等待不在這裡消失**：thesis 來源的由 `thesis_lifecycle` 那一筆接住、讀圖來源的列進 `needs_reread`（C3／A5；Step 1.5）。
    每次判定附判的那一份的預篩 verdict（別份的標旗不算、沒標記 None）——量預篩準不準用（`prescreen_agreement`；
    `judge_wake` 的對稱面；2026-11-03 盲點修法 §1 第 6 條，INV-5）。`lead_id` 沒給＝現在輪到的那一份。
    """
    if not str(note or "").strip():
        raise EventWatchError("judge 必須附 note（為什麼判定觸及／無關）")
    for watch in data["watches"]:
        if watch["watch_id"] != watch_id:
            continue
        if watch.get("kind") != SEMANTIC_KIND or watch.get("status") != "fired":
            raise EventWatchError(f"只能判定 fired 的語意 watch：{watch_id}")
        if touches and not str(quote or "").strip():
            raise EventWatchError("判定觸及必須附 --quote（文件逐字）")
        lead = _judged_lead(watch, lead_id, leads)
        woken = watch.get("woken_by") or {}
        judgment = {"at": _now(), "touches": "yes" if touches else "no", "note": note,
                    "lead_id": lead, **_judgment_prescreen(watch, lead, leads, quote if touches else None)}
        announcement = woken.get("announcement")
        if announcement and lead == woken.get("lead_id"):   # 批次二 E2：類別是叫醒它的那一則的主旨判的
            judgment["announcement_category"] = announcement.get("category")
        if touches:
            judgment["quote"] = quote
            judgment["handled"] = None
            # 判一份觸及就整條收掉：同一次醒來其餘還沒判的文件逐份記下（2026-12-11 9E.5 覆核 F1；B2 的對稱面，INV-3）——
            # 收掉之後就判不到了，沒記就和「有人對過條件」同形。`closed_unjudged_counts` 數它。
            judgment["unjudged_leads"] = [x for x in pending_leads(watch) if x != lead]
            watch["judgment"] = judgment
            watch["status"] = "consumed"
        else:
            watch["judgments"] = [*(watch.get("judgments") or []), judgment]
            _after_unrelated(data, watch, note)
        return judgment
    raise EventWatchError(f"watch 不存在：{watch_id}")


def semantic_queue_groups(pending: Iterable[Mapping[str, Any]],
                          leads_store: Mapping[str, Any]) -> list[dict[str, Any]]:
    """語意佇列的判定區塊（批次二 E2，#63）：重訊叫醒的照（原件、公司、主旨類別）分組、一組判一次；其他每條自成一組。
    類別優先用醒來時附上的（`woken_by.announcement`），舊的醒法沒有就從觸發 lead 的主旨當場判（同一支函式）。
    組的順序＝組內最早醒來的時間（照醒來時間，不是排序權）。"""
    from engine_b.announcement_category import lead_category

    groups: dict[tuple, dict[str, Any]] = {}
    for watch in pending:
        woken = watch.get("woken_by") or {}
        lead = current_lead(watch)          # 9E.4：叫醒它的那一則判完後輪到同一刻比中的下一份，類別照那一份的主旨
        announcement = ((woken.get("announcement") if lead == woken.get("lead_id") else None)
                        or lead_category(leads_store.get(str(lead)) or {}))
        key = (("announcement", lead, announcement["ticker"], announcement["category"]) if announcement
               else ("single", watch["watch_id"]))
        group = groups.setdefault(key, {"announcement": announcement, "watches": []})
        group["watches"].append(watch)
    return list(groups.values())


def routine_judgment_share(data: Mapping[str, Any], *, days: int = 7, today: date | None = None) -> dict[str, Any]:
    """近 N 天的語意判定裡，例行重訊類別（注意交易、法說會、內線澄清）占幾筆——Q2 B 要不要做的量測（INV-5）。"""
    from engine_b.announcement_category import ROUTINE

    since = ((today or _today()) - timedelta(days=days)).isoformat()
    judgments = []
    for watch in data["watches"]:
        if watch.get("kind") != SEMANTIC_KIND:
            continue
        for entry in [*(watch.get("judgments") or []), *([watch["judgment"]] if watch.get("judgment") else [])]:
            if str(entry.get("at") or "") >= since:
                judgments.append(entry)
    routine = sum(1 for j in judgments if j.get("announcement_category") in ROUTINE)
    return {"days": days, "judgments": len(judgments), "routine": routine,
            "with_category": sum(1 for j in judgments if j.get("announcement_category"))}


def prescreen_agreement(data: Mapping[str, Any], *, days: int = 30, today: date | None = None) -> dict[str, int]:
    """近 N 天語意判定的「預篩 vs 互動」逐格數（盲點修法 §1 第 6 條；INV-5：先量測後放閘）：一致、預篩說觸及→判無關、
    預篩說無關→判觸及、預篩看不出、沒標旗。

    11-03 以前的判定沒記 verdict：只在現存標旗正是叫醒那一則（lead 相同）、而且標在判定之前時對回去，另計 `backfilled`。
    對不回去的算沒標旗——標旗會被下一次叫醒蓋掉，所以「沒標旗」不能讀成預篩漏跑。

    **9E.5 起主數只數沒看過預篩的判定**（`saw_prescreen` 為 False；判定佇列預設不印預篩結論）；9E.5 之前的判定（沒有那個鍵，
    判的人看得到提示）整組另列在 `legacy`，看過預篩的只計筆數（`saw_prescreen`）——兩種都不是獨立量測，不併進主數。"""
    since = ((today or _today()) - timedelta(days=days)).isoformat()
    keys = ("judged", "agreed", "said_touches_judged_no", "said_unrelated_judged_yes", "cannot_tell", "unflagged",
            "backfilled")
    counts, legacy = dict.fromkeys(keys, 0), dict.fromkeys(keys, 0)
    saw = 0
    versions = {"version_changed": 0, "version_unverified": 0}
    for watch in data["watches"]:
        if watch.get("kind") != SEMANTIC_KIND:
            continue
        flag = watch.get("semantic_flag") if isinstance(watch.get("semantic_flag"), Mapping) else {}
        for entry in [*(watch.get("judgments") or []), *([watch["judgment"]] if watch.get("judgment") else [])]:
            if str(entry.get("at") or "") < since:
                continue
            if entry.get("saw_prescreen") is True:
                saw += 1
                continue
            if issue := comparison_issue(entry, pair_flag(watch, entry.get("lead_id"))):
                versions[issue] += 1
                continue
            bucket = counts if entry.get("saw_prescreen") is False else legacy
            bucket["judged"] += 1
            verdict = entry.get("prescreen_verdict")
            if ("prescreen_verdict" not in entry and entry.get("lead_id") and flag.get("lead_id") == entry["lead_id"]
                    and str(flag.get("at") or "") <= str(entry.get("at") or "")):
                verdict = flag.get("verdict")
                bucket["backfilled"] += 1
            if verdict not in ("likely_touches", "likely_unrelated"):
                bucket["cannot_tell" if verdict == "cannot_tell" else "unflagged"] += 1
                continue
            said_touches, judged_yes = verdict == "likely_touches", entry.get("touches") == "yes"
            bucket["agreed" if said_touches == judged_yes
                   else "said_touches_judged_no" if said_touches else "said_unrelated_judged_yes"] += 1
    return {"days": days, **counts, **versions, "saw_prescreen": saw, "legacy": legacy}


#: #209 回補（Phase 9E Step 9E.5 第 5 點）：由回補開的那一次醒來記 `woken_by.reason`——心跳「今日醒」不數它（不是新事件）；
#: 哪幾份是回補排進來的記 `woken_by.backfill`＝{lead_id: 時刻}（每日上限與總數都照它數，不另立帳）。
BACKFILL_REASON = "backfill_209"


def _episodes(watch: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """這條等待的每一次醒來（現行 `woken_by` 與 `reactivations[].woken_by`）。"""
    out = [watch.get("woken_by"), *[(r.get("woken_by") if isinstance(r, Mapping) else None)
                                    for r in watch.get("reactivations") or []]]
    return [e for e in out if isinstance(e, Mapping)]


def recorded_leads(watch: Mapping[str, Any]) -> set[str]:
    """有紀錄的文件＝進過某一次醒來（叫醒它的那一則、`matched`、回補排進來的）、標過旗、或判過的。
    failure log #209 與 9E.4 基準的「有紀錄」同一量法，另加 9E.4 之後才有的 `matched` 與照配對存的標旗。"""
    out = set(judged_leads(watch))
    for woken in _episodes(watch):
        if woken.get("lead_id"):
            out.add(str(woken["lead_id"]))
        out |= {str(x) for x in woken.get("matched") or ()}
        out |= {str(x) for x in woken.get("backfill") or {}}
    flag_entry = watch.get("semantic_flag")
    if isinstance(flag_entry, Mapping) and flag_entry.get("lead_id"):
        out.add(str(flag_entry["lead_id"]))
    out |= {str(x) for x in watch.get("semantic_flags") or {}}
    return out


def unrecorded_leads(watch: Mapping[str, Any]) -> list[str]:
    """叫醒過（`consumed_leads`）卻沒有任何紀錄的文件——#209 吞掉的那幾份（9E.4 之後不會再長出新的）。"""
    recorded = recorded_leads(watch)
    return [str(lead) for lead in watch.get("consumed_leads") or () if str(lead) not in recorded]


def backfill_pending(data: Mapping[str, Any]) -> dict[str, list[str]]:
    """還沒回補的 #209 配對（lead_id → watch_id 清單）：**等待還開著（active／fired）的語意等待**底下沒有紀錄的那幾份。
    已結束的等待（consumed／expired）不回補（9E.5 第 5 點）。"""
    out: dict[str, list[str]] = {}
    for watch in data["watches"]:
        if watch.get("kind") != SEMANTIC_KIND or watch.get("status") not in ("active", "fired"):
            continue
        for lead in unrecorded_leads(watch):
            out.setdefault(lead, []).append(str(watch["watch_id"]))
    return out


def backfilled_on(data: Mapping[str, Any], day: date) -> set[str]:
    """那一天（排程時區的日期）回補叫醒過的文件——每日上限照它數；daily 與互動 session 的 `todo sync` 誰先跑都算同一天的額度。"""
    out: set[str] = set()
    for watch in data["watches"]:
        for woken in _episodes(watch):
            for lead, at in (woken.get("backfill") or {}).items():
                if _stamp_day(at) == day:
                    out.add(str(lead))
    return out


def backfill_209(data: dict[str, Any], leads: Mapping[str, Any], *, today: date | None = None,
                 limit: int | None = None, now: str | None = None) -> dict[str, Any]:
    """#209 歷史回補（Phase 9E Step 9E.5 第 5 點；`todo sync` 在 `check_watches` 之後呼叫）：把被吞掉的文件**排回判定**——
    和新配對走同一條路（醒著的等待＋待判的配對 → daily ⑩a–⑩c 預篩標旗 → 研究 session 一份一筆判、全部判完才回 active）。

    每天最多 `backfill_docs_per_day` 份文件（不是配對；一份文件常比中好幾條等待），照文件登記時間**新到舊**排（清庫存的順序，
    不是重要性）。還在等的那條（active）開一次新的醒來（`reason=backfill_209`，不算今日醒）；已經醒著的把那幾份併進這一次醒來。
    已結束的等待不回補；文件不在線索帳的不叫醒、計數（INV-3）。觸及仍只由研究 session 判——這裡不寫任何判定。"""
    from engine_b.announcement_category import lead_category
    from engine_b.entities import lead_entities

    day = today or _today()
    cap = int(load_config()["backfill_docs_per_day"] if limit is None else limit)
    pending = backfill_pending(data)
    missing = [lead for lead in pending if lead not in leads]
    done_today = backfilled_on(data, day)
    room = max(0, cap - len(done_today))
    order = sorted((lead for lead in pending if lead in leads),      # 登記時間＝first_seen（語意比對看的同一欄）
                   key=lambda lead: (str(leads[lead].get("first_seen") or ""), lead), reverse=True)
    picked = order[:room]
    by_id = {str(w["watch_id"]): w for w in data["watches"]}
    now, pairs, opened = now or _now(), 0, 0           # `now` 只給測試對齊 `today`；每日上限照這個時刻的日期數
    for lead_id in picked:
        lead = leads[lead_id]
        for watch_id in pending[lead_id]:
            watch = by_id[watch_id]
            if watch.get("status") == "active":
                woken: dict[str, Any] = {
                    "kind": SEMANTIC_KIND, "lead_id": lead_id,
                    "shared_entities": sorted(set(watch.get("entities") or ()) & lead_entities(lead)),
                    "at": now, "disproof_ref": watch.get("disproof_ref"), "matched": [lead_id],
                    "reason": BACKFILL_REASON, "backfill": {lead_id: now}}
                announcement = lead_category(lead)
                if announcement:
                    woken["announcement"] = announcement
                watch["status"] = "fired"
                watch["woken_by"] = woken
                opened += 1
            else:
                woken = dict(watch.get("woken_by") or {})
                woken["matched"] = [*episode_leads(watch), lead_id]
                woken["backfill"] = {**(woken.get("backfill") or {}), lead_id: now}
                watch["woken_by"] = woken
            pairs += 1
    left = {lead: ids for lead, ids in pending.items() if lead not in set(picked)}
    return {"limit": cap, "already_today": len(done_today), "docs": len(picked), "pairs": pairs, "opened": opened,
            "remaining_docs": len(left), "remaining_pairs": sum(len(ids) for ids in left.values()),
            "missing_docs": len(missing), "missing_pairs": sum(len(pending[lead]) for lead in missing)}


def backfill_tally(data: Mapping[str, Any]) -> dict[str, int]:
    """#209 回補到目前的總數（寫回 failure log #209 與 closeout 的那一行）：排回判定幾對、預篩說可能觸及幾對、判定觸及幾對。"""
    out = dict.fromkeys(("pairs", "flagged", "likely_touches", "likely_unrelated", "cannot_tell",
                         "judged", "touches", "closed_unjudged", "remaining_pairs"), 0)
    for watch in data["watches"]:
        backfilled = {str(lead) for woken in _episodes(watch) for lead in woken.get("backfill") or {}}
        if not backfilled:
            continue
        entries = [*(watch.get("judgments") or []), *(watch.get("wake_judgments") or []),
                   *([watch["judgment"]] if isinstance(watch.get("judgment"), Mapping) else [])]
        unjudged = {lead for leads in _closed_unjudged(watch).values() for lead in leads}
        for lead in backfilled:
            out["pairs"] += 1
            verdict = (pair_flag(watch, lead) or {}).get("verdict")
            if verdict in PRESCREEN_VERDICTS:
                out["flagged"] += 1
                out[verdict] += 1
            mine = [e for e in entries if isinstance(e, Mapping) and str(e.get("lead_id")) == lead]
            if mine:
                out["judged"] += 1
                out["touches"] += int(any(e.get("touches") == "yes" for e in mine))
            elif lead in unjudged:                  # 整條收掉、這一份沒逐份判（R2 B2、覆核 F1）：另數，不算已判
                out["closed_unjudged"] += 1
    out["remaining_pairs"] = sum(len(ids) for ids in backfill_pending(data).values())
    return out


def _closed_unjudged(watch: Mapping[str, Any]) -> dict[str, list[str]]:
    """整條收掉這條語意等待時、逐份記下的沒判文件，照收掉的路徑分：`narrative_ack`＝敘事改寫收尾
    （`narrative_watches._apply_ack`，2026-12-11 R2 B2）、`judge_touches`＝判一份觸及（`judge`，同日覆核 F1）。"""
    out: dict[str, list[str]] = {}
    closed = watch.get("closed")
    if isinstance(closed, Mapping) and closed.get("kind") == "narrative_ack" and closed.get("unjudged_leads"):
        out["narrative_ack"] = [str(lead) for lead in closed["unjudged_leads"]]
    judgment = watch.get("judgment")
    if isinstance(judgment, Mapping) and judgment.get("unjudged_leads"):
        out["judge_touches"] = [str(lead) for lead in judgment["unjudged_leads"]]
    return out


def closed_unjudged_counts(data: Mapping[str, Any]) -> dict[str, int]:
    """常駐計數（零 LLM）：整條收掉、比中卻沒逐份判的文件——幾條等待、幾份文件，另照路徑分（敘事收尾／判觸及）。
    #209 那一型往前的漏（INV-3：整條處置不是逐份判，要數得到；12-11 之前收掉的沒有逐份紀錄，不回推）。"""
    out = {"watches": 0, "docs": 0, "narrative_ack": 0, "judge_touches": 0}
    for watch in data["watches"]:
        rows = _closed_unjudged(watch)
        out["watches"] += int(bool(rows))
        for path, leads in rows.items():
            out["docs"] += len(leads)
            out[path] += len(leads)
    return out


def settle_shadow(data: Mapping[str, Any], *, settle: Mapping[str, Any] | None = None,
                  today: date | None = None) -> dict[str, Any]:
    """歸位影子的常駐計數（Phase 9E Step 9E.5 第 6 點；零 LLM）：第幾天、程式會歸位幾對（標旗的 `settle.would`）、其中幾對已有
    **沒看過預篩**的獨立判定、幾對被改判觸及（列等待編號）、看過預篩而不計的判定幾筆。只數影子起日之後標的旗與下的判定。"""
    settle = settle or load_config()["settle"]
    if settle.get("mode") != "shadow":
        return {"mode": settle.get("mode")}
    day = today or _today()
    start = date.fromisoformat(str(settle["shadow_from"]))
    total = int(settle["shadow_days"])
    out: dict[str, Any] = {"mode": "shadow", "day": (day - start).days + 1, "days": total,
                           "expired": (day - start).days + 1 > total, "would": 0, "independent": 0,
                           "overturned": [], "saw_prescreen": 0, "saw_population": 0,
                           "version_changed": 0, "version_unverified": 0}
    for watch in data["watches"]:
        entries = [e for e in [*(watch.get("judgments") or []), *(watch.get("wake_judgments") or []),
                               *([watch["judgment"]] if isinstance(watch.get("judgment"), Mapping) else [])]
                   if isinstance(e, Mapping)]
        seen = [e for e in entries if e.get("saw_prescreen") is True and (_stamp_day(e.get("at")) or start) >= start]
        out["saw_prescreen"] += len(seen)
        out["saw_population"] += sum(1 for e in seen if e.get("saw_prescreen_why") == WAKE_QUEUE_POPULATION)
        flags = dict(watch.get("semantic_flags") or {})
        legacy = watch.get("semantic_flag")
        if isinstance(legacy, Mapping) and legacy.get("lead_id") and legacy["lead_id"] not in flags:
            flags[legacy["lead_id"]] = legacy
        for lead, entry in flags.items():
            cell = entry.get("settle") if isinstance(entry, Mapping) else None
            if not isinstance(cell, Mapping) or not cell.get("would"):
                continue
            if (_stamp_day(entry.get("at")) or start) < start:
                continue
            out["would"] += 1
            blind = [e for e in entries if str(e.get("lead_id")) == str(lead) and e.get("saw_prescreen") is False]
            if blind:
                issue = next((v for e in blind if (v := comparison_issue(e, entry))), None)
                if issue:
                    out[issue] += 1
                    continue
                out["independent"] += 1
                if any(e.get("touches") == "yes" for e in blind):
                    out["overturned"].append(str(watch["watch_id"]))
    return out


def settle_shadow_line(data: Mapping[str, Any], *, settle: Mapping[str, Any] | None = None,
                       today: date | None = None, backfill_limit: int | None = None) -> str:
    """心跳段 3 與 `event_watch counters` 共用的那一行（一個 owner，L16）。期滿改印「歸位影子期滿，等你看」（INV-2：不自己續、不自己放行）。
    回補每天 0 份時寫「暫停」，不讓「剩 N 對」每天一樣、看不出是停著（2026-12-11 R2 之後先關回補）。"""
    s = settle_shadow(data, settle=settle, today=today)
    tally = backfill_tally(data)
    closed = closed_unjudged_counts(data)
    limit = int(load_config()["backfill_docs_per_day"] if backfill_limit is None else backfill_limit)
    backfill = ((f"｜#209 回補暫停（每天 0 份）、剩 {tally['remaining_pairs']} 對" if limit == 0
                 else f"｜#209 回補剩 {tally['remaining_pairs']} 對")
                + f"（已排回判定 {tally['pairs']} 對：預篩說可能觸及 {tally['likely_touches']}、已判 {tally['judged']}、"
                f"判觸及 {tally['touches']}、整條收掉沒逐份判 {tally['closed_unjudged']}）"
                + f"｜整條收掉沒逐份判 {closed['docs']} 份（{closed['watches']} 條；"
                f"敘事收尾 {closed['narrative_ack']}、判觸及 {closed['judge_touches']}）")
    if s.get("mode") != "shadow":
        return f"歸位影子：沒開（settle.mode={s.get('mode')}）" + backfill
    head = (f"**歸位影子期滿（第 {s['day']} 天／{s['days']}），等你看**" if s["expired"]
            else f"歸位影子第 {s['day']} 天／{s['days']}" if s["day"] >= 1
            else f"歸位影子還沒開始（{-s['day'] + 1} 天後）")
    overturned = s["overturned"]
    return (f"{head}｜程式會歸位 {s['would']} 對、其中已有獨立判定 {s['independent']} 對"
            f"｜改判觸及 {len(overturned)} 對" + (f"〔{'、'.join(overturned)}〕" if overturned else "")
            + f"｜看過預篩不計 {s['saw_prescreen']} 筆（其中叫醒類 {s['saw_population']}：佇列本身就透露）"
            + f"｜原件換版 {s['version_changed']}、版本未核 {s['version_unverified']} 對不計" + backfill)


def primary_coverage() -> frozenset[str]:
    """有一手來源會產出 lead 的實體（ticker 與 co:*）：宣告 primary 的 feed 公司、EDGAR 監看清單、
    MOPS 監看清單。語意 watch 的實體若全不在這裡＝**登記了但叫不醒**（只剩到期或互動查詢能救）。"""
    from engine_b import routine_config
    from identity.registry import get_registry

    registry = get_registry()
    config = json.loads((Path(__file__).resolve().parent.parent / "crons" / "harvest_config.json")
                        .read_text(encoding="utf-8"))
    out: set[str] = set()
    for feed in config.get("feeds") or []:
        if feed.get("source_class") == "primary" and feed.get("company_id"):
            out.add(str(feed["company_id"]))
    tickers: set[str] = set()
    watch = config.get("edgar_watch") or {}
    if watch:
        # 與 harvest 同一個定義（推導讀不到只縮小涵蓋面，手動清單仍是下限）；2026-11-07 起含現行敘事的美股（#133）
        tickers |= set(routine_config.edgar_watch_scope(watch)[0])
    mops = config.get("mops_watch") or {}
    if mops:
        taiwan = frozenset(t for company in registry.companies
                           for t in [str(getattr(company, "research_ticker", "") or "")]
                           if t.upper().endswith((".TW", ".TWO")))
        tickers |= set(routine_config.mops_watch_tickers(mops, registry_tickers=taiwan))
    for ticker in tickers:
        out.add(ticker)
        company = registry.company_id_for_ticker(ticker)
        if company:
            out.add(company)
    return frozenset(out)


def is_reachable(watch: Mapping[str, Any], coverage: frozenset[str]) -> bool:
    return bool(set(watch.get("entities") or ()) & coverage)


# ---------------------------------------------------------------------------
# 存原文節錄時列叫不醒的語意等待（failure log #138 第 2 次；2026-12-03 使用者「開發項直接做掉」）
# ---------------------------------------------------------------------------
# 互動 session 讀到、存進 library/raw 的一手，沒有一步把它送進語意判定：那一家沒有一手 producer 時，心跳永遠看不到這份文件，
# 等待只剩到期重問（11-09 存的日東紡質疑應答碰到 ew_0420 的條件，watch 掛到 12-03 才由轉述撞到）。這裡只印、不寫、不擋：
# 讓存檔的 session 當場讀條件。

def _norm_key(text: str) -> str:
    return re.sub(r"[^0-9a-z]", "", str(text or "").lower())


def raw_name_keys(registry: Any) -> dict[str, frozenset[str]]:
    """檔名的一段 → company_id。只收名冊寫明的寫法：研究代號與交易代號去掉交易所後綴、ASCII 名字別名去掉空白與標點、
    company_id 的 slug。**不猜**：名字別名的第一個字不收——「power」「taiwan」一字對到好幾家，「mitsui」名冊只有一家、
    檔名卻可能是另一家三井（INV-1）。"""
    keys: dict[str, set[str]] = {}
    for company in registry.companies:
        forms = [str(t).split(".")[0] for t in (company.research_ticker, *(company.aliases or ())) if t]
        forms += [str(n) for n in company.name_aliases or () if str(n).isascii() and len(_norm_key(n)) >= 3]
        forms.append(company.company_id.split(":", 1)[-1])
        for form in forms:
            if _norm_key(form):
                keys.setdefault(_norm_key(form), set()).add(company.company_id)
    return {k: frozenset(v) for k, v in keys.items()}


def raw_entities(name: str, keys: Mapping[str, frozenset[str]]) -> dict[str, str]:
    """檔名 → {company_id: 對到的那一段}。看第一、二段起算的一到三段（`mops_3131_…`、`edinet_3110_…` 的第一段是來源；
    `nitto_boseki_…` 的公司名跨兩段）。"""
    tokens = [t for t in re.split(r"[_\-.\s]+", Path(name).stem.lower()) if t]
    out: dict[str, str] = {}
    for start in (0, 1):
        for size in (1, 2, 3):
            part = tokens[start:start + size]
            if len(part) == size:
                for company_id in sorted(keys.get(_norm_key("".join(part)), ())):
                    out.setdefault(company_id, "_".join(part))
    return out


def _schedule_day(stamp: Any) -> date | None:
    try:
        moment = datetime.fromisoformat(str(stamp or ""))
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(_local_timezone()).date()


def watching_on(watch: Mapping[str, Any], day: date | None = None) -> bool:
    """在盯嗎。沒給 `day`＝現在（active／fired）；給了＝重放那一天（排程時區）：建立日 ≤ day，且收掉（`closed.at`、判定
    `judgment.at`、到期 `expired_at`）在 day 之後或還沒收。⚠ 重放只看建立與收掉兩個時戳——中間醒過、續等過不留時戳，
    數的是「那天登記在案、還沒收掉」；沒有收掉時戳的終局不算在盯（不猜）。"""
    if day is None:
        return watch.get("status") in ("active", "fired")
    created = _schedule_day(watch.get("created_at"))
    if created is None or created > day:
        return False
    end = ((watch.get("closed") or {}).get("at") or (watch.get("judgment") or {}).get("at") or watch.get("expired_at"))
    if end:
        ended = _schedule_day(end)
        return ended is not None and ended > day
    return watch.get("status") in ("active", "fired")


def raw_waits(paths: Iterable[str], data: Mapping[str, Any], *, registry: Any, coverage: frozenset[str],
              day: date | None = None, entities: Iterable[str] = (), include_covered: bool = False) -> list[dict[str, Any]]:
    """每份節錄：檔名對到哪幾家；對到的那一家**沒有一手 producer**（不在 `primary_coverage()`）時，列它在盯的語意等待——
    心跳看不到這份文件，條件碰到了只有存檔的人讀得到。有 producer 的只回條數（交給心跳比對）；`include_covered` 也列——
    心跳只抓重訊與申報，互動存的年報電子書、法說簡報它一樣看不到。
    判的是「這一家」有沒有 producer，不是「這條 watch」：玻纖布層的條件掛日東紡也掛南亞塑膠，南亞有 MOPS，
    `is_reachable` 判叫得醒，日東紡的文件照樣不會被心跳看到。
    `entities`：手動指定（co:* 或代號；檔名對不到時用），不在名冊的照實回在 `unknown`。重放（`day`）用的是今天的涵蓋面。"""
    keys = raw_name_keys(registry)
    manual: dict[str, str] = {}
    unknown: list[str] = []
    for entity in entities:
        company_id = entity if registry.has_company(entity) else registry.company_id_for_ticker(entity)
        if company_id:
            manual[company_id] = "--entity"
        else:
            unknown.append(entity)
    semantic = [w for w in data["watches"] if w.get("kind") == SEMANTIC_KIND and watching_on(w, day)]
    out = []
    for raw in paths:
        hits = {**raw_entities(str(raw), keys), **manual}
        rows = []
        for company_id, matched_by in sorted(hits.items()):
            ticker = registry.research_ticker(company_id)
            forms = {company_id, *([ticker] if ticker else [])}
            waits = [w for w in semantic if forms & set(w.get("entities") or ())]
            covered = bool(forms & coverage)
            rows.append({"company_id": company_id, "ticker": ticker, "matched_by": matched_by, "covered": covered,
                         "watching": len(waits),
                         "unreachable": [] if covered and not include_covered else [
                             {k: w.get(k) for k in ("watch_id", "condition", "source_ref", "expires", "check_frequency",
                                                    "action_48h", "status")} for w in waits]})
        out.append({"file": Path(str(raw)).name, "entities": rows, "unknown": unknown,
                    "tokens": [t for t in re.split(r"[_\-.\s]+", Path(str(raw)).stem.lower()) if t][:2]})
    return out


def render_raw_waits(rows: Iterable[Mapping[str, Any]]) -> list[str]:
    lines: list[str] = []
    for row in rows:
        lines.append(f"{row['file']}")
        if not row["entities"]:
            lines.append(f"  檔名對不到名冊（前兩段：{'、'.join(row['tokens']) or '—'}）——要列等待用 `--entity <co:* 或代號>` 指定；"
                         "新節錄的檔名第一段寫代號或名冊 slug（`3131_…`、`nitto_boseki_…`），來源前綴放第一段也行（`mops_3131_…`）")
        for e in row["entities"]:
            who = f"{e['company_id']}（{e['ticker'] or '沒有代號'}；檔名「{e['matched_by']}」）"
            if e["covered"] and not e["unreachable"]:
                lines.append(f"  {who}：有一手 producer——它的 {e['watching']} 條語意等待交給心跳比對它抓到的重訊與申報"
                             "（這份若是年報電子書、法說簡報這類心跳不抓的，加 `--all` 列條件）")
                continue
            if e["covered"]:
                lines.append(f"  {who}：有一手 producer，但心跳只抓重訊與申報——它在盯的語意等待 {len(e['unreachable'])} 條：")
            else:
                lines.append(f"  {who}：**沒有一手 producer**——心跳看不到這份文件；它在盯的語意等待 {len(e['unreachable'])} 條"
                             + ("，條件碰到了只有你現在讀得到：" if e["unreachable"] else ""))
            for w in e["unreachable"]:
                lines.append(f"  - {w['watch_id']}｜到期 {w['expires']}｜{w['source_ref']}")
                lines.append(f"    條件：{w['condition']}")
                if w.get("action_48h"):
                    lines.append(f"    碰到了就做：{w['action_48h']}")
        for e in row["unknown"]:
            lines.append(f"  --entity {e}：不在名冊（INV-1：不從名字猜）")
    lines.append("只印、不寫：碰到的照「碰到了就做」那一欄（換版讀圖／層說明／敘事會收掉舊條件）；"
                 "`judge` 只收醒著的 watch，這裡判了記不上 watch（#138 非阻斷債務）")
    return lines


def watch_detail(watch: Mapping[str, Any]) -> str:
    """一句話說出「這個 watch 在等什麼」。

    ⚠ 這裡是 WATCH_KINDS 的平行消費端（L16）：新增 kind 必須同步補一行，
    否則 2026-09-02 的事故重演——[321] 併入 `related_entity_signal` 後這裡沒跟上，
    daily 的 sweep 整批 KeyError、38 筆 watch 一輪 0 檢查。用 .get 兜底讓
    單一未知 kind 只影響自己那一行，不再炸掉整份輸出。
    """
    return {
        "date": f"until {watch.get('until')}",
        "entity_filing_signal": f"等 {','.join(watch.get('entities') or [])} 的一手文件",
        "fact_verification": f"對照 {watch.get('fact', '')[:50]}",
        "related_entity_signal": f"等 {','.join(watch.get('entities') or [])} 的新動靜",
        "semantic_condition": (f"條件「{str(watch.get('condition') or '')[:40]}…」"
                               f"（{watch.get('source_ref')}；比對 {','.join(watch.get('entities') or [])} 的一手文件）"),
    }.get(watch["kind"], "（未知 kind——render 端缺條目，請補 watch_detail）")


def wake_target(watch: Mapping[str, Any]) -> dict[str, Any]:
    """這個 watch 觸發時會喚醒誰。三種去處，混在一起就看不出比例。"""

    if watch.get("wake_pq2"):
        return {"kind": "pq2", "ref": watch["wake_pq2"], "label": f"pq2 [{watch['wake_pq2']}]"}
    if watch.get("wake_lead"):
        return {"kind": "lead", "ref": watch["wake_lead"], "label": f"lead {watch['wake_lead']}"}
    if watch.get("disproof_ref") and is_confirm(watch):
        # 加碼條件（Phase 7 Step 7.0d）：判定 yes＝「結構確認了」——提醒，不是買進訊號；進 narrative_rewrite
        return {"kind": "confirm", "ref": watch["disproof_ref"],
                "label": f"加碼條件 {watch['disproof_ref']}（互動判定；觸及只提醒，不是買進訊號）"}
    if watch.get("disproof_ref"):
        return {"kind": "disproof", "ref": watch["disproof_ref"],
                "label": f"反證 {watch['disproof_ref']}（互動判定）"}
    if watch.get("wake_reading"):
        return {"kind": "reading", "ref": watch["wake_reading"],
                "label": f"讀圖 {watch['wake_reading']}（醒來＝列進該重讀，不自動重讀）"}
    if watch.get("wake_brief"):
        return {"kind": "brief", "ref": watch["wake_brief"],
                "label": f"敘事 {watch['wake_brief']}（醒來或到期＝列進該重寫，不自動重寫）"}
    if watch.get("hypothesis_ref"):
        return {"kind": "hypothesis", "ref": watch.get("hypothesis_ref"),
                "label": f"假設 {watch.get('hypothesis_ref')}"}
    # ⚠ 沒有任何喚醒目標的 watch 以前會被預設成「假設」（§14 已知陷阱）——現在照實說。
    return {"kind": "unknown", "ref": None, "label": "（沒有喚醒目標——add_watch 應已拒收）"}


def _render_watch(watch: Mapping[str, Any]) -> str:
    kind = watch["kind"]
    detail = watch_detail(watch)
    poll = "｜可輪詢" if (watch.get("poll") or {}).get("eligible") else ""
    target = wake_target(watch)["label"]
    return (
        f"  {watch['watch_id']} [{watch['status']}] {kind}：{detail}"
        f" → 喚醒 {target}{poll}（expires {watch['expires']}）"
    )


def _leads_store() -> dict[str, Any]:
    from engine_b.leads import load as load_leads

    try:
        return load_leads()["leads"]
    except Exception:  # noqa: BLE001 — 讀不到 lead 帳就只認這一次醒來已記下的文件
        return {}


def _prescreen_text(flagged: Mapping[str, Any] | None) -> str:
    """`--show-prescreen` 才印的那一段（9E.5）。預設不印：判定要獨立才算數（plan §0 第 9 條）。"""
    if not flagged:
        return "預篩：還沒標"
    return (f"預篩（看過就記成看過、量測不計）：{flagged.get('verdict')}"
            + (f"｜{flagged.get('note')}" if flagged.get("note") else "")
            + (f"｜引文：{flagged.get('quote')}" if flagged.get("quote") else ""))


def _document_hint(lead_id, lead):
    """提供現行正文位置，不透露預篩狀態。已補文但尚未更新存檔時不能指向舊文。"""
    from engine_b import semantic_prescreen as sp

    path = sp.TEXT_DIR / f"{lead_id}.txt"
    if not path.is_file():
        return None
    if sp.inline_body(lead) is not None and sp.cached_text(lead_id, lead, text_dir=sp.TEXT_DIR) is None:
        return f"收件已更新，請讀 {lead_id} 的現行原文或來源網址"
    return str(path)


def _print_other_docs(watch: Mapping[str, Any], leads_store: Mapping[str, Any], command: str,
                      shown: list[str] | None = None) -> None:
    """佇列裡一條等待底下：現在輪到的那一份以外，這一次醒來還沒判的文件＋醒著之後才到、此刻比得到的（9E.4；
    一份文件一筆判定，`--lead` 指定判哪一份；判完不需要再跑一次同步才看得到下一份）。只有一份文件時什麼都不印。
    `shown` 不是 None＝`--show-prescreen`：印每一份的預篩結論，並把印過的 lead 收進 `shown`（呼叫端記成看過）。"""
    now_lead = current_lead(watch)
    others = [lead for lead in pending_leads(watch) if lead != now_lead]
    fresh = [lead for lead, _sh in fresh_matches(watch, leads_store)] if leads_store else []
    if not others and not fresh:
        return
    print(f"    這一次醒來還有 {len(others)} 份沒判" + (f"、醒著之後才到 {len(fresh)} 份" if fresh else "")
          + f"（一份一筆：{command} {watch['watch_id']} --lead <lead_id> …）：")
    for lead_id in [*others, *fresh]:
        lead = leads_store.get(lead_id) or {}
        text_path = _document_hint(lead_id, lead)
        prescreen = ""
        if shown is not None:
            prescreen = "｜" + _prescreen_text(pair_flag(watch, lead_id))
            shown.append(lead_id)
        print(f"      {lead_id}" + ("（醒著之後才到）" if lead_id in fresh else "")
              + f"｜{str(lead.get('title') or '')[:80]}｜{lead.get('url')}" + prescreen
              + (f"｜全文 {text_path}" if text_path else ""))


def _save_shown(data: dict[str, Any], shown: Mapping[str, list[str]] | None) -> None:
    """佇列 `--show-prescreen` 印過的配對記成看過（`mark_prescreen_shown`）後存檔；預設（不印）什麼都不寫——佇列照舊唯讀。"""
    if not shown:
        return
    by_id = {str(w["watch_id"]): w for w in data["watches"]}
    new = sum(len(mark_prescreen_shown(by_id[wid], leads)) for wid, leads in shown.items() if wid in by_id)
    if new:
        save_watches(data)
    print(f"（印了預篩結論：{new} 對新記成「看過預篩」——之後判這幾對，判定紀錄記看過、不計入量測）", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Event Watch registry")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    sub.add_parser("counters", help="常駐計數器（含語意型叫不醒數；會讀 harvest 設定算一手涵蓋面）")
    reg = sub.add_parser(
        "register-disproof",
        help="登記一條 thesis／讀圖的反證或確認條件（semantic_condition；原文逐字、L7 三件套必填）",
    )
    reg.add_argument("--condition", required=True, help="原文逐字（≥20 字）")
    reg.add_argument("--entities", required=True, help="逗號分隔；至少一個 registry 解析得到的 co:*")
    reg.add_argument("--source-ref", required=True, help="thesis:<memo 路徑>#<n> 或 reading:<reading_id>#<n>")
    reg.add_argument("--quote-locator", default="", help="原文在哪一節")
    reg.add_argument("--check-frequency", required=True)
    reg.add_argument("--action-48h", required=True)
    reg.add_argument("--expires", required=True)
    reg.add_argument("--node", default="")
    reg.add_argument("--note", default="")
    sq = sub.add_parser("semantic-queue",
                        help="列醒來待檢的語意 watch（照醒來時間）；預設不印預篩結論（9E.5：判定要獨立才算數）")
    sq.add_argument("--show-prescreen", action="store_true",
                    help="印預篩結論——印過的那幾對之後的判定記成「看過預篩」、不計入量測")
    rw = sub.add_parser("raw-waits", help="存了 library/raw 節錄之後跑：檔名對到的那一家沒有一手 producer 時，"
                                          "列它在盯的語意等待（只印、不寫；failure log #138）")
    rw.add_argument("paths", nargs="+")
    rw.add_argument("--entity", action="append", default=[], help="檔名對不到時手動指定（co:* 或代號，可重複）")
    rw.add_argument("--as-of", default="", help="重放那一天（YYYY-MM-DD）：當天登記在案、還沒收掉的等待")
    rw.add_argument("--all", action="store_true", help="有一手 producer 的那一家也列（心跳只抓重訊與申報，年報電子書、法說簡報它看不到）")
    rw.add_argument("--format", choices=("text", "json"), default="text")
    judgment_usage = "%(prog)s watch_id [watch_id ...] --lead LEAD_ID --touches {yes,no} --note NOTE [--quote QUOTE]"
    jud = sub.add_parser("judge", usage=judgment_usage, help="互動 session 判定：觸及（consume＋judgment）或無關（reactivate）；"
                                       "可一次給一組（同一則重訊叫醒的同一類，佇列已分好組）")
    jud.add_argument("watch_id", nargs="+")
    jud.add_argument("--touches", required=True, choices=("yes", "no"))
    jud.add_argument("--note", required=True)
    jud.add_argument("--quote", default="", help="文件逐字（--touches yes 時必填）")
    jud.add_argument("--lead", dest="documents", metavar="LEAD_ID", action="append", help="必填，指定一份讀過的文件")
    wq = sub.add_parser("wake-queue",
                        help="列擋下待確認的追源／讀圖叫醒（#96），照觸發文件分組（一份文件判一次）；預設不印預篩結論（9E.5）")
    wq.add_argument("--show-prescreen", action="store_true",
                    help="印預篩結論——印過的那幾對之後的判定記成「看過預篩」、不計入量測")
    wjud = sub.add_parser("wake-judge", usage=judgment_usage, help="互動判定擋下的叫醒：觸及（放行給原 consumer）或無關（回 active 續等）；"
                                             "可一次給一組（同一份文件叫醒的）")
    wjud.add_argument("watch_id", nargs="+")
    wjud.add_argument("--touches", required=True, choices=("yes", "no"))
    wjud.add_argument("--note", required=True)
    wjud.add_argument("--quote", default="", help="文件逐字（--touches yes 時必填）")
    wjud.add_argument("--lead", dest="documents", metavar="LEAD_ID", action="append", help="必填，指定一份讀過的文件")
    flg = sub.add_parser("flag", help="預篩標旗（只寫 semantic_flag、不改狀態；由 prescreen-apply 呼叫）")
    flg.add_argument("watch_id")
    flg.add_argument("--lead", required=True)
    flg.add_argument("--verdict", required=True, choices=PRESCREEN_VERDICTS)
    flg.add_argument("--quote", default="")
    flg.add_argument("--session-id", default="")
    prep = sub.add_parser("prescreen-prepare",
                          help="daily ⑩a：列待預篩的配對（醒來的語意等待、擋下的叫醒）、以程式抓全文、寫預篩批次"
                               "（9E.4 起沒有份數上限；每日硬上限是 ⑩b 的時限）")
    prep.add_argument("--run-id", required=True)
    prep.add_argument("--out", required=True)
    papp = sub.add_parser("prescreen-apply",
                          help="daily ⑩c：驗證 LLM 的標旗提議（引文必須是原文逐字）後只寫 semantic_flag")
    papp.add_argument("--file", required=True)
    papp.add_argument("--batch", required=True)
    papp.add_argument("--run-id", required=True)
    consume = sub.add_parser("consume", help="假設對照完成後收掉 fired watch")
    consume.add_argument("watch_id")
    react = sub.add_parser(
        "reactivate",
        help="對照後判定觸發 lead 與等待條件無關 → 回 active 繼續等（不是 consume）",
    )
    react.add_argument("watch_id")
    react.add_argument("--note", default="", help="為什麼判定無關——稽核留在 watch 上")
    sweep = sub.add_parser("sweep", help="列出本輪 T2 該查的 watch（agent 拿去 WebSearch）")
    sweep.add_argument("--mark-checked", action="store_true")
    add = sub.add_parser("add")
    add.add_argument("--kind", required=True, choices=sorted(WATCH_KINDS))
    add.add_argument("--wake-pq2", type=int)
    add.add_argument("--expires", required=True)
    add.add_argument("--until")
    add.add_argument("--entities", default="")
    add.add_argument("--fact", default="")
    add.add_argument("--fact-check-ref", default="")
    add.add_argument("--wake-hypothesis", default="", help="假設 id（三個 wake 目標擇一）")
    add.add_argument(
        "--wake-lead", default="",
        help="追源線索 id（三個 wake 目標擇一）；一般由 park 自動建立，手動用於補漏",
    )
    add.add_argument(
        "--wake-brief", default="",
        help="co:*——敘事宣告「缺 X」時在等的事（kind 限 date／entity_filing_signal／"
             "related_entity_signal；醒來或到期進 narrative_rewrite，Phase 3 Step 3.4）")
    add.add_argument("--poll", action="store_true")
    add.add_argument("--query-hint", default="")
    add.add_argument("--note", default="")
    args = parser.parse_args(argv)

    data = load_watches()
    if args.cmd in ("judge", "wake-judge"):
        requested = set(args.watch_id)
        if len(requested) != len(args.watch_id):
            print("✗ 等待編號重複，整組不寫", file=sys.stderr)
            return 2
        # 不能由當前佇列猜讀過哪一份。已顯示的後到文件可能尚未併進本次喚醒。
        if len(args.documents or []) != 1 or not args.documents[0].strip():
            print("✗ 請依讀過的原件分組，每次只指定一個 --lead <lead_id>，整組不寫", file=sys.stderr)
            return 2
        args.lead = args.documents[0]
    if args.cmd == "list":
        for watch in data["watches"]:
            print(_render_watch(watch))
        print(json.dumps(counters(data), ensure_ascii=False))
        return 0
    if args.cmd == "consume":
        consume_fired(data, args.watch_id)
        save_watches(data)
        print(f"✓ 已收 {args.watch_id}")
        return 0
    if args.cmd == "reactivate":
        reactivate(data, args.watch_id, note=args.note or None)
        save_watches(data)
        print(f"✓ {args.watch_id} 回 active 繼續等（觸發 lead 已在 consumed_leads，不會再叫醒）")
        return 0
    if args.cmd == "counters":
        try:
            coverage: frozenset[str] | None = primary_coverage()
        except Exception as exc:  # noqa: BLE001 — 涵蓋面算不出來就照實說，不當成 0
            print(f"（一手涵蓋面算不出來：{type(exc).__name__}: {exc}——semantic_unreachable 記 null）")
            coverage = None
        print(json.dumps(counters(data, coverage=coverage), ensure_ascii=False))
        share = routine_judgment_share(data)
        print(f"近 {share['days']} 天語意判定 {share['judgments']} 筆｜帶重訊類別 {share['with_category']}｜"
              f"其中例行類別（注意交易、法說會、內線澄清）{share['routine']} 筆"
              "（批次二 E2：量兩週再談要不要不叫醒這三類，INV-5）")
        wake = wake_screen_counts(data)
        print(f"叫醒擋下待確認：還沒預篩 {wake['held_unscreened']}、預篩標無關 {wake['held_unrelated']}｜"
              f"近 {wake['days']} 天互動判定 {wake['judged']} 筆（判無關 {wake['judged_unrelated']}）｜"
              f"沒看過預篩的 {wake['blind']} 筆裡預篩標無關的：判定一致 {wake['prescreen_unrelated_agreed']}、"
              f"擋錯 {wake['prescreen_unrelated_wrong']}｜看過預篩不計 {wake['saw_prescreen']}｜"
              f"另列 9E.5 之前（看得到提示）{wake['legacy']} 筆：一致 {wake['legacy_unrelated_agreed']}、"
              f"擋錯 {wake['legacy_unrelated_wrong']}（#96；INV-5）")
        agree = prescreen_agreement(data)
        wrong = agree["said_touches_judged_no"] + agree["said_unrelated_judged_yes"]
        old = agree["legacy"]
        print(f"預篩 vs 互動（近 {agree['days']} 天、沒看過預篩的語意判定 {agree['judged']} 筆）：一致 {agree['agreed']}｜"
              + (f"**不一致 {wrong}**" if wrong else "不一致 0")
              + f"（預篩說可能觸及→判無關 {agree['said_touches_judged_no']}、"
              f"預篩說無關→判觸及 {agree['said_unrelated_judged_yes']}）｜預篩看不出 {agree['cannot_tell']}｜"
              f"沒標旗 {agree['unflagged']}｜看過預篩不計 {agree['saw_prescreen']}"
              f"｜原件換版 {agree['version_changed']}、版本未核 {agree['version_unverified']} 筆不計"
              f"｜另列 9E.5 之前（看得到提示，不是獨立量測）{old['judged']} 筆：一致 {old['agreed']}、"
              f"不一致 {old['said_touches_judged_no'] + old['said_unrelated_judged_yes']}"
              f"（其中 {old['backfilled']} 筆是 11-03 前的判定、從現存標旗對回去的）")
        print(settle_shadow_line(data))
        return 0
    if args.cmd == "raw-waits":
        from identity.registry import get_registry

        try:
            coverage_now = primary_coverage()
        except Exception as exc:  # noqa: BLE001 — 分不出叫得醒、叫不醒就不印，不當成全都叫不醒
            print(f"✗ 一手涵蓋面算不出來（{type(exc).__name__}: {exc}）——分不出哪一家有 producer，不印清單", file=sys.stderr)
            return 2
        rows = raw_waits(args.paths, data, registry=get_registry(), coverage=coverage_now,
                         day=date.fromisoformat(args.as_of) if args.as_of else None, entities=args.entity,
                         include_covered=args.all)
        print(json.dumps(rows, ensure_ascii=False, indent=2) if args.format == "json"
              else "\n".join(render_raw_waits(rows)))
        return 0
    if args.cmd == "wake-queue":
        from engine_b.leads import load as load_leads

        try:
            leads_store = load_leads()["leads"]
        except Exception:  # noqa: BLE001
            leads_store = {}
        held = [w for w in data["watches"] if wake_screen(w) in WAKE_HELD_STATES]
        if not held:
            print("（沒有擋下待確認的追源／讀圖叫醒）")
        # 9E.5：預設不印預篩結論，也不印「有沒有標過」——擋在這裡的若標過就一定是「無關」，印出有沒有標等於印出結論
        shown: dict[str, list[str]] | None = {} if args.show_prescreen else None
        groups: dict[str, list[Mapping[str, Any]]] = {}
        for watch in sorted(held, key=lambda w: str((w.get("woken_by") or {}).get("at") or "")):
            # 9E.4：照「現在輪到的那一份」分組（叫醒它的那一則判完後輪到同一刻比中的下一份）
            groups.setdefault(str(current_lead(watch)), []).append(watch)
        for trigger_id, members in groups.items():
            lead = leads_store.get(trigger_id) or {}
            print(f"【一份文件】{lead.get('title') or trigger_id}｜{lead.get('url')}｜form {lead.get('form_type') or '—'}"
                  f"｜叫醒 {len(members)} 條")
            text_path = _document_hint(trigger_id, lead)
            print(f"  全文：{text_path or '（還沒抓；daily ⑩a 會抓，或自己讀網址）'}")
            for watch in members:
                if watch.get("wake_lead"):
                    parked = leads_store.get(str(watch["wake_lead"])) or {}
                    waits = str((parked.get("refs") or {}).get("trace_next_trigger") or "").strip()
                    target = f"追源 {watch['wake_lead']}（{str(parked.get('title') or '')[:60]}）在等：{waits[:200] or '（停放時沒寫）'}"
                else:
                    target = f"讀圖 {watch.get('wake_reading')} 在等需求側客戶寫到這一層"
                print(f"  {watch['watch_id']}｜{target}")
                mine = None
                if shown is not None:
                    mine = shown.setdefault(str(watch["watch_id"]), [])
                    print(f"    {_prescreen_text(flag_for_current(watch))}")
                    mine.append(str(current_lead(watch)))
                _print_other_docs(watch, leads_store, "wake-judge", mine)
            ids = " ".join(str(w["watch_id"]) for w in members)
            print(f"  {'一組判定' if len(members) > 1 else '判定'}：python -m engine_b.event_watch wake-judge {ids} --lead {trigger_id} "
                  f"--touches yes|no --note \"…\" [--quote \"文件逐字\"]（照全文判；預篩結論不印——判定要獨立才算數）"
                  + ("（有一條觸及就拆開單獨判）" if len(members) > 1 else ""))
        _save_shown(data, shown)
        return 0
    if args.cmd == "wake-judge":
        # 一組一次判：先全部驗過再寫——一筆不合法就整組不寫（同 judge）
        leads_for_lead = _leads_store()
        for watch_id in args.watch_id:
            target = next((w for w in data["watches"] if w["watch_id"] == watch_id), None)
            if target is None or wake_screen(target) not in WAKE_HELD_STATES:
                print(f"✗ {watch_id} 不是擋下待確認的叫醒——整組不寫", file=sys.stderr)
                return 2
            problem = judge_target_error(target, args.lead, leads_for_lead)
            if problem:
                print(f"✗ {problem}——整組不寫", file=sys.stderr)
                return 2
        if args.touches == "yes" and not args.quote.strip():
            print("✗ 判定觸及必須附 --quote（文件逐字）——整組不寫", file=sys.stderr)
            return 2
        for watch_id in args.watch_id:
            judgment = judge_wake(data, watch_id, touches=args.touches == "yes", note=args.note,
                                  quote=args.quote or None, lead_id=args.lead, leads=leads_for_lead)
            watch = next(w for w in data["watches"] if w["watch_id"] == watch_id)
            print(f"✓ {watch_id} " + ("判定觸及，放行（追源由 consume-fired 排回 pq1；讀圖列進該重讀）"
                                      if args.touches == "yes" else
                                      "判定無關，回 active 續等（lead 照舊停放）" if watch.get("status") == "active" else
                                      f"判定 {judgment['lead_id']} 無關；這一次醒來還有 {len(pending_leads(watch))} 份沒判，照舊擋著"))
        save_watches(data)
        return 0
    if args.cmd == "register-disproof":
        # 去重（R2-b 第三輪 NB3-9）：同一來源、同一條件已有還在處理中的 watch 就拒收——否則同一份 lead 叫醒兩次、複查兩筆一起續盯
        from engine_b import disproof as _dp

        source = str(args.source_ref).split("#", 1)[0]
        dup = next((w for w in data["watches"] if w.get("kind") == SEMANTIC_KIND and _dp._live(w)
                    and str(w.get("source_ref") or "").split("#", 1)[0] == source
                    and _dp.normalize(w.get("condition")) == _dp.normalize(args.condition)), None)
        if dup is not None:
            print(f"✗ 同一來源已有這個條件的等待：{dup['watch_id']}（{dup.get('status')}）——不重複登記", file=sys.stderr)
            return 2
        watch = add_watch(
            data, kind=SEMANTIC_KIND, disproof_ref=args.source_ref, expires=args.expires,
            entities=[e for e in args.entities.split(",") if e.strip()], condition=args.condition,
            source_ref=args.source_ref, quote_locator=args.quote_locator,
            check_frequency=args.check_frequency, action_48h=args.action_48h, node=args.node,
            note=args.note,
        )
        save_watches(data)
        print(f"✓ 已登記 {watch['watch_id']} ← {args.source_ref}")
        return 0
    if args.cmd == "semantic-queue":
        from engine_b.impact import pending_owners
        from engine_b.leads import load as load_leads

        try:
            leads_store = load_leads()["leads"]
        except Exception:  # noqa: BLE001
            leads_store = {}
        pending = [w for w in data["watches"] if w.get("kind") == SEMANTIC_KIND and w.get("status") == "fired"]
        pending.sort(key=lambda w: str((w.get("woken_by") or {}).get("at") or ""))
        if not pending:
            print("（沒有醒來待檢的語意 watch）")
        owners = pending_owners(pending)
        shown = {} if args.show_prescreen else None
        for group in semantic_queue_groups(pending, leads_store):
            if group["announcement"]:
                a = group["announcement"]
                from engine_b.announcement_category import CATEGORIES

                print(f"【一組】{a['ticker']}｜{CATEGORIES.get(a['category'], a['category'])}｜{len(group['watches'])} 條"
                      f"｜主旨：{a['subject']}")
            for watch in group["watches"]:
                woken = watch.get("woken_by") or {}
                now_lead = current_lead(watch)
                lead = leads_store.get(str(now_lead)) or {}
                print(f"{watch['watch_id']}｜醒於 {woken.get('at')}｜{watch.get('source_ref')}"
                      + ("｜#209 回補排回來的" if str(now_lead) in (woken.get("backfill") or {}) else ""))
                if watch["watch_id"] in owners:
                    print("  本題回看敘事｜" + ("、".join(owners[watch["watch_id"]]) or "未核到現行個股敘事，照原題查"))
                print(f"  條件：{watch.get('condition')}")
                print(f"  觸發：{lead.get('title') or now_lead}｜{lead.get('url')}"
                      f"｜form {lead.get('form_type') or '—'}｜共用 {','.join(woken.get('shared_entities') or [])}")
                mine = None
                if shown is not None:          # 9E.5：預設不印預篩結論
                    mine = shown.setdefault(str(watch["watch_id"]), [])
                    print(f"  {_prescreen_text(flag_for_current(watch))}")
                    mine.append(str(now_lead))
                text_path = _document_hint(now_lead, lead)
                if text_path:
                    print(f"  全文：{text_path}")
                _print_other_docs(watch, leads_store, "judge", mine)
            ids = " ".join(w["watch_id"] for w in group["watches"])
            print(f"  {'一組判定' if len(group['watches']) > 1 else '判定'}：python -m engine_b.event_watch judge {ids} --lead {current_lead(group['watches'][0])} "
                  f"--touches yes|no --note \"…\" [--quote \"文件逐字\"]（照全文判；預篩結論不印——判定要獨立才算數）"
                  + ("（有一條觸及就拆開單獨判）" if len(group["watches"]) > 1 else ""))
        _save_shown(data, shown)
        return 0
    if args.cmd == "judge":
        # 一組一次判（批次二 E2）：先全部驗過再寫——一筆不合法就整組不寫（不留半套判定）
        leads_for_lead = _leads_store()
        for watch_id in args.watch_id:
            target = next((w for w in data["watches"] if w["watch_id"] == watch_id), None)
            if target is None or target.get("kind") != SEMANTIC_KIND or target.get("status") != "fired":
                print(f"✗ {watch_id} 不是 fired 的語意 watch——整組不寫", file=sys.stderr)
                return 2
            problem = judge_target_error(target, args.lead, leads_for_lead)
            if problem:
                print(f"✗ {problem}——整組不寫", file=sys.stderr)
                return 2
        if args.touches == "yes" and not args.quote.strip():
            print("✗ 判定觸及必須附 --quote（文件逐字）——整組不寫", file=sys.stderr)
            return 2
        for watch_id in args.watch_id:
            judgment = judge(data, watch_id, touches=args.touches == "yes", note=args.note, quote=args.quote or None,
                             lead_id=args.lead, leads=leads_for_lead)
            watch = next(w for w in data["watches"] if w["watch_id"] == watch_id)
            if args.touches == "yes":
                print(f"✓ {watch_id} 判定觸及（{judgment['at']}）｜下一步：L7 48 小時動作＝{watch.get('action_48h')}")
            elif watch.get("status") == "active":
                print(f"✓ {watch_id} 判定無關，回 active 繼續等（觸發 lead 不會再叫醒）")
            else:
                print(f"✓ {watch_id} 判定 {judgment['lead_id']} 無關；這一次醒來還有 {len(pending_leads(watch))} 份沒判，照舊醒著")
        save_watches(data)
        if args.touches == "yes":
            print("（等待不會消失：thesis 來源由 todo sync 出一筆 thesis_lifecycle；讀圖來源列進 needs_reread）")
        return 0
    if args.cmd == "flag":
        flag(data, args.watch_id, lead_id=args.lead, verdict=args.verdict,
             quote=args.quote or None, session_id=args.session_id or None)
        save_watches(data)
        print(f"✓ {args.watch_id} 標旗 {args.verdict}（狀態不變）")
        return 0
    if args.cmd == "prescreen-prepare":
        from engine_b import semantic_prescreen

        return semantic_prescreen.cmd_prepare(run_id=args.run_id, out=Path(args.out))
    if args.cmd == "prescreen-apply":
        from engine_b import semantic_prescreen

        return semantic_prescreen.cmd_apply(result_path=Path(args.file), batch_path=Path(args.batch),
                                            run_id=args.run_id)
    if args.cmd == "sweep":
        due = sweep_due(data)
        for watch in due:
            print(_render_watch(watch))
            hint = (watch.get("poll") or {}).get("query_hint")
            if hint:
                print(f"      query hint：{hint}")
            if args.mark_checked:
                mark_checked(data, watch["watch_id"])
        if args.mark_checked and due:
            save_watches(data)
        if not due:
            cfg = load_config()
            print(f"（本輪無 T2 待查；enabled={cfg['enabled']} budget={cfg['sweep_budget_per_run']}）")
        return 0
    if args.cmd == "add":
        watch = add_watch(
            data,
            kind=args.kind,
            wake_pq2=args.wake_pq2,
            expires=args.expires,
            until=args.until,
            entities=[e for e in args.entities.split(",") if e.strip()],
            fact=args.fact,
            fact_check_ref=args.fact_check_ref,
            hypothesis_ref=args.wake_hypothesis,
            wake_lead=args.wake_lead,
            wake_brief=args.wake_brief,
            poll_eligible=args.poll,
            poll_query_hint=args.query_hint,
            note=args.note,
        )
        save_watches(data)
        if watch.get("wake_pq2"):
            target = f"pq2 [{watch['wake_pq2']}]"
        elif watch.get("wake_brief"):
            target = f"敘事 {watch['wake_brief']}（醒來或到期＝該重寫）"
        elif watch.get("hypothesis_ref"):
            target = f"假設 {watch['hypothesis_ref']}"
        else:
            target = f"追源線索 {watch.get('wake_lead')}"
        print(f"✓ 已建 watch {watch['watch_id']} → {target}")
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())

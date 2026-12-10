"""故事頁書架（ROADMAP「APP：故事頁書架＋寫之後發生了什麼」；使用者 2026-12-04 問「有做深的需要再app上列到前面？
然後是不是也要標有沒有過時？」→「APP 照做」）。

兩件事，都只選取、不判斷：
1. **書架**：個股清單最上面一格，只列有故事頁的檔，照「寫於」新到舊——閱讀順序，**不是推薦**（AGENTS：不輸出跨檔全序；
   下面的候選清單照字母、組序不動）。每檔帶候選狀態。
2. **寫之後發生了什麼**：不用天數判過時（天數會恆亮，L14-4）。只列指得回帳上編號的事：敘事換版、新一手入庫、這家公司的等待
   判碰到或醒來還沒判、對帳日過了（候選列的 `check_past`：何時格寫的日子、名冊檢核點、反證與加碼條件的到期）；另印兩件
   **現在的狀態**（讀圖面板與候選列不記哪天變的，所以不說「寫之後」）：押的那一層讀圖要重讀、敘事該重寫。
   候選狀態「寫之後變了」印不出來：故事頁的帳沒記寫的時候是哪個狀態——印現在的狀態，不冒充變化。
   基準是現行那一版收進帳的時刻（對版也算：對版就是讀過新敘事、頁還站得住）。
   讀不到的來源照實寫「沒比到」，不壓成「沒有新東西」（L16）。

物化時算（`webapp.materialize`：`story_since` 進故事頁那一塊、`shelf_entry` 進 overview），API 只讀 `lines` 亮名單列的
「有新事」燈（`webapp.api._row_lamps`；書架 `_story_shelf` 與 API 的 `story_shelf` 鍵 Phase 9C Step 9C.6 拆掉；api.py 的匯入
有白名單，不 import 本模組）——request path 不重算（AGENTS「APP reads cognition」）。
本模組是純函式：不讀檔、不連庫、不跑子行程。
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Iterable, Mapping, Sequence

#: 新一手入庫列幾個檔名（其餘寫「等 N 份」）。
RAW_SHOWN = 3
#: 等待條件印幾個字。
CONDITION_CHARS = 40
#: 讀圖面板的狀態 → 白話：圖那一側只有這兩種會讓 `needs_reread` 為真；其餘狀態下為真＝等待那一側
#: （`alpha.providers.structure_readings.reread_reasons`；理由沒帶進讀圖面板，這裡只說是哪一側）。
_REREAD_WORDS = {"stale": "圖在讀圖之後變了", "expired": "讀圖到期"}
_REREAD_BY_WATCH = "等待那一側叫它重讀（客戶出新文件、反證判碰到，或反證等滿一輪）"


def _moment(value: Any) -> datetime | None:
    try:
        moment = datetime.fromisoformat(str(value or ""))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def _day(value: Any) -> str | None:
    moment = value if isinstance(value, datetime) else _moment(value)
    return moment.astimezone().date().isoformat() if moment else None


def _candidate_row(view: Mapping[str, Any]) -> Mapping[str, Any]:
    """候選狀態那一格的值（候選列整列照抄進 view；`briefing.analyst_view.compose`）；沒有＝空。"""
    for line in ((view.get("candidate") or {}).get("lines") or ()):
        if isinstance(line, Mapping) and line.get("key") == "candidate:state":
            value = (line.get("datum") or {}).get("value")
            return value if isinstance(value, Mapping) else {}
    return {}


def _check_text(row: Mapping[str, Any]) -> str:
    """一個過了的對帳日：日子、哪一種、那一句（反證與加碼條件帶盯它的 watch 編號）。"""
    text = " ".join(str(row.get("text") or "").split())
    text = text[:CONDITION_CHARS] + ("…" if len(text) > CONDITION_CHARS else "")
    ref = f"（{row.get('watch_id')}）" if row.get("watch_id") else ""
    return f"{row.get('date')} {row.get('kind_label') or row.get('kind')}{ref}「{text}」"


def _condition(watch: Mapping[str, Any]) -> str:
    text = " ".join(str(watch.get("condition") or watch.get("fact") or watch.get("note") or "").split())
    return text[:CONDITION_CHARS] + ("…" if len(text) > CONDITION_CHARS else "")


def story_since(record: Mapping[str, Any], *, company_id: str | None, stale: bool, current_brief_id: str | None,
                current_brief_on: str | None, watches: Iterable[Mapping[str, Any]] | None,
                raw: Mapping[str, Any] | None) -> dict[str, Any]:
    """故事頁現行那一版收進帳之後，發生了哪些指得回編號的事。

    `raw`：`{"by_company": {company_id: [{"name", "added_at"}]}}`（`library/raw` 檔名對名冊、入庫時刻）或 `{"absence": …}`／None；
    `watches`：等待 registry 的每一筆（None＝這一輪沒讀到）。回 `{"since", "items", "absent"}`——`items` 每筆有 `kind`／`at`／`refs`／`text`。"""
    base = _moment(record.get("created_at"))
    items: list[dict[str, Any]] = []
    absent: list[str] = []
    if stale and current_brief_id:
        items.append({"kind": "brief_changed", "at": str(current_brief_on or "")[:10] or None, "refs": [current_brief_id],
                      "text": f"敘事換版（{current_brief_on or '日期不明'}）：這一頁對的是上一版"})
    if base is None:
        absent.append("這一版收進帳的時刻讀不到，新一手與等待無從比")
        return {"since": None, "items": items, "absent": absent}
    if raw is None or raw.get("absence"):
        absent.append(str(((raw or {}).get("absence") or {}).get("reason") or "原文節錄的入庫時刻這一輪沒讀到"))
    else:
        fresh = sorted(((moment, str(f.get("name"))) for f in (raw.get("by_company") or {}).get(str(company_id), ())
                        for moment in [_moment(f.get("added_at"))] if moment is not None and moment > base),
                       reverse=True)
        if fresh:
            names = [name for _, name in fresh]
            shown = "、".join(names[:RAW_SHOWN]) + (f" 等 {len(names)} 份" if len(names) > RAW_SHOWN else "")
            items.append({"kind": "new_primary", "at": _day(fresh[0][0]), "refs": names,
                          "text": f"新一手入庫 {len(names)} 份（最新 {_day(fresh[0][0])}）：{shown}"})
    if watches is None:
        absent.append("等待 registry 這一輪沒讀到")
        return {"since": base.isoformat(), "items": items, "absent": absent}
    for watch in watches:
        if not isinstance(watch, Mapping) or str(company_id) not in (watch.get("entities") or ()):
            continue
        watch_id = str(watch.get("watch_id") or "")
        short = "_".join(watch_id.split("_")[:2]) or watch_id
        # 判碰到的那一筆住 `judgment`（單數；判無關的進 `judgments`、回去等，woken_by 清掉）——`engine_b.event_watch.judge`
        judgment = watch.get("judgment") if isinstance(watch.get("judgment"), Mapping) else None
        judged_at = _moment((judgment or {}).get("at"))
        if judgment and judgment.get("touches") == "yes" and judged_at is not None and judged_at > base:
            items.append({"kind": "wait_touched", "at": _day(judged_at), "refs": [watch_id],
                          "text": f"等待 {short} 判碰到了（{_day(judged_at)}）：{_condition(watch)}"})
            continue
        woken = watch.get("woken_by") if isinstance(watch.get("woken_by"), Mapping) else {}
        woke_at = _moment(woken.get("at"))
        if watch.get("status") != "fired" or woke_at is None or woke_at <= base:
            continue
        if woken.get("kind") == "watch_decision":
            # 假設型的研究結論判碰到：停在 fired 等對照（`engine_b.event_watch.record_touched`），不是「還沒判」
            items.append({"kind": "wait_touched", "at": _day(woke_at), "refs": [watch_id, f"[{woken.get('n')}]"],
                          "text": f"等待 {short} 研究結論判碰到了（[{woken.get('n')}]，{_day(woke_at)}）：{_condition(watch)}"})
        else:
            items.append({"kind": "wait_woken", "at": _day(woke_at), "refs": [watch_id],
                          "text": f"等待 {short} 醒來還沒判（{_day(woke_at)}）：{_condition(watch)}"})
    return {"since": base.isoformat(), "items": items, "absent": absent}


def shelf_entry(story_page: Mapping[str, Any], view: Mapping[str, Any], card: Mapping[str, Any] | None) -> dict[str, Any]:
    """overview 的 `story`：書架那一列要印的字（後端組好，前端照印）。`story_page` 是物化時的故事頁那一塊（帶 `since`、`rides`）。

    醒來還沒判的等待超過 `RAW_SHOWN` 條就收成一行計數（2026-12-08 使用者：「現在的APP首頁，被故事頁塞滿了」——COHR 一份 8-K
    一次叫醒 62 條、一條一行）；判碰到的照舊逐條印。"""
    since = story_page.get("since") if isinstance(story_page.get("since"), Mapping) else {}
    items = [item for item in since.get("items") or () if isinstance(item, Mapping) and item.get("text")]
    woken = [item for item in items if item.get("kind") == "wait_woken"]
    if len(woken) > RAW_SHOWN:
        latest = max((str(item.get("at") or "") for item in woken), default="")
        items = [item for item in items if item.get("kind") != "wait_woken"]
        items.append({"text": f"等待醒來還沒判 {len(woken)} 條（最新 {latest or '日期不明'}；研究 session 逐條判）"})
    lines = [str(item.get("text")) for item in items]
    base_day = _day(since.get("since"))
    passed = [r for r in _candidate_row(view).get("check_past") or ()
              if isinstance(r, Mapping) and base_day and str(r.get("date") or "") > base_day]
    if passed:
        shown = "；".join(_check_text(r) for r in passed[-RAW_SHOWN:][::-1])
        more = f"；另 {len(passed) - RAW_SHOWN} 個" if len(passed) > RAW_SHOWN else ""
        lines.append(f"寫之後對帳日過了 {len(passed)} 個（新到舊）：{shown}{more}")
    rides = {str(node) for node in story_page.get("rides") or ()}
    for line in ((view.get("readings") or {}).get("lines") or ()):
        datum = line.get("datum") if isinstance(line, Mapping) else None
        key = str((datum or {}).get("key") or "")
        dep = (datum or {}).get("dependencies") or {}
        node = key.split(":", 1)[1].rsplit(":", 1)[0] if key.startswith("reading:") and key.count(":") >= 2 else None
        if node in rides and dep.get("needs_reread"):
            word = _REREAD_WORDS.get(str(dep.get("status")), _REREAD_BY_WATCH)
            lines.append(f"押的那一層讀圖現在要重讀（{dep.get('reading_id')}：{word}）")
    rewrite = (card or {}).get("rewrite")
    if isinstance(rewrite, int) and rewrite > 0:
        words = "、".join(str(w) for w in (card or {}).get("rewrite_words") or ())
        lines.append(f"敘事現在該重寫 {rewrite}" + (f"：{words}" if words else ""))
    return {"page_id": story_page.get("page_id"), "written_on": story_page.get("written_on"),
            "version_on": _day(story_page.get("created_at")), "since": since.get("since"),
            "lines": lines, "absent": [str(a) for a in since.get("absent") or ()]}


__all__: Sequence[str] = ("shelf_entry", "story_since")

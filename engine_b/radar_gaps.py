"""補看已搜到但未提議的公開標題，沿用 pq1，絕不把標題填成事實或發布日。"""
from __future__ import annotations

from collections import Counter
from datetime import date, datetime, timedelta
import json
import re

from . import leads
from .discovery import TPE
from .early_research import public_text, public_url

# 只用可追原件的「動作＋物件」挑出補查，不改已收件、不限制正式搜尋。
_ACTION = re.compile(r"\b(?:launch(?:es|ed)?|unveils?|introduces?|qualifie[ds]|certifie[ds]|"
                     r"begins? (?:mass )?production|starts? shipping)\b(?!,)|推出|開始量產|首發|通过.{0,8}验证|"
                     r"通過.{0,8}(?:認證|驗證)|投產|首批出貨|認定取得|量産開始|出荷開始", re.I)
_LAYER = re.compile(r"transformer|semiconductor|cooling|substrate|chip(?:s|let)?\b|wafer|interconnect|"
                    r"power|optical|silicon|laser|transceiver|memory|robot|battery|"
                    r"冷卻|散熱|基板|晶片|封裝|機器人|雷射|光纖|半導體|電池|設備|變壓器|変圧器|半導体", re.I)
MAX_EXTRA = 3
LOOKBACK = 30


def _pairs(result, receipt, day):
    """只用同次搜尋的原始 URL→標題。舊版沒有逐事件資料時仍須同一呼叫，不借整輪聯集補標題。"""
    sessions = result.get("sessions")
    calls = result.get("search_calls")
    if (result.get("schema") != "llm-result-v1" or receipt.get("schema") != "radar-receipt-v1"
            or not result.get("run_id") or result["run_id"] != receipt.get("run_id")
            or result.get("run_date") != day.isoformat() or receipt.get("date") != day.isoformat()
            or not isinstance(sessions, list) or not sessions or sessions != receipt.get("sessions")
            or not isinstance(calls, list) or not calls):
        raise ValueError("當日來源、日期或執行批次不符")
    search = result["search"]
    if not isinstance(search["urls"], list) or not all(isinstance(u, str) for u in search["urls"]):
        raise ValueError("搜尋網址格式錯誤")
    union = set(search["urls"])
    proposed = set()
    for item in result["items"]:
        if item.get("url"):
            proposed.add(leads.normalize_url(item["url"]))
    for call in calls:
        sid = call["session_id"]
        if (not isinstance(sid, str) or not sid or sid not in sessions
                or not isinstance(call["urls"], list)):
            raise ValueError("找不到搜尋呼叫")
        allowed = set(call["urls"])
        for event in call.get("events", [call]):
            if not isinstance(event["urls"], list):
                raise ValueError("個別搜尋網址格式錯誤")
            for url in event["urls"]:
                title = event["titles"].get(url)
                if (not title or url not in allowed or url not in union
                        or title != call["titles"].get(url) or title != search["titles"].get(url)):
                    continue
                yield url, title, sid, proposed


def supplement(store, folder, *, today: date, now: datetime, current=None, days=LOOKBACK):
    """當日正式收件後才用剩餘市場名額。重跑、跨日撞同一 URL 均不改原案。"""
    if now.tzinfo is None or today != now.astimezone(TPE).date():
        raise ValueError("回查日與實際收件時間不一致")
    counts, candidates, added = Counter(), {}, []
    previous = [dict(lead_id=k, **r["search_origin"]) for k, r in store["leads"].items()
                if (r.get("search_origin") or {}).get("added_on") == today.isoformat()]
    room = 0
    invalid_days = []
    receipts = {}
    for offset in range(days):
        day = today - timedelta(days=offset)
        try:
            if not offset and current is not None:
                result, receipt = current
            else:
                path = folder / f"radar_proposals_{day}.json"
                other = folder / f"radar_{day}.json"
                if not path.exists() and not other.exists():
                    counts["no_archive"] += 1
                    continue
                result, receipt = (json.loads(p.read_text("utf-8")) for p in (path, other))
            pairs = list(_pairs(result, receipt, day))
            if not offset:
                summary = receipt["summary"]
                limit, accepted = summary["max_market_items"], summary["new_market"]
                if type(limit) is not int or type(accepted) is not int or not 0 <= accepted <= limit:
                    raise ValueError("無法核對當日餘量")
                # 本日已升為正式市場事件的標題只占一次，補查總量仍有獨立上限。
                market = {i["lead_id"] for i in receipt.get("accepted", []) if i["scope"] == "market"}
                used = sum(i["lead_id"] not in market for i in previous)
                room = max(0, min(MAX_EXTRA - len(previous), limit - accepted - used))
            receipts[day] = receipt["run_id"]
        except (OSError, ValueError, TypeError, AttributeError, KeyError):
            invalid_days.append(day.isoformat())
            counts["invalid_archive"] += 1
            continue
        matched = set()
        for url, title, sid, proposed in pairs:
            if url in matched:
                continue
            matched.add(url)
            counts["paired"] += 1
            if not public_url(url) or not public_text(title) or len(title) > 500:
                counts["unsafe"] += 1
                continue
            key = leads.lead_id_for(url)
            if leads.normalize_url(url) in proposed:
                counts["proposed"] += 1
            elif key in store["leads"] or key in candidates:
                counts["existing"] += 1
            elif not (_ACTION.search(title) and _LAYER.search(title)):
                counts["outside_pattern"] += 1
            else:
                candidates[key] = (url, title, sid, day)
        counts["unpaired"] += len(set(result["search"]["urls"]) - matched)
    if today not in receipts:
        room = 0
    # 今日優先，還有名額就兼顧即將移出搜尋範圍的舊件。
    chosen = list(candidates.items())[:room]
    if room > 1 and len(candidates) > room and chosen[-1][1][-1] != today:
        oldest = min(candidates.items(), key=lambda item: item[1][-1])
        if oldest not in chosen:
            chosen[-1] = oldest
    for key, (url, title, sid, day) in chosen:
        lid, created = leads.register(store, source="web_radar:new", url=url, title=title,
                                      source_class="secondary", seen_at=now.isoformat())
        if created:
            origin = dict(day=day.isoformat(), run_id=receipts[day], session=sid, added_on=today.isoformat())
            store["leads"][lid]["search_origin"] = origin
            added.append(dict(lead_id=key, **origin))
    counts.update(added=len(added), deferred=len(candidates) - len(added))
    return {"counts": dict(counts), "added": added, "earlier_today": previous, "invalid_days": invalid_days}

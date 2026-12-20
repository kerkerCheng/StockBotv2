"""補看已搜到但未提議的公開標題，沿用 pq1，絕不把標題填成事實或發布日。"""
from __future__ import annotations

from collections import Counter
from datetime import date, datetime, timedelta
import json
import re

from . import leads
from .lead_state import digest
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
CUTOVER = date(2026, 12, 20)  # 當日已看見的舊候補不能因首次接續延後而少一天。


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


DELIVERY = "web_radar:last_delivery"
FLOW = "radar-candidates-v1"


def _eligible(result, receipt, day, counts):
    """保留同輪、同事件實際看見且符合補查規則的公開標題。沒有用標題推定發布日期。"""
    pairs = list(_pairs(result, receipt, day))
    matched, found = set(), {}
    for url, title, sid, proposed in pairs:
        if url in matched:
            continue
        matched.add(url)
        counts["paired"] += 1
        if not public_url(url) or not public_text(title) or len(title) > 500:
            counts["unsafe"] += 1
        elif leads.normalize_url(url) in proposed:
            counts["proposed"] += 1
        elif not (_ACTION.search(title) and _LAYER.search(title)):
            counts["outside_pattern"] += 1
        else:
            lid = leads.lead_id_for(url)
            found.setdefault(lid, dict(lead_id=lid, url=url, title=title, day=day.isoformat(),
                                       run_id=receipt["run_id"], session=sid,
                                       due=(day + timedelta(days=LOOKBACK)).isoformat()))
    counts["unpaired"] += len(set(result["search"]["urls"]) - matched)
    return found


def _legacy_source(folder, day, receipt, *, preserve=False):
    """換版當天換批前留住可對版的舊輸入。若新搜尋失敗，隔日仍可用同一份封存。"""
    saved = folder / f"radar_cutover_{day}.json"
    if saved.exists():
        archive = json.loads(saved.read_text("utf-8"))
        result, batch = archive["result"], archive["batch"]
        if archive["version"] != digest([receipt, result, batch]):
            raise ValueError("換版封存與舊收據不符")
    else:
        result = json.loads((folder / f"radar_proposals_{day}.json").read_text("utf-8"))
        batch = None
        if "input_digest" in receipt:
            batch = json.loads((folder / f"radar_batch_{day}.json").read_text("utf-8"))
    if "input_digest" in receipt and receipt["input_digest"] != digest([result, batch]):
        raise ValueError("換版前的搜尋與批次不符")
    if preserve and not saved.exists():
        _eligible(result, receipt, day, Counter())
        archive = dict(result=result, batch=batch, version=digest([receipt, result, batch]))
        tmp = saved.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(archive, ensure_ascii=False), encoding="utf-8")
        tmp.replace(saved)
    return result


def preserve_legacy(folder, day, *, store_path=None):
    path = folder / f"radar_{day}.json"
    receipt = json.loads(path.read_text("utf-8")) if path.exists() else None
    # 原帳已提交而日檔尚未送達時，照原帳封存。準備階段不補寫日檔。
    if store_path is not None:
        store = leads.load(store_path)
        committed, _ = previous_delivery(store, day)
        if committed and committed["date"] == day.isoformat():
            receipt = committed
        # 換批前先查，避免無法核對時仍花一次搜尋或替換原檔。
        verify_origins(store, receipt, stamp=day.isoformat())
    if receipt is not None and "candidate_schema" not in receipt:
        _legacy_source(folder, day, receipt, preserve=True)


def _issued(receipt, stamp):
    """同一天前輪正式記下的逐筆補收才占額度。首輪及跨日一律從空集合開始。"""
    if not receipt or receipt["date"] != stamp:
        return []
    report = receipt.get("search_gaps", {})
    rows = report.get("added", [])
    if (not isinstance(rows, list) or len(rows) > MAX_EXTRA
            or len({item["lead_id"] for item in rows}) != len(rows)
            or report.get("counts", {}).get("added", len(rows)) != len(rows)
            or any(item["added_on"] != stamp or item["day"] > stamp
                   or not item["run_id"] or not item["session"] for item in rows)):
        raise ValueError("當日補收明細、日期與總數不符")
    return rows


def verify_origins(store, receipt, *, stamp, legacy_extra=None):
    """收據決定扣額；原帳只能核對，絕不以某列的 added_on 創造收件。"""
    rows = _issued(receipt, stamp)
    expected = {item["lead_id"]: item for item in rows}
    for key, row in store["leads"].items():
        origin = row.get("search_origin")
        if not origin:
            continue
        seen = datetime.fromisoformat(row["first_seen"])
        if not seen.tzinfo:
            raise ValueError("補收首次登記時間缺時區")
        entered = seen.astimezone(TPE).date().isoformat()
        if stamp not in (origin.get("added_on"), entered):
            continue
        # 舊版曾在已出日報後另行手動補收。只在跨日交接記差異，不把它補成排程收據。
        if legacy_extra is not None and key not in expected:
            legacy_extra.append(key)
            continue
        if (entered != stamp or key != row["lead_id"] or key != leads.lead_id_for(row["url"])
                or expected.pop(key, None) != dict(lead_id=key, **origin)):
            raise ValueError("補收與當日已提交收據不符，不能扣額或重報")
    if expected:
        raise ValueError("補收明細缺少原帳收件")
    return rows


def candidate_digest(part):
    """同時交給獨立的 Daily 套用紀錄，綁住補查前已有項、來源、配額及實際選取結果。"""
    return digest([part["candidate_schema"], part["date"], part["run_id"], part["input_digest"],
                   part["accepted"], part["run_search_gaps"], part["search_gaps"]])


def _verify_round(part):
    if (part.get("candidate_schema") != FLOW or candidate_digest(part) != part["run_summary"]["candidate_digest"]
            or part["summary"]["candidate_digest"] != part["run_summary"]["candidate_digest"]
            or digest(part["run_search_gaps"]["continuity"]) != part["run_search_gaps"]["continuity_digest"]):
        raise ValueError("候補交接與當輪收件依據不符")


def previous_delivery(store, today):
    saved = leads.get_source_state(store, DELIVERY)
    if not saved:
        return None, []
    receipt = saved["receipt"]
    if digest(receipt) != saved["version"] or date.fromisoformat(receipt["date"]) > today:
        raise ValueError("無法核對上一輪雷達收據")
    if "candidate_schema" in receipt:
        _verify_round(receipt)
    migrating = "candidate_schema" not in receipt and receipt["date"] < today.isoformat()
    extra = []
    verify_origins(store, receipt, stamp=receipt["date"], legacy_extra=extra if migrating else None)
    return receipt, sorted(extra)


def _carry(receipt):
    return (receipt or {}).get("run_search_gaps", {}).get("continuity", {}).get("waiting", {})


def _choose(candidates, room, today):
    # 今日優先；還有名額就先取最早到期的舊案，即使當日只剩一格也繼續輪轉。
    # 日檔重排 JSON 鍵之後也必須能逐筆重播。
    return sorted(candidates, key=lambda key: (candidates[key]["day"] != today.isoformat(),
                                               candidates[key]["due"], key))[:room]


def _capacity(summary, accepted, earlier):
    limit, used = summary["max_market_items"], summary["new_market"]
    if type(limit) is not int or type(used) is not int or not 0 <= used <= limit:
        raise ValueError("無法核對當日餘量")
    market = {i["lead_id"] for i in accepted if i["scope"] == "market"}
    extra = {i["lead_id"] for i in earlier}
    spare = limit - used - len(extra - market)
    return max(0, min(MAX_EXTRA - len(extra), spare)), spare


def _oldest(*groups):
    """同一網址保留最早可核那一輪。相同日期沿用先交接者，不延長期限。"""
    result = {}
    for rows in groups:
        for lid, row in rows.items():
            if lid not in result or result[lid]["day"] > row["day"]:
                result[lid] = row
    return result


def _observe(folder, today, current, days, previous):
    """新輪讀本輪原件；舊檔只補接新版啟用前的發現。已交付的候補不靠重讀搜尋檔續命。"""
    counts, found, invalid = Counter(), {}, []
    latest, imported = None, {}
    # 每輪只補本輪；第一輪再接舊視窗，之後只重試未讀到的舊檔。
    prior_flow = (previous or {}).get("candidate_schema") == FLOW
    if prior_flow:
        retry = previous["run_search_gaps"]["continuity"].get("unread_legacy", [])
        scan = {today, *(date.fromisoformat(d) for d in retry)}
    else:
        scan = {today - timedelta(days=i) for i in range(days)}
        if today > CUTOVER and days == LOOKBACK:
            scan.update(CUTOVER - timedelta(days=i) for i in range(LOOKBACK))
    # 同日舊批不在 current 內。沒有可核的交接時保留舊收據，拒絕覆蓋。
    same_day = folder / f"radar_{today}.json"
    if current is not None and not prior_flow and same_day.exists():
        before = json.loads(same_day.read_text("utf-8"))
        if "candidate_schema" in before:
            raise ValueError("缺少上一輪原帳候補交接")
        old = _legacy_source(folder, today, before)
        imported = _eligible(old, before, today, counts)
    for day in sorted(scan, reverse=True):
        offset = (today - day).days
        try:
            if not offset and current is not None:
                result, receipt = current
            else:
                path = folder / f"radar_proposals_{day}.json"
                other = folder / f"radar_{day}.json"
                if not path.exists() and not other.exists():
                    if prior_flow and offset:
                        raise ValueError("先前未核的舊檔仍缺漏")
                    counts["no_archive"] += 1
                    continue
                receipt = json.loads(other.read_text("utf-8"))
                if offset and receipt.get("candidate_schema") == FLOW:
                    raise ValueError("新收據缺原帳交接，不靠提議檔重建")
                result = _legacy_source(folder, day, receipt)
            rows = _eligible(result, receipt, day, counts)
            if not offset:
                _capacity(receipt["summary"], receipt.get("accepted", []), [])
                latest, found = receipt, rows
            else:
                imported = _oldest(imported, rows)
        except (OSError, ValueError, TypeError, AttributeError, KeyError, OverflowError):
            invalid.append(day.isoformat())
    counts["invalid_archive"] = len(invalid)
    return latest, found, imported, invalid, counts


def supplement(store, folder, *, today: date, now: datetime, current=None, days=LOOKBACK):
    """原帳只記已收的 lead。其餘由上次提交的逐筆收據接續，不另建一份可編輯的佇列。"""
    if now.tzinfo is None or today != now.astimezone(TPE).date():
        raise ValueError("回查日與實際收件時間不一致")
    previous, legacy_extra = previous_delivery(store, today)
    pending = _carry(previous)
    same_day = folder / f"radar_{today}.json"
    basis = previous
    if not previous and same_day.exists():
        basis = json.loads(same_day.read_text("utf-8"))  # 舊版僅有日檔
    earlier = verify_origins(store, basis, stamp=today.isoformat())
    latest, found, imported, invalid, counts = _observe(folder, today, current, days, previous)
    # 同一網址在下一輪再度出現，保留初次候補的到期日與來源。本輪觀察另存。
    candidates = _oldest(pending, imported, found)
    existing = sorted(lid for lid in candidates if lid in store["leads"])
    for lid in existing:
        del candidates[lid]
    counts["existing"] = len(existing)
    room, spare = _capacity(latest["summary"], latest.get("accepted", []), earlier) if latest else (0, 0)
    added = []
    for key in _choose(candidates, room, today):
        row = candidates.pop(key)
        lid, created = leads.register(store, source="web_radar:new", url=row["url"], title=row["title"],
                                      source_class="secondary", seen_at=now.isoformat())
        if not created or lid != key:
            raise ValueError("補查標題與入帳識別不符")
        origin = dict(day=row["day"], run_id=row["run_id"], session=row["session"], added_on=today.isoformat())
        store["leads"][lid]["search_origin"] = origin
        added.append(dict(lead_id=key, **origin))
    reason = ("本輪搜尋未核" if latest is None else
              "市場額度已滿" if spare <= len(added) else "每日補查額度已滿") if candidates else None
    parent = ([previous["date"], previous["run_id"]] if previous and previous.get("candidate_schema") == FLOW
              else None)
    flow = dict(parent=parent, parent_digest=previous["run_summary"]["candidate_digest"] if parent else None,
                found=found, imported=imported, carried=digest(pending), existing=existing, waiting=candidates,
                unread_legacy=[d for d in invalid if d < today.isoformat()],
                reason=reason, retry_on=(today+timedelta(days=1)).isoformat() if candidates else None)
    counts.update(added=len(added), deferred=len(candidates),
                  overdue=sum(r["due"] <= today.isoformat() for r in candidates.values()))
    return dict(counts=dict(counts), added=added, earlier_today=earlier, invalid_days=invalid, legacy_extra=legacy_extra,
                continuity=flow, continuity_digest=digest(flow))


def validate_round(folder, part, previous, proposals=None):
    """驗同日各輪與上一個執行日交接。只認當時收據，不能借用今天的 lead 池補證明。"""
    gaps = part.get("run_search_gaps", {})
    if "candidate_schema" not in part and "continuity" not in gaps:
        if ("candidate_digest" in part["summary"] or "candidate_digest" in part.get("run_summary", {})
                or previous and previous.get("candidate_schema") == FLOW):
            raise ValueError("雷達缺本輪候補交接")
        return
    day = date.fromisoformat(part["date"])
    flow = gaps["continuity"]
    _verify_round(part)
    parent = flow["parent"]
    if parent and previous is None:
        stamp, _ = parent
        if date.fromisoformat(stamp).isoformat() != stamp or stamp >= part["date"]:
            raise ValueError("候補跨日來源日期錯誤")
        previous = json.loads((folder / f"radar_{stamp}.json").read_text("utf-8"))
    if previous and previous.get("candidate_schema") == FLOW:
        _verify_round(previous)
        if (parent != [previous["date"], previous["run_id"]]
                or flow["parent_digest"] != previous["run_summary"]["candidate_digest"]):
            raise ValueError("候補前輪收據不符")
    elif parent is not None or flow["parent_digest"] is not None:
        raise ValueError("缺少候補前輪收據")
    pending = _carry(previous)
    if digest(pending) != flow["carried"]:
        raise ValueError("候補與上輪交接不符")
    found = flow["found"]
    if proposals is not None and found != _eligible(proposals, part, day, Counter()):
        raise ValueError("候補與本輪搜尋不符")
    candidates = _oldest(pending, flow["imported"], found)
    for key, row in candidates.items():
        seen = date.fromisoformat(row["day"])
        if (seen > day or not row["run_id"] or not row["session"] or not public_url(row["url"])
                or not public_text(row["title"]) or len(row["title"]) > 500
                or row["due"] != (seen + timedelta(days=LOOKBACK)).isoformat()
                or key != row["lead_id"] or key != leads.lead_id_for(row["url"])):
            raise ValueError("候補原件或到期日不符")
    if (len(flow["existing"]) != gaps["counts"]["existing"]
            or flow["existing"] != sorted(set(flow["existing"])) or not set(flow["existing"]) <= candidates.keys()):
        raise ValueError("補查前既有收件不符")
    for key in flow["existing"]:
        del candidates[key]
    earlier, added = gaps["earlier_today"], gaps["added"]
    room, spare = _capacity(part["summary"], part["accepted"], earlier)
    if day.isoformat() in gaps["invalid_days"]:
        room = 0
    if earlier != _issued(previous, part["date"]):
        raise ValueError("本輪補收扣額缺少同日已提交的明細")
    if [row["lead_id"] for row in added] != _choose(candidates, room, day):
        raise ValueError("候補額度或實際選取不符")
    for row in added:
        source = candidates.pop(row["lead_id"])
        if (row["added_on"] != part["date"]
                or any(row[k] != source[k] for k in ("day", "session", "run_id"))):
            raise ValueError("候補收件來源不符")
    report = part["search_gaps"]
    today = {r["lead_id"]: r for r in earlier + added}
    legacy = gaps["legacy_extra"]
    if previous and previous["date"] == part["date"]:
        legacy = previous.get("search_gaps", {}).get("legacy_extra", [])
    if report["legacy_extra"] != legacy or set(legacy) & today.keys():
        raise ValueError("舊版未列補收不可改列當日補收")
    if (len(today) != len(earlier) + len(added) or len(today) > MAX_EXTRA
            or any(r["added_on"] != part["date"] for r in earlier)
            or any(r["day"] == part["date"] and (r["session"] not in part["sessions"]
                   or r["run_id"] != part["run_id"]) for r in found.values())
            or (day.isoformat() not in gaps["invalid_days"] and spare < len(added))
            or len(today) != len(report["added"]) or today != {r["lead_id"]: r for r in report["added"]}
            or len(today) != report["counts"]["added"] or gaps["counts"]["overdue"] != report["counts"]["overdue"]
            or {r["lead_id"] for r in part["accepted"]} & candidates.keys()
            or today.keys() & candidates.keys() or candidates != flow["waiting"]
            or len(candidates) != gaps["counts"]["deferred"] or len(added) != gaps["counts"]["added"]
            or report["counts"]["deferred"] != len(candidates)
            or report["counts"]["overdue"] != sum(r["due"] <= part["date"] for r in candidates.values())
            or bool(flow["reason"]) != bool(candidates) or report["reason"] != flow["reason"]
            or report["retry_on"] != flow["retry_on"]
            or flow["retry_on"] != ((day + timedelta(days=1)).isoformat() if candidates else None)):
        raise ValueError("候補有漏件、重複或到期提示不符")

"""原始事件與同文件補讀。由現有 lead 即時計算，收據只記讀到哪裡。"""
from __future__ import annotations

from collections import Counter
from datetime import date, datetime, timedelta
import re

from . import history_review, issuer_review, lead_state
from .discovery import TPE
from .early_research import public_text, public_url
from .lead_state import reviewed

# 啟用日往前 30 日（含當日）。不採滑動截止，未查不能隨日期消失。
START = date(2026, 11, 21)
SUPPLEMENT_LIMIT = 12
DOCUMENT = re.compile(r"法說|法说|法人說明|逐字稿|業績會|年報|財報|股東會|"
                      r"earnings[ -]call|transcript|investor[ -](?:day|presentation)|annual[ -]report|"
                      r"決算説明|業績説明", re.I)
QUESTIONS = {
    "標題": "只見搜尋標題，查具名公司或主管機關原文，不能當作已確認",
    "轉述": "比對原始公告的雙方、日期、金額與交付條件，誰已經接手這件事？",
    "跨題": "重讀整份文件及問答，原問題外還有哪些產品、驗證、買方與供應層？",
}


def _meeting(row):
    """只讀重訊制式會期欄。檔名、公告日與會期沒有必然關係。"""
    fields = re.findall(r"召開法人說明會之日期[：:][ \t]*([^\r\n]*)", row.get("raw_text") or "")
    if not fields:
        return None
    if len(fields) != 1:
        raise ValueError
    dates = []
    for raw in re.split("[~～]", fields[0]):
        m = re.fullmatch(r"(\d{3,4})[./-](\d{1,2})[./-](\d{1,2})", raw.strip())
        if not m:
            raise ValueError
        y, month, day = map(int, m.groups())
        dates.append(date(y + 1911 if y < 1000 else y, month, day))
    if not 1 <= len(dates) <= 2 or dates[0] > dates[-1]:
        raise ValueError
    return dates[-1]


def _kind(row, store):
    status = row.get("status")
    if status == "pending" and lead_state.title_only(row):
        return "標題"
    if status == "triaged_no_go" and lead_state.relay_needs_check(row, store):
        return "轉述"
    if status in {"parked", "applied"}:
        text = " ".join(str(v or "") for v in (row.get("title"), row.get("url"),
                        (row.get("refs") or {}).get("radar_fact")))
        if row.get("form_type") in {"10-K", "10-Q", "20-F"} or DOCUMENT.search(text):
            return "跨題"
    return None


def _task(row, store, now, counts, *, watches=None):
    meeting = None
    if ((row.get("source") or "").startswith("mops:")
            and row.get("status") in {"triaged_no_go", "parked", "applied"}):
        try:
            meeting = _meeting(row)
            if meeting and meeting < START:
                meeting = None  # 過去名冊依會期劃界，晚補收的舊檔不擴大回查範圍。
        except ValueError:
            counts["meeting_unverified"] += 1
    kind = "會後" if meeting else _kind(row, store)
    filing = None
    if row.get("status") in {"parked", "applied"}:
        filing = issuer_review.review(row, store, now, watches)
        if filing:
            counts["issuer_withheld"] += filing.get("withheld", 0)
            if filing.get("unverified"):
                counts["issuer_unverified"] += 1
                filing = None
            elif filing["watch_ids"]:
                kind = "跨題"
    if not kind:
        return None
    counts["input"] += 1
    try:
        seen = datetime.fromisoformat(row["first_seen"])
        if not seen.tzinfo or seen > now:
            raise ValueError
        day = seen.astimezone(TPE).date()
    except (TypeError, KeyError, ValueError, OverflowError):
        counts["invalid_date"] += 1
        if kind == "標題":
            counts["title_withheld"] += 1
        return None
    if meeting:
        day = max(day, meeting)
    outside = day < START and not (filing and filing.get("historical"))
    if outside or not lead_state.public_original(row):
        counts["outside" if outside else "restricted"] += 1
        if kind == "標題":
            counts["title_withheld"] += 1
        return None
    if meeting:
        if meeting >= now.astimezone(TPE).date():
            counts["meeting_upcoming"] += 1
            return None
        if not lead_state.meeting_issuer(row):
            counts["meeting_unverified"] += 1
            return None
    checks = row.get("coverage_checks") or []
    last = (checks or [{}])[-1]
    basis = lead_state.digest(filing) if filing else None
    same = last.get("filing_basis") == basis
    if filing and last:
        try:
            checked = datetime.fromisoformat(last["at"])
            same = same and seen <= checked <= now and issuer_review.review(row, store, checked, watches) == filing
        except (KeyError, TypeError, ValueError, OverflowError):
            same = False
    if same and reviewed(row, store, kind):
        if kind == "標題":
            counts["title_to_classify"] += 1
        counts["reviewed"] += 1
        return None
    version = lead_state.version(row, kind)
    if (same and last.get("version") == version and last.get("result") == "受阻"
            and now.astimezone(TPE).date().isoformat() < last["retry"]):
        counts["retry"] += 1
        if kind == "標題":
            counts["title_retry"] += 1
        return None
    token = history_review.digest([version, checks, basis] if filing else [version, checks])
    counts[kind] += 1
    if meeting:
        issuer = row["source"].split(":", 1)[1]
        return dict(lead_id=row["lead_id"], topic="跨題", token=token, date=day.isoformat(),
                    meeting=str(meeting), last_checked=last.get("at") if last.get("version") == version else None,
                    url=row["url"], question=f"{issuer} 會期至 {meeting}。查更正及會後簡報、問答，"
                    "和前版逐頁對照，核對原題及反證。相同簡報沿用原件，列未答與下次查核。")
    return dict(lead_id=row["lead_id"], topic=kind, token=token, date=day.isoformat(),
                last_checked=last.get("at") if same and last.get("version") == version else None,
                url=row["url"], question=QUESTIONS[kind],
                **({"filing_review": filing} if filing else {}))


def tasks(store, now, *, watches=None):
    counts, groups = Counter(), {kind: [] for kind in QUESTIONS}
    for row in store["leads"].values():
        task = _task(row, store, now, counts, watches=watches)
        if task:
            groups[task["topic"]].append(task)
    for rows in groups.values():
        rows.sort(key=lambda t: (t["last_checked"] or "", t["date"], t["lead_id"]))
    return groups, dict(counts)


def meetings_for_focus(store, now, companies):
    """晨查讀同一個跨題待辦，沒有新佇列、名額或另一種完成紀錄。"""
    out = {}
    for item in tasks(store, now)[0]["跨題"]:
        if not item.get("meeting"):
            continue
        company = store["leads"][item["lead_id"]]["company_id"]
        if company in companies:
            out.setdefault(company, []).append({k: item[k] for k in ("lead_id", "meeting", "token")})
    return {key: sorted(rows, key=lambda r: r["meeting"], reverse=True) for key, rows in out.items()}


def select(groups, spare, *, history, day, relay_limit=2):
    """新舊各取一則，兩類交錯。名額不足時按日換先後，避免長期只讀單邊。"""
    kinds = ["轉述", "跨題"]
    if day.toordinal() % 2:
        kinds.reverse()
    ends = [0, -1] if day.toordinal() % 4 < 2 else [-1, 0]
    batch = []
    reserve = int(history and (spare > 1 or day.toordinal() % 3 == 0))
    queues = {kind: list(groups[kind]) for kind in kinds}
    for turn in range(relay_limit):
        end = ends[turn % 2]
        for kind in kinds:
            if turn >= 2 and kind != "轉述":
                continue
            queue = queues[kind]
            rows = queue
            if kind == "跨題":
                # 同時有兩類就各讀一份，單格時按日輪流。每類內仍交錯新舊。
                meeting_turn = (day.toordinal() // 4 + turn) % 2 == 0
                rows = [r for r in queue if bool(r.get("meeting")) == meeting_turn] or queue
            if not rows:
                continue
            # 從未核對的優先，再按上次實查時間先後。同一批內才選日期的兩端。
            last = rows[0].get("last_checked")
            i = 0 if end == 0 else max(i for i, t in enumerate(rows) if t.get("last_checked") == last)
            batch.append(rows[i])
            queue.remove(rows[i])
    return batch[:max(0, spare - reserve)]


def allocate(groups, probes, overdue, *, room, day):
    """新件以外最多十二格。小批沿用舊分配，大批保留跨題兩格、歷史兩格。"""
    room = max(0, min(SUPPLEMENT_LIMIT, room))
    early = probes[:min(room, 2 if room >= 7 else 1)]
    assigned = {x["lead_id"] for x in early}
    available = {k: [x for x in groups[k] if x["lead_id"] not in assigned]
                 for k in ("轉述", "跨題")}
    checks = select(available, room - len(early), history=bool(overdue), day=day,
                    relay_limit=max(2, room - 6))
    assigned.update(x["lead_id"] for x in checks)
    history = [x for x in overdue if x["lead_id"] not in assigned][:room - len(early) - len(checks)]
    assigned.update(x["lead_id"] for x in history)
    spare = room - len(early) - len(checks) - len(history)
    checks.extend([r for r in available["跨題"] if r.get("meeting") and r["lead_id"] not in assigned][:spare])
    return early, checks, history


def batch_counts(early, checks, history):
    return {"早期": len(early), "轉述": sum(r["topic"] == "轉述" for r in checks),
            "跨題": sum(r["topic"] == "跨題" for r in checks), "歷史": len(history)}


def preview(groups, probes, overdue, batch, *, blockers, unknown, skipped, checks, limit):
    """只講本次可見的工量，不產生第二份名單、原文、識別碼或可用來回覆的版本。"""
    occupied = Counter(x["lead_id"] for items in (probes, groups["轉述"], groups["跨題"], overdue)
                       for x in items)

    def stages(items):
        return dict(Counter("首查" if "previous" not in row else
                            "換版重核" if row["previous"]["action"] == "等事件" else row["previous"]["action"]
                            for row in items))

    available = {"早期": len(probes), "轉述": len(groups["轉述"]), "跨題": len(groups["跨題"]),
                 "歷史": len(overdue)}
    for name in unknown:
        available[name] = None
    return dict(mode="preview", limit=max(0, limit), blockers=blockers, unknown=unknown,
                available=available, shared_leads=None if unknown else sum(n > 1 for n in occupied.values()),
                coverage=checks,
                early=None if "早期" in unknown else stages(probes),
                early_skipped=None if "早期" in unknown else dict(skipped),
                batch=batch_counts(*batch), early_batch=stages(batch[0]))


def record(store, lid, value, *, now):
    """僅核對研究收據。新發現由原 pq1 入口承接，受阻次日再問。"""
    row = store["leads"][lid]
    task = _task(row, store, now, Counter())
    parts = [p.strip() for p in value.split("｜")]
    if (not task or len(parts) != 6 or not all(parts) or task["token"] != parts[0]
            or parts[1] not in {"承接", "無新增", "受阻", "已核原文"} or not public_url(parts[2])
            or not all(public_text(p) for p in parts[3:])):
        raise ValueError("核對當前版本與權限，填版本｜承接、已核原文、無新增或受阻｜公開網址｜頁段｜原題外發現或對照｜承接編號或原因")
    token, result, url, location, finding, owner = parts
    kind = "會後" if task.get("meeting") else task["topic"]
    if kind == "會後" and result not in {"承接", "受阻"}:
        raise ValueError("法說通知不能代替會後原件，查無或無法核對時記受阻")
    owner_version = None
    if result == "承接":
        owner_version = (lead_state.meeting_version(store, row, owner, url, now) if kind == "會後"
                         else lead_state.owner_version(store, row, owner, url))
    if result == "承接" and not owner_version:
        raise ValueError("承接須指向另一筆同網址、可公開核對且未排除的原件")
    if result == "已核原文" and kind != "標題":
        raise ValueError("已核原文僅用於標題補讀")
    if result in {"無新增", "已核原文"}:
        if kind == "轉述":
            raise ValueError("轉述須有承接原件，取不到就記受阻")
        if url != row["url"]:
            raise ValueError("無新增須對回本份文件網址與頁段")
    receipt = dict(at=now.isoformat(), kind=kind, version=lead_state.version(row, kind), token=token,
                   result=result, source=url, location=location, finding=finding, owner=owner, owner_version=owner_version)
    if task.get("filing_review"):
        receipt["filing_basis"] = lead_state.digest(task["filing_review"])
    if result == "受阻":
        receipt["retry"] = (now.astimezone(TPE).date() + timedelta(days=1)).isoformat()
    row.setdefault("coverage_checks", []).append(receipt)

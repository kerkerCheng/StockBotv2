"""原始事件與同文件補讀。由現有 lead 即時計算，收據只記讀到哪裡。"""
from __future__ import annotations

from collections import Counter
from datetime import date, datetime, timedelta
import re

from . import history_review, intake_review
from .discovery import TPE
from .early_research import public_access, public_text, public_url

# 啟用日往前 30 日（含當日）。不採滑動截止，未查不能隨日期消失。
START = date(2026, 11, 21)
DOCUMENT = re.compile(r"法說|法说|法人說明|逐字稿|業績會|年報|財報|股東會|"
                      r"earnings[ -]call|transcript|investor[ -](?:day|presentation)|annual[ -]report|"
                      r"決算説明|業績説明", re.I)
QUESTIONS = {
    "標題": "只見搜尋標題，查具名公司或主管機關原文，不能當作已確認",
    "轉述": "比對原始公告的雙方、日期、金額與交付條件，誰已經接手這件事？",
    "跨題": "重讀整份文件及問答，原問題外還有哪些產品、驗證、買方與供應層？",
}


def _kind(row, store):
    status = row.get("status")
    if status == "pending" and intake_review.title_only(row):
        return "標題"
    if status == "triaged_no_go":
        triage = row.get("triage") or {}
        proof = store["leads"].get(triage.get("covered_by"))
        if triage.get("search_owner") or intake_review.title_only(row):
            return None if reviewed(row, store, "標題") else "轉述"
        original = ((proof or {}).get("refs") or {}).get("trace_original_url")
        if intake_review.relay(triage) and (not intake_review.covered(row, proof)
                                            or original != triage.get("covered_original_url")):
            return "轉述"
    if status in {"parked", "applied"}:
        text = " ".join(str(v or "") for v in (row.get("title"), row.get("url"),
                        (row.get("refs") or {}).get("radar_fact")))
        if row.get("form_type") in {"10-K", "10-Q", "20-F"} or DOCUMENT.search(text):
            return "跨題"
    return None


def _version(row, kind):
    # 獨立回閱結果不影響原文，原件、處置、限制變更一律失效。
    ignore = {"coverage_checks", "recall", "recall_checks"}
    if kind == "標題":
        ignore.update(("status", "triage", "transitions"))  # 開始研究不改原件，實際變動仍由 refs 與內文核對。
    return history_review.digest([kind, {k: v for k, v in row.items() if k not in ignore}])


def _has_original(other):
    if not other.get("search_origin"):
        return True
    # 搜尋標題與正式雷達提議都不足以證明讀到原件。依當下公開追源或同版原文核查收據。
    refs = other.get("refs") or {}
    if (other.get("status") in {"parked", "applied"} and refs.get("trace_status") == "original_obtained"
            and public_access({**refs, "trace_gap": None} if refs.get("trace_gap") == "resolved" else refs)):
        return True
    check = (other.get("coverage_checks") or [{}])[-1]
    return (other.get("status") in {"triaged_go", "researching"} and check.get("kind") == "標題"
            and check.get("result") == "已核原文" and check.get("version") == _version(other, "標題")
            and check.get("source") == other["url"] and bool(check.get("at")))


def _owner(store, row, key, url):
    other = store["leads"].get(key)
    refs = (other or {}).get("refs") or {}
    if (other and key != row["lead_id"] and other.get("url") == url and intake_review.public_original(other)
            and other.get("status") in {"pending", "triaged_go", "researching", "applied", "parked"}
            and _has_original(other) and not other["source"].startswith("x:")
            and not re.match(r"https://(?:[a-z]+\.)?(?:twitter|x)\.com/", url, re.I)):
        identity = [other.get(k) for k in ("lead_id", "source", "url", "title", "raw_text", "media",
                                            "published_at", "content_updated_at")]
        if "trace_original_url" in refs:
            identity.append([refs.get(k) for k in ("trace_original_url", "trace_original_date", "trace_origin_entity")])
        return history_review.digest(identity)
    return None


def reviewed(row, store, kind):
    last = (row.get("coverage_checks") or [{}])[-1]
    if (not intake_review.public_original(row) or last.get("version") != _version(row, kind)
            or last.get("kind") != kind or not last.get("at")):
        return False
    return ((last.get("result") in {"無新增", "已核原文"} and kind != "轉述") or (last.get("result") == "承接"
            and bool(last.get("owner_version"))
            and last["owner_version"] == _owner(store, row, last.get("owner"), last.get("source"))))


def _task(row, store, now, counts):
    kind = _kind(row, store)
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
    if day < START or not intake_review.public_original(row):
        counts["outside" if day < START else "restricted"] += 1
        if kind == "標題":
            counts["title_withheld"] += 1
        return None
    if reviewed(row, store, kind):
        if kind == "標題":
            counts["title_to_classify"] += 1
        counts["reviewed"] += 1
        return None
    version = _version(row, kind)
    checks = row.get("coverage_checks") or []
    last = (checks or [{}])[-1]
    if (last.get("version") == version and last.get("result") == "受阻"
            and now.astimezone(TPE).date().isoformat() < last["retry"]):
        counts["retry"] += 1
        if kind == "標題":
            counts["title_retry"] += 1
        return None
    token = history_review.digest([version, checks])
    counts[kind] += 1
    return dict(lead_id=row["lead_id"], topic=kind, token=token, date=day.isoformat(),
                last_checked=last.get("at") if last.get("version") == version else None,
                url=row["url"], question=QUESTIONS[kind])


def tasks(store, now):
    counts, groups = Counter(), {kind: [] for kind in QUESTIONS}
    for row in store["leads"].values():
        task = _task(row, store, now, counts)
        if task:
            groups[task["topic"]].append(task)
    for rows in groups.values():
        rows.sort(key=lambda t: (t["last_checked"] or "", t["date"], t["lead_id"]))
    return groups, dict(counts)


def select(groups, spare, *, history, day):
    """新舊各取一則，兩類交錯。名額不足時按日換先後，避免長期只讀單邊。"""
    kinds = ["轉述", "跨題"]
    if day.toordinal() % 2:
        kinds.reverse()
    ends = [0, -1] if day.toordinal() % 4 < 2 else [-1, 0]
    batch = []
    reserve = int(history and (spare > 1 or day.toordinal() % 3 == 0))
    queues = {kind: list(groups[kind]) for kind in kinds}
    for end in ends:
        for kind in kinds:
            rows = queues[kind]
            if not rows:
                continue
            # 從未核對的優先，再按上次實查時間先後。同一批內才選日期的兩端。
            last = rows[0].get("last_checked")
            i = 0 if end == 0 else max(i for i, t in enumerate(rows) if t.get("last_checked") == last)
            batch.append(rows.pop(i))
    return batch[:max(0, spare - reserve)]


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
    kind = task["topic"]
    owner_version = _owner(store, row, owner, url) if result == "承接" else None
    if result == "承接" and not owner_version:
        raise ValueError("承接須指向另一筆同網址、可公開核對且未排除的原件")
    if result == "已核原文" and kind != "標題":
        raise ValueError("已核原文僅用於標題補讀")
    if result in {"無新增", "已核原文"}:
        if kind == "轉述":
            raise ValueError("轉述須有承接原件，取不到就記受阻")
        if url != row["url"]:
            raise ValueError("無新增須對回本份文件網址與頁段")
    receipt = dict(at=now.isoformat(), kind=kind, version=_version(row, kind), token=token,
                   result=result, source=url, location=location, finding=finding, owner=owner, owner_version=owner_version)
    if result == "受阻":
        receipt["retry"] = (now.astimezone(TPE).date() + timedelta(days=1)).isoformat()
    row.setdefault("coverage_checks", []).append(receipt)

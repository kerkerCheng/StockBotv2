"""沿用 Daily 輪詢剩餘名額。只收公開公司公告線索，絕不代替逐條等待判定。"""
from __future__ import annotations

from collections import Counter
from datetime import date, timedelta
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

from . import leads

BOARD = Path(__file__).resolve().parents[1] / "library/private/app/state/candidates.json"
PREFIX = "issuer:"


def roster(board, registry, today):
    asof = date.fromisoformat(board["today"])
    if not 0 <= (today - asof).days <= 2:
        raise ValueError("候選名單非近期版本")
    names = {}
    for row in board["groups"]["pass"] + board["side_groups"]["gate_blocked"]:
        cid = row["company_id"]
        company = registry.company(cid)
        if (not company or not company.display_name or not cid.startswith("co:") or PREFIX + cid in names
                or company.research_ticker != row.get("ticker") or registry.company_id_for_ticker(row["ticker"]) != cid):
            raise ValueError("公司識別未確認")
        names[PREFIX + cid] = f"{company.display_name} {company.research_ticker}"
    return names


def archive(folder, batch, result, evidence):
    """按內容定址，保存當次公司的實際輸入／回覆及搜尋證據，不依賴當天可被替換的最新檔。"""
    keys = set(evidence["selected"])
    small = dict(run_id=batch["run_id"], run_date=batch["run_date"],
                 items=[i for i in batch["items"] if i["watch_id"] in keys])
    proof = dict(run_id=result["run_id"], results=[i for i in result["results"] if i["watch_id"] in keys],
                 search_calls=[c if keys.intersection(c["items"]) else dict(session_id=c.get("session_id"))
                               for c in result["search_calls"]])
    if validate(small, proof, date.fromisoformat(batch["run_date"])) != evidence:
        raise ValueError("無法重放公司搜尋證據")
    raw = json.dumps(dict(date=small["run_date"], run_id=small["run_id"], issuers=evidence, batch=small,
                          result=proof), ensure_ascii=False, sort_keys=True).encode()
    dest = folder / "issuer_runs" / small["run_date"] / (hashlib.sha256(raw).hexdigest() + ".json")
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not dest.exists():
        with dest.open("xb") as stream:
            stream.write(raw)
    if dest.read_bytes() != raw:
        raise ValueError("公司公告封存檔不符")
    return dest


def recent(folder, today, *, days=90):
    for ago in range(days):
        day = today - timedelta(days=ago)
        for path in sorted((folder / "issuer_runs" / str(day)).glob("*.json")):
            raw = path.read_bytes()
            if hashlib.sha256(raw).hexdigest() != path.stem:
                raise ValueError("公司公告封存校驗失敗")
            row = json.loads(raw)
            if (row.get("date") != str(day) or not row.get("run_id") or row["run_id"] != row["batch"]["run_id"]
                    or validate(row["batch"], row["result"], day) != row["issuers"]):
                raise ValueError("公司輪查日期、批次或來源不符")
            yield day, row


def select(names, history, today, space, interval):
    attempts, successes = {}, {}
    for day, row in history:
        for key in row["issuers"]["selected"]:
            attempts.setdefault(key, day)
        for key in row["issuers"]["checked"]:
            successes.setdefault(key, day)
    # 第一次未成功的件輪到隊尾，避免同幾檔失敗吃光名額。全輪失敗時以日期平移。
    keys = sorted(names)
    if keys:
        pivot = today.toordinal() * 7 % len(keys)
        keys = keys[pivot:] + keys[:pivot]
    due = [k for k in keys if attempts.get(k) != today and
           (k not in successes or (today - successes[k]).days >= interval)]
    due.sort(key=lambda k: (attempts.get(k, date.min), successes.get(k, date.min)))
    # 共用週額度到 12/23 上午才重置，先限制額外查詢。
    n = min(max(0, space), 5 if today <= date(2026, 12, 23) else space)
    items = []
    for key in due[:max(0, n)]:
        last = successes.get(key)
        since = last - timedelta(days=7) if last else today - timedelta(days=90)
        items.append(dict(watch_id=key, entities=[names[key]], waiting_for="公司公開公告補查",
                          query_hint=f"{names[key]} investor relations orders qualification deliveries cancellations",
                          fact="", tracing_lead_title="", watching_since=since.isoformat(),
                          last_checked=last.isoformat() if last else None, already_seen_urls=[], max_items=2))
    return items, dict(total=len(names), due=len(due), never=len(names.keys()-successes.keys()),
                       selected=len(items))


def public(url):
    try:
        u = urlsplit(url)
        host = u.hostname or ""
        return (u.scheme == "https" and not u.username and u.password is None and u.port in (None, 443)
                and bool(re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", host))
                and not host.endswith((".internal", ".local", ".localhost", ".lan", ".home", ".test"))
                and "\\" not in url and not any(c.isspace() for c in url))
    except ValueError:
        return False


def matching_urls(call, reported, terms):
    """一次工具事件若合併多條查詢，每條都要指向同一公司，否則無法歸屬結果。"""
    from .watch_poll import _query_key
    titles, matched = {}, False
    for event in call.get("events") or ():
        queries = {_query_key(q) for q in event["queries"]}
        if not queries or not queries <= reported:
            continue
        if all(any(term and re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", q)
                   for term in terms) for q in queries):
            matched = True
            for url in event["urls"]:
                if url in call["urls"]:
                    titles.setdefault(url, (event.get("titles") or {}).get(url, ""))
    return matched, titles


def validate(batch, result, today):
    from .watch_poll import _allowed_urls, _query_key
    from .radar import _published

    if not batch.get("run_id") or batch["run_id"] != result.get("run_id") or batch["run_date"] != str(today):
        raise ValueError("公司查詢批次或日期不符")
    keys = [i["watch_id"] for i in batch["items"] if i["watch_id"].startswith(PREFIX)]
    checked, hits, rejected = [], [], []
    calls = result["search_calls"]
    sessions = Counter(c.get("session_id") for c in calls)
    for key in keys:
        def reject(reason):
            rejected.append({"watch_id": key, "reason": reason})
        replies = [r for r in result["results"] if r.get("watch_id") == key]
        own = [c for c in calls if key in c.get("items", [])]
        if (keys.count(key) != 1 or len(replies) != 1 or len(own) != 1 or own[0]["items"] != [key]):
            reject("未回或非單獨呼叫")
            continue
        call, reply = own[0], replies[0]
        session = call.get("session_id")
        issued = {_query_key(q) for q in call.get("queries", []) if isinstance(q, str) and q.strip()}
        reported = issued.intersection(_query_key(q) for q in reply.get("queries", []))
        item = next(i for i in batch["items"] if i["watch_id"] == key)
        name, _, ticker = item["entities"][0].rpartition(" ")
        terms = (_query_key(name), _query_key(ticker))
        matched, scoped = matching_urls(call, reported, terms)
        if (not session or session != reply.get("session_id") or sessions[session] != 1
                or not call.get("searches") or not matched):
            reject("無法核對搜尋")
            continue
        allowed, titles = _allowed_urls(dict(urls=sorted(scoped), titles=scoped), leads)
        seen = set()
        for h in reply.get("items", []):
            url, fact = h.get("url"), h.get("summary")
            if not isinstance(url, str) or not public(url) or not isinstance(fact, str) or not fact.strip():
                reject("網址或摘要不合法")
                continue
            norm = leads.normalize_url(url)
            if norm not in allowed or not public(allowed[norm]) or norm in seen or len(seen) >= 2:
                reject("來源未核、重複或超額")
                continue
            published, _ = _published(h.get("published_at"), today=today)
            hits.append(dict(watch_id=key, url=allowed[norm], title=titles.get(norm) or fact[:120],
                             fact=fact, published_at=published, session_id=session))
            seen.add(norm)
        if ((reply.get("found") is False and not reply.get("items")) or
                (reply.get("found") is True and seen)):
            checked.append(key)
        else:
            reject("回覆不完整")
    return dict(selected=keys, checked=checked, hits=[h for h in hits if h["watch_id"] in checked],
                rejected=rejected)


def receive(store, folder, today, registry):
    """下一輪 harvest 重核逐次搜尋與結果，沿用 lead 的 URL 去重。錯失一日可補。"""
    counts = Counter()
    for day, row in recent(folder, today):
        evidence = row["issuers"]
        if not evidence["hits"]:
            continue
        batch = row["batch"]
        for h in evidence["hits"]:
            cid = h["watch_id"][len(PREFIX):]
            company = registry.company(cid)
            original = next(i for i in batch["items"] if i["watch_id"] == h["watch_id"])
            if not company or original["entities"] != [f"{company.display_name} {company.research_ticker}"]:
                counts["unknown"] += 1
                continue
            if leads.lead_id_for(h["url"]) in store["leads"]:
                counts["duplicate"] += 1
                continue
            lid, _ = leads.register(store, source="web_radar:company_sweep", url=h["url"], title=h["title"],
                                    published_at=h["published_at"], source_class="secondary")
            # 查詢對象並非已查證的公告主體。留給初篩比對，不能直接喚醒。
            leads.annotate_refs(store, lid, refs=dict(radar_run=row["run_id"], radar_scope="theme",
                                radar_fact=h["fact"], radar_entities=[company.display_name]))
            counts["new"] += 1
    return dict(counts)

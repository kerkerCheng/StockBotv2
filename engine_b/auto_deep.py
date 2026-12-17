"""排程做深只借用既有 pq1 登記。每次寫卡或交故事都再查本輪資格。"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone

from engine_b import leads, routine_config, todo_ledger as tl, writer_lock

TPE = timezone(timedelta(hours=8))
ACTIVE = {"triaged_go", "researching"}


def _now():
    return datetime.now(TPE)


def _session():
    writer_lock.env_owner((writer_lock.DRAIN_OWNER,))
    held = writer_lock.require_writer()
    now, cfg = _now(), routine_config.load_drain()
    if not (cfg.get("configured") and cfg.get("enabled")
            and cfg["trial_from_date"] <= now.date() <= cfg["trial_until_date"]):
        raise ValueError("不在排程研究試跑期")
    return now, cfg, held["lease_id"]


def require_maintenance():
    """對版小修只需有效本輪，不能用來發第一篇。"""
    _session()


def eligible(board, pages, excluded):
    """與早報共用範圍。只列可以追問的公司，不計分。"""
    from alpha.candidates import page_done

    return {r["ticker"]: r for g in ("held", "open") for r in board["groups"][g]
            if r.get("company_id") and r["company_id"] not in excluded and r["company_id"] not in pages
            and r.get("brief_id") and page_done(r) is False}


def _dossiers(store):
    return [r for r in store["leads"].values() if r.get("source") == tl.DEEP_DIVE_SOURCE]


def _scheduled(row):
    return bool(row.get("scheduled_sessions"))


def weekly(store, today):
    monday = today - timedelta(days=today.weekday())
    return [r for r in _dossiers(store) if any(
        monday.isoformat() <= receipt["day"] <= today.isoformat() for receipt in r.get("scheduled_sessions", []))]


def _register(store, ticker, question, now, lease):
    today = now.date()
    week = weekly(store, today)
    if len(week) >= tl.DEEP_DIVES_PER_WEEK or any(r["scheduled_sessions"][-1]["day"] == str(today) for r in week):
        raise ValueError("本日或本週自動做深已達上限，手動點名另計")
    if any(r.get("status") in ACTIVE or (_scheduled(r) and r in week
           and r["refs"].get("deep_dive_ticker") == ticker) for r in _dossiers(store)):
        raise ValueError("先接續既有做深，不重開")
    question = " ".join(question.split())
    if not 10 <= len(question) <= 240:
        raise ValueError("寫清楚這一次能查哪份資料回答什麼問題（10–240 字）")
    lid, created = leads.register(store, source=tl.DEEP_DIVE_SOURCE, url=f"deep-dive://{ticker}/{today}",
                                  title=f"做深 {ticker}：{question}", seen_at=now.isoformat())
    if not created:
        raise ValueError("今天這檔已登記")
    leads.annotate_refs(store, lid, refs={"deep_dive_ticker": ticker, "picked_by": "scheduled"})
    leads.triage(store, lid, go=True, tier=4, reason=question, classified_by="scheduled:deep_dive",
                 decided_by=f"scheduled_drain:{lease}", decided_at=now.isoformat(),
                 classification={"content_type": "structural_fact", "decision_impact": "candidate_set"})
    _claim(store["leads"][lid], ticker, now, lease)
    return lid


def _claim(row, ticker, now, lease):
    # 只存代次，絕不寫借鎖憑據。跨日接手保留先前登記，不能靠重新 triage 重置週額度。
    row.setdefault("scheduled_sessions", []).append({"day": now.date().isoformat(), "ticker": ticker, "lease": lease})


def start(ticker, question):
    from alpha.providers import edge, story_pages
    from crons import heartbeat, research_delivery, scheduled_drain
    from identity.registry import get_registry

    now, cfg, lease = _session()
    if research_delivery.coverage(now.date()):
        raise ValueError("Daily 覆蓋有缺口，先查清例行工作")
    board, absence = heartbeat._load_state(None, "candidates")
    pages, errors = story_pages.current_pages()
    if absence or errors or not board or board.get("today") != now.date().isoformat():
        raise ValueError("候選板或故事帳不完整，先更新再查")
    store = leads.load()
    week = weekly(store, now.date())
    active = [r for r in _dossiers(store) if r["status"] in ACTIVE]
    resume = active[0] if len(active) == 1 and _scheduled(active[0]) else None
    excluded = edge.load_edge_thresholds()["excluded_mega_anchors"]
    cid = get_registry().company_id_for_ticker(ticker)
    row = eligible(board, pages, excluded).get(ticker)
    if resume:
        if resume["scheduled_sessions"][-1]["ticker"] != ticker or resume["refs"].get("deep_dive_ticker") != ticker:
            raise ValueError("先接續原檔")
        if (any(r["scheduled_sessions"][-1]["day"] == now.date().isoformat() for r in week)
                or (resume not in week and len(week) >= tl.DEEP_DIVES_PER_WEEK)):
            raise ValueError("本日或本週自動做深已達上限")
        # 卡寫好後可能已不缺短版，或閱讀後變成「不要」，仍可完成原本已開的同一篇故事。
        row = next((r for group in board["groups"].values() for r in group if r["ticker"] == ticker), None)
    if not row or not cid or cid in excluded or cid in pages or cid != row["company_id"]:
        raise ValueError("非本日可做深範圍")
    brief = story_pages.current_brief(ticker)
    if not brief or brief.brief_id != row["brief_id"]:
        raise ValueError("候選板已過時")
    ledger = scheduled_drain.collect_round_ledger(now)
    left = tl.round_left(ledger or [])
    if resume and len(left) == 1 and left[0]["key"] == "todo.leads" and left[0]["count"] == 1:
        left = []  # 只有這一件未完，不能因此永遠無法接續。
    if not ledger or set(tl.ROUND_KEYS) - {r.key for r in ledger} or left:
        raise ValueError("例行查證仍有未完或未讀項，先守門")
    now, cfg, current = _session()
    if lease != current or not cfg.get("wrap_up") or (now.hour, now.minute) >= tuple(cfg["wrap_up"]):
        raise ValueError("已換輪或到收工時間")
    if resume:
        lid = resume["lead_id"]
        _claim(resume, ticker, now, lease)
    else:
        lid = _register(store, ticker, question, now, lease)
    if _session()[2] != lease:
        raise ValueError("已換輪")
    leads.save(store)
    return lid


def require_assignment(ticker, cid, brief_id, *, story=False):
    """一般 annotate 或換身分不能開這個例外。上一輪的登記也不授權這一輪寫卡。"""
    from alpha.providers import story_pages, three_lines
    from identity.registry import get_registry

    now, _, lease = _session()
    week = weekly(leads.load(), now.date())
    today = [r for r in week if r["scheduled_sessions"][-1]["day"] == now.date().isoformat()]
    if len(week) > tl.DEEP_DIVES_PER_WEEK or len(today) != 1:
        raise ValueError("找不到唯一的本日做深登記")
    r = today[0]
    session = r["scheduled_sessions"][-1]
    if (r["status"] not in ACTIVE or session["lease"] != lease or session["ticker"] != ticker
            or r["refs"].get("deep_dive_ticker") != ticker or r["refs"].get("picked_by") != "scheduled"
            or not cid or get_registry().company_id_for_ticker(ticker) != cid):
        raise ValueError("沒有本輪開啟的同檔做深")
    brief = story_pages.current_brief(ticker)
    if not brief_id or not brief or brief.brief_id != brief_id:
        raise ValueError("須指向現行敘事")
    pages, errors = story_pages.current_pages()
    if errors or cid in pages:
        raise ValueError("排程不可覆寫既有故事")
    if story:
        cards, errors = three_lines.current_cards()
        card = cards.get(cid) or {}
        # 寫卡後按規則重寫已定價與短故事，最終敘事 id 必然可能不同。
        if (errors or card.get("writer_owner") != writer_lock.DRAIN_OWNER or card.get("ticker") != ticker
                or not card.get("created_at") or datetime.fromisoformat(card["created_at"]) < datetime.fromisoformat(r["first_seen"])):
            raise ValueError("先完成這次做深的三條線卡")
    if _session()[2] != lease:
        raise ValueError("已換輪")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="排程研究在守門做完後開一檔做深")
    parser.add_argument("ticker")
    parser.add_argument("--question", required=True)
    args = parser.parse_args()
    print(start(args.ticker, args.question))

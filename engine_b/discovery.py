"""沿用現有 lead 與 watch。補讀機會與正式候選狀態分離，不另寫研究帳。"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

TPE = timezone(timedelta(hours=8))
RETRY = "public_document_retry"
ACCESS = {"fetch_failed", "parse_failed"}
GAPS = ACCESS | {"not_disclosed", "future_event", "resolved", "restricted"}
EARLY = ("early_question", "early_disproof", "early_source")


def enable_missing(watches, *, company_id, watch_id, ticker, query=""):
    """只開缺 X 指向的主等待。不得把私人研究筆記自動送去外搜。"""
    rows = [w for w in watches if w.get("watch_id") == watch_id]
    if len(rows) != 1 or not company_id or not ticker:
        raise ValueError("缺 X 的等待、公司或研究代號不明")
    w, = rows
    if w.get("wake_brief") != company_id or w.get("status") != "active":
        raise ValueError("主等待與缺 X 主體不符或已非 active")
    poll = w.setdefault("poll", {})
    if poll.get("eligible") and poll.get("query_hint"):
        return False
    if not poll.get("query_hint"):
        poll["query_hint"] = query.strip() or f"{ticker} 最新公司公告、財報或法說，訂單、認證、產能或融資進度"
    poll["eligible"] = True
    return True


def explicitly_public(refs):
    return str(refs.get("trace_requires_user")).strip().lower() in {"false", "0", "no"}


def register_wait(lid, **fields):
    """研究重新停放時同步日期與提示。在原 registry 單次提交，不改 9E 的語意判讀。"""
    from engine_b import event_watch as ew

    data = ew.load_watches()
    today = ew._today()
    active = [w for w in data["watches"] if w.get("wake_lead") == lid
              and w.get("status") in {"active", "fired"}]
    if len(active) > 1 or (active and (active[0]["status"] != "active"
                                      or active[0].get("kind") not in ew.TRACE_WATCH_KINDS)):
        raise ValueError("等待重複、另有喚醒或是獨立假設，不能覆蓋，先確認原等待")
    old = active[0] if active else {}
    old_kind = old.get("kind")
    old_entities = sorted(old.get("entities") or [])
    hint = (old.get("poll") or {}).get("query_hint")
    w = ew.ensure_trace_watch(lid, data=data, today=today, **fields)
    if not w:
        raise ValueError("未能登記追源等待")
    if old_kind == w["kind"] and old_entities == sorted(w["entities"]):
        query = fields["query_hint"]
        future = [d for d in ew.condition_dates(query) if d > today] if old_kind == "date" else []
        # 只有明示新日期才移動同一個日期等待。純文字更新不自動續滿 TTL。
        until = min(future).isoformat() if future else w.get("until")
        if until == w.get("until") and query[:200] == hint:
            return w
        w.setdefault("retargets", []).append({
            "at": ew._now(), "from_kind": old_kind, "to_kind": old_kind,
            "from_entities": old_entities, "to_entities": old_entities,
            "from_until": w.get("until"), "to_until": until, "from_expires": w.get("expires"),
            "from_query_hint": hint, "from_created_at": w.get("created_at")})
        if future and until != w.get("until"):
            w["until"] = until
            w["expires"] = (min(future) + timedelta(days=ew.TRACE_DATE_GRACE_DAYS)).isoformat()
        w.setdefault("poll", {})["query_hint"] = query[:200]
    elif active:
        w["retargets"][-1].update(from_query_hint=hint, to_until=w.get("until"))
    ew.save_watches(data)
    return w


def review_transition(updates, merged, *, trigger, requires_user):
    """留在當次轉移，重查不能拿前次填的早期假設或取件錯誤冒充新結論。"""
    out = {}
    gap = updates.get("trace_gap")
    if gap is not None:
        if gap not in GAPS:
            raise ValueError(f"trace_gap 須為 {sorted(GAPS)}")
        if gap in ACCESS and (requires_user or not explicitly_public(merged)
                              or not trigger or not updates.get("trace_next_trigger")
                              or not updates.get("parked_reason") or merged.get("trace_trigger_kind") == "none"
                              or merged.get("trace_status") not in {"isolated_tier_3", "partial"}):
            raise ValueError("公開原件重試須留未結追源和有效外部觸發，登入／付費不得自動重試")
        out["trace_gap"] = gap
    if any(k in updates for k in (*EARLY, "early_confirm")):
        if (not all(str(updates.get(k) or "").strip() for k in EARLY) or
                not trigger or requires_user or merged.get("trace_trigger_kind") == "none"
                or not updates.get("trace_next_trigger") or not updates.get("research_change")):
            raise ValueError("早期問題須同輪附問題、反證、來源、研究變化與有期重問")
        out["early"] = {k: updates[k] for k in EARLY} | {"next": trigger}
        if updates.get("early_confirm"):
            out["early"]["early_confirm"] = updates["early_confirm"]
    return out


def retry_public(store, data, *, today):
    """每日既有 consume-fired 入口。公開取件／解析失敗次日只補一次，原等待不動。"""
    from engine_b import leads

    direct = defaultdict(list)
    for w in data["watches"]:
        if w.get("wake_lead") and w.get("status") in {"active", "fired"}:
            direct[w["wake_lead"]].append(w)
    result, skipped = [], Counter()
    for lid, row in store["leads"].items():
        end = (row.get("transitions") or [{}])[-1]
        if row.get("status") != "parked" or end.get("to") != "parked" or end.get("trace_gap") not in ACCESS:
            continue
        refs = row.get("refs") or {}
        if not explicitly_public(refs) or refs.get("trace_gap") != end["trace_gap"]:
            skipped["最新存取限制或缺口與原收據不符"] += 1
            continue
        if (refs.get("trace_status") not in {"isolated_tier_3", "partial"}
                or not leads.trace_wait_plan(row) or not (row.get("triage") or {}).get("classification")):
            skipped["不符自動回查條件"] += 1
            continue
        if any(t.get("trigger") == RETRY for t in row.get("requeued") or []):
            skipped["已重試"] += 1
            continue
        matches = direct[lid]
        if (len(matches) != 1 or matches[0]["status"] != "active"
                or matches[0].get("kind") != leads.trace_wait_plan(row)[0]):
            skipped["另有喚醒或等待待查"] += 1
            continue
        try:
            stamp = datetime.fromisoformat(end["at"])
            expires = datetime.fromisoformat(matches[0]["expires"]).date()
            if not stamp.tzinfo or expires <= today:
                raise ValueError
        except (ValueError, TypeError, KeyError):
            skipped["時間待查"] += 1
            continue
        if stamp.astimezone(TPE).date() >= today:
            skipped["未到次日"] += 1
            continue
        leads.requeue_trace(store, lid, trigger=RETRY, reason="僅再試一次公開原件，換入口或解析器，保留原事件等待")
        result.append(lid)
    return {"input": len(result) + sum(skipped.values()), "requeued": result, "skipped": dict(skipped)}

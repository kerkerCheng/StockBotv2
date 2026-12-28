"""唯讀。對回預篩輸入、現行原件與等待，讓研究者合讀。沒有派工或關閉等待的權限。"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
import json
from pathlib import Path
import re
import unicodedata

from engine_b import event_watch as ew, lead_state
from engine_b.discovery import TPE

HEARTBEAT = Path(__file__).resolve().parents[1] / "library/private/heartbeat"
_QUEUE_FIELDS = frozenset({"trace_requeued_at", "trace_requeue_trigger",
                           "trace_trigger_event_ref", "trace_trigger_watch_ref"})


def _source(row, *, source_version=2):
    # 第一版把排回追源也算成換原件。保留舊批的核法，新批只排除四個排隊欄。
    refs = row.get("refs") or {}
    return lead_state.digest([lead_state.evidence_version(row), lead_state.public_original(row),
        lead_state.given(row), row.get("entities"), row.get("source_class"), row.get("form_type"),
        row.get("first_seen"), {k: v for k, v in refs.items()
                                if (k.startswith("trace_") or k == "storage_permission")
                                and (source_version == 1 or k not in _QUEUE_FIELDS)}])


def changed_source(lead, updates):
    """覆寫前用交接本身的原件定義比對。變更只留舊版指紋，不複製原件內容。"""
    before = _source(lead)
    after = _source(dict(lead, refs={**(lead.get("refs") or {}), **updates}))
    return before if before != after else None


def _question(watch, condition, leads, *, source_version=2):
    origin = watch.get("wake_lead")
    return lead_state.digest([condition, _source(leads.get(origin) or {}, source_version=source_version) if origin else None,
        *(watch.get(k) for k in (
            "watch_id", "kind", "created_at", "source_ref", "condition_role", "wake_lead", "wake_reading",
            "wake_pq2", "wake_brief", "disproof_ref", "hypothesis_ref", "fact", "fact_check_ref",
            "entities", "expires", "until", "node", "quote_locator", "check_frequency", "action_48h"))])


def _document(row, feeds, at, *, source_version=2, captured=None):
    """只給本機合讀的觸發文件。原問題、回撈、轉述與外送不由此放行。"""
    from urllib.parse import urlsplit

    from engine_b.early_research import public_url

    original = _source(row, source_version=source_version)
    if lead_state.public_original(row):
        return original, True
    feed = feeds.get(row.get("source"))
    if (not feed or captured == original or row.get("source_class") != "primary" or not feed["company_id"]
            or row.get("company_id") != feed["company_id"] or not public_url(feed["url"])
            or not lead_state.original_limits_ok(row) or urlsplit(row["url"]).netloc != feed["host"]):
        return original, False
    try:
        from identity.registry import get_registry

        if (not lead_state.verified_first_seen(row, at)
                or not get_registry().has_company(feed["company_id"])):
            return original, False
    except (OSError, ValueError, TypeError, KeyError, OverflowError):
        return original, False
    # 只有取文前也核過同一登記的批次能相符。舊批及原題指紋照舊，不補簽。
    return lead_state.digest(["primary_page", original, feed]), True


def snapshot(pairs, leads):
    """取文前先列出分母，沒有取文方法也留逐筆鍵。只放原批次，不另寫帳。"""
    from engine_b import semantic_prescreen as sp

    feeds = sp.primary_page_feeds()
    keys = [[p["watch"]["watch_id"], p["lead_id"], _question(p["watch"], p["condition"], leads)] for p in pairs]
    at = datetime.now(timezone.utc)
    return {"at": at.isoformat(), "pairs": keys, "source_version": 2,
            "sources": {k: _document(leads.get(k) or {}, feeds, at)[0] for k in {r[1] for r in keys}}}


def _receipt(watch, key, start, end):
    # 舊研究收據沒有題文與原件雙指紋，只能顯示同鍵、同窗有逐件記錄。
    stamps = []
    for item in [*(watch.get("wake_judgments") or []), *(watch.get("judgments") or []), watch.get("judgment")]:
        if not isinstance(item, dict) or item.get("lead_id") != key or item.get("touches") not in ("yes", "no"):
            continue
        try:
            at = datetime.fromisoformat(item["at"])
            if start <= at <= end:
                stamps.append(at)
        except (KeyError, ValueError, TypeError):
            continue
    return len(stamps)


def _requeued_wake(watch, stamp):
    """已消化的日期等待保有原喚醒。會再啟用的等待，取包住重排時刻的唯一一次。"""
    if watch["kind"] == "date" or (watch.get("woken_by") or {}).get("recheck_on"):
        return watch["woken_by"] if watch["status"] == "consumed" else None
    event, = (r for r in watch["reactivations"]
              if datetime.fromisoformat(r["at"]) >= stamp >= datetime.fromisoformat(r["woken_by"]["at"]))
    if datetime.fromisoformat(event["at"]) > datetime.now(timezone.utc):
        return None
    return event["woken_by"]


def same_target(lead, watch):
    """有明示追源目標時，沿用原本停放的種類、別名和目標規則。舊收據缺欄時不猜新公司。"""
    from engine_b.leads import trace_wait_plan

    refs = lead.get("refs") or {}
    if not {"trace_trigger_kind", "trace_trigger_entities"}.intersection(refs):
        return True
    plan = trace_wait_plan(lead)
    if not plan:
        return False
    kind, targets = plan
    if kind == "primary_source_signal":
        kind = "entity_filing_signal"
    return kind == watch["kind"] and targets == sorted(watch.get("entities") or [])


def same_date(lead, watch):
    """比對明示的回查日，不把重新停放以前提及的舊公告日期當作這次的到日。"""
    if watch.get("kind") != "date" and not watch.get("until"):
        return True
    trigger = (lead.get("refs") or {}).get("trace_next_trigger") or ""
    if watch.get("kind") in ew.SCREENED_WAKE_KINDS:
        promised = ew.recheck_date(trigger)
        return bool(promised and str(promised) == watch["until"])
    if not ew.condition_dates(trigger):
        return True
    try:
        dates = [watch["created_at"], *(r["at"] for r in watch.get("retargets", ())),
                 *(t["at"] for t in lead.get("transitions", ()) if t.get("to") == "parked")]
        stamps = [datetime.fromisoformat(t) for t in dates]
        if any(t.tzinfo is None for t in stamps):
            return False
        registered = max(stamps).astimezone(TPE).date()
        expected = ew.next_declared_date(trigger, today=registered)
        due = date.fromisoformat(watch["until"])
        return due == expected if expected else due > registered
    except (TypeError, KeyError, ValueError):
        return False


def query_key(text):
    return " ".join(str(text or "").split()).casefold()


def _query_parts(text):
    """只拆出可逐字核對的條件。不用這個結果把模型改寫的語意判成正確。"""
    raw = unicodedata.normalize("NFKC", query_key(text))
    raw = re.sub(r"""["'「」“”()\[\]{}|+,;，；]""", " ", raw)
    scope = set()

    def collect(match):
        op, value = match.groups()
        scope.add((op, value))
        return " "

    raw = re.sub(r"(?<!\S)(-?(?:site|filetype|ext|after|before|source|domain|inurl|intitle|intext)):\s*(\S+)", collect, raw)
    topic = " ".join(word for word in raw.split() if word not in {"or", "and", "not"})
    return topic, frozenset(scope)


def public_question(lead):
    """內部點名能有明示公開的問題。若明列原件卻不是公開網址，暫緩整題。"""
    from engine_b.early_research import public_access, public_text, public_url

    refs = lead.get("refs") or {}
    trigger = refs.get("trace_next_trigger")
    return (public_access(refs) and (not trigger or public_text(trigger, for_search=True))
            and ("trace_original_url" not in refs or public_url(refs["trace_original_url"])))


def previous_queries(lead, watch):
    """記錄舊題與現題間實際改了哪些限定，額外的搜尋修飾不能掩蓋這個差異。"""
    trigger = str((lead.get("refs") or {}).get("trace_next_trigger") or "").strip()
    hint = _query_parts((watch.get("poll") or {}).get("query_hint"))
    now = [_query_parts(trigger[:200]), _query_parts(trigger)]
    old = set()
    for row in lead.get("trace_history", ()):
        text = str(row.get("trace_next_trigger") or "").strip()
        old.update((_query_parts(text), _query_parts(text[:200])))
    for row in watch.get("retargets", ()):
        prior = _query_parts(row.get("from_query_hint"))
        if prior != hint:
            old.add(prior)
    # 原題與自動提示可能共用主詞。優先核完整問題，避免截短提示的部分條件取代完整範圍。
    scopes = dict(now)
    return {(topic, limits, scopes.get(topic)) for topic, limits in old.difference(now) if topic or limits}


def previous_query(text, previous, *, hint=False):
    if not previous:
        return False
    topic, limits = _query_parts(text)
    for old_topic, before, after in previous:
        if topic != old_topic:
            continue
        if after is None or limits == before or limits & (before - after):
            return True
        # 提示可只提公司。實際以同一題文搜尋，必須能認出換過的條件，混用也不收。
        if not hint and not (after - before) <= limits:
            return True
    return False


def prior_query(lead, watch):
    query = (watch.get("poll") or {}).get("query_hint")
    return previous_query(query, previous_queries(lead, watch), hint=True)


def poll_question(watch, leads):
    """出題、收件及交接共用同一版等待與原件。排回的四個欄不改題。"""
    poll = watch.get("poll") or {}
    origin = leads.get(watch.get("wake_lead")) or {}
    return _question(watch, [poll.get("query_hint"), poll.get("eligible"),
                             watch.get("retargets"), origin.get("trace_history")], leads)


def poll_proof(question, hit, queries):
    """只帶實查詞的指紋。連結、當次查詢及原題缺一不可，舊紀錄不補簽。"""
    return lead_state.digest([question, hit["run_id"], hit["session_id"], hit["at"], hit["url"], queries])


def _same_question(lead, watch, since):
    """等待識別可能沿用。自最早的命中起，不能有換題、改標的或改查核來源的紀錄。"""
    def changed(entry):
        return any((k.startswith("trace_") and k not in _QUEUE_FIELDS)
                   or k in ("early_question", "early_source") for k in entry)

    return (("content_updated_at" not in lead or datetime.fromisoformat(lead["content_updated_at"]) <= since)
            and all(datetime.fromisoformat(r["at"]) < since for r in watch.get("retargets", []))
            and all(datetime.fromisoformat(r["at"]) < since or not changed(r)
                    for r in lead.get("trace_history", [])))


def hit_matches_question(watch, hit, lead):
    """判讀清單與研究交接共用。未附當時查詢的舊批只採可查證的沿革。"""
    try:
        found = datetime.fromisoformat(hit["at"])
        if not (public_question(lead) and same_target(lead, watch) and same_date(lead, watch)
                and not prior_query(lead, watch) and _same_question(lead, watch, found)
                and datetime.fromisoformat(watch["created_at"]) <= found):
            return False
        if "query_proof" not in hit and "query_refs" not in hit:
            return True
        queries = hit["query_refs"]
        version = poll_question(watch, {lead["lead_id"]: lead})
        return bool(queries and hit["query_proof"] == poll_proof(version, hit, queries))
    except (TypeError, KeyError, ValueError, AttributeError):
        return False


def _poll_reference(watch, wake, lead):
    """公開輪詢網址須同時對回同筆命中及叫醒它的這次判讀。只交來源，不轉送任何引文、預篩或筆記。"""
    from engine_b.early_research import public_url

    wid, url = watch["watch_id"], wake.get("url")
    unknown = {"matched": False, "kind": "poll_hit", "watch_id": wid}
    if not public_url(url):
        return unknown
    hits = [hit for hit in watch["poll"]["hits"] if hit.get("url") == url]
    if len(hits) != 1:
        return unknown
    hit, = hits
    judgment = hit.get("judged") or {}
    found_at = datetime.fromisoformat(hit["at"])
    if (judgment.get("touches") != "yes" or judgment.get("at") != wake["at"]
            or not hit_matches_question(watch, hit, lead)
            or found_at > datetime.fromisoformat(wake["at"])):
        return unknown
    return {"matched": True, "kind": "poll_hit", "watch_id": wid, "at": wake["at"], "url": url}


def requeued_files(lead, watches, sources):
    """只交本次核對過的文件識別、公開命中或到日回查。逐件紀錄不能證明已核現版。"""
    refs = lead.get("refs") or {}
    trigger = str(refs.get("trace_requeue_trigger") or "")
    unknown = {"matched": False}
    if not trigger.startswith("event_watch:"):
        last = lead.get("requeued")
        if isinstance(last, list) and last and isinstance(last[-1], dict):
            if last[-1].get("watch_id") or str(last[-1].get("trigger")).startswith("event_watch:"):
                return unknown
        return None
    try:
        wid = trigger.removeprefix("event_watch:")
        latest = lead["requeued"][-1]
        if (not wid or latest["trigger"] != trigger or latest["watch_id"] != wid or latest["from_status"] != "parked"
                or refs["trace_trigger_watch_ref"] != wid or latest["at"] != refs["trace_requeued_at"]):
            return unknown
        watch, = (w for w in watches if w["watch_id"] == wid)
        if (watch["wake_lead"] != lead["lead_id"] or sources.get(lead["lead_id"]) != lead
                or watch["kind"] not in ew.TRACE_WATCH_KINDS or not same_target(lead, watch)):
            return unknown
        ref = refs["trace_trigger_event_ref"]
        stamp = datetime.fromisoformat(latest["at"])
        if stamp > datetime.now(timezone.utc):
            return unknown
        wake = _requeued_wake(watch, stamp)
        if not wake:
            return unknown
        start = datetime.fromisoformat(wake["at"])
        created = datetime.fromisoformat(watch["created_at"])
        day = start.astimezone(TPE).date()
        if (not datetime.fromisoformat(lead["first_seen"]) <= created <= start <= stamp
                or day > date.fromisoformat(watch["expires"])
                or (wake["kind"] != "poll_hit" and not _same_question(lead, watch, start))):
            return unknown
        recheck = wake.get("recheck_on")
        if recheck and (not ew.due_with_event(watch, stamp.astimezone(TPE).date())
                        or recheck != watch["until"] or not same_date(lead, watch)):
            return unknown
        if wake["kind"] in ("date", "poll_hit"):
            if prior_query(lead, watch) or not same_date(lead, watch):
                return unknown
            if ref != f"watch:{wid}" or wake.get("lead_id") or wake.get("matched"):
                return unknown
            if wake["kind"] == "poll_hit":
                if wake["wake_lead"] != lead["lead_id"]:
                    return unknown
                return _poll_reference(watch, wake, lead)
            if ((watch["kind"] != "date" and not recheck) or date.fromisoformat(watch["until"]) > day
                    or wake.get("wake_lead", lead["lead_id"]) != lead["lead_id"]):
                return unknown
            return {"matched": True, "kind": "date", "watch_id": wid, "until": watch["until"]}
        if (wake["wake_lead"] != lead["lead_id"] or wake["kind"] != watch["kind"]
                or wake["kind"] not in ew.SCREENED_WAKE_KINDS or ref != "lead:" + wake["lead_id"]):
            return unknown
        episode = dict(watch, woken_by=wake)
        keys = ew.episode_leads(episode)
        if not keys or ("matched" in wake and keys != wake["matched"]):
            return unknown
        pending = ew.pending_leads(episode)
        recorded = [k for k in keys if k not in pending]
        for k in keys:
            if not re.fullmatch(r"lead_[0-9a-f]{32}", k) or sources[k]["lead_id"] != k:
                return unknown
            doc = sources[k]
            seen = datetime.fromisoformat(doc["first_seen"])
            # 同次可以陸續到件。收件前的判讀不屬於這份文件。舊線索若在等待後才初篩也能叫醒。
            cutoff = start if k == keys[0] else stamp
            if seen > cutoff:
                return unknown
            if seen < created:
                triaged = datetime.fromisoformat((doc.get("triage") or {})["decided_at"])
                if not created <= triaged <= cutoff:
                    return unknown
            if _receipt(watch, k, max(start, seen), stamp) != int(k in recorded):
                return unknown
        if "matched" not in wake:  # 舊版只記第一份，不推論當時只有一份。
            return {"matched": False, "first": keys[0]}
        return {"matched": True, "first": keys[0], "pending": pending, "recorded": recorded,
                **({"recheck_on": recheck} if recheck else {})}
    except (AttributeError, IndexError, KeyError, TypeError, ValueError, OverflowError):
        return unknown


def reconcile(batch, watches, leads, *, directory, now):
    """只讀輸入，不讀分流答案或預篩結果。任一題查不到絕不以同批其他件代答。"""
    from engine_b import semantic_prescreen as sp

    book = dict(batch["handoff"])
    captured = book.pop("input_digest")
    if not batch["run_id"] or captured != lead_state.digest([batch["run_id"], batch["counts"], batch["items"], book]):
        raise ValueError("預篩輸入已變")
    source_version = book.get("source_version", 1)
    if type(source_version) is not int or source_version not in (1, 2):
        raise ValueError("原件核對版本不符")
    start = datetime.fromisoformat(book["at"])
    if start.tzinfo is None or start > now or start.astimezone(TPE).date().isoformat() != batch["run_date"]:
        raise ValueError("批次時間不符")
    registry = {w["watch_id"]: w for w in watches}
    keys = {(w, k): version for w, k, version in book["pairs"]}
    if (len(registry) != len(watches) or len(keys) != len(book["pairs"])
            or len(keys) != batch["counts"]["candidates"]):
        raise ValueError("等待或文件數量不符")
    groups = defaultdict(list)
    for row in batch["items"]:
        pair = row["watch_id"], row["lead_id"]
        if pair not in keys:
            raise ValueError("額外的配對")
        groups[pair].append(row)
    if len(groups) + sum(batch["counts"][k] for k in ("no_fetcher", "no_text", "fetch_time_limit")) != len(keys):
        raise ValueError("缺件數量不符")
    size, overlap = batch["segment_chars"], batch["overlap_chars"]
    if type(size) is not int or type(overlap) is not int or not 0 <= overlap < size:
        raise ValueError("分段設定錯誤")
    bodies, details, receipts = {}, defaultdict(dict), Counter()
    missing = defaultdict(list)
    feeds = sp.primary_page_feeds()
    documents = {k: _document(leads.get(k) or {}, feeds, start, source_version=source_version,
                              captured=book["sources"].get(k)) for k in {k for _, k in keys}}
    for (wid, key), version in keys.items():
        doc = details[key]
        rows, w, lead = groups.get((wid, key)), registry.get(wid), leads.get(key)
        # 是否有對應處置、今天能否安全共讀是兩個問題。只數鍵，不揭露舊答案。
        count = _receipt(w, key, start, now) if w else 0
        receipts["single" if count == 1 else "multiple" if count else "absent"] += 1
        if not count:
            missing[key].append(wid)
        if not rows:
            doc[wid] = "未取文"
            continue
        fingerprint, readable = documents[key]
        if not w or not lead or not readable:
            doc[wid] = "限制或原件待核"
            continue
        if w.get("wake_lead") and not lead_state.public_original(leads.get(w["wake_lead"]) or {}):
            doc[wid] = "原題限制待核"
            continue
        condition = w.get("condition") if w.get("kind") == ew.SEMANTIC_KIND else sp.wake_condition(w, leads)
        if (not condition or version != _question(w, condition, leads, source_version=source_version)
                or lead["lead_id"] != key or book["sources"][key] != fingerprint
                or any(r["condition"] != condition for r in rows)):
            doc[wid] = "題文或來源已變"
            continue
        digest = rows[0]["text_sha256"]
        if key not in bodies:
            page = None if lead_state.public_original(lead) else fingerprint
            # 官網原文必須使用這一批當時取得的那一份。相同文字在後一批出現也不能補簽。
            proof = book.get("pages", {}).get(key) if page else None
            bodies[key] = digest, sp.verified_body(directory, key, lead, digest, page_source=page,
                                                  page_receipt=proof)
        original, text = bodies[key]
        if not text or original != digest or any(r["text_sha256"] != digest for r in rows):
            doc[wid] = "原文版本未核"
            continue
        spans = sp.segment_spans(len(text), size, overlap)
        if len(spans) != len(rows) or any(
                r["segments"] != len(spans) or r["segment"] != (i if len(spans) > 1 else None)
                or (r["start"], r["end"]) != span for i, (r, span) in enumerate(zip(rows, spans), 1)):
            doc[wid] = "分段缺漏"
            continue
        if count:
            doc[wid] = "同鍵有紀錄" if count == 1 else "重複待核"
        elif w.get("status") == "fired" and key in ew.pending_leads(w):
            doc[wid] = "仍在原等待"
        else:
            doc[wid] = "另核下游承接"
    counts = Counter(status for d in details.values() for status in d.values())
    return {"run_id": batch["run_id"], "input_digest": captured, "pairs": len(keys),
            "counts": dict(counts), "receipts": dict(receipts), "documents": dict(details),
            "missing_receipts": dict(missing)}


def _reading(batch, watches, result, requested):
    """合併載入與相同題文，逐份保留原鍵、可讀範圍、另批待判和歸屬。"""
    from engine_b.impact import pending_owners

    if not requested or len(set(requested)) != len(requested) or not all(requested):
        raise ValueError("文件名單空白或重複")
    docs = {key: result["documents"][key] for key in requested}
    allowed = ("仍在原等待", "另核下游承接", "重複待核", "同鍵有紀錄")
    conditions, versions = {}, {}
    for row in batch["items"]:
        key, wid = row["lead_id"], row["watch_id"]
        if key not in docs or docs[key][wid] not in allowed:
            continue
        if conditions.setdefault(wid, row["condition"]) != row["condition"]:
            raise ValueError("同題資料不一致")
        if versions.setdefault(key, row["text_sha256"]) != row["text_sha256"]:
            raise ValueError("文件版本不一致")
    owners = pending_owners([w for w in watches if w["watch_id"] in conditions])
    unseen = {w["watch_id"]: set(ew.pending_leads(w)) for w in watches if w["watch_id"] in owners}
    parts = {}
    for key, questions in docs.items():
        ids = [wid for wid, status in questions.items() if status in allowed]
        if any(wid not in conditions for wid in ids):
            raise ValueError("缺原題")
        parts[key] = dict(questions=questions, condition_ids=ids, text_sha256=versions.get(key),
                          also_pending=result["also_pending"].get(key, []),
                          missing_receipts=result["missing_receipts"].get(key, []),
                          review_tickers={wid: owners[wid] for wid in ids if key in unseen.get(wid, ())})
    return parts, conditions


def current(day, folder=HEARTBEAT, *, document=None):
    from engine_b import leads

    def read(name):
        return json.loads((folder / f"{name}_{day}.json").read_text(encoding="utf-8-sig"))

    batch, run = read("prescreen_batch"), read("daily_run")
    if (not run.get("run_id") or batch["run_id"] != run["run_id"] or batch["run_date"] != str(day)
            or run["date"] != str(day) or batch["schema"] != "prescreen-batch-v2"
            or run.get("integrity_violation") or run.get("pre_loop_error")):
        raise ValueError("同日同輪輸入未核")
    # 寫入端 17_finalize 已經釋鎖，17b 就能啟動研究。後面的心跳／送達不影響這一批原件。
    steps = {s["key"]: s["status"] for s in run["steps"]}
    if run["status"] not in ("running", "completed") or any(
            steps.get(k) != "ok" for k in ("10a_prescreen_prepare", "10b_integrity_after_prescreen", "17_finalize")):
        raise ValueError("預篩尚未交接")
    released = datetime.fromisoformat(run["writer_lock"]["released_at"])
    end = datetime.fromisoformat(run["finished_at"]) if run["status"] == "completed" else released
    if not datetime.fromisoformat(run["started_at"]) <= datetime.fromisoformat(
            batch["handoff"]["at"]) <= released <= end <= datetime.now(timezone.utc):
        raise ValueError("批次不在當輪期間")
    watches = ew.load_watches(require_existing=True)["watches"]
    result = reconcile(batch, watches, leads.load()["leads"], directory=folder.parent / "semantic_text",
                       now=datetime.now(timezone.utc))
    # 同一原件另有前輪未判的等待，也要交回原佇列。只給識別，不讀標旗，也不併入本輪分母。
    pending = defaultdict(list)
    for w in watches:
        if w.get("status") == "fired":
            for key in ew.pending_leads(w):
                if key in result["documents"] and w["watch_id"] not in result["documents"][key]:
                    pending[key].append(w["watch_id"])
    result["also_pending"] = dict(pending)
    if document is not None:
        keys = [document] if isinstance(document, str) else document
        parts, conditions = _reading(batch, watches, result, keys)
        result["conditions"] = conditions
        result["review_note"] = "僅列這份文件仍待判的語意問題和能核對的現行個股敘事。空列仍須照原題查。"
        if isinstance(document, str):
            result["also_pending"] = parts[document]["also_pending"]
            result["review_tickers"] = parts[document]["review_tickers"]
            result["condition_ids"] = parts[document]["condition_ids"]
            result["text_sha256"] = parts[document]["text_sha256"]
        else:
            # 全輪分母另見概況。這裡只回本次點名的文件，不把其他文件的可讀題文借來。
            return dict(run_id=result["run_id"], input_digest=result["input_digest"],
                        conditions=conditions, documents=parts,
                        note="只按各文件的 condition_ids 取題文。其餘及跨輪題回原入口。空列仍須查。",
                        requested_pairs=sum(len(p["questions"]) for p in parts.values()))
    return result


def summary(day, folder):
    """與正式結帳分離。缺席不能當作沒有題目，錯誤不阻擋原來的寄送。"""
    try:
        result = current(day, folder)
        result["document_count"] = len(result.pop("documents"))
        result.pop("also_pending")
        result.pop("missing_receipts")
        return result
    except Exception as exc:
        return {"problem": type(exc).__name__}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--document", nargs="+", action="extend", help="一份或多份原件的逐題交接")
    args = parser.parse_args()
    try:
        keys = args.document or []
        result = current(datetime.now(TPE).date(), document=keys[0] if len(keys) == 1 else args.document)
        if len(keys) > 1:
            print(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
            return 0
        docs = result.pop("documents")
        if keys:
            result["questions"] = docs[keys[0]]
            result["missing_receipts"] = result["missing_receipts"].get(keys[0], [])
        else:
            sizes = {k: len(v) + len(result["also_pending"].get(k, [])) for k, v in docs.items()}
            result["multi"] = {k: n for k, n in sizes.items() if n > 1}
            result["check"] = {k: [w for w, state in v.items() if state != "同鍵有紀錄"]
                               for k, v in docs.items() if any(s != "同鍵有紀錄" for s in v.values())}
        print(json.dumps(result, ensure_ascii=False))
    except (ValueError, KeyError, TypeError, OSError, AttributeError) as exc:
        print(f"逐題交接未核（未有對版批次或文件，{type(exc).__name__}），照原等待和研究佇列逐件查")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

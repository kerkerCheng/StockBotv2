"""與短版同輪凍結。APP、實寄重放只能讀當時那一份，不從今天的帳回填。"""
from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from datetime import date
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

from crons import additions
from engine_b import early_research as early
from engine_b import event_watch
from engine_b.research_evidence import clean, document_source as source
from engine_b.intake_review import given

FIELDS = ("name", "status", "change", "question", "confirm", "disproof", "date", "next", "source", "url",
          "checked", "evidence", "conditions", "context")


def _date_label(watch):
    # 用卡片上的日期核實是否會在沒有新文件時叫醒原題，避免把回查日誤標為到期日。
    if watch["kind"] == "date" or event_watch.due_with_event(watch, early.wait_date(watch)):
        return "回查日"
    return "等待到期日"


def _conditions(row):
    return " ／ ".join(s for c in (row or {}).get("confirm") or []
                    if isinstance(c, dict) and (s := clean(c.get("condition"))))


def _original_disproof(card, row, add, skipped):
    """薄卡假設與正式敘事是兩種問題。只帶同版原句，不把條件當成已發生的事。"""
    ticker, brief = row.get("ticker"), row.get("brief_id")
    if not brief or getattr(add, "path_versions", {}).get(ticker) != brief:
        return
    key = (ticker, row.get("company_id"), brief)
    lines = []
    for raw in getattr(add, "brief_disproof", {}).get(key, ()):
        text = clean(raw)
        if not text or text != " ".join(raw.split()):
            skipped["原敘事反證文字待核"] += 1
        elif text not in lines:
            lines.append(text)
    if card["disproof"] in lines:
        lines.remove(card["disproof"])
        card["disproof"] += "（原敘事也列為反證）"
    if lines:
        card["original_disproof"] = lines


def _missing_label(row):
    prefix = "A 軌假設 · " if row.get("track") == "a_track" and row.get("declared") == "missing" else ""
    return prefix + "缺 " + clean(row.get("missing_label") or "X")


def _subjects(board, day, add, missing, skipped):
    """只接名冊可核的本版。不替未核缺口或多主體猜測研究理由。"""
    from identity.registry import get_registry
    from webapp.contracts import board_rows

    if board.get("as_of") is not None or board.get("today") != str(day):
        return {}
    registry = get_registry()
    result = {}
    seen = set()
    for r in board_rows(board):
        cid, t = r.get("company_id"), r.get("ticker")
        if cid in seen:
            skipped["薄卡主體不唯一"] += 1
            result[cid] = None
            continue
        seen.add(cid)
        if not cid or not t or registry.company_id_for_ticker(t) != cid or additions.version_mismatch(add, r):
            continue
        if r.get("declared") == "missing" and cid not in missing:
            continue
        if not r.get("brief_id") and r not in (board.get("no_narrative") or []):
            continue
        result[cid] = r
    return result


def _bind(card, row, day):
    from webapp.contracts import early_owner, early_subject

    card["owner"] = early_owner(row, day)
    card["subject"] = early_subject(row, day)
    # 持有分組不取代研究判斷。沿用候選板的門與宣告，不自行重判。
    declared = row.get("declared")
    why = ""
    if row.get("gate_blocked_at") or row.get("side") in ("gate_blocked", "precondition_failed"):
        why = "起始門未過 · " + (clean(row.get("gate_blocked_at")) or "卡點待核")
    elif declared == "pass":
        why = "研究暫不看好"
    elif declared == "open":
        why = "現行研究 · " + (clean(row.get("track_label")) or "分軌待核")
    elif not row.get("brief_id"):
        why = "尚無現行敘事"
    if declared != "missing":
        card["status"] = row["ticker"] + " · " + card["status"]
    reason = clean(row.get("reason_story")) or clean(row.get("reason"))
    card["context"] = "｜".join(filter(None, [why, reason]))


def project(store, watches, board, add, *, verified=None, mentions=None):
    from crons.brief_research import verify_early

    watches = list(watches)
    cases, omitted = verified or verify_early(store, watches, add.until)
    skipped = omitted.copy()
    cards, used = [], set()
    missing = {}
    day = add.until.astimezone(early.TPE).date()
    groups = board.get("groups", {})
    # 分組互斥。已持有仍可能有研究缺口，這裡不揭露持有狀態，也不移動原候選。
    rows = list(groups.get("missing", []))
    rows.extend(r for r in groups.get("held", []) if r.get("declared") == "missing")
    by_id = defaultdict(list)
    for watch in watches:
        if watch.get("watch_id"):
            by_id[watch["watch_id"]].append(watch)
    for r in rows:
        if additions.version_mismatch(add, r):
            skipped["缺 X 敘事待對版"] += 1
            continue
        w = r.get("watch") or {}
        try:
            # entities 是要讀誰的文件，wake_brief 才是要重看的公司。
            live, = by_id[w["watch_id"]]
            entities = live.get("entities")
            if live.get("kind") in event_watch.ENTITY_MATCH_KINDS and (
                    not isinstance(entities, list) or not entities
                    or not all(isinstance(e, str) and e and e == e.strip() for e in entities)):
                raise ValueError
            if (not r.get("company_id") or not r.get("ticker") or live.get("status") != "active"
                    or live.get("wake_brief") != r["company_id"] or live.get("kind") not in event_watch.WAKE_BRIEF_KINDS
                    or any(w.get(k) != live.get(k) for k in ("status", "until", "expires"))
                    or early.wait_date(live) <= day
                    or (live.get("until") and not day < date.fromisoformat(live["until"]) <= date.fromisoformat(live["expires"]))):
                raise ValueError
        except (KeyError, ValueError, TypeError):
            skipped["缺 X 等待待核"] += 1
            continue
        missing[r["company_id"]] = r
    subjects = _subjects(board, day, add, missing, skipped)
    for x, (result, problem) in cases.values():
        row = store["leads"][x["lid"]]
        q, end = x["question"], x["end"]
        followup = x.get("followup")
        last = x["last"] if followup else None
        if problem:
            # 不帶回舊答案、網址或猜測的公司。另有同版公開追查時只展示那筆收據。
            question = clean(q["early_question"])
            if not question:
                skipped["文字未核"] += 1
                continue
            blank = dict.fromkeys(FIELDS, "")
            label = _date_label(x["watch"])
            blank.update(name="待驗問題", question=question, status=f"原件待核 · {problem} · {label} {x['due']}",
                         date_label=label,
                         date=x["due"], next="重核本次查核用的原件與版本", kind="early",
                         fresh=additions._inside(end["at"], add.since, add.until))
            if followup:
                blank.update(followup, name=question, status=f"原提問無公開連結 · 僅列追查 · {last['action']}",
                             fresh=additions._inside(last["at"], add.since, add.until))
            elif x.get("can_follow") and x["todo"] and not x["attempt"]:
                # 僅說明共用查核確認可追、尚無首查的原題，不推斷何時派到。
                blank.update(status=f"原提問無公開連結 · 待主動追查 · {label} {x['due']}",
                             next="查公開原件，核對版本與反證")
            cards.append(blank)
            continue
        headline, _, change = result["note"].partition("｜")
        label, url = x["document"]
        # 先核整篇涉及的公司，不能只剩一家公司在缺 X 就把新聞歸給它。
        declared = given(row)
        explicit = row.get("company_id") or (row.get("refs") or {}).get("radar_company_ids")
        subject = subjects.get(declared[0]) if explicit and len(declared) == 1 else None
        owner = missing.get(declared[0]) if explicit and len(declared) == 1 else None
        if owner and board.get("today") and subject is not owner:
            owner = None
        status = "早期待驗"
        if owner:
            status = f"{owner['ticker']} · {_missing_label(owner)}"
            wait = owner["watch"]
            status += (" · 主等待 " + wait["until"] if wait.get("until")
                       else " · 主等待到期 " + str(wait.get("expires") or "待核"))
        if x["watch"]["kind"] != "date":
            status += " · 等新文件"
        if "research_evidence_version" not in end:
            status += " · 舊件未留原件版號"
        stamp = (last or end)["at"]
        changed = additions._inside(stamp, add.since, add.until)
        action = last["action"] if last else ("待主動追查" if x["todo"] else "等事件")
        if x.get("attempt") and not last:
            action = "上次追查待核 · " + ("待主動追查" if x["todo"] else x["attempt"]["action"])
        name = clean(headline) if change else ""
        question = clean(q["early_question"])
        card = dict(name=name or question, status=clean(status) + " · " + action,
                    change=clean(change or headline), question=question, conditions=_conditions(owner),
                    context=clean(owner.get("reason_story") or owner.get("reason")) if owner else "",
                    confirm=clean(early.confirmation(q)), disproof=clean(q["early_disproof"]),
                    date=x["due"], date_label=_date_label(x["watch"]),
                    next=followup["next"] if last else clean(q["next"]), source=label, url=url,
                    checked=followup["checked"] if last else "", evidence=followup["evidence"] if last else "",
                    fresh=changed, kind="early")
        if not all(card[k] for k in ("name", "question", "disproof", "next")):
            skipped["文字未核"] += 1
            continue
        if subject:
            _bind(card, subject, day)
            _original_disproof(card, subject, add, skipped)
        cards.append(card)
        if mentions is not None and not last:
            # 只在本次組稿傳遞原卡、原題與全文，不在交付資料放內部識別。
            mentions.append((card, x["lid"], result["note"]))
        if owner:
            used.add(owner["company_id"])
    # 缺 X 只列原研究，不自行賦予 A 假設。當日舊案與公司合讀時保留另一個期限。
    for cid, row in missing.items():
        why = clean(row.get("reason_story") or row.get("reason"))
        w = row["watch"]
        if cid in used:
            continue
        if not why:
            skipped["缺 X 敘事待核"] += 1
            continue
        live, = by_id[w["watch_id"]]
        status = _missing_label(row) + ("" if live["kind"] == "date" else " · 等新文件")
        cards.append(dict(name=clean(row["ticker"]), status=status,
                          change=why, question="", confirm="", disproof="",
                          date=early.wait_date(live).isoformat(), date_label=_date_label(live),
                          next=clean(row.get("gate_blocked_at")), source="當日候選板 · 原敘事", url="",
                          checked="", evidence="", conditions=_conditions(row), context="", fresh=False, kind="missing"))
        if subjects.get(cid) is row:
            _original_disproof(cards[-1], row, add, skipped)
    cards.sort(key=lambda c: not c["fresh"])
    return dict(cards=cards, skipped=dict(skipped), pending=sum(x["todo"] for x, _ in cases.values()))


def brief(bundle, short, *, mentions=(), printed=None):
    active = [c for c in bundle["cards"] if c["kind"] == "early"]
    fresh = [c for c in active if c["fresh"]]
    lines = []
    if active:
        lines.append(f"**A 軌薄卡** 新增或更新 {len(fresh)}｜待主動查 {bundle['pending']}｜APP「每日」展開")
        for c in fresh[:2]:
            ref = next(((lid, note) for card, lid, note in mentions if card is c), None)
            if ref and short(ref[1], 118) == ref[1]:
                line = f"**A 軌待驗** {ref[1]}｜{short(c['status'], 52)}"
                if printed is not None:
                    printed[ref[0]] = line
                lines.append(line)
                continue
            lines.append(f"**{short(c['name'], 32)}** {short(c['checked'] or c['change'] or c['question'], 86)}"
                         f"｜{short(c['status'], 52)}")
        if len(fresh) > 2:
            lines.append(f"另有 {len(fresh) - 2} 則更新，見每日薄卡")
    if bundle["skipped"]:
        lines.append(f"早期問題另核 {sum(bundle['skipped'].values())} 則｜" +
                     "、".join(f"{k} {v}" for k, v in bundle["skipped"].items()))
    return lines


def _digest(text):
    return hashlib.sha256(text.encode("utf8")).hexdigest()


def file_digest(folder, day):
    try:
        return hashlib.sha256((folder / f"early_cards_{day}.json").read_bytes()).hexdigest()
    except OSError:
        return None


def freeze(path: Path, day, text, bundle):
    data = dict(day=str(day), brief_digest=_digest(text), **bundle)
    data["cards_digest"] = _digest(json.dumps(data["cards"], sort_keys=True))
    if "research" in data:
        data["research_digest"] = _digest(json.dumps(data["research"], sort_keys=True))
    with NamedTemporaryFile(mode="w", dir=path.parent, encoding="utf8", delete=False) as f:
        json.dump(data, f, ensure_ascii=False)
    tmp = Path(f.name)
    try:
        tmp.replace(path.with_name(f"early_cards_{day}.json"))
    finally:
        tmp.unlink(missing_ok=True)


def delivered(day, text, send):
    """APP 可以晚於寄送更新。只有完整收據能證明哪份文字真的送過。"""
    if not isinstance(send, dict) or send.get("date") != str(day) or send.get("status") != "sent":
        return False
    receipt = send.get("receipt")
    if not isinstance(receipt, dict) or receipt.get("status") != "sent":
        return False
    total, sent = receipt.get("total_parts"), receipt.get("sent_parts")
    return (type(total) is int and total > 0 and type(sent) is int and total == sent
            and bool(text.strip()) and receipt.get("brief_digest") == _digest(text))


def sent_text(folder, day, send):
    if date.fromisoformat(str(day)).isoformat() != str(day):
        raise ValueError("日期格式不符")
    for base in (folder, folder / "sent"):
        try:
            text = (base / f"brief_{day}.md").read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError):
            continue
        if delivered(day, text, send):
            return text
    raise ValueError("短版與完整投遞收據未對上，拒絕標為實寄版")


def _preserve(path, body):
    with NamedTemporaryFile(mode="wb", dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        f.write(body)
    try:
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def preserve_sent(folder, day, record):
    """只有收尾需更新 APP 才保留原件。不能拿備份當新收據。"""
    dest = folder / "sent"
    text = (folder / f"brief_{day}.md").read_text(encoding="utf-8-sig")
    if not delivered(day, text, record):
        raise ValueError
    dest.mkdir(exist_ok=True)
    _preserve(dest / f"brief_{day}.md", text.encode("utf8"))
    if record.get("early_cards_digest"):
        raw = (folder / f"early_cards_{day}.json").read_bytes()
        if hashlib.sha256(raw).hexdigest() != record["early_cards_digest"]:
            raise ValueError
        _preserve(dest / f"early_cards_{day}.json", raw)


def _frozen(folder, day, text, send):
    name = f"early_cards_{day}.json"
    if send is None:
        raw = (folder / name).read_bytes()
    else:
        # 單純比對當前薄卡只要檔案指紋。要回到收尾之前的原件須有完整投遞證明。
        bases = (folder, folder / "sent") if delivered(day, text, send) else (folder,)
        for base in bases:
            try:
                raw = (base / name).read_bytes()
            except OSError:
                continue
            if send.get("early_cards_digest") == hashlib.sha256(raw).hexdigest():
                break
        else:
            raise ValueError
    value = json.loads(raw.decode("utf8"))
    if (value["day"] != str(day) or value["brief_digest"] != _digest(text)
            or value["cards_digest"] != _digest(json.dumps(value["cards"], sort_keys=True))):
        raise ValueError
    return value


def sent_focus(folder, day, send):
    """同批封存的逐檔提醒要在完整實寄版裡找得到。舊格式和缺件一律不去重。"""
    try:
        text = sent_text(folder, day, send)
        notices = _frozen(folder, day, text, send).get("focus_delivery")
        if not isinstance(notices, dict):
            return {}
        lines = {_digest(line) for line in text.splitlines()}
        return {t: n for t, n in notices.items() if isinstance(n, dict)
                and isinstance(n.get("line"), str) and n["line"] in lines}
    except (ValueError, TypeError, KeyError, OSError):
        return {}


def read(folder, day, text, *, send=None, market=None):
    if not text:
        return {}
    try:
        value = _frozen(folder, day, text, send)
        cards = []
        for c in value["cards"]:
            if c["kind"] not in {"early", "missing"} or type(c["fresh"]) is not bool:
                raise ValueError
            for key in FIELDS:
                if not isinstance(c[key], str):
                    raise ValueError
                if key in {"url", "evidence"}:
                    if c[key] and not early.public_url(c[key]):
                        raise ValueError
                elif c[key] != clean(c[key]):
                    raise ValueError
            item = {k: c[k] for k in (*FIELDS, "kind", "fresh")}
            if "original_disproof" in c:
                lines = c["original_disproof"]
                if (not isinstance(lines, list) or not lines
                        or any(not isinstance(s, str) or not s or s != clean(s) for s in lines)
                        or (c["kind"] == "early" and not (c.get("owner") and c.get("subject")))):
                    raise ValueError
                item["original_disproof"] = lines
            if "date_label" in c:
                if c["date_label"] not in {"回查日", "等待到期日"}:
                    raise ValueError
                item["date_label"] = c["date_label"]
            for key in ("owner", "subject"):
                if key not in c:
                    continue
                if c["kind"] != "early" or not re.fullmatch(r"sha256:[a-f0-9]{64}", c[key]):
                    raise ValueError
                item[key] = c[key]
            cards.append(item)
        result = {"cards": cards}
        if "**本輪查核**" in text:
            from crons.brief_research import reading, read_sources
            try:
                if value["research_digest"] != _digest(json.dumps(value["research"], sort_keys=True)):
                    raise ValueError
                result.update(research=reading(value["research"], day, text, send),
                              sources=read_sources(value["research"]))
                if send is not None and value["research"].get("run_id"):
                    result["run_id"] = value["research"]["run_id"]
                if market is not None:
                    from crons.brief_research import read_market
                    try:
                        market.update(read_market(value["research"], day))
                    except (ValueError, TypeError, KeyError, AttributeError):
                        pass  # APP 為缺少的影響對照另列未核，保留已核的明細。
            except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
                result["research_error"] = "同批查核明細未核對，請以短版已列內容為準。"
        return result
    except FileNotFoundError:
        if "**A 軌薄卡**" not in text and "**本輪查核**" not in text:
            return {}
    except (ValueError, TypeError, KeyError, OSError, AttributeError):
        pass
    if "**本輪查核**" in text:
        return {"error": "當日薄卡與查核明細未對上短版，請讀短版原文。"}
    return {"error": "當日薄卡與短版未核對，請讀短版原文。"}

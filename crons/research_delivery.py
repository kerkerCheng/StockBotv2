"""早上先讀改變與問題。只讀現行投影及來源帳，無網路、不補資料、不寫權威。"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta

from crons import additions
from engine_b import auto_deep, history_review, leads, todo_ledger as tl
from engine_b.early_research import public_access, public_research
from engine_b.intake_review import given


def _short(text, limit):
    # 不把外部文字變成通知標記或自動預覽。
    value = re.sub(r"(?:https?|directed)://\S+", "〔連結見原帳〕", str(text), flags=re.I).replace("@", "＠")
    value = re.sub(r"\bew_\d+(?:_\d{4}-\d\d-\d\d)?(?:[、,，/\s]+(?:ew_)?\d+(?:_\d{4}-\d\d-\d\d)?)*[：:]*", "", value)
    value = " ".join(value.split())
    if len(value) > limit and value.rfind("。", 0, limit) >= 36:
        value = value[:value.rfind("。", 0, limit) + 1]
    return additions._short(value.replace("`", "ʼ"), limit)


def _close(conn, ticker, today):
    from engine_c.history import price_series

    if conn is None:
        return "收盤未讀"
    try:
        rows = price_series(conn, ticker, as_of=today, start=today - timedelta(days=10))
        last = rows[-1]
        unit = last["quote_unit"]
        if not unit or last["close_raw"] is None:
            return "收盤未讀"
        label = f"{last['bar_date'][5:]} 收 {last['close_raw']:g} {unit}"
        if len(rows) > 1 and rows[-2]["quote_unit"] == unit:
            old, new = rows[-2]["close_adjusted"], last["close_adjusted"]
            if old and old > 0 and new and new > 0:
                label += f"（還原後 {new / old - 1:+.1%}）"
        return label
    except Exception:  # 單檔缺價不阻斷別檔
        return "收盤未讀"


def _layer_result(row):
    return (row.get("source") == "theme_scan:early" or (row.get("triage") or {}).get("layer_question")
            or (row.get("transitions") or [{}])[-1].get("early"))


def _recent(store, add, *, withheld=None, visible=None, verified=None, details=None, dispositions=None):
    """只認本期實際轉移到終局的查核，不印原始社群貼文與猜測。"""
    from crons.brief_research import reference

    for lid, r in store["leads"].items():
        if r.get("source") == tl.DEEP_DIVE_SOURCE or r.get("status") not in {"parked", "applied", "action_prepared"}:
            continue
        end = (r.get("transitions") or [{}])[-1]
        if end.get("to") != r["status"] or not additions._inside(end.get("at"), add.since, add.until):
            continue
        refs = r.get("refs") or {}
        if _layer_result(r) and not public_research(refs):
            if withheld is not None:
                withheld.setdefault("公開條件未核", []).append(lid)
            continue
        if visible is not None:
            if lid not in visible:
                continue
            result = visible[lid]
        elif end.get("research_change"):
            result, problem = reference(lid, r, end, verified=verified)
            if problem:
                if withheld is not None:
                    withheld.setdefault(problem, []).append(lid)
                continue
        else:
            # 停放理由是處置說明，沒有當時的研究結論。不可用它補充原文或網址。
            if (dispositions is not None and not refs.get("research_change") and refs.get("parked_reason")
                    and refs.get("trace_status") not in (None, "not_pursued")):
                dispositions.append(lid)
            continue
        if details is not None:
            details[lid] = result
        yield lid, r, set(given(r)), result["note"]


def _question(row):
    for condition in row.get("confirm") or []:
        if condition.get("state") == "active" and condition.get("condition"):
            return f"查核是否成立｜{condition['condition']}"
    for event in row.get("check_calendar") or []:
        if event.get("text"):
            return f"{event.get('date') or ''} 核對｜{event['text']}"
    return None


def _review_question(row):
    """沿用候選板現有卡點。撤回的敘事不拿來當現行判斷。"""
    if not row.get("brief_id"):
        return "先核對有無現行敘事、客戶採購與替代方案"
    if row.get("side") == "gate_blocked":
        return f"起始條件缺「{row.get('gate_blocked_at') or '待核'}」，原件有沒有補上？"
    if row.get("group") == "missing" or row.get("declared") == "missing":
        return f"待補「{row.get('missing_label') or '原條件'}」，這份資料能補齊嗎？"
    if row.get("group") in ("held", "open"):
        return _question(row) or "原假設還成立嗎？"
    reason = next((b["quote"] for b in row.get("pass_basis") or [] if b.get("quote")), None)
    reason = reason or row.get("reason_story") or row.get("reason")
    return f"重核原理由｜{reason}" if reason else "查原先暫不看好的理由是否仍成立"


def _layer_review(row):
    """同一份新原件可能補缺口也可能推翻原判斷。只提出下一個研究動作。"""
    from alpha.candidates import page_done
    check = _review_question(row)
    if not row.get("brief_id"):
        return "先釐清買方、供應商與量產證據，再決定是否建立公司研究"
    if row.get("declared") == "missing" or row.get("group") == "missing" or row.get("side") == "gate_blocked":
        return check + " 若補齊，重核分軌和四道起始門"
    if row.get("declared") == "pass" or row.get("group") == "pass":
        return "先查新證據有沒有推翻原本不押的理由｜" + check
    if page_done(row):
        return "先對反證與舊故事，矛盾時重審原結論｜" + check
    return "對原件、反證與做深能回答的問題｜" + check


def _watch_checks(add, rows, watches):
    """只看本期正式判未觸及的初篩疑項。依現行敘事找主人，絕不把同層對手當事主。"""
    from engine_b.narrative_watches import narrative_watches_of

    flagged = []
    for w in watches:
        if w.get("status") != "active":
            continue
        for j in (w.get("judgment"), *(w.get("judgments") or []), *(w.get("wake_judgments") or [])):
            if (j and j.get("prescreen_verdict") == "likely_touches" and j.get("touches") == "no"
                    and j.get("lead_id") and additions._inside(j.get("at"), add.since, add.until)):
                flagged.append((w, j))
    if not flagged:
        return
    for t, row in rows.items():
        if not row.get("brief_id"):
            continue
        owned = {w["watch_id"] for w in narrative_watches_of(
            row["company_id"], watches=[w for w, _ in flagged], brief_ids=[row["brief_id"]])}
        for w, j in flagged:
            if w["watch_id"] in owned:
                yield t, w, j


def _weekly_questions(add, rows):
    """新的一週抽核兩邊的舊敘事，只給研究輪。用實際版本時間，不把滯留天數當資料年齡。"""
    day = add.until.astimezone(auto_deep.TPE).date()
    monday = day - timedelta(days=day.weekday())
    if add.since.astimezone(auto_deep.TPE).date() >= monday or not rows:
        return []
    try:
        briefs = additions._load_briefs()
    except OSError:
        return ["⚠ 每週抽核未讀到敘事，暫不引用候選板"]
    pools = {"可開": [], "重新評估": []}
    for t, row in rows.items():
        if not row.get("brief_id") or row["attention"]["separate"] or row["attention"]["level"] == "core":
            continue
        current = additions._current(briefs.get(t, []), add.until)
        if not current or current.brief_id != row["brief_id"] or current.company_id != row["company_id"]:
            continue
        key = "可開" if row.get("group") == "open" else "重新評估"
        pools[key].append((current.created_at, t))
    result = []
    for label, items in pools.items():
        if items:
            # 依版本由舊到新輪讀，不讓最舊、卻一直無須換版的幾份獨占抽核。
            week = (monday.toordinal() - 1) // 7
            stamp, t = sorted(items)[week % len(items)]
            result.append(f"**每週抽核｜{label}** {t}（敘事 {stamp.astimezone(auto_deep.TPE):%Y-%m-%d}）"
                          f"｜{_short(_review_question(rows[t]), 115)}")
    return result


def _review_lines(add, board, store, excluded, *, full, watches, registry, visible=None, verified=None,
                  printed=None, repeats=None):
    """研究回看只提問。短版用有本期收據的資料，完整研究輪另看待核的多公司關聯。"""
    from alpha.candidates import page_done
    from webapp.contracts import board_rows

    day = add.until.astimezone(auto_deep.TPE).date()
    if board.get("today") != str(day) or not board.get("attention_check") or board["attention_check"].get("errors"):
        return ["⚠ 研究回看未完成｜候選板或關注範圍未核實"]
    rows = {r["ticker"]: r for r in board_rows(board) if r.get("company_id") not in excluded}
    if any(not r.get("company_id") or registry.company_id_for_ticker(t) != r["company_id"]
           or not isinstance((r.get("attention") or {}).get("separate"), bool) for t, r in rows.items()):
        return ["⚠ 研究回看未完成｜名冊或市場分區未核實"]
    names = board.get("names") or {}
    out, cases, seen = [], [], set()
    stale = {t for t, row in rows.items() if additions.version_mismatch(add, row)}
    whole_book_unknown = getattr(add, "unread_briefs", None) is not None and not add.path_versions
    if whole_book_unknown:
        out.append("⚠ 敘事帳未讀到，研究回看暫不引用候選板")
    for t in sorted(stale):
        separate = rows.pop(t)["attention"]["separate"]
        if not whole_book_unknown and (full or not separate):
            prefix = "中國 A 股另列｜" if separate else ""
            issue = "敘事未讀到" if t in (getattr(add, "unread_briefs", None) or ()) else "候選板尚未對版"
            out.append(f"⚠ {prefix}{t} {issue}，暫不引用舊卡點")

    def record(t, why, ref, *, detail=False, question=None):
        row = rows[t]
        if not full and (detail or row["attention"]["separate"]):
            return
        if (t, ref) in seen:
            return
        seen.add((t, ref))
        title = f"{names.get(t, '')} {t}".strip()
        location = f"（{ref}）" if full else ""
        prefix = "中國 A 股另列｜" if row["attention"]["separate"] else ""
        why = _short(why, len(why) if visible is not None and ref in visible else (190 if full else 82)).rstrip("。")
        question = _short(question or _review_question(row), 118 if full else 62)
        line = f"**研究回看** {prefix}{title}｜{why}。{question}{location}"
        cases.append((t, line))
        if printed is not None and ref in (visible or {}) and visible[ref]["note"] in line:
            printed.setdefault(ref, line)

    # 一個條件可能已成立一半。把原判讀交給研究者看，不自動宣布「部分成立」。
    for t, w, j in _watch_checks(add, rows, watches):
        if j["lead_id"] not in store["leads"]:
            out.append(f"⚠ {t} 研究回看缺原線索")
            continue
        record(t, f"未觸及，複核有無進展｜{j.get('note') or '需回原件'}",
               f"{j['lead_id']}／{w['watch_id']}", question=f"對照原條件｜{w.get('condition') or '回等待帳查核'}")

    # 拆層的後續題可能沒有承襲母題層名。以真的已套用轉移與主體回查，不解讀停放文字。
    off_board = {}
    for lid, lead in store["leads"].items():
        if not str(lead.get("source") or "").startswith("decompose:") or lead.get("status") != "applied":
            continue
        refs = lead.get("refs") or {}
        last = (lead.get("transitions") or [{}])[-1]
        at = additions._stamp(last.get("at"))
        if not at or at > add.until or last.get("to") != "applied":
            continue
        fresh = at > add.since
        if not fresh and (not full or at <= add.until - timedelta(days=7)):
            continue
        cid = refs.get("focus_company_id")
        if cid in excluded:
            continue
        t = registry.research_ticker(cid) if cid else None
        if not refs.get("research_action_id"):
            out.append("⚠ 拆層已套用，未讀到入圖收據編號")
        elif not t or registry.company_id_for_ticker(t) != cid:
            out.append(f"⚠ 拆層已套用，主體未對到研究代號（{lid}）" if full else "⚠ 拆層已套用，主體待核")
        elif t in stale:
            continue
        elif t not in rows:
            # 名單外也走現有關注設定，不能猜市場或主掛牌。
            if t not in off_board or at > off_board[t][1]:
                off_board[t] = (cid, at, lid)
        elif rows[t]["company_id"] == cid and not rows[t].get("brief_id"):
            record(t, f"{at.astimezone(auto_deep.TPE):%m/%d} 拆層研究已套用", lid)
    if off_board:
        from engine_b import attention
        extra = {"no_narrative": [dict(ticker=t, company_id=c) for t, (c, _, _) in off_board.items()]}
        # 原板已核過所有點名，名單外只需同一套預設分區。
        attention.attach(extra, today=day, prefs={}, registry=registry)
        names = dict(names)
        for row in extra["no_narrative"]:
            t = row["ticker"]
            cid, at, lid = off_board[t]
            rows[t] = row
            names[t] = registry.company(cid).display_name or ""
            record(t, f"{at.astimezone(auto_deep.TPE):%m/%d} 拆層已套用，候選板未列", lid)

    recent = _recent(store, add, visible=visible, verified=verified)
    for lid, lead, ids, note in sorted(recent, key=lambda item: str(item[1].get("first_seen"))):
        # 只用本輪有明文記錄的研究改變，避免把轉載或舊停放理由當新證據。
        if not lead["transitions"][-1].get("research_change"):
            continue
        if not full and lid in (repeats or {}):
            note = "見逐檔影響"
        if _layer_result(lead):
            # 只問明示的單一主體，避免把相關買方或同篇另一家公司當作受益者。
            cid = lead.get("company_id")
            t = registry.research_ticker(cid) if cid and ids == {cid} else None
            if t in rows and rows[t]["company_id"] == cid:
                record(t, "供應層新查核｜" + str(note), lid, question=_layer_review(rows[t]))
            elif full:
                out.append(f"供應層追查｜核對單一主體與供應關係，再查跨廠採用或量產原件（{lid}）")
            continue
        for cid in sorted(ids):
            t = registry.research_ticker(cid)
            row = rows.get(t)
            if not row or row["company_id"] != cid or row.get("group") in ("held", "open"):
                continue
            if page_done(row) is not False:
                continue
            indirect = len(ids) > 1 and lead.get("company_id") != cid
            record(t, ("同案關聯待辨｜" if indirect else "新查核｜") + str(note), lid,
                   detail=indirect or not row.get("brief_id"))
    for t, n in add.rewrites:
        if (t in rows and rows[t].get("brief_id") and page_done(rows[t]) is False
                and rows[t].get("group") not in ("open", "held")):
            record(t, f"敘事新增 {n} 份引用，核對是否足以改判", rows[t]["brief_id"])

    if full:
        out.extend(text for _, text in cases)
        out.extend(_weekly_questions(add, rows))
    else:
        unique = {}
        for t, text in cases:
            unique.setdefault(t, text)
        out.extend(list(unique.values())[:2])
        if len(unique) > 2:
            out.append(f"另 {len(unique) - 2} 檔見晨間研究回看全文")
    return out


def _on_page(ticker, page, card):
    """實際 APP 尚在等物化時不宣稱已可讀。"""
    from webapp.store import ArtifactStore, ArtifactUnavailable

    try:
        payload, freshness = ArtifactStore().read(ticker)
    except ArtifactUnavailable:
        return False
    story = payload.get("story_page") or {}
    shown = (payload.get("three_lines") or {}).get("card") or {}
    return (freshness.state == "fresh" and story.get("page_id") == page.get("page_id")
            and story.get("brief_id") == page["brief_id"] and story.get("stale") is False
            and bool(story.get("html")) and shown.get("card_id") == card["card_id"])


def early_lines(store, add, *, full=False):
    """人工研究本期提出的待驗問題。不經正式候選板、頁面資格與軌別篩選。"""
    questions = []
    for lid, row in store["leads"].items():
        end = (row.get("transitions") or [{}])[-1]
        if (not end.get("early") or end.get("to") != "parked" or row.get("status") != "parked"
                or not public_access(row.get("refs") or {})):
            continue
        if not additions._inside(end.get("at"), add.since, add.until):
            continue
        q = end["early"]
        text = f"**A 軌問題待驗** {_short(q['early_question'], 94)}｜下次查 {_short(q['next'], 60)}"
        if full:
            text += f"｜反證 {_short(q['early_disproof'], 96)}｜來源 {_short(q['early_source'], 80)} · {lid}"
        questions.append((end["at"], lid, text))
    lines = [text for _, _, text in sorted(questions)]
    if not full and len(lines) > 2:
        lines = lines[:2] + [f"另有 {len(lines) - 2} 則早期問題，見完整研究回看"]
    return lines


def early_cycle(store, add, *, full=False):
    """短版多留一格輪讀未變問題。回醒照實顯示，停放已換版就不再列舊問題。"""
    today = add.until.astimezone(auto_deep.TPE).date()
    active, returned = [], []
    for lid, row in store["leads"].items():
        trail = row.get("transitions") or []
        if not trail or not public_access(row.get("refs") or {}):
            continue
        end = trail[-1]
        stamp = additions._stamp(end.get("at"))
        if not stamp or stamp > add.until:
            continue
        wake = additions._stamp((row.get("requeued") or [{}])[-1].get("at"))
        if row.get("status") in {"researching", "triaged_go"} and wake and add.since < wake <= add.until:
            prior = next((t for t in reversed(trail) if t.get("to") == "parked"), {})
            if prior.get("early"):
                returned.append("**回到研究** " + _short(prior["early"]["early_question"], 80))
        if stamp <= add.since and row.get("status") == end.get("to") == "parked" and end.get("early"):
            q = end["early"]
            active.append((lid, f"**A 軌回看** {_short(q['early_question'], 80)}｜反證 "
                           f"{_short(q['early_disproof'], 64)}｜下次查 {_short(q['next'], 55)}"
                           + (f"｜{_short(q['early_source'], 72)} · {lid}" if full else "")))
    active.sort()
    if full:
        return returned + [line for _, line in active]
    if returned:
        return returned[:1]
    return [active[today.toordinal() % len(active)][1]] if active else []


def coverage_lines(store, day):
    from engine_b import history_review as hr, watch_poll
    lines = []
    try:
        entries = hr.manifest()
        if entries:
            n = hr.progress(store, entries)
            lines.append(f"歷史回閱已核完 {n['reviewed']}/{len(entries) - n['deferred']}｜重篩後待對原件 {n['follow']}"
                         f"｜待自動重篩 {n['pending']}｜限本機 {n['local']}｜異動另核 {n['changed'] + n['missing']}"
                         f"｜另暫緩 {n['deferred']}（舊停放）")
    except (OSError, ValueError, KeyError):
        lines.append("⚠ 歷史回閱名冊未核，舊件進度未知")
    try:
        report = json.loads((watch_poll.OUT_DIR / f"watch_poll_{day}.json").read_text(encoding="utf8"))
        batch = json.loads((watch_poll.OUT_DIR / f"watch_poll_batch_{day}.json").read_text(encoding="utf8"))
        if report["date"] != str(day) or batch["run_id"] != report["run_id"]:
            raise ValueError
        info = batch["counts"]["issuers"]
        receipt = report.get("issuers", {})
        checked = len(receipt.get("checked", []))
        lines.append(f"公司公告實查 {checked}/{info['selected']}｜本輪前未查 {info['never']}/{info['total']}"
                     f"｜下輪收件前待去重 {len(receipt.get('hits', []))} 則")
    except (OSError, ValueError, KeyError):
        lines.append("⚠ 公司公告輪查未確認")
    return lines


def maintenance_questions(rows, pages):
    """只把既有敘事及對版待辦帶進前後兩次盤點。個人選擇不觸發重寫。"""
    for t, row in rows.items():
        page = pages.get(row.get("company_id"))
        if not page:
            continue
        if (not row.get("brief_id") or not page.get("brief_id") or page.get("ticker") != t
                or page.get("company_id") != row.get("company_id")):
            yield f"故事維護｜{t} 公司或版本未核，先核原件，不自動沿用"
            continue
        if row.get("rewrite"):
            reason = "、".join(row.get("rewrite_words") or row["rewrite"])
            yield f"故事維護｜{t} 先核敘事與等待（{_short(reason, 100)}），有實質變化才改寫，隨後核對本頁"
        elif page["brief_id"] != row["brief_id"] or row.get("page_gaps"):
            yield f"故事維護｜{t} 檢查短故事、長頁與等待的差異，按 story-page gaps 逐項處理"


def render(add, *, board, store, pages, cards, excluded, conn=None, full=False, thin=False, visible=None,
           verified=None, earlier=()):
    from alpha.candidates import page_done
    from webapp.contracts import board_rows

    today = add.until.astimezone(auto_deep.TPE).date()
    lines = []
    from crons.threads_pilot import SOURCE
    state = leads.get_source_state(store, SOURCE)
    if state:
        stamp = additions._stamp(state.get("attempt"))
        if not stamp or add.until - stamp > timedelta(days=8):
            lines.append("⚠ Threads 試讀逾期，未確認新貼文")
        elif state.get("status") != "ok" or state.get("truncated") or state.get("skipped"):
            lines.append("⚠ Threads 試讀失敗或只取得部分貼文，詳見擷取紀錄")
        elif add.since < stamp <= add.until:
            lines.append(f"Threads 試讀｜新增 {state.get('new')} 則，依線索流程查核")
    rows = {r["ticker"]: r for group in board["groups"].values() for r in group}
    # 附組同樣有市場分區和卡點。只供改判摘要查詢，不擴張原做深和故事範圍。
    changes = {r["ticker"]: r for r in board_rows(board) if r.get("ticker")}
    if full:
        lines.extend(maintenance_questions(changes, pages))
        from webapp.contracts import focus_rows

        for r in focus_rows(board):
            cid = r.get("company_id")
            page, card = pages.get(cid) or {}, cards.get(cid) or {}
            if (cid and page.get("page_id") and page.get("ticker") == r["ticker"]
                    and page.get("brief_id") and page["brief_id"] == r.get("brief_id")):
                lines.append(f"故事對照｜{r['ticker']}｜長版 {page['page_id']}｜三條線 {card.get('card_id') or '未核'}")
    weekly = auto_deep.weekly(store, today)
    pending_markets = set()
    for item in weekly:
        ticker = item["refs"]["deep_dive_ticker"]
        separate = (changes.get(ticker, {}).get("attention") or {}).get("separate")
        if not isinstance(separate, bool) or not board.get("attention_check") or board["attention_check"].get("errors"):
            pending_markets.add(ticker)
    names = board.get("names") or {}
    changed = dict(add.rewrites)
    moved = {t: f"{additions._state_word(a)} → {additions._state_word(b)}" for t, a, b in add.moves}
    moved.update({t: " → ".join(path) for t, path in getattr(add, "paths", {}).items()})
    events = set()
    for wid, note in add.touched[:None if full else 2]:
        lines.append(f"**追蹤條件觸及** {_short(note, 95)}（{wid}）")
    for ticker, delta in moved.items():
        row = changes.get(ticker, {})
        separate = (row.get("attention") or {}).get("separate")
        if not full and (separate or not row or ticker in pending_markets):
            continue
        note = ""
        if row.get("brief_id") and not additions.version_mismatch(add, row):
            why = row.get("reason_story")
            if why:
                note += "｜" + _short(why, 160 if full else 75)
            if row.get("gate_blocked_at"):
                note += "｜起始門待核 " + _short(row["gate_blocked_at"], 56)
        prefix = "中國 A 股另列｜" if separate else ""
        lines.append(f"**狀態變更** {prefix}{names.get(ticker, '')} {ticker}｜敘事 {delta}{note}")
        if not full and len(lines) >= 3:
            break
    if not thin:
        lines.extend(early_lines(store, add, full=full))
    lines.extend(line for line in early_cycle(store, add, full=full)
                 if not thin or line.startswith("**回到研究**"))
    recalls = []
    local_count = 0
    for row in store["leads"].values():
        receipt = row.get("recall") or {}
        if (receipt.get("layer_question") and receipt.get("follow")
                and not (row.get("refs") or {}).get("recall_outcome")
                and additions._inside(receipt.get("at"), add.since, add.until)):
            if history_review.local_only(row):
                local_count += 1
            else:
                recalls.append((receipt["at"], row["lead_id"], receipt["layer_question"]))
    if local_count:
        lines.append(f"另有 {local_count} 則舊案限本機核對")
    for _, lid, text in sorted(recalls)[:None if full else 1]:
        lines.append("**舊案待核原件** " + _short(text, 95) + (f" · {lid}" if full else ""))
    withheld, dispositions, details = {}, [], {}
    recent = list(_recent(store, add, withheld=withheld, visible=visible, verified=verified,
                          details=details, dispositions=dispositions))
    if dispositions:
        lines.append(f"另有 {len(dispositions)} 則只有處置紀錄，未列為查核結論"
                     + ("｜" + "、".join(dispositions) if full else ""))
    alerts = []
    if withheld:
        if full:
            # 本機長清單容易截斷。將同次核對的原因置前，不重印失效結論。
            for reason, ids in withheld.items():
                alerts.append(f"交付待核｜{reason}（{len(ids)} 則）｜" + "、".join(ids))
        else:
            count = sum(map(len, withheld.values()))
            lines.append(f"另有 {count} 則已結案、版本或公開條件待核，不沿用舊問題")
    for _, _, ids, _ in recent:
        events.update(ids)
    # 實寄短版在同批交接集中列出。其餘入口保留原本的本機研究摘要。
    if visible is not None:
        recent = []
    recent.sort(key=lambda x: (not x[1]["refs"].get("research_change"),
                               not x[1]["refs"].get("trace_trigger_watch_ref"),
                               str(x[1].get("first_seen"))))
    seen = set()
    for lid, lead, _, note in recent:
        if thin and (lead.get("transitions") or [{}])[-1].get("early"):
            continue
        seen.add(lid)
        label = {"parked": "追查紀錄", "action_prepared": "待核准", "applied": "已套用"}[lead["status"]]
        if full:
            result = details[lid]
            origin = result["link"] or result["source"]
            if "research_evidence_version" not in lead["transitions"][-1]:
                label += " · 舊件未留原件版號，無法確認事後異動"
            lines.append(f"**{label}** {note}（{lid}，{origin}）")
        else:
            lines.append(f"**{label}** {_short(note, 108)}")
        if not full and len(seen) == 2:
            break
    if not recent and visible is None:
        lines.append("這段期間沒有可摘要的線索查核結論，未據此判定已查完。")

    def headline(t):
        name = names.get(t)
        title = f"{name} {t}" if name and name != t else t
        return f"{title}｜{_close(conn, t, today)}"

    candidates = auto_deep.eligible(board, pages, excluded)
    readable, questions = [], []
    for t, r in rows.items():
        if additions.version_mismatch(add, r):
            continue
        if not full and ((r.get("attention") or {}).get("separate") or t in pending_markets):
            continue
        cid = r["company_id"]
        page, card = pages.get(cid) or {}, cards.get(cid) or {}
        ready = (page_done(r) and r.get("story_id") and r.get("brief_id") and page.get("brief_id") == r["brief_id"]
                 and card.get("card_id") and card["card_id"] == (r.get("priced_in_card") or {}).get("card_id"))
        new = any(additions._inside(x.get("created_at"), add.since, add.until) for x in (page, card))
        if ready and not _on_page(t, page, card):
            if new or t in changed or t in moved:
                lines.append(f"**頁面待更新** {names.get(t, '')} {t}｜最新研究尚未確認可讀")
            continue
        if ready:
            why = r.get("reason_story") or r.get("reason") or _question(r)
            label = "更新可讀" if t in changed or t in moved or new else "既有故事"
            readable.append((label != "更新可讀", cid not in events, t, label, why))
        elif t in candidates and (q := _question(r)):
            questions.append((t not in changed and t not in moved, cid not in events, t, q))
    for _, _, t, label, why in sorted(readable)[:None if full else 2]:
        lines.append(f"**{label}** {headline(t)}｜{_short(why or '見故事原文', 90)}")
    fresh = sorted(item for item in questions if not all(item[:2]))
    others = sorted(item for item in questions if all(item[:2]))
    # 無異動時也能輪到字母後段，已有新來源或狀態變化的題目照舊先列。
    if others:
        offset = today.toordinal() % len(others)
        others = others[offset:] + others[:offset]
    for unchanged, _, t, q in (fresh + others)[:None if full else 2]:
        why = "" if unchanged else "本期狀態或依據有變｜"
        lines.append(f"**可點名做深** {headline(t)}｜{why}{_short(q, 98)}　`做深 {t}`")
    # 本週收據只證明當時有開工，未記錄提問所屬的敘事版號，不能拿舊題目當今天的缺口。
    delivered = {s[2] for s in readable}
    for item in weekly:
        t = item["refs"]["deep_dive_ticker"]
        row = changes.get(t, {})
        separate = (row.get("attention") or {}).get("separate")
        if t in pending_markets or (separate and not full) or t in delivered:
            continue
        prefix = "中國 A 股另列｜" if separate else ""
        if (not row.get("brief_id") or additions.version_mismatch(add, row)
                or add.path_versions.get(t) != row["brief_id"] or page_done(row) is not False
                or (pages.get(row.get("company_id")) or {}).get("brief_id") == row["brief_id"]):
            lines.append(f"**自動做深交付待核** {prefix}{t}｜尚未確認同版內容可讀")
        else:
            lines.append(f"**自動做深尚未交齊** {prefix}{t}｜本版故事與三條線卡尚未齊備")
    if pending_markets:
        lines.append(f"**自動做深交付待核** {len(pending_markets)} 檔｜候選板或市場分區未核實")
    return [*alerts, *earlier, *lines]


STEPS = {"01_harvest": "來源擷取", "01b_radar_prepare": "新聞整理", "01c_radar_propose": "新聞提案",
         "01e_radar_apply": "新聞接收", "02_engine_c_etl": "財務與行情", "02b_history_incremental": "歷史收盤",
         "07c_classification_health": "線索分類", "13_materialize": "更新頁面", "15_invariants": "一致性稽核"}


def coverage(day, folder=tl.ROUND_DIR):
    try:
        daily = json.loads((folder / f"daily_run_{day}.json").read_text(encoding="utf-8"))
        status = {s["key"]: s["status"] for s in daily["steps"]}
        if daily.get("date") != str(day):
            raise ValueError
    except (OSError, ValueError, TypeError, KeyError):
        return ["⚠ 未讀到今天的 Daily 執行紀錄，收盤與新聞覆蓋未確認"]
    gaps = [v for k, v in STEPS.items() if status.get(k) != "ok"]
    return ["⚠ Daily 未確認完成｜" + "、".join(gaps)] if gaps else []


def collect(add, *, full=False, early_out=None, store=None, handoff=None, load_watches=None):
    from alpha.providers import edge, story_pages, three_lines

    day = add.until.astimezone(auto_deep.TPE).date()
    out = coverage(day)
    notices, facts = {}, {}
    board = add.candidate_board if add.candidate_board is not None else additions._candidate_board(day)
    if not board or board.get("today") != day.isoformat():
        out.append("⚠ 今日候選板未就緒，增量偵探未核對，暫不列個股頁與做深問題")
        board = {"groups": {"open": [], "held": []}}
    else:
        try:
            from crons import focus
            out.extend(focus.lines(board, day, full=full, notices=notices, facts=facts))
        except Exception as exc:
            out.append(f"⚠ 增量偵探未完成（{type(exc).__name__}）")
    pages, ep = story_pages.current_pages()
    cards, ec = three_lines.current_cards()
    if ep or ec:
        out.append("⚠ 故事或三條線帳有未讀列，暫不宣告做深完成")
        board = {"groups": {"open": [], "held": []}}
    try:
        conn = three_lines.open_readonly()
    except Exception:
        conn = None
    try:
        if store is None:
            store = leads.load(require_existing=True)
        from crons import brief_research, early_cards
        from collections import Counter
        visible, printed, mentions = None, {}, []
        watches, verified = [], ({}, Counter())
        try:
            read = load_watches if load_watches is not None else additions.watch_reader()
            watches = read()["watches"]
            verified = brief_research.verify_early(store, watches, add.until)
        except Exception as exc:
            out.append(f"⚠ 研究回看未完成｜等待未核（{type(exc).__name__}），只列可核的查證")
        repeats = {}
        if handoff is not None:
            handoff.update(brief_research.project(store, add.since, add.until, verified=verified))
            visible = handoff["rows"]
            repeats = brief_research.focus_repeats(store, visible, facts, out)
            if repeats:
                supplements = [t for lid, t in repeats.items() if visible[lid]["supplement"]]
                if supplements:
                    out.append("**補查** " + "、".join(supplements) + "｜查核結果見上方逐檔影響")
        try:
            batch = early_cards.project(store, watches, board, add, verified=verified, mentions=mentions)
            out.extend(early_cards.brief(batch, _short, mentions=mentions, printed=printed))
            if full:
                for card in batch["cards"]:
                    if card["kind"] == "early":
                        out.append("｜".join(str(card[k]) for k in
                                  ("name", "status", "question", "change", "checked", "confirm", "disproof",
                                   "context", "conditions", "next", "date_label", "date", "source", "url", "evidence") if card[k]))
                        if card.get("original_disproof"):
                            out.append("原敘事反證條件｜" + " ／ ".join(card["original_disproof"]))
            if early_out is not None:
                early_out.update(batch)
        except Exception as exc:
            out.append(f"⚠ 早期問題未核對，薄卡暫缺（{type(exc).__name__}）")
        out.extend(coverage_lines(store, day))
        excluded = edge.load_edge_thresholds()["excluded_mega_anchors"]
        if board.get("today"):
            try:
                from identity.registry import get_registry

                out.extend(_review_lines(add, board, store, excluded, full=full,
                                         watches=watches, registry=get_registry(),
                                         visible=visible, verified=verified, printed=printed, repeats=repeats))
            except Exception as exc:
                out.append(f"⚠ 研究回看未完成（{type(exc).__name__}）")
        out = render(add, board=board, store=store, pages=pages, cards=cards, conn=conn, full=full,
                     excluded=excluded, thin=True, visible=visible, verified=verified, earlier=out)
    finally:
        if conn is not None:
            conn.close()
    # 整段能交出去才宣告「已列」。中斷時市場段仍可使用已查證的原句與來源。
    if handoff is not None:
        shown = {lid for lid, line in printed.items() if lid in visible and line in out}
        handoff["shown"] = sorted(shown | repeats.keys())
        if repeats:
            handoff["focus_repeats"] = repeats
    if early_out is not None and notices and not full:
        early_out["focus_delivery"] = notices
    return out


if __name__ == "__main__":
    now = datetime.now(auto_deep.TPE)
    read = additions.watch_reader()
    delta = additions.collect(today=now.date(), now=now, load_watches=read)
    print("\n".join(collect(delta, full=True, load_watches=read) + additions.lines(delta)))

"""早上先讀改變與問題。只讀現行投影及來源帳，無網路、不補資料、不寫權威。"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta

from crons import additions
from engine_b import auto_deep, leads, todo_ledger as tl


def _short(text, limit):
    # 不把外部文字變成通知標記或自動預覽。
    value = re.sub(r"https?://\S+", "〔連結見原帳〕", str(text)).replace("@", "＠")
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


def _recent(store, add):
    """只認本期實際轉移到終局的查核，不印原始社群貼文與猜測。"""
    for lid, r in store["leads"].items():
        if r.get("source") == tl.DEEP_DIVE_SOURCE or r.get("status") not in {"parked", "applied", "action_prepared"}:
            continue
        end = (r.get("transitions") or [{}])[-1]
        if end.get("to") != r["status"] or not additions._inside(end.get("at"), add.since, add.until):
            continue
        refs = r.get("refs") or {}
        note = end.get("research_change")
        if not note and not refs.get("research_change") and refs.get("trace_status") not in (None, "not_pursued"):
            note = refs.get("parked_reason")
        if not note:
            continue
        ids = set((r.get("entities") or {}).get("company_ids") or [])
        if r.get("company_id"):
            ids.add(r["company_id"])
        yield lid, r, ids, note


def _question(row):
    for condition in row.get("confirm") or []:
        if condition.get("state") == "active" and condition.get("condition"):
            return f"查核是否成立｜{condition['condition']}"
    for event in row.get("check_calendar") or []:
        if event.get("text"):
            return f"{event.get('date') or ''} 核對｜{event['text']}"
    return None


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


def render(add, *, board, store, pages, cards, excluded, conn=None, full=False):
    from alpha.candidates import page_done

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
    names = board.get("names") or {}
    changed = dict(add.rewrites)
    moved = {t: f"{additions._state_word(a)} → {additions._state_word(b)}" for t, a, b in add.moves}
    events = set()
    for wid, note in add.touched[:None if full else 2]:
        lines.append(f"**追蹤條件觸及** {_short(note, 95)}（{wid}）")
    for ticker, delta in moved.items():
        if not full and (rows.get(ticker, {}).get("attention") or {}).get("separate"):
            continue
        lines.append(f"**狀態變更** {names.get(ticker, '')} {ticker}｜{delta}")
        if not full and len(lines) >= 3:
            break
    recent = list(_recent(store, add))
    for _, _, ids, _ in recent:
        events.update(ids)
    recent.sort(key=lambda x: (not x[1]["refs"].get("research_change"),
                               not x[1]["refs"].get("trace_trigger_watch_ref"),
                               str(x[1].get("first_seen"))))
    seen = set()
    for lid, lead, _, note in recent:
        refs = lead["refs"]
        origin = refs.get("origin_event") or refs.get("trace_original_url") or lead.get("url") or lid
        if str(origin) in seen and not full:
            continue
        seen.add(str(origin))
        label = {"parked": "追查紀錄", "action_prepared": "待核准", "applied": "已套用"}[lead["status"]]
        ref = f"（{lid}，{refs.get('source_doc') or origin}）" if full else ""
        lines.append(f"**{label}** {_short(note, 280 if full else 108)}{ref}")
        if not full and len(seen) == 2:
            break
    if not recent:
        lines.append("這段期間沒有可摘要的線索查核結論，未據此判定已查完。")

    def headline(t):
        name = names.get(t)
        title = f"{name} {t}" if name and name != t else t
        return f"{title}｜{_close(conn, t, today)}"

    candidates = auto_deep.eligible(board, pages, excluded)
    readable, questions = [], []
    for t, r in rows.items():
        if not full and (r.get("attention") or {}).get("separate"):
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
    for _, _, t, q in sorted(questions)[:None if full else 2]:
        lines.append(f"**可點名做深** {headline(t)}｜{_short(q, 98)}")
    for item in auto_deep.weekly(store, today):
        t = item["refs"]["deep_dive_ticker"]
        if t not in {s[2] for s in readable}:
            why = item["refs"].get("parked_reason") or (item.get("triage") or {}).get("reason") or item["title"]
            lines.append(f"**自動做深尚未交齊** {t}｜{_short(why, 95)}")
    return lines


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


def collect(add, *, full=False):
    from alpha.providers import edge, story_pages, three_lines
    from crons import heartbeat

    day = add.until.astimezone(auto_deep.TPE).date()
    out = coverage(day)
    board, why = heartbeat._load_state(None, "candidates")
    if why or not board or board.get("today") != day.isoformat():
        out.append("⚠ 今日候選板未就緒，增量偵探未核對，暫不列個股頁與做深問題")
        board = {"groups": {"open": [], "held": []}}
    else:
        try:
            from crons import focus
            out.extend(focus.lines(board, day, full=full))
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
        out.extend(render(add, board=board, store=leads.load(), pages=pages, cards=cards, conn=conn, full=full,
                          excluded=edge.load_edge_thresholds()["excluded_mega_anchors"]))
    finally:
        if conn is not None:
            conn.close()
    return out


if __name__ == "__main__":
    now = datetime.now(auto_deep.TPE)
    delta = additions.collect(today=now.date(), now=now)
    print("\n".join(collect(delta, full=True) + additions.lines(delta)))

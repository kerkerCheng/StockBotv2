"""手動檢查缺 X 的等待、未分軌的假設與供需時點。只讀現況，不支援歷史 as-of。"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path

from engine_b import event_watch, lead_state, research_handoff as handoff
from engine_b.early_research import public_text, wait_date
from identity.registry import IdentityRegistry
from scripts.phase10_daily import h, page
from scripts.phase10_funnel import funnel, receipts, source_link

TPE = timezone(timedelta(hours=8))
EVENT_NAMES = {
    "entity_filing_signal": "一手文件", "related_entity_signal": "相關消息",
    "fact_verification": "事實核對", "semantic_condition": "指定條件",
}


def _trigger(record, allowed, today):
    """事件等新件，只有日期型才有指定重問日。到期當天仍可收件。"""
    kind = record["kind"]
    if kind not in allowed:
        raise ValueError
    day = wait_date(record)
    if kind == "date":
        return "日期", day <= today
    subjects = record.get("entities")
    if not isinstance(subjects, list) or not subjects or not all(
            isinstance(s, str) and s.strip() for s in subjects):
        raise ValueError
    label = {"entity_filing_signal": "新文件或到期", "related_entity_signal": "相關消息或到期"}[kind]
    return label, event_watch.past_expiry(record, today=today)


def check_watch(row, index, today):
    watch = row.get("watch") or {}
    wid = watch.get("watch_id")
    matches = index.get(wid, [])
    if not wid or len(matches) != 1:
        return "等待缺失或重號", None
    record = matches[0]
    if not row.get("company_id") or record.get("wake_brief") != row["company_id"]:
        return "叫醒對象未核對", None
    if any(record.get(k) != watch.get(k) for k in ("status", "until", "expires")):
        return "等待已變，需重讀候選板", None
    if record.get("status") != "active":
        return "確認有無接續研究", record
    try:
        _, due = _trigger(record, event_watch.WAKE_BRIEF_KINDS, today)
    except (ValueError, TypeError, KeyError):
        return "類型、文件主體或期限待核", record
    if due:
        return "到期或期限有誤", record
    return "已登記", record


def group_leads(leads, ids, now, *, unassigned=None, recent=None, registry=None):
    # 七個台北日曆日的收件。發布時間另列，不能從收件時間補。
    counts = Counter()
    linked = defaultdict(list)
    start = now.date() - timedelta(days=6)
    for lid, row in leads.items():
        try:
            stamp = datetime.fromisoformat(row["first_seen"])
            if stamp.tzinfo is None:
                raise ValueError
        except (KeyError, TypeError, ValueError):
            counts["時間未明"] += 1
            continue
        if stamp > now or stamp.astimezone(TPE).date() < start:
            counts["區間外"] += 1
            continue
        companies = set(lead_state.given(row))
        # 與 engine_b.impact 的 given 一致，不能用標題、ticker 或相近名稱猜公司。
        radar = set((row.get("refs") or {}).get("radar_company_ids") or [])
        if registry is not None and any(not registry.has_company(cid) for cid in radar):
            raise ValueError(f"雷達公司的識別已無法對回名冊，請核對 {lid}")
        if recent is not None:
            recent.append((stamp.astimezone(TPE), lid, row))
        hits = companies & ids
        if not hits:
            if not companies and unassigned is not None:
                unassigned.append((stamp.astimezone(TPE), lid, row))
            counts["未連至缺 X 公司" if companies else "未附公司"] += 1
            continue
        counts["同公司，待辨內容"] += 1
        for cid in hits:
            linked[cid].append((stamp.astimezone(TPE), lid, row))
    return counts, linked


def previous_a(path, row):
    """只認對應到這一版敘事之前的明文分軌。舊記錄缺值不猜。"""
    found = None
    try:
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            record = json.loads(line)
            if record.get("company_id") != row["company_id"]:
                return "舊版主體待核"
            if record["brief_id"] == row["brief_id"]:
                return found or "未見明文 A 軌"
            state = record.get("candidate_state") or {}
            if not record.get("retracted") and state.get("state") == "open" and state.get("track") == "a_track":
                found = "曾寫可開 A · " + record["brief_id"]
    except (OSError, AttributeError, KeyError, ValueError):
        return "歷史無法核對"
    return "目前版本對不上"


def trail(items):
    out = []
    for stamp, lid, lead in sorted(items, key=lambda x: (x[0], x[1])):
        last = (lead.get("transitions") or [{}])[-1]
        change = last.get("research_change") if last.get("to") == lead.get("status") else None
        triage = lead.get("triage") or {}
        text = change or (lead.get("refs") or {}).get("parked_reason") or triage.get("reason")
        out.append(f'<p><b>{h(lead.get("title") or "未附標題")}</b> {source_link(lead)}<br>'
                   f'{h(lead.get("status"))} · {h(text or "未見明文紀錄，仍需看原件")}<br>'
                   f'<small>發布 {h(lead.get("published_at") or "時間未知")} · 收到 {stamp:%m/%d %H:%M}'
                   f' · {h(lid)}</small></p>')
    return "".join(out) or '<p>這段期間未比到同一公司代號的收件。客戶、同業及未辨識的線索仍可能相關。</p>'


def unassigned_view(items, watches, today):
    """追源受阻的名單外收件，直接按 wake_lead 對帳，避免從公司名稱猜實體。"""
    direct = defaultdict(list)
    for w in watches:
        if w.get("wake_lead") and w.get("status") == "active":
            direct[w["wake_lead"]].append(w)
    states, links, panels = Counter(), Counter(), []
    for stamp, lid, row in sorted(items, key=lambda x: (x[0], x[1])):
        refs = row.get("refs") or {}
        state = row.get("status")
        states[state if state != "parked" else f'停放／{refs.get("trace_status") or "原因未分類"}'] += 1
        if state != "parked" or refs.get("trace_status") != "isolated_tier_3":
            continue
        reasons = []
        for w in direct[lid]:
            try:
                mode, due = _trigger(w, event_watch.TRACE_WATCH_KINDS, today)
                poll = {True: "有網搜", False: "未啟用網搜"}.get(
                    (w.get("poll") or {}).get("eligible"), "網搜未知")
                label = "已到期或期限有誤" if due else f"{mode} · {poll}"
            except (ValueError, TypeError, KeyError):
                label = "類型、文件主體或期限待核"
            reasons.append(f'{w["watch_id"]} · {label} · {_timing(w)}')
        reason = "、".join(reasons) or "未找到直接連回此線索的有效等待，須核對其他承接方式"
        links[label if len(reasons) == 1 else ("多筆等待" if reasons else "未直接連結")] += 1
        panels.append(f'<details><summary>{stamp:%m/%d} · {h(row.get("title") or lid)}</summary>'
                      f'<p>{source_link(row)} {h(refs.get("parked_reason") or "未附原由")}</p>'
                      f'<p>原定追問 ｜ {h(refs.get("trace_next_trigger") or "未列")}</p>'
                      f'<small>{h(reason)}<br>{h(lid)}</small></details>')
    return (f'<section id="outside"><h2>尚未對到公司 · 追源受阻</h2>'
            f'<p>近七日有 {len(items)} 則未附結構化公司識別，其中隔離待核 {len(panels)} 則。</p>'
            f'<p>{summary(links)}</p><p class="note">已讀一般欄與雷達欄。只提及公司名稱、代號、產業或機構都可能留在這裡。'
            '這裡只檢查直接連到線索的等待，其他條件或客戶公告仍可能叫醒研究。</p>'
            + "".join(panels) + f'<details><summary>未附公司的所有去向</summary>{summary(states)}</details></section>')


def _timing(watch):
    expires = watch.get("expires") or "未核"
    if watch.get("kind") == "date":
        return f'重問 {watch.get("until") or "未核"} · 到期 {expires}'
    event = EVENT_NAMES.get(str(watch.get("kind")))
    return f'等{event} · 到期 {expires}' if event else f'條件待核 · 到期 {expires}'


def summary(counter):
    return "　".join(f"{h(k)} {v}" for k, v in counter.items()) or "沒有記錄"


def radar_questions(rows, watches, registry, now):
    """只對照現有雷達與仍在等的追源問題。沒有日期回推、重新分類或喚醒。"""
    today = now.astimezone(TPE).date()
    soon = (today + timedelta(days=7)).isoformat()

    def public_receipt(row):
        end = (row.get("transitions") or [{}])[-1]
        return end.get("research_public", True) is True

    by_company = defaultdict(dict)
    sources, questions, exclusions = Counter(), Counter(), Counter()
    for lid, row in rows.items():
        if not str(row.get("source") or "").startswith("web_radar:"):
            continue
        fact = (row.get("refs") or {}).get("radar_fact")
        if (not lid or row.get("lead_id") != lid or lead_state.title_only(row)
                or not public_receipt(row) or not lead_state.public_original(row) or not public_text(fact)):
            sources["未核內容或公開資格"] += 1
            continue
        seen = lead_state.verified_first_seen(row, now)
        published = lead_state.publication(row.get("published_at"))
        if not seen or not published:
            sources["日期待核"] += 1
            continue
        companies = lead_state.given(row)
        if not companies or not all(registry.has_company(c) for c in companies):
            sources["公司待核"] += 1
            continue
        sources["可對照"] += 1
        for cid in companies:
            by_company[cid][lid] = (seen, published, row)

    ids = Counter(w.get("watch_id") for w in watches)
    live = Counter(w.get("wake_lead") for w in watches if w.get("status") in {"active", "fired"})
    panels, linked = [], set()
    for w in watches:
        origin, wid = w.get("wake_lead"), w.get("watch_id")
        if w.get("kind") != "entity_filing_signal" or w.get("status") != "active" or not origin:
            continue
        lead = rows.get(origin) or {}
        refs = lead.get("refs") or {}
        text = refs.get("trace_next_trigger")
        targets = w.get("entities")
        if (not isinstance(targets, list) or not targets
                or not all(isinstance(c, str) and registry.has_company(c) for c in targets)):
            questions["公司待核"] += 1
            continue
        if (not wid or ids[wid] != 1 or live[origin] != 1 or lead.get("lead_id") != origin
                or lead.get("status") != "parked" or not text or not public_receipt(lead)
                or not handoff.public_question(lead) or not refs.get("trace_trigger_entities")
                or not handoff.same_target(lead, w) or not handoff.same_date(lead, w)):
            questions["原題或公開資格待核"] += 1
            continue
        try:
            wait_date(w)
            created = datetime.fromisoformat(w["created_at"])
            if created > now or event_watch.past_expiry(w, today=today):
                raise ValueError
        except (KeyError, ValueError, TypeError):
            questions["期限或時間待核"] += 1
            continue
        related = {lid: item for cid in targets for lid, item in by_company[cid].items()}
        matches = []
        for lid, (seen, published, row) in related.items():
            if lid == origin or lid in (w.get("consumed_leads") or []):
                exclusions["原件或已消化"] += 1
            elif seen <= created or (published < created if isinstance(published, datetime)
                                    else published < event_watch._created_day(w["created_at"], row)):
                exclusions["早於等待或收件未晚於建題"] += 1
            else:
                matches.append((seen, lid, row))
        if not matches:
            questions["未比到可對照收件"] += 1
            continue
        questions["有同公司收件"] += 1
        title = "、".join(registry.company(c).display_name or c for c in targets)
        timing = f'約定回查 {w["until"]}' if w.get("until") else "未另訂回查日"
        lines = [f'<details><summary><b>{h(title)}</b> · 到期 {h(w["expires"])} · {len(matches)} 則'
                 f'<br>{h(text)}</summary><small>{h(timing)} · {h(wid)}</small>']
        for seen, lid, row in sorted(matches, reverse=True):
            linked.add(lid)
            decision = (row.get("triage") or {}).get("decision")
            label = {"go": "初篩通過", "no_go": "初篩未過"}.get(decision, "未見初篩結論")
            lines.append(f'<p>{seen.astimezone(TPE):%Y/%m/%d} 收到 · {label} · {source_link(row)}'
                         f'<br>{h(row["refs"]["radar_fact"])}<br><small>{h(lid)}</small></p>')
        panels.append((w["expires"], wid, "".join(lines) + "</details>", len(matches)))

    panels.sort()
    close = [p[2] for p in panels if p[0] <= soon]
    later = [p[2] for p in panels if p[0] > soon]
    return ('<section id="radar-questions"><h2>雷達有消息，原題仍在等</h2>'
            f'<p>{len(linked)} 則收件，對到 {len(panels)} 條等待，共 {sum(p[3] for p in panels)} 組。</p>'
            '<p class="note">按到期日列出現有追源等待建立後的同公司雷達，含七日以前的收件。'
            '只供回查原件。初篩處理新題，這裡不判定舊題已答、漏追或應該重開。</p>'
            f'<h3>今天至 {soon} 到期 · {len(close)} 條</h3>'
            + "".join(close)
            + (f'<details><summary>較晚到期 · {len(later)} 條</summary>{"".join(later)}</details>' if later else "")
            + f'<details><summary>核對範圍</summary><p>一手文件追問 ｜ {summary(questions)}</p>'
              f'<p>雷達收件 ｜ {summary(sources)}</p><p>同公司未列組合 ｜ {summary(exclusions)}</p></details></section>')


def early_view(rows, watches, *, company_id=None):
    """依最近一輪追源收據展開，不混用舊 refs 或任何正式候選資格。"""
    from engine_b.intake_review import given

    direct = defaultdict(list)
    for w in watches:
        if w.get("wake_lead") and w.get("status") in ("active", "fired"):
            direct[w["wake_lead"]].append(w)
    cards = []
    for lid, row in rows.items():
        end = (row.get("transitions") or [{}])[-1]
        if row.get("status") != "parked" or end.get("to") != "parked" or not end.get("early"):
            continue
        if company_id and company_id not in given(row):
            continue
        q = end["early"]
        dates = "、".join(w.get("until") or w.get("expires") or "日期待核" for w in direct[lid])
        cards.append(f'<details><summary>假設待驗 · {h(q["early_question"])}</summary>'
                     f'<p>{h(end.get("research_change"))}</p><p>反證 ｜ {h(q["early_disproof"])}</p>'
                     f'<p>重查 ｜ {h(q["next"])} · {h(dates or "等待需覆核")}</p>'
                     f'<p>{h(q["early_source"])} · {source_link(row)} · {h(lid)}</p></details>')
    return "".join(cards)


def gate_view(groups, blocked):
    rows = groups["open"]
    labels = Counter(r.get("track_label") or r.get("track") or "待核" for r in rows)
    misses = Counter(r.get("gate_blocked_at") or "待核" for r in groups["missing"])
    return ('<section><h2>從問題到可開</h2>'
            '<p>早期問題只看證據、需要驗的事和反證。正式可開再逐檔檢查分軌、讀層、反證與定價脈絡。</p>'
            f'<p>可開 ｜ {summary(labels)}<br>缺 X 的未過項目 ｜ {summary(misses)}</p>'
            f'<p>宣告不要且其餘項目過關 {len(groups["pass"])} 份。另有 {len(blocked)} 份起始門未過。'
            '宣告不要時分軌這一項不適用，不能據此推論已排除 A。卡片與敘事的軌別若衝突，正式可開仍會卡住。</p>'
            '<p class="note">只有分軌未過也要回查原本缺什麼，不得只補標籤。</p></section>')


def report(root, now):
    now = now.astimezone(TPE)
    base = root / "library"
    docs = base / "private/alpha/briefs"
    paths = [root / "config/company_identity.json", base / "private/app/state/candidates.json",
             base / "leads/event_watches.json", base / "leads/pending_leads.json"]

    def snapshot():
        return [(p.stat().st_size, p.stat().st_mtime_ns) for p in paths]

    before = snapshot()
    registry = IdentityRegistry.from_path(paths[0])
    board, watches, store = [json.loads(p.read_text(encoding="utf-8-sig")) for p in paths[1:]]
    groups = board["groups"]
    missing = groups["missing"]
    cycle = [r for r in groups["open"] if r.get("track") == "cycle_timing"]
    others = groups["pass"] + board["side_groups"]["gate_blocked"]
    subjects = missing + cycle + others
    ids = [x.get("company_id") for x in subjects]
    if len(set(ids)) != len(ids) or any(not r.get("company_id") or
            registry.company_id_for_ticker(r["ticker"]) != r["company_id"] or
            registry.research_ticker(r["company_id"]) != r["ticker"] for r in subjects):
        raise ValueError("名冊、實體或候選分組衝突，請先核對")
    generated = datetime.fromisoformat(board["generated_at"])
    if generated.tzinfo is None or generated > now or board["today"] != now.date().isoformat():
        raise ValueError("候選板缺時間或非今日，請先確認既有物化結果")
    watch_index = defaultdict(list)
    for w in watches["watches"]:
        watch_index[w["watch_id"]].append(w)
    unassigned, recent = [], []
    counts, leads = group_leads(store["leads"], {x["company_id"] for x in missing}, now,
                                unassigned=unassigned, recent=recent, registry=registry)
    total = len(store["leads"])

    def name(row):
        return h(board["names"].get(row["ticker"]) or "名稱待補") + " · " + h(row["ticker"])

    def history(row):
        return previous_a(docs / (row["ticker"] + ".jsonl"), row)

    checks, polls, cards = Counter(), Counter(), []
    for row in missing:
        status, w = check_watch(row, watch_index, now.date())
        checks[status] += 1
        w = w or {}
        poll = w.get("poll") or {}
        mode = {True: "已啟用", False: "未啟用"}.get(poll.get("eligible"), "未確認")
        polls[mode] += 1
        linked = leads[row["company_id"]]
        failures = [i["label"] for i in row["start_gate"]["items"] if not i["ok"]]
        alarm = "" if status == "已登記" else f'<p class="warn">{h(status)}</p>'
        others_active = Counter(EVENT_NAMES.get(str(i.get("kind")), "類型待核") for i in watches["watches"]
                                if i.get("status") == "active" and i.get("kind") != "date"
                                and i.get("watch_id") != (row.get("watch") or {}).get("watch_id")
                                and row["company_id"] in (i.get("entities") or []))
        route = {True: "定期網搜", False: "未啟用定期網搜"}.get(poll.get("eligible"), "網搜設定待查")
        early = early_view(store["leads"], watches["watches"], company_id=row["company_id"])
        label = " · 有 A 軌問題待驗" if early else ""
        cards.append(f'<details><summary>{name(row)}{label} · {h(status)} · {route} · 同公司 {len(linked)} 則</summary>'
                     + early
                     + alarm + f'<p class="label">現行敘事 · {h(row["brief_id"])} · {h(history(row))}</p>'
                     f'<p>{h(row["reason"])}</p><p>機械門未過 ｜ {h("、".join(failures) or "無")}</p>'
                     f'<p class="label">原問題與回查條件</p><p>{h(w.get("note") or "待查原條件")}</p>'
                     f'<p>{h(_timing(w))}'
                     f' · 上次網搜 {h(poll.get("last_checked") or "無紀錄")} · {h(w.get("watch_id") or "待核")}</p>'
                     f'<p>另有同公司非日期等待 ｜ {summary(others_active)}。條件可能不同，不保證涵蓋缺口。</p>'
                     f'<p class="label">近七日同公司線索 · 不代表已回答原問題</p>{trail(linked)}</details>')

    body = ('<nav><a href="#funnel">初篩與停放</a><a href="#batches">排程對帳</a>'
            '<a href="#radar-questions">雷達與舊題</a><a href="#early">早期問題</a><a href="#missing">缺 X</a>'
            '<a href="#outside">未對到公司</a><a href="#cycle">週期時間差</a>'
            '<a href="#past">曾評估 A</a><a href="#coverage">查核邊界</a></nav>'
            + '<section id="early"><h2>A 軌問題待驗</h2><p>包含名冊外、缺 X 及先前未採用的線索。僅供追問，不改正式軌別。</p>'
            + (early_view(store["leads"], watches["watches"]) or "<p>目前沒有附來源與反證的早期問題。</p>")
            + "</section>"
            + gate_view(groups, board["side_groups"]["gate_blocked"])
            + funnel(recent, watches["watches"], root)
            + receipts(base / "private/heartbeat", now.date(), store["leads"])
            + radar_questions(store["leads"], watches["watches"], registry, now)
            + f'<section id="missing"><h2>缺 X · {len(missing)} 份敘事</h2>'
            f'<p>主等待 ｜ {summary(checks)}<br>主等待定期網搜 ｜ {summary(polls)}</p>'
            '<p class="note">新缺 X 主等待預設加入定期網搜。網搜與原本到期重問並行。'
            '未啟用定期網搜仍可能有收件、其他反證及到期回查。已啟用也不保證搜到。</p>'
            + "".join(cards) + "</section>")
    body += unassigned_view(unassigned, watches["watches"], now.date())
    kinds = Counter()
    lines = []
    for row in cycle:
        kind = "、".join(sorted({i["kind_label"] for i in row["rides"]})) or "讀圖待核"
        kinds[kind] += 1
        basis = "、".join(x.get("quote") or x["label"] for x in row["track_basis"])
        lines.append(f'<details><summary>{name(row)} · {h(kind)}<br><small>{h(basis or "未見分軌依據")}</small></summary>'
                     f'<p>{h(row["reason"])}</p><small>{h(row["brief_id"])} · '
                     f'{"頁面有缺項" if row["page_gaps"] else "有完整頁"}</small></details>')
    body += (f'<section id="cycle"><h2>週期時間差 · {len(cycle)} 份敘事</h2><p>{summary(kinds)}</p>'
             '<p>對手補貨後還剩什麼？對讀需求到來、自家交貨、同業復產三個時點。以下是原判斷，時點仍須逐份核原文。</p>'
             + "".join(lines) + '</section>')
    past = [(row, history(row)) for row in others]
    body += ('<section id="past"><h2>研究不要與起始門未過 · 回看前版</h2>'
             f'<p>{summary(Counter(msg.split(" · ")[0] for _, msg in past))}</p>'
             '<p class="note">只認曾明寫可開 A 的敘事。未分軌、無法核實或當時缺資料都不能反推為非 A。</p>')
    for row, msg in past:
        if msg != "未見明文 A 軌":
            state = "研究不要" if row["group"] == "pass" else "起始門未過"
            body += (f'<details><summary>{name(row)} · {state} · {h(msg)}</summary>'
                     f'<p>{h(row.get("reason") or "回查原判斷")}</p></details>')
    body += (f'</section><section id="coverage"><h2>查核邊界</h2><p>收件帳 {total} 則 ｜ {summary(counts)}</p>'
             '<p>以台北今天及前六日的首次收件為準。同一筆多公司事件只計一次，可在多家展開。'
            '早期問題另看最新停放，含先前收件。沒有回推歷史狀態，不涵蓋完全未進系統的事件。候選板與其餘檔案沒有共同交易。</p></section>')
    if snapshot() != before:
        raise ValueError("讀取中資料變動，請稍後重試")
    return page("原問題有沒有被接住？", f"ALPHA  /  {now:%Y.%m.%d %H:%M} 台北 · 現況查核",
                f"候選板 {generated.astimezone(TPE):%m/%d %H:%M} · 其餘取查核時現值 · 無自動改判", body)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("."))
    print(report(parser.parse_args().root, datetime.now(TPE)))

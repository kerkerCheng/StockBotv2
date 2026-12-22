"""晨間增量偵探。讀同輪原始線索對照與雷達，在排程研究回執保留可核對的短版。"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import Counter
from datetime import date, timedelta
from itertools import islice

from engine_b import attention, digest
from identity.registry import get_registry
from webapp.contracts import board_rows, canonical_digest, decision_reference, focus_roster

RAW = digest.ROOT / "library/raw"
DIRECTIONS = ("偏正面", "偏負面", "方向未明", "維持", "未完成")
PAGE_SIZE = 25


def _read(folder, kind, day):
    try:
        data = json.loads((folder / f"{kind}_{day}.json").read_text(encoding="utf-8"))
        if isinstance(data, dict) and data.get("date") == str(day):
            return data
    except (OSError, ValueError):
        pass
    return {}


def sources(day, *, folder=digest.OUT_DIR):
    """保留未連到任何實體的列。摘要的截斷只適用於摘要，與這裡無關。"""
    daily = _read(folder, "daily_run", day)
    batch = daily.get("run_id")
    impact = digest.load_impact(day, out_dir=folder) or {}
    radar = _read(folder, "radar", day)
    issues = []
    if not batch or daily.get("status") != "completed":
        issues.append("Daily 未完成或缺收據")
    if not batch or impact.get("date") != str(day) or impact.get("run_id") != batch:
        impact = {}
        issues.append("缺同輪線索對照")
    elif impact.get("error") or len(impact.get("rows") or []) != (impact.get("counts") or {}).get("leads"):
        issues.append("線索對照不完整")
    if not batch or radar.get("run_id") != batch or not isinstance(radar.get("accepted"), list):
        radar = {}
        issues.append("缺同輪雷達")
    steps = {s["key"]: s["status"] for s in daily.get("steps", [])}
    if steps.get("01_harvest") != "ok":
        issues.append("擷取未確認")
    if any(steps.get(k) != "ok" for k in ("01b_radar_prepare", "01c_radar_propose", "01e_radar_apply")):
        issues.append("雷達未確認完成")
    rows = {}
    for r in impact.get("rows") or ():
        lid = r.get("lead_id")
        if not lid or lid in rows:
            issues.append("線索缺號或重複")
            continue
        rows[lid] = dict(r)
    for r in radar.get("accepted", []):
        if not r.get("lead_id"):
            issues.append("雷達缺號")
            continue
        item = rows.setdefault(r["lead_id"], {"title": r.get("title")})
        item["radar"] = {k: r.get(k) for k in ("published_at", "publisher", "fact", "why", "url")}
    return batch, rows, list(dict.fromkeys(issues))


def targets(board):
    from webapp.contracts import focus_rows
    return {r["ticker"]: r for r in focus_rows(board)}


def hints(row, selected, registry):
    direct = {registry.research_ticker(cid) for key in ("entities_given", "entities_scanned")
              for cid in row.get(key) or ()}
    linked = set(row.get("narratives") or {})
    for w in row.get("watches") or ():
        linked.update(w.get("owners") or ())
    return sorted(direct & selected), sorted((direct | linked) & selected)


def packet(board, day, *, folder=digest.OUT_DIR, page=None, live_meetings=False):
    batch, rows, issues = sources(day, folder=folder)
    selected = targets(board)
    meetings = {}
    if live_meetings and not page:
        from datetime import datetime
        from engine_b import coverage_review, leads

        try:
            now = datetime.now(coverage_review.TPE)
            if now.date() != day or not leads.DEFAULT_LEADS_PATH.is_file():
                raise ValueError
            meetings = coverage_review.meetings_for_focus(
                leads.load(), now, {r["company_id"] for r in selected.values()})
        except (OSError, ValueError, KeyError, TypeError) as exc:
            issues.append(f"會後待查未核（{type(exc).__name__}）")
    reg, prefs = get_registry(), attention.load()
    previous = _read(folder, "drain_run", day - timedelta(days=1))
    pages = (len(rows) + PAGE_SIZE - 1) // PAGE_SIZE
    if page is not None and not 0 <= page <= pages:
        raise ValueError(f"頁碼須在 0 至 {pages}，0 是關注名單")
    yield {"批次": batch, "日期": str(day), "線索": len(rows), "缺口": issues + board_issues(board, day),
           "本頁": page, "線索頁數": pages, "每頁": PAGE_SIZE,
           **({} if page else {"版次回報": version_lines(selected, day, batch)})}
    if page:
        rows = dict(islice(rows.items(), (page - 1) * PAGE_SIZE, page * PAGE_SIZE))
    else:
        if previous.get("status") == "ok" and previous.get("focus"):
            yield {"前次研究回執僅供追查": previous["focus"]}
        for t, r in selected.items():
            bet = r.get("bet_line") or {}
            decision = (board.get("personal_decisions") or {}).get(r.get("company_id"))
            yield {"公司": t, "關注": r["attention"]["label"], "敘事": r.get("brief_id"),
                   **({"會後待查": meetings[r["company_id"]]} if r["company_id"] in meetings else {}),
                   **({"晨查原因": r["attention"]["reason"]} if r["attention"].get("reason") else {}),
                   "累積比較": ({"上次決定日": decision.get("date"), "當時版本": decision.get("brief_id"),
                                 "重看日": decision.get("until"), "查核": f"python -m crons.focus compare {t}"}
                              if decision else None),
                   "追問": prefs.get(r["company_id"], {}).get("question"), "賭注": bet.get("stake"),
                   "層": [i.get("node") for i in r.get("rides") or ()], "反證": bet.get("disproof"),
                   "驗證": [i.get("condition") for i in r.get("confirm") or ()]}
    if page == 0:
        return
    for lid, r in rows.items():
        direct, linked = hints(r, set(selected), reg)
        yield {"id": lid, "點名": direct, "可能相關": linked, "標題": r.get("title"), "雷達": r.get("radar")}


def edges(board, ticker, via=None):
    """不展開整張圖。第三跳只能從已找到的二跳公司定向查一層。"""
    from alpha.providers.detective import fetch_neighbor_rows

    target = targets(board).get(ticker)
    if not target:
        raise ValueError("請用關注名單上的研究代號")
    rows = fetch_neighbor_rows(target["company_id"])
    if via:
        cid = get_registry().company_id_for_ticker(via)
        if not cid or not any(r["nid"] == cid and r.get("hop") == 2 for r in rows):
            raise ValueError("指定的公司不在這檔的二跳客戶中")
        rows = [r for r in fetch_neighbor_rows(cid) if not r.get("via") and r.get("hop") != 2]
    yield {"起點": ticker, "第三跳經過": via, "路徑數": len(rows)}
    yield from rows


def replay(board, day, days, *, folder=digest.OUT_DIR):
    core = {t for t, r in targets(board).items() if r["attention"]["level"] == "core"}
    reg = get_registry()
    counts = Counter()
    gaps = {}
    for n in range(days):
        d = day - timedelta(days=n)
        _, rows, issues = sources(d, folder=folder)
        if issues:
            gaps[str(d)] = issues
        for r in rows.values():
            direct, linked = hints(r, core, reg)
            counts.update(rows=1, direct=int(bool(direct)), possible=int(bool(linked)),
                          unmapped_to_core=int(not linked), radar=int("radar" in r))
    return {"今日核心回放，非歷史持股或查證結論": sorted(core), "days": days, **counts, "缺口": gaps}


def capture(answer):
    """只收結尾協定，早報另外驗原文與當日身分，不把整段自由文字當作通知。"""
    return [s for s in str(answer or "").splitlines()
            if s.startswith(("關注批次｜", "關注版本｜", "關注｜", "觀察已檢｜", "累積影響｜", "故事待核｜")) and len(s) <= 650][:300]


def board_issues(board, day):
    issues = []
    if board.get("today") != str(day) or not board.get("attention_check"):
        issues.append("今日關注名單未就緒")
    if (board.get("holdings") or {}).get("status") != "ok":
        issues.append("持股未核對")
    return issues + (board.get("attention_check") or {}).get("errors", [])


def _quoted(ref, quote, root):
    """原文行只在本機核對。拒絕任意路徑、跳脫、指向庫外及不存在的行。"""
    match = re.fullmatch(r"([\w.-]+\.(?:txt|md)):(\d{1,7})", ref)
    if not match or not 6 <= len(quote.strip()) <= 120 or int(match[2]) < 1:
        return False
    path = root / match[1]
    try:
        if path.resolve().parent != root.resolve():
            return False
        with path.open(encoding="utf-8-sig") as f:
            return quote in next(islice(f, int(match[2]) - 1, None), "")
    except (OSError, UnicodeError, RuntimeError):
        return False


def _valid(parts, rows, raw):
    if len(parts) != 9:
        return False
    _, t, direction, leads, ref, quote, fact, impact, follow = parts
    if direction not in DIRECTIONS or not all(s.strip() and len(s) <= 85 for s in (fact, impact, follow)):
        return False
    if re.search(r"[@<>`#$\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069\[\]~*]|://|www\.|discord\.gg", fact + impact + follow, re.I):
        return False
    if leads != "-" and not set(leads.split(",")) <= rows.keys():
        return False
    if direction == "未完成":
        return True
    return _quoted(ref, quote, raw)


def _binding(row):
    return [row.get("company_id"), row.get("brief_id"), row["attention"]["level"]]


def _read_key(t, row, day, batch):
    data = json.dumps([str(day), batch, t, *_binding(row)], ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(data.encode("utf8")).hexdigest()[:16]


def _comparison_key(t, row, day, batch, decision):
    ref = decision_reference(decision)
    if not ref:
        return None
    return hashlib.sha256((_read_key(t, row, day, batch) + ref).encode()).hexdigest()[:16]


def compare(board, day, ticker, *, lookup=None):
    """本機研究者讀的原始比較資料。以最後人工選擇為基準，跨過所有中間版本。"""
    from alpha.providers import briefs
    from datetime import datetime, timezone

    row = targets(board).get(ticker)
    if not row or board.get("today") != str(day) or board.get("as_of") is not None:
        raise ValueError("不在當日關注名單")
    personal = (board.get("personal_decisions") or {}).get(row["company_id"])
    if not decision_reference(personal) or date.fromisoformat(personal["date"]) > day:
        raise ValueError("個人基準未核")
    lookup = lookup or briefs.raw_record
    def read(key):
        data = lookup(ticker, key)
        if (not key or not data or data.get("ticker") != ticker or data.get("company_id") != row["company_id"]
                or data.get("brief_id") != key or data.get("retracted")):
            raise ValueError("找不到可核對的敘事版本")
        stamp = datetime.fromisoformat(data["created_at"])
        if not stamp.tzinfo or stamp.astimezone(timezone(timedelta(hours=8))).date() > day:
            raise ValueError("敘事時間未核")
        return stamp, {k: data[k] for k in ("brief_id", "created_at", "slots", "disproof", "confirm", "candidate_state")
                       if k in data}
    start, original = read(personal["brief_id"])
    end, current = read(row["brief_id"])
    if start > end or start.astimezone(timezone(timedelta(hours=8))).date() > date.fromisoformat(personal["date"]):
        raise ValueError("個人決定與版本時間不合")
    if personal.get("recorded_at"):
        moment = datetime.fromisoformat(personal["recorded_at"])
        if not moment.tzinfo or start > moment:
            raise ValueError("原敘事晚於個人決定")
    return {"公司": ticker, "選擇": personal["choice"], "理由": personal["why"], "重看日": personal.get("until"),
            "決定日": personal["date"], "決定當時": original,
            "目前": current if original["brief_id"] != current["brief_id"] else "同版，仍須核對後續證據"}


def comparison_packet(board, day, ticker, *, folder=digest.OUT_DIR, lookup=None, page=None):
    """只列跨版增刪的原句，完整原文用兩個版號回查。分頁不截掉差異。"""
    from difflib import SequenceMatcher
    data = compare(board, day, ticker, lookup=lookup)
    before, after = data.pop("決定當時"), data.pop("目前")
    after = after if isinstance(after, dict) else before
    batch = sources(day, folder=folder)[0]
    if not batch:
        raise ValueError("今日批次未核")
    row = targets(board)[ticker]
    decision = board["personal_decisions"][row["company_id"]]
    def sections(doc):
        values = {part["key"]: re.findall(r"[^。！？\n]+[。！？]?", part["text"]) for part in doc["slots"]}
        for group in ("confirm", "disproof"):
            values[group] = [x["condition"] for x in doc.get(group) or ()]
        values["candidate_state"] = [str(doc.get("candidate_state") or {})]
        return values
    old, new = sections(before), sections(after)
    deltas = []
    for k in dict.fromkeys([*old, *new]):
        a, b = old.get(k, []), new.get(k, [])
        for kind, i, j, m, n in SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
            if kind != "equal":
                deltas.append({"欄位": k, "原": a[i:j], "現": b[m:n]})
    text = "\n".join(json.dumps(d, ensure_ascii=False) for d in deltas)
    pages = [text[i:i+3500] for i in range(0, len(text), 3500)] or ["敘事無文字差異，仍須核對後續證據"]
    index = page or 1
    if index < 1 or index > len(pages):
        raise ValueError("比較頁碼超出範圍")
    data.update(原版=before["brief_id"], 現版=after["brief_id"], 本頁=index, 頁數=len(pages),
                跨版增刪=pages[index-1])
    if index == len(pages):
        data["比較碼"] = _comparison_key(ticker, row, day, batch, decision)
    return data


def version_lines(selected, day, batch):
    """由第 0 頁產生可直接回傳的逐檔版次。某檔換版不牽連其他公司。"""
    pairs = [f"{t}={_read_key(t, r, day, batch)}" for t, r in selected.items()]
    return ["關注版本｜" + ",".join(pairs[i:i+8]) for i in range(0, len(pairs), 8)]


def _unverified(selected, day, batch, report, closing):
    reported = {}
    for line in report:
        if line.startswith("關注版本｜"):
            for pair in line.split("｜", 1)[1].split(","):
                t, _, key = pair.partition("=")
                reported.setdefault(t, []).append(key)
    # 逐檔核三個時點的聯集。關注改為背景時，現行名單已沒有這一列。
    prior = set(reported) | (set(closing) if isinstance(closing, dict) else set())
    for line in report:
        if line.startswith("觀察已檢｜"):
            prior.update(line.split("｜", 1)[1].split(","))
        elif line.startswith(("關注｜", "累積影響｜")):
            prior.add(line.split("｜")[1])
    return (prior - set(selected) - {""}) | {t for t, r in selected.items()
            if not r.get("company_id") or not r.get("brief_id") or not isinstance(closing, dict)
            or closing.get(t) != _binding(r) or reported.get(t) != [_read_key(t, r, day, batch)]}


def closing_context(day):
    """把收尾當時的版本留在同一張回執，盤中換版不得沿用晨間影響。"""
    from webapp.store import StateArtifactStore
    try:
        board, fresh = StateArtifactStore().read("candidates")
        if fresh.state == "fresh" and board.get("today") == str(day) and board.get("as_of") is None:
            return {t: _binding(r) for t, r in targets(board).items()}
    except Exception:
        pass  # 空對照不能確認任何一檔，不阻斷其他研究的交接
    return {}


IMPACTS = ("理由未變", "局部更新", "理由動搖", "條件觸及")


def _consequence(board, row, day, batch, decision, results, lookup):
    """只採用與本次逐檔證據、本人原選擇及兩版敘事對上的比較，不據此寫入決策。"""
    if len(results) != 1 or len(results[0]) != 5:
        return None
    _, t, key, effect, reason = results[0]
    if (effect not in IMPACTS or key != _comparison_key(t, row, day, batch, decision)
            or (effect == "條件觸及" and decision.get("choice") != "等到條件")
            or not 6 <= len(reason.strip()) <= 120 or re.search(
                r"[@<>`#$\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069\[\]~*]|://|www\.|discord\.gg", reason, re.I)):
        return None
    try:
        compare(board, day, t, lookup=lookup)
    except (AttributeError, KeyError, ValueError, OSError, TypeError):
        return None
    return {"since": decision["date"], "effect": effect, "reason": reason,
            "reference": decision_reference(decision),
            "revisit": effect in ("理由動搖", "條件觸及")}


def _sentence(text):
    return text.strip().rstrip("。.").rstrip()


def _check(direction, fact, impact, follow):
    """兩個入口共用事件與影響。個人比較即使失效也能獨立閱讀。"""
    quiet = direction == "維持" and _sentence(fact) == "無新增"
    return dict(direction=direction, fact=fact, impact=impact, follow=follow, quiet=quiet,
                summary=f"{_sentence(fact)}。{_sentence(impact)}。", next_step=f"接著看{follow}")


def _run_proof(record):
    """只核當時的研究回報。寄送後才加上的欄位不在查核範圍內。"""
    if record.get("status") != "ok" or not record.get("focus") or not record.get("focus_context"):
        return None
    return canonical_digest({k: record.get(k) for k in ("date", "focus", "focus_context")})


def _notice(row, decision, source, check, effect, proof):
    """個人理由、證據及今日事件分開核對。只封存摘要，不複製私人文字。"""
    return {
        "run": proof,
        "key": canonical_digest(dict(ticker=row["ticker"], company=row["company_id"],
                                     decision=decision_reference(decision),
                                     effect=effect["effect"], reason=_sentence(effect["reason"]))),
        "evidence": canonical_digest(dict(source=source, impact=_sentence(check["impact"]),
                                          follow=_sentence(check["follow"]))),
        "event": canonical_digest(dict(direction=check["direction"], fact=_sentence(check["fact"]))),
    }


def _comparison_display(effect, previous, notice, day, decision, check):
    """同一理由不用重問。只有當日事件也已講過，才可合併整列。"""
    same = decision.get("until") != str(day) and previous.get("key") == notice["key"]
    continuing = (same and previous.get("evidence") == notice["evidence"]
                  and (previous.get("event") == notice["event"] or check["quiet"]))
    revisit = effect["revisit"] and not same
    label = "值得重看" if revisit else ("延續追蹤" if continuing else "研究更新")
    summary = f"相對 {effect['since']} 的決定，{effect['effect']}。{_sentence(effect['reason'])}。"
    return dict(effect, revisit=revisit, continuing=continuing, label=label, summary=summary)


def review(board, day, *, folder=digest.OUT_DIR, raw=RAW, lookup=None, notices=None):
    """只讀收據。未交、缺原文、撞號、舊批次都不能算「維持」。"""
    problems = board_issues(board, day)
    if not board.get("attention_check") or board.get("today") != str(day) or board.get("as_of") is not None:
        return {"coverage": ["⚠ 增量偵探未完成｜" + "、".join(problems or ["非當日名單"])],
                "items": {}, "roster": {}, "incomplete": True, "unverified": []}
    batch, rows, gaps = sources(day, folder=folder)
    record = _read(folder, "drain_run", day)
    report = record.get("focus") or []
    if not isinstance(report, list) or not all(isinstance(s, str) for s in report):
        report = []
    checked = [s for s in report if s.startswith("關注批次｜")]
    if not batch or record.get("status") != "ok" or checked != [f"關注批次｜{batch}｜{len(rows)}"]:
        problems.append("未收到本輪完整回報")
        report = []
    selected = targets(board)
    changed = _unverified(selected, day, batch, report, record.get("focus_context")) if report else set()
    core = [t for t, r in selected.items() if r["attention"]["level"] == "core"]
    observed = set(selected) - set(core)
    reviewed = {t for s in report if s.startswith("觀察已檢｜") for t in s.split("｜", 1)[1].split(",")}
    reviewed -= changed
    items, totals, passages = {}, {}, {}
    for s in report:
        if s.startswith("故事待核｜"):
            parts = s.split("｜")
            if (len(parts) == 4 and parts[1] in selected
                    and re.fullmatch(r"(?:sp|tl)_[0-9a-f]{16}", parts[2])
                    and re.fullmatch(r"q[1-9][0-9]?", parts[3])):
                passages.setdefault(parts[1], []).append((parts[2], parts[3]))
        if s.startswith(("關注｜", "累積影響｜")):
            parts = s.split("｜")
            if parts[1] in selected:
                (items if parts[0] == "關注" else totals).setdefault(parts[1], []).append(parts)
    # 退出者也須可見。無法核定的外來字串只報缺口，不原樣推播。
    def safe(t):
        return t if isinstance(t, str) and re.fullmatch(r"[A-Za-z0-9._-]{1,36}", t) else "代號未核"
    unresolved = {safe(t) for t in changed}
    retired = sorted(safe(t) for t in changed - set(selected))
    aside = board["attention_check"]["separate"]
    out = [f"**每日追蹤** 核心 {len(core)} 檔，觀察已檢 {len(observed & reviewed)}/{len(observed)} 檔，中國 A 股另列 {aside} 檔"]
    if problems or gaps:
        out.append("⚠ " + "、".join(dict.fromkeys(problems + gaps)))
    if retired:
        out.append("⚠ 本輪移出或未對上名單，未核｜" + "、".join(retired))
    if changed & set(selected):
        out.append("⚠ 讀取、收尾或目前版本無法對照｜" + "、".join(sorted(changed & set(selected))))
    if observed - reviewed:
        out.append("觀察未檢｜" + "、".join(sorted(observed - reviewed)))
    checked_items, missing, incomplete, missing_comparison = {}, [], [], []
    decisions = board.get("personal_decisions") or {}
    from crons.early_cards import sent_focus
    yesterday = day - timedelta(days=1)
    proof = _run_proof(record)
    prior_proof = _run_proof(_read(folder, "drain_run", yesterday)) if decisions else None
    previous = sent_focus(folder, yesterday, _read(folder, "brief_send", yesterday)) if prior_proof else {}
    for t, r in selected.items():
        personal = decisions.get(r.get("company_id"))
        if t not in items and t in observed and not personal and t not in totals:
            continue
        results = items.get(t, [])
        name = (board.get("names") or {}).get(t)
        title = f"{name} {t}" if name and name != t else t
        if t in changed or len(results) != 1 or not _valid(results[0], rows, raw):
            missing.append(title)
            unresolved.add(t)
            continue
        _, _, direction, ids, ref, _, fact, impact, follow = results[0]
        if direction == "維持" and (gaps or problems):
            missing.append(title)
            unresolved.add(t)
            continue
        check = _check(direction, fact, impact, follow)
        checked_items[t] = dict(title=title, check=check, ref=ref, ids=ids, company_id=r["company_id"])
        # 只交接研究者點出的舊版位置，取用時另核實際長頁或卡的版本。沒有自由文字。
        if t in passages and direction != "未完成" and not check["quiet"]:
            check["passages"] = [dict(edition=k, section=q) for k, q in dict.fromkeys(passages[t])]
        if direction == "未完成":
            incomplete.append(title)
            unresolved.add(t)
        elif personal or t in totals:
            effect = _consequence(board, r, day, batch, personal, totals.get(t, []), lookup) if personal else None
            if effect is None or (effect["effect"] == "理由未變" and (gaps or problems)):
                missing_comparison.append(title)
                unresolved.add(t)
            else:
                notice = _notice(r, personal, results[0][4:6], check, effect, proof)
                old = previous.get(t, {})
                if not prior_proof or old.get("run") != prior_proof:
                    old = {}
                checked_items[t]["cumulative"] = _comparison_display(effect, old, notice, day, personal, check)
                if notices is not None:
                    notices[t] = notice
    if missing:
        out.append("⚠ 未完成或原文未核對｜" + "、".join(missing))
    if incomplete:
        out.append("⚠ 逐檔查核未完成｜" + "、".join(incomplete))
    if missing_comparison:
        out.append("⚠ 相對上次決定的累積影響未核｜" + "、".join(missing_comparison))
    if "personal_decisions" in board and board["personal_decisions"] is None:
        out.append("⚠ 個人選擇未載入，無法核對累積影響")
        problems.append("個人選擇未載入")
    unresolved.update(observed - reviewed)
    due = [t for t in core if selected[t]["attention"].get("due")]
    if due:
        out.append("核心追蹤滿 30 天，繼續追蹤中，可調為「有大變化再跟我說」｜" + "、".join(due))
    return {"coverage": out, "items": checked_items, "roster": focus_roster(board),
            "incomplete": bool(problems or gaps or unresolved), "unverified": sorted(unresolved)}


def assessments(board, day, *, folder=digest.OUT_DIR, raw=RAW):
    result = review(board, day, folder=folder, raw=raw)
    return result["coverage"], {t: {**row, **row["check"]} for t, row in result["items"].items()}


def lines(board, day, *, folder=digest.OUT_DIR, raw=RAW, full=False, notices=None, facts=None):
    pending = {}
    result = review(board, day, folder=folder, raw=raw, notices=pending)
    out, items = result["coverage"], result["items"]
    unchanged, continued = [], {}

    def bind(ticker, line):
        if notices is not None and not full and ticker in pending:
            notices[ticker] = dict(pending[ticker], line=hashlib.sha256(line.encode("utf8")).hexdigest())

    for ticket, item in items.items():
        title, check = item["title"], item["check"]
        comparison = item.get("cumulative")
        if not full and check["quiet"] and (not comparison or comparison["effect"] == "理由未變"):
            unchanged.append(title)
            continue
        if not full and comparison and comparison.get("continuing"):
            continued[ticket] = title
            continue
        source = f"（{item['ref']}）" if full and check["direction"] != "未完成" else ""
        personal = f"{comparison['label']}｜{comparison['summary']}" if comparison else ""
        conclusion = check["summary"] + check["next_step"]
        separator = "。" if personal and not conclusion.endswith("。") else ""
        line = f"**{title}｜{check['direction']}** {conclusion}{separator}{personal}{source}"
        out.append(line)
        if facts is not None and not full and check["direction"] != "未完成" and not check["quiet"]:
            first = _sentence(check["fact"])
            facts[ticket] = (item["company_id"], item["ids"], (first, first + "。", conclusion), line)
        bind(ticket, line)
    if unchanged:
        out.append("核過無新增｜" + "、".join(unchanged))
    if continued:
        # 只有前一封已驗明的提醒才能進這一列，連續多日仍須每一日都完整投遞。
        out.append("延續昨日結論｜" + "、".join(continued.values()))
        for ticket in continued:
            bind(ticket, out[-1])
    return out


def main():
    from portfolio.looked_log import today_local
    from webapp.store import StateArtifactStore

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("packet", "edges", "replay", "status", "compare"))
    parser.add_argument("ticker", nargs="?")
    parser.add_argument("--via")
    parser.add_argument("--page", type=int, help="packet 第 0 頁是研究問題，線索自第 1 頁起")
    parser.add_argument("--days", type=int, default=14)
    args = parser.parse_args()
    board, freshness = StateArtifactStore().read("candidates")
    day = today_local()
    if freshness.state != "fresh" or board.get("today") != str(day) or not board.get("attention_check"):
        parser.error("今日關注名單未就緒")
    if args.action == "compare":
        data = [comparison_packet(board, day, args.ticker, page=args.page)]
    elif args.action == "replay":
        data = [replay(board, day, args.days)]
    elif args.action == "packet":
        data = packet(board, day, page=args.page, live_meetings=True)
    elif args.action == "edges":
        data = edges(board, args.ticker, args.via)
    else:
        print("\n".join(lines(board, day, full=True)))
        return
    for item in data:
        print(json.dumps(item, ensure_ascii=False, separators=(",", ":")))


if __name__ == "__main__":
    main()

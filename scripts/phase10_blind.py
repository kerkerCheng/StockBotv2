"""10B.2 手動唯讀。先封存當時輸入，再鎖下追問，最後才對同批初篩。"""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

TPE = timezone(timedelta(hours=8))
THEMES = {
    "機器人": r"humanoid|robot|actuator|機器人|机器人|人形|ロボット|로봇|關節模組|減速機",
    "電力散熱": r"liquid cool|coolant|800\s*V|transformer|電力|液冷|配電|變壓器|蓄電|冷卻|水冷|cooling plate|power grid",
    "衛星航太": r"satellite|solar array|satcom|衛星|航太|火箭|spacecraft|rocket launch",
}


def stamp(s):
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        dt = parsedate_to_datetime(s)
    if not dt.tzinfo:
        raise ValueError("時間缺時區")
    return dt.astimezone(TPE)


def digest(obj):
    return hashlib.sha256(json.dumps(obj, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode()).hexdigest()


def read(folder, kind, day):
    return json.loads((folder / f"{kind}_{day}.json").read_text(encoding="utf-8-sig"))


def inputs(folder, day):
    run, batch = (read(folder, kind, day) for kind in ("daily_run", "triage_batch"))
    cap = stamp(batch["captured_at"])
    steps = [s for s in run["steps"] if s.get("key") == "06_triage_batch"]
    if not (run.get("run_id") and batch["run_id"] == run["run_id"]
            and batch["run_date"] == run["date"] == day.isoformat() and cap.date() == day
            and stamp(run["started_at"]) <= cap <= stamp(run["finished_at"])
            and batch["schema"] == "daily-capture-v1" and batch["step"] == "06_triage_batch"
            and batch["exit"] == 0 and len(steps) == 1 and steps[0]["status"] == "ok"
            and isinstance(batch["payload"], list)):
        raise ValueError(f"{day} 無法核對收件批次")
    seen = set()
    for r in batch["payload"]:
        lid = r["lead_id"]
        if not lid or lid in seen or r["status"] != "pending" or stamp(r["first_seen"]) > cap:
            raise ValueError(f"{day} 收件重號、時點或狀態不符")
        seen.add(lid)
        yield batch, r


def freeze(folder, start, end, *, _join=None):
    """只取首次可核的初篩輸入。原文時間衝突排除，不使用後來的圖片解讀或名單。"""
    if start > end:
        raise ValueError("日期區間錯誤")
    seen, rows, counts, excluded = set(), [], Counter(), []
    for offset in range((end-start).days + 1):
        day = start + timedelta(days=offset)
        for batch, r in inputs(folder, day):
            counts["input"] += 1
            lid = r["lead_id"]
            if lid in seen:
                counts["repeat"] += 1
                continue
            seen.add(lid)
            at = batch["captured_at"]
            pub = r.get("published_at")
            if pub:
                try:
                    # 只有曆日的公告不推測時分。能看見的上界取同批實際封存時間。
                    later = (date.fromisoformat(pub) > day if re.fullmatch(r"\d{4}-\d\d-\d\d", pub)
                             else stamp(pub) > stamp(at))
                    if later:
                        raise ValueError
                except (ValueError, TypeError, OverflowError):
                    counts["publication_conflict"] += 1
                    excluded.append([str(day), lid])
                    continue
            text = "\n".join(x for x in (r.get("title"), r.get("raw_text"), r.get("body_text"),
                                         (r.get("refs") or {}).get("radar_fact")) if x)
            themes = [k for k, v in THEMES.items() if re.search(v, text, re.I)]
            if not themes:
                counts["other" if text.strip() else "no_text"] += 1
                continue
            counts["panel"] += 1
            if _join is not None:
                _join[digest([batch["run_id"], lid])[:12]] = (batch["run_id"], r)
            rows.append(dict(key=digest([batch["run_id"], lid])[:12], day=str(day),
                             captured_at=at, first_seen=r["first_seen"], published_at=pub or None,
                             themes=themes, text=text, media=bool(r.get("media")),
                             source=r.get("source"), url=r.get("url")))
    if len({r["key"] for r in rows}) != len(rows):
        raise ValueError("案例代碼重複")
    return dict(start=str(start), end=str(end), counts=dict(counts), rows=rows, excluded=excluded)


def check_calls(panel, ballot, expected):
    if digest(ballot) != expected or ballot["panel"] != digest(panel):
        raise ValueError("題本或鎖定的判讀版本不同")
    rows = {r["key"]: r for r in panel["rows"]}
    used = set()
    if not ballot["calls"]:
        raise ValueError("沒有事前追問")
    for c in ballot["calls"]:
        key = c["key"]
        if (key in used or key not in rows or c["label"] not in ("追問", "對照", "反向", "已知")
                or not all(isinstance(c.get(k), str) and c[k].strip()
                           for k in ("subject", "question", "disproof", "excerpt"))
                or c["excerpt"] not in rows[key]["text"]):
            raise ValueError("追問重號、沒有反證或引文不符")
        used.add(key)


def trail(row, live, until):
    """實際分類只採原帳分類時間。提議不代表已套用，不拿目前停放原因回填。"""
    if (not live or any(live.get(k) != row.get(k) for k in
                        ("lead_id", "first_seen", "url", "source", "title", "published_at", "raw_text"))
            or (live.get("refs") or {}).get("radar_fact") != (row.get("refs") or {}).get("radar_fact")):
        return {"gap": "收件身分或時間不符"}
    try:
        seen = stamp(row["first_seen"])
        choices = []
        for rec in [*(live.get("triage_history") or []), live]:
            if rec is live and not rec.get("triage"):
                continue
            t = rec["triage"]
            at = stamp(t["decided_at"])
            if t["decision"] not in ("go", "no_go") or at < seen or (choices and at <= choices[-1][0]):
                raise ValueError
            if at <= until:
                choices.append((at, t["decision"], t.get("reason")))
        steps = [(stamp(e["at"]), e["to"]) for e in live.get("transitions", [])]
        if any(at < seen for at, _ in steps):
            raise ValueError
        return {"choices": [[at.isoformat(), value, why] for at, value, why in choices],
                "steps": sorted([at.isoformat(), name] for at, name in steps if at <= until)}
    except (TypeError, ValueError, KeyError, OverflowError):
        return {"gap": "歷史時間或決定不完整"}


def versions(records, seen, until):
    """用歷次作者明文宣告，不重跑今日起始門。只報收件當下及後續的變化。"""
    result = []
    try:
        history = sorted((stamp(e["created_at"]), e["brief_id"], e) for e in records
                         if stamp(e["created_at"]) <= until)
        if (len({r[2]["ticker"] for r in history}) > 1
                or len({r[0] for r in history}) != len(history)
                or len({r[1] for r in history}) != len(history)):
            raise ValueError
        for at, bid, e in history:
            state = e.get("candidate_state") or {}
            if e.get("retracted") is not False or e.get("record_version") != "investor-brief/v2":
                state = {}
            entry = dict(time=at.isoformat(), brief=bid, ticker=e["ticker"],
                         state=state.get("state"), track=state.get("track"),
                         watch=state.get("watch_id"), reason=state.get("reason"))
            if at <= seen:
                result = [entry]
            elif not result or any(result[-1][k] != entry[k] for k in ("state", "track", "watch")):
                result.append(entry)
        return {"at_intake": result.pop(0) if result and stamp(result[0]["time"]) <= seen else None,
                "later": result}
    except (ValueError, TypeError, KeyError, OverflowError):
        return {"gap": "敘事時間、識別或版本不完整"}


def reveal(root, panel, ballot, expected, until):
    from engine_b.intake_review import given, need_review

    folder = root / "library/private/heartbeat"
    start, end = (date.fromisoformat(panel[k]) for k in ("start", "end"))
    if until.tzinfo is None or until.astimezone(TPE).date() <= end:
        raise ValueError("揭曉截止時間不在觀察期")
    join = {}
    original = freeze(folder, start, end, _join=join)
    if panel != original:
        raise ValueError("封存版與當日輸入不同")
    check_calls(original, ballot, expected)
    store = read_ledger(root / "library/leads/pending_leads.json")["leads"]
    briefs = defaultdict(list)
    folder_briefs = root / "library/private/alpha/briefs"
    if not folder_briefs.is_dir():
        raise ValueError("敘事目錄缺失，無法核對公司歷史")
    paths = [p for p in folder_briefs.iterdir() if p.suffix == ".jsonl"]
    if not paths:
        raise ValueError("敘事目錄空白，無法核對公司歷史")
    for path in paths:
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            b = json.loads(line)
            if b.get("company_id"):
                briefs[b["company_id"]].append(b)
    answers = {c["key"]: c for c in ballot["calls"]}
    results = []
    for topic in original["rows"]:
        key = topic["key"]
        if key not in answers:
            continue
        run_id, r = join[key]
        lid, day = r["lead_id"], topic["day"]
        try:
            response = read(folder, "triage", day)
        except (FileNotFoundError, ValueError):
            response = {}
        items = [it for it in response.get("items", []) if it.get("lead_id") == lid]
        proposed = (items[0] if response.get("run_id") == run_id
                    and response.get("run_date") == day and len(items) == 1 else {})
        # 只測仍有原始欄位可驗的攔截條件。新版模型會不會自發問出問題是另一件事。
        guard = need_review(r, r, proposed, {"leads": {}}) if proposed.get("decision") == "no_go" else None
        results.append(dict(key=key, lid=lid, proposed=proposed.get("decision"), guard=guard,
                            trace=trail(r, store.get(lid), until),
                            companies={cid: versions(briefs[cid], stamp(r["first_seen"]), until)
                                       for cid in given(r)}))
    if {x["key"] for x in results} != set(answers):
        raise ValueError("批次變動，不能核對")
    return {"until": until.isoformat(), "ballot": expected, "cases": results}


def read_ledger(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def main():
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["freeze", "reveal"])
    parser.add_argument("--start", type=date.fromisoformat)
    parser.add_argument("--end", type=date.fromisoformat)
    parser.add_argument("--panel", type=Path)
    parser.add_argument("--ballot", type=Path)
    parser.add_argument("--sha256")
    parser.add_argument("--until", type=stamp)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    if args.action == "freeze":
        if not (args.start and args.end):
            parser.error("需指定 --start、--end")
        result = freeze(root / "library/private/heartbeat", args.start, args.end)
    else:
        if not all((args.panel, args.ballot, args.sha256, args.until)):
            parser.error("需指定 --panel、--ballot、--sha256、--until")
        result = reveal(root, read_ledger(args.panel), read_ledger(args.ballot), args.sha256, args.until)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

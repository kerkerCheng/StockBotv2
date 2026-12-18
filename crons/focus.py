"""晨間增量偵探。讀同輪原始線索對照與雷達，在排程研究回執保留可核對的短版。"""
from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from datetime import date, timedelta
from itertools import islice

from engine_b import attention, digest
from identity.registry import get_registry
from webapp.contracts import board_rows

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
    return {r["ticker"]: r for r in board_rows(board)
            if (r.get("attention") or {}).get("level") in ("core", "observe")}


def hints(row, selected, registry):
    direct = {registry.research_ticker(cid) for key in ("entities_given", "entities_scanned")
              for cid in row.get(key) or ()}
    linked = set(row.get("narratives") or {})
    for w in row.get("watches") or ():
        linked.update(w.get("owners") or ())
    return sorted(direct & selected), sorted((direct | linked) & selected)


def packet(board, day, *, folder=digest.OUT_DIR, page=None):
    batch, rows, issues = sources(day, folder=folder)
    selected = targets(board)
    reg, prefs = get_registry(), attention.load()
    previous = _read(folder, "drain_run", day - timedelta(days=1))
    pages = (len(rows) + PAGE_SIZE - 1) // PAGE_SIZE
    if page is not None and not 0 <= page <= pages:
        raise ValueError(f"頁碼須在 0 至 {pages}，0 是關注名單")
    yield {"批次": batch, "日期": str(day), "線索": len(rows), "缺口": issues + board_issues(board, day),
           "本頁": page, "線索頁數": pages, "每頁": PAGE_SIZE}
    if page:
        rows = dict(islice(rows.items(), (page - 1) * PAGE_SIZE, page * PAGE_SIZE))
    else:
        if previous.get("status") == "ok" and previous.get("focus"):
            yield {"前次研究回執僅供追查": previous["focus"]}
        for t, r in selected.items():
            bet = r.get("bet_line") or {}
            yield {"公司": t, "關注": r["attention"]["label"], "敘事": r.get("brief_id"),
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
            if s.startswith(("關注批次｜", "關注｜", "觀察已檢｜")) and len(s) <= 650][:100]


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


def lines(board, day, *, folder=digest.OUT_DIR, raw=RAW, full=False):
    """只讀收據。未交、缺原文、撞號、舊批次都不能算「維持」。"""
    problems = board_issues(board, day)
    if not board.get("attention_check") or board.get("today") != str(day):
        return ["⚠ 增量偵探未完成｜" + "、".join(problems)]
    batch, rows, gaps = sources(day, folder=folder)
    record = _read(folder, "drain_run", day)
    report = record.get("focus") or []
    checked = [s for s in report if s.startswith("關注批次｜")]
    if not batch or record.get("status") != "ok" or checked != [f"關注批次｜{batch}｜{len(rows)}"]:
        problems.append("未收到本輪完整回報")
        report = []
    selected = targets(board)
    core = [t for t, r in selected.items() if r["attention"]["level"] == "core"]
    observed = set(selected) - set(core)
    reviewed = {t for s in report if s.startswith("觀察已檢｜") for t in s.split("｜", 1)[1].split(",")}
    items = {}
    for s in report:
        if s.startswith("關注｜"):
            parts = s.split("｜")
            if parts[1] not in selected:
                problems.append("回報有名單外代號")
                continue
            items.setdefault(parts[1], []).append(parts)
    aside = board["attention_check"]["separate"]
    out = [f"**每日追蹤** 核心 {len(core)} 檔，觀察已檢 {len(observed & reviewed)}/{len(observed)} 檔，中國 A 股另列 {aside} 檔"]
    if problems or gaps:
        out.append("⚠ " + "、".join(dict.fromkeys(problems + gaps)))
    if observed - reviewed:
        out.append("觀察未檢｜" + "、".join(sorted(observed - reviewed)))
    unchanged, missing = [], []
    for t, r in selected.items():
        if t not in items and t in observed:
            continue
        results = items.get(t, [])
        name = (board.get("names") or {}).get(t)
        title = f"{name} {t}" if name and name != t else t
        if len(results) != 1 or not _valid(results[0], rows, raw):
            missing.append(title)
            continue
        _, _, direction, _, ref, _, fact, impact, follow = results[0]
        if direction == "維持" and (gaps or problems):
            missing.append(title)
            continue
        if not full and direction == "維持" and fact == "無新增":
            unchanged.append(title)
            continue
        source = f"（{ref}）" if full and direction != "未完成" else ""
        out.append(f"**{title}｜{direction}** {fact.rstrip('。')}。{impact.rstrip('。')}。接著看{follow}{source}　`我要看這檔 {t}`")
    if unchanged:
        out.append("核過無新增｜" + "、".join(unchanged))
    if missing:
        out.append("⚠ 未完成或原文未核對｜" + "、".join(missing))
    due = [t for t in core if selected[t]["attention"].get("due")]
    if due:
        out.append("核心追蹤滿 30 天，繼續追蹤中，可調為「有大變化再跟我說」｜" + "、".join(due))
    return out


def main():
    from portfolio.looked_log import today_local
    from webapp.store import StateArtifactStore

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("packet", "edges", "replay", "status"))
    parser.add_argument("ticker", nargs="?")
    parser.add_argument("--via")
    parser.add_argument("--page", type=int, help="packet 第 0 頁是研究問題，線索自第 1 頁起")
    parser.add_argument("--days", type=int, default=14)
    args = parser.parse_args()
    board, freshness = StateArtifactStore().read("candidates")
    day = today_local()
    if freshness.state != "fresh" or board.get("today") != str(day) or not board.get("attention_check"):
        parser.error("今日關注名單未就緒")
    if args.action == "replay":
        data = [replay(board, day, args.days)]
    elif args.action == "packet":
        data = packet(board, day, page=args.page)
    elif args.action == "edges":
        data = edges(board, args.ticker, args.via)
    else:
        print("\n".join(lines(board, day, full=True)))
        return
    for item in data:
        print(json.dumps(item, ensure_ascii=False, separators=(",", ":")))


if __name__ == "__main__":
    main()

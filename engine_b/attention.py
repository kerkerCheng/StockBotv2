"""個人研究關注設定。只有互動者可改。與候選門、個人選擇、研究帳各自獨立。"""
from __future__ import annotations

import argparse
import json
import re
from datetime import date, timedelta
from pathlib import Path

from identity.registry import get_registry

PREFS = Path(__file__).resolve().parents[1] / "library/private/attention.json"
LABELS = {"core": "核心追蹤", "observe": "持續觀察", "background": "背景研究"}


def load(path: Path = PREFS) -> dict:
    try:
        prefs = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    if not isinstance(prefs, dict):
        raise ValueError("關注設定格式不符")
    for cid, item in prefs.items():
        if (not cid.startswith("co:") or not isinstance(item, dict)
                or item.get("level") not in LABELS or not isinstance(item.get("question", ""), str)):
            raise ValueError("關注設定有無效公司或等級")
        date.fromisoformat(item["since"])
    return prefs


def attach(board: dict, *, today: date, prefs=None, registry=None) -> None:
    """關注跟著公司走。市場由名冊研究代號判定，無法解析的保留在主名單並揭露。"""
    from alpha.candidates import page_done
    from webapp.contracts import board_rows

    errors = []
    try:
        prefs = load() if prefs is None else prefs
    except (OSError, ValueError, KeyError, TypeError) as exc:
        errors.append(f"關注設定讀不到（{type(exc).__name__}）")
        prefs = {}
    registry = registry or get_registry()
    rows = board_rows(board)
    counts = dict.fromkeys(LABELS, 0)
    seen = set()
    separate = 0
    failed = {id(r) for r in (board.get("side_groups") or {}).get("precondition_failed") or ()}
    for row in rows:
        cid, t = row.get("company_id"), row.get("ticker")
        known = bool(t and cid and registry.company_id_for_ticker(t) == cid)
        canonical = registry.research_ticker(cid) if known else None
        if not canonical:
            errors.append(f"{t} 名冊未核對")
        else:
            seen.add(cid)
        # 滬深 B 股 900 / 200 不屬於 A 股，港股與海外掛牌仍留在主清單。
        mainland = bool(re.fullmatch(r"(?:6\d{5}\.SS|[03]\d{5}\.SZ|\d{6}\.BJ)", canonical or ""))
        held = row.get("group") == "held" or (row.get("light") or {}).get("key") == "held"
        pref = prefs.get(cid) if known else None
        review = None
        # 反證待查時，不能因為它自己擋住可開就跳過晨查。只讀四門的結構，不解析理由文字。
        recheck = (known and not held and not pref and not mainland and id(row) in failed
                   and row.get("declared") == "open" and page_done(row) is True
                   and any(i.get("key") == "disproof" and i.get("ok") is False
                           for i in (row.get("start_gate") or {}).get("items") or ()))
        if held:
            level = "core"
        elif pref:
            level = pref["level"]
            if level == "core":
                review = (date.fromisoformat(pref["since"]) + timedelta(days=30)).isoformat()
        elif recheck or (not mainland and row.get("group") == "open" and page_done(row) is True):
            level = "observe"
        else:
            level = "background"
        aside = mainland and level == "background"
        separate += int(aside)
        counts[level] += 1
        row["attention"] = {"level": level, "label": LABELS[level], "separate": aside,
                            "review": review, "due": bool(review and review <= today.isoformat())}
        if recheck:
            row["attention"]["reason"] = "反證待核"
    for cid in prefs.keys() - seen:
        errors.append(f"{registry.research_ticker(cid) or cid} 關注設定未對到名單")
    board["attention_check"] = {"counts": counts, "total": len(rows), "separate": separate, "errors": errors,
                                "levels": list(LABELS.values())}


def visible_choices(rows):
    """中國 A 股暫不主動問決策。以前明示等到某天的仍準時提醒。"""
    return [r for r in rows if not (r.get("attention") or {}).get("separate") or r.get("wait_expired")]


def main():
    from engine_b import writer_lock
    from portfolio.looked_log import today_local
    from webapp.materialize import refresh_attention

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("level", choices=[*LABELS, "default"])
    parser.add_argument("tickers", nargs="+")
    parser.add_argument("--question", help="只留研究問題，省略沿用前次")
    args = parser.parse_args()
    if args.question and (len(args.tickers) != 1 or len(args.question) > 200 or "\n" in args.question):
        parser.error("研究問題限單一標的一行 200 字")
    writer_lock.require_interactive_owner()
    lease = writer_lock.require_writer(interactive=True)["lease_id"]
    today = today_local()
    reg = get_registry()
    with writer_lock.interactive_commit(lease):
        prefs = load()
        for ticker in args.tickers:
            cid = reg.company_id_for_ticker(ticker.upper())
            if not cid:
                parser.error(f"{ticker} 名冊無法解析，整批未寫入")
            if args.level == "default":
                prefs.pop(cid, None)
            else:
                q = args.question if args.question is not None else prefs.get(cid, {}).get("question", "")
                prefs[cid] = {"level": args.level, "since": today.isoformat(), "question": q}
        PREFS.parent.mkdir(parents=True, exist_ok=True)
        tmp = PREFS.with_suffix(".tmp")
        tmp.write_text(json.dumps(prefs, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp.replace(PREFS)
        print("關注設定已存", *args.tickers, LABELS.get(args.level, "回到預設"))
        print(refresh_attention(today))


if __name__ == "__main__":
    main()

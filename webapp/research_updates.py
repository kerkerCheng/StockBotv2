"""研究輪交付的投影。只在物化時讀兩版敘事，永不推定個人已看或已決定。"""
from datetime import datetime, timedelta, timezone

from webapp.contracts import board_rows

TPE = timezone(timedelta(hours=8))
SECTIONS = {
    "our_bet": "押注理由", "demand": "需求", "position": "供應位置", "bottleneck": "瓶頸",
    "what_must_be_true": "成立條件", "when": "核查時點", "magnitude": "放量幅度", "priced_in": "定價",
}


def revision(old, new, row, previous):
    """直接比使用者上次決定和當前敘事，可跨數版。只交欄名，不交底稿或把改字當改判。"""
    if not all(isinstance(r, dict) and r.get("company_id") == row["company_id"]
               and r.get("ticker") == row["ticker"] and r.get("brief_id") == key and key
               and not r.get("retracted") for r, key in ((old, previous), (new, row["brief_id"]))):
        return None
    def sections(r):
        return {s["key"]: s["text"] for s in r["slots"]}
    left, right = sections(old), sections(new)
    changed = [label for k, label in SECTIONS.items() if left.get(k) != right.get(k)]
    for k, label in (("disproof", "反證"), ("confirm", "確認條件")):
        if old.get(k) != new.get(k):
            changed.append(label)
    if (old.get("candidate_state") or {}).get("state") != (new.get("candidate_state") or {}).get("state"):
        changed.insert(0, "候選狀態")
    stamp = datetime.fromisoformat(new["created_at"])
    prior = datetime.fromisoformat(old["created_at"])
    if not stamp.tzinfo or not prior.tzinfo or prior > stamp or previous == row["brief_id"]:
        return None
    return {"date": stamp.astimezone(TPE).date().isoformat(), "sections": changed}


def build(board, day, folder=None, *, raw=None, lookup=None):
    from crons import focus
    from alpha.providers import briefs

    if board.get("today") != str(day) or board.get("as_of") is not None:
        return {"absence": "尚未取得當日名單"}
    # 研究寫入更新候選板時先算版本差異。晨報另加同批查核，兩者各有自己的有效期。
    lookup = lookup or briefs.raw_record
    review = (focus.review(board, day, folder=folder, raw=raw or focus.RAW, lookup=lookup)
              if folder is not None else {})
    checks = review.pop("items", {})
    updates = {}
    for r in board_rows(board):
        t, cid, key = r.get("ticker"), r.get("company_id"), r.get("brief_id")
        if not t or not cid or not key:
            continue
        personal = (board.get("personal_decisions") or {}).get(cid) or {}
        previous = personal.get("brief_id")
        changed = bool(previous and previous != key)
        item = checks.get(t)
        level = (r.get("attention") or {}).get("level")
        if not item and not changed:
            continue
        entry = {"company_id": cid, "brief_id": key, "previous": previous, "day": str(day)}
        if item:
            entry["level"] = level
            entry["check"] = item["check"]
            if item.get("cumulative"):
                entry["cumulative"] = item["cumulative"]
        if changed:
            try:
                entry["revision"] = revision(lookup(t, previous), lookup(t, key), r, previous)
                if entry["revision"] and entry["revision"]["date"] > str(day):
                    entry["revision"] = None
            except (AttributeError, OSError, ValueError, TypeError, KeyError):
                entry["revision"] = None
        if item or entry.get("revision"):
            bet = r.get("bet_line") or {}
            entry["stake"] = bet.get("stake")
            entry["disproof"] = (bet.get("disproof") or {}).get("condition")
        updates[t] = entry
    return {"date": str(day), "rows": updates, **review}

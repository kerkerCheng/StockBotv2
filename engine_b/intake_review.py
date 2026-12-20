"""初篩補入已登記的脈絡。只轉回既有補分流程，不創造研究主張。"""
from __future__ import annotations

from collections import Counter, defaultdict
import re

from engine_b.lead_images import attach_images
from .lead_state import content_key, covered, evidence_version, given, public_original, relay, title_only


def prepare(rows, store, watch_data, *, images=True):
    """只在已截斷的初篩副本上補資料。雷達只攜帶明指的等待，不送敘事、使用者筆記或部位。"""
    watches = {w["watch_id"]: w for w in watch_data.get("watches", [])}
    known = defaultdict(list)
    for other in store["leads"].values():
        if other.get("status") in ("applied", "parked"):
            key = content_key(other)
            if key:
                known[key].append(other)
    rows = [dict(row, review_version=2) for row in rows]
    counts = Counter(input=len(rows))
    if images:
        attach_images(rows)
    for row in rows:
        refs = row.get("refs") or {}
        context = []
        for wid in refs.get("relates_to") or []:
            w = watches.get(wid) or {}
            context.append({"watch_id": wid, "status": w.get("status", "待核"),
                            "kind": w.get("kind"), "entities": w.get("entities") or [],
                            "condition": str(w.get("condition") or w.get("fact") or "")[:300]})
        if context:
            row["review_watches"] = context
            counts["linked"] += 1
        matches = [other["lead_id"] for other in known.get(content_key(row), ()) if covered(row, other)]
        if matches:
            row["covered_by"] = matches[0]
            row["covered_version"] = evidence_version(store["leads"][matches[0]])
            counts["covered"] += 1
        counts.update(item["status"] for item in row.get("image_review") or [])
    return rows, dict(counts)


def need_review(row, sent, item, store):
    """回覆只可建議 FILTER。資訊缺口交同輪 drain 補分，不能偽造 PASS 的分類。"""
    refs = row.get("refs") or {}
    kind = item.get("filter_kind")
    if title_only(row):
        return "搜尋標題另查，先讀原件，不能單憑標題濾掉"
    if refs.get("relates_to"):
        return "已指向等待，先對原條件、舊里程碑與新原件"
    if relay(item):
        proof = sent.get("covered_by")
        if not proof or not covered(row, store["leads"].get(proof), sent):
            return "未核到承接同一事實的原件，回查公告或同批來源"
    if kind == "unreadable":
        return "原件尚未讀到，需補讀"
    if row.get("media"):
        images = sent.get("image_review") or []
        if (not isinstance(row["media"], list) or len(images) != len(row["media"]) or
                any(not isinstance(o, dict) or not isinstance(m, dict) or not isinstance(m.get("cache"), dict)
                    or o.get("status") != "讀到文字" or not o.get("text") or o.get("truncated")
                    or not o.get("sha256") or o["sha256"] != (m.get("cache") or {}).get("sha256")
                    for o, m in zip(images, row["media"]))):
            return "附件未讀完整，核對本機原圖"
    if str(row.get("source", "")).startswith("x:") and re.fullmatch(
            r"(?:https?://\S+\s*)+", str(row.get("raw_text") or row.get("title") or "").strip()):
        return "只見網址，先核對指向的公開來源"
    return ""

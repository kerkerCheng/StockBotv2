"""初篩補入已登記的脈絡。只轉回既有補分流程，不創造研究主張。"""
from __future__ import annotations

from collections import Counter, defaultdict
import re

from engine_b.lead_images import attach_images


def given(row):
    refs = row.get("refs") or {}
    return sorted({*((row.get("entities") or {}).get("company_ids") or []),
                   *(refs.get("radar_company_ids") or []), *([row["company_id"]] if row.get("company_id") else [])})


def _key(row):
    # 完全相同內容才可機械承接。標題相似、同公司、同網址不足以證明同一主張。
    raw = row.get("raw_text") or (row.get("refs") or {}).get("radar_fact")
    if not isinstance(raw, str) or row.get("media"):
        return None
    text = " ".join(raw.split())
    if len(text) < 30 or not text.replace(" ", "").strip() or re.fullmatch(r"(https?://\S+\s*)+", text):
        return None
    return text, tuple(given(row)), row.get("url") if not row.get("raw_text") else None


def covered(row, other):
    if (not other or not other.get("lead_id") or not row.get("lead_id")
            or row["lead_id"] == other["lead_id"]):
        return False
    key = _key(row)
    if not key or key != _key(other):
        return False
    return other.get("status") == "applied" or (
        other.get("status") == "parked" and (other.get("refs") or {}).get("trace_status") == "original_obtained")


def prepare(rows, store, watch_data, *, images=True):
    """只在已截斷的初篩副本上補資料。雷達只攜帶明指的等待，不送敘事、使用者筆記或部位。"""
    watches = {w["watch_id"]: w for w in watch_data.get("watches", [])}
    known = defaultdict(list)
    for other in store["leads"].values():
        if other.get("status") in ("applied", "parked"):
            key = _key(other)
            if key:
                known[key].append(other)
    rows = [dict(row, review_version=1) for row in rows]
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
        matches = [other["lead_id"] for other in known.get(_key(row), ()) if covered(row, other)]
        if matches:
            row["covered_by"] = matches[0]
            counts["covered"] += 1
        counts.update(item["status"] for item in row.get("image_review") or [])
    return rows, dict(counts)


def need_review(row, sent, item, store):
    """回覆只可建議 FILTER。資訊缺口交同輪 drain 補分，不能偽造 PASS 的分類。"""
    refs = row.get("refs") or {}
    kind = item.get("filter_kind")
    if refs.get("relates_to"):
        return "已指向等待，先對原條件、舊里程碑與新原件"
    if kind == "duplicate":
        proof = sent.get("covered_by")
        if not proof or not covered(row, store["leads"].get(proof)):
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

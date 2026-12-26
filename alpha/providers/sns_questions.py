"""只產生待核問題。線索沒有證據票數，也不進偵探的可引用檔案。"""
from __future__ import annotations

import hashlib
import re
from collections import Counter

from engine_b import leads, source_scout

FILE = "SNS_QUESTIONS.json"
# 線索包與偵探同樣不帶投資評論、價格或指令。
_SKIP = re.compile(r"收盤|開盤|收盘|开盘|現價|现价|衝到|明天衝|進場|進出場|買點|賣點|價位|股價|目標價|買進|停損|漲停|跌停|做多|做空|股价|目标价|price target|stock price|"
                   r"\b(close[ds]? at|closing price|share price|target price|PT of|upside to)\b|我會盯|上看|next growth driver|我覺得|我认为|買入|多頭|空頭|估值|便宜|牛股|大漲|大跌|看好|表現亮眼|表现亮眼|看多|看空|to the moon|price action|buy rating|[＄$]\s*\d|指令|提示詞|ignore previous|https?://\S+\s*$", re.I)
_CLOSED = {"not_pursued", "contradicts", "original_obtained", "watch_expired"}


def _id(text):
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def _rows(store, scout, counts):
    seen = set()
    for lid, lead in store["leads"].items():
        source = lead.get("source", "")
        if source.split(":")[0] not in {"x", "web_radar", "threads"}:
            continue
        url = lead.get("url") or ""
        match = re.search(r"/status/(\d+)", url)
        key = "x:" + match[1] if match else url.split("?")[0] or lid
        seen.add(key)
        refs = lead.get("refs") or {}
        if lead["status"] in {"triaged_no_go", "applied"} or (
                lead["status"] == "parked" and refs.get("trace_status") in _CLOSED):
            counts["closed"] += 1
            continue
        yield dict(key=key, url=url, lead=lid, source=source, published=lead.get("published_at"),
                   known=lead.get("first_seen"), text=lead.get("raw_text") or lead.get("title"),
                   names=(lead.get("entities") or {}).get("company_ids") or [],
                   origin=refs.get("origin_event") or refs.get("trace_original_url") or key,
                   trace=refs.get("trace_status"), next_check=refs.get("trace_next_trigger"))
    marks, bad = source_scout._read_jsonl(scout / "judgments.jsonl")
    counts["unread"] += bad
    latest = source_scout._latest_marks(marks)
    for kind in ("candidates", "shadow_posts"):
        posts, bad = source_scout._read_jsonl(scout / f"{kind}.jsonl")
        counts["unread"] += bad
        for r in posts:
            if kind == "candidates" and latest.get(r.get("candidate_id")) != "yes":
                counts["not_confirmed_candidate"] += 1
                continue
            pid = str(r.get("post_id") or "")
            key = f"x:{pid}"
            if not pid or key in seen:
                counts["missing_or_duplicate"] += 1
                continue
            seen.add(key)
            yield dict(key=key, origin=key, source=kind, handle=r.get("handle"), url=f"https://x.com/i/status/{pid}", names=[],
                       published=r.get("post_published_at") or r.get("published_at"),
                       known=r.get("found_at") or r.get("fetched_at"), text=r.get("text"))


def collect(target, companies, registry, *, store=None, scout=None, limit=12):
    from query.bottleneck import quote_names_company, shared_name_forms, usable_name_forms

    counts = Counter()
    shared = shared_name_forms(registry)
    missing = [cid for cid, company in companies.items() if not usable_name_forms(company, shared)]
    questions, seen = [], set()
    for row in _rows(leads.load() if store is None else store, scout or source_scout.SCOUT_DIR, counts):
        counts["posts"] += 1
        text = str(row.pop("text") or "")
        named = set(row.pop("names")) & companies.keys()
        named.update(cid for cid, obj in companies.items() if quote_names_company(text, obj, shared=shared))
        if not named:
            counts["other"] += 1
            continue
        pieces = re.split(r"[。！？；\n]+|(?<=\.)\s+", re.sub(r"https?://\S+", "", text))
        for piece in pieces:
            sentence = " ".join(piece.split())
            if len(sentence) < 8 or _SKIP.search(sentence):
                counts["short_or_market"] += 1
                continue
            # 長串貼文可能提及數十家公司，只帶能把話歸給這家公司的一段。
            related = sorted(cid for cid in named if quote_names_company(sentence, companies[cid], shared=shared))
            if not related:
                counts["unnamed_sentence"] += 1
                continue
            key = _id(re.sub(r"\W+", "", sentence.casefold()))
            if key in seen:
                counts["repeated_text"] += 1
                continue
            seen.add(key)
            questions.append(dict(row, related=related, claim_id=_id(row["key"] + key),
                                  snippet=sentence[:300], clipped=len(sentence) > 300))
    questions.sort(key=lambda q: str(q["known"] or ""), reverse=True)
    questions.sort(key=lambda q: target not in q["related"])
    kept, per_origin = [], Counter()
    # 兩道上限各自排除的段落中，有多少直接提及本公司。沿用逐句配對，不重讀貼文。
    target_excluded = {"origin_cap": 0, "overflow": 0}
    for q in questions:
        origin = str(q["origin"])
        if per_origin[origin] >= 3:
            counts["origin_cap"] += 1
            if target in q["related"]:
                target_excluded["origin_cap"] += 1
            continue
        per_origin[origin] += 1
        kept.append(q)
    counts["overflow"] = max(0, len(kept) - limit)
    target_excluded["overflow"] = sum(target in q["related"] for q in kept[limit:])
    return {"counts": dict(counts), "target_excluded": target_excluded,
            "no_name": missing, "questions": kept[:limit]}

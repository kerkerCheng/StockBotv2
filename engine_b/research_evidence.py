"""研究交接和每日交付共用一次原件、時間及公開條件核對。只讀原帳，不產生快取。"""
from __future__ import annotations

from datetime import datetime
import re

from . import early_research, lead_state


def clean(value):
    text = " ".join(str(value or "").split())
    if not early_research.public_text(text) or re.search(r"(?i)(?:https?|directed)://", text):
        return ""
    text = re.sub(r"\b(?:ew_\d+(?:-\d+)*|lead_[a-f0-9]+|co:[a-z0-9_]+)\b", "", text)
    return " ".join(text.strip("｜、 ").split())


def document_source(raw, *, originals=()):
    prefix, url, suffix = early_research.document_source(raw, originals=originals)
    label = " · ".join(filter(None, (clean(prefix), clean(suffix))))
    return label, url if early_research.public_url(url) else ""


def parse_time(value):
    try:
        stamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return stamp if stamp.utcoffset() is not None else None


def public_note(value):
    if not early_research.public_text(value):
        return ""
    return clean(value).replace("`", "ʼ")


def public_link(value):
    return value if early_research.public_url(value) else ""


def _source(row, end, refs, original, document):
    """點名題的內部地址不是原訊。只用該題已驗的公開文件，原件與早期引文可能是兩份。"""
    raw = row.get("url")
    if not (str(row.get("source")).startswith("directed:") and str(raw).lower().startswith("directed://")):
        return public_link(raw)
    if document and refs.get("trace_status") in {"original_obtained", "partial"}:
        return document
    if ("research_evidence_version" in end and refs.get("trace_status") == "original_obtained"
            and refs.get("trace_original_date") and original):
        return original
    return ""


def verify(lid, row, end, *, early=None):
    """同一筆終局在短版、薄卡及查核明細只用這個判斷。時間窗另決定它今天是否新增。"""
    refs = row.get("refs") or {}
    note = end.get("research_change")
    at = parse_time(end.get("at"))
    seen = lead_state.verified_first_seen(row, at)
    published, original = row.get("published_at"), refs.get("trace_original_date")
    if (not lid or row.get("lead_id") != lid or not at or not seen
            or ("research_evidence_version" in end and end["research_evidence_version"] != lead_state.research_version(row))
            or end.get("to") != row.get("status") or row.get("status") not in {"parked", "applied", "action_prepared"}
            or not note or note != refs.get("research_change")
            or ("trace_gap" in end and end["trace_gap"] != refs.get("trace_gap"))):
        return None, "版本或時間未核"
    # 只沿用當時有版本核對的一手文件。舊筆不拿事後才有的替代網址補簽。
    link = refs.get("trace_original_url")
    if not link and "research_evidence_version" in end:
        link = refs.get("primary_url")
    addresses = [refs[k] for k in ("trace_original_url", "primary_url", "canonical_url", "audio_url") if refs.get(k)]
    if (end.get("research_public", True) is not True or not early_research.public_research(refs)
            or not all(public_link(url) for url in addresses) or not (text := public_note(note))):
        return None, "公開條件未核"
    label = document = ""
    if early is not None:
        # 只認當時已綁定的網址。原件欄與早期引文有各自的用途，薄卡直接讀這次核好的結果。
        bound = addresses + [public_link(row.get("url"))] if "research_evidence_version" in end else [link]
        label, document = document_source(early["question"]["early_source"], originals=bound)
    source = _source(row, end, refs, link, document)
    # 拆解題的內部位置不能替原主張背書，卻仍可獨立交付同版公開追查。
    if early is not None:
        split = (str(row.get("source")).startswith("decompose:")
                 and str(row.get("url")).startswith("decompose://")
                 and end.get("research_public") is True
                 and end.get("research_evidence_version") and end.get("research_wait_version"))
        early["can_follow"] = bool(source or split)
        last = early["last"]
        if (early["can_follow"] and last and (checked := public_note(last["result"]))
                and (follow := public_note(last["next"]))):
            early["followup"] = dict(checked=checked, evidence=last["source"], next=follow)
    if not source:
        return None, "公開條件未核"
    if early is not None:
        if not document and str(row.get("source")).startswith("directed:"):
            label, document = label or "公開原件", source
        early["document"] = label, document
    return dict(note=text, checked=at.isoformat(), received=seen.isoformat(),
                published=published or "", original=original or "",
                link=link or "", source=source,
                watch=bool(refs.get("trace_trigger_watch_ref")), thin=bool(end.get("early")),
                supplement=bool(lead_state.title_only(row))), None


def verify_early(store, watches, until, *, include_questions=True):
    """從一次讀取的有效等待取得可列問題。原件換版可以保留問題，不能帶出舊結論。"""
    cases, skipped = early_research.active(store, watches, until, include_questions=include_questions)
    answers = {}
    for x in cases:
        lid, end = x["lid"], x["end"]
        if ("research_wait_version" in end
                and end["research_wait_version"] != lead_state.research_wait_version(x["watch"])):
            result = None, "等待已換版"
        else:
            result = verify(lid, store["leads"][lid], end, early=x)
        answers[lid] = (x, result)
    return answers, skipped

"""收件與證據的唯讀判讀。由原 lead、當下限制與核查版號重算，不儲存第二份狀態。"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime

from .early_research import TPE, public_research, public_url


def digest(obj):
    return hashlib.sha256(json.dumps(obj, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def search_sourced(row):
    """追源網址一律交給既有的公開查核流程。升級後仍保留首見出處。"""
    return bool(row.get("search_origin"))


def can_promote(row):
    return (title_only(row) and row.get("status") == "pending" and not row.get("refs")
            and not row.get("raw_text") and not row.get("media"))


def title_only(row):
    # 僅雷達套用可以把候補標題提升為正式提議，不能靠 annotate 一句摘要繞過核查。
    return search_sourced(row) and not row.get("radar_promotion")


def relay(item):
    """舊版只有文字理由。不能用 opinion 或 irrelevant 繞過「已有承接」。"""
    return item.get("filter_kind") == "duplicate" or bool(re.search(
        r"relay_no_new_fact|\bduplicate\b|重複(?:轉述|報導|消息|舊聞)|已(?:有|經)?(?:收錄|涵蓋)|"
        r"轉述|無新事實|沒有新增事實|舊聞", str(item.get("reason") or ""), re.I))


def given(row):
    refs = row.get("refs") or {}
    return sorted({*((row.get("entities") or {}).get("company_ids") or []),
                   *(refs.get("radar_company_ids") or []), *([row["company_id"]] if row.get("company_id") else [])})


def content_key(row):
    # 完全相同內容才可機械承接。標題相似、同公司、同網址不足以證明同一主張。
    raw = row.get("raw_text") or (row.get("refs") or {}).get("radar_fact")
    if not isinstance(raw, str) or row.get("media"):
        return None
    text = " ".join(raw.split())
    if len(text) < 30 or not text.replace(" ", "").strip() or re.fullmatch(r"(https?://\S+\s*)+", text):
        return None
    return text, tuple(given(row)), row.get("url") if not row.get("raw_text") else None


def _standard_source(row):
    return (row.get("source") or "").split(":")[0] in {"x", "web_radar", "edgar", "mops", "mfn", "official"}


def _reference_limits(row):
    """各來源共用的限制。不代表屬於可用來源，仍須依各自用途核對。"""
    refs = row.get("refs") or {}
    return (public_url(row.get("url"))
            and ("trace_original_url" not in refs or public_url(refs["trace_original_url"]))
            and str(refs.get("trace_requires_user")).strip().lower() not in {"true", "1", "yes"}
            and refs.get("trace_gap") != "restricted" and not refs.get("trace_user_document")
            and not refs.get("storage_permission"))


def history_local_only(row):
    """歷史批次只重讀原線索白名單，不送追回的原文、附件或追源欄。"""
    refs = row.get("refs") or {}
    return (not _standard_source(row) or not _reference_limits(row) or row["source"].split(":")[0] == "official"
            or bool(refs.get("trace_storage_permission") or refs.get("trace_access_method")))


def original_limits_ok(row):
    """只核原件限制。尚未追源的公開收件可能沒有 trace_requires_user。"""
    refs = row.get("refs") or {}
    return _reference_limits(row) and (not any(k.startswith("trace_") for k in refs) or public_research(refs))


def public_original(row):
    return _standard_source(row) and original_limits_ok(row)


def covered(row, other, receipt=None):
    if (not other or not other.get("lead_id") or not row.get("lead_id")
            or row["lead_id"] == other["lead_id"]):
        return False
    if not public_original(other) or not _has_original(other):
        return False
    if receipt and receipt.get("covered_version") and receipt["covered_version"] != evidence_version(other):
        return False
    key = content_key(row)
    if not key or key != content_key(other):
        return False
    return other.get("status") == "applied" or (
        other.get("status") == "parked" and (other.get("refs") or {}).get("trace_status") == "original_obtained")


def version(row, kind):
    # 獨立回閱結果不影響原文，原件、處置、限制變更一律失效。
    ignore = {"coverage_checks", "recall", "recall_checks"}
    if kind == "標題":
        ignore.update(("status", "triage", "transitions"))  # 開始研究不改原件，實際變動仍由 refs 與內文核對。
    return digest([kind, {k: v for k, v in row.items() if k not in ignore}])


def _has_original(other):
    refs = other.get("refs") or {}
    # 未追過的公開收件可以接手；明確只取得部分內容時，舊收據不能再代替查原件。
    if "trace_status" in refs and refs["trace_status"] != "original_obtained":
        return False
    if not search_sourced(other):
        return True
    # 搜尋標題與正式雷達提議都不足以證明讀到原件。依當下公開追源或同版原文核查收據。
    if other.get("status") in {"parked", "applied"} and refs.get("trace_status") == "original_obtained":
        return True
    check = (other.get("coverage_checks") or [{}])[-1]
    return (other.get("status") in {"triaged_go", "researching"} and check.get("kind") == "標題"
            and check.get("result") == "已核原文" and check.get("version") == version(other, "標題")
            and check.get("source") == other["url"] and bool(check.get("at")))


def owner_version(store, row, key, url):
    other = store["leads"].get(key)
    if (other and key != row["lead_id"] and other.get("url") == url and public_original(other)
            and other.get("status") in {"pending", "triaged_go", "researching", "applied", "parked"}
            and _has_original(other) and not other["source"].startswith("x:")
            and not re.match(r"https://(?:[a-z]+\.)?(?:twitter|x)\.com/", url, re.I)):
        return evidence_version(other)
    return None


def evidence_version(other):
    refs = other.get("refs") or {}
    identity = [other.get(k) for k in ("lead_id", "source", "url", "title", "raw_text", "media",
                                        "published_at", "content_updated_at")]
    if "trace_original_url" in refs:
        identity.append([refs.get(k) for k in ("trace_original_url", "trace_original_date", "trace_origin_entity")])
    return digest(identity)


def publication(value):
    """給交付用的原發布日或完整時刻。RFC 只讀來源提供的明確時區，不猜本機時間。"""
    if not isinstance(value, str):
        return None
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            return date.fromisoformat(value)
        if re.fullmatch(r"[A-Z][a-z]{2}, \d{1,2} [A-Z][a-z]{2} \d{4} [0-2]\d:[0-5]\d:[0-5]\d "
                        r"(?:GMT|[+-](?:[01]\d|2[0-3])[0-5]\d)", value):
            from email.utils import parsedate_to_datetime

            stamp = parsedate_to_datetime(value)
            if value[:3] != ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")[stamp.weekday()]:
                return None
        else:
            stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return stamp if stamp.utcoffset() is not None else None
    except (ValueError, TypeError, OverflowError, IndexError):
        return None


def published_by(value, checked):
    """缺發布日仍為未知。日級資料只比日期，精確時間必須能換到同一時區。"""
    if value is None or value == "":
        return True
    stamp = publication(value)
    if stamp is None or checked.utcoffset() is None:
        return False
    try:
        return stamp <= (checked if isinstance(stamp, datetime) else checked.astimezone(TPE).date())
    except (ValueError, OverflowError):
        return False


def verified_first_seen(row, checked):
    """原件與回報共用收件時序。查核當時須已收件，並已看到這版內容。"""
    try:
        seen = datetime.fromisoformat(row["first_seen"])
        value = row.get("content_updated_at")
        updated = seen if value is None or value == "" else datetime.fromisoformat(value)
        original = (row.get("refs") or {}).get("trace_original_date")
        if (seen <= updated <= checked and published_by(row.get("published_at"), checked)
                and published_by(original, checked)):
            return seen
    except (KeyError, TypeError, ValueError, OverflowError):
        pass
    return None


def research_version(row):
    """一份結論依賴的原件、主體與引文。與初篩承接不同，沒有網址的原件也要綁日期。"""
    refs = row.get("refs") or {}
    end = (row.get("transitions") or [{}])[-1]
    evidence = {k: row.get(k) for k in (
        "lead_id", "source", "url", "title", "raw_text", "media", "first_seen", "published_at",
        "content_updated_at", "source_class", "form_type", "company_id", "entities")}
    # 登記的原件、主體、權限、引用方式都屬於這次研究。只排除收據和排隊指標，
    # 避免換了取得原文的入口就漏核（例如 EDGAR 的 primary_url）。
    citations = {k: v for k, v in refs.items() if k not in {
        "trace_requeued_at", "trace_requeue_trigger", "trace_trigger_event_ref", "trace_trigger_watch_ref",
        "recall_outcome", "intake_commit", "pq2_item", "pq2_ref"}}
    return digest([evidence, citations, {k: end.get(k) for k in ("at", "to", "research_change", "early")}])


def research_wait_version(watch):
    """題目與期限相同才沿用查核。日常輪詢紀錄及上次查詢時間不改變問題。"""
    return digest([(watch.get("poll") or {}).get("query_hint"),
                   *(watch.get(k) for k in ("watch_id", "wake_lead", "created_at", "kind",
                                            "entities", "until", "expires", "retargets"))])


def meeting_issuer(row):
    from identity.registry import get_registry
    from urllib.parse import parse_qs, urlsplit

    ticker = (row.get("source") or "").removeprefix("mops:")
    if (re.fullmatch(r"[0-9]{4,6}\.TWO?", ticker) and row.get("company_id")
            and get_registry().company_id_for_ticker(ticker) == row["company_id"]):
        issuer = ticker.split(".")[0]
        declared = parse_qs(urlsplit(row["url"]).query, keep_blank_values=True).get("co_id")
        if declared is None or declared == [issuer]:
            return issuer
    return None


def meeting_version(store, row, owner, url, at):
    """舊通知不能自證已拿到簡報。收件只證明交接，頁段的判讀仍由研究負責。"""
    version = owner_version(store, row, owner, url)
    issuer = meeting_issuer(row)
    if not version or not issuer or url == row.get("url"):
        return None
    doc = store["leads"][owner]
    refs = doc.get("refs") or {}
    if (refs.get("trace_status") != "original_obtained" or refs.get("trace_original_url", url) != url
            or doc.get("lead_id") != owner):
        return None
    origin = refs.get("trace_origin_entity")
    if str(origin).startswith("co:") and origin != row["company_id"]:
        return None
    if doc.get("company_id") and doc["company_id"] != row["company_id"]:
        return None
    try:
        if datetime.fromisoformat(doc["first_seen"]) > at:
            return None
    except (TypeError, KeyError, ValueError):
        return None
    # 觀測站的文件代號可核對公司，日期不能拿來猜會期。官網由登記時的正式代號核回名冊。
    origin_type, _, ticker = doc["source"].partition(":")
    if origin_type not in {"official", "mops"} or ticker != row["source"].split(":", 1)[1]:
        return None
    if not re.fullmatch(r"https://mopsov\.twse\.com\.tw/nas/STR/" + issuer + r"[0-9]{8}M[0-9]{3}\.pdf", url):
        if ("twse.com.tw/" in url.lower() or origin_type != "official"
                or refs.get("trace_original_url") != url):
            return None
    return digest([version, issuer, doc.get("company_id"), doc["first_seen"]])


def reviewed(row, store, kind):
    last = (row.get("coverage_checks") or [{}])[-1]
    if (not public_original(row) or last.get("version") != version(row, kind)
            or last.get("kind") != kind or not last.get("at")):
        return False
    if kind == "會後":
        return (last.get("result") == "承接" and bool(last.get("owner_version"))
                and last["owner_version"] == meeting_version(
                    store, row, last.get("owner"), last.get("source"), datetime.fromisoformat(last["at"])))
    return ((last.get("result") in {"無新增", "已核原文"} and kind != "轉述") or (last.get("result") == "承接"
            and bool(last.get("owner_version"))
            and last["owner_version"] == owner_version(store, row, last.get("owner"), last.get("source"))))


def title_result(row, store):
    if title_only(row) and reviewed(row, store, "標題"):
        return row["coverage_checks"][-1]["result"]
    return None


def relay_needs_check(row, store):
    """初篩排除不代表原件永遠有效。查原件和逐字去重都重新核對目前版本。"""
    triage = row.get("triage") or {}
    if triage.get("search_owner") or title_only(row):
        return not reviewed(row, store, "標題")
    if not relay(triage):
        return False
    proof = store["leads"].get(triage.get("covered_by"))
    original = ((proof or {}).get("refs") or {}).get("trace_original_url")
    return not covered(row, proof, triage) or original != triage.get("covered_original_url")

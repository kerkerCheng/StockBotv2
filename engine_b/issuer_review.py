"""SEC 交割後申報與營運舊題的唯讀對照。只用於研究交接，不改名冊和正式喚醒。"""
from __future__ import annotations

from datetime import date, datetime
from functools import lru_cache
import json
from pathlib import Path
import re

from . import event_watch as ew, lead_state
from .discovery import TPE

_CONFIG = Path(__file__).resolve().parents[1] / "crons/harvest_config.json"
_FORMS = {"8-K", "8-K/A", "10-Q", "10-Q/A", "10-K", "10-K/A"}
_SEC = "https://www.sec.gov/Archives/edgar/data/"


def refresh_periods(data, store, source, *, observed, effective):
    """入選新件數有上限。已收申報則對整份同批索引，不另外發請求或登記舊件。"""
    recent = data["filings"]["recent"]
    cols = [recent.get(k) or [] for k in ("accessionNumber", "primaryDocument", "form", "filingDate", "reportDate")]
    aligned = all(isinstance(col, list) for col in cols) and len({len(col) for col in cols}) == 1
    index = {}
    for i, number in enumerate(cols[0]):
        accession = number.replace("-", "")
        # 同號多筆、欄位長度衝突，不能挑一筆當有效期間。
        if accession in index or not aligned:
            index[accession] = None
        else:
            index[accession] = tuple(col[i] for col in cols[1:])
    prefix = f"{_SEC}{int(data['cik'])}/"
    for row in store["leads"].values():
        if (row.get("source") != source or row.get("form_type") not in _FORMS
                or str(row.get("published_at") or "") < effective
                or not (row.get("url") or "").startswith(prefix)):
            continue
        accession, _, filename = row["url"][len(prefix):].partition("/")
        if accession not in index:
            continue
        entry = index[accession]
        meta = dict(registrant=data.get("name"), report_date=None)
        if entry and entry[0] == filename:
            meta.update(form=entry[1], filed=entry[2], report_date=entry[3])
        capture(row, meta, observed=observed)


def _basis(row, meta):
    return lead_state.digest([meta, *(row.get(k) for k in (
        "lead_id", "source", "company_id", "source_class", "url", "form_type", "published_at", "first_seen"))])


def capture(row, meta, *, observed=None):
    """相同觀測不動收件時間。更正時只換索引版本，不回填原申報人與日期。"""
    previous = dict(row.get("filing_period") or {})
    previous.pop("basis", None)
    previous.pop("observed", None)
    if previous == meta:
        return
    snapshot = dict(meta, observed=observed or row["first_seen"])
    row["filing_period"] = dict(snapshot, basis=_basis(row, snapshot))


@lru_cache(maxsize=1)
def _routes(stamp):
    watch = json.loads(_CONFIG.read_text(encoding="utf-8-sig"))["edgar_watch"]
    return {f"edgar:{ticker}": (ticker, watch["submission_ciks"][ticker], rule)
            for ticker, rule in watch.get("operating_reviews", {}).items()}


def _document(row, prefix, issuer, source, now):
    from .leads import lead_id_for

    url = row.get("url") or ""
    seen = lead_state.verified_first_seen(row, now)
    if (not seen or not lead_state.published_by(row.get("published_at"), seen)
            or not url.startswith(prefix) or row.get("lead_id") != lead_id_for(url)
            or not re.fullmatch(r"[0-9]{18}/[A-Za-z0-9._-]+\.htm[l]?", url[len(prefix):])
            or row.get("source") != source or row.get("source_class") != "primary"
            or row.get("company_id") != issuer or lead_state.given(row) != [issuer]
            or set((row.get("entities") or {}).get("tickers") or []) != {source.split(":")[1]}
            or row.get("form_type") not in _FORMS or not lead_state.public_original(row)):
        return None
    refs = row.get("refs") or {}
    if refs.get("trace_original_date") and refs["trace_original_date"] != row["published_at"]:
        return None
    traced = refs.get("trace_original_url")
    if traced and (not traced.startswith(url.rsplit("/", 1)[0] + "/")
                   or not re.fullmatch(r"[A-Za-z0-9._-]+", traced.rsplit("/", 1)[-1])
                   or traced.count("/") != url.count("/")):
        return None
    return url[len(prefix):]


def _day(value):
    parsed = lead_state.publication(value)
    if type(parsed) is not date:
        raise ValueError("申報期間未核")
    return parsed


def _period(row, key, previous, subject, now):
    """申報本身和作為證明的交割文件一律用同一套時點與版本核對。"""
    meta = dict(row.get("filing_period") or {})
    stamp = meta.pop("basis", None)
    if "filing_period" in row:
        if (stamp != _basis(row, meta) or meta.get("registrant") != subject.display_name
                or meta.get("form") != row["form_type"] or meta.get("filed") != row["published_at"]
                or not datetime.fromisoformat(row["first_seen"]) <= datetime.fromisoformat(meta["observed"]) <= now):
            raise ValueError("申報索引或期間未核")
    if key in previous:
        form, published, report = previous[key]
        if form != row["form_type"] or published != row["published_at"]:
            raise ValueError("歷史文件未對版")
    else:
        report = meta.get("report_date")
    if (meta and report != meta.get("report_date")) or _day(report) > _day(row["published_at"]):
        raise ValueError("報告日異常")
    return report


def _review(row, store, now, watches, route):
    from identity.registry import get_registry
    from .leads import lead_id_for
    from .research_handoff import _question

    ticker, cik, rule = route
    registry = get_registry()
    issuer = registry.company_id_for_ticker(ticker)
    subject = registry.company(rule["company_id"])
    if not issuer or not subject or subject.company_id == issuer or not subject.display_name:
        raise ValueError("公司名冊未對上")
    prefix = f"{_SEC}{int(cik)}/"
    source = "edgar:" + ticker
    filed = _day(row["published_at"])
    if filed < _day(rule["effective"]):
        return None
    key = _document(row, prefix, issuer, source, now)
    if not key:
        raise ValueError("原申報未核")
    previous = rule["previous_filings"]
    effective = _day(rule["effective"])
    closing = rule["closing"]
    evidence = prefix + closing
    proof = store["leads"].get(lead_id_for(evidence)) or {}
    if (_document(proof, prefix, issuer, source, now) != closing
            or closing not in previous
            or proof["form_type"] != "8-K"
            or not effective <= _day(proof["published_at"]) <= _day(rule["verified_on"]) <= now.astimezone(TPE).date()):
        raise ValueError("交割申報未核")
    if filed < _day(proof["published_at"]):
        return None
    _period(proof, closing, previous, subject, now)
    report = _period(row, key, previous, subject, now)
    if key != closing and _day(report) < effective:
        return dict(period=report, proof=evidence, question=f"報告日 {report} 早於交割日 {effective}，"
                    "限核當期主體與期後事項，不拿舊期數字回答交割後營運問題。", watch_ids=[])
    # 只在副本增加營運公司，沿用既有首次收件、發布日、已消化及種類規則。
    if watches is None:
        watches = ew.load_watches(require_existing=True)["watches"]
    lid = row["lead_id"]
    entities = dict(row.get("entities") or {}, company_ids=[issuer, subject.company_id])
    probe = dict(row, entities=entities)
    matches = {}
    withheld = 0
    for w in watches:
        if (subject.company_id not in (w.get("entities") or ()) or w.get("status") != "active"
                or not ew.fresh_matches(w, {lid: probe}) or ew.fresh_matches(w, {lid: row})):
            continue
        try:
            created = datetime.fromisoformat(w["created_at"])
            if created >= datetime.fromisoformat(row["first_seen"]) or _day(w["expires"]) < now.astimezone(TPE).date():
                continue
        except (TypeError, KeyError, ValueError, OverflowError):
            withheld += 1
            continue
        origin = w.get("wake_lead")
        if origin and not lead_state.public_original(store["leads"].get(origin) or {}):
            withheld += 1
            continue
        matches[w["watch_id"]] = _question(w, [w.get("condition"), w.get("note")], store["leads"])
    if not matches and not withheld:
        return None
    if not matches:
        return dict(unverified=True, withheld=withheld, question="原題限本機或未核，請回原名冊核對。")
    scope = "交割文件，分開交割前後及備考數字" if key == closing else "先核原件涵蓋期間及營運主體"
    return dict(period=report, proof=evidence, company_id=subject.company_id, watch_ids=sorted(matches),
                withheld=withheld, historical=key in previous,
                question=f"報告日 {report}，{scope}。對照 {subject.display_name} 的舊題，逐題核可能影響。"
                         "僅供研究，申報人不變，未觸發等待。"
                         + (f"另有 {withheld} 題限本機或未核，回原名冊核對。" if withheld else ""),
                basis=lead_state.digest([matches, _basis(proof, rule), lead_state.version(proof, "跨題")]))


def review(row, store, now, watches=None):
    """非目標文件不讀等待。主體有疑義不附舊題，原有研究路徑照跑。"""
    source = row.get("source") or ""
    if not isinstance(source, str) or not source.startswith("edgar:") or row.get("form_type") not in _FORMS:
        return None
    try:
        route = _routes(_CONFIG.stat().st_mtime_ns).get(source)
        if not route:
            return None
        return _review(row, store, now, watches, route)
    except (KeyError, TypeError, ValueError, OverflowError, OSError, AttributeError):
        return {"unverified": True, "question": "申報期間、營運主體或等待未核，先查申報原件，不沿用舊題。"}

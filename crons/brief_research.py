"""將同一輪看得見的研究，按線索接回晨報。只做交接，不推導研究判斷。"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime
import re

from crons import early_cards
from engine_b.research_evidence import (
    parse_time as _time, public_link as _public_link, public_note as _text, verify as _verify, verify_early,
)
from engine_b import early_research, lead_state, todo_ledger
from engine_b.intake_review import given


def _headline(value):
    """顯示時合併換行、隱去外部連結。原件對版一律仍用未改寫的字串。"""
    text = " ".join(str(value or "").split())
    text = early_research.replace_links(text, lambda _: "〔原文連結〕")
    text = re.sub(r"(?<![\w.])@[\w-]+", "〔帳號〕", text)
    return _text(text)


def public_message(value):
    """原訊本身也可能帶網址。沒有通過公開檢查的連結不出現在短版或回看。"""
    text = " ".join(str(value or "").split())
    text = re.sub(r"(?:directed|deep-dive)://[^\s，。、）〉》]+", "〔內部點名〕", text, flags=re.I)
    safe = early_research.replace_links(text, lambda url: _public_link(url) or "〔連結未核〕")
    # 原訊內有斷行或不完整的網址時，連結之外也不能留下憑證。
    return "〔連結未核〕" if early_research.has_credential(safe) else safe


def radar_caption(title, url, *, limit):
    """只縮短文字。原始網址欄逐字驗證，不從其中截一段當作可看的連結。"""
    if not title:
        return _public_link(url) or ("〔連結未核〕" if url else "未附標題")
    text = public_message(title)
    if len(text) > limit and "https://" not in text.lower():
        return text[:limit] + "…"
    return text


def _date(value):
    stamp = lead_state.publication(value)
    if isinstance(stamp, datetime):
        stamp = stamp.date()
    return stamp.isoformat() if stamp else ""


def reference(lid, row, end, *, verified=None):
    if not end.get("early"):
        return _verify(lid, row, end)
    pair = verified[0].get(lid) if verified else None
    if not pair or pair[0]["end"] is not end:
        return None, "早期等待或公開資格未核"
    return pair[1]


def project(store, since, until, *, watches=(), verified=None):
    """只採同一筆最後轉移。明細與短版同時凍結，之後不從現在狀態回填。"""
    verified = verified or verify_early(store, watches, until)
    rows, skipped, filings = {}, Counter(), defaultdict(list)
    unversioned = 0
    for lid, row in store["leads"].items():
        if row.get("source") == todo_ledger.DEEP_DIVE_SOURCE:
            continue
        end = (row.get("transitions") or [{}])[-1]
        if not end.get("research_change"):
            continue
        at = _time(end.get("at"))
        if at and not since < at <= until:
            continue
        result, problem = reference(lid, row, end, verified=verified)
        if problem:
            skipped[problem] += 1
            continue
        unversioned += int("research_evidence_version" not in end)
        # 同一公司引同一份 SEC 申報可並讀。每個問題、引文及其他證據仍各自保留。
        filing = re.match(r"SEC (\d{10}-\d{2}-\d{6})\b", str((row.get("refs") or {}).get("trace_attempts_ref")))
        subjects = given(row)
        if filing and len(subjects) == 1:
            filings[(subjects[0], filing[1])].append(lid)
        rows[lid] = result
    groups = [ids for ids in filings.values() if len(ids) > 1]
    return {"rows": rows, "skipped": dict(skipped), "groups": groups, "sources": [], "unversioned": unversioned,
            "since": since.isoformat(), "until": until.isoformat()}


def focus_repeats(store, rows, facts, lines):
    """只省掉在逐檔段逐字讀得到的一句。沒有當日編號的會後原件也保留各自來源。"""
    by_fact = defaultdict(list)
    for lid, item in rows.items():
        lead = store["leads"][lid]
        cid = lead.get("company_id")
        if (cid and given(lead) == [cid] and not item["thin"]
                and lead["transitions"][-1]["research_change"] == item["note"]):
            by_fact[cid, item["note"]].append(lid)
    repeats = {}
    for ticker, (cid, ids, sentences, line) in facts.items():
        if line not in lines:
            continue
        matches = [lid for fact in sentences if fact in line for lid in by_fact.get((cid, fact), ())]
        if ids != "-":
            matches = [key for key in matches if key in ids.split(",")]
        if len(matches) == 1:
            repeats[matches[0]] = ticker
    return repeats


def initial(rows, claimed, groups):
    """短版另給兩組沒在市場段回答的追查。完整結果留給同一批的閱讀端。"""
    lines, included = [], set()
    bundled = {lid: group for group in groups for lid in group}
    for lid in sorted(rows, key=lambda key: (not rows[key]["watch"], _time(rows[key]["checked"]), key)):
        if lid in included or lid in claimed or rows[lid]["thin"]:
            continue
        group = [key for key in bundled.get(lid, [lid]) if key not in claimed and not rows[key]["thin"]]
        if not group:
            continue
        included.update(group)
        label = "同份申報分題查核" if len(group) > 1 else "補查" if rows[lid]["supplement"] else "追查紀錄"
        lines.append(f"**{label}** " + " ／ ".join(rows[key]["note"] for key in group))
        if len(lines) == 2:
            break
    return lines, included


def annotated(text, ids, rows):
    """原訊仍可查，逐筆保留未核範圍。多主體摘要不可一筆代答整句。"""
    text = public_message(text)
    keys = list(dict.fromkeys(ids or ()))
    notes = [f"見 {rows[key]['in_focus']} 逐檔影響" if rows[key].get("in_focus") else rows[key]["note"]
             for key in keys if key in rows and rows[key].get("note")]
    if not notes:
        return f"原訊待核｜{text}"
    if len(keys) == 1:
        return f"查核｜{notes[0]}\n  原訊（以查核為準）｜{text}"
    return (f"分題查核 {len(notes)}/{len(keys)}｜" + " ／ ".join(notes) + f"\n  原訊分題待核｜{text}")


def same_run(data, record, day):
    return bool(record and record.get("run_id") and isinstance(data, dict) and data.get("run_id") == record["run_id"]
                and data.get("date") == record.get("date") == str(day))


def _index(items):
    """重複 id 是歧義，保留這把鍵，不能讓其他路徑補上另一個版本。"""
    out = {}
    for row in items:
        key = row.get("lead_id")
        if isinstance(key, str) and key:
            out[key] = row if key not in out else None
    return out


def _public_input(store, key, until):
    from engine_b.digest import is_external

    raw = store["leads"].get(key)
    if (not raw or raw.get("lead_id") != key or not is_external(raw) or not lead_state.public_original(raw)
            or (until and (not (seen := _time(raw.get("first_seen"))) or seen > until
                           or not lead_state.published_by(raw.get("published_at"), until)))):
        return None
    return raw


def match(store, checks, day, record, receipt, digest, batch, *, until=None):
    """只在組稿時對一次同輪收件。兩段和閱讀端共用同一公開來源。"""
    from engine_b.digest import _lead_row

    accepted, inputs, radar_inputs = {}, {}, {}
    if same_run(receipt, record, day):
        accepted = _index(receipt.get("accepted") or ())
    if (same_run(digest, record, day) and isinstance(batch, dict)
            and batch.get("run_id") == record["run_id"] and batch.get("run_date") == str(day)):
        requests = [r for r in batch.get("requests") or () if r.get("today", str(day)) == str(day)]
        inputs = _index(item for req in requests for item in req.get("leads") or ())
        radar_inputs = _index(item for req in requests for item in req.get("radar") or ())

    radar, summary = {}, {}
    for key in accepted.keys() | inputs.keys():
        raw = _public_input(store, key, until)
        if not raw:
            continue
        refs = raw.get("refs") or {}
        if refs.get("radar_run") and refs["radar_run"] != record["run_id"]:
            continue
        entry = dict(title=_headline(raw.get("title")) or "原訊", url=raw["url"],
                     published=raw.get("published_at") or "", note=(checks.get(key) or {}).get("note"))
        # 搜尋結果沒標題時，收據刻意留空。只有同批摘要的完整輸入吻合，
        # 才能證明提議標題和原訊在當時就對得上。不得借這條路忽略異版標題。
        item = inputs.get(key)
        current = _lead_row(raw) if item else None
        same_input = bool(item and all(item.get(k) == current.get(k)
                                       for k in ("source", "title", "excerpt", "published_at", "radar")))
        news = accepted.get(key)
        if (news and news.get("fact") and news["fact"] == refs.get("radar_fact")
                and news.get("url") == raw["url"]
                and ("published_at" not in news or news["published_at"] == raw.get("published_at"))
                and ("title" not in news or news["title"] == raw.get("title")
                     or (news["title"] is None and same_input))):
            radar[key] = entry
        # 消息同時受邀走兩路時，兩路都必須吻合。只在雷達的第 151 筆也有原始請求可核。
        if key in inputs and not same_input:
            continue
        if key in radar_inputs:
            item = radar_inputs[key]
            if (key not in radar or not item
                    or any(item.get(k) != news.get(k) for k in ("title", "fact", "scope", "why", "publisher"))):
                continue
        if key in inputs or key in radar_inputs:
            summary[key] = entry
    return radar, summary


def _counts(data):
    """批次摘要只交計數。查詢字句、錯誤文字與內部識別不隨 APP 傳遞。"""
    out = {}
    for k, v in data.items():
        if not re.fullmatch(r"[a-zA-Z0-9_\-]+", k):
            continue
        if type(v) in (int, bool):
            out[k] = v
        elif isinstance(v, dict):
            out[k] = _counts(v)
    return out


def market_snapshot(day, record, receipt, digest, impact, bound, *, store, until):
    """把同批影響對照縮成畫面會用到的欄位。之後不再接合當下的線索或同日另一次雷達。"""
    if not same_run(record, record, day):
        return None

    def summary(doc):
        return _counts(doc.get("summary") or {}) if same_run(doc, record, day) else None

    view = dict(date=str(day), run_id=record["run_id"], radar=summary(receipt), digest=summary(digest), rows=None)
    if not same_run(impact, record, day) or impact.get("error") or not isinstance(impact.get("rows"), list):
        return view
    rows = []
    for row in impact["rows"]:
        key = row["lead_id"]
        raw = _public_input(store, key, until)
        # impact 保存原標題前 160 字。清理後的文字可能相同，不可用來認定同一原件。
        same = (raw and row.get("title") == str(raw.get("title") or "")[:160]
                and row.get("source", raw["source"]) == raw["source"])
        title = _headline(row.get("title")) if same else ""
        note = (bound.get(key) or {}).get("note") if same else None
        text = "查核｜" + note if note else "原訊待核｜" + (title or "標題未核")
        rows.append(dict(lead_id=key, title=text, language_gap=bool(row.get("language_gap")),
                         absence_kind=row.get("absence_kind"),
                         nodes_named=sorted(set(row.get("readings") or {}) | set(row.get("nodes_named") or ()))))
    view["rows"] = rows
    return view


def read_market(data, day):
    """封存版本缺失或內容不合，對照明示未核，不影響同批可讀的其他結果。"""
    view = data.get("market")
    if not same_run(view, {"run_id": data.get("run_id"), "date": str(day)}, day):
        return {}
    for key in ("digest", "radar"):
        if view[key] is not None and _counts(view[key]) != view[key]:
            return {}
    result = dict(radar=view["radar"], digest={"summary": view["digest"]} if view["digest"] is not None else None)
    rows = view["rows"]
    if rows is not None:
        seen = set()
        for r in rows:
            if (set(r) != {"lead_id", "title", "language_gap", "absence_kind", "nodes_named"}
                    or not re.fullmatch(r"[\w-]+", r["lead_id"]) or r["lead_id"] in seen
                    or not r["title"] or r["title"] != _text(r["title"]) or type(r["language_gap"]) is not bool
                    or r["absence_kind"] not in (None, "no_entities", "untouched", "hub_only")
                    or not isinstance(r["nodes_named"], list)
                    or not all(re.fullmatch(r"[\w.:-]+", n) for n in r["nodes_named"])):
                return result
            seen.add(r["lead_id"])
        result["impact"] = {"date": str(day), "rows": rows}
    return result


def listed(mentions, bound, lines):
    """只封存實際印出的原訊。區塊中途失敗時，不能用局部結果宣稱送達。"""
    printed = "\n".join(lines)
    return {key: bound[key] for key, sentence in mentions.items()
            if key in bound and sentence in printed}


def source_list(entries):
    return [{k: item[k] for k in ("title", "url", "published")} for item in entries.values()]


def read_sources(data):
    """與正文一起鎖版，舊件沒有保存的來源就留白，不再讀同日可變的檔案。"""
    items = data["sources"]
    until = _time(data["until"])
    if not isinstance(items, list) or not until:
        raise ValueError
    for item in items:
        if (not isinstance(item, dict) or set(item) != {"title", "url", "published"}
                or not item["title"] or item["title"] != _text(item["title"])
                or not early_research.public_url(item["url"]) or not isinstance(item["published"], str)
                or not lead_state.published_by(item["published"], until)):
            raise ValueError
    return [dict(item, published=_date(item["published"])) for item in items]


def reading(data, day, text, send):
    """只交付同批封存的可讀欄位。按申報併列時仍保留每一題。"""
    since, until = _time(data["since"]), _time(data["until"])
    if not since or not until or since >= until or str(until.astimezone(early_research.TPE).date()) != str(day):
        raise ValueError
    if send is not None:
        end = _time(send.get("finished_at"))
        if not end or until > end or not early_cards.delivered(day, text, send):
            raise ValueError
    rows, shown = data["rows"], set(data["shown"])
    if not shown.issubset(rows):
        raise ValueError
    repeated = data.get("focus_repeats", {})
    if not isinstance(repeated, dict) or not shown.issuperset(repeated):
        raise ValueError
    groups = data["groups"]
    bundled = {key for group in groups for key in group}
    if len(bundled) != sum(map(len, groups)) or not bundled.issubset(rows):
        raise ValueError
    output = []
    for group in groups + [[k] for k in rows if k not in bundled]:
        entries = []
        for key in group:
            row = rows[key]
            checked, received = _time(row["checked"]), _time(row["received"])
            if (not checked or not since < checked <= until or not received or received > checked
                    or not row["note"] or row["note"] != _text(row["note"])
                    or not all(isinstance(row[k], str) for k in ("published", "original"))
                    or not all(lead_state.published_by(row[k], checked) for k in ("published", "original"))
                    or any(row[k] != _public_link(row[k]) for k in ("link", "source"))
                    or any(type(row[k]) is not bool for k in ("watch", "thin", "supplement"))
                    or (key in shown and row["note"] not in text)):
                raise ValueError
            entries.append(dict(note=row["note"], source=row["source"], link=row["link"],
                                published=_date(row["published"]), original=_date(row["original"]),
                                received=received.astimezone(early_research.TPE).strftime("%m/%d %H:%M"),
                                checked=checked.astimezone(early_research.TPE).strftime("%m/%d %H:%M"),
                                shown=key in shown, supplement=row["supplement"], thin=row["thin"]))
            if key in repeated and re.fullmatch(r"[A-Za-z0-9._-]{1,36}", repeated[key]):
                entries[-1]["in_focus"] = repeated[key]
        output.append(entries)
    return output

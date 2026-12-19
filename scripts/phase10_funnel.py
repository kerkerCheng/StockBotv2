"""Phase 10B 唯讀對帳。首次收件、每日送審與最終處置採不同母體。"""
from collections import Counter, defaultdict
from datetime import timedelta
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

from scripts.phase10_daily import h, read


def source_link(row):
    url = row.get("url")
    try:
        parts = urlsplit(url) if isinstance(url, str) else None
        if parts and parts.scheme in {"http", "https"} and parts.hostname and not parts.username:
            return f'<a href="{h(url)}" rel="noreferrer noopener" target="_blank">來源頁</a>'
    except ValueError:
        pass
    return "未附可開啟的來源"


def _attachments(row, lid, root):
    # 只允許這則線索的私有圖片，拒絕目錄跳轉、遠端路徑與可執行內容。
    folder = (root / "library/private/lead_media").resolve()
    links = []
    for i, media in enumerate(row.get("media") or [], 1):
        path = Path((media.get("cache") or {}).get("local_path") or "")
        if (len(path.parts) != 5 or path.parts[:4] != ("library", "private", "lead_media", lid)
                or lid in {"..", "."} or ":" in path.name or path.suffix.lower() not in {".jpg", ".jpeg", ".png", ".webp"}):
            continue
        target = (root / path).resolve()
        if target.parent == folder / lid and target.name == path.name and target.is_file():
            links.append(f'<a target="_blank" rel="noreferrer noopener" href="{h(target.as_uri())}">本機圖 {i}</a>')
    return "　".join(links)


def _lead_panel(item, waits, root):
    stamp, lid, row = item
    refs = row.get("refs") or {}
    triage = row.get("triage") or {}
    title = row.get("title") or "未附標題"
    steps = []
    for watch in waits.get(lid, []):
        kind = watch.get("kind")
        if kind == "date" and watch.get("until"):
            mode = f'按日期重問 {watch["until"]}'
        elif kind == "entity_filing_signal" and watch.get("entities"):
            mode = "等一手文件 · " + "、".join(watch["entities"])
        else:
            mode = f'{kind} · 核對條件'
        poll = {True: "有網搜", False: "未設網搜"}.get((watch.get("poll") or {}).get("eligible"), "網搜未知")
        steps.append(f'{mode} · {poll} · 到期 {watch.get("expires") or "未填"} · {watch.get("watch_id")}')
    flags = []
    if row.get("media"):
        flags.append("有附件欄，未證實讀圖")
    if refs.get("relates_to"):
        flags.append("雷達指向等待 " + "、".join(refs["relates_to"]))
    if refs.get("radar_company_ids"):
        flags.append("雷達識別 " + "、".join(refs["radar_company_ids"]))
    why = refs.get("parked_reason") or triage.get("reason") or "未附理由"
    return (f'<details><summary>{stamp:%m/%d} · {h(title[:105])}{"…" if len(title) > 105 else ""}</summary>'
            f'<p>{source_link(row)}　{_attachments(row, lid, root) if row.get("media") else ""}'
            f' · {h(row.get("source"))} · {h(row.get("status"))} '
            f'{h(refs.get("trace_status") or "")}</p><p>{h(why)}</p>'
            f'<p>{h(refs.get("trace_next_trigger") or "")}</p>'
            f'<small>{h(" ｜ ".join(flags + steps))}<br>{h(lid)}</small></details>')


def funnel(items, watches, root):
    policy = root / "config/lead_trace_status.json"
    statuses = json.loads(policy.read_text(encoding="utf-8-sig"))["statuses"]
    counts, parked, paths, groups = Counter(), Counter(), Counter(), defaultdict(list)
    waits = defaultdict(list)
    for w in watches:
        if w.get("status") == "active" and w.get("wake_lead"):
            waits[w["wake_lead"]].append(w)
    radar_only = 0
    for item in sorted(items, key=lambda x: (x[0], x[1])):
        _, lid, row = item
        state = row.get("status") or "未填"
        refs = row.get("refs") or {}
        if (refs.get("radar_company_ids") and not row.get("company_id")
                and not (row.get("entities") or {}).get("company_ids")):
            radar_only += 1
        counts[state] += 1
        if state == "triaged_no_go":
            groups["初篩未過"].append(item)
            if row.get("media"):
                groups["初篩未過且有附件欄"].append(item)
            if refs.get("relates_to"):
                groups["雷達指向等待但初篩未過"].append(item)
        elif state == "parked":
            trace = refs.get("trace_status") or "未分類"
            spec = statuses.get(trace, {})
            parked[trace] += 1
            label = "未核原件" if trace == "isolated_tier_3" else spec.get("label") or trace
            groups[label].append(item)
            if trace == "not_pursued" and waits.get(lid):
                groups["本次不追但有後續等待"].append(item)
            if trace == "isolated_tier_3" and re.search(r"(?<!\d)403(?!\d)", str(refs.get("parked_reason") or "")):
                groups["隔離理由提及 403 · 回查原件"].append(item)
            if spec.get("terminal") is False:
                records = waits.get(lid, [])
                if not records:
                    paths["未見直接等待，核對人工承接或已觸發"] += 1
                elif any((w.get("poll") or {}).get("eligible") is True for w in records):
                    paths["含主動網搜"] += 1
                elif any((w.get("poll") or {}).get("eligible") is not False for w in records):
                    paths["網搜設定待查"] += 1
                elif all(w.get("kind") == "date" and w.get("until") for w in records):
                    paths["只有日期"] += 1
                    groups["只等日期且未設網搜"].append(item)
                else:
                    paths["有非日期條件或須查設定"] += 1
    closed = sum(n for k, n in parked.items() if statuses.get(k, {}).get("terminal") is True)
    pending = sum(paths.values())
    unknown = sum(parked.values()) - closed - pending
    labels = {"triaged_no_go": "初篩未過", "parked": "停放", "applied": "已套用",
              "pending": "未初篩", "triaged_go": "排研究"}
    states = "　".join(f"{h(labels.get(k, k))} {n}" for k, n in counts.items())
    waiting = "　".join(f"{h(k)} {n}" for k, n in paths.items())
    panels = []
    for name, rows in sorted(groups.items(), key=lambda pair: len(pair[1])):
        panels.append(f'<details><summary>{h(name)} · {len(rows)}</summary>'
                      + "".join(_lead_panel(row, waits, root) for row in rows) + '</details>')
    return (f'<section id="funnel"><h2>近七日首次收件 {len(items)} 則</h2><p>{states}</p>'
            f'<p>停放裡，追源已結束 {closed}，未結 {pending}，分類待查 {unknown}。'
            f'未結的直接等待按線索計一次 ｜ {waiting or "無"}</p>'
            f'<p class="note">含互動與自動登記。只靠雷達欄對到公司 {radar_only} 則。'
            '追源結束後仍可能另外登記等待。下列群組會重疊，403 僅為原文檢索，未推定失敗原因或誤判。來源頁可能是二手轉述。</p>'
            + "".join(panels) + "</section>")


def _batch_diff(batch, result):
    if batch.get("exit") != 0:
        raise ValueError
    def keys(rows):
        if not isinstance(rows, list) or any(not isinstance(x, dict) or not isinstance(x.get("lead_id"), str)
                                            or not x["lead_id"].strip() for x in rows):
            raise ValueError
        return Counter(x["lead_id"] for x in rows)
    given, got = keys(batch["payload"]), keys(result["items"])
    duplicate = {k for k, n in (given | got).items() if n > 1}
    return given, given - got, got - given, duplicate


def receipts(folder, today, leads):
    lines = []
    for back in reversed(range(7)):
        day = (today - timedelta(days=back)).isoformat()
        run = read(folder, "daily_run", day)

        def matched(kind, date_key="run_date"):
            record = read(folder, kind, day)
            if (not run.get("run_id") or run.get("date") != day or record.get(date_key) != day
                    or record.get("run_id") != run["run_id"]):
                raise ValueError
            return record

        try:
            given, missing, extra, duplicate = _batch_diff(matched("triage_batch"), matched("triage"))
            summary = f'送審 {sum(given.values())} · 缺回 {sum(missing.values())} · 批外 {sum(extra.values())} · 重號 {len(duplicate)}'
            if missing or extra or duplicate:
                details = [f'{lid} → 現況 {leads.get(lid, {}).get("status", "待核")}' for lid in missing]
                details += [f'批外 {lid}' for lid in extra] + [f'重號 {lid}' for lid in sorted(duplicate)]
                summary = f'<details><summary>{summary}</summary>{h(" ｜ ".join(details))}</details>'
        except (ValueError, KeyError, TypeError):
            summary = "初篩收據不全或批次不符"
        try:
            batch = matched("watch_poll_batch")
            stats = batch["counts"]
            checked = matched("watch_poll", "date")["checked"]
            expected = [w["watch_id"] for w in batch["items"]]
            if (not isinstance(checked, list) or len(set(expected)) != len(expected)
                    or len(set(checked)) != len(checked) or not set(checked) <= set(expected)):
                raise ValueError
            poll = h(f'網搜應查 {stats["due"]} · 入批 {len(expected)} · 已查 {len(checked)} · 預算 {stats["budget"]}')
        except (ValueError, KeyError, TypeError):
            poll = "網搜收據不全或批次不符"
        lines.append(f'<p>{day}　{poll}</p><div>{summary}</div>')
    return ('<section id="batches"><h2>每日送審與網搜</h2>'
            '<p class="note">以當天保留的排程批次和回覆對帳。登記日、送審日及補分日可能不同。'
            '缺回按識別碼核對，不代表現在仍待辦。網搜次數只含已啟用的主動查詢。</p>'
            + '<hr>'.join(lines) + '</section>')

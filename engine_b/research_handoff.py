"""唯讀。對回預篩輸入、現行原件與等待，讓研究者合讀。沒有派工或關閉等待的權限。"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
import json
from pathlib import Path

from engine_b import event_watch as ew, lead_state
from engine_b.discovery import TPE

HEARTBEAT = Path(__file__).resolve().parents[1] / "library/private/heartbeat"


def _source(row):
    # 只綁原件、識別和存取條件。補記研究處置或排隊狀態不應讓無關問題失效。
    refs = row.get("refs") or {}
    return lead_state.digest([lead_state.evidence_version(row), lead_state.public_original(row),
        lead_state.given(row), row.get("entities"), row.get("source_class"), row.get("form_type"),
        row.get("first_seen"), {k: v for k, v in refs.items()
                                if k.startswith("trace_") or k == "storage_permission"}])


def _question(watch, condition, leads):
    origin = watch.get("wake_lead")
    return lead_state.digest([condition, _source(leads.get(origin) or {}) if origin else None,
        *(watch.get(k) for k in (
            "watch_id", "kind", "created_at", "source_ref", "condition_role", "wake_lead", "wake_reading",
            "wake_pq2", "wake_brief", "disproof_ref", "hypothesis_ref", "fact", "fact_check_ref",
            "entities", "expires", "until", "node", "quote_locator", "check_frequency", "action_48h"))])


def snapshot(pairs, leads):
    """取文前先列出分母，沒有取文方法也留逐筆鍵。只放原批次，不另寫帳。"""
    keys = [[p["watch"]["watch_id"], p["lead_id"], _question(p["watch"], p["condition"], leads)] for p in pairs]
    return {"at": datetime.now(timezone.utc).isoformat(), "pairs": keys,
            "sources": {k: _source(leads.get(k) or {}) for k in {r[1] for r in keys}}}


def _receipt(watch, key, start, end):
    # 舊研究收據沒有題文與原件雙指紋，只能顯示同鍵、同窗有逐件記錄。
    stamps = []
    for item in [*(watch.get("wake_judgments") or []), *(watch.get("judgments") or []), watch.get("judgment")]:
        if not isinstance(item, dict) or item.get("lead_id") != key or item.get("touches") not in ("yes", "no"):
            continue
        try:
            at = datetime.fromisoformat(item["at"])
            if start <= at <= end:
                stamps.append(at)
        except (KeyError, ValueError, TypeError):
            continue
    return len(stamps)


def reconcile(batch, watches, leads, *, directory, now):
    """只讀輸入，不讀分流答案或預篩結果。任一題查不到絕不以同批其他件代答。"""
    from engine_b import semantic_prescreen as sp

    book = dict(batch["handoff"])
    captured = book.pop("input_digest")
    if not batch["run_id"] or captured != lead_state.digest([batch["run_id"], batch["counts"], batch["items"], book]):
        raise ValueError("預篩輸入已變")
    start = datetime.fromisoformat(book["at"])
    if start.tzinfo is None or start > now or start.astimezone(TPE).date().isoformat() != batch["run_date"]:
        raise ValueError("批次時間不符")
    registry = {w["watch_id"]: w for w in watches}
    keys = {(w, k): version for w, k, version in book["pairs"]}
    if (len(registry) != len(watches) or len(keys) != len(book["pairs"])
            or len(keys) != batch["counts"]["candidates"]):
        raise ValueError("等待或文件數量不符")
    groups = defaultdict(list)
    for row in batch["items"]:
        pair = row["watch_id"], row["lead_id"]
        if pair not in keys:
            raise ValueError("額外的配對")
        groups[pair].append(row)
    if len(groups) + sum(batch["counts"][k] for k in ("no_fetcher", "no_text", "fetch_time_limit")) != len(keys):
        raise ValueError("缺件數量不符")
    size, overlap = batch["segment_chars"], batch["overlap_chars"]
    if type(size) is not int or type(overlap) is not int or not 0 <= overlap < size:
        raise ValueError("分段設定錯誤")
    bodies, details, receipts = {}, defaultdict(dict), Counter()
    for (wid, key), version in keys.items():
        doc = details[key]
        rows, w, lead = groups.get((wid, key)), registry.get(wid), leads.get(key)
        # 是否有對應處置、今天能否安全共讀是兩個問題。只數鍵，不揭露舊答案。
        count = _receipt(w, key, start, now) if w else 0
        receipts["single" if count == 1 else "multiple" if count else "absent"] += 1
        if not rows:
            doc[wid] = "未取文"
            continue
        if not w or not lead or not lead_state.public_original(lead):
            doc[wid] = "限制或原件待核"
            continue
        if w.get("wake_lead") and not lead_state.public_original(leads.get(w["wake_lead"]) or {}):
            doc[wid] = "原題限制待核"
            continue
        condition = w.get("condition") if w.get("kind") == ew.SEMANTIC_KIND else sp.wake_condition(w, leads)
        if (not condition or version != _question(w, condition, leads) or lead["lead_id"] != key
                or book["sources"][key] != _source(lead) or any(r["condition"] != condition for r in rows)):
            doc[wid] = "題文或來源已變"
            continue
        digest = rows[0]["text_sha256"]
        if key not in bodies:
            bodies[key] = digest, sp.verified_body(directory, key, lead, digest)
        original, text = bodies[key]
        if not text or original != digest or any(r["text_sha256"] != digest for r in rows):
            doc[wid] = "原文版本未核"
            continue
        spans = sp.segment_spans(len(text), size, overlap)
        if len(spans) != len(rows) or any(
                r["segments"] != len(spans) or r["segment"] != (i if len(spans) > 1 else None)
                or (r["start"], r["end"]) != span for i, (r, span) in enumerate(zip(rows, spans), 1)):
            doc[wid] = "分段缺漏"
            continue
        if count:
            doc[wid] = "同鍵有紀錄" if count == 1 else "重複待核"
        elif w.get("status") == "fired" and key in ew.pending_leads(w):
            doc[wid] = "仍在原等待"
        else:
            doc[wid] = "另核下游承接"
    counts = Counter(status for d in details.values() for status in d.values())
    return {"run_id": batch["run_id"], "input_digest": captured, "pairs": len(keys),
            "counts": dict(counts), "receipts": dict(receipts), "documents": dict(details)}


def current(day, folder=HEARTBEAT, *, document=None):
    from engine_b import leads

    def read(name):
        return json.loads((folder / f"{name}_{day}.json").read_text(encoding="utf-8-sig"))

    batch, run = read("prescreen_batch"), read("daily_run")
    if (not run.get("run_id") or batch["run_id"] != run["run_id"] or batch["run_date"] != str(day)
            or run["date"] != str(day) or batch["schema"] != "prescreen-batch-v2"
            or run.get("integrity_violation") or run.get("pre_loop_error")):
        raise ValueError("同日同輪輸入未核")
    # 寫入端 17_finalize 已經釋鎖，17b 就能啟動研究。後面的心跳／送達不影響這一批原件。
    steps = {s["key"]: s["status"] for s in run["steps"]}
    if run["status"] not in ("running", "completed") or any(
            steps.get(k) != "ok" for k in ("10a_prescreen_prepare", "10b_integrity_after_prescreen", "17_finalize")):
        raise ValueError("預篩尚未交接")
    released = datetime.fromisoformat(run["writer_lock"]["released_at"])
    end = datetime.fromisoformat(run["finished_at"]) if run["status"] == "completed" else released
    if not datetime.fromisoformat(run["started_at"]) <= datetime.fromisoformat(
            batch["handoff"]["at"]) <= released <= end <= datetime.now(timezone.utc):
        raise ValueError("批次不在當輪期間")
    watches = ew.load_watches(require_existing=True)["watches"]
    result = reconcile(batch, watches, leads.load()["leads"], directory=folder.parent / "semantic_text",
                       now=datetime.now(timezone.utc))
    # 同一原件另有前輪未判的等待，也要交回原佇列。只給識別，不讀標旗，也不併入本輪分母。
    pending = defaultdict(list)
    for w in watches:
        if w.get("status") == "fired":
            for key in ew.pending_leads(w):
                if key in result["documents"] and w["watch_id"] not in result["documents"][key]:
                    pending[key].append(w["watch_id"])
    result["also_pending"] = dict(pending)
    if document:
        verified = result["documents"][document]
        result["also_pending"] = pending.get(document, [])
        result["conditions"] = {r["watch_id"]: r["condition"] for r in batch["items"]
                                if r["lead_id"] == document and verified[r["watch_id"]] in
                                ("仍在原等待", "另核下游承接", "重複待核", "同鍵有紀錄")}
    return result


def summary(day, folder):
    """與正式結帳分離。缺席不能當作沒有題目，錯誤不阻擋原來的寄送。"""
    try:
        result = current(day, folder)
        result.pop("documents")
        result.pop("also_pending")
        return result
    except Exception as exc:
        return {"problem": type(exc).__name__}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--document", help="同一原件的全部等待識別和交接情形")
    args = parser.parse_args()
    try:
        result = current(datetime.now(TPE).date(), document=args.document)
        docs = result.pop("documents")
        if args.document:
            result["questions"] = docs[args.document]
        else:
            sizes = {k: len(v) + len(result["also_pending"].get(k, [])) for k, v in docs.items()}
            result["multi"] = {k: n for k, n in sizes.items() if n > 1}
            result["check"] = {k: [w for w, state in v.items() if state != "同鍵有紀錄"]
                               for k, v in docs.items() if any(s != "同鍵有紀錄" for s in v.values())}
        print(json.dumps(result, ensure_ascii=False))
    except (ValueError, KeyError, TypeError, OSError, AttributeError) as exc:
        print(f"逐題交接未核（未有對版批次或文件，{type(exc).__name__}），照原等待和研究佇列逐件查")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

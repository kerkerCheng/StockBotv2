"""固定一批舊案的重讀範圍。唯一進度是原 lead 上的回閱收據，舊初篩與等待不動。"""
from __future__ import annotations

from collections import Counter
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path

from .intake_review import given, need_review

ROOT = Path(__file__).resolve().parents[1] / "library/private/research_notes/phase10-recall-20261219"
CAMPAIGN = "phase10-20261219"
ROSTER = "recall-v1.jsonl"
# 這批名冊的固定收件區間。不能隨執行日往前滑動，否則排隊中的案件會消失。
SNAPSHOT_DAY = date(2026, 12, 19)
PARKED_START = SNAPSHOT_DAY - timedelta(days=29)
TPE = timezone(timedelta(hours=8))
# 只固定有序的範圍與原件指紋，不公布任何私人原件。
DIGEST = "7cd7cfcc5234b611c2da3ae22aa5ed9b93027a3261de20e8d07cc320a71a5865"


def digest(obj):
    return hashlib.sha256(json.dumps(obj, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def manifest(root=ROOT):
    path = root / ROSTER
    if not path.exists():
        return {}
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != DIGEST:
        raise ValueError("回撈名冊或原件有變動，暫停舊件")
    return {r["id"]: r for r in map(json.loads, raw.splitlines())}


def local_only(row):
    refs = row.get("refs") or {}
    return (str(row.get("source", "")).split(":")[0] not in {"x", "edgar", "mops", "mfn", "web_radar"}
            or not str(row.get("url", "")).startswith("https://")
            or str(refs.get("trace_requires_user")).lower() in {"1", "true", "yes"}
            or refs.get("trace_gap") == "restricted"
            or any(refs.get(k) for k in ("trace_user_document", "storage_permission",
                                        "trace_storage_permission", "trace_access_method")))


def manual(row, outcome, stamp):
    """以目前原案留逐次核對收據，不能靠任意 refs 非空就算讀過。"""
    entry = manifest().get(row["lead_id"])
    parts = str(outcome).split("｜", 2)
    if not entry or len(parts) != 3 or not all(p.strip() for p in parts):
        raise ValueError("回閱須在名冊中，且寫明原件位置｜差異｜後續或承接")
    observed = digest(row)
    row.setdefault("recall_checks", []).append(dict(
        at=stamp, version=entry["version"], observed=observed, campaign=CAMPAIGN, outcome=outcome))


def state(row, entry):
    if row is None:
        return "missing"
    current = (row.get("refs") or {}).get("recall_outcome")
    last = (row.get("recall_checks") or [{}])[-1]
    if (current and last.get("campaign") == CAMPAIGN and last.get("version") == entry["version"]
            and last.get("at") and last.get("observed") and last.get("outcome") == current):
        return "reviewed"
    receipt = row.get("recall") or {}
    if receipt.get("campaign") == CAMPAIGN:
        if receipt["follow"]:
            return "follow"
        return "reviewed"
    # 另一輪補讀的收據不改原件，也不能冒充本批回閱。
    original = {k: v for k, v in row.items() if k != "coverage_checks"}
    if row.get("status") != entry["group"] or digest(original) != entry["version"]:
        return "changed"
    if entry["group"] == "parked":
        # 只在版本與原名冊相同時取 first_seen。無從辨認的交本機核對。
        try:
            stamp = datetime.fromisoformat(row["first_seen"])
            if not stamp.tzinfo:
                return "changed"
            day = stamp.astimezone(TPE).date()
        except (ValueError, TypeError, KeyError, OverflowError):
            return "changed"
        if day > SNAPSHOT_DAY:
            return "changed"
        if day < PARKED_START:
            return "deferred"
    return "local" if local_only(row) else "pending"


def progress(store, entries):
    return Counter(state(store["leads"].get(k), e) for k, e in entries.items())


def deferred_matches(store, entries, subjects):
    """研究當前問題時才列出暫緩舊案的索引。相關不代表同一事實，不重排或外送。"""
    from identity.registry import get_registry

    if not entries or not subjects:
        return {}
    registry = get_registry()

    def keys(row):
        ids = {cid for cid in given(row) if registry.company(cid)}
        layer = (row.get("refs") or {}).get("radar_layer")
        if isinstance(layer, str) and layer.strip():
            ids.add("layer:" + layer)
        return ids

    targets = {k: keys(store["leads"][k]) for k in subjects}
    result = {k: [] for k in targets}
    # 名冊內停放組按首次收件排序。倒序列出，不用內容分數、代號或模糊名稱。
    for k, entry in reversed(entries.items()):
        row = store["leads"].get(k)
        if state(row, entry) != "deferred":
            continue
        known = keys(row)
        for subject, wanted in targets.items():
            shared = wanted & known
            if shared and subject != k:
                result[subject].append(dict(lead_id=k, shared=sorted(shared)))
    return result


def copy_for_review(row, entry):
    # 不回灌整份舊研究。與今日 lead 共用提示詞白名單。
    if local_only(row):
        raise ValueError("非公開來源只留本機覆核")
    payload = {k: row[k] for k in ("lead_id", "source", "title", "published_at", "url", "raw_text") if k in row}
    payload["refs"] = {k: v for k, v in (row.get("refs") or {}).items()
                       if k in ("radar_fact", "radar_publisher", "radar_layer", "radar_entities", "radar_company_ids")}
    return dict(payload, media=[{} for _ in (row.get("media") or [])],
                recall_input=CAMPAIGN, image_review=entry["images"], review_version=2)


def extra(store, entries, *, fresh, limit, chunk, today, last_batch=()):
    # 重置當天清晨仍在舊週。先只填原有呼叫，之後最多多兩批。
    space = min(limit - fresh, (-fresh) % chunk if today <= date(2026, 12, 23) else 2 * chunk)
    out = []
    # 前一輪未答、拒收的件仍在名冊，但不讓同一個壞批次佔滿明天。
    previous = {r["lead_id"] for r in last_batch if r.get("recall_input") == CAMPAIGN}
    for k, entry in sorted(entries.items(), key=lambda pair: pair[0] in previous):
        if len(out) >= space:
            break
        row = store["leads"].get(k)
        if state(row, entry) == "pending":
            out.append(copy_for_review(row, entry))
    return out


def record(store, entries, sent, item, run_id):
    lid = item["lead_id"]
    entry = entries.get(lid)
    row = store["leads"].get(lid)
    if not entry or state(row, entry) != "pending" or sent != copy_for_review(row, entry):
        raise ValueError("舊案已變更、重複、批次或範圍不一致")
    reason = item.get("reason")
    if not isinstance(reason, str) or not reason.strip() or type(item.get("tier")) is not int or item["tier"] not in range(1, 5):
        raise ValueError("舊案缺理由或來源等級")
    from crons.llm_step import RAW_TEXT_MAX_CHARS
    gap = need_review(row, sent, item, store)
    if len(str(sent.get("raw_text") or "")) > RAW_TEXT_MAX_CHARS:
        gap = "原文超過初篩長度，須補讀全文" + ("、" + gap if gap else "")
    if not (gap or sent.get("raw_text") or sent["refs"].get("radar_fact") or sent["image_review"]):
        gap = "只見標題，需對回原件"
    follow = gap
    if not follow and item["decision"] == "go":
        follow = item.get("layer_question") or reason
    row["recall"] = dict(campaign=CAMPAIGN, run_id=run_id, at=datetime.now(timezone.utc).isoformat(),
                         version=entry["version"], decision=item["decision"], reason=reason,
                         decided_by=item.get("decided_by"),
                         layer_question=item.get("layer_question"), filter_kind=item.get("filter_kind"),
                         gap=gap, follow=follow)
    return bool(follow)


def outstanding(store, entries):
    for k, entry in entries.items():
        row = store["leads"].get(k)
        status = state(row, entry)
        if status in {"local", "changed", "follow"}:
            reason = {"local": "限本機核對原案，先查限制", "changed": "處置已變，核對新舊兩版"}.get(status)
            yield dict(lead_id=k, source=row["source"], follow=reason or row["recall"]["follow"])

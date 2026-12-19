"""唯讀重放本機原收件快照。保留所有初篩未過、停放與歷史翻案，供逐件複查。"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone
import gzip
import hashlib
import json
from pathlib import Path
import re

from engine_b.intake_review import given

TPE = timezone(timedelta(hours=8))
INITIAL = {"triaged_no_go", "parked"}


def frozen(folder: Path):
    raw = gzip.decompress((folder / "baseline.json.gz").read_bytes())
    meta = json.loads((folder / "image_receipt.json").read_text(encoding="utf8"))
    if hashlib.sha256(raw).hexdigest() != meta["sha256"]:
        raise ValueError("附件清單與原始收件快照不一致")
    store = json.loads(raw.decode("utf-8-sig"))["leads"]
    images = {}
    for line in (folder / "images.jsonl").read_text(encoding="utf8").splitlines():
        result = json.loads(line)
        lid = result["lead_id"]
        if lid not in store or lid in images:
            raise ValueError("附件識別缺失或重複")
        images[lid] = result["images"]
    if len(images) != meta["count"] or dict(Counter(i["status"] for a in images.values() for i in a)) != meta["counts"]:
        raise ValueError("附件計數不一致")
    return store, images


def first_disposition(row):
    """只採有時間戳的舊收據。沒有逐版停放理由時不拿今天的結論補空。"""
    options = []
    for entry in (row.get("triage_history") or []) + [row]:
        if entry.get("status") == "triaged_no_go":
            t = entry.get("triage") or {}
            options.append((t.get("decided_at"), t.get("reason")))
    parked = [t for t in row.get("transitions") or [] if t.get("to") == "parked"]
    if parked:
        reasons = [t.get("parked_reason") for t in row.get("trace_history") or [] if t.get("parked_reason")]
        reason = parked[0].get("parked_reason")
        if not reason and len(parked) == 1 and not reasons:
            reason = (row.get("refs") or {}).get("parked_reason")
        options.append((parked[0].get("at"), reason))
    try:
        times = [datetime.fromisoformat(stamp) for stamp, _ in options]
        if not times or any(not t.tzinfo for t in times):
            return None, None
        return options[times.index(min(times))]
    except (TypeError, ValueError):
        return None, None


def replay(store, images):
    """三組關鍵詞只能導覽原件。每則保留原處置，沒有任何分數或投資判斷。"""
    for lid, row in store.items():
        history = row.get("triage_history") or []
        old = any(i.get("status") in INITIAL for i in history) or any(
            t.get("to") == "parked" for t in row.get("transitions") or [])
        current = row.get("status") in INITIAL
        if not current and not old:
            continue
        refs = row.get("refs") or {}
        raw = row.get("raw_text") or refs.get("radar_fact") or row.get("title") or ""
        photos = images.get(lid, [])
        media = row.get("media") or []
        if current and len(photos) != len(media):
            raise ValueError(f"{lid} 附件未逐一交代")
        for item, source in zip(photos, media):
            if item.get("text") and (not item.get("sha256") or
                    item["sha256"] != (source.get("cache") or {}).get("sha256")):
                raise ValueError(f"{lid} 圖片識別來源不符")
        first = datetime.fromisoformat(row["first_seen"]) if row.get("first_seen") else None
        day = first.astimezone(TPE).date().isoformat() if first and first.tzinfo else None
        subject = "\n".join([raw, *(i.get("text", "") for i in photos)])
        tags = []
        if media and not photos:
            tags.append("已另處理的舊附件未重讀")
        if any(i.get("text") for i in photos):
            tags.append("有圖片文字")
        if any(not i.get("text") or i.get("truncated") for i in photos):
            tags.append("附件未讀全")
        if re.fullmatch(r"(https?://\S+\s*)+", raw.strip()):
            tags.append("僅網址")
        if refs.get("relates_to"):
            tags.append("明指等待")
        if not given(row):
            tags.append("公司待核")
        reason = (refs.get("parked_reason") if row.get("status") == "parked" else
                  (row.get("triage") or {}).get("reason")) or ""
        if re.search("重複|同案|另案|已由|已覆蓋|已涵蓋|轉述|duplicate", reason, re.I):
            tags.append("核對承接")
        if re.search("403|404|timeout|逾時|回拒|讀不到|無法取得|解析失敗|取不到|抓不到", reason, re.I):
            tags.append("核取件")
        if re.search("robot|humanoid|actuator|dexterous|機器人|机器人|人形|ロボット|로봇", subject, re.I):
            tags.append("機器人字樣")
        if re.search("liquid cool|coolant|800\\s*V|transformer|電力|液冷|配電|變壓器|蓄電", subject, re.I):
            tags.append("電力或散熱字樣")
        if re.search("satellite|solar array|satcom|衛星|航太|火箭", subject, re.I):
            tags.append("太空字樣")
        initial_at, initial_reason = first_disposition(row)
        yield dict(lead_id=lid, status=row["status"], trace=refs.get("trace_status"),
                   first_recorded_at=initial_at, first_recorded_reason=initial_reason,
                   original_group=row["status"] if current else "已另處理", first_seen_tpe=day,
                   published_at=row.get("published_at"), title=row.get("title"), url=row.get("url"),
                   company_ids=given(row), waits=refs.get("relates_to") or [], reason=reason, tags=tags)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    for record in replay(*frozen(args.folder)):
        print(json.dumps(record, ensure_ascii=False))

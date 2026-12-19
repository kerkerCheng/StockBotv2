"""按原始收件時間交錯重讀初篩缺口與停放，輸出完整私人逐件核對表。"""
from collections import Counter
from itertools import zip_longest
import hashlib
import json
from pathlib import Path

from engine_b import history_review as hr, leads
from engine_b.intake_review import need_review
from scripts.phase10_recall import frozen, replay


def build(folder: Path, store):
    base, images = frozen(folder)
    prior = json.loads((folder / "changes.json").read_text(encoding="utf8"))["review"]
    done = {r["lead_id"] for r in prior.values()}
    groups = {"triaged_no_go": [], "parked": []}
    for rec in replay(base, images):
        k = rec["lead_id"]
        if k in done or rec["original_group"] not in groups:
            continue
        old = base[k]
        photos = images.get(k, [])
        gap = need_review(old, dict(old, image_review=photos), {}, {"leads": base})
        group = old["status"]
        if group == "triaged_no_go" and not gap:
            continue
        groups[group].append((old["first_seen"], k, gap))
    if (len(done), *map(len, groups.values())) != (13, 244, 3302):
        raise ValueError("原始範圍改變，請核對快照與已覆核案例")
    rows = []
    counts = Counter()
    for pair in zip_longest(*map(sorted, groups.values())):
        for item in pair:
            if item is None:
                continue
            _, k, gap = item
            old = base[k]
            refs = old.get("refs") or {}
            status = gap or refs.get("trace_status") or "未註明"
            counts[old["status"], status] += 1
            rows.append(dict(id=k, group=old["status"], version=hr.digest(old),
                             images=images.get(k, []), first_check=status, batch=len(rows)//30 + 1))
    raw = "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in rows).encode()
    dest = folder / hr.ROSTER
    if not dest.exists():
        with dest.open("xb") as out:
            out.write(raw)
    if dest.read_bytes() != raw:
        raise ValueError("名冊已存在且版本不符，保留舊檔")
    print(hashlib.sha256(raw).hexdigest(), counts)
    print(hr.progress(store, {e["id"]: e for e in rows}))


if __name__ == "__main__":
    import sys

    store = leads.load()
    if sys.argv[1:] == ["--build"]:
        build(hr.ROOT, store)
    else:
        print(hr.progress(store, hr.manifest()))

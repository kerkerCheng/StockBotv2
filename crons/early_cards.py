"""與短版同輪凍結。APP、實寄重放只能讀當時那一份，不從今天的帳回填。"""
from __future__ import annotations

import hashlib
import json
from datetime import date
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

from crons import additions
from engine_b import early_research as early

FIELDS = ("name", "status", "change", "question", "confirm", "disproof", "date", "next", "source", "url",
          "checked", "evidence", "conditions", "context")


def clean(value):
    text = " ".join(str(value or "").split())
    if re.search(r"(?i)(library[/\\]|[a-z]:[/\\](?!/)|(?:/Users|/home)/|@|file:|https?://)", text):
        return ""
    text = re.sub(r"\b(?:ew_\d+(?:-\d+)*|lead_[a-f0-9]+|co:[a-z0-9_]+)\b", "", text)
    return " ".join(text.strip("｜、 ").split())


def source(raw):
    found = re.search(r'https://[^\s，。、））》]+', raw)
    url = found.group() if found and early.public_url(found.group()) else ""
    return clean(raw.split("https://")[0]), url


def _conditions(row):
    return " ／ ".join(s for c in (row or {}).get("confirm") or []
                    if isinstance(c, dict) and (s := clean(c.get("condition"))))


def project(store, watches, board, add):
    cases, skipped = early.active(store, watches, add.until)
    cards, used = [], set()
    missing = {}
    day = add.until.astimezone(early.TPE).date()
    for r in board.get("groups", {}).get("missing", []):
        w = r.get("watch") or {}
        try:
            if (not r.get("company_id") or not r.get("ticker") or w.get("status") != "active"
                    or date.fromisoformat(w.get("until") or w["expires"]) <= day
                    or date.fromisoformat(w["expires"]) <= day):
                raise ValueError
        except (KeyError, ValueError, TypeError):
            skipped["缺 X 等待待核"] += 1
            continue
        missing[r["company_id"]] = r
    for x in cases:
        row = store["leads"][x["lid"]]
        q, end, last = x["question"], x["end"], x["last"]
        headline, _, change = (end.get("research_change") or "").partition("｜")
        label, url = source(q["early_source"])
        # 多公司快訊不猜主體。須明示原公司或雷達配對，且當期缺 X 只有一個對應。
        declared = {row["company_id"]} if row.get("company_id") else set((row.get("refs") or {}).get("radar_company_ids") or [])
        found = declared & set(missing)
        owner = missing[next(iter(found))] if len(declared) == len(found) == 1 else None
        status = "早期待驗"
        if owner:
            status = f"{owner['ticker']} · 缺 {owner.get('missing_label') or 'X'}"
            wait = owner["watch"]
            status += " · 主等待 " + str(wait.get("until") or wait.get("expires") or "待核")
        stamp = (last or end)["at"]
        changed = additions._inside(stamp, add.since, add.until)
        action = last["action"] if last else ("待主動追查" if x["todo"] else "等事件")
        name = clean(headline) if change else ""
        question = clean(q["early_question"])
        card = dict(name=name or question, status=clean(status) + " · " + action,
                    change=clean(change or headline), question=question, conditions=_conditions(owner),
                    context=clean(owner.get("reason_story") or owner.get("reason")) if owner else "",
                    confirm=clean(q.get("early_confirm")), disproof=clean(q["early_disproof"]),
                    date=x["due"], next=clean(last["next"] if last else q["next"]), source=label, url=url,
                    checked=clean(last["result"]) if last else "", evidence=last["source"] if last else "",
                    fresh=changed, kind="early")
        if not all(card[k] for k in ("name", "question", "disproof", "next")):
            skipped["文字未核"] += 1
            continue
        cards.append(card)
        if owner:
            used.add(owner["company_id"])
    # 缺 X 只列原研究，不自行賦予 A 假設。當日舊案與公司合讀時保留另一個期限。
    for cid, row in missing.items():
        why = clean(row.get("reason_story") or row.get("reason"))
        w = row["watch"]
        if cid in used:
            continue
        if not why:
            skipped["缺 X 敘事待核"] += 1
            continue
        cards.append(dict(name=clean(row["ticker"]), status="缺 " + clean(row.get("missing_label") or "X"),
                          change=why, question="", confirm="", disproof="", date=str(w.get("until") or w.get("expires") or ""),
                          next=clean(row.get("gate_blocked_at")), source="當日候選板 · 原敘事", url="",
                          checked="", evidence="", conditions=_conditions(row), context="", fresh=False, kind="missing"))
    cards.sort(key=lambda c: not c["fresh"])
    return dict(cards=cards, skipped=dict(skipped), pending=sum(x["todo"] for x in cases))


def brief(bundle, short):
    active = [c for c in bundle["cards"] if c["kind"] == "early"]
    fresh = [c for c in active if c["fresh"]]
    lines = []
    if active:
        lines.append(f"**A 軌薄卡** 新增或更新 {len(fresh)}｜待主動查 {bundle['pending']}｜APP「每日」展開")
        for c in fresh[:2]:
            lines.append(f"**{short(c['name'], 32)}** {short(c['checked'] or c['change'] or c['question'], 86)}"
                         f"｜{short(c['status'], 52)}")
        if len(fresh) > 2:
            lines.append(f"另有 {len(fresh) - 2} 則更新，見每日薄卡")
    if bundle["skipped"]:
        lines.append(f"早期問題另核 {sum(bundle['skipped'].values())} 則｜" +
                     "、".join(f"{k} {v}" for k, v in bundle["skipped"].items()))
    return lines


def _digest(text):
    return hashlib.sha256(text.encode("utf8")).hexdigest()


def file_digest(folder, day):
    try:
        return hashlib.sha256((folder / f"early_cards_{day}.json").read_bytes()).hexdigest()
    except OSError:
        return None


def freeze(path: Path, day, text, bundle):
    data = dict(day=str(day), brief_digest=_digest(text), **bundle)
    data["cards_digest"] = _digest(json.dumps(data["cards"], sort_keys=True))
    with NamedTemporaryFile(mode="w", dir=path.parent, encoding="utf8", delete=False) as f:
        json.dump(data, f, ensure_ascii=False)
    tmp = Path(f.name)
    try:
        tmp.replace(path.with_name(f"early_cards_{day}.json"))
    finally:
        tmp.unlink(missing_ok=True)


def read(folder, day, text, *, send=None):
    if not text:
        return {}
    path = folder / f"early_cards_{day}.json"
    try:
        raw = path.read_bytes()
        if send is not None and send.get("early_cards_digest") != hashlib.sha256(raw).hexdigest():
            raise ValueError
        value = json.loads(raw.decode("utf8"))
        if (value["day"] != str(day) or value["brief_digest"] != _digest(text)
                or value["cards_digest"] != _digest(json.dumps(value["cards"], sort_keys=True))):
            raise ValueError
        cards = []
        for c in value["cards"]:
            if c["kind"] not in {"early", "missing"} or type(c["fresh"]) is not bool:
                raise ValueError
            for key in FIELDS:
                if not isinstance(c[key], str):
                    raise ValueError
                if key in {"url", "evidence"}:
                    if c[key] and not early.public_url(c[key]):
                        raise ValueError
                elif c[key] != clean(c[key]):
                    raise ValueError
            cards.append({k: c[k] for k in (*FIELDS, "kind", "fresh")})
        return {"cards": cards}
    except FileNotFoundError:
        if "**A 軌薄卡**" not in text:
            return {}
    except (ValueError, TypeError, KeyError, OSError):
        pass
    return {"error": "當日薄卡與短版未核對，請讀短版原文。"}

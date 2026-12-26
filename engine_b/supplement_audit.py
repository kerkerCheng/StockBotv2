"""核對這輪補查列件和原帳的逐題紀錄。只觀測，不處置，也不推論研究完成。"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
import json
import re

from . import early_research, history_review, lead_state
from .coverage_review import SUPPLEMENT_LIMIT

MARK = "補查核對 "
FIELDS = {"早期": "early_checks", "轉述": "coverage_checks", "跨題": "coverage_checks",
          "會後": "coverage_checks", "歷史": "recall_checks"}
COUNTS = ("early", "relay", "cross", "history")


def _key(at, kind, lid, index, token):
    # 比對用的短指紋，不把回覆憑據、來源或題文放進排程紀錄。
    return lead_state.digest([at, kind, lid, index, token])[:24]


def marker(batch, store, entries, body, early_versions):
    """從已列出的同一批取得查核位置。不得重排或改用另一份目前名單。"""
    at = datetime.now(timezone.utc).isoformat()
    early, coverage, history = batch
    items = []
    for tasks, group in ((early, "早期"), (coverage, None), (history, "歷史")):
        for task in tasks:
            lid = task["lead_id"]
            row = store["leads"][lid]
            kind = group or ("會後" if task.get("meeting") else task["topic"])
            index = len(row.get(FIELDS[kind], []))
            if kind == "歷史":
                token = [history_review.CAMPAIGN, entries[lid]["version"], lead_state.digest(row)]
            elif kind == "早期":
                token = [*early_versions[lid], task["token"]]
            else:
                token = [lead_state.version(row, kind), task["token"]]
            items.append([kind, lid, index, _key(at, kind, lid, index, token)])
    body = body.replace("\r\n", "\n")
    packet = [at, items, len(body), lead_state.digest([at, items, body])]
    return MARK + json.dumps(packet, ensure_ascii=False, separators=(",", ":"))


def _valid(scan):
    at, items = scan["dispatch"]
    stamp = datetime.fromisoformat(at)
    if (scan["state"] != "可接手" or any(type(scan[k]) is not int for k in COUNTS)
            or not stamp.tzinfo or stamp.isoformat() != at
            or not isinstance(items, list) or not 0 < len(items) <= SUPPLEMENT_LIMIT):
        return False
    kinds = Counter()
    seen = set()
    keys = set()
    for kind, lid, index, key in items:
        if (kind not in FIELDS or not re.fullmatch(r"lead_[0-9a-f]{32}", lid) or lid in seen or key in keys
                or type(index) is not int or index < 0 or not re.fullmatch(r"[0-9a-f]{24}", key)):
            return False
        kinds["跨題" if kind == "會後" else kind] += 1
        seen.add(lid)
        keys.add(key)
    return [kinds[k] for k in ("早期", "轉述", "跨題", "歷史")] == [scan[k] for k in COUNTS]


def capture(output):
    """只收單次成功命令的固定欄位，截斷或舊輸出最多保留列件數。"""
    lines = output.replace("\r\n", "\n").split("\n") if isinstance(output, str) else []
    counts = [s for s in lines if s.startswith("補查盤點 ")]
    if len(counts) != 1 or not re.fullmatch(r"補查盤點 (待新件|可接手)( [0-9]{1,2}){4}", counts[0].strip()):
        return {"state": "未核"}
    _, state, *values = counts[0].split()
    scan = dict(state=state, **dict(zip(COUNTS, map(int, values))))
    if sum(map(int, values)) > SUPPLEMENT_LIMIT or (state == "待新件" and any(map(int, values))):
        return {"state": "未核"}
    packets = [i for i, s in enumerate(lines) if s.startswith(MARK)]
    if not packets:
        return scan
    if state != "可接手" or len(packets) != 1:
        return {"state": "未核"}
    i = packets[0]
    try:
        if len(lines[i]) <= 2048:
            at, items, size, digest = json.loads(lines[i][len(MARK):])
            row = dict(scan, dispatch=[at, items])
            if _valid(row) and type(size) is int and 0 < size <= len(output):
                # 一般輸出題文緊鄰核對行。JSON 另寫 stderr，合併後 stdout 可能在頭或尾。
                before, after = "\n".join(lines[:i]), "\n".join(lines[i+1:]).removesuffix("\n")
                for body in (before[-size:], before[:size], after):
                    if len(body) == size and lead_state.digest([at, items, body]) == digest:
                        return row
    except (KeyError, TypeError, ValueError, OverflowError, RecursionError):
        pass
    return {"state": "未核"}


def _answer(row, item, at, end):
    """只認派題時下一筆、同題同版、在本輪內新增的回覆。原判斷是否仍有效由原入口判。"""
    kind, lid, index, key = item
    checks = row.get(FIELDS[kind], [])
    if row["lead_id"] != lid or len(checks) <= index:
        return "未核"
    note = checks[index]
    if not datetime.fromisoformat(at) < datetime.fromisoformat(note["at"]) <= end:
        return "未核"
    if kind == "早期":
        prior = sum(c["version"] == note["version"] for c in checks[:index])
        token = [note["version"], note["basis"], early_research.response_token(note["basis"], prior)]
        result = note["action"]
        if result not in ("續查", "等事件", "受阻"):
            return "未核"
    elif kind == "歷史":
        token = [note["campaign"], note["version"], note["observed"]]
        if not note.get("outcome"):
            return "未核"
        result = "回閱"
    else:
        token, result = [note["version"], note["token"]], note["result"]
        if note["kind"] != kind or result not in ("承接", "受阻", "無新增") or (result == "無新增" and kind != "跨題"):
            return "未核"
    return result if _key(at, kind, lid, index, token) == key else "未核"


def reconcile(scans, *, start, end, path):
    """在放鎖前讀原帳一次。逐件結果只掛回原批，既不增派也不傳遞研究結論。"""
    from . import leads

    if not isinstance(scans, list) or not all(isinstance(s, dict) for s in scans):
        return
    for scan in scans:
        scan.pop("answers", None)
    ready = [s for s in scans if s.get("state") != "待新件"]
    if len(ready) != 1 or "dispatch" not in ready[0]:
        return
    scan = ready[0]
    try:
        if not _valid(scan):
            return
        at, items = scan["dispatch"]
        if not start <= datetime.fromisoformat(at) <= end or not path.is_file():
            return
        store = leads.load(path)["leads"]
        if not isinstance(store, dict):
            return
        answers = {}
        for item in items:
            try:
                result = _answer(store[item[1]], item, at, end)
            except (AttributeError, IndexError, KeyError, TypeError, ValueError, OverflowError):
                result = "未核"
            answers[item[3]] = result
        scan["answers"] = answers
    except (OSError, KeyError, ValueError, TypeError, OverflowError):
        return


def summary(scan):
    """交付端只有分項數。當時沒核到的答案不能事後借新資料補回去。"""
    try:
        answers = scan["answers"]
        if not _valid(scan) or not isinstance(answers, dict) or answers.keys() != {i[3] for i in scan["dispatch"][1]}:
            return ""
        counts = Counter(answers.values())
        if counts.keys() - {"承接", "無新增", "回閱", "等事件", "續查", "受阻", "未核"}:
            return ""
        detail = "、".join(f"{k} {counts[k]}" for k in ("承接", "無新增", "回閱", "續查", "等事件", "受阻", "未核")
                           if counts[k])
        return f"｜補查列 {len(answers)} 題（{detail}）"
    except (KeyError, TypeError, ValueError, OverflowError):
        return ""

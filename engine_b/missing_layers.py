"""engine_b/missing_layers.py — 「圖上還沒有的層」的不拆紀錄（Phase 9C Step 9C.5 讀②修正 C，2026-12-10）。

使用者 12-10 讀完 APP 每日頁：「拆層提案很多欸，要怎麼清比較好」。那一塊（`webapp/daily.py::missing_layer_block`）只會長、
不會消——某一層入圖、或點名它的線索離開停放才消。這裡補一條「不拆」的路：

- 使用者點名哪幾層不拆（一行回覆），研究 session 照他的話**追加**一列（append-only；改主意是再追加一列「撤回」，不改舊列）；
- 那一層從每日頁收起來，只留一句「已說不拆 N 層」；
- **之後又有新線索點名同一層，就列回來重問**，附上次不拆的日子與理由——每個等待都有到期，這裡的到期是新證據，不是日子（INV-2）。

同日第二條路「拆」（使用者：「第一堆直接先排拆吧 2，3先不用」）：照 `skills/system-decompose` Step 5，替那一層登記一則研究題
（「誰供應這一層、幾家能做、換掉要多久」，`engine_b.cli register --source decompose:…`＋`triage --go`）進 pq1，再在這裡記一列
「拆」並**指回那幾則研究題**（`leads`，L18：標籤指得回原始證據）。那一層從「等你說」移到「已排研究」；研究題由 drain 做，
層入圖、點名它的停放線索被重新處置後，它自然從每日頁消失。

本模組不鑄 pq2、不改線索狀態、不動圖、不擋任何研究。帳住 `library/private/research/`（不進 Git；由 private backup 的 files.zip 涵蓋）。
每日頁（`webapp/daily.py::missing_layer_block`）與短版 ③（`crons/daily_brief.py`）讀同一支 `parked_groups`／`standing`（L16）。

**缺層閉環（Phase 9D Step 9D.5，2026-12-12）：**
- **門檻**（`gate`，純函式）：一層的點名線索裡①不同來源家族 ≥ `min_source_families`（X 照 handle、雷達與題材掃描照網址的網域、
  一手 feed 照來源前綴加公司；同一個正規化網址只算一次；我們自己登記的研究題（`decompose:`、`directed:`）不算來源），或
  ②有一則一手、而且是買方的資本承諾（MOPS 重訊主旨屬「取得或處分資產」、又是取得設備／不動產廠房那幾類——字彙住
  `config/missing_layer_threshold.json`，類別判定沿用 `engine_b.announcement_category`）。回傳過了哪一條、憑哪幾則（L18）。
  過門檻的層由 `engine_b.decompose_proposals.layer_loop` 鑄 pq2（同時 ≤ 2）；沒過的只計數。
- **拆完的終局「不養」**：一層的決定是「拆」、它指回的研究題**全部到終局而且沒有一則入圖或備包**時，`layer_loop` 追加一列「不養」
  （理由＝研究題的停放理由摘要＋lead id）。處境 `closed`；之後有新線索點名，照「不拆」的規則重問。

用法：
    python -m engine_b.missing_layers decline --name "<層名>" --why "<一句理由>"   # 不拆
    python -m engine_b.missing_layers split --name "<層名>" --why "<一句理由>" --lead <研究題 lead_id> [--lead …]   # 拆（已排研究）
    python -m engine_b.missing_layers close --name "<層名>" --why "<一句理由>" --lead <研究題 lead_id> [--lead …]   # 不養（拆完、研究題都到終局）
    python -m engine_b.missing_layers undo --name "<層名>" --why "<一句理由>"      # 撤回（回到等你說）
    python -m engine_b.missing_layers list                                          # 每一層最後一次的決定
    python -m engine_b.missing_layers gate                                          # 每一層過不過門檻、憑哪幾則（唯讀）
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DECISIONS_PATH = ROOT / "library" / "private" / "research" / "missing_layer_decisions.jsonl"
THRESHOLD_PATH = ROOT / "config" / "missing_layer_threshold.json"
SCHEMA = "missing-layer-decision-v1"
#: 封閉字彙：不拆＝收起來（新線索點名就列回來）；拆＝已排研究（必附研究題 lead）；撤回＝回到等你說；
#: 不養＝拆過、研究題全到終局而沒有入圖或備包（必附研究題 lead；新線索點名就列回來，同不拆；9D.5）。
DECISIONS: tuple[str, ...] = ("不拆", "撤回", "拆", "不養")
#: 必須指回研究題的決定（L18：標籤指得回原始證據）。
DECISIONS_WITH_LEADS: frozenset[str] = frozenset({"拆", "不養"})
#: 收起來、新線索點名才重問的決定。
DECISIONS_RESTING: frozenset[str] = frozenset({"不拆", "不養"})
#: 一層現在的處境（每日頁與短版 ③ 同一份）：等你說／說過不拆但之後有新線索（重問）／說過不拆／已排研究／拆完不養。
STANDINGS: tuple[str, ...] = ("ask", "reask", "declined", "queued", "closed")
#: 研究題到終局而沒有入圖的狀態（`engine_b.leads` 的狀態機：停放、判不做）。入圖（applied）與備包（action_prepared、
#: 帶 `research_action_id`）都不算「沒養出東西」。
RESEARCH_SETTLED_NO_ADMIT: frozenset[str] = frozenset({"parked", "triaged_no_go"})


def layer_key(name: Any) -> str:
    """同一層的鍵：去空白、不分大小寫（每日頁分組與不拆紀錄用同一支，L16）。"""
    return "".join(str(name or "").split()).casefold()


def load(path: Path = DECISIONS_PATH) -> tuple[list[dict[str, Any]], list[str]]:
    """(每一列, 讀不懂的行)。沒有檔＝([], [])；整份讀不到就 raise（呼叫端說讀不到，不當成「沒有人說過不拆」）。"""
    if not path.is_file():
        return [], []
    rows: list[dict[str, Any]] = []
    problems: list[str] = []
    for number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not raw.strip():
            continue
        try:
            row = json.loads(raw)
        except ValueError:
            problems.append(f"第 {number} 行不是 JSON")
            continue
        if not isinstance(row, dict) or row.get("decision") not in DECISIONS or not layer_key(row.get("name")):
            problems.append(f"第 {number} 行欄位不對")
            continue
        if row.get("decision") in DECISIONS_WITH_LEADS and not _lead_ids(row.get("leads")):
            problems.append(f"第 {number} 行是「{row.get('decision')}」卻沒指回研究題")
            continue
        rows.append(row)
    return rows, problems


def _lead_ids(raw: Any) -> list[str]:
    if not isinstance(raw, (list, tuple)):
        return []
    return [str(x).strip() for x in raw if str(x or "").strip()]


def latest_by_key(rows: Iterable[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    """每一層最後一次的決定（照寫入順序；append-only，後寫的蓋前寫的）。"""
    out: dict[str, dict[str, Any]] = {}
    for row in rows:
        out[layer_key(row.get("name"))] = dict(row)
    return out


def record(name: str, decision: str, why: str, *, path: Path = DECISIONS_PATH,
           now: datetime | None = None, leads: Sequence[str] | None = None) -> dict[str, Any]:
    """追加一列。層名與理由都必填——理由指得回使用者那一句話或研究判斷（L18：標籤要指得回原始證據）。
    「拆」「不養」另必附研究題的 lead_id（`leads`）：沒登記研究題就記「拆」＝說排了其實沒排（L13）；
    「不養」指回的是到了終局的那幾題。"""
    if decision not in DECISIONS:
        raise ValueError(f"decision 必須是 {DECISIONS} 之一：{decision!r}")
    if not layer_key(name):
        raise ValueError("層名不可為空")
    if not str(why or "").strip():
        raise ValueError("理由不可為空（寫使用者那一句話，或不拆的研究判斷）")
    ids = _lead_ids(leads)
    if decision in DECISIONS_WITH_LEADS and not ids:
        raise ValueError(f"「{decision}」必須指回研究題（--lead <lead_id>）：先 engine_b.cli register＋triage --go 登記")
    if decision not in DECISIONS_WITH_LEADS and ids:
        raise ValueError("只有「拆」「不養」帶研究題")
    row = {"schema": SCHEMA, "name": str(name).strip(), "key": layer_key(name), "decision": decision,
           "why": str(why).strip(), "at": (now or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat()}
    if ids:
        row["leads"] = ids
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    return row


def _instant(raw: Any) -> datetime | None:
    try:
        moment = datetime.fromisoformat(str(raw))
    except (TypeError, ValueError):
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def new_since(decision: Mapping[str, Any] | None, seen: Sequence[Any]) -> int | None:
    """這一層的線索裡，有幾則是在最後一次「不拆」（或「不養」）之後才首見的 → None＝最後一次不是這兩種（沒說過、撤回、拆），照常列。
    首見時間讀不懂的算新的（寧可多問一次）。"""
    if not decision or decision.get("decision") not in DECISIONS_RESTING:
        return None
    cut = _instant(decision.get("at"))
    if cut is None:
        return len(seen)
    count = 0
    for raw in seen:
        moment = _instant(raw)
        if moment is None or moment > cut:
            count += 1
    return count


def parked_groups(leads: Mapping[str, Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    """仍在停放（`status == parked`）、登記了 `missing_layer_name` 的線索照層分組（空白與大小寫不分）→
    `{鍵: {"name", "parents", "rows": [(首見日, lead_id, lead), …]}}`，每組的 rows 新的先。每日頁與短版 ③ 同一支（L16）。"""
    buckets: dict[str, dict[str, Any]] = {}
    for lead_id, lead in leads.items():
        refs = lead.get("refs") or {}
        name = str(refs.get("missing_layer_name") or "").strip()
        if lead.get("status") != "parked" or not name:
            continue
        group = buckets.setdefault(layer_key(name), {"name": name, "parents": [], "rows": []})
        parent = str(refs.get("missing_layer_parent") or "").strip()
        if parent and parent not in group["parents"]:
            group["parents"].append(parent)
        group["rows"].append((str(lead.get("first_seen") or "")[:10], str(lead_id), lead))
    for group in buckets.values():
        group["rows"].sort(key=lambda r: (r[0], r[1]), reverse=True)
    return buckets


def standing(decision: Mapping[str, Any] | None, rows: Sequence[tuple[str, str, Mapping[str, Any]]]
             ) -> tuple[str, int | None]:
    """一層現在的處境 →（`STANDINGS` 之一, 說過不拆／不養之後新來幾則）。沒說過或撤回＝ask；拆＝queued（新線索只是多一份
    研究材料，不重問）；不拆而之後沒有新線索＝declined、不養而之後沒有新線索＝closed、有新線索＝reask。"""
    kind = (decision or {}).get("decision")
    if kind == "拆":
        return "queued", None
    fresh = new_since(decision, [r[2].get("first_seen") for r in rows])
    if fresh is None:
        return "ask", None
    if fresh:
        return "reask", fresh
    return ("closed", 0) if kind == "不養" else ("declined", 0)


def awaiting(leads: Mapping[str, Mapping[str, Any]], decisions: Mapping[str, Mapping[str, Any]] | None
             ) -> list[dict[str, Any]]:
    """等你說拆不拆的層（ask 與 reask）→ `[{"key", "name", "count", "latest", "reask": 新來幾則或 None}]`，最新的先。
    `decisions` 為 None（帳讀不到）＝每一層都當沒說過——寧可多問，不當成說過（INV-3）。"""
    out = []
    for key, group in parked_groups(leads).items():
        kind, fresh = standing((decisions or {}).get(key), group["rows"])
        if kind in ("ask", "reask"):
            out.append({"key": key, "name": group["name"], "count": len(group["rows"]),
                        "latest": group["rows"][0][0] or None, "reask": fresh if kind == "reask" else None})
    out.sort(key=lambda g: (g["latest"] or "", g["name"]), reverse=True)
    return out


# ---------------------------------------------------------------- 門檻（9D.5；純函式）


def load_threshold(path: Path = THRESHOLD_PATH) -> dict[str, Any]:
    """門檻設定（fail closed：缺鍵、型別錯就 raise——呼叫端說讀不到、這一輪不鑄號）。"""
    raw = json.loads(path.read_text(encoding="utf-8"))
    need = {"min_source_families": int, "internal_source_prefixes": list, "buyer_capex": dict}
    for key, kind in need.items():
        if not isinstance(raw.get(key), kind) or isinstance(raw.get(key), bool):
            raise ValueError(f"{path.name}：{key} 缺或型別錯")
    if raw["min_source_families"] < 2:
        raise ValueError(f"{path.name}：min_source_families 至少 2（單一來源不開案）")
    capex = raw["buyer_capex"]
    for key in ("source_prefix", "category", "require_word"):
        if not isinstance(capex.get(key), str) or not capex[key]:
            raise ValueError(f"{path.name}：buyer_capex.{key} 缺")
    if not isinstance(capex.get("asset_words"), list) or not capex["asset_words"]:
        raise ValueError(f"{path.name}：buyer_capex.asset_words 缺")
    return raw


def _domain(url: str) -> str | None:
    from urllib.parse import urlsplit

    if not url.lower().startswith(("http://", "https://")):
        return None
    host = (urlsplit(url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host or None


def source_family(lead: Mapping[str, Any], cfg: Mapping[str, Any]) -> str | None:
    """一則線索算哪一家來源 → None＝我們自己登記的研究題（不算來源）。
    X 照 handle；一手 feed（`source_class=primary`）照來源前綴加公司（來源字串本身就是「mops:3037.TW」這種）；
    其餘有網址的照網域（網址在 x.com 的照那個帳號）；都沒有就照來源字串。"""
    source = str(lead.get("source") or "")
    if any(source.startswith(p) for p in cfg["internal_source_prefixes"]):
        return None
    if source.startswith("x:"):
        handle = source[2:].strip().lower().lstrip("@")       # 與發現地圖 `x_handle` 同一個寫法（另去 @）
        return f"x:{handle}" if handle else "x:"
    if lead.get("source_class") == "primary":
        return source or None
    refs = lead.get("refs") or {}
    url = str(refs.get("primary_url") or lead.get("url") or "")
    host = _domain(url)
    if host in ("x.com", "twitter.com"):
        parts = [p for p in url.split("/") if p]
        handle = parts[2].lower().lstrip("@") if len(parts) > 2 else ""
        # x.com/i/status/N 這種網址看不出帳號——照網域算一家（寧可少算）
        return f"x:{handle}" if handle and handle != "i" else "web:x.com"
    if host:
        return f"web:{host}"
    return source or None


def _lead_url(lead: Mapping[str, Any]) -> str:
    from engine_b.discovery_map import norm_url

    refs = lead.get("refs") or {}
    return norm_url(refs.get("primary_url") or lead.get("url")) or ""


def is_buyer_capex(lead: Mapping[str, Any], cfg: Mapping[str, Any]) -> str | None:
    """一手、而且是買方的資本承諾 → 那一則重訊的主旨；不是就 None。只認 MOPS（其他市場的一手沒有機械分類，照①算）。"""
    from engine_b.announcement_category import category_of, subject_of

    capex = cfg["buyer_capex"]
    if lead.get("source_class") != "primary" or not str(lead.get("source") or "").startswith(capex["source_prefix"]):
        return None
    subject = subject_of(lead)
    if not subject or category_of(subject) != capex["category"] or capex["require_word"] not in subject:
        return None
    if any(word in subject for word in capex.get("exclude_words") or ()):
        return None
    return subject if any(word in subject for word in capex["asset_words"]) else None


def gate(rows: Sequence[tuple[str, str, Mapping[str, Any]]], cfg: Mapping[str, Any]) -> dict[str, Any]:
    """一層的點名線索（`parked_groups` 的 rows）過不過門檻 →
    `{"passed", "rule": "families"|"buyer_capex"|None, "families": {家: [lead_id…]}, "capex": [{lead_id, subject}],
    "internal": [lead_id…], "same_url": [lead_id…], "lead_ids": [憑哪幾則…]}`。同一個正規化網址只算第一則。"""
    families: dict[str, list[str]] = {}
    capex: list[dict[str, str]] = []
    internal: list[str] = []
    same_url: list[str] = []
    seen_urls: set[str] = set()
    for _day, lead_id, lead in sorted(rows, key=lambda r: (r[0], r[1])):       # 舊的先：同網址留最早那一則
        family = source_family(lead, cfg)
        if family is None:
            internal.append(lead_id)
            continue
        url = _lead_url(lead)
        if url and url in seen_urls:
            same_url.append(lead_id)
            continue
        if url:
            seen_urls.add(url)
        families.setdefault(family, []).append(lead_id)
        subject = is_buyer_capex(lead, cfg)
        if subject:
            capex.append({"lead_id": lead_id, "subject": subject})
    by_families = len(families) >= int(cfg["min_source_families"])
    rule = "families" if by_families else ("buyer_capex" if capex else None)
    if rule == "families":
        lead_ids = sorted({lid for ids in families.values() for lid in ids})
    elif rule == "buyer_capex":
        lead_ids = [c["lead_id"] for c in capex]
    else:
        lead_ids = []
    return {"passed": rule is not None, "rule": rule, "families": {k: sorted(v) for k, v in sorted(families.items())},
            "capex": capex, "internal": sorted(internal), "same_url": sorted(same_url), "lead_ids": lead_ids}


def gate_text(result: Mapping[str, Any]) -> str:
    """過了哪一條的白話（提案與每日頁同一句）。"""
    fams = list(result.get("families") or {})
    if result.get("rule") == "families":
        return f"不同來源 {len(fams)} 家（{'、'.join(fams[:6])}{'…' if len(fams) > 6 else ''}）"
    if result.get("rule") == "buyer_capex":
        first = (result.get("capex") or [{}])[0]
        return f"買方資本承諾的一手：{first.get('subject')}（{first.get('lead_id')}）"
    return f"沒過（不同來源 {len(fams)} 家、沒有買方資本承諾的一手）"


def proposal_marks(proposals: Iterable[Mapping[str, Any]] | None, decisions: Mapping[str, Mapping[str, Any]] | None
                   ) -> dict[str, dict[str, Any]]:
    """待辦池裡的拆層提案（`engine_b.decompose_proposals.layer_loop` 鑄的，帶 `missing_layer_key`）→
    `{鍵: {"pq2": 開著的編號} 或 {"go_unclaimed": go 了、鑄號之後帳上還沒有任何一列的編號}}`。開著的優先。
    比的是鑄號時刻（`added_at`）：研究 session 先記「拆」再寫 go 的收據（與 `layer_loop` ② 同一條）。"""
    out: dict[str, dict[str, Any]] = {}
    for item in proposals or ():
        key = str(item.get("missing_layer_key") or "")
        if not key:
            continue
        if not item.get("resolved_at"):
            out[key] = {"pq2": item.get("n")}
            continue
        if item.get("resolution") != "go" or "pq2" in out.get(key, {}):
            continue
        decision = (decisions or {}).get(key)
        cut, at = _instant(str(item.get("added_at"))), _instant(str((decision or {}).get("at")))
        if decision is None or (cut is not None and at is not None and at < cut):
            out[key] = {"go_unclaimed": item.get("n")}
        else:
            out.pop(key, None)
    return out


def awaiting_split(leads: Mapping[str, Mapping[str, Any]], decisions: Mapping[str, Mapping[str, Any]] | None,
                   cfg: Mapping[str, Any] | None, proposals: Iterable[Mapping[str, Any]] | None
                   ) -> dict[str, list[dict[str, Any]]]:
    """`awaiting` 的每一列照門檻分兩堆（每日頁與短版 ③ 同一支，L16）→ `{"passed": [...], "below": [...]}`。
    過門檻的列多帶 `gate`（白話）與 `proposal_marks` 的那一格（`pq2` 或 `go_unclaimed`；都沒有＝還沒鑄號，同時最多 2 題）。
    `cfg` 為 None（門檻設定讀不到）＝全部放進 passed、`gate` 是 None——寧可多列，不當成沒過（INV-3）。"""
    groups = parked_groups(leads)
    marks = proposal_marks(proposals, decisions)
    passed: list[dict[str, Any]] = []
    below: list[dict[str, Any]] = []
    for row in awaiting(leads, decisions):
        if cfg is None:
            passed.append({**row, "gate": None, **marks.get(row["key"], {})})
            continue
        result = gate(groups[row["key"]]["rows"], cfg)
        if result["passed"]:
            passed.append({**row, "gate": gate_text(result), **marks.get(row["key"], {})})
        else:
            below.append(row)
    return {"passed": passed, "below": below}


def research_ids(key: str, decision: Mapping[str, Any], leads: Mapping[str, Mapping[str, Any]]) -> list[str]:
    """一層的研究題＝「拆」那一列指回的＋登記了同一層名的 `decompose:` 來源線索（後補的研究題也算，任何狀態）。"""
    ids = set(_lead_ids(decision.get("leads")))
    for lead_id, lead in leads.items():
        name = str((lead.get("refs") or {}).get("missing_layer_name") or "")
        if name and layer_key(name) == key and str(lead.get("source") or "").startswith("decompose:"):
            ids.add(str(lead_id))
    return sorted(ids)


def closable(key: str, decision: Mapping[str, Any] | None, leads: Mapping[str, Mapping[str, Any]]
             ) -> tuple[bool, list[str], str]:
    """「拆」的層能不能記「不養」→（能不能, 研究題, 理由或卡在哪）。研究題全部在登記裡、全部到終局、
    而且沒有一則入圖或備包才能。**停放而還在等的不算終局**：等你給文件（`trace_requires_user`）、或有等待計畫
    （`leads.trace_wait_plan`——建追源 watch 的同一支，L16）的，醒來就會接著研究；停放的還要追源狀態是終局
（`config/lead_trace_status.json` 的 terminal，含等待到期 `watch_expired`）——沒寫或非終局而沒有等待的是 unwatched、要人處置。
    任何一題還在跑、還在等、不在登記、入圖或備包 → 不能（照實寫卡在哪）。"""
    from engine_b.lead_refs import get_trace_status_registry
    from engine_b.leads import trace_wait_plan

    if not decision or decision.get("decision") != "拆":
        return False, [], "不是「拆」"
    ids = research_ids(key, decision, leads)
    reasons = []
    for lead_id in ids:
        lead = leads.get(lead_id)
        if lead is None:
            return False, ids, f"研究題 {lead_id} 不在登記"
        status = lead.get("status")
        refs = lead.get("refs") or {}
        if status == "applied" or refs.get("research_action_id"):
            return False, ids, f"研究題 {lead_id} 入圖或備包了"
        if status not in RESEARCH_SETTLED_NO_ADMIT:
            return False, ids, f"研究題 {lead_id} 還在 {status}"
        if str(refs.get("trace_requires_user") or "").lower() in {"1", "true", "yes"}:
            return False, ids, f"研究題 {lead_id} 停放在等你給文件"
        if status == "parked" and trace_wait_plan(lead) is not None:
            return False, ids, f"研究題 {lead_id} 停放還在等（{str(refs.get('trace_next_trigger') or '')[:60]}）"
        # 停放而追源狀態不是終局（沒寫、非終局而沒有等待）＝wake_state=unwatched、要人處置，不是終局（R2 F2）
        if status == "parked" and not get_trace_status_registry().is_terminal(str(refs.get("trace_status") or "")):
            return False, ids, f"研究題 {lead_id} 停放但追源狀態不是終局（{refs.get('trace_status') or '沒寫'}）"
        reasons.append(f"{lead_id}：{' '.join(str(refs.get('parked_reason') or '（沒寫停放理由）').split())[:80]}")
    if not ids:
        return False, ids, "沒有研究題"
    return True, ids, "研究題都到終局、沒有入圖或備包——" + "；".join(reasons)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    commands = {"decline": ("不拆", "不拆（收起來；新線索點名就列回來）"),
                "split": ("拆", "拆（已排研究；必附研究題 --lead）"),
                "close": ("不養", "不養（拆過、研究題都到終局而沒有入圖或備包；必附研究題 --lead）"),
                "undo": ("撤回", "撤回（回到等你說）")}
    for command, (_decision, help_text) in commands.items():
        one = sub.add_parser(command, help=help_text)
        one.add_argument("--name", required=True, help="層名（照每日頁那一塊印的）")
        one.add_argument("--why", required=True, help="一句理由")
        if command in ("split", "close"):
            one.add_argument("--lead", action="append", required=True, help="研究題的 lead_id（可重複）")
    sub.add_parser("list", help="每一層最後一次的決定")
    sub.add_parser("gate", help="每一層過不過門檻、憑哪幾則（唯讀）")
    args = parser.parse_args(argv)
    if args.command == "gate":
        from engine_b import leads as leads_mod

        cfg = load_threshold()
        registry = leads_mod.load().get("leads") or {}
        latest = latest_by_key(load(DECISIONS_PATH)[0])
        for key, group in sorted(parked_groups(registry).items(), key=lambda kv: kv[1]["name"]):
            kind, _fresh = standing(latest.get(key), group["rows"])
            result = gate(group["rows"], cfg)
            print(f"{'✓' if result['passed'] else '·'} {group['name']}｜處境 {kind}｜{gate_text(result)}"
                  f"｜研究題不算 {len(result['internal'])}、同網址 {len(result['same_url'])}")
        return 0
    if args.command in ("split", "close"):
        from engine_b import leads as leads_mod

        known = leads_mod.load().get("leads") or {}
        unknown = [x for x in args.lead if x not in known]
        if unknown:
            print(f"錯誤：lead 登記裡沒有 {', '.join(unknown)}——先 register＋triage --go 再記「拆」", file=sys.stderr)
            return 2
    if args.command in commands:
        try:
            row = record(args.name, commands[args.command][0], args.why, path=DECISIONS_PATH,
                         leads=getattr(args, "lead", None))
        except ValueError as exc:
            print(f"錯誤：{exc}", file=sys.stderr)
            return 2
        print(json.dumps(row, ensure_ascii=False))
        return 0
    rows, problems = load(DECISIONS_PATH)
    for key, row in sorted(latest_by_key(rows).items()):
        tail = f"｜研究題 {', '.join(x[:13] for x in row.get('leads') or [])}" if row.get("leads") else ""
        print(f"{row['decision']}｜{row['name']}｜{str(row.get('at'))[:10]}｜{row.get('why')}{tail}")
    for problem in problems:
        print(f"⚠ {problem}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

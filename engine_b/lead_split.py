"""線索分流的影子（Phase 9E Step 9E.6；daily ⑪f–⑪i）。

每則待查線索（`triaged_go`）由 daily 的一個零工具 LLM 步驟提議一次：`park`（直接停放）或 `chase`（值得追）。
**影子期只記提議、不寫任何線索**——提議追加進影子帳（append-only），之後拿 lead registry 的終局並排量
（9E.9 檢查點 A 才決定放不放行）。

- `prepare`：組批次（程式組、模型看不到圖）——標題、內文（triage 已抓的，`lead_text.attach(fetch=False)`）、來源、triage 理由，
  機械附上 ①影響對照（⑪b 的對照檔照抄，舊線索用 `engine_b.impact.impact` 同一個函式補算）②具名公司在不在名冊與圖
  ③同網址或同標題已停放的線索與當時的理由。今天的對照檔沒組出來就**整步失敗並印原因**——不拿空對照當「沒碰到」（L11-6 ④①）。
- `apply`：程式驗證每則提議（在本批、不重複、字彙、引文逐字、每條對照都有處置、沒有承諾字、非終局不得寫「無」），
  驗過與沒驗過都追加一列進影子帳；**不讀寫 lead store**（測試以雜湊證明）。
- `report`：影子帳對 lead registry 現值的並排（唯讀）；**只逐則列已到終局的**——還在佇列裡的只計數（drain 判的時候看不到提議）。
- `heartbeat_line`：心跳段 3 一行。

使用者點名的線索（來源 `directed:*`／`decompose:*`／`user_shared*`，或 `classified_by=interactive:directed`）一樣進批次——
影子期要量「程式會不會停放它們」（過關線 c）；放行後它們直接留給長對話（9E.9）。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config" / "daily_routine.json"
#: 影子帳：`library/private/lead_split/`——`16_backup` 的 files.zip 涵蓋整個 library/private（排除清單只有模型、媒體、備份本身）。
LEDGER_DIR = ROOT / "library" / "private" / "lead_split"
LEDGER = LEDGER_DIR / "proposals.jsonl"
RUNS = LEDGER_DIR / "runs.jsonl"

BATCH_SCHEMA = "lead-split-batch-v1"
ROW_SCHEMA = "lead-split-proposal-v1"
MODES = ("off", "shadow", "on")
ROUTES = ("park", "chase")
DISPOSITIONS = ("unrelated", "await_primary")
#: 由程式自動落的終局值，不給提議用（追源等待到期結案，Phase 1 Step 1.7）。
SYSTEM_ONLY_STATUSES = frozenset({"watch_expired"})
#: 停放理由裡的承諾字（「下次補」卻沒有載體）——字表沿用 ROADMAP 旁支「停放理由裡的承諾要有載體」那一輪的掃描（2026-12-04）。
PROMISE_RE = re.compile(r"下一版|下版|下次換版|換版時|換版補|補一句|之後補|下一段|下次|待查|再查|之後再")
USER_NAMED_SOURCES = ("directed:", "decompose:", "user_shared")
#: 終局裡「該追」的兩種（提議 park 而終局是這兩種＝過關線 a、b）。
PROTECTED_OUTCOMES = ("applied", "prepared")
SAME_PARKED_LIMIT = 5
_WATCH_SHORT = re.compile(r"^(ew_\d+)")


class LeadSplitError(ValueError):
    """設定或批次不合規——daily 那一步失敗並印原因（fail closed）。"""


# ---------------------------------------------------------------------------
# 設定
# ---------------------------------------------------------------------------

def load_config(path: Path = CONFIG) -> dict[str, Any]:
    """`lead_split` 段。`mode` 封閉三值；`on` 在 9E.9 檢查點之前拒載（只准 off／shadow）；壞值一律報錯。"""
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    cfg = payload.get("lead_split")
    if not isinstance(cfg, dict):
        raise LeadSplitError("config 缺 lead_split 段")
    mode = cfg.get("mode")
    if mode not in MODES:
        raise LeadSplitError(f"lead_split.mode 必須是 {MODES} 之一：{mode!r}")
    if mode == "on":
        raise LeadSplitError("lead_split.mode=on 在 Phase 9E 檢查點 A（9E.9）之前拒載——影子量過、使用者看過才放行")
    if mode == "shadow":
        try:
            date.fromisoformat(str(cfg.get("shadow_from")))
        except ValueError as exc:
            raise LeadSplitError(f"lead_split.shadow_from 必須是 YYYY-MM-DD：{cfg.get('shadow_from')!r}") from exc
    for key in ("shadow_days", "min_protected_sample", "chunk_size", "parallel"):
        value = cfg.get(key)
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise LeadSplitError(f"lead_split.{key} 必須是 ≥1 的整數：{value!r}")
    for key in ("timeout_minutes", "total_minutes"):
        value = cfg.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
            raise LeadSplitError(f"lead_split.{key} 必須是正數：{value!r}")
    rate = cfg.get("holdout_rate")
    if isinstance(rate, bool) or not isinstance(rate, (int, float)) or not 0 < rate <= 1:
        raise LeadSplitError(f"lead_split.holdout_rate 必須在 (0, 1]：{rate!r}")
    reverted = cfg.get("reverted_sources")
    if not isinstance(reverted, list) or not all(isinstance(x, str) and x.strip() for x in reverted):
        raise LeadSplitError("lead_split.reverted_sources 必須是字串清單")
    return dict(cfg)


# ---------------------------------------------------------------------------
# 線索的身分
# ---------------------------------------------------------------------------

def is_user_named(lead: Mapping[str, Any]) -> bool:
    """使用者點名的四種認法（plan §0.1 第 6 條）：來源三種前綴，或互動 session 點名分類的。"""
    source = str(lead.get("source") or "")
    if source.startswith(USER_NAMED_SOURCES):
        return True
    classification = (lead.get("triage") or {}).get("classification") or {}
    return str(classification.get("classified_by") or "") == "interactive:directed"


def entered_pq1_at(lead: Mapping[str, Any]) -> str:
    from engine_b.leads import last_entered_pq1_at

    return last_entered_pq1_at(lead)


def proposal_key(lead_id: str, lead: Mapping[str, Any]) -> str:
    """一則線索每進一次 pq1 只提議一次：鍵＝(lead_id, 最後一次進 pq1 的時間)。被排回＝新的一次、新的鍵。"""
    return f"{lead_id}@{entered_pq1_at(lead)}"


def source_prefix(source: Any) -> str:
    text = str(source or "")
    return text.split(":", 1)[0] if ":" in text else (text or "（沒有來源）")


# ---------------------------------------------------------------------------
# 影子帳
# ---------------------------------------------------------------------------

def read_rows(path: Path = LEDGER) -> list[dict[str, Any]]:
    """影子帳逐列。壞列報錯（帳讀不到就說讀不到，不當成空的——INV-3）。"""
    if not Path(path).exists():
        return []
    rows = []
    for number, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except ValueError as exc:
            raise LeadSplitError(f"{path} 第 {number} 列不是 JSON：{exc}") from exc
        if not isinstance(row, dict):
            raise LeadSplitError(f"{path} 第 {number} 列不是 object")
        rows.append(row)
    return rows


def _append(path: Path, rows: Iterable[Mapping[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


# ---------------------------------------------------------------------------
# prepare
# ---------------------------------------------------------------------------

def eligible(store: Mapping[str, Any], proposed: set[str]) -> list[tuple[str, dict[str, Any]]]:
    """還沒有提議的 `triaged_go`。使用者點名的排最前——總時限到了沒送出的也不會是它們（L11-6 ④②：影子期它們必須在批次裡）；
    其餘照最後一次進 pq1 的時間（先來先送）。"""
    rows = [(str(lid), lead) for lid, lead in (store.get("leads") or {}).items()
            if isinstance(lead, dict) and lead.get("status") == "triaged_go"
            and proposal_key(str(lid), lead) not in proposed]
    rows.sort(key=lambda pair: (not is_user_named(pair[1]), entered_pq1_at(pair[1]), pair[0]))
    return rows


def _norm_url(url: Any) -> str:
    return str(url or "").strip().split("#", 1)[0].rstrip("/").lower()


def _norm_title(title: Any) -> str:
    return re.sub(r"\s+", " ", str(title or "")).strip().lower()


def _one_line(text: Any, limit: int) -> str:
    flat = re.sub(r"\s+", " ", str(text or "")).strip()
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def same_parked(store: Mapping[str, Any]) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    by_url: dict[str, list[str]] = {}
    by_title: dict[str, list[str]] = {}
    for lid, lead in (store.get("leads") or {}).items():
        if not isinstance(lead, dict) or lead.get("status") != "parked":
            continue
        if _norm_url(lead.get("url")):
            by_url.setdefault(_norm_url(lead.get("url")), []).append(str(lid))
        if _norm_title(lead.get("title")):
            by_title.setdefault(_norm_title(lead.get("title")), []).append(str(lid))
    return by_url, by_title


def _born(watch: Mapping[str, Any]) -> datetime | None:
    try:
        stamp = datetime.fromisoformat(str(watch.get("created_at")).replace("Z", "+00:00"))
    except ValueError:
        return None
    return stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)


def impact_block(row: Mapping[str, Any], *, born: Mapping[str, datetime | None],
                 cutoff: datetime | None = None) -> dict[str, Any]:
    """影響對照的那一塊。`cutoff`：只列這個時刻之前就在盯的條件（重放用——之後才寫的條件可能就是因為這則線索寫的，會洩題；
    daily 給 None＝列現在所有在盯的，和停放當下 C4 要處置的那一組相同）。"""
    watches = []
    for w in row.get("watches") or ():
        wid = str(w.get("watch_id"))
        when = born.get(wid)
        if cutoff is not None and when is not None and when >= cutoff:
            continue
        watches.append({"watch_id": wid, "role": w.get("role"), "condition": _one_line(w.get("condition"), 400)})
    return {"narratives": sorted((row.get("narratives") or {}).keys()),
            "readings": sorted((row.get("readings") or {}).keys()),
            "watches": watches, "absence_kind": row.get("absence_kind"),
            "hub_only_counts": row.get("hub_only_counts") or {}}


def build_item(lead_id: str, lead: Mapping[str, Any], *, impact_row: Mapping[str, Any],
               born: Mapping[str, datetime | None], companies: Mapping[str, Any],
               graph_nodes: frozenset[str] | None, parked_index: tuple[dict, dict],
               store: Mapping[str, Any], body: str | None, cutoff: datetime | None = None) -> dict[str, Any]:
    classification = (lead.get("triage") or {}).get("classification") or {}
    entities = list(dict.fromkeys([*(impact_row.get("entities_given") or ()),
                                   *(impact_row.get("entities_scanned") or ())]))
    named = []
    for cid in entities:
        company = companies.get(cid)
        named.append({"company_id": cid,
                      "name": getattr(company, "display_name", None) or cid,
                      "in_registry": company is not None,
                      "in_graph": None if graph_nodes is None else cid in graph_nodes})
    by_url, by_title = parked_index
    related = [x for x in [*by_url.get(_norm_url(lead.get("url")), ()), *by_title.get(_norm_title(lead.get("title")), ())]
               if x != lead_id]
    parked = []
    for other in list(dict.fromkeys(related))[:SAME_PARKED_LIMIT]:
        refs = ((store.get("leads") or {}).get(other) or {}).get("refs") or {}
        parked.append({"lead_id": other, "trace_status": refs.get("trace_status"),
                       "parked_reason": _one_line(refs.get("parked_reason"), 300)})
    return {"lead_id": lead_id, "key": proposal_key(lead_id, lead), "entered_pq1_at": entered_pq1_at(lead),
            "user_named": is_user_named(lead), "source": lead.get("source"),
            "source_class": lead.get("source_class"), "published_at": lead.get("published_at"),
            "url": lead.get("url"), "title": _one_line(lead.get("title"), 300), "body": body,
            "triage_reason": _one_line(classification.get("reason") or (lead.get("triage") or {}).get("reason"), 400),
            "impact": impact_block(impact_row, born=born, cutoff=cutoff),
            "companies": named, "graph_readable": graph_nodes is not None, "same_parked": parked}


def load_graph_nodes() -> frozenset[str] | None:
    """圖上全部節點 id（走圖 artifact）；讀不到回 None（批次裡標 `graph_readable=false`，不當成「不在圖上」）。"""
    try:
        from engine_b import decompose_proposals as dp
        from webapp.store import StateArtifactStore

        payload, _fresh = StateArtifactStore().read("graph_walk")
        return dp.graph_nodes_from_walk(payload)
    except Exception:  # noqa: BLE001
        return None


def bodies(rows: Sequence[tuple[str, Mapping[str, Any]]]) -> dict[str, str | None]:
    """triage 批次給模型的同一份內文（登記時的本文或全文存檔，截到 `lead_text.BODY_MAX_CHARS`）；不連網。"""
    from engine_b import lead_text

    sendable, held, _counts = lead_text.attach([{**lead, "lead_id": lid} for lid, lead in rows], fetch=False)
    out: dict[str, str | None] = {str(r.get("lead_id")): None for r in held}
    for r in sendable:
        text = str(r.get("body_text") or r.get("raw_text") or r.get("radar_fact") or "")
        if len(text) > lead_text.BODY_MAX_CHARS + len(lead_text.TRUNCATION_MARK):
            text = text[: lead_text.BODY_MAX_CHARS] + lead_text.TRUNCATION_MARK   # 和 triage 那一份同一個截法
        out[str(r.get("lead_id"))] = text or None
    return out


def prepare(run_id: str, out: Path, *, today: date, store: Mapping[str, Any] | None = None,
            impact_doc: Mapping[str, Any] | None = None, ctx: Any = None,
            graph_nodes: frozenset[str] | None | str = "load", ledger: Path = LEDGER,
            config: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """寫批次檔並回摘要。mode=off → 空批次（daily 的 LLM 步驟遇到空批次不呼叫模型）。"""
    cfg = dict(config) if config is not None else load_config()
    envelope: dict[str, Any] = {"schema": BATCH_SCHEMA, "run_id": run_id, "run_date": today.isoformat(),
                                "mode": cfg["mode"], "items": []}
    summary: dict[str, Any] = {"mode": cfg["mode"], "items": 0}
    if cfg["mode"] == "off":
        envelope["skipped"] = "mode=off"
        _write(out, envelope)
        return {**summary, "skipped": "mode=off"}
    if store is None:
        from engine_b import leads as leads_mod

        store = leads_mod.load()
    if impact_doc is None:
        from engine_b import digest

        impact_doc = digest.load_impact(today)
    if not isinstance(impact_doc, Mapping):
        raise LeadSplitError(f"今天（{today}）的影響對照檔沒組出來（⑪b 失敗或沒跑）——整步跳過，不拿空的對照當「沒碰到任何東西」")
    if impact_doc.get("error"):
        raise LeadSplitError(f"今天的影響對照檔帶錯誤（{_one_line(impact_doc.get('error'), 160)}）——整步跳過，不拿殘缺的對照分流")
    from engine_b import impact as im
    from identity.registry import get_registry

    ctx = ctx if ctx is not None else im.load_context()
    nodes = load_graph_nodes() if graph_nodes == "load" else graph_nodes
    rows = eligible(store, {str(r.get("key")) for r in read_rows(ledger) if r.get("key")})
    given = {str(r.get("lead_id")): r for r in impact_doc.get("rows") or () if isinstance(r, Mapping)}
    born = {str(w.get("watch_id")): _born(w) for w in getattr(ctx, "watches", ())}
    companies = {c.company_id: c for c in get_registry().companies}
    index = same_parked(store)
    texts = bodies(rows)
    copied = 0
    for lead_id, lead in rows:
        row = given.get(lead_id)
        copied += row is not None
        row = row if row is not None else im.impact({**lead, "lead_id": lead_id}, ctx)
        envelope["items"].append(build_item(lead_id, lead, impact_row=row, born=born, companies=companies,
                                            graph_nodes=nodes, parked_index=index, store=store,
                                            body=texts.get(lead_id)))
    _write(out, envelope)
    return {**summary, "items": len(envelope["items"]), "impact_copied": copied,
            "impact_computed": len(envelope["items"]) - copied, "graph_readable": nodes is not None,
            "user_named": sum(1 for i in envelope["items"] if i["user_named"])}


def _write(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


# ---------------------------------------------------------------------------
# 驗證與 apply（影子：只追加影子帳）
# ---------------------------------------------------------------------------

def _squash(text: Any) -> str:
    return re.sub(r"\s+", "", str(text or ""))


def _match_watch(written: str, listed: Sequence[str]) -> str | None:
    """`ew_0762` 或完整 id 都算寫到（與 C4 `impact._undisposed` 同一個認法）。"""
    written = str(written or "").strip()
    for wid in listed:
        short = _WATCH_SHORT.match(wid)
        if written == wid or (short and written == short.group(1)):
            return wid
    return None


def check(proposal: Mapping[str, Any], item: Mapping[str, Any]) -> list[str]:
    """一則提議的拒收理由（封閉代碼，冒號後是細節）；空清單＝驗過。"""
    from engine_b.lead_refs import LeadRefError, get_trace_status_registry
    from engine_b.leads import _NO_WAIT_TRIGGER_RE

    errors: list[str] = []
    route = proposal.get("route")
    if route not in ROUTES:
        return [f"route_unknown:{route}"]
    if not str(proposal.get("why") or "").strip():
        errors.append("why_missing")
    if route == "chase":
        return errors
    registry = get_trace_status_registry()
    status = str(proposal.get("trace_status") or "").strip()
    try:
        registry.resolve(status, allow_alias=False)
        if status in SYSTEM_ONLY_STATUSES:
            errors.append(f"trace_status_system_only:{status}")
    except LeadRefError:
        errors.append(f"trace_status_unregistered:{status}")
    reason = str(proposal.get("parked_reason") or "").strip()
    if not reason:
        errors.append("parked_reason_missing")
    trigger = str(proposal.get("trigger") or "").strip()
    if not trigger:
        errors.append("trigger_missing")
    elif _NO_WAIT_TRIGGER_RE.match(trigger) and not registry.is_terminal(status):
        errors.append("no_wait_but_not_terminal")
    quote = _squash(proposal.get("quote"))
    if not quote or quote not in _squash(f"{item.get('title') or ''}\n{item.get('body') or ''}"):
        errors.append("quote_not_verbatim")
    listed = [str(w["watch_id"]) for w in (item.get("impact") or {}).get("watches") or ()]
    covered: dict[str, Mapping[str, Any]] = {}
    for entry in proposal.get("dispositions") or ():
        wid = _match_watch(str((entry or {}).get("watch_id") or ""), listed)
        if wid is None:
            errors.append(f"disposition_unknown_watch:{(entry or {}).get('watch_id')}")
            continue
        if wid in covered:
            errors.append(f"disposition_duplicate:{wid}")
        covered[wid] = entry
        if (entry or {}).get("disposition") not in DISPOSITIONS:
            errors.append(f"disposition_unknown:{wid}")
        if not str((entry or {}).get("why") or "").strip():
            errors.append(f"disposition_why_missing:{wid}")
    errors.extend(f"disposition_missing:{wid}" for wid in listed if wid not in covered)
    words = " ".join([reason, trigger, *(str((e or {}).get("why") or "") for e in covered.values())])
    promise = PROMISE_RE.search(words)
    if promise:
        errors.append(f"promise_word:{promise.group(0)}")
    return errors


def apply(result_path: Path, batch_path: Path, run_id: str, *, ledger: Path = LEDGER, runs: Path = RUNS,
          now: datetime | None = None) -> dict[str, Any]:
    """驗證每則提議、追加影子帳；**不讀寫 lead store**。結果檔與批次的 run_id 都要是這一輪。"""
    stamp = (now or datetime.now(timezone.utc)).isoformat()
    batch = json.loads(Path(batch_path).read_text(encoding="utf-8"))
    if batch.get("run_id") != run_id:
        raise LeadSplitError("批次的 run_id 不是這一輪的")
    result = json.loads(Path(result_path).read_text(encoding="utf-8"))
    if result.get("run_id") != run_id:
        raise LeadSplitError("結果檔的 run_id 不是這一輪的")
    items = {str(i.get("lead_id")): i for i in batch.get("items") or () if isinstance(i, Mapping)}
    models = dict(result.get("session_models") or {})
    seen: set[str] = set()
    rows: list[dict[str, Any]] = []
    reasons: Counter = Counter()
    for proposal in result.get("proposals") or ():
        if not isinstance(proposal, Mapping):
            continue
        lead_id = str(proposal.get("lead_id") or "")
        item = items.get(lead_id)
        body = {k: v for k, v in proposal.items() if k != "session_id"}
        if item is None:
            errors = ["not_in_batch"]
        elif lead_id in seen:
            errors = ["duplicate"]
        else:
            errors = check(proposal, item)
        seen.add(lead_id)
        reasons.update(e.split(":", 1)[0] for e in errors)
        session = proposal.get("session_id")
        rows.append({"schema": ROW_SCHEMA, "at": stamp, "run_id": run_id, "run_date": batch.get("run_date"),
                     "mode": batch.get("mode"), "lead_id": lead_id,
                     "key": item.get("key") if item and errors != ["duplicate"] else None,
                     "entered_pq1_at": item.get("entered_pq1_at") if item else None,
                     "source": item.get("source") if item else None,
                     "user_named": bool(item.get("user_named")) if item else None,
                     "session_id": session, "model": models.get(str(session)),
                     "proposal": body, "valid": not errors, "rejections": errors})
    _append(ledger, rows)
    unsent = [u for u in result.get("unsent") or () if isinstance(u, Mapping)]
    unsent_ids = {str(u.get("lead_id")) for u in unsent}
    missing = sorted(lid for lid in items if lid not in seen and lid not in unsent_ids)
    summary = {"run_id": run_id, "run_date": batch.get("run_date"), "at": stamp, "batch": len(items),
               "proposed": len(rows), "valid": sum(1 for r in rows if r["valid"]),
               "rejected": sum(1 for r in rows if not r["valid"]), "missing": len(missing),
               "unsent": len(unsent), "reasons": dict(reasons)}
    _append(runs, [summary])
    return {**summary, "rejected_rows": [{"lead_id": r["lead_id"], "rejections": r["rejections"]}
                                         for r in rows if not r["valid"]]}


# ---------------------------------------------------------------------------
# 並排報表與心跳
# ---------------------------------------------------------------------------

def outcome(row: Mapping[str, Any], store: Mapping[str, Any]) -> str | None:
    """這一次進 pq1 的終局：applied／prepared／parked／parked_requeued（停放後又被排回＝那一次停放了）；還在佇列＝None。"""
    lead = (store.get("leads") or {}).get(str(row.get("lead_id")))
    if not isinstance(lead, Mapping):
        return "missing"
    if entered_pq1_at(lead) != row.get("entered_pq1_at"):
        return "parked_requeued"
    status = lead.get("status")
    return {"applied": "applied", "action_prepared": "prepared", "parked": "parked"}.get(str(status))


def report(store: Mapping[str, Any], rows: Sequence[Mapping[str, Any]], *, today: date,
           config: Mapping[str, Any]) -> dict[str, Any]:
    """影子帳對 lead registry 現值。過關線：提議 park 而終局是已入圖／已備包、或線索屬使用者點名＝0；
    算數的樣本：這三類裡有提議的累積則數。其餘只印不設門檻。"""
    latest: dict[str, Mapping[str, Any]] = {}
    for row in rows:
        if row.get("valid") and row.get("key"):
            latest[str(row["key"])] = row
    out: dict[str, Any] = {"proposals": len(latest), "terminal": 0, "violations": [], "violations_pending": 0,
                           "sample": 0, "agree": 0, "chase_but_parked": 0, "terminal_rows": [],
                           "rejected": sum(1 for r in rows if not r.get("valid")), "rows_total": len(rows),
                           "reasons": dict(Counter(e.split(":", 1)[0] for r in rows for e in r.get("rejections") or ())),
                           "by_source": {}}
    for key, row in latest.items():
        route = (row.get("proposal") or {}).get("route")
        end = outcome(row, store)
        protected = bool(row.get("user_named")) or end in PROTECTED_OUTCOMES
        src = out["by_source"].setdefault(source_prefix(row.get("source")),
                                          {"proposals": 0, "park": 0, "chase": 0, "terminal": 0, "agree": 0})
        src["proposals"] += 1
        src[str(route)] = src.get(str(route), 0) + 1
        out["sample"] += protected
        if route == "park" and protected:
            if end is None:
                out["violations_pending"] += 1          # 使用者點名、還在佇列：只計數、不列（drain 判的時候看不到提議）
            else:
                out["violations"].append(str(row.get("lead_id")))
        if end is None:
            continue
        out["terminal"] += 1
        src["terminal"] += 1
        parked = end in ("parked", "parked_requeued")
        agree = (route == "park" and parked) or (route == "chase" and end in PROTECTED_OUTCOMES)
        out["agree"] += agree
        src["agree"] += agree
        out["chase_but_parked"] += route == "chase" and parked
        out["terminal_rows"].append({"lead_id": row.get("lead_id"), "route": route, "outcome": end,
                                     "user_named": bool(row.get("user_named")), "source": row.get("source")})
    if config.get("mode") == "shadow":
        start = date.fromisoformat(str(config["shadow_from"]))
        out.update(day=(today - start).days + 1, days=int(config["shadow_days"]),
                   min_sample=int(config["min_protected_sample"]))
    return out


def heartbeat_line(*, today: date, store: Mapping[str, Any] | None = None, ledger: Path = LEDGER,
                   runs: Path = RUNS, config: Mapping[str, Any] | None = None) -> str:
    """心跳段 3 一行。期滿改印「分流影子期滿，等 9E.9」（INV-2：不自己續、不自己放行）。逐則只列已到終局的。"""
    cfg = dict(config) if config is not None else load_config()
    if cfg["mode"] != "shadow":
        return f"線索分流：沒開（lead_split.mode={cfg['mode']}）"
    if store is None:
        from engine_b import leads as leads_mod

        store = leads_mod.load()
    r = report(store, read_rows(ledger), today=today, config=cfg)
    day, days = r["day"], r["days"]
    head = (f"**分流影子期滿（第 {day} 天／{days}），等 9E.9**" if day > days
            else f"分流影子第 {day} 天／{days}" if day >= 1 else f"分流影子還沒開始（{1 - day} 天後）")
    shown = "、".join(x[:13] for x in r["violations"][:6]) + ("…" if len(r["violations"]) > 6 else "")
    line = (f"{head}｜有提議 {r['proposals']} 則、已到終局 {r['terminal']} 則"
            f"｜該追卻判停放 {len(r['violations']) + r['violations_pending']} 則"
            + (f"〔{shown}〕" if shown else "")
            + (f"（其中 {r['violations_pending']} 則使用者點名、還在佇列，不列）" if r["violations_pending"] else "")
            + f"｜算數的樣本 {r['sample']}／{r['min_sample']}")
    today_runs = [x for x in read_rows(runs) if x.get("run_date") == today.isoformat()]
    if today_runs:
        last = today_runs[-1]
        line += (f"｜今天送 {last.get('batch', 0)} 則：提議驗過 {last.get('valid', 0)}、拒收 {last.get('rejected', 0)}"
                 f"、沒回 {last.get('missing', 0)}、沒送出 {last.get('unsent', 0)}")
    else:
        line += "｜今天沒有分流紀錄"
    return line


def render_report(r: Mapping[str, Any]) -> str:
    lines = [f"線索分流影子：第 {r.get('day')} 天／{r.get('days')}｜有提議 {r['proposals']} 則｜已到終局 {r['terminal']} 則",
             f"過關線（必須 0）：提議停放而終局已入圖／已備包或使用者點名＝{len(r['violations']) + r['violations_pending']} 則"
             + (f"〔{'、'.join(r['violations'])}〕" if r["violations"] else "")
             + (f"（使用者點名還在佇列 {r['violations_pending']} 則，不列）" if r["violations_pending"] else ""),
             f"算數的樣本：{r['sample']}／{r.get('min_sample')}",
             f"只印不設門檻：已到終局裡一致 {r['agree']}／{r['terminal']}｜提議追而終局停放 {r['chase_but_parked']} 則（省不到的量，不是錯）"
             f"｜被程式驗證拒收 {r['rejected']}／{r['rows_total']} 列 {r['reasons']}",
             "照來源："]
    for prefix, s in sorted(r["by_source"].items()):
        lines.append(f"  {prefix}: 提議 {s['proposals']}（停放 {s.get('park', 0)}、追 {s.get('chase', 0)}）｜終局 {s['terminal']}、一致 {s['agree']}")
    lines.append("已到終局的逐則（還在佇列的只計數、不列）：")
    for t in r["terminal_rows"]:
        lines.append(f"  {t['lead_id']}｜提議 {t['route']}｜終局 {t['outcome']}｜{'使用者點名｜' if t['user_named'] else ''}{t['source']}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _today_local() -> date:
    from engine_b.event_watch import _today

    return _today()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m engine_b.lead_split", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("prepare", help="組批次（daily ⑪f）")
    p.add_argument("--run-id", required=True)
    p.add_argument("--out", required=True, type=Path)
    a = sub.add_parser("apply", help="驗證並追加影子帳（daily ⑪i；不寫任何線索）")
    a.add_argument("--file", required=True, type=Path)
    a.add_argument("--batch", required=True, type=Path)
    a.add_argument("--run-id", required=True)
    sub.add_parser("report", help="影子帳對 lead registry 現值的並排（唯讀；只逐則列已到終局的）")
    sub.add_parser("line", help="心跳那一行（唯讀）")
    args = parser.parse_args(argv)
    try:
        if args.cmd == "prepare":
            print(json.dumps(prepare(args.run_id, args.out, today=_today_local()), ensure_ascii=False))
        elif args.cmd == "apply":
            # daily ⑪i 的包裝只認 {"summary": {...}, "rejected": [...]}，與其他 apply 同形。2026-12-15：原本印攤平的
            # summary（rejected 是計數），拒收 1 則那天被當清單切片，影子帳已寫好、整步卻報 TypeError。
            summary = apply(args.file, args.batch, args.run_id)
            rejected = summary.pop("rejected_rows")
            print(json.dumps({"summary": summary, "rejected": rejected[:30]}, ensure_ascii=False))
        elif args.cmd == "report":
            from engine_b import leads as leads_mod

            cfg = load_config()
            if cfg["mode"] != "shadow":
                print(f"線索分流：沒開（mode={cfg['mode']}）")
                return 0
            print(render_report(report(leads_mod.load(), read_rows(), today=_today_local(), config=cfg)))
        else:
            print(heartbeat_line(today=_today_local()))
    except LeadSplitError as exc:
        print(f"lead_split {args.cmd}：{exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

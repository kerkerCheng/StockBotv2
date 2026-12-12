"""engine_b/discovery_map.py — 發現地圖：來源人 × 層（Phase 9D Step 9D.2，2026-12-12）。

使用者 12-12：SNS 不算一手，但那裡的新 finding 是 alpha 來源，要用它決定挖哪裡；問「照它挖勝率會不會更高」——現況沒有任何量測答得出來。
這裡做那把尺的第一格：把**已經在帳上**的東西（lead registry、等待 registry、缺層帳、圖的節點建立日）導出成「來源人 × 層」的對照。

**純導出、可重建、不是新的 authority：** 只讀帳、不寫任何 registry；輸出是 dict（9D.3 物化成 state artifact）。
**不排名、不合成分數（G1）：** 沒有跨人或跨層的總分、名次、排序鍵；人照 handle 字母序、層照第一次指到的日子新到舊。
樣本不到 `MIN_SAMPLE` 筆不印比例與中位數（樣本不足時量到的是倖存者）。**不讀任何價格欄；不 gate、不濾任何線索。**

**一列＝一個來源人 × 一層。**
- 來源人＝線索 `source` 是 `x:<handle>` 的那個 handle（plan §0.1 第 3 點：只算 X 帳號）。
- 一層＝圖上節點（`engine_b.impact` 的節點名命中或讀圖結構角度命中——名字比對只此一家；樞紐實體帶來的連結照 `impact` 的規則只計數不展開），
  或缺層名（`refs.missing_layer_name`，鍵用 `engine_b.missing_layers.layer_key`）。

**開獎（封閉五值，一則線索一個）：**
- `confirmed`：兩條路之一成立——①線索自己追到一手（`trace_status=original_obtained`，或已入圖 `status=applied`）；
  ②它掛的等待之後被判觸及（判定紀錄的四個家：`judgment`、`judgments`、`wake_judgments`、T2 命中的 `poll.hits[].judged`——9D.1 實查，plan 寫三個）。
  兩條路都成立只算一次：取一手發布日早的那一條（讀不到日期的排後）。
- `waiting`：沒證實、還有等待醒著（`active`／`fired`）。
- `expired_unconfirmed`：沒證實、等待到期（`expired`）或等到約定日期被叫醒收掉（`woken_by.kind=date`）、沒有任何觸及。
- `closed_unconfirmed`：沒證實、等待因為別的原因收掉（線索到終局 `closed.kind=lead_closed` 等）——使用者 2026-12-12 定（plan §0.6）：
  和「到期未證實」分開印，不讓一格承載兩件事（L12）。
- `no_watch`：沒證實、也沒掛等待。
原文被一手反駁（`trace_status=contradicts`）不是開獎值，另計 `refuted`（不靜默，INV-3）。

**早於一手幾天＝一手文件發布日 − 貼文發布日。** 任一邊讀不到就是 `unknown`（計數、不估）；負數照實印成「晚於一手」。
一手發布日只從文件本身來：`refs.trace_original_date`、圖上 SourceDoc 的 `published_at`（`refs.source_doc` 或網址對到；
9D.4 起也經入圖包的文件清單對到——清單裡每一份同一天才用，日期不一是判斷、照 unknown）、判觸及那一則 lead 的 `published_at`。T2 命中只有模型說的 `claimed_published_at`——記成 `unknown`、另列（INV-6、L18；plan §0.6）。
**絕不拿 `first_seen`（登記日）或判定時間冒充發布日。**

用法：
    python -m engine_b.discovery_map build [--out <json>]     # 整份地圖（JSON）
    python -m engine_b.discovery_map show --person <handle>   # 一個人指過的層，一層一行
    python -m engine_b.discovery_map line                     # 心跳那一行
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from dataclasses import dataclass, replace
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SCHEMA = "discovery-map-v1"
OUTCOMES: tuple[str, ...] = ("confirmed", "waiting", "expired_unconfirmed", "closed_unconfirmed", "no_watch")
LAYER_KINDS: tuple[str, ...] = ("graph_node", "missing_layer")
#: 缺層的去向（讀缺層帳）：拆／不拆／不養（9D.5 才有）／已入圖／等你說（含重問）。
LAYER_FATES: tuple[str, ...] = ("split", "declined", "closed", "in_graph", "ask")
#: 他指的時候圖上有沒有這一層（9D.1 §4：節點 `admitted_at` 只在 2026-09-19 之後建的節點有）。
ON_GRAPH_THEN: tuple[str, ...] = ("yes", "no", "unknown")
#: `loader/load_to_neo4j.py` 開始寫 `admitted_at`（ON CREATE SET）的那一天；之前建的節點這一格刻意是 null。
ADMITTED_AT_SINCE = date(2026, 9, 19)
MIN_SAMPLE = 5
CONFIRMED_TRACE = frozenset({"original_obtained"})
REFUTED_TRACE = frozenset({"contradicts"})
UNGROUPED = "未分組"
_DECISION_FATE = {"拆": "split", "不拆": "declined", "不養": "closed"}
_OUTCOME_RANK = {name: i for i, name in enumerate(OUTCOMES)}

#: 畫面用的中文（9D.3）：跟著 artifact 走，前端不另存一份（L16）。鍵必須與上面三個封閉字彙相等（測試守）。
OUTCOME_LABELS: Mapping[str, str] = {"confirmed": "證實", "waiting": "還在等", "expired_unconfirmed": "到期未證實",
                                     "closed_unconfirmed": "收掉未證實", "no_watch": "沒掛等待"}
FATE_LABELS: Mapping[str, str] = {"split": "已拆", "declined": "不拆", "closed": "不養", "in_graph": "已入圖",
                                  "ask": "等你說"}
ON_GRAPH_LABELS: Mapping[str, str] = {"yes": "當時圖上有", "no": "當時圖上沒有", "unknown": "當時圖上有沒有：不知道"}

#: 兩個到期提醒（9D.3；INV-2：等待都要有到期）。日期與門檻住 `config/daily_routine.json` 的 `discovery_map`。
REMINDER_KEYS: tuple[str, ...] = ("claim_ledger_review", "stance_review")


@dataclass(frozen=True)
class LayerHits:
    """一則線索對到的層（由 `engine_b.impact` 算；測試可直接給）。"""
    nodes: tuple[str, ...] = ()
    hub_only: bool = False          # 只經樞紐實體碰到（計數、不展開）
    language_gap: bool = False      # 原文是中日韓字、一個節點名都沒對到


@dataclass
class Inputs:
    leads: Mapping[str, Mapping[str, Any]]
    watches: Sequence[Mapping[str, Any]]
    layers_of: Callable[[Mapping[str, Any]], LayerHits]
    decisions: Sequence[Mapping[str, Any]] = ()                       # 缺層帳的每一列（照寫入順序）
    node_names: Mapping[str, str] | None = None
    node_admitted: Mapping[str, str | None] | None = None              # 節點 id → admitted_at；None＝圖讀不到
    node_sectors: Mapping[str, Sequence[str]] | None = None            # 節點 id → 產業組
    dug_nodes: Mapping[str, Mapping[str, bool]] | None = None          # 節點 id → {"reading": bool, "narrative": bool}
    sourcedoc_by_id: Mapping[str, str | None] | None = None            # SourceDoc id → published_at
    sourcedoc_by_url: Mapping[str, str | None] | None = None           # 正規化網址 → published_at
    absences: Mapping[str, str] | None = None                          # 讀不到的上游 → 原因
    #: Research Action id → 它的 `document_manifest` 裡的 doc_id（9D.4 乾跑時量到：已入圖線索 192 則只能從這裡走到 SourceDoc）。
    ra_doc_ids: Mapping[str, Sequence[str]] | None = None
    #: 影子試用帳號的貼文（9D.4；`engine_b.source_scout` 每週拉到 `shadow_posts.jsonl`，**不在 lead registry 裡**）。
    #: 走同一套對照，輸出在 `shadow` 區，不混進正式帳號（plan §1 9D.4 第 5 點）。
    shadow_posts: Sequence[Mapping[str, Any]] = ()


# ---------------------------------------------------------------- 小工具


def _dt(raw: Any) -> datetime | None:
    if raw in (None, ""):
        return None
    text = str(raw).strip().replace("Z", "+00:00")
    for candidate in (text, text[:10]):
        try:
            moment = datetime.fromisoformat(candidate)
        except ValueError:
            continue
        return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)
    return None


def _day(raw: Any) -> str | None:
    moment = _dt(raw)
    return moment.date().isoformat() if moment else None


def norm_url(url: Any) -> str:
    text = str(url or "").strip().lower()
    for prefix in ("https://", "http://"):
        if text.startswith(prefix):
            text = text[len(prefix):]
    if text.startswith("www."):
        text = text[4:]
    return text.rstrip("/")


def x_handle(lead: Mapping[str, Any] | None) -> str | None:
    source = str((lead or {}).get("source") or "")
    if not source.startswith("x:"):
        return None
    return source[2:].strip().lower() or None


def _median(values: Sequence[int]) -> float | None:
    return float(statistics.median(values)) if len(values) >= MIN_SAMPLE else None


def _ratio(part: int, whole: int) -> float | None:
    return round(part / whole, 3) if whole >= MIN_SAMPLE else None


# ---------------------------------------------------------------- 判定紀錄的四個家


def touch_entries(watch: Mapping[str, Any]) -> list[tuple[str, Mapping[str, Any]]]:
    """判定紀錄（家, 紀錄）。四個家：語意判定 `judgment`／`judgments`、叫醒判定 `wake_judgments`、T2 命中 `poll.hits[].judged`。"""
    out: list[tuple[str, Mapping[str, Any]]] = [("judgments", j) for j in watch.get("judgments") or () if isinstance(j, Mapping)]
    out += [("wake_judgments", j) for j in watch.get("wake_judgments") or () if isinstance(j, Mapping)]
    if isinstance(watch.get("judgment"), Mapping):
        out.append(("judgment", watch["judgment"]))
    for hit in (watch.get("poll") or {}).get("hits") or ():
        judged = (hit or {}).get("judged")
        if isinstance(judged, Mapping):
            out.append(("poll_hits", {**judged, "url": hit.get("url"),
                                      "claimed_published_at": hit.get("claimed_published_at")}))
    return out


def _watch_state(watch: Mapping[str, Any]) -> str:
    """一條沒有觸及的等待 → waiting／expired_unconfirmed／closed_unconfirmed。"""
    status = watch.get("status")
    if status in ("active", "fired"):
        return "waiting"
    if status == "expired" or (watch.get("woken_by") or {}).get("kind") == "date":
        return "expired_unconfirmed"
    return "closed_unconfirmed"


# ---------------------------------------------------------------- 一則線索的開獎


def _route1_primary(refs: Mapping[str, Any], inputs: Inputs) -> tuple[str | None, str | None, str | None]:
    """(一手文件, 發布日, 日期從哪來)。只認文件本身的日期。"""
    doc = refs.get("source_doc") or refs.get("trace_original_url") or refs.get("primary_url")
    doc = str(doc) if doc else None
    if _dt(refs.get("trace_original_date")):
        return doc, _day(refs.get("trace_original_date")), "trace_original_date"
    by_id = inputs.sourcedoc_by_id or {}
    sid = str(refs.get("source_doc") or "")
    if sid and _dt(by_id.get(sid)):
        return doc, _day(by_id[sid]), "source_doc"
    by_url = inputs.sourcedoc_by_url or {}
    for key in ("trace_original_url", "primary_url"):
        url = norm_url(refs.get(key))
        if url and _dt(by_url.get(url)):
            return doc, _day(by_url[url]), "source_doc_url"
    # 經入圖包（Research Action）的文件清單走到 SourceDoc：**只在每一份都有日期、而且是同一天時**才用——
    # 一包裡有 2023 年報與 2026 新聞時，哪一份才是證實這一則的一手是判斷，不由程式挑（9D.4 乾跑：184 則走得到、89 則日期不一）
    # 日期從包裡的文件來，文件欄就指那一份（不是 refs 上那個圖裡沒有的網址——日期和文件要指得回同一處，L18；R2 F7）
    days, undated = research_action_days(refs, inputs)
    if len(days) == 1 and not undated:
        ids = (inputs.ra_doc_ids or {}).get(str(refs.get("research_action_id") or "")) or ()
        return sorted(ids)[0], next(iter(days)), "research_action"
    return doc, None, None


def research_action_days(refs: Mapping[str, Any], inputs: Inputs) -> tuple[set[str], int]:
    """(入圖包文件清單在圖上的發布日集合, 沒有日期的文件數)。沒有入圖包或清單是空的＝(空集合, 0)。"""
    by_id = inputs.sourcedoc_by_id or {}
    ids = (inputs.ra_doc_ids or {}).get(str(refs.get("research_action_id") or "")) or ()
    days = {day for day in (_day(by_id.get(i)) for i in ids) if day}
    return days, sum(1 for i in ids if not _dt(by_id.get(i)))


def lead_outcome(lead_id: str, lead: Mapping[str, Any], watches: Sequence[Mapping[str, Any]],
                 inputs: Inputs) -> dict[str, Any]:
    """一則線索的開獎（見模組說明）。每個欄位都帶得回原始紀錄（L18）。"""
    refs = lead.get("refs") or {}
    post = _dt(lead.get("published_at"))
    candidates: list[dict[str, Any]] = []
    trace = str(refs.get("trace_status") or "")
    if trace in CONFIRMED_TRACE or lead.get("status") == "applied":
        doc, primary, date_from = _route1_primary(refs, inputs)
        candidates.append({"route": "lead_traced" if trace in CONFIRMED_TRACE else "lead_admitted",
                           "doc": doc, "primary_published_at": primary, "date_from": date_from, "watch_id": None,
                           "home": None, "claimed_published_at": None})
    for watch in watches:
        for home, entry in touch_entries(watch):
            if entry.get("touches") != "yes":
                continue
            if home == "poll_hits":
                primary, date_from, doc = None, None, entry.get("url")
            else:
                judged = inputs.leads.get(str(entry.get("lead_id") or "")) or {}
                primary = _day(judged.get("published_at"))
                date_from = "judged_lead" if primary else None
                doc = entry.get("lead_id")
            candidates.append({"route": "watch_touched", "doc": doc, "primary_published_at": primary,
                               "date_from": date_from, "watch_id": watch.get("watch_id"), "home": home,
                               "claimed_published_at": entry.get("claimed_published_at") if home == "poll_hits" else None})
    watch_ids = sorted(str(w.get("watch_id")) for w in watches)
    base = {"lead_id": lead_id, "watch_ids": watch_ids, "refuted": trace in REFUTED_TRACE,
            "post_published_at": _day(lead.get("published_at"))}
    if candidates:
        chosen = min(candidates, key=lambda c: (c["primary_published_at"] is None, c["primary_published_at"] or "",
                                                c["route"] != "lead_traced", c["route"]))
        primary = _dt(chosen["primary_published_at"])
        days = (primary.date() - post.date()).days if primary and post else None
        return {**base, "outcome": "confirmed", **chosen, "days_early": days,
                "routes_available": sorted({c["route"] for c in candidates})}
    states = {_watch_state(w) for w in watches}
    for name in ("waiting", "expired_unconfirmed", "closed_unconfirmed"):
        if name in states:
            return {**base, "outcome": name}
    return {**base, "outcome": "no_watch"}


# ---------------------------------------------------------------- 缺層


def missing_layer_fates(leads: Mapping[str, Mapping[str, Any]], decisions: Sequence[Mapping[str, Any]]
                        ) -> dict[str, dict[str, Any]]:
    """缺層鍵 → {name, fate, ever_split, in_graph_lead, leads: [lead_id…]}。母體＝所有登記過缺層名的線索（不限還在停放的）。"""
    from engine_b.missing_layers import latest_by_key, layer_key, new_since

    named: dict[str, dict[str, Any]] = {}
    for lead_id, lead in leads.items():
        name = str((lead.get("refs") or {}).get("missing_layer_name") or "").strip()
        if not name:
            continue
        group = named.setdefault(layer_key(name), {"name": name, "leads": [], "first_seen": []})
        group["leads"].append(str(lead_id))
        group["first_seen"].append(lead.get("first_seen"))
    latest = latest_by_key(decisions)
    ever_split = {layer_key(r.get("name")) for r in decisions if r.get("decision") == "拆"}
    split_leads: dict[str, list[str]] = {}
    for row in decisions:
        if row.get("decision") == "拆":
            split_leads.setdefault(layer_key(row.get("name")), []).extend(str(x) for x in row.get("leads") or ())
    out: dict[str, dict[str, Any]] = {}
    for key, group in named.items():
        admitted = sorted(lid for lid in {*group["leads"], *split_leads.get(key, ())}
                          if (leads.get(lid) or {}).get("status") == "applied")
        decision = latest.get(key)
        if admitted:
            fate = "in_graph"
        elif decision and decision.get("decision") in ("不拆", "不養"):
            # 收起來的兩種：之後有新線索點名就回到「等你說」（9D.5：不養照不拆的規則重問）
            resting = _DECISION_FATE[decision["decision"]]
            fate = resting if new_since(decision, group["first_seen"]) == 0 else "ask"
        elif decision and decision.get("decision") in _DECISION_FATE:
            fate = _DECISION_FATE[decision["decision"]]
        else:
            fate = "ask"
        out[key] = {"name": group["name"], "fate": fate, "ever_split": key in ever_split,
                    "in_graph_lead": admitted[0] if admitted else None, "leads": sorted(group["leads"])}
    return out


def path_finders(leads: Mapping[str, Mapping[str, Any]], fates: Mapping[str, Mapping[str, Any]]
                 ) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    """(handle → {n, k, layers}, 每一層最早點名者)。「最早」照貼文發布日比；最早那一則不是 X 帳號，那一層不算進任何人。
    發布日讀不到的線索不參與比較（計數）；整層都讀不到就是「最早點名者未知」。"""
    per: dict[str, dict[str, Any]] = {}
    earliest: dict[str, Any] = {}
    for key, fate in fates.items():
        dated = [(d, lid) for lid in fate["leads"] if (d := _dt((leads.get(lid) or {}).get("published_at")))]
        undated = len(fate["leads"]) - len(dated)
        if not dated:
            earliest[key] = {"name": fate["name"], "fate": fate["fate"], "first_pointer": None,
                             "undated_leads": undated, "leads": len(fate["leads"])}
            continue
        moment, lid = min(dated)
        lead = leads.get(lid) or {}
        handle = x_handle(lead)
        earliest[key] = {"name": fate["name"], "fate": fate["fate"], "leads": len(fate["leads"]), "undated_leads": undated,
                         "first_pointer": {"lead_id": lid, "source": lead.get("source"), "handle": handle,
                                           "published_at": moment.date().isoformat()}}
        if handle:
            slot = per.setdefault(handle, {"n": 0, "k": 0, "layers": []})
            slot["n"] += 1
            hit = bool(fate["ever_split"] or fate["fate"] == "in_graph")
            slot["k"] += hit
            slot["layers"].append({"key": key, "name": fate["name"], "fate": fate["fate"], "counted": hit})
    return per, earliest


# ---------------------------------------------------------------- 主體


def _on_graph_then(node: str, first_pointed: datetime | None, admitted: Mapping[str, str | None] | None) -> str:
    if admitted is None or first_pointed is None or node not in admitted:
        return "unknown"
    raw = admitted[node]
    if raw is None:   # 2026-09-19 之前就在圖上
        return "yes" if first_pointed.date() >= ADMITTED_AT_SINCE else "unknown"
    moment = _dt(raw)
    if moment is None:
        return "unknown"
    return "yes" if moment <= first_pointed else "no"


def build(inputs: Inputs, *, generated_at: str | None = None) -> dict[str, Any]:
    """整份地圖。純函式：只讀 `inputs`、不寫任何東西、輸出固定順序（人照 handle、層照第一次指到新到舊）。"""
    from engine_b.missing_layers import layer_key

    watches_by_lead: dict[str, list[Mapping[str, Any]]] = {}
    for watch in inputs.watches:
        wake = str(watch.get("wake_lead") or "")
        if wake:
            watches_by_lead.setdefault(wake, []).append(watch)
    fates = missing_layer_fates(inputs.leads, inputs.decisions)
    finders, earliest = path_finders(inputs.leads, fates)

    people: dict[str, dict[str, Any]] = {}
    rows: dict[tuple[str, str, str], dict[str, Any]] = {}
    layer_count: dict[str, int] = {}     # 一則線索對到幾層：一則點了九層的貼文被證實，九列都會是 confirmed——照實標出來
    for lead_id in sorted(inputs.leads):
        lead = inputs.leads[lead_id]
        handle = x_handle(lead)
        if not handle:
            continue
        person = people.setdefault(handle, {
            "handle": handle, "posts": 0, "posts_no_go": 0, "posts_date_unknown": 0, "posts_no_layer": 0,
            "language_gap_no_layer": 0, "hub_only": 0, "refuted": 0, "watches_linked": 0, "watches_touched": 0,
            "outcomes_leads": {name: 0 for name in OUTCOMES}, "days_known": [], "days_unknown_confirmed": 0,
            "claimed_date_only": 0, "lead_outcomes": {}})
        post = _dt(lead.get("published_at"))
        person["posts"] += 1
        person["posts_no_go"] += lead.get("status") == "triaged_no_go"
        person["posts_date_unknown"] += post is None
        watches = watches_by_lead.get(str(lead_id), [])
        person["watches_linked"] += len(watches)
        person["watches_touched"] += sum(any(e.get("touches") == "yes" for _h, e in touch_entries(w)) for w in watches)
        result = lead_outcome(str(lead_id), lead, watches, inputs)
        person["lead_outcomes"][str(lead_id)] = result
        person["outcomes_leads"][result["outcome"]] += 1
        person["refuted"] += bool(result["refuted"])
        if result["outcome"] == "confirmed":
            if result.get("days_early") is not None:
                person["days_known"].append(result["days_early"])
            else:
                person["days_unknown_confirmed"] += 1
            person["claimed_date_only"] += bool(result.get("claimed_published_at"))
        hits = inputs.layers_of({**lead, "lead_id": lead_id})
        layers = [("graph_node", node) for node in sorted(set(hits.nodes))]
        missing = str((lead.get("refs") or {}).get("missing_layer_name") or "").strip()
        if missing:
            layers.append(("missing_layer", layer_key(missing)))
        person["hub_only"] += bool(hits.hub_only)
        layer_count[str(lead_id)] = len(layers)
        if not layers:
            person["posts_no_layer"] += 1
            person["language_gap_no_layer"] += bool(hits.language_gap)
            continue
        for kind, key in layers:
            row = rows.setdefault((handle, kind, key), {"handle": handle, "kind": kind, "layer": key, "lead_ids": [],
                                                        "posts_no_go": 0, "_dates": [], "posts_date_unknown": 0})
            row["lead_ids"].append(str(lead_id))
            row["posts_no_go"] += lead.get("status") == "triaged_no_go"
            if post is None:
                row["posts_date_unknown"] += 1
            else:
                row["_dates"].append(post)

    out_rows = []
    for (handle, kind, key), row in rows.items():
        dates = sorted(row.pop("_dates"))
        first = dates[0] if dates else None
        outcomes = [people[handle]["lead_outcomes"][lid] for lid in row["lead_ids"]]
        best = min(outcomes, key=lambda r: _OUTCOME_RANK[r["outcome"]])
        confirmed = sorted((r for r in outcomes if r["outcome"] == "confirmed"),
                           key=lambda r: (r["post_published_at"] is None, r["post_published_at"] or ""))
        row.update({
            "name": ((inputs.node_names or {}).get(key) if kind == "graph_node" else fates.get(key, {}).get("name")) or key,
            "posts": len(row["lead_ids"]),
            "first_pointed": first.date().isoformat() if first else None,
            "last_pointed": dates[-1].date().isoformat() if dates else None,
            "outcome": best["outcome"],
            "outcome_counts": {name: sum(r["outcome"] == name for r in outcomes) for name in OUTCOMES},
            "confirmed_by": ({**{k: confirmed[0].get(k) for k in ("lead_id", "route", "home", "doc", "watch_id",
                                                                  "primary_published_at", "date_from", "days_early",
                                                                  "claimed_published_at")},
                              "post_layers": layer_count.get(confirmed[0]["lead_id"], 0)} if confirmed else None),
            # 至少一則被證實的貼文只點了這一層（沒有它，證實可能只是同一則多層貼文順帶的）
            "confirmed_specific": any(layer_count.get(r["lead_id"], 0) == 1 for r in confirmed),
            "watch_ids": sorted({w for r in outcomes for w in r["watch_ids"]}),
            "refuted": sum(bool(r["refuted"]) for r in outcomes),
        })
        if kind == "graph_node":
            dug = (inputs.dug_nodes or {}).get(key) or {}
            row["on_graph_then"] = _on_graph_then(key, first, inputs.node_admitted)
            row["fate"] = None
            row["dug"] = {"reading": bool(dug.get("reading")), "narrative": bool(dug.get("narrative"))}
            row["sectors"] = sorted((inputs.node_sectors or {}).get(key) or ()) or [UNGROUPED]
        else:
            fate = fates.get(key) or {}
            row["on_graph_then"] = "no"
            row["fate"] = fate.get("fate", "ask")
            row["dug"] = None
            parents = {str((inputs.leads.get(lid, {}).get("refs") or {}).get("missing_layer_parent") or "")
                       for lid in fate.get("leads") or ()} - {""}
            sectors = {s for p in parents for s in (inputs.node_sectors or {}).get(p) or ()}
            row["sectors"] = sorted(sectors) or [UNGROUPED]
        row["lead_ids"] = sorted(row["lead_ids"])
        out_rows.append(row)
    out_rows.sort(key=lambda r: (r["handle"], r["first_pointed"] is None, _neg_day(r["first_pointed"]), r["kind"], r["layer"]))

    summaries = []
    for handle in sorted(people):
        p = people[handle]
        mine = [r for r in out_rows if r["handle"] == handle]
        finder = finders.get(handle) or {"n": 0, "k": 0, "layers": []}
        days = sorted(p["days_known"])
        summaries.append({
            "handle": handle, "posts": p["posts"], "posts_no_go": p["posts_no_go"],
            "pass_triage_ratio": _ratio(p["posts"] - p["posts_no_go"], p["posts"]),
            "posts_date_unknown": p["posts_date_unknown"], "posts_no_layer": p["posts_no_layer"],
            "language_gap_no_layer": p["language_gap_no_layer"], "hub_only": p["hub_only"],
            "layers": len(mine), "layers_missing": sum(r["kind"] == "missing_layer" for r in mine),
            "layers_not_on_graph_then": sum(r["kind"] == "graph_node" and r["on_graph_then"] == "no" for r in mine),
            # 「指過幾層（其中圖上沒有的）」那一格：缺層＋指的時候圖上還沒有的節點（畫面不做加法）
            "layers_not_on_graph": sum(r["kind"] == "missing_layer" or r["on_graph_then"] == "no" for r in mine),
            "outcomes_leads": p["outcomes_leads"],
            "outcomes_rows": {name: sum(r["outcome"] == name for r in mine) for name in OUTCOMES},
            "confirmed_rows_specific": sum(r["outcome"] == "confirmed" and r["confirmed_specific"] for r in mine),
            "watches_linked": p["watches_linked"], "watches_touched": p["watches_touched"], "refuted": p["refuted"],
            "days_early": {"known": len(days), "unknown": p["days_unknown_confirmed"],
                           "claimed_date_only": p["claimed_date_only"], "median": _median(days),
                           "insufficient": len(days) < MIN_SAMPLE, "earlier_than_primary": sum(d > 0 for d in days),
                           "later_than_primary": sum(d < 0 for d in days)},
            "path_finder": {"n": finder["n"], "k": finder["k"], "ratio": _ratio(finder["k"], finder["n"]),
                            "layers": finder["layers"]},
        })

    missing_out = [{"key": key, **value} for key, value in sorted(earliest.items(), key=lambda kv: kv[1]["name"])]
    totals = {name: sum(s["outcomes_rows"][name] for s in summaries) for name in OUTCOMES}
    # 每個領域被證實的線索有幾則（一則線索只算一次，不照它對到幾層灌水）——站隊與溫度計那個到期提醒讀它（9D.3）
    sector_leads: dict[str, set[str]] = {}
    for row in out_rows:
        outcomes = people[row["handle"]]["lead_outcomes"]
        for lead_id in row["lead_ids"]:
            if outcomes[lead_id]["outcome"] == "confirmed":
                for sector in row["sectors"]:
                    sector_leads.setdefault(sector, set()).add(lead_id)
    return {
        "schema": SCHEMA, "generated_at": generated_at,
        "people": summaries, "rows": out_rows, "missing_layers": missing_out,
        "counts": {"people": len(summaries), "rows": len(out_rows),
                   "layers": len({(r["kind"], r["layer"]) for r in out_rows}),
                   "layers_not_on_graph": len({(r["kind"], r["layer"]) for r in out_rows
                                               if r["kind"] == "missing_layer" or r["on_graph_then"] == "no"}),
                   "outcomes_rows": totals,
                   "watches_linked": sum(s["watches_linked"] for s in summaries),
                   "watches_touched": sum(s["watches_touched"] for s in summaries),
                   "posts_no_layer": sum(s["posts_no_layer"] for s in summaries),
                   "language_gap_no_layer": sum(s["language_gap_no_layer"] for s in summaries),
                   "missing_layers_first_pointer_unknown": sum(1 for m in missing_out if m["first_pointer"] is None),
                   "missing_layers_first_pointer_not_x": sum(1 for m in missing_out if m["first_pointer"]
                                                             and not m["first_pointer"]["handle"]),
                   "confirmed_leads_by_sector": {s: len(v) for s, v in sorted(sector_leads.items())}},
        "labels": {"outcomes": dict(OUTCOME_LABELS), "fates": dict(FATE_LABELS), "on_graph_then": dict(ON_GRAPH_LABELS)},
        "absences": dict(inputs.absences or {}),
        "shadow": shadow_area(inputs, generated_at=generated_at),
    }


def shadow_leads(posts: Iterable[Mapping[str, Any]]) -> tuple[dict[str, dict[str, Any]], int]:
    """影子貼文 → 只活在這一次導出裡的假線索（鍵 `shadow:<handle>:<post_id>`，同一則抓兩次只算一次）。
    (假線索, 讀不懂的列數)。`status="shadow"`：不是 lead registry 的任何狀態，開獎一律走不到 confirmed（它沒有等待、沒有追源）。"""
    out: dict[str, dict[str, Any]] = {}
    bad = 0
    for post in posts:
        handle = str(post.get("handle") or "").lstrip("@").strip().lower()
        post_id = str(post.get("post_id") or "").strip()
        if not handle or not post_id:
            bad += 1
            continue
        text = str(post.get("text") or "")
        out[f"shadow:{handle}:{post_id}"] = {"source": f"x:{handle}", "title": text[:160], "raw_text": text,
                                             "published_at": post.get("published_at"), "status": "shadow",
                                             "entities": {"company_ids": []}, "refs": {}}
    return out, bad


def shadow_area(inputs: Inputs, *, generated_at: str | None = None) -> dict[str, Any]:
    """影子試用那一區：同一套對照、另一份輸出。沒有影子貼文就是空區（畫面整區不印）。"""
    if not inputs.shadow_posts:
        return {"people": [], "rows": [], "posts": 0, "posts_unreadable": 0}
    pseudo, bad = shadow_leads(inputs.shadow_posts)
    sub = build(replace(inputs, leads=pseudo, watches=(), decisions=(), shadow_posts=()), generated_at=generated_at)
    return {"people": sub["people"], "rows": sub["rows"], "posts": len(pseudo), "posts_unreadable": bad}


def _neg_day(day: str | None) -> int:
    """新到舊用的鍵（日期轉成負的序數）；沒有日期的另由前一格排到最後。"""
    return -date.fromisoformat(day).toordinal() if day else 0


def line(payload: Mapping[str, Any]) -> str:
    """心跳那一行（9D.3 接）。"""
    c = payload.get("counts") or {}
    o = c.get("outcomes_rows") or {}
    return (f"發現地圖：{c.get('people', 0)} 人｜指過 {c.get('layers', 0)} 層（圖上沒有 {c.get('layers_not_on_graph', 0)}）｜"
            f"開獎：證實 {o.get('confirmed', 0)}、到期未證實 {o.get('expired_unconfirmed', 0)}、"
            f"收掉未證實 {o.get('closed_unconfirmed', 0)}、還在等 {o.get('waiting', 0)}")


def reminders(payload: Mapping[str, Any], settings: Mapping[str, Any], *, today: date) -> list[str]:
    """心跳那一行帶的兩個到期提醒（plan §1 9D.3 第 4 點；INV-2）。`settings`＝`engine_b.routine_config.load_discovery_map()`。

    1. 到 `claim_ledger_review_on` 起：「發現地圖滿兩個月，等你看要不要另開主張帳」。
    2. 任一領域被證實的線索滿 `stance_min_confirmed` 則、或到 `stance_review_on`（先到的那個）起：「站隊與溫度計等你看要不要開」。
       「未分組」不是領域，不算。領域照名字的固定順序列，不照則數排。
    使用者回答之後在設定的 `answered` 填日期，那一個就不再印（否則它恆亮，L14-4）。"""
    answered = settings.get("answered") or {}
    out: list[str] = []
    if not answered.get("claim_ledger_review") and today >= settings["claim_ledger_review_on"]:
        out.append("發現地圖滿兩個月，等你看要不要另開主張帳")
    if not answered.get("stance_review"):
        by_sector = ((payload.get("counts") or {}).get("confirmed_leads_by_sector") or {})
        floor = int(settings["stance_min_confirmed"])
        hit = [f"{sector} {n} 則" for sector, n in by_sector.items() if sector != UNGROUPED and n >= floor]
        if hit:
            # 單位寫「線索」：同一行前面的「開獎：證實 N」數的是人 × 層，這裡數的是線索，兩個數不能共用一個字（L12）
            out.append(f"站隊與溫度計等你看要不要開（被證實的線索滿 {floor} 則的領域：{'、'.join(hit)}）")
        elif today >= settings["stance_review_on"]:
            out.append(f"站隊與溫度計等你看要不要開（{settings['stance_review_on'].isoformat()} 到了）")
    return out


def hits_from_impact(row: Mapping[str, Any]) -> LayerHits:
    """`engine_b.impact.impact` 的一列 → 這則線索指到的層：節點名命中 ∪ 讀圖結構角度命中（`readings` 只由非樞紐實體與節點名產生）；
    樞紐實體帶來的連結只記「有」（`hub_only_counts`），不展開成層（plan §3 第 5 條：大買家會讓每個人都指過幾十層）。"""
    nodes = set(row.get("nodes_named") or ()) | set((row.get("readings") or {}).keys())
    hub = row.get("hub_only_counts") or {}
    return LayerHits(nodes=tuple(sorted(nodes)), hub_only=bool(row.get("hub_entities") and any(hub.values())),
                     language_gap=bool(row.get("language_gap")))


# ---------------------------------------------------------------- 載入（不純；測試不走這裡）


def _node_sectors(table: Mapping[str, Any]) -> dict[str, list[str]]:
    """節點 → 產業組：結構表每一列的需求鏈（`chain`）往上走得到的錨，對 `config/sector_anchors.json`（錨→產業的 SSOT）。"""
    from engine_b.decompose_proposals import load_known_anchors

    anchor_sector = load_known_anchors()
    out: dict[str, set[str]] = {}
    for row in table.get("rows") or ():
        sector = anchor_sector.get(str(row.get("demand_anchor") or ""))
        if not sector:
            continue
        chain = row.get("chain") or []
        if isinstance(chain, str):
            continue
        for node in [*chain, row.get("bottleneck")]:
            if node:
                out.setdefault(str(node), set()).add(sector)
    return {k: sorted(v) for k, v in out.items()}


def _graph_reads() -> tuple[dict[str, str | None], dict[str, str | None], dict[str, str | None]]:
    """(節點 admitted_at, SourceDoc id → published_at, 正規化網址 → published_at)。唯讀 transaction。"""
    from neo4j import READ_ACCESS

    from query.structure import _graph_driver

    driver = _graph_driver()
    try:
        with driver.session(default_access_mode=READ_ACCESS) as session:
            admitted = {str(r["id"]): r["admitted_at"] for r in session.run(
                "MATCH (n:Entity) WHERE n.id IS NOT NULL AND NOT n:Claim RETURN n.id AS id, n.admitted_at AS admitted_at")}
            docs = session.run("MATCH (d:SourceDoc) WHERE d.id IS NOT NULL "
                               "RETURN d.id AS id, d.url AS url, d.published_at AS published_at").data()
    finally:
        driver.close()
    by_id = {str(d["id"]): d["published_at"] for d in docs}
    by_url: dict[str, str | None] = {}
    for d in docs:
        if d.get("url"):
            by_url.setdefault(norm_url(d["url"]), d["published_at"])
    return admitted, by_id, by_url


def load_inputs() -> Inputs:
    """真帳（唯讀）。讀不到的上游進 `absences`，對應欄位照實印 unknown，不當成沒有（INV-3）。"""
    from engine_b import event_watch as ew
    from engine_b import impact as impact_mod
    from engine_b import leads as leads_mod
    from engine_b import missing_layers as ml

    absences: dict[str, str] = {}
    leads = leads_mod.load().get("leads") or {}
    watches = ew.load_watches().get("watches") or []
    decisions, problems = ml.load()
    if problems:
        absences["missing_layer_decisions"] = f"缺層帳有 {len(problems)} 行讀不懂（照讀得懂的算）"
    ctx = impact_mod.load_context()

    def layers_of(lead: Mapping[str, Any]) -> LayerHits:
        return hits_from_impact(impact_mod.impact(lead, ctx))

    dug: dict[str, dict[str, bool]] = {}
    for node in ctx.readings:
        dug.setdefault(str(node), {"reading": False, "narrative": False})["reading"] = True
    for brief in ctx.briefs:
        for ride in brief.rides or ():
            dug.setdefault(str(ride.node), {"reading": False, "narrative": False})["narrative"] = True
    try:
        table = json.loads(impact_mod.STRUCTURE_TABLE.read_text(encoding="utf-8"))
        sectors = _node_sectors(table)
    except (OSError, ValueError) as exc:
        sectors = {}
        absences["structure_table"] = f"結構表讀不到，領域全歸未分組：{type(exc).__name__}"
    try:
        admitted, by_id, by_url = _graph_reads()
    except (Exception, SystemExit) as exc:  # noqa: BLE001 — 圖讀不到照實寫
        admitted, by_id, by_url = None, {}, {}
        absences["graph"] = f"圖讀不到，「當時圖上有沒有」與 SourceDoc 日期都是 unknown：{type(exc).__name__}"
    from intake.actions import read_action

    ra_doc_ids: dict[str, list[str]] = {}
    ra_bad = 0
    for lead in leads.values():
        refs = lead.get("refs") or {}
        action_id = str(refs.get("research_action_id") or "")
        if not action_id or action_id in ra_doc_ids:
            continue
        if lead.get("status") != "applied" and str(refs.get("trace_status") or "") not in CONFIRMED_TRACE:
            continue                                  # 只有走得到 confirmed 的那一條路才需要一手日期
        try:
            manifest = read_action(action_id).get("document_manifest") or ()
        except (OSError, ValueError):
            ra_bad += 1
            continue
        ra_doc_ids[action_id] = sorted({str(d.get("doc_id")) for d in manifest if isinstance(d, Mapping) and d.get("doc_id")})
    if ra_bad:
        absences["research_actions"] = f"{ra_bad} 份入圖包讀不到（那幾則的一手日期照 unknown）"
    from engine_b.source_scout import read_shadow_posts

    shadow, shadow_bad = read_shadow_posts()
    if shadow_bad:
        absences["shadow_posts"] = f"影子貼文有 {shadow_bad} 行讀不懂（照讀得懂的算）"
    return Inputs(leads=leads, watches=watches, layers_of=layers_of, decisions=decisions, node_names=ctx.node_names,
                  node_admitted=admitted, node_sectors=sectors, dug_nodes=dug, sourcedoc_by_id=by_id,
                  sourcedoc_by_url=by_url, absences=absences, shadow_posts=shadow, ra_doc_ids=ra_doc_ids)


def _show(payload: Mapping[str, Any], handle: str) -> list[str]:
    handle = handle.lstrip("@").lower()
    person = next((p for p in payload.get("people") or () if p["handle"] == handle), None)
    if person is None:
        return [f"地圖上沒有 {handle}（只算 lead registry 裡 source=x:<handle> 的線索）"]
    d = person["days_early"]
    pf = person["path_finder"]
    out = [f"{handle}｜貼文 {person['posts']}（triage 沒過 {person['posts_no_go']}）｜指過 {person['layers']} 層"
           f"（缺層 {person['layers_missing']}、指的時候圖上還沒有 {person['layers_not_on_graph_then']}）",
           "開獎（每則線索）：" + "、".join(f"{k} {v}" for k, v in person["outcomes_leads"].items())
           + f"｜被一手反駁 {person['refuted']}",
           f"開獎（每一層）：證實 {person['outcomes_rows']['confirmed']}（其中至少一則只點這一層 {person['confirmed_rows_specific']}）",
           f"早於一手：已知 {d['known']}（早 {d['earlier_than_primary']}、晚 {d['later_than_primary']}）、未知 {d['unknown']}"
           f"（其中只有模型說的日期 {d['claimed_date_only']}）｜中位數 " + ("樣本不足" if d["insufficient"] else f"{d['median']:g} 天"),
           f"Path Finder：最早點名缺層 {pf['n']}、後來拆了或入圖 {pf['k']}",
           f"沒對到任何層 {person['posts_no_layer']}（其中中日韓字對不到 {person['language_gap_no_layer']}）｜只經樞紐實體 {person['hub_only']}"]
    for row in payload.get("rows") or ():
        if row["handle"] != handle:
            continue
        where = (f"缺層·{row['fate']}" if row["kind"] == "missing_layer" else f"當時圖上 {row['on_graph_then']}")
        dug = row.get("dug") or {}
        dug_s = "／".join(x for x, ok in (("讀圖", dug.get("reading")), ("敘事", dug.get("narrative"))) if ok) or "—"
        conf = row.get("confirmed_by") or {}
        early = conf.get("days_early")
        out.append(f"  {row['first_pointed'] or '日期未知'}｜{row['name']}｜{row['posts']} 則｜{where}｜開獎 {row['outcome']}"
                   + (f"（{'早' if early > 0 else '晚'} {abs(early)} 天）" if early not in (None, 0) else "")
                   + f"｜挖了：{dug_s}")
    return out


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    one = sub.add_parser("build", help="整份地圖（JSON）")
    one.add_argument("--out", default=None, help="寫到這個檔（不給就印出）")
    show = sub.add_parser("show", help="一個人指過的層")
    show.add_argument("--person", required=True)
    sub.add_parser("line", help="心跳那一行")
    args = parser.parse_args(argv)
    payload = build(load_inputs(), generated_at=datetime.now(timezone.utc).isoformat())
    if args.command == "build":
        text = json.dumps(payload, ensure_ascii=False, indent=1)
        if args.out:
            Path(args.out).write_text(text, encoding="utf-8")
        else:
            print(text)
    elif args.command == "show":
        print("\n".join(_show(payload, args.person)))
    else:
        print(line(payload))
    for key, why in (payload.get("absences") or {}).items():
        print(f"⚠ {key}：{why}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

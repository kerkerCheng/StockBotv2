"""decompose 提案自動鑄號（研究閉環 P∥；2026-09-09 使用者定案「分散度優先於主線」）。

## 這一層做什麼、不做什麼

`system-decompose` 是系統裡唯一能長出「圖裡根本沒這個節點」的機制，但選題今天全靠使用者想起來。
本模組把**提案**變成機械流程，**核准仍逐題**（decompose 選題不在常規授權清單，見
`config/standing_authorization.json` 的 never／`AGENTS.md`「常規授權類別」）：

- **提名**（系統名、需求錨、為什麼是新錨、哪條 lead 點名）由 research-drain／題材掃描／使用者貼入的 lead
  產生——那是語意工作，LLM 可以解析與提議；本模組只驗兩件機械的事，然後鑄一個 `manual` 型 pq2 編號。
- **廣度判準是機械的**：需求錨不在 `config/sector_anchors.json` 既有各組、**且**頂層節點不在圖裡
  （用 graph_walk state artifact 的節點清單當圖的快照，不連 Neo4j）。兩者都不成立就是深度題，
  該走走圖（`query.graph_walk`），不鑄 decompose 提案。
- **防噪音**（「建議只由 pool ground truth 導出」）：同時 open 的提案 ≤ `MAX_OPEN`；使用者 `drop`
  過的系統，除非有**新的** lead 點名，否則不重生。

`go` 只授權跑 `system-decompose`（研究地圖，不入圖、不 onboard、不提高 tier）。

## 第二條路：舊錨底下、圖上還沒有的子層（Phase 9D Step 9D.5，2026-12-12）

`breadth_check` 只放行全新需求錨、舊錨一律推給走圖——但圖上沒有節點時走圖也走不到。`layer_loop`（`todo sync` 最後一步）補這條路：
停放線索點名的缺層（`engine_b.missing_layers`）**過了門檻**（`missing_layers.gate`）、處境是等你說或重問、而且不在圖的節點快照裡，
才鑄一個 `manual` 型 pq2（ref `decompose:layer_<鍵的雜湊>`；與第一條路共用 `MAX_OPEN` 與 `dropped_before`；冪等）。
同一步也收兩個尾巴：已 resolve 的拆層提案——`drop` 追加「不拆」、`go` 不代做研究（研究 session 的事），只數「go 了帳上還沒記拆」；
「拆」而研究題全到終局（沒有入圖或備包）的追加「不養」。**程式不在使用者 `go` 之前登記研究題、不動圖。**

用法：
    python -m engine_b.decompose_proposals layers        # 唯讀預覽：每一層會怎樣（不鑄、不記）
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import re
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
SECTOR_ANCHORS_PATH = ROOT / "config" / "sector_anchors.json"
NODE_LABELS_ZH = ROOT / "config" / "node_labels_zh.json"
REF_PREFIX = "decompose:"
MAX_OPEN = 2
SOURCE = "decompose_proposal"
#: 第二條路（9D.5）：舊錨底下、圖上還沒有的子層。
LAYER_REF_PREFIX = REF_PREFIX + "layer_"
LAYER_SOURCE = "missing_layer_proposal"
#: 提案裡最多列幾則點名線索（其餘只報則數；lead id 一定都在，`dropped_before` 靠它判新線索）。
HINT_LEADS_SHOWN = 5
#: 最早點名者的紀錄少於這個數只列件數、註明樣本不足（發現地圖同一條：樣本不足 5 不印比例）。
MIN_RECORD_SAMPLE = 5


class DecomposeProposalError(ValueError):
    """提案被機械判準擋下（不是新錨、已 drop 過、open 已滿）。"""


def slugify(system: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", system.strip().lower()).strip("_")
    if not slug:
        raise DecomposeProposalError("系統名稱不能為空")
    return slug[:60]


# ---------------------------------------------------------------------------
# 廣度判準（機械）
# ---------------------------------------------------------------------------

def load_known_anchors(path: Path | None = None) -> dict[str, str]:
    """需求錨 id → 產業組名（`config/sector_anchors.json` 是唯一 SSOT）。"""
    payload = json.loads((path or SECTOR_ANCHORS_PATH).read_text(encoding="utf-8"))
    out: dict[str, str] = {}
    for sector, anchors in (payload.get("sectors") or {}).items():
        for anchor in anchors or ():
            out[str(anchor)] = str(sector)
    return out


def graph_nodes_from_walk(payload: Mapping[str, Any]) -> frozenset[str]:
    """`graph_walk` state artifact 的 `graph_nodes`（圖上全部節點 id）。

    ⚠ 2026-09-26（Phase 2 Step 2.6）取代 `graph_nodes_from_coverage`：coverage kind 退役。原本從 coverage 的
    四個桶收節點，**漏掉 `product_noise`（prod: 前綴的 0 家節點）與所有 co:**——走圖 artifact 直接帶圖上全部節點 id。
    欄位缺席就丟例外（呼叫端當成「圖快照讀不到」），不回空集合——空集合會讓「錨已在圖裡」永遠答否。
    """
    nodes = payload["graph_nodes"]
    return frozenset(str(n) for n in nodes if n)


@dataclass(frozen=True)
class BreadthCheck:
    adds_breadth: bool
    anchor_known_in_sector: str | None
    node_in_graph: bool | None       # None＝圖快照讀不到
    reason: str


def breadth_check(anchor: str, *, known_anchors: Mapping[str, str],
                  graph_nodes: frozenset[str] | None) -> BreadthCheck:
    sector = known_anchors.get(anchor)
    in_graph = None if graph_nodes is None else (anchor in graph_nodes)
    if sector is not None:
        return BreadthCheck(False, sector, in_graph,
                            f"需求錨 {anchor} 已屬產業組「{sector}」——這是深度題，走走圖（query.graph_walk），不是新錨")
    if in_graph:
        return BreadthCheck(False, None, True,
                            f"頂層節點 {anchor} 已在圖裡（走圖快照）——請改 decompose 一台以它為錨的實體，或走走圖（query.graph_walk）")
    note = "（圖快照讀不到，只驗了產業組）" if in_graph is None else ""
    return BreadthCheck(True, None, in_graph, f"需求錨 {anchor} 不在任何產業組、不在圖裡——是新錨{note}")


# ---------------------------------------------------------------------------
# pool ground truth：open 幾個、drop 過沒有
# ---------------------------------------------------------------------------

def open_proposals(pool: Mapping[str, Any]) -> list[dict[str, Any]]:
    return [it for it in pool.get("items", ())
            if it.get("type") == "manual" and str(it.get("ref_id", "")).startswith(REF_PREFIX)
            and not it.get("resolved_at")]


def dropped_before(pool: Mapping[str, Any], slug: str) -> dict[str, Any] | None:
    ref = REF_PREFIX + slug
    hits = [it for it in pool.get("items", ())
            if it.get("ref_id") == ref and it.get("resolved_at") and it.get("resolution") == "drop"]
    return hits[-1] if hits else None


def _lead_ids_in(item: Mapping[str, Any]) -> set[str]:
    return set(re.findall(r"lead_[0-9a-f]{8,}", str(item.get("hint") or "")))


def build_hint(*, system: str, anchor: str, why_new_anchor: str, lead_ids: Sequence[str],
               layers_estimate: int | None, check: BreadthCheck) -> str:
    leads_text = "、".join(lead_ids) if lead_ids else "（無 lead；由題材掃描／使用者提名）"
    layers = f"預估拆出 {layers_estimate} 層" if layers_estimate else "層數未估"
    return (
        f"decompose 提案（自動鑄號，核准逐題）｜系統：{system}｜需求錨：{anchor}｜為什麼是新錨：{why_new_anchor}"
        f"｜廣度判準：{check.reason}｜點名來源：{leads_text}｜{layers}"
        "｜go＝跑 skills/system-decompose 產出研究地圖（選題理由＝本提案），不含入圖、不含 onboard、不含提高 evidence tier、不含 live"
        "｜drop＝本系統不再重提，除非新 lead 再點名"
    )


def propose(
    pool: dict[str, Any],
    *,
    system: str,
    anchor: str,
    why_new_anchor: str,
    lead_ids: Iterable[str] = (),
    layers_estimate: int | None = None,
    known_anchors: Mapping[str, str] | None = None,
    graph_nodes: frozenset[str] | None = None,
    at: str | None = None,
) -> dict[str, Any]:
    """通過三道機械判準後鑄一個 `manual` 型 pq2 編號；任何一道不過就 raise，不鑄。"""
    from engine_b import todo

    slug = slugify(system)
    lead_ids = [str(x) for x in lead_ids if str(x).strip()]
    if not why_new_anchor.strip():
        raise DecomposeProposalError("必須寫『為什麼是新錨』——選題理由要留在輸出裡（system-decompose 的誠實限制）")
    check = breadth_check(anchor, known_anchors=known_anchors if known_anchors is not None else load_known_anchors(),
                          graph_nodes=graph_nodes)
    if not check.adds_breadth:
        raise DecomposeProposalError(check.reason)
    prior = dropped_before(pool, slug)
    if prior is not None:
        new_leads = set(lead_ids) - _lead_ids_in(prior)
        if not new_leads:
            raise DecomposeProposalError(
                f"系統「{system}」使用者已 drop（[{prior.get('n')}]），且沒有新的 lead 點名——不重生（pool ground truth）")
    opened = open_proposals(pool)
    if any(it.get("ref_id") == REF_PREFIX + slug for it in opened):
        return next(it for it in opened if it.get("ref_id") == REF_PREFIX + slug)     # 冪等：同題已 open
    if len(opened) >= MAX_OPEN:
        raise DecomposeProposalError(
            f"同時 open 的 decompose 提案已達 {MAX_OPEN}（{[it.get('n') for it in opened]}）——先讓使用者決定那幾題")
    hint = build_hint(system=system, anchor=anchor, why_new_anchor=why_new_anchor, lead_ids=lead_ids,
                      layers_estimate=layers_estimate, check=check)
    return todo.upsert(pool, item_type="manual", ref_id=REF_PREFIX + slug,
                       title=f"decompose 提案：{system}（新需求錨 {anchor}）", hint=hint, source=SOURCE, at=at)


# ---------------------------------------------------------------------------
# 第二條路：舊錨底下、圖上還沒有的子層（9D.5）
# ---------------------------------------------------------------------------


def layer_ref(key: str) -> str:
    """缺層鍵（`missing_layers.layer_key`）→ 提案的 ref。中文層名 slugify 會變空，所以用鍵的雜湊。"""
    return LAYER_REF_PREFIX + hashlib.sha256(key.encode("utf-8")).hexdigest()[:12]


@dataclass(frozen=True)
class GraphSnapshot:
    """圖的節點快照：節點 id 與名字（英文名、中文標籤）各自的 `layer_key`。"""

    name_keys: frozenset[str]


def snapshot_from(node_ids: Iterable[str], names: Iterable[str]) -> GraphSnapshot:
    from engine_b.missing_layers import layer_key

    keys = {layer_key(x) for x in (*node_ids, *names) if str(x or "").strip()}
    return GraphSnapshot(name_keys=frozenset(keys))


def load_snapshot() -> GraphSnapshot:
    """走圖 artifact 的節點 id ＋結構表的節點名＋中文標籤。走圖讀不到就 raise（呼叫端這一輪不鑄、照實寫）。"""
    from engine_b.impact import STRUCTURE_TABLE
    from webapp.store import StateArtifactStore

    payload, _fresh = StateArtifactStore().read("graph_walk")
    ids = graph_nodes_from_walk(payload)
    names: list[str] = []
    try:
        names += [str(l.get("name") or "") for l in json.loads(STRUCTURE_TABLE.read_text(encoding="utf-8")).get("layers") or ()]
    except (OSError, ValueError):
        pass                                           # 名字少一份只會讓「在圖上」少判到，鑄號那一側寧可多問
    try:
        labels = json.loads(NODE_LABELS_ZH.read_text(encoding="utf-8"))
        names += [str(v) for k, v in (labels.get("labels") or labels).items() if not str(k).startswith("_")
                  and isinstance(v, str)]
    except (OSError, ValueError, AttributeError):
        pass
    return snapshot_from(ids, names)


@dataclass(frozen=True)
class Burden:
    """系統負擔（提案必附）：讀圖的層數、在盯的等待條數；已排研究還沒到終局的層數由 `layer_loop` 自己數。None＝讀不到。"""

    readings: int | None
    watches: int | None


def _num(value: int | None) -> str:
    return "讀不到" if value is None else str(value)


def first_pointer_text(key: str, earliest: Mapping[str, Any], per: Mapping[str, Any]) -> str:
    """誰最早指的與他在缺層這一類的紀錄（發現地圖 9D.2 的 `path_finders`；樣本不足照實寫、不算比例）。"""
    info = (earliest.get(key) or {}).get("first_pointer")
    if not info:
        return "最早點名者：不知道（點名線索都沒有發布日）"
    if not info.get("handle"):
        return f"最早點名：{info.get('source')}（{info.get('published_at')}；不是 X 帳號，沒有個人紀錄）"
    rec = per.get(info["handle"]) or {"n": 0, "k": 0}
    note = f"（樣本不足 {MIN_RECORD_SAMPLE}，只列件數）" if rec["n"] < MIN_RECORD_SAMPLE else ""
    return (f"最早點名：x:{info['handle']}（{info.get('published_at')}）；他在缺層這一類最早點名 {rec['n']} 層、"
            f"其中拆過或入圖 {rec['k']} 層{note}")


def _lead_line(lead_id: str, lead: Mapping[str, Any]) -> str:
    """一則點名線索的白話主詞：id、日期（發布日；沒有就首見日並標明）、來源、標題前 60 字。"""
    day = str(lead.get("published_at") or "")[:10]
    day = day or f"首見 {str(lead.get('first_seen') or '')[:10]}"
    return f"{lead_id} {day} {lead.get('source')}：{' '.join(str(lead.get('title') or '').split())[:60]}"


def build_layer_hint(*, name: str, parents: Sequence[str], result: Mapping[str, Any], group_ids: Sequence[str],
                     leads: Mapping[str, Mapping[str, Any]], pointer: str, burden: Burden, queued_open: int) -> str:
    """提案的 hint。`group_ids`＝這一層全部點名的線索（含研究題與同網址的）——全部寫進來，
    drop 之後 `dropped_before` 才比得出哪一則是新的（少寫一則＝那一則下一輪被當成新的、換號重生）。"""
    from engine_b.missing_layers import gate_text

    shown = [_lead_line(lid, leads.get(lid) or {}) for lid in result["lead_ids"][:HINT_LEADS_SHOWN]]
    more = len(result["lead_ids"]) - len(shown)
    others = sorted(set(group_ids) - set(result["lead_ids"]))
    return (
        f"拆層提案（自動鑄號，核准逐題）｜層：{name}｜掛在：{'、'.join(parents) or '不知道'}"
        f"｜過了門檻：{gate_text(result)}｜憑這幾則：{'；'.join(shown)}"
        + (f"；另 {more} 則（{'、'.join(result['lead_ids'][HINT_LEADS_SHOWN:])}）" if more > 0 else "")
        + (f"｜其他點名這一層的（研究題、同網址或不算數的）：{'、'.join(others)}" if others else "")
        + f"｜{pointer}"
        f"｜系統負擔：讀圖 {_num(burden.readings)} 層、在盯的等待 {_num(burden.watches)} 條、已排研究還沒到終局 {queued_open} 層"
        "｜go＝登記一題研究進 pq1（誰供應這一層、幾家能做、換掉要多久、有沒有客戶資本承諾）並記「拆」，"
        "不含入圖、不含 onboard、不含提高 evidence tier、不含 live"
        "｜drop＝記「不拆」，之後有新線索點名同一層才重問"
    )


def _instant(raw: Any) -> datetime | None:
    try:
        moment = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def layer_loop(pool: dict[str, Any], *, leads: Mapping[str, Mapping[str, Any]], decision_rows: Sequence[Mapping[str, Any]],
               decisions_path: Path, cfg: Mapping[str, Any], snapshot: GraphSnapshot | None, burden: Burden,
               now: datetime, record: Callable[..., dict[str, Any]] | None = None) -> dict[str, Any]:
    """缺層閉環的三件事（全部冪等）：②已 resolve 的拆層提案（drop→不拆；go→只數沒人接的）；③拆而研究題全到終局→不養；
    ①過門檻的層鑄號（滿 `MAX_OPEN` 就不鑄、記名字）。順序照這樣：先把 drop 記成不拆，那一層才不會在同一輪又被提一次。
    `record`＝寫缺層帳的那一支（預設 `missing_layers.record`；唯讀預覽傳一支不寫檔的）。"""
    from engine_b import discovery_map as dm
    from engine_b import missing_layers as ml
    from engine_b import todo

    record = record or ml.record
    rows = [dict(r) for r in decision_rows]
    latest = ml.latest_by_key(rows)
    stamp = now.astimezone(timezone.utc).isoformat()
    counts: Counter[str] = Counter()
    out: dict[str, Any] = {"minted": [], "already_open": [], "capped": [], "below": [], "in_graph": [],
                           "dropped_no_new": [], "declined_by_drop": [], "go_unclaimed": [], "closed": [],
                           "no_snapshot": []}

    def write(name: str, decision: str, why: str, *, lead_ids: Sequence[str] | None = None,
              when: datetime | None = None) -> None:
        row = record(name, decision, why, path=decisions_path, now=when or now, leads=lead_ids)
        rows.append(row)
        latest[ml.layer_key(name)] = row

    # ② 已 resolve 的拆層提案（每一層只看最後一次 resolve 的那一題）
    last_resolved: dict[str, dict[str, Any]] = {}
    for item in pool.get("items", ()):
        if (item.get("type") != "manual" or not str(item.get("ref_id", "")).startswith(LAYER_REF_PREFIX)
                or not item.get("resolved_at")):
            continue
        key = str(item.get("missing_layer_key") or "")
        if not key or not str(item.get("missing_layer_name") or ""):
            counts["resolved_without_layer"] += 1
            continue
        last_resolved[key] = item
    unclaimed: set[str] = set()
    for key, item in sorted(last_resolved.items()):
        name = str(item["missing_layer_name"])
        # 鑄號之後帳上任何一列＝有人接了（研究 session 先記「拆」再寫 go 的收據，所以比的是鑄號時刻、不是 resolve 時刻）；
        # 時間讀不懂的算在之後——寧可不重記
        cut = _instant(item.get("added_at"))
        after = [r for r in rows if ml.layer_key(r.get("name")) == key
                 and (cut is None or (_instant(r.get("at")) or cut) >= cut)]
        if after:
            continue
        if item.get("resolution") == "drop":
            # 「不拆」記在 drop 的那一刻（不是 sync 的時刻）：drop 之後、這一次 sync 之前才首見的線索要算新的、重問
            # （R2 F1：記成 sync 時刻會把那一段的新線索無聲吞掉，INV-3）
            write(name, "不拆", f"使用者 drop 拆層提案 [{item.get('n')}]（{str(item['resolved_at'])[:10]}）",
                  when=_instant(item.get("resolved_at")))
            out["declined_by_drop"].append(name)
        elif item.get("resolution") == "go":
            # go 不代做研究（研究 session 照 system-decompose Step 5 登記研究題＋missing_layers split）；
            # 帳上還沒有人接之前，這一層也不再鑄號（否則 go 過的題換號重生）
            unclaimed.add(key)
            out["go_unclaimed"].append({"n": item.get("n"), "name": name})

    # ③ 拆而研究題全到終局 → 不養；同時數「已排研究還沒到終局的層數」（系統負擔）
    # （已入圖的層——圖快照有、或點名它的線索有一則入圖——到了終局，不算進負擔；R2 F3）
    queued_open = 0
    landed = {k for k, f in dm.missing_layer_fates(leads, rows).items() if f.get("fate") == "in_graph"}
    landed |= set(snapshot.name_keys) if snapshot is not None else set()
    for key, decision in sorted(latest.items()):
        if decision.get("decision") != "拆":
            continue
        ok, ids, why = ml.closable(key, decision, leads)
        if ok:
            write(str(decision.get("name")), "不養", why[:900], lead_ids=ids)
            out["closed"].append(str(decision.get("name")))
        elif key not in landed:
            queued_open += 1

    # ① 過門檻的層鑄號（閱讀順序同每日頁：最新一則的首見日新的先、同日照名字——不是名次）
    fates = dm.missing_layer_fates(leads, rows)
    per, earliest = dm.path_finders(leads, fates)
    opened = open_proposals(pool)
    groups = ml.parked_groups(leads)
    for key, group in sorted(groups.items(), key=lambda kv: (kv[1]["rows"][0][0], kv[1]["name"]), reverse=True):
        name = group["name"]
        kind, _fresh = ml.standing(latest.get(key), group["rows"])
        if kind not in ("ask", "reask"):
            continue
        result = ml.gate(group["rows"], cfg)
        if not result["passed"]:
            out["below"].append(name)
            continue
        if snapshot is None:
            out["no_snapshot"].append(name)
            continue
        if key in snapshot.name_keys or (fates.get(key) or {}).get("fate") == "in_graph":
            out["in_graph"].append(name)
            continue
        if key in unclaimed:
            continue                                   # 已列在 go_unclaimed
        ref = layer_ref(key)
        group_ids = [r[1] for r in group["rows"]]
        hint = build_layer_hint(name=name, parents=group["parents"], result=result, group_ids=group_ids, leads=leads,
                                pointer=first_pointer_text(key, earliest, per), burden=burden, queued_open=queued_open)
        # 短版 ③ 只印標題（粗體主詞＝第一個「：」前；細節一行 70 字）：主詞帶層名，細節寫 go 與最相鄰的不含
        title = f"拆層提案「{name}」：圖上還沒有這一層；go＝登記一題研究進 pq1 並記「拆」，不含入圖、不含 onboard"
        mine = next((it for it in opened if it.get("ref_id") == ref), None)
        if mine is not None:
            # 冪等：同一題開著就只更新 hint（新點名的線索寫進去，drop 時才比得出新舊），編號不變
            todo.upsert(pool, item_type="manual", ref_id=ref, title=title, hint=hint, source=LAYER_SOURCE, at=stamp)
            out["already_open"].append({"n": mine.get("n"), "name": name})
            continue
        prior = dropped_before(pool, ref[len(REF_PREFIX):])
        if prior is not None and not (set(group_ids) - _lead_ids_in(prior)):
            out["dropped_no_new"].append(name)
            continue
        if len(opened) >= MAX_OPEN:
            out["capped"].append(name)
            continue
        item = todo.upsert(pool, item_type="manual", ref_id=ref, title=title, hint=hint, source=LAYER_SOURCE, at=stamp)
        item["missing_layer_key"], item["missing_layer_name"] = key, name
        opened.append(item)
        out["minted"].append({"n": item.get("n"), "name": name})
    # 開著、帳上卻已經不是「等你說」的拆層提案（記了拆／不拆、層入圖、線索都離開停放）：程式不代 resolve
    # （go 的收據由研究 session 寫），只列出來——它佔著 MAX_OPEN 的一格，不現形就會無聲擋住下一題（L13）
    out["open_decided"] = []
    for item in opened:
        key = str(item.get("missing_layer_key") or "")
        if not str(item.get("ref_id", "")).startswith(LAYER_REF_PREFIX) or not key:
            continue
        group = groups.get(key)
        kind = ml.standing(latest.get(key), group["rows"])[0] if group else "gone"
        if kind not in ("ask", "reask") or (fates.get(key) or {}).get("fate") == "in_graph":
            out["open_decided"].append({"n": item.get("n"), "name": str(item.get("missing_layer_name") or key)})
    out["counts"] = dict(sorted(counts.items()))
    out["queued_open"] = queued_open
    return out


def loop_line(result: Mapping[str, Any]) -> str:
    """`todo sync` 印的一行（0 也印——常駐計數）。"""
    if result.get("error"):
        return f"缺層閉環沒跑（{result['error']}）"
    if result.get("skipped"):
        return f"缺層閉環這一輪不鑄、不記：{result['skipped']}"

    def names(key: str) -> str:
        rows = result.get(key) or []
        return "、".join(f"[{r['n']}] {r['name']}" if isinstance(r, Mapping) else str(r) for r in rows) or "0"

    return (f"缺層閉環：鑄號 {names('minted')}｜已開著 {names('already_open')}｜過門檻但上限滿 {names('capped')}"
            f"｜沒過門檻 {len(result.get('below') or ())} 層｜drop→不拆 {names('declined_by_drop')}"
            f"｜go 了帳上還沒記拆 {names('go_unclaimed')}｜不養 {names('closed')}"
            + (f"｜開著但帳上已決定（研究 session 寫收據結案）{names('open_decided')}" if result.get("open_decided") else "")
            + (f"｜圖快照讀不到、這幾層沒鑄 {names('no_snapshot')}" if result.get("no_snapshot") else ""))


def run_layer_loop(pool: dict[str, Any], *, now: datetime | None = None, dry_run: bool = False,
                   watches: int | None = None) -> dict[str, Any]:
    """真帳：讀 lead 登記、缺層帳、門檻設定、圖快照與系統負擔。缺層帳有讀不懂的行、lead 登記是空的、門檻設定讀不懂，
    就整步不鑄、不記（上限與決定都算不準；`skipped` 照實寫原因）。`watches`＝在盯的等待條數（`todo sync` 剛數過就傳進來，
    不再讀一次 15 MB 的等待帳）。`dry_run`：池用複本、帳用不寫檔的那一支——只看會怎樣。"""
    from engine_b import leads as leads_mod
    from engine_b import missing_layers as ml

    now = now or datetime.now(timezone.utc)
    leads = leads_mod.load().get("leads") or {}
    if not leads:
        return {"skipped": "lead 登記讀到 0 則（不當成「沒有缺層」）"}
    rows, problems = ml.load(ml.DECISIONS_PATH)
    if problems:
        return {"skipped": f"缺層帳有 {len(problems)} 行讀不懂（{problems[0]}）"}
    try:
        cfg = ml.load_threshold()
    except (OSError, ValueError) as exc:
        return {"skipped": f"門檻設定讀不懂（{exc}）"}
    try:
        snapshot: GraphSnapshot | None = load_snapshot()
    except Exception:  # noqa: BLE001 — 走圖讀不到：過門檻的層這一輪不鑄、照實列名字
        snapshot = None
    try:
        from engine_b.disproof import current_readings

        readings: int | None = len({node for node, _unit in current_readings()})
    except Exception:  # noqa: BLE001
        readings = None
    if watches is None:
        try:
            from engine_b import event_watch as ew

            watches = sum(1 for w in ew.load_watches().get("watches") or () if w.get("status") == "active")
        except Exception:  # noqa: BLE001
            watches = None
    record = None
    if dry_run:
        pool = copy.deepcopy(pool)

        def record(name: str, decision: str, why: str, **_kw: Any) -> dict[str, Any]:  # noqa: F811 — 預覽不寫檔
            when = _kw.get("now") or now
            return {"name": name, "key": ml.layer_key(name), "decision": decision, "why": why,
                    "at": when.astimezone(timezone.utc).isoformat(), "leads": list(_kw.get("leads") or [])}
    return layer_loop(pool, leads=leads, decision_rows=rows, decisions_path=ml.DECISIONS_PATH, cfg=cfg,
                      snapshot=snapshot, burden=Burden(readings=readings, watches=watches), now=now, record=record)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m engine_b.decompose_proposals")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("layers", help="唯讀預覽缺層閉環這一輪會怎樣（不鑄、不記）")
    args = parser.parse_args(argv)
    if args.command == "layers":
        from engine_b import todo

        result = run_layer_loop(todo.load(), dry_run=True)
        print("（預覽，沒有鑄、沒有記）" + loop_line(result))
        return 0
    return 2


__all__ = [
    "LAYER_REF_PREFIX", "LAYER_SOURCE", "MAX_OPEN", "REF_PREFIX", "SOURCE", "BreadthCheck", "Burden",
    "DecomposeProposalError", "GraphSnapshot", "breadth_check", "build_hint", "build_layer_hint", "dropped_before",
    "first_pointer_text", "graph_nodes_from_walk", "layer_loop", "layer_ref", "load_known_anchors", "load_snapshot",
    "loop_line", "open_proposals", "propose", "run_layer_loop", "slugify", "snapshot_from",
]


if __name__ == "__main__":
    raise SystemExit(main())

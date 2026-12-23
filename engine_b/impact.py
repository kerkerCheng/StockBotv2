"""一則 lead 碰到哪幾份敘事（哪一格）、哪幾份讀圖（結構角度）、哪幾條在盯的條件——確定性、零 LLM（雷達精進 C1，2026-10-21）。

使用者 2026-10-20：「拉進來的東西我也想要問他會怎麼影響到我們的敘事」。在這之前沒有任何 owner 回答「這則碰到誰」：
NVHBM 那則（X 帳號 10-18）停放時寫「圖上沒有讀圖可接」，其實 HBM 讀圖缺的兩格正是它碰到的（failure log #92 前後那一輪）。

**對照，不是判定。** 這裡只算「名字對到了哪裡」：
- 實體分兩欄、不混用（L12）：`given`＝lead 結構化欄位給的（`entities.company_ids`、雷達的 `radar_company_ids`），
  `scanned`＝用名冊名字在原文裡掃到的（名字比對的唯一 owner：`query.bottleneck.quote_names_company`）。
- 敘事三種連結：`own`（敘事的公司就是它）、`rides`（敘事騎的讀圖在結構角度上有它）、`slot`（哪一格原文具名了它）。
- 讀圖只認結構角度（supply_side／demand_side／counter_path／next_layer）；讀圖反證的實體改走 watch，不重複算。
- 在盯條件：語意 watch（active／fired）實體有交集；歸屬到哪份敘事一律問 `narrative_watches.attributed_watches`（SSOT）。
- **樞紐實體只計數不展開**：一個實體單獨就碰到 ≥ `HUB_SHARE` 的現行敘事、或 ≥ `HUB_WATCHES` 條在盯 watch，
  它帶來的連結只印數字——不做會恆亮（L14-4：原型 v1 回放 NVHBM 一則碰到 42 份敘事、41 條 watch）。
- 節點名只有英文：原文有中日韓字、卻一個節點名都沒對到，標 `language_gap`（計數現形，不靜默）。

不寫進 lead refs：對照會隨敘事與讀圖變動，可重建（L10）。互動用 `python -m engine_b.impact --lead <id>`。
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import re
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

ROOT = Path(__file__).resolve().parent.parent
STRUCTURE_TABLE = ROOT / "library" / "private" / "app" / "state" / "structure_table.json"

STRUCT_ANGLES = frozenset({"supply_side", "demand_side", "counter_path", "next_layer"})
HUB_SHARE = 0.10
HUB_WATCHES = 15
_CJK = re.compile(r"[぀-ヿ㐀-䶿一-鿿가-힯]")


@dataclass
class Context:
    """一次載入、多則共用。`briefs` 是現行敘事（`InvestorBrief`；未撤回、v2）；`readings` 是 node → 現行讀圖（層優先）。"""
    briefs: list[Any]
    readings: dict[str, Any]
    watches: list[Mapping[str, Any]]
    companies: dict[str, Any]
    shared: frozenset[str]
    node_names: dict[str, str]
    lifecycle: Mapping[str, Any] | None = None
    brief_ids: dict[str, list[str]] = field(default_factory=dict)
    node_forms: dict[str, frozenset[str]] = field(default_factory=dict)
    node_patterns: dict[str, tuple[re.Pattern[str], ...]] = field(default_factory=dict)
    company_matchers: dict[str, tuple[tuple[str, bool, bool, re.Pattern[str]], ...]] = field(default_factory=dict)
    slot_mentions: dict[tuple[int, str], frozenset[str]] = field(default_factory=dict)
    watch_by_entity: dict[str, list[tuple[int, Mapping[str, Any]]]] = field(default_factory=dict)
    reading_entities: dict[str, dict[str, set[str]]] = field(default_factory=dict)
    watch_owner: dict[str, list[str]] = field(default_factory=dict)
    hubs: frozenset[str] = field(default_factory=frozenset)

    def __post_init__(self) -> None:
        self.node_forms = _node_forms(self.node_names)
        self.node_patterns = {nid: tuple(_form_pattern(f) for f in forms) for nid, forms in self.node_forms.items()}
        self.company_matchers = _build_company_matchers(self.companies, self.shared)
        self.watch_by_entity = _build_watch_by_entity(self.watches)
        self.slot_mentions = _build_slot_mentions(self.briefs, self.company_matchers)
        self.reading_entities = {node: _reading_entities(r) for node, r in self.readings.items()}
        self.watch_owner = _watch_owner(self.briefs, self.brief_ids, self.watches, self.lifecycle)
        self.hubs = _hubs(self)


def _build_company_matchers(
    companies: Mapping[str, Any], shared: frozenset[str],
) -> dict[str, tuple[tuple[str, bool, bool, re.Pattern[str]], ...]]:
    """依公司快取 `query.bottleneck.usable_name_forms` 與 `_form_pattern`（Phase 9A Step 9A.3，failure log #155）。

    規則仍唯一屬於 `query.bottleneck`（L16）：每筆為 `(needle, is_cjk, ignore_case, compiled_pattern)`，
    先用 C 層子字串 `needle in text`（多詞不分大小寫用 `needle in text_lower`）短路 99% 未命中組合，
    僅在子字串出現時才跑完全等價的 `compiled_pattern.search(text)`（CJK 形式 `re.escape(form)` 與子字串完全等價）。"""
    from query.bottleneck import _CJK as _Q_CJK, _form_pattern as _q_form_pattern, usable_name_forms

    out: dict[str, tuple[tuple[str, bool, bool, re.Pattern[str]], ...]] = {}
    for cid, company in companies.items():
        items: list[tuple[str, bool, bool, re.Pattern[str]]] = []
        for form in usable_name_forms(company, shared):
            is_cjk = bool(_Q_CJK.search(form))
            ignore_case = (not is_cjk) and len(form.split()) > 1
            needle = form.lower() if ignore_case else form
            items.append((needle, is_cjk, ignore_case, _q_form_pattern(form)))
        out[cid] = tuple(items)
    return out


def _matches_company(text: str, text_lower: str, matchers: Sequence[tuple[str, bool, bool, re.Pattern[str]]]) -> bool:
    for needle, is_cjk, ignore_case, pat in matchers:
        if is_cjk:
            if needle in text:
                return True
        elif ignore_case:
            if needle in text_lower and pat.search(text):
                return True
        else:
            if needle in text and pat.search(text):
                return True
    return False


def _build_watch_by_entity(watches: Sequence[Mapping[str, Any]]) -> dict[str, list[tuple[int, Mapping[str, Any]]]]:
    out: dict[str, list[tuple[int, Mapping[str, Any]]]] = defaultdict(list)
    for idx, w in enumerate(watches):
        for ent in set(w.get("entities") or ()):
            out[str(ent)].append((idx, w))
    return out


def _build_slot_mentions(
    briefs: Sequence[Any],
    company_matchers: Mapping[str, Sequence[tuple[str, bool, bool, re.Pattern[str]]]],
) -> dict[tuple[int, str], frozenset[str]]:
    out: dict[tuple[int, str], frozenset[str]] = {}
    for brief in briefs:
        bid = id(brief)
        for slot in brief.slots or ():
            text = str(slot.text or "")
            if not text:
                out[(bid, slot.key)] = frozenset()
                continue
            text_lower = text.lower()
            hits = {cid for cid, matchers in company_matchers.items()
                    if cid != brief.company_id and matchers and _matches_company(text, text_lower, matchers)}
            out[(bid, slot.key)] = frozenset(hits)
    return out


def _node_forms(node_names: Mapping[str, str]) -> dict[str, frozenset[str]]:
    """節點名的寫法：全名（≥6 字）＋括號裡的縮寫（HBM、CoWoS、LPT、CDU…；≤2 字或全小寫的不收——誤報）。"""
    out: dict[str, set[str]] = defaultdict(set)
    for nid, name in node_names.items():
        if not name or str(nid).startswith("co:"):
            continue
        base = re.sub(r"[（(].*?[)）]", "", name).strip()
        if len(base) >= 6:
            out[nid].add(base)
        for abbr in re.findall(r"[（(]([^)）]{2,20})[)）]", name):
            abbr = abbr.strip()
            if len(abbr) >= 3 and not abbr.islower() and " " not in abbr:
                out[nid].add(abbr)
    return {k: frozenset(v) for k, v in out.items()}


def _reading_entities(reading: Any) -> dict[str, set[str]]:
    """讀圖結構角度上出現的 co:*（→ 哪些角度）。反證的實體不算在這裡（走 watch）。"""
    out: dict[str, set[str]] = defaultdict(set)
    for angle, edges in (getattr(reading, "angles", None) or {}).items():
        if angle not in STRUCT_ANGLES:
            continue
        for edge in edges or ():
            for end in (edge[0], edge[2]) if len(edge) >= 3 else ():
                if str(end).startswith("co:"):
                    out[str(end)].add(angle)
    return out


def _watch_owner(briefs, brief_ids, watches, lifecycle) -> dict[str, list[str]]:
    """watch_id → 歸屬的敘事 ticker（問 `narrative_watches.attributed_watches`，不自己解析 source_ref）。"""
    from engine_b.narrative_watches import attributed_watches

    owner: dict[str, list[str]] = defaultdict(list)
    for brief in briefs:
        ids = brief_ids.get(brief.ticker) or [brief.brief_id]
        for watch in attributed_watches(brief.company_id, brief.ticker, watches=watches, lifecycle=lifecycle,
                                        brief_ids=ids, current_brief=brief):
            owner[str(watch.get("watch_id"))].append(brief.ticker)
    return owner


def pending_owners(watches, *, document=None) -> dict[str, list[str]]:
    """研究者手上的未判題目回看哪些現行敘事。沒有核到歸屬的題目也保留。"""
    from engine_b import event_watch as ew

    pending = []
    for w in watches:
        if w.get("kind") != ew.SEMANTIC_KIND or w.get("status") != "fired":
            continue
        unseen = ew.pending_leads(w)
        if unseen and (document is None or document in unseen):
            pending.append(w)
    labels = {w["watch_id"]: [] for w in pending}
    if not labels or len(labels) != len(pending):
        return labels
    try:
        from engine_b.disproof import current_briefs, load_lifecycle
        from identity.registry import get_registry

        history = {}
        briefs = current_briefs(verified_history=history)
        lifecycle = load_lifecycle()
        if lifecycle is None:
            return labels
        registry = get_registry()
        checked = [b for b in briefs if b.brief_id in history.get(b.ticker, ())
                   and registry.research_ticker(b.company_id) == b.ticker]
        labels.update(_watch_owner(checked, history, pending, lifecycle))
    except Exception:  # 讀不到歸屬不能中斷原本的判讀，空列由入口明示未核。
        return labels
    return labels


def _hubs(ctx: Context) -> frozenset[str]:
    n_brief = max(len(ctx.briefs), 1)
    hubs = set()
    for cid in ctx.companies:
        narratives, watches, _ = _touch({cid}, [], ctx)
        if len(narratives) >= HUB_SHARE * n_brief or len(watches) >= HUB_WATCHES:
            hubs.add(cid)
    return frozenset(hubs)


def lead_text(lead: Mapping[str, Any]) -> str:
    refs = lead.get("refs") or {}
    return " ".join(str(x or "") for x in (lead.get("title"), lead.get("raw_text"), refs.get("radar_fact")))


def lead_entities(lead: Mapping[str, Any], ctx: Context) -> tuple[list[str], list[str]]:
    """(given, scanned)：結構化欄位給的；名冊名字在原文裡掃到、且不在 given 的。兩欄不混（L12）。"""
    given = [str(c) for c in (lead.get("entities") or {}).get("company_ids") or ()]
    given_set = set(given)
    for c in (lead.get("refs") or {}).get("radar_company_ids") or ():
        sc = str(c)
        if sc not in given_set:
            given.append(sc)
            given_set.add(sc)
    text = lead_text(lead)
    if not text:
        return given, []
    text_lower = text.lower()
    scanned = [cid for cid, matchers in ctx.company_matchers.items()
               if cid not in given_set and matchers and _matches_company(text, text_lower, matchers)]
    return given, scanned


def _form_pattern(form: str) -> re.Pattern[str]:
    """全大寫縮寫（HBM、CPO、MLCC）左邊可接**恰好兩個**大寫字母的廠商前綴、右邊可接數字或複數 s——NVHBM、HBM4E、
    PICs 都是同一層（10-21 漏抓回放：韓媒寫「NVHBM base die」對不到 HBM 讀圖）。前綴放寬到任意大寫會誤報：全庫回放
    「EPIC」對到 PIC、「CHANNELS」對到 ELS——所以只放到資料支持的那一格（L17）。其餘寫法兩側都要字界。"""
    if form.isupper() and form.isalnum():
        return re.compile(r"(?<![A-Za-z0-9_])(?:[A-Z]{2})?" + re.escape(form) + r"s?(?![A-Za-z_])")
    return re.compile(r"(?<![A-Za-z0-9_])" + re.escape(form) + r"(?![A-Za-z0-9_])", 0 if " " not in form else re.I)


def node_mentions(text: str, ctx: Context) -> list[str]:
    hits = []
    for nid, patterns in ctx.node_patterns.items():
        for pattern in patterns:
            if pattern.search(text):
                hits.append(nid)
                break
    return sorted(set(hits))


def _touch(entities: set[str], nodes_named: Sequence[str], ctx: Context):
    """(narratives, watches, readings)。narratives：ticker → 連結清單；readings：node → 理由；watches：watch dict 清單。"""
    readings: dict[str, list[str]] = {}
    for node, ent_map in ctx.reading_entities.items():
        why = sorted({f"{c}@{a}" for c in entities & set(ent_map) for a in ent_map[c]})
        if node in nodes_named:
            why.append("name")
        if why:
            readings[node] = why
    narratives: dict[str, list[str]] = {}
    for brief in ctx.briefs:
        links = []
        if brief.company_id in entities:
            links.append("own")
        rides = [r.node for r in brief.rides or () if r.node in readings]
        if rides:
            links.append("rides:" + ",".join(rides))
        for slot in brief.slots or ():
            slot_hits = ctx.slot_mentions.get((id(brief), slot.key), frozenset())
            named = sorted(entities & slot_hits)
            if named:
                links.append(f"slot:{slot.key}<{','.join(named)}>")
        if links:
            narratives[brief.ticker] = links
    # 排列（不是排名）：公司本身 → 騎的讀圖碰到 → 只有某一格具名；同級照 ticker
    rank = {t: (0 if "own" in v else 1 if any(x.startswith("rides:") for x in v) else 2) for t, v in narratives.items()}
    narratives = dict(sorted(narratives.items(), key=lambda kv: (rank[kv[0]], kv[0])))
    hits_by_idx: dict[int, Mapping[str, Any]] = {}
    for ent in entities:
        for idx, w in ctx.watch_by_entity.get(ent, ()):
            hits_by_idx.setdefault(idx, w)
    watches = [hits_by_idx[idx] for idx in sorted(hits_by_idx)]
    return narratives, watches, readings


def _language_gap(text: str, nodes_named: Sequence[str]) -> bool:
    """原文主要是中日韓字（拉丁字詞少於 5 個）、又一個節點名都沒對到——節點名只有英文，這類比不到要現形。
    雷達的事實欄一律是繁中、標題多是英文，所以只看有沒有中日韓字會恆亮（10-21 第一次實跑 Nscale 那則就誤報）。"""
    return bool(_CJK.search(text)) and not nodes_named and len(re.findall(r"[A-Za-z]{3,}", text)) < 5


def impact(lead: Mapping[str, Any], ctx: Context) -> dict[str, Any]:
    given, scanned = lead_entities(lead, ctx)
    entities = set(given) | set(scanned)
    specific = entities - ctx.hubs
    hub_hit = entities & ctx.hubs
    text = lead_text(lead)
    nodes_named = node_mentions(text, ctx)
    narratives, watches, readings = _touch(specific, nodes_named, ctx)
    h_narr, h_watch, h_read = _touch(hub_hit, [], ctx) if hub_hit else ({}, [], {})
    if not entities and not nodes_named:
        absence = "no_entities"
    elif not (narratives or watches or readings):
        absence = "hub_only" if (h_narr or h_watch or h_read) else "untouched"
    else:
        absence = None
    return {
        "lead_id": lead.get("lead_id"), "title": str(lead.get("title") or "")[:160], "source": lead.get("source"),
        "entities_given": given, "entities_scanned": scanned, "hub_entities": sorted(hub_hit),
        "nodes_named": nodes_named, "language_gap": _language_gap(text, nodes_named),
        "narratives": narratives, "readings": readings,
        "watches": [{"watch_id": w.get("watch_id"), "role": "加碼條件" if w.get("condition_role") == "confirm" else "反證",
                     "source_ref": w.get("source_ref"), "owners": ctx.watch_owner.get(str(w.get("watch_id")), []),
                     "condition": str(w.get("condition") or "")} for w in watches],
        "hub_only_counts": {"narratives": len(set(h_narr) - set(narratives)),
                            "watches": len({w.get("watch_id") for w in h_watch} - {w.get("watch_id") for w in watches}),
                            "readings": len(set(h_read) - set(readings))},
        "absence_kind": absence,
    }


#: C4（2026-10-21 上線）：這天起停放的 lead，停放理由要逐條處置對照列出的在盯條件——寫出 watch id 與「不相關／等一手／已處理」。
#: 之前停放的不回溯（那時沒有對照可讀，回溯只會一次湧出幾百筆、恆亮）。
DISPOSITION_SINCE = "2026-10-21"
_WATCH_SHORT = re.compile(r"^(ew_\d+)")
_WATCH_GROUP = re.compile(r"(?<![A-Za-z0-9_])ew_(\d{4}(?:/\d{4})+)(?![\d/_])")


def _parked_at(lead: Mapping[str, Any]) -> str | None:
    hits = [str(t.get("at") or "") for t in lead.get("transitions") or () if t.get("to") == "parked"]
    return hits[-1] if hits else None


def _instant(value: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")) if value else None
    except ValueError:
        return None


#: 一次心跳之內共用的 `undisposed` 結果（2026-11-03 當下修，L14-5 維持營運）：心跳的快照、⑤ 待做清單、段 3 那一行各算一次——
#: 同一份 lead store、同一份對照算三次，占整份心跳九成時間，而且隨停放的 lead 變多線性變慢（daily ⑱ 10-23 的 22 秒 → 11-03 的
#: 100 秒，那一步的上限是 3 分鐘）。**只在 `shared_undisposed()` 範圍內生效**：範圍外每次照算，長駐行程拿不到舊的對照；
#: 鍵是 store 內容的 digest＋`since`，自己給 `ctx` 的呼叫照算（對照不同）。
_SHARED: dict[tuple[str, str], list[dict[str, str]]] | None = None


@contextlib.contextmanager
def shared_undisposed():
    """範圍內同一份 lead store 的 `undisposed(store)` 只算一次（巢狀時沿用外層那一份）。"""
    global _SHARED
    outer = _SHARED
    _SHARED = {} if outer is None else outer
    try:
        yield
    finally:
        _SHARED = outer


def undisposed(store: Mapping[str, Mapping[str, Any]], ctx: Context | None = None, *,
               since: str = DISPOSITION_SINCE) -> list[dict[str, str]]:
    """同 `_undisposed`；在 `shared_undisposed()` 範圍內、沒給 `ctx` 時，同一份 store 只算一次（回的是複本）。"""
    if _SHARED is None or ctx is not None:
        return _undisposed(store, ctx, since=since)
    blob = json.dumps(store, sort_keys=True, ensure_ascii=False, default=str)
    key = (hashlib.sha256(blob.encode("utf-8")).hexdigest(), since)
    if key not in _SHARED:
        _SHARED[key] = _undisposed(store, None, since=since)
    return [dict(row) for row in _SHARED[key]]


def _undisposed(store: Mapping[str, Mapping[str, Any]], ctx: Context | None = None, *,
                since: str = DISPOSITION_SINCE) -> list[dict[str, str]]:
    """`since` 起停放的 lead × 它對照出的在盯條件（樞紐只計數的不算）裡，停放理由沒寫到那個 watch id 的組合。
    寫 `ew_0762` 或完整 id 都算寫到（LLM 與人都常截掉日期尾綴——#92 同一件事）。常駐計數器：處置完就歸零、不恆亮。
    **停放之後才登記的 watch 不算**（2026-10-23 L17 當下修：一份新讀圖登三條條件，就讓每則碰到那家公司的舊停放各多三筆，
    計數器跟著我們多寫讀圖單調上升——量到的是研究量；停放理由寫不到停放時還不存在的條件）。再次停放以最後一次為準，那時就要處置。
    沒有 `since` 起停放的 lead 就不載入對照（`ctx` 給 None 時才自己載；心跳每天都跑，空的那天不必付載入成本）。"""
    out: list[dict[str, str]] = []
    recent = [(lid, lead) for lid, lead in store.items()
              if lead.get("status") == "parked" and (_parked_at(lead) or "")[:10] >= since]
    if not recent:
        return out
    ctx = ctx if ctx is not None else load_context()
    created = {str(w.get("watch_id")): _instant(w.get("created_at")) for w in ctx.watches}
    for lead_id, lead in recent:
        # 處置讀聯集（2026-10-27 L17-2）：再次停放會把前次理由移進 trace_history，前次逐條寫過的處置仍然成立——
        # lead 的內容沒變、watch 的條件也沒變；只讀現行理由會讓每次誤醒重停都把處置過的對照重算成未處置。
        reason = " ".join([str((lead.get("refs") or {}).get("parked_reason") or "")]
                          + [str(h.get("parked_reason") or "") for h in lead.get("trace_history") or ()])
        # 僅展開帶 ew_ 前綴的連寫編號，如 ew_0694/0695。單獨數字和日期不算提及等待。
        reason = _WATCH_GROUP.sub(lambda m: m[0].replace("/", "/ew_"), reason)
        parked = _instant(_parked_at(lead))
        # Phase 9A Step 9A.3：_undisposed 只需 specific 實體命中的在盯 watch（依原 watches 序保持確定性順序）
        given, scanned = lead_entities({**lead, "lead_id": lead_id}, ctx)
        specific = (set(given) | set(scanned)) - ctx.hubs
        hits_by_idx: dict[int, Mapping[str, Any]] = {}
        for ent in specific:
            for idx, watch in ctx.watch_by_entity.get(ent, ()):
                hits_by_idx.setdefault(idx, watch)
        for idx in sorted(hits_by_idx):
            watch = hits_by_idx[idx]
            wid = str(watch.get("watch_id"))
            born = created.get(wid)
            if parked and born and born > parked:                                # 缺時戳的照算（不靜默放過）
                continue
            short = _WATCH_SHORT.match(wid)
            forms = {wid} | ({short.group(1)} if short else set())
            if any(re.search(re.escape(f) + r"(?!\d)", reason) for f in forms):  # ew_12 不算寫到 ew_1
                continue
            out.append({"lead_id": str(lead_id), "watch_id": wid})
    return out


def load_context(*, require_watches: bool = False) -> Context:
    """讀名冊、現行敘事與讀圖、在盯的語意 watch、structure_table artifact 的節點名（讀不到就沒有節點名比對，照常跑）。"""
    from alpha.providers.briefs import read_brief_records
    from engine_b import event_watch as ew
    from engine_b.disproof import current_briefs, current_readings, load_lifecycle
    from identity.registry import get_registry
    from query.bottleneck import shared_name_forms

    registry = get_registry()
    briefs = current_briefs()
    brief_ids = {}
    for brief in briefs:
        records, _errors = read_brief_records(brief.ticker)
        brief_ids[brief.ticker] = [r.brief_id for r in records]
    readings: dict[str, Any] = {}
    for (node, unit), reading in sorted(current_readings().items(), key=lambda kv: kv[0][1] != "layer"):
        readings.setdefault(node, reading)
    registry_watches = ew.load_watches(require_existing=True) if require_watches else ew.load_watches()
    watches = [w for w in registry_watches.get("watches") or ()
               if w.get("kind") == ew.SEMANTIC_KIND and w.get("status") in ("active", "fired")]
    try:
        layers = json.loads(STRUCTURE_TABLE.read_text(encoding="utf-8")).get("layers") or ()
        node_names = {str(l["id"]): str(l.get("name") or "") for l in layers}
    except (OSError, ValueError):
        node_names = {}
    return Context(briefs=briefs, readings=readings, watches=watches,
                   companies={c.company_id: c for c in registry.companies}, shared=shared_name_forms(registry),
                   node_names=node_names, lifecycle=load_lifecycle(), brief_ids=brief_ids)


def render(row: Mapping[str, Any], *, limit: int = 3) -> list[str]:
    """人讀的幾行（互動 CLI 與心跳落檔共用）。"""
    lines = [f"{row.get('lead_id')}｜{row.get('title')}"]
    if row.get("absence_kind") == "no_entities":
        return lines + ["  ↳ 沒有點名任何名冊公司或節點" + ("（原文是中日韓字，節點名只有英文，比不到）" if row.get("language_gap") else "")]
    narr = row.get("narratives") or {}
    if narr:
        shown = [f"{t}（{'、'.join(v)}）" for t, v in list(narr.items())[:limit]]
        more = len(narr) - len(shown)
        lines.append("  ↳ 敘事：" + "；".join(shown) + (f"；另 {more} 份" if more > 0 else ""))
    if row.get("readings"):
        lines.append("  ↳ 讀圖：" + "、".join(list(row["readings"])[:limit])
                     + (f"；另 {len(row['readings']) - limit} 份" if len(row["readings"]) > limit else ""))
    ws = row.get("watches") or []
    if ws:
        lines.append(f"  ↳ 在盯：反證 {sum(w['role'] == '反證' for w in ws)}／加碼 {sum(w['role'] == '加碼條件' for w in ws)}："
                     + "、".join(w["watch_id"] for w in ws[:limit]) + (f"；另 {len(ws) - limit} 條" if len(ws) > limit else ""))
    hub = row.get("hub_only_counts") or {}
    if row.get("hub_entities") and any(hub.values()):
        lines.append(f"  ↳ 另經 {'、'.join(row['hub_entities'])} 碰到：敘事 {hub.get('narratives', 0)}、讀圖 {hub.get('readings', 0)}、"
                     f"在盯 {hub.get('watches', 0)}（樞紐實體只計數）")
    if row.get("absence_kind") in ("untouched", "hub_only") and len(lines) == 1:
        lines.append("  ↳ 沒有碰到任何現行敘事、讀圖或在盯條件")
    if row.get("language_gap"):
        lines.append("  ↳ ⚠ 原文是中日韓字、沒對到任何節點名（節點名只有英文）")
    return lines


def research_lines(rows: Sequence[Mapping[str, Any]]) -> list[str]:
    """研究用。沿用心跳的對照，逐件完整列出識別，同一批只展開一次相同等待。"""
    lines = []
    questions = {}
    pairs = 0
    for row in rows:
        limit = max(len(row[k]) for k in ("narratives", "readings", "watches"))
        lines.extend(render(row, limit=limit))
        for w in row["watches"]:
            questions[w["watch_id"]] = w
            pairs += 1
    if questions:
        lines.append("本機原題（僅供比對，每則線索仍須分別核實）")
        for wid, w in questions.items():
            owners = "、".join(w["owners"])
            source = "｜".join(str(s) for s in (w["source_ref"], owners) if s)
            question = json.dumps(w["condition"], ensure_ascii=False) if w["condition"].strip() else "原題空白，回名冊核對"
            lines.append(f"{wid}｜{w['role']}｜{source}｜{question}")
    distinct = len({row["lead_id"] for row in rows})
    repeated = f"（含 {len(rows) - distinct} 列重複輸入，對照組數含重複）" if distinct != len(rows) else ""
    lines.append(f"對照結尾｜{distinct} 則線索，{pairs} 組對照，{len(questions)} 條等待{repeated}")
    return lines


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m engine_b.impact", description="一則 lead 碰到哪些敘事、讀圖、在盯條件（唯讀）")
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--lead", action="append", help="lead_id（可重複，同批合讀原題）")
    target.add_argument("--undisposed", action="store_true", help="按線索列出結帳仍缺交代的等待識別")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    from engine_b import leads

    try:
        if not leads.DEFAULT_LEADS_PATH.is_file():
            raise ValueError("線索帳缺失")
        snapshot = leads.load(leads.DEFAULT_LEADS_PATH)
        if getattr(snapshot, "revision", True) is None:
            raise ValueError("線索帳未讀到")
        store = snapshot["leads"]
        if not isinstance(store, dict):
            raise ValueError("線索帳格式錯誤")
        ctx = load_context(require_watches=True)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        print(f"影響對照未核（{type(exc).__name__}），請查線索帳和等待名冊", file=sys.stderr)
        return 2
    if args.undisposed:
        pairs = undisposed(store, ctx)
        if args.json:
            print(json.dumps(pairs, ensure_ascii=False))
        else:
            grouped = defaultdict(list)
            for pair in pairs:
                grouped[pair["lead_id"]].append(pair["watch_id"])
            for lid, ids in grouped.items():
                print(f"{lid}｜{'、'.join(ids)}")
            print(f"仍缺交代｜{len(grouped)} 則，{len(pairs)} 組")
        return 0
    rows = []
    for lead_id in args.lead:
        lead = store.get(lead_id)
        if lead is None:
            print(f"✗ 找不到 {lead_id}", file=sys.stderr)
            return 2
        rows.append(impact({**lead, "lead_id": lead_id}, ctx))
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=1))
    else:
        print("\n".join(research_lines(rows)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = ["Context", "DISPOSITION_SINCE", "HUB_SHARE", "HUB_WATCHES", "STRUCT_ANGLES", "impact", "lead_entities", "lead_text",
           "load_context", "main", "node_mentions", "pending_owners", "render", "undisposed"]

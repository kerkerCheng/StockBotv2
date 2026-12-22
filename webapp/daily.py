"""「每日」頁的 state artifact（2026-10-07 使用者指示：心跳太雜）：Discord 那一則（短版）照抄。

照抄 daily ⑱ 寫下的 `brief_<日期>.md` 與當天每日摘要、雷達收據的計數，**一個字都不改、不重算**。
完整心跳五段**不進這一頁**（同日使用者：「不需要給我看的…不是收起來 是拿掉」）：它照樣每天寫進 heartbeat 目錄給互動
session 查細節；你要看的基本狀態（候選各格、watch 今日、反證、無到期的等待、健康度）在短版的 ④（`crons/daily_brief.py`）。

Phase 9C Step 9C.5（2026-12-09）：短版底下多兩塊，**都不進 Discord**——
- 「今天的事碰到圖上哪一層」：照抄每日摘要準備那一步（`engine_b.digest.prepare`）對**同一批** lead 逐則跑 `engine_b.impact.impact()`
  寫下的 `impact_<日期>.json`，照節點分組。不再跑第二次 `impact()`：同一個對照算兩次會在中間讀圖換版時對不上（L16）。
- 「浮出來、圖上還沒有的層」：仍在停放、停放時登記了 `missing_layer_name`（`config/lead_ref_keys.json`）的線索，照層名分組。
  要不要拆由使用者點名；系統不鑄號。
"""
from __future__ import annotations

import sys
from datetime import date, datetime, timezone
from typing import Any, Iterable, Mapping, Sequence

from .contracts import STATE_SCHEMA_VERSIONS, canonical_digest, state_freshness_identity

DAILY_MATERIALIZER_VERSION = "webapp-materialize-daily/6"     # 10C：同批薄卡，可讀舊版每日

DAILY_THIS_IS_NOT: tuple[str, ...] = (
    "不是新的判讀：短版是 daily ⑱ 當下寫的檔，本頁照抄；TL;DR 那兩段是 LLM 寫的提議（每句指得回當天的 lead），"
    "不是判定——判定只在互動 session。",
    "不重算、不重跑：要更新就等明天的 daily，或在本機重跑心跳與 `python -m webapp materialize --daily`。",
    "「碰到哪一層」是名字對照（名冊公司或節點名對到了哪一層的讀圖），不是判定這則改變了那一層。",
)

#: 每則一句的字數上限（雷達的事實欄、否則標題，取第一句）。
SENTENCE_CHARS = 90
#: 「圖上還沒有的層」每一組印的標題數（最新的先）。
MISSING_LAYER_TITLES = 2
#: 「碰到哪一層」的分類：沒碰到層的那幾則照 `impact()` 的 `absence_kind` 歸格；`other_only`＝碰到敘事或在盯條件、沒碰到層。
TOUCH_COUNT_KEYS: tuple[str, ...] = ("leads", "layer", "no_entities", "hub_only", "untouched", "other_only", "language_gap")


def _one_sentence(text: Any) -> str:
    flat = " ".join(str(text or "").split())
    head = flat.split("。", 1)[0].strip()
    return head if len(head) <= SENTENCE_CHARS else head[:SENTENCE_CHARS - 1] + "…"


def lead_sentence(lead: Mapping[str, Any] | None, fallback_title: Any = None) -> str:
    """一則 lead 的一句：雷達的事實欄（繁中、已濃縮）優先，否則標題——與短版的「抓了什麼」同一個取法。"""
    refs = (lead or {}).get("refs") or {}
    return _one_sentence(refs.get("radar_fact") or (lead or {}).get("title") or fallback_title)


def touched_block(impact_doc: Mapping[str, Any] | None, *, day: date, leads: Mapping[str, Mapping[str, Any]],
                  layer_names: Mapping[str, str], layer_order: Sequence[str] = (), sealed: bool = False) -> dict[str, Any]:
    """**純函式**。照節點（讀圖碰到的層＋原文點名的節點）分組；一則碰到兩層就兩組各列一次。分組次序照結構表的層序（圖頁同序），
    不排名。每一則都歸到一格：碰到層，或 `impact()` 的缺席字彙（沒點名、只碰到樞紐、什麼都沒碰到），或只碰到敘事／在盯條件——
    格數加起來＝當天那一批（INV-3）。`language_gap` 與分格重疊，另計。"""
    if impact_doc is None:
        return {"absence": {"kind": "upstream_unavailable",
                            "reason": f"impact_{day.isoformat()}.json 不在——每日摘要的準備那一步今天沒跑，對照沒寫出來"},
                "groups": [], "counts": {}}
    if impact_doc.get("error"):
        return {"absence": {"kind": "upstream_unavailable",
                            "reason": f"對照今天載不起來（{impact_doc.get('error')}），每日摘要照跑、這一塊沒有"},
                "groups": [], "counts": {}}
    counts = dict.fromkeys(TOUCH_COUNT_KEYS, 0)
    groups: dict[str, list[dict[str, Any]]] = {}
    for row in impact_doc.get("rows") or ():
        lead_id = str(row.get("lead_id") or "")
        counts["leads"] += 1
        counts["language_gap"] += bool(row.get("language_gap"))
        nodes = sorted(set(row.get("readings") or {}) | {str(n) for n in row.get("nodes_named") or ()})
        if not nodes:
            kind = row.get("absence_kind")
            counts[kind if kind in ("no_entities", "hub_only", "untouched") else "other_only"] += 1
            continue
        counts["layer"] += 1
        # 封存的查核須保留整句限制與反證，不能只截到第一個句號。
        text = row["title"] if sealed else lead_sentence(leads.get(lead_id), row.get("title"))
        item = {"lead_id": lead_id, "short": lead_id[:13], "text": text}
        for node in nodes:
            groups.setdefault(node, []).append(item)
    order = {str(n): i for i, n in enumerate(layer_order)}
    out = [{"node": node, "name": layer_names.get(node) or node, "count": len(items), "leads": items}
           for node, items in sorted(groups.items(), key=lambda kv: (order.get(kv[0], len(order)), kv[0]))]
    return {"absence": None, "groups": out, "counts": counts, "date": impact_doc.get("date")}


def missing_layer_block(leads: Mapping[str, Mapping[str, Any]] | None, *,
                        layer_names: Mapping[str, str],
                        decisions: Mapping[str, Mapping[str, Any]] | None = None,
                        decisions_problem: str | None = None,
                        gate_cfg: Mapping[str, Any] | None = None,
                        gate_problem: str | None = None,
                        proposals: Sequence[Mapping[str, Any]] | None = None,
                        proposals_problem: str | None = None) -> dict[str, Any]:
    """**純函式**。仍在停放（`status == parked`）、登記了 `missing_layer_name` 的線索照層名分組（空白與大小寫不分）：
    幾則、最新一則的首見日、幾個不同來源、最新的一兩則標題。某一層入圖、線索離開停放，它就從這裡消失——**不鑄號、不排名**；
    組的次序照最新一則的首見日（新的先），同日照名字。

    不拆（2026-12-10 讀②修正 C；`engine_b.missing_layers`）：`decisions`＝每一層最後一次的決定（鍵是 `layer_key`）。
    最後一次是「不拆」、而且之後沒有新線索點名它 → 收起來，只進 `declined`（一句「已說不拆 N 層」）；之後又有新線索 →
    列回來重問，`reask` 帶上次不拆的日子、理由與之後來了幾則。`decisions_problem`＝不拆紀錄讀不到：全部照列並說一句。
    同日加「拆」（已排研究）：那一層不再等你說，收進 `queued`（名字、日子、研究題與它現在的狀態）。分組與處境判定是
    `engine_b.missing_layers.parked_groups`／`standing` 一份，短版 ③ 同一支（L16）。

    缺層閉環（Phase 9D Step 9D.5；`daily` kind 只多欄位、不改結構，不升版）：等你說的層再照門檻分（`awaiting_split`，短版 ③ 同一支）——
    **沒過門檻的只計數**（`below_threshold`，不列名）；過了的照列，帶 `gate`（白話）與 `pq2`（系統鑄的拆層提案編號）或
    `go_unclaimed`（go 了、研究 session 還沒登記研究題）；兩個都沒有＝還沒鑄號（同時最多 2 題）。`gate_cfg` 為 None＝門檻讀不到
    或沒給：全部照列（`gate_problem` 有值就說一句）。「不養」（拆過、研究題都到終局而沒有入圖或備包）併進 `declined`，
    每一列帶 `decision`。`proposals`＝待辦池裡的拆層提案（None＝池讀不到：照列、不標編號、說一句）。"""
    from engine_b.missing_layers import awaiting_split, parked_groups, standing

    if leads is None:
        return {"absence": {"kind": "upstream_unavailable", "reason": "lead 登記讀不到"}, "groups": [], "tagged": 0,
                "declined": [], "queued": [], "below_threshold": 0}
    split = awaiting_split(leads, decisions, gate_cfg, proposals)
    listed = {row["key"]: row for row in split["passed"]}
    out = []
    declined = []
    queued = []
    for key, group in parked_groups(leads).items():
        rows = group["rows"]
        decision = (decisions or {}).get(key)
        kind, fresh = standing(decision, rows)
        if kind in ("declined", "closed"):
            declined.append({"name": group["name"], "count": len(rows), "at": str(decision.get("at"))[:10],
                             "why": decision.get("why"), "decision": decision.get("decision")})
            continue
        if kind == "queued":
            queued.append({"name": group["name"], "count": len(rows), "at": str(decision.get("at"))[:10],
                           "why": decision.get("why"),
                           "leads": [{"short": str(x)[:13], "status": (leads.get(x) or {}).get("status") or "不在登記"}
                                     for x in decision.get("leads") or []]})
            continue
        mark = listed.get(key)
        if mark is None:
            continue                                   # 沒過門檻：只進 below_threshold 的數
        out.append({
            "gate": mark.get("gate"), "pq2": mark.get("pq2"), "go_unclaimed": mark.get("go_unclaimed"),
            "name": group["name"],
            "parents": [{"node": p, "name": layer_names.get(p) or p} for p in sorted(group["parents"])],
            "count": len(rows), "latest": rows[0][0] or None,
            "sources": len({str(r[2].get("source") or "") for r in rows}),
            "titles": [{"short": r[1][:13], "text": lead_sentence(r[2])} for r in rows[:MISSING_LAYER_TITLES]],
            "reask": (None if fresh is None else
                      {"at": str(decision.get("at"))[:10], "why": decision.get("why"), "new_since": fresh}),
        })
    out.sort(key=lambda g: (g["latest"] or "", g["name"]), reverse=True)
    declined.sort(key=lambda g: g["name"])
    queued.sort(key=lambda g: g["name"])
    note = ("過門檻的層（不同來源至少 2 家，或一則買方資本承諾的一手）系統自動鑄成拆層提案、同時最多 2 題，在「待你決定」回 go／drop；"
            "沒過門檻的只計數。你也可以直接點名：回「拆 X」排進研究（登記「誰供應這一層」的研究題）、回「X 不拆」收起來"
            "（之後有新線索點名同一層才列回來）")
    if decisions_problem:
        note += f"（⚠ 拆／不拆的紀錄讀不到：{decisions_problem}——這一次全部照列）"
    if gate_problem:
        note += f"（⚠ 門檻設定讀不到：{gate_problem}——這一次全部照列）"
    if proposals_problem:
        note += f"（⚠ 待辦池讀不到：{proposals_problem}——拆層提案的編號這一次不標）"
    return {"absence": None, "groups": out, "tagged": sum(g["count"] for g in out), "declined": declined,
            "queued": queued, "below_threshold": len(split["below"]), "note": note}


def layer_names_from(layers: Iterable[Mapping[str, Any]]) -> tuple[dict[str, str], list[str]]:
    """結構表 artifact 的 `layers` → (節點 → 名字, 層序)。"""
    names: dict[str, str] = {}
    order: list[str] = []
    for layer in layers:
        node = str(layer.get("id") or "")
        if node:
            names[node] = str(layer.get("name") or node)
            order.append(node)
    return names, order


def build_daily_artifact(*, day: date, brief_md: str | None,
                         digest: Mapping[str, Any] | None = None, radar_summary: Mapping[str, Any] | None = None,
                         touched: Mapping[str, Any] | None = None, missing_layers: Mapping[str, Any] | None = None,
                         generated_at: datetime | None = None, early_cards=None, research_updates=None) -> dict[str, Any]:
    """**純函式**。短版讀不到就寫明缺席（L16：由產生缺席的這一端宣告），不是空字串。兩個新區塊沒給＝缺席，不是「今天沒有」。"""
    stamp = (generated_at or datetime.now(timezone.utc)).astimezone(timezone.utc)
    brief = ({"markdown": brief_md, "absence": None} if brief_md else
             {"markdown": None, "absence": {"kind": "upstream_unavailable",
                                            "reason": f"brief_{day.isoformat()}.md 不在——短版今天沒寫出來"
                                                      "（心跳沒帶 --brief-out，或 ⑱ 沒跑）"}})
    payload: dict[str, Any] = {
        "schema_version": STATE_SCHEMA_VERSIONS["daily"],
        "kind": "daily",
        "title": f"每日：{day.isoformat()}",
        "generated_at": stamp.isoformat(),
        "as_of": day.isoformat(),
        "point_in_time": {"mode": "current", "as_of": day.isoformat()},
        "authority": {"function": "crons.heartbeat ⑱ 寫的短版（crons/daily_brief.py）＋ engine_b.digest（每日摘要）"
                                  "＋ engine_b.radar（收據）",
                      "command": "python -m webapp materialize --daily",
                      "note": "照抄 daily 當天寫下的檔；本層不重算、不判讀。"},
        "brief": brief,
        "early_cards": dict(early_cards or {}),
        "research_updates": dict(research_updates or {}),
        "digest": {"summary": dict((digest or {}).get("summary") or {}), "present": digest is not None},
        "radar": dict(radar_summary or {}),
        "touched": dict(touched) if touched is not None else {
            "absence": {"kind": "upstream_unavailable", "reason": "這一輪沒算「碰到哪一層」"}, "groups": [], "counts": {}},
        "missing_layers": dict(missing_layers) if missing_layers is not None else {
            "absence": {"kind": "upstream_unavailable", "reason": "這一輪沒算「圖上還沒有的層」"}, "groups": [], "tagged": 0},
        "this_is_not": list(DAILY_THIS_IS_NOT),
        "materializer": {"version": DAILY_MATERIALIZER_VERSION,
                         "python": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
                         "note": "artifact 是 derived cache，不是 authority——刪掉重跑就會回來（L10）"},
    }
    payload["freshness_identity"] = state_freshness_identity(
        kind="daily", as_of=day.isoformat(),
        identity={"day": day.isoformat(), "brief": bool(brief_md), "digest": digest is not None,
                  "touched": touched is not None and not (touched or {}).get("absence"),
                  "missing_layers": missing_layers is not None and not (missing_layers or {}).get("absence")})
    payload["content_digest"] = canonical_digest(payload)
    return payload


__all__ = ["DAILY_MATERIALIZER_VERSION", "DAILY_THIS_IS_NOT", "MISSING_LAYER_TITLES", "SENTENCE_CHARS", "TOUCH_COUNT_KEYS",
           "build_daily_artifact", "layer_names_from", "lead_sentence", "missing_layer_block", "touched_block"]

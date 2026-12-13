"""發現地圖的 state artifact（Phase 9D Step 9D.3）：成績單頁「誰在指路」那一段，和它下面的「最早提到它的管道」小表。

地圖本身由 `engine_b.discovery_map.build` 導出（來源人 × 層、開獎、早幾天、Path Finder）——本層只把它包成 state artifact，不重算。
小表：追蹤表每一檔對到 lead registry 裡最早一則具名它的線索（`scripts/outcome_if_settled_today.first_named_by`——追蹤表 paper 線那一欄
用的同一支，照 `first_seen` 取最早），照來源家族分組，每組只印檔數與追蹤表既有的 power-law 三量
（`power_law_aggregate`，同一支函式分組重算；**不另寫報酬算法、不取價**——報酬照抄追蹤表 artifact 已算好的）。
一組量得到報酬的不到 `MIN_SAMPLE` 檔只印檔數。**不排名**：組照 `CHANNEL_FAMILIES` 的固定順序，「對不到」排第一列（plan L11-6 第④問）。
"""
from __future__ import annotations

import sys
from datetime import date, datetime, timezone
from typing import Any, Callable, Mapping, Sequence

from .contracts import STATE_SCHEMA_VERSIONS, canonical_digest, state_freshness_identity

DISCOVERY_MAP_MATERIALIZER_VERSION = "webapp-materialize-discovery-map/1"

#: 一組量得到報酬的檔數不到這個數只印檔數（與地圖的 `MIN_SAMPLE` 同一條：樣本不足時量到的是倖存者）。
MIN_SAMPLE = 5

#: 來源家族（封閉字彙，順序就是表的列序）。「對不到」＝lead registry 裡沒有任何一則具名它（或這一列沒有 company_id）。
CHANNEL_FAMILIES: tuple[tuple[str, str], ...] = (
    ("unmatched", "沒有線索點名過"), ("x", "X"), ("radar", "雷達"), ("primary_feed", "一手 feed"), ("directed", "你點名"),
    ("decompose", "拆層"), ("graph_walk", "走圖"), ("other", "其他"),
)
#: 線索 `source` 的前綴 → 家族。沒列的歸「其他」（Yahoo 新聞、題材掃描、早期一次性題號等）。
_PREFIX_FAMILY: Mapping[str, str] = {
    "x": "x", "web_radar": "radar",
    "edgar": "primary_feed", "sec": "primary_feed", "mops": "primary_feed", "mfn": "primary_feed",
    "sivers": "primary_feed", "official": "primary_feed", "iqe": "primary_feed",
    "directed": "directed", "user_shared": "directed",
    "decompose": "decompose", "system_decompose": "decompose", "system-decompose": "decompose",
    "graph_walk": "graph_walk",
}
#: 小表算哪幾條追蹤表的線（各自一張、分母分開——追蹤表本來的規則）。live 只有幾檔、報酬欄形狀不同，不分組。
CHANNEL_LANES: tuple[tuple[str, str], ...] = (("paper", "寫下判斷那天起算（paper）"), ("history", "入圖那天起算（history）"))

DISCOVERY_MAP_THIS_IS_NOT: tuple[str, ...] = (
    "不是帳號排名：人照代號字母序、層照第一次指到的日子；沒有總分、沒有名次。",
    "「證實」不是「他對了」：線索追到一手或連到的等待被判觸及就算——多層貼文會讓每一層都算證實（每列印證實它的貼文對到幾層）。",
    "「最早提到」不等於「因為它才挖」：小表用的是我們第一次登記那則線索的日子（first_seen），不是貼文或文件的發布日。",
)


def channel_family(source: Any) -> str:
    """線索 `source` → 來源家族的鍵。早期一次性題號（`decompose-800vdc-2026-09-03`、`coverage-gap-…`、`user-approved-…`）照前綴歸。"""
    prefix = str(source or "").split(":", 1)[0]
    if prefix in _PREFIX_FAMILY:
        return _PREFIX_FAMILY[prefix]
    if prefix.startswith("decompose"):
        return "decompose"
    if prefix.startswith("coverage-gap"):       # 走圖的前身（覆蓋掃描，Phase 2 Step 2.6 改名）
        return "graph_walk"
    if prefix.startswith("user-approved"):
        return "directed"
    return "other"


def _dated(row: Mapping[str, Any]) -> dict[str, Any]:
    """追蹤表 artifact 的日期是字串；`power_law_aggregate` 要 `date` 算持有天數。只換這兩格，其餘照抄。"""
    out = dict(row)
    for key in ("anchor_date", "current_date"):
        raw = row.get(key)
        try:
            out[key] = date.fromisoformat(str(raw)[:10]) if raw else None
        except ValueError:
            out[key] = None
    return out


def _lane_rows(positions: Mapping[str, Any], lane: str) -> list[Mapping[str, Any]]:
    if lane == "paper":
        return list(((positions.get("lanes") or {}).get("paper") or {}).get("rows") or ())
    return list(positions.get("rows") or ())          # history 住頂層 rows（`lanes.history.rows_in == "rows"`）


def channel_table(positions: Mapping[str, Any], leads: Mapping[str, Mapping[str, Any]], *,
                  first_named_by: Callable[[str | None, Mapping[str, Mapping[str, Any]]], Mapping[str, Any] | None],
                  power_law_aggregate: Callable[..., Mapping[str, Any]]) -> dict[str, Any]:
    """**純函式**（兩支追蹤表的函式由呼叫端注入）。每條線一張表、每個家族一列（0 也印）；每列帶成員（代號、線索、來源、登記日）供查核。"""
    lanes = []
    for lane, label in CHANNEL_LANES:
        rows = _lane_rows(positions, lane)
        members: dict[str, list[dict[str, Any]]] = {key: [] for key, _label in CHANNEL_FAMILIES}
        for row in rows:
            named = first_named_by(row.get("company_id"), leads) if row.get("company_id") else None
            family = channel_family(named.get("source")) if named else "unmatched"
            members[family].append({"row": row, "ticker": row.get("ticker"),
                                    "lead_id": (named or {}).get("lead_id"), "source": (named or {}).get("source"),
                                    "first_seen": (named or {}).get("first_seen")})
        groups = []
        for key, group_label in CHANNEL_FAMILIES:
            group = members[key]
            entry: dict[str, Any] = {"key": key, "label": group_label, "n": len(group),
                                     "members": [{k: m[k] for k in ("ticker", "lead_id", "source", "first_seen")}
                                                 for m in group],
                                     "measured": sum(m["row"].get("absolute_return") is not None for m in group),
                                     "power_law": None}
            entry["insufficient"] = entry["measured"] < MIN_SAMPLE
            if not entry["insufficient"]:
                # 照抄追蹤表同一支函式的輸出（鍵不改名、不另挑）；只拿掉每一組都一樣的已知偏差那三句（追蹤表頁已印）
                power = power_law_aggregate([_dated(m["row"]) for m in group], lane=lane)
                entry["power_law"] = {k: v for k, v in power.items() if k != "known_biases"}
            groups.append(entry)
        lanes.append({"lane": lane, "label": label, "n": len(rows), "groups": groups})
    return {"lanes": lanes, "date_used": "first_seen",
            "skipped": {"live": "真實部位只有幾檔、報酬欄是 live_return（形狀不同），不分組"},
            "absence": None}


def build_discovery_map_artifact(map_payload: Mapping[str, Any], *, channels: Mapping[str, Any],
                                 generated_at: datetime | None = None,
                                 scout: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """**純函式**：`engine_b.discovery_map.build` 的輸出＋管道小表 → state artifact。地圖的鍵照抄，不重算。
    `scout`（2026-12-13）：找帳號的現況（`engine_b.source_scout.page_summary`：影子試用哪幾個、倒著查的計數）——照抄；
    沒給＝這份 artifact 沒有那一塊（畫面那一行不印）。"""
    stamp = (generated_at or datetime.now(timezone.utc)).astimezone(timezone.utc)
    body = {k: v for k, v in map_payload.items() if k not in ("schema", "generated_at")}
    payload: dict[str, Any] = {
        "schema_version": STATE_SCHEMA_VERSIONS["discovery_map"],
        "kind": "discovery_map",
        "title": "誰在指路：發現地圖",
        "generated_at": stamp.isoformat(),
        "as_of": None,
        # INV-6：線索、等待、缺層帳與圖都只有現在的——as-of 視角在 CLI 那一層明確拒絕
        "point_in_time": {"as_of": None, "mode": "current"},
        "authority": {"function": "engine_b.discovery_map.build（lead registry、等待 registry、缺層帳、圖的節點建立日；唯讀）"
                                  "＋webapp.discovery_map.channel_table（追蹤表 artifact、lead registry；唯讀）",
                      "command": "python -m webapp materialize --discovery-map",
                      "note": "純導出、可重建，不是新的 authority：不寫任何 registry、不 gate、不濾任何線索、不取價。"},
        "map_schema": map_payload.get("schema"),
        **body,
        "channels": dict(channels),
        "scout": dict(scout) if scout is not None else None,
        "this_is_not": list(DISCOVERY_MAP_THIS_IS_NOT),
        "materializer": {"version": DISCOVERY_MAP_MATERIALIZER_VERSION,
                         "python": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
                         "note": "artifact 是 derived cache，不是 authority——刪掉重跑就會回來（L10）"},
    }
    people: Sequence[Mapping[str, Any]] = payload.get("people") or ()
    payload["freshness_identity"] = state_freshness_identity(
        kind="discovery_map", as_of=None,
        identity={"counts": payload.get("counts"),
                  "people": [[p.get("handle"), p.get("posts"), p.get("layers"), p.get("outcomes_rows")] for p in people],
                  "channels": ((channels.get("absence") or {}).get("kind") if channels.get("absence") else
                               [[lane.get("lane"), [[g.get("key"), g.get("n"), g.get("measured")]
                                                    for g in lane.get("groups") or ()]]
                                for lane in channels.get("lanes") or ()])})
    payload["content_digest"] = canonical_digest(payload)
    return payload


__all__ = ["CHANNEL_FAMILIES", "CHANNEL_LANES", "DISCOVERY_MAP_MATERIALIZER_VERSION", "DISCOVERY_MAP_THIS_IS_NOT",
           "MIN_SAMPLE", "build_discovery_map_artifact", "channel_family", "channel_table"]

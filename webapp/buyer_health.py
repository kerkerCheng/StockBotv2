"""大買家健康度條（Phase 9C Step 9C.4；plan §0.2）的 state artifact：首頁最上面一條，印現行題材的需求錨序列。

照抄 `alpha.providers.demand_anchor.anchor_context` 的每一條序列（`config/demand_anchor_series.json`：雲端四大現金資本支出合計、
NVIDIA 營收、Oracle 資本支出、CoreWeave 資本支出）——各自最新一季的值、年增、可知日，與它之後那一季還缺哪一家。
它回答「需求那一頭還在不在長」，全 APP 只有這一份（個股頁不再各帶一份）。**只印不判：不亮燈、不合成一個數、不給動作**
（AGENTS：需求錨大買家只進大買家健康度觀測）。取數與組法都在 `alpha.demand_anchor`，本層不重算。
"""
from __future__ import annotations

import sys
from datetime import date, datetime, timedelta, timezone
from typing import Any, Mapping

from .contracts import STATE_SCHEMA_VERSIONS, canonical_digest, state_freshness_identity

BUYER_HEALTH_MATERIALIZER_VERSION = "webapp-materialize-buyer-health/1"

BUYER_HEALTH_THIS_IS_NOT: tuple[str, ...] = (
    "不是健康分數：只印每一條序列各自的最新一季、年增、可知日與缺哪一家；不亮燈、不合成一個數、不給動作。",
    "不是需求的全部：每一條都是代理（見那一條的說明）——資本支出含非 AI、不含融資租賃；OpenAI、xAI 私有沒有申報值，"
    "融資型買家只到「已知至少」。",
)


def value_text(value: Any, currency: str) -> str | None:
    """申報值換成人讀的字（「1,000 億美元」）。換算在物化端做——前端不對研究數字做算術（`tests/test_webapp_api.py`）。"""
    if not isinstance(value, (int, float)):
        return None
    unit = " 億美元" if currency == "USD" else f" 億 {currency}"
    return f"{round(value / 1e8):,}{unit}"


#: 一季約幾天（推下一季期末用；52／53 週會計年與曆季都在 ±7 天內）。
QUARTER_DAYS = 91
#: 下一季期末過了幾天還沒有申報值就照實寫「還缺」：大型加速申報人 10-Q 的申報期限（40 天）。只陳述「還沒有申報值」，
#: 不判定逾期——年報（10-K 是 60 天）那一季在第 40–60 天也會這樣寫，那句話照樣是真的。
NEXT_FILING_DAYS = 40


def series_row(series: Mapping[str, Any], *, today: date | None = None) -> dict[str, Any]:
    """一條序列 → 健康度條的一格。最新一季＝`points` 最後一點（依期末升序）；「還缺」＝它的下一季為什麼沒有值
    （多家加總時缺哪幾家；as-of 那天還沒申報）——比它舊的缺口不算（那一季已經有人補上或永遠缺，不是在等）。
    下一季**一家都還沒報**時序列裡沒有缺口可抄（單一公司的序列永遠如此）：期末過了 `NEXT_FILING_DAYS` 天還沒有申報值，
    就照實寫還缺誰（2026-12-09 NVIDIA 遞了 NT 10-Q、10 月那一季沒申報，條上原本只印舊的一季，看起來跟正常一樣——L13）。
    **純選取**：值、年增、可知日都照抄序列，不重算。"""
    points = [p for p in series.get("points") or () if isinstance(p, Mapping)]
    last = points[-1] if points else None
    currency = str(series.get("currency") or "USD")
    latest = ({"period": last.get("period"), "value": last.get("value"),
               "value_text": value_text(last.get("value"), currency), "yoy": last.get("yoy"),
               "known_on": last.get("known_on")} if last is not None else None)
    newer = [g for g in series.get("gaps") or () if isinstance(g, Mapping) and g.get("period")
             and (latest is None or str(g["period"]) > str(latest["period"]))]
    pending = newer[0] if newer else None          # 最新一季的下一季（gaps 依期別升序）——卡住下一個點的就是它
    if pending is None and last is not None and today is not None and last.get("period_end"):
        next_end = date.fromisoformat(str(last["period_end"])[:10]) + timedelta(days=QUARTER_DAYS)
        if today > next_end + timedelta(days=NEXT_FILING_DAYS):
            who = [str(c["ticker"]) for c in series.get("components") or () if isinstance(c, Mapping) and c.get("ticker")]
            pending = {"period": f"約 {next_end.isoformat()}", "missing": who,
                       "reason": f"下一季期末約 {next_end.isoformat()}，過了 {NEXT_FILING_DAYS} 天（大型申報人 10-Q 的期限）"
                                 "還沒有申報值"}
    return {
        "key": series.get("key"),
        "label": series.get("label") or series.get("key"),
        "proxy": series.get("proxy") or "",
        "currency": series.get("currency") or "USD",
        "latest": latest,
        "pending": ({"period": pending.get("period"), "missing": list(pending.get("missing") or ()),
                     "reason": pending.get("reason")} if pending is not None else None),
        "absence": dict(series["absence"]) if isinstance(series.get("absence"), Mapping) else None,
    }


def build_buyer_health_artifact(anchor_ctx: Mapping[str, Any], *, as_of: date | None = None,
                                generated_at: datetime | None = None) -> dict[str, Any]:
    """**純函式**。需求錨整份讀不到（Engine C 或設定）就寫明缺席（L16：由產生缺席的這一端宣告），不回空列冒充「沒有成長」。"""
    stamp = (generated_at or datetime.now(timezone.utc)).astimezone(timezone.utc)
    absence = dict(anchor_ctx["absence"]) if isinstance(anchor_ctx.get("absence"), Mapping) else None
    order = list(((anchor_ctx.get("config") or {}).get("series") or {}))
    series = anchor_ctx.get("series") or {}
    today = as_of or stamp.astimezone().date()       # 「下一季還沒申報」看的是視角那一天
    rows = [series_row(series[key], today=today) for key in order if isinstance(series.get(key), Mapping)]
    payload: dict[str, Any] = {
        "schema_version": STATE_SCHEMA_VERSIONS["buyer_health"],
        "kind": "buyer_health",
        "title": "大買家健康度條：需求那一頭還在不在長",
        "generated_at": stamp.isoformat(),
        "as_of": as_of.isoformat() if as_of else None,
        "point_in_time": {"as_of": as_of.isoformat() if as_of else None, "mode": "as_of" if as_of else "current"},
        "authority": {"function": "alpha.providers.demand_anchor.anchor_context（Engine C 申報值；組法 alpha.demand_anchor）",
                      "command": "python -m webapp materialize --buyer-health",
                      "note": "照抄需求錨序列；可知日＝最早的申報日、多家加總取最晚的那一家（INV-6）。本層不重算、不判讀。"},
        "rows": rows,
        "absence": absence,
        "this_is_not": list(BUYER_HEALTH_THIS_IS_NOT),
        "materializer": {"version": BUYER_HEALTH_MATERIALIZER_VERSION,
                         "python": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
                         "note": "artifact 是 derived cache，不是 authority——刪掉重跑就會回來（L10）"},
    }
    payload["freshness_identity"] = state_freshness_identity(
        kind="buyer_health", as_of=payload["as_of"],
        identity={"rows": [[r["key"], (r["latest"] or {}).get("period"), (r["latest"] or {}).get("value"),
                            (r["pending"] or {}).get("period"), (r["pending"] or {}).get("missing")] for r in rows],
                  "absence": (absence or {}).get("kind")})
    payload["content_digest"] = canonical_digest(payload)
    return payload


__all__ = ["BUYER_HEALTH_MATERIALIZER_VERSION", "BUYER_HEALTH_THIS_IS_NOT", "build_buyer_health_artifact", "series_row",
           "value_text"]

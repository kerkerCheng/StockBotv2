"""舊五軸 assessment 的軸名——**凍結字彙，唯一定義**。

`AXES` 已凍進舊店所有既有 payload（舊店凍結唯讀），讀歷史紀錄的人要認得這五個名字；
次序曾是最弱軸的 tie-break，所以它是 contract 不是 taxonomy——不新增、不改序。

2026-12-12（Phase 9D Step 9D.7）：最後一個程式讀者（舊五軸→新五 score 的轉換器）退役，
最弱軸判定、tie-break 鍵與每軸研究提示隨它刪掉；收斂歷史見 git log 與
`docs/solutions/architecture-patterns/closed-vocabulary-registry.md`。
"""
from __future__ import annotations

__all__ = ["AXES"]

AXES = (
    "source_reliability",
    "technical_causal_link",
    "commercial_maturity",
    "financial_resilience",
    "valuation_payoff",
)

"""Decision Lab v1 的 immutable domain records——舊店凍結後只剩讀取端還在用的那一個。

2026-12-12（Phase 9D Step 9D.7）：研究完整度三態、注意力兩態、終態集合與其餘 record 類別
隨沒有呼叫端的寫入方法一起刪；字彙的歷史與事發見 git log 與
`docs/solutions/architecture-patterns/lifecycle-terminal-verbs.md`。
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class LifecycleResult:
    cohort_id: str
    epoch: int
    status: str
    review_due_at: str | None
    lifecycle_event_id: str | None

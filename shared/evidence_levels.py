"""證據充分度的三階序數——**唯一定義**。

程式讀者只剩 `alpha/levels.py`（序數→上限、序數位置；`alpha/evidence_quality.py` 與
`alpha/contracts.py` 經由它讀）。
2026-09-04 之前另一層各存一份逐字相同的 tuple、靠一句註解維持同步而沒有測試守，
所以搬到這裡；`tests/test_alpha_evidence_quality.py` 用 `is` 而不是 `==` 斷言
`alpha/levels.py` 拿到的是同一個物件——那才證明是同一份，不是又抄了一次（L16 第 3 點）。
"""
from __future__ import annotations

from typing import Final

__all__ = ["LEVELS"]

#: 三階序數，由弱到強。次序本身有意義（`LEVELS.index()` 是排序鍵），
#: 所以這是 **contract 不是 taxonomy**——新增一階要同時決定它在每個消費端的行為，
#: 不是「加一列設定就好」。
LEVELS: Final[tuple[str, ...]] = ("unknown", "bounded_hypothesis", "corroborated")

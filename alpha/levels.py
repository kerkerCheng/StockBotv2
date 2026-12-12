"""序數等級與分數的唯一換算表。

## 為什麼要獨立成一個模組

證據充分度用「三階序數」表達（`unknown` / `bounded_hypothesis` /
`corroborated`），而 `Score` 用 0..1 的浮點數。**換算表只能有一份**——
散在模型與測試裡就會漂移（L16：分類有 SSOT 時要讓它跟著資料走）。
（2026-12-12 Phase 9D.7：舊五軸轉換器 `legacy_axes` 退役，序數→分數那張表隨它刪掉；
剩下的是序數→上限與序數位置。）

## ⚠ 這些浮點數是**序數佔位值，不是量測結果**

`0.0 / 0.5 / 0.85` 只保證**次序正確**，不保證「corroborated 的信心是
bounded_hypothesis 的 1.7 倍」。它們存在的唯一理由是新契約用連續值表達分數。

依 L14：**任何依賴這些數值大小（而非次序）的機制，上線前必須先被量測。**
目前唯一的消費者是 `ordering_key()` 的字典序比較——那只用到次序，所以安全。
若日後有人拿它們做加權、內插或期望值計算，那是一個新機制，要先過 L14。
"""
from __future__ import annotations

from typing import Final

from shared.evidence_levels import LEVELS

from .errors import ContractViolation

# `LEVELS` 自 2026-09-04 起是 `shared/evidence_levels.py` 的**同一個物件**，
# 不是逐字相同的第二份。原本兩邊各存一份、靠一句註解維持同步，而沒有任何測試守它
# ——漂了不會報錯，只會讓上限換算與等級比較悄悄變了
# （L16 第 3 點：字彙一旦有行為後果就必須被強制；守它的是
# `tests/test_alpha_evidence_quality.py::test_the_three_level_ordinal_has_exactly_one_definition`）。
__all__ = ["LEVELS", "LEVEL_SCALE_VERSION", "level_to_ceiling"]

#: 序數 → 上限。**版本化**：改動它就是改動上限，必須答出「幾筆分數會變」。
LEVEL_SCALE_VERSION: Final[str] = "ordinal-v1"

#: `unknown` 當成**上限**時是 `0.0`（什麼都撐不住）；當成分數時它是「不知道」，
#: 不是 0（L12：同一個等級在兩種用途下語意不同）。
_LEVEL_TO_CEILING: Final[dict[str, float]] = {
    "unknown": 0.0,
    "bounded_hypothesis": 0.5,
    "corroborated": 0.85,
}


def level_to_ceiling(level: str) -> float:
    """序數 → 上限。`unknown` 回 `0.0`（這組證據什麼都撐不住）。"""
    if level not in _LEVEL_TO_CEILING:
        raise ContractViolation(f"未登記的等級：{level!r}；已知 {LEVELS}")
    return _LEVEL_TO_CEILING[level]


def level_rank(level: str) -> int:
    """序數的位置。未登記一律視為最弱——寧可多提醒，也不要讓拼錯看起來很強。"""
    return LEVELS.index(level) if level in LEVELS else -1

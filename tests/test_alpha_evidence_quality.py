"""證據品質：L8 的獨立來源計數、上限的契約、序數只有一份。

2026-12-12（Phase 9D Step 9D.7）自 `tests/test_alpha_legacy_conversion.py` 搬來：
舊五軸轉換器退役時，那份測試裡守的是轉換器的部分跟著刪，守活程式的四條留在這裡；
另補一條「三階序數是同一個物件」——原本守它的 `tests/test_weakest_axis.py`
在 Phase 0 已刪，`scripts/verify_test_nonvacuity.py` 的突變指著不存在的測試。
"""
from __future__ import annotations

import pytest

from alpha.contracts import EvidenceQuality
from alpha.errors import ContractViolation
from alpha.evidence_quality import assess_evidence_quality
from alpha.testing import evidence


def test_independent_origins_follow_l8_thresholds() -> None:
    """L8：多文件入圖前至少 3 個不同 `origin_entity`；供應商自報不算獨立佐證。"""
    three = assess_evidence_quality([
        evidence("a", origin_entity="co:coherent"),
        evidence("b", origin_entity="co:nvidia"),
        evidence("c", origin_entity="reuters"),
    ])
    assert three.level == "corroborated" and three.independent_origins == 3

    one = assess_evidence_quality([
        evidence("a", origin_entity="co:coherent"),
        evidence("b", origin_entity="co:coherent"),   # 同一來源不累加
    ])
    assert one.level == "unknown" and one.independent_origins == 1
    assert "自報" in one.reason


def test_refs_without_origin_are_counted_but_do_not_vouch() -> None:
    """沒有 `origin_entity` 的引用不計入獨立性，**也不因此被丟掉**（L11-5 的形狀）。"""
    quality = assess_evidence_quality([
        evidence("a", origin_entity=None),
        evidence("b", origin_entity=None),
    ])
    assert quality.independent_origins == 0
    assert quality.total_refs == 2          # 仍在帳上


def test_downgrade_reason_must_match_the_numbers() -> None:
    """契約層強制：**宣稱被證據上限壓過，數值就必須真的被壓過。**

    上限是**逐軸**的（`quality.apply()` 在 `structural_score` 與 `compose_signal`
    各自呼叫），生效證據留在 `Score.downgrade_reason`。契約層能檢查的、也該檢查的，
    是**理由與數值一致**（L12：因果不得被截斷），不是拿一個全域值當閘門。
    逐軸上限本身由 `tests/test_alpha_vertical_slice.py::test_ceiling_is_applied_per_axis_not_globally` 守著。
    """
    from alpha.contracts import Score
    from tests.test_alpha_contracts import build_signal

    # 宣稱被上限壓過，但 effective == declared → 矛盾，必須拒收
    with pytest.raises(ContractViolation, match="降級理由與數值不一致"):
        build_signal(structural_score=Score(
            0.5, 0.5, "ct_structural",
            downgrade_reason="evidence_quality_ceiling"))


def test_context_wide_quality_is_informational_not_a_gate() -> None:
    """`AlphaSignal.evidence_quality` 是**整體摘要**，不是任何軸的閘門。

    把它當閘門就是同一個表示承載兩種語意（L12）——而且會產生「弱軸拖累好軸」的實測後果。
    """
    from tests.test_alpha_contracts import build_signal

    signal = build_signal(evidence_quality=EvidenceQuality(
        level="unknown", independent_origins=0, best_tier=None,
        total_refs=0, reason="沒有可辨識的獨立來源"))
    # ceiling 是 0，但各軸分數（0.94 等）**不受影響**——因為它們有自己的證據
    assert signal.evidence_quality.ceiling == 0.0
    assert signal.structural_score.effective == 0.94


def test_the_three_level_ordinal_has_exactly_one_definition() -> None:
    """`alpha/levels.py` 的 `LEVELS` 必須是 `shared/evidence_levels.py` 的**同一個物件**。

    用 `is` 不用 `==`：抄第二份當下值剛好一樣，`==` 會過；漂掉時不報錯，
    只會讓上限換算與等級比較悄悄變了（L16 第 3 點）。
    """
    from alpha import levels
    from shared import evidence_levels

    assert levels.LEVELS is evidence_levels.LEVELS

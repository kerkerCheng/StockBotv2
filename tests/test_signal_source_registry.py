"""訊號來源登記表（`engine_b/signal_source_registry.py`）的守門測試。

2026-12-12（Phase 9D Step 9D.3）：原住 `tests/test_account_scorecard.py`；舊帳號計分表連同那個測試檔拆掉時，
登記表本身還活著（harvest 讀它），守它的判準逐條搬來這裡、一條不刪、斷言逐字不變。
"""
from __future__ import annotations

import json

import pytest

from engine_b import signal_source_registry as ssr


def _write_registry(tmp_path, sources):
    path = tmp_path / "signal_sources.json"
    path.write_text(json.dumps({"version": 1, "schema_version": 2, "sources": sources},
                               ensure_ascii=False), encoding="utf-8")
    return path


def test_tier_is_a_closed_vocabulary(tmp_path) -> None:
    """打錯的 tier 必須在載入時就爆——字彙一旦有行為後果就必須被強制（L16-3）。"""
    path = _write_registry(tmp_path, [
        {"source_id": "a", "status": "active", "tier": "trusted_ish",
         "research_priority": 1, "auto_capture": True}])
    with pytest.raises(ssr.SignalSourceRegistryError, match="tier 未登記"):
        ssr.load(path)


def test_missing_tier_is_not_silently_allowed(tmp_path) -> None:
    """未宣告不得預設放行——那會讓新帳號安靜地拿到它沒被授予的信任。"""
    path = _write_registry(tmp_path, [
        {"source_id": "a", "status": "active", "research_priority": 1, "auto_capture": True}])
    with pytest.raises(ssr.SignalSourceRegistryError, match="tier 未登記"):
        ssr.load(path)


def test_status_vocabulary_is_the_registry_ssot() -> None:
    """2026-09-23（Phase 0 Step 0b.4）：status 字彙原本借自舊研究側的 intake 模組（L16；來歷寫在 registry 檔頭）；
    intake 退役後 registry 自己就是 SSOT，值逐字不變——這條鎖住它不漂。"""
    assert set(ssr.STATUSES) == {"candidate", "probation", "active", "suspended"}


def test_probation_means_zero_bonus_and_tiers_are_ordered() -> None:
    """tier 只給 pq1 優先序加分；probation 是 0 不是負數（新帳號不被懲罰，只是還沒有理由被優先看）。"""
    assert ssr.PQ1_PRIORITY_BONUS["probation"] == 0
    assert (ssr.PQ1_PRIORITY_BONUS["probation"] < ssr.PQ1_PRIORITY_BONUS["measured"]
            < ssr.PQ1_PRIORITY_BONUS["trusted"])


def test_registry_module_has_no_write_path() -> None:
    """tier 升降是一季一次的 pq2 manual（D5）——本模組刻意沒有寫入函式。"""
    for name in ("save", "write", "set_tier", "promote", "demote", "update"):
        assert not hasattr(ssr, name), f"登記表模組不該有 {name}()——tier 升降走 pq2，不走程式"


def test_tier_counts_include_empty_tiers() -> None:
    """每一級都要出現，包含 0——缺席不得被壓成「沒有這一級」。"""
    counts = ssr.load().tier_counts()
    assert set(counts) == set(ssr.TIERS)


def test_shipped_registry_loads_and_is_all_probation() -> None:
    """實際出貨的登記表載得起來；且沒有任何帳號在未經 pq2 的情況下高於 probation。"""
    registry = ssr.load()
    assert registry.sources
    assert all(s.tier == "probation" for s in registry.sources.values()), (
        "有帳號的 tier 高於 probation——那必須有一筆 pq2 receipt，"
        "不得由某個 session 自行認定（INV-5：未量測的機制不得享有默認信任）")

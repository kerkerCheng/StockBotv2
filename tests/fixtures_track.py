"""修訂 A11（2026-12-09）的測試預設：新寫的「可開」要先分軌、附依據——測試的敘事建構器替可開補一個軌別，
依據指到那一份敘事某一格的逐字（契約核逐字真的在那一格裡）。要測「沒分軌」的情況就明確傳 `track=None`。"""
from __future__ import annotations

from typing import Any, Mapping

#: 依據優先指的格（第一個夠長的那一格）
_SLOT_ORDER = ("our_bet", "what_must_be_true", "position", "bottleneck", "demand", "priced_in", "when", "magnitude")


def track_for(slots: Mapping[str, Any], state: str = "open", track: str | None = "a_track") -> dict[str, Any]:
    """`candidate_state` 要併進去的那兩個鍵；不是可開、或 `track=None` → 空 dict（不帶軌別）。"""
    if state != "open" or track is None:
        return {}
    if not isinstance(slots, Mapping):          # 已寫成紀錄的形狀：[{key, text, …}, …]
        slots = {s.get("key"): s for s in slots}
    for key in _SLOT_ORDER:
        slot = slots.get(key) or {}
        text = slot.get("text") if isinstance(slot, Mapping) else getattr(slot, "text", "")
        squashed = " ".join(str(text or "").split())
        if len(squashed.replace(" ", "")) >= 8:
            return {"track": track, "track_basis": [{"slot": key, "quote": squashed[:20]}]}
    raise AssertionError("測試敘事沒有一格夠長（至少 8 個字），軌別的依據指不到逐字")

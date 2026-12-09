"""Phase 9C 修訂 A10（2026-12-09 使用者「好 go A」）：起始門機械化。

A 的原文：「每一檔頂端都機械地印出起始門四項過或不過，門沒過就直接顯示『不可開：卡在 X』，不用人寫理由。『不要』只留給
四項都過了、但研究判斷不押的情況，而且理由必須指得到敘事裡的某一句，或三條線卡的某一格。」

這裡釘五件事：①四項每一檔都驗、攤平與舊的 `open_preconditions` 同一串；②宣告不要而門沒過落 `gate_blocked`，缺 X／已持有不搬；
③「不要」的依據（契約：逐字要在那一格、只有不要能帶、卡的格是封閉字彙）；④寫入端：新寫的不要沒依據拒收、指卡的格要有卡；
⑤計數與畫面的字（心跳四狀態那一行、首頁卡片的「不可開：卡在 X」）。
"""
from __future__ import annotations

import pytest

from alpha.candidates import START_GATE_ITEMS, assemble_board, gate_blocked_at
from alpha.errors import ContractViolation
from alpha.narrative import RECORD_VERSION_V2, brief_record, parse_brief_record
from alpha.narrative.contracts import PASS_BASIS_CARD_CELLS, CandidateState, PassBasis
from alpha.providers.candidates import open_preconditions, start_gate
from test_candidates import (CO, HELD_NONE, READ, SELF, T, UNMEASURED, _brief, _derive, _rows, _slots, _tq)

RED = ("red", "green", "amber", None)


# ---------------------------------------------------------------------------
# ① 四項
# ---------------------------------------------------------------------------

def test_start_gate_has_four_items_in_the_agents_order_and_flattens_into_open_preconditions() -> None:
    brief = _brief(state="pass", reason="貴", disproof=[])
    kw = dict(reading_rows=_rows(kind="neither"), three_questions=_tq(lights=RED), blocking=["ew_1（thesis：醒來待判）"],
              breaks=[], card=None)
    gate = start_gate(brief, **kw)
    # 修訂 A11：第一項從會死嗎換成分軌、四項改名照實說；「不要」不帶軌別（都不是）——分軌那一項算過、紅燈不擋
    assert [i["key"] for i in gate["items"]] == [k for k, _ in START_GATE_ITEMS] == [
        "track", "reading", "disproof", "priced_in"]
    assert [label for _, label in START_GATE_ITEMS] == ["分軌", "層讀過", "反證寫了", "已定價寫了"]
    by = {i["key"]: i for i in gate["items"]}
    assert gate["ok"] is False and by["priced_in"]["ok"] is True and by["track"]["ok"] is True
    assert "判讀是 neither" in by["reading"]["failed"][0]
    assert by["disproof"]["failed"][0].startswith("沒寫反證") and "待處置的反證 watch：ew_1" in by["disproof"]["failed"][1]
    assert open_preconditions(brief, **kw) == [t for i in gate["items"] for t in i["failed"]]
    assert gate_blocked_at(gate) == "層讀過、反證寫了"


def test_a_gate_that_passes_says_ok_and_has_no_blocked_label() -> None:
    gate = start_gate(_brief(), reading_rows=_rows(), three_questions=_tq(), blocking=[], breaks=[], card=None)
    assert gate["ok"] is True and all(i["ok"] and i["failed"] == [] for i in gate["items"])
    assert gate_blocked_at(gate) is None and gate_blocked_at(None) is None


# ---------------------------------------------------------------------------
# ② 分組：宣告不要而門沒過 → 不可開・敘事說不要；缺 X、已持有不搬
# ---------------------------------------------------------------------------

def test_declared_pass_whose_gate_fails_is_not_pass_but_gate_blocked() -> None:
    row = _derive([_brief(state="pass", reason="貴", disproof=[])])
    assert row["group"] is None and row["side"] == row["derived"] == "gate_blocked"
    assert row["declared"] == "pass" and row["gate_blocked_at"] == "反證寫了"
    assert row["reason"] == "貴"                      # 理由照留在列上（敘事帳的字不改），只是畫面不印


def test_declared_pass_whose_gate_passes_stays_pass_and_an_old_record_without_basis_is_counted() -> None:
    row = _derive([_brief(state="pass", reason="貴")])
    assert row["group"] == "pass" and row["start_gate"]["ok"] is True and row["pass_basis"] == []
    board = assemble_board([row], universe=[T], held=HELD_NONE, narrative_rewrite=[])
    assert board["counts"]["pass"] == 1 and board["counts"]["pass_no_basis"] == 1 and board["counts"]["gate_blocked"] == 0


def test_missing_and_held_keep_their_group_and_still_carry_the_gate() -> None:
    missing = _derive([_brief(state="missing", watch_id="ew_1", disproof=[])])
    # 缺 X 可以先不分軌（修訂 A11）：門照印沒過、組照留
    assert missing["group"] == "missing" and missing["start_gate"]["ok"] is False
    assert missing["gate_blocked_at"] == "分軌、反證寫了"
    held = {"status": "ok", "by_company": {CO: {"ticker": T, "shares": 1.0}}, "unresolved": [], "beta_excluded": 0,
            "zero_shares": 0}
    mine = _derive([_brief(state="pass", reason="貴", disproof=[])], held=held)
    assert mine["group"] == "held" and mine["start_gate"]["ok"] is False


def test_open_whose_gate_fails_is_still_precondition_failed_with_the_same_strings() -> None:
    row = _derive([_brief(disproof=[])])
    assert row["side"] == "precondition_failed" and row["gate_blocked_at"] == "反證寫了"
    assert row["preconditions"] == [t for i in row["start_gate"]["items"] for t in i["failed"]]


def test_pass_with_an_unmeasurable_edge_is_still_judged_by_the_gate() -> None:
    row = _derive([_brief(state="pass", reason="貴", disproof=[])], edge=UNMEASURED)
    assert row["side"] == "gate_blocked" and row["edge_note"]


def test_a_v1_narrative_has_no_gate_to_show() -> None:
    from test_candidates import _v1

    row = _derive([_v1()])
    assert row["side"] == "legacy" and row["start_gate"] is None and row["gate_blocked_at"] is None


# ---------------------------------------------------------------------------
# ③ 契約：「不要」的依據
# ---------------------------------------------------------------------------

def _pass_record(basis, *, slots=None) -> dict:
    return brief_record(company_id=CO, ticker=T, slots=slots or _slots(), record_version=RECORD_VERSION_V2,
                        rides=[{"node": "tech:x", "unit": "layer", "reading_id": READ}], disproof=[SELF],
                        answers={"priced_in": "yes", "in_numbers": "yes"},
                        candidate_state={"state": "pass", "watch_id": None, "reason": "貴",
                                         **({"basis": basis} if basis is not None else {})})


def test_a_slot_basis_must_quote_that_slot_word_for_word() -> None:
    quote = "現價大致只結帳到  FY2027 共識"                           # 空白多寡不算（壓成一個再比）
    ok = parse_brief_record(_pass_record([{"slot": "priced_in", "quote": quote}, {"card": "paid_for"}]))
    assert [b.as_dict() for b in ok.candidate_state.basis] == [{"slot": "priced_in", "quote": quote}, {"card": "paid_for"}]
    assert ok.candidate_state.basis[0].view() == {"kind": "slot", "key": "priced_in", "label": "敘事・已定價嗎",
                                                  "quote": quote}
    with pytest.raises(ContractViolation, match="不在這一版的 priced_in 那一格裡"):
        parse_brief_record(_pass_record([{"slot": "priced_in", "quote": "現價大致只結帳到 FY2028 共識"}]))
    with pytest.raises(ContractViolation, match="不在這一版的 our_bet 那一格裡"):    # 那一句在別格也不行
        parse_brief_record(_pass_record([{"slot": "our_bet", "quote": "現價大致只結帳到 FY2027 共識"}]))


def test_a_basis_that_is_too_short_or_points_nowhere_is_refused() -> None:
    with pytest.raises(ContractViolation, match="至少"):
        PassBasis(slot="our_bet", quote="量")
    with pytest.raises(ContractViolation, match="二選一"):
        PassBasis(slot="our_bet", quote="賭層的量很久", card="floor")
    with pytest.raises(ContractViolation, match="二選一"):
        PassBasis()
    with pytest.raises(ContractViolation, match="card 必須是"):
        PassBasis(card="target_price")
    with pytest.raises(ContractViolation, match="slot 必須是"):
        PassBasis(slot="supply", quote="這是舊版的格")
    assert set(PASS_BASIS_CARD_CELLS) == {"floor", "paid_for", "ceiling", "supply_clock", "orders", "cash", "ownership",
                                          "peak"}


def test_only_pass_can_carry_a_basis_and_an_empty_basis_stays_out_of_the_payload() -> None:
    with pytest.raises(ContractViolation, match="basis 只有"):
        CandidateState(state="open", basis=(PassBasis(card="floor"),))
    # 沒寫就不進 payload——舊紀錄的 brief_id 從這個 dict 算，不能變
    assert "basis" not in CandidateState(state="pass", reason="貴").as_dict()
    old = _pass_record(None)
    assert "basis" not in old["candidate_state"] and parse_brief_record(old).candidate_state.basis == ()


# ---------------------------------------------------------------------------
# ④ 寫入端
# ---------------------------------------------------------------------------

def test_a_new_pass_without_basis_is_refused_and_a_card_basis_needs_a_card(tmp_path) -> None:
    from test_narrative_v2 import CARD_OK, CARD_UNREADABLE, NO_CARD, _ctx, _record, _write

    with pytest.raises(ContractViolation, match="「不要」要附依據 basis"):
        _write(tmp_path / "a", _record(state="pass", reason="換得掉", basis=[]), _ctx())
    card_basis = [{"card": "ceiling"}]
    for card, why in ((None, "讀不到卡"), (CARD_UNREADABLE, "讀不到卡"), (NO_CARD, "還沒有三條線卡")):
        with pytest.raises(ContractViolation, match=why):
            _write(tmp_path / f"b{why}{card is None}", _record(state="pass", reason="換得掉", basis=card_basis),
                   _ctx(card=card))
    assert _write(tmp_path / "c", _record(state="pass", reason="換得掉", basis=card_basis), _ctx(card=CARD_OK))["brief_id"]
    assert _write(tmp_path / "d", _record(state="pass", reason="換得掉"), _ctx())["brief_id"]   # 指敘事那一句：不必有卡


# ---------------------------------------------------------------------------
# ⑤ 計數與畫面的字
# ---------------------------------------------------------------------------

def test_the_four_state_line_prints_not_openable_and_old_pass_without_basis() -> None:
    from crons.heartbeat import candidate_states_text

    base = {"open": 2, "missing": 0, "pass": 3, "held": 1, "oldest": {}}
    text = candidate_states_text({**base, "precondition_failed": 1, "gate_blocked": 2, "pass_no_basis": 1})
    assert "｜不可開 3（敘事說可開 1｜敘事說不要 2）｜缺 X 0｜不要 3（舊紀錄沒指依據 1）｜" in text
    assert "不可開 0｜" in candidate_states_text({**base, "precondition_failed": 0, "gate_blocked": 0})
    # 舊板（/8）沒有 gate_blocked：那一半說未算，不壓成 0（INV-3）
    assert "不可開 1（敘事說不要那一半未算——舊板）" in candidate_states_text({**base, "precondition_failed": 1})


def test_the_home_card_says_where_the_gate_is_stuck_only_for_the_two_blocked_groups() -> None:
    from webapp.materialize import _candidate_overview

    def panel(row):
        return {"lines": [{"key": "candidate:state", "datum": {"value": row}}]}

    blocked = {"derived": "gate_blocked", "derived_label": "不可開・敘事說不要", "gate_blocked_at": "押的層",
               "reason_story": "形狀不對"}
    out = _candidate_overview(panel(blocked))
    assert out["list_group"] == "gate_blocked" and out["blocked_at"] == "押的層" and out["reason_story"] is None
    missing = {"derived": "missing", "derived_label": "缺 X", "gate_blocked_at": "反證", "missing_label": "二代占比"}
    assert _candidate_overview(panel(missing))["blocked_at"] is None     # 缺 X 的卡片照印缺什麼

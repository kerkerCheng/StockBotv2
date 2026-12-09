"""Phase 9C 修訂 A11（2026-12-09 使用者「我們要的是A軌跟B軌跟都不是吧」「都ok 做完吧」）：分軌進起始門、會死嗎只當燈。

這裡釘六件事：①軌別字彙與三條線卡同一份（L16）；②契約：軌別要附依據、不要不帶軌別、沒寫不進 payload；③起始門「分軌」那一項
（沒分軌、和卡對不上、B 軌紅燈要指卡的安全墊）；④寫入端同一套；⑤「照現行規則寫的嗎」（`brief_rule_gaps`）與板上的計數；
⑥會死嗎不再擋 A 軌與週期時間差。
"""
from __future__ import annotations

import pytest

from alpha.candidates import assemble_board
from alpha.errors import ContractViolation
from alpha.narrative import RECORD_VERSION_V2, brief_record, parse_brief_record
from alpha.narrative.contracts import TRACKS, CandidateState, PassBasis, brief_rule_gaps
from alpha.providers.briefs import track_problems
from test_candidates import CO, HELD_NONE, READ, SELF, T, _brief, _derive, _slots

RED = ("red", "green", "amber", "green")
QUOTE = "坐在基板層，年增 {in_numbers_latest}"        # `test_candidates._slots()` position 那一格的逐字


def _lamps(lights=RED) -> dict:
    from test_candidates import _tq

    return _tq(lights=lights)


# ---------------------------------------------------------------------------
# ① 字彙
# ---------------------------------------------------------------------------

def test_the_narrative_tracks_are_the_cards_betting_tracks() -> None:
    from alpha.three_lines import TRACKS as CARD_TRACKS

    assert set(TRACKS) == {"b_track", "a_track", "cycle_timing"} and set(TRACKS) < set(CARD_TRACKS)
    assert all(CARD_TRACKS[k] == v for k, v in TRACKS.items())          # 同一個字，不另起一份（L16）
    assert "pass_wait" not in TRACKS                                    # 卡的「Pass・等條件」是不押，敘事寫成缺 X 或不要


# ---------------------------------------------------------------------------
# ② 契約
# ---------------------------------------------------------------------------

def test_a_track_needs_a_basis_and_pass_carries_none() -> None:
    basis = (PassBasis(card="floor"),)
    assert CandidateState(state="open", track="b_track", track_basis=basis).track_label == "B 軌"
    with pytest.raises(ContractViolation, match="track 必須是"):
        CandidateState(state="open", track="pass_wait", track_basis=basis)
    with pytest.raises(ContractViolation, match="要附 track_basis"):
        CandidateState(state="open", track="a_track")
    with pytest.raises(ContractViolation, match="和 track 一起寫"):
        CandidateState(state="open", track_basis=basis)
    with pytest.raises(ContractViolation, match="不帶 track"):
        CandidateState(state="pass", reason="貴", track="a_track", track_basis=basis)
    # 沒寫就不進 payload：舊紀錄的 brief_id 從這個 dict 算，不能變
    assert "track" not in CandidateState(state="open").as_dict()


def test_a_track_basis_quote_must_be_word_for_word_in_that_slot() -> None:
    def record(quote):
        return brief_record(company_id=CO, ticker=T, slots=_slots(), record_version=RECORD_VERSION_V2,
                            rides=[{"node": "tech:x", "unit": "layer", "reading_id": READ}], disproof=[SELF],
                            answers={"priced_in": "yes", "in_numbers": "yes"},
                            candidate_state={"state": "open", "watch_id": None, "reason": None, "track": "a_track",
                                             "track_basis": [{"slot": "position", "quote": quote}]})

    ok = parse_brief_record(record(QUOTE))
    assert ok.candidate_state.track == "a_track" and ok.candidate_state.track_basis[0].slot == "position"
    with pytest.raises(ContractViolation, match="track_basis：「坐在基板層，年增兩成"):
        parse_brief_record(record("坐在基板層，年增兩成以上"))


# ---------------------------------------------------------------------------
# ③ 起始門「分軌」
# ---------------------------------------------------------------------------

def test_an_open_without_a_track_is_stuck_at_track() -> None:
    row = _derive([_brief(track=None)])
    assert row["side"] == "precondition_failed" and row["gate_blocked_at"] == "分軌"
    assert row["rule_gaps"] == ["還沒分軌"]


def test_a_track_that_disagrees_with_the_card_fails_including_the_cards_pass_wait() -> None:
    cs = _brief().candidate_state                                     # a_track
    card = {"has_card": True, "measurable": True, "line": "x", "track": "b_track"}
    assert track_problems(cs, card, lamps_worst="green") == ["分軌和三條線卡對不上：卡寫「B 軌」、敘事寫「A 軌」"]
    assert "Pass・等條件" in track_problems(cs, {**card, "track": "pass_wait"}, lamps_worst="green")[0]
    assert track_problems(cs, {**card, "track": "a_track"}, lamps_worst="green") == []
    assert track_problems(cs, {"has_card": False, "track": None}, lamps_worst="green") == []   # 沒卡：那一半不核
    assert track_problems(cs, None, lamps_worst="green") == []                                 # 沒載入：不核


def test_b_track_with_a_red_lamp_must_point_at_the_cushion_on_the_card() -> None:
    b = CandidateState(state="open", track="b_track", track_basis=(PassBasis(slot="position", quote=QUOTE),))
    assert "B 軌有紅燈" in track_problems(b, None, lamps_worst="red")[0]
    assert track_problems(b, None, lamps_worst="amber") == []
    assert "fail closed" in track_problems(b, None, lamps_worst=None, lamps_readable=False)[0]
    cushioned = CandidateState(state="open", track="b_track", track_basis=(PassBasis(card="floor"),))
    assert track_problems(cushioned, None, lamps_worst="red") == []
    # A 軌與週期時間差：紅燈照印、不擋（會死嗎是燈、不是門）
    for track in ("a_track", "cycle_timing"):
        cs = CandidateState(state="open", track=track, track_basis=(PassBasis(slot="position", quote=QUOTE),))
        assert track_problems(cs, None, lamps_worst="red") == []


def test_a_red_lamp_no_longer_blocks_an_a_track_open_on_the_board() -> None:
    from test_candidates import _tq

    assert _derive([_brief()], tq=_tq(lights=RED))["group"] == "open"
    assert _derive([_brief(track="b_track")], tq=_tq(lights=RED))["gate_blocked_at"] == "分軌"


def test_pass_is_not_judged_on_track_and_missing_may_wait() -> None:
    assert track_problems(_brief(state="pass", reason="貴").candidate_state, None, lamps_worst="red") == []
    missing = _derive([_brief(state="missing", watch_id="ew_1")])
    assert missing["group"] == "missing" and missing["gate_blocked_at"] == "分軌"     # 門照印沒過、組照留


# ---------------------------------------------------------------------------
# ④ 寫入端
# ---------------------------------------------------------------------------

def test_the_writer_refuses_an_open_without_a_track_and_checks_the_card(tmp_path) -> None:
    from test_narrative_v2 import CARD_OK, NO_CARD, _ctx, _record, _write

    with pytest.raises(ContractViolation, match="還沒分軌"):
        _write(tmp_path / "a", _record(track=None), _ctx(card=CARD_OK))
    with pytest.raises(ContractViolation, match="分軌和三條線卡對不上"):
        _write(tmp_path / "b", _record(), _ctx(card={**CARD_OK, "track": "b_track"}))
    floor = {"track": "b_track", "track_basis": [{"card": "floor"}]}
    rec = _record(track=None)
    rec_b = brief_record(**{**{k: rec[k] for k in ("company_id", "ticker", "rides", "disproof", "answers")},
                            "slots": {s["key"]: {"text": s["text"], "evidence_refs": s["evidence_refs"]} for s in rec["slots"]},
                            "record_version": RECORD_VERSION_V2,
                            "candidate_state": {**rec["candidate_state"], **floor}})
    with pytest.raises(ContractViolation, match="還沒有三條線卡"):
        _write(tmp_path / "c", rec_b, _ctx(card=NO_CARD, tq={**_lamps(), "priced_in": [], "in_numbers": []}))
    assert _write(tmp_path / "d", _record(), _ctx(card={**CARD_OK, "track": "a_track"}))["brief_id"]


def test_the_real_writer_reads_the_lamps_when_a_b_track_is_declared(tmp_path) -> None:
    """2026-12-10 排程 drain 撞到：正式寫入端的三題為了快不載燈（`wipeout=None`），B 軌一律被當成「燈讀不到」拒收、
    48 檔補分軌只寫得出 A 軌與週期時間差。宣告 B 軌時改由 `lamps_loader` 讀燈（與候選板同一條）；收緊面不鬆：
    紅燈照樣要指卡的安全墊、讀不到照樣 fail closed，A 軌與週期時間差不讀燈。"""
    from test_narrative_v2 import CARD_OK, _ctx, _record, _write

    def ctx(loader, track="b_track"):
        c = _ctx(card={**CARD_OK, "track": track})               # 三題不帶燈＝正式寫入端的樣子
        c.lamps_loader = loader
        return c

    def boom():
        raise OSError("x")

    with pytest.raises(ContractViolation, match="燈讀不到"):
        _write(tmp_path / "a", _record(track="b_track"), ctx(None))
    assert _write(tmp_path / "b", _record(track="b_track"), ctx(lambda: _lamps(("green",) * 4)))["brief_id"]
    with pytest.raises(ContractViolation, match="B 軌有紅燈"):
        _write(tmp_path / "c", _record(track="b_track"), ctx(lambda: _lamps(RED)))
    with pytest.raises(ContractViolation, match="燈讀不到"):
        _write(tmp_path / "d", _record(track="b_track"), ctx(boom))
    called = []
    assert _write(tmp_path / "e", _record(track="a_track"), ctx(lambda: called.append(1), track="a_track"))["brief_id"]
    assert called == []


# ---------------------------------------------------------------------------
# ⑤ 照現行規則寫的嗎
# ---------------------------------------------------------------------------

def test_rule_gaps_name_the_old_ruler_and_the_missing_track_and_the_board_counts_current_ones() -> None:
    assert brief_rule_gaps(None) == ["沒有敘事"]
    assert brief_rule_gaps(_brief()) == []
    assert brief_rule_gaps(_brief(track=None)) == ["還沒分軌"]
    assert brief_rule_gaps(_brief(state="pass", reason="貴")) == []                 # 不要不必分軌
    old = parse_brief_record(brief_record(
        company_id=CO, ticker=T, record_version=RECORD_VERSION_V2,
        slots={**_slots(), "priced_in": {"text": "自家三年 P/S 第 {own_history_pctile} 百分位。", "evidence_refs": ["graph://x"]}},
        rides=[{"node": "tech:x", "unit": "layer", "reading_id": READ}], disproof=[SELF],
        answers={"priced_in": "yes", "in_numbers": "yes"},
        candidate_state={"state": "pass", "watch_id": None, "reason": "貴"}))
    assert brief_rule_gaps(old)[0].startswith("還在用已退役的舊尺")
    rows = [_derive([_brief()]), _derive([_brief(track=None)])]
    board = assemble_board(rows, universe=[T], held=HELD_NONE, narrative_rewrite=[])
    assert board["counts"]["rule_current"] == 1

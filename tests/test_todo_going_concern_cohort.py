"""⑤「會計師意見還沒讀」「不在任何主題組」兩格（2026-11-30 使用者「好 這邊補掉吧」）。

事發：使用者看亞泰的個股頁，會死嗎的 going concern 那一格印「還沒做」——那一盞燈要讀會計師查核報告、經 pq2 寫進 Engine C，
可開與已持有 48 檔裡 43 檔沒讀過，卻沒有任何一格排它（INV-4）；同一次普查，已定價②③在 17 檔印「還沒做」（不在任何主題等權組）。
"""
from __future__ import annotations

from datetime import date, datetime, timezone

from alpha.candidates import GOING_CONCERN_STATES, going_concern_gap_rows, going_concern_state
from alpha.providers.theme_cohorts import COHORT_STATES, cohort_state
from alpha.theme_cohort import CohortMember, ThemeCohort
from engine_b import todo_ledger as tl

TODAY = date(2026, 11, 30)


def _tq(**lane: dict) -> dict:
    return {"will_it_die": [{"key": "wipeout_cash_runway", "value": "green"},
                            {"key": "wipeout_going_concern", **lane}]}


def test_going_concern_state_copies_the_fourth_lamp() -> None:
    assert going_concern_state(_tq(value="green")) == "read"
    assert going_concern_state(_tq(value="red")) == "read"                    # 紅也是讀過：起始門處理它
    assert going_concern_state(_tq(value=None, absence_kind="not_yet_recorded")) == "unread"
    assert going_concern_state(_tq(value=None, absence_kind="insufficient_evidence")) == "conflict"
    assert going_concern_state(_tq(value=None, absence_kind="upstream_unavailable")) == "unknown"
    assert going_concern_state(None) == "unknown"                              # 三題整份沒讀到：取數問題，不是還沒讀
    assert going_concern_state({"will_it_die": [{"key": "wipeout_debt", "value": "green"}]}) == "unknown"
    assert set(GOING_CONCERN_STATES) == {"read", "unread", "conflict", "unknown"}


def test_the_state_agrees_with_the_real_lamp_for_every_kind_of_record() -> None:
    """燈的唯一判定是 `alpha.wipeout.going_concern_flag`；三題把它轉成一行（有顏色或缺席種類）——這裡照同一個轉法接起來，
    燈改了缺席種類而這一格沒跟上，就在這裡紅（L16）。"""
    from alpha.three_questions import line
    from alpha.wipeout import going_concern_flag

    def via_lamp(observation):
        flag = going_concern_flag(observation)
        if flag.get("colour") is None:
            row = line("wipeout_going_concern", "會死嗎：going concern", rule="r",
                       absence_kind=str(flag["absence_kind"]), reason=str(flag["reason"]))
        else:
            row = line("wipeout_going_concern", "會死嗎：going concern", rule="r", value=flag["colour"])
        return going_concern_state({"will_it_die": [row]})

    value = {"quote": "q", "page": "p", "report_date": "2026-03-11"}
    assert via_lamp(None) == "unread"                                                       # 沒有紀錄
    assert via_lamp({"value": {"opinion": "not_reviewed"}}) == "unread"                     # 登記了「還沒讀」
    assert via_lamp({"value": {**value, "opinion": "no_substantial_doubt"}}) == "read"
    assert via_lamp({"value": {**value, "opinion": "substantial_doubt"}}) == "read"
    assert via_lamp({"conflict": ["mo_a", "mo_b"], "as_of": "2026-03-11"}) == "conflict"


def _cohort(theme: str, members: tuple[tuple[str, str], ...], excluded: tuple[dict, ...] = ()) -> ThemeCohort:
    return ThemeCohort(cohort_id=f"tc_{theme}", theme=theme,
                       members=tuple(CohortMember(ticker=t, company_id=c, reason="r") for t, c in members),
                       excluded=excluded, reason="r", decided_on=date(2026, 10, 6), pq2_ref=713,
                       created_at=datetime(2026, 10, 6, tzinfo=timezone.utc))


def test_cohort_state_member_excluded_or_none() -> None:
    cohorts = [_cohort("電力", (("BBB", "co:bbb"),), ({"name": "丙公司", "reason": "不是電力鏈", "company_ids": ["co:ccc"]},))]
    assert cohort_state("BBB", "co:bbb", cohorts) == "member"
    assert cohort_state("bbb ", "co:bbb", cohorts) == "member"                 # 與 memberships 同一個比法
    assert cohort_state("CCC", "co:ccc", cohorts) == "excluded"
    assert cohort_state("AAA", "co:aaa", cohorts) == "none"
    assert cohort_state("AAA", None, cohorts) == "none"
    assert cohort_state("AAA", "co:aaa", []) == "none"
    assert set(COHORT_STATES) == {"member", "excluded", "none"}


def _board(**over) -> dict:
    board = {"counts": {}, "new_edges_check": {"status": "ok"}, "reading_change_check": {"status": "ok", "unchecked": 0},
             "groups": {"open": [{"ticker": "AAA", "company_id": "co:aaa", "going_concern": "unread"},
                                 {"ticker": "BBB", "company_id": "co:bbb", "going_concern": "read"},
                                 {"ticker": "DDD", "company_id": "co:ddd", "going_concern": "unknown"}],
                        "held": [{"ticker": "CCC", "company_id": "co:ccc", "going_concern": "conflict"}],
                        "missing": [{"ticker": "EEE", "company_id": "co:eee", "going_concern": "unread"}],
                        "pass": [{"ticker": "FFF", "company_id": "co:fff", "going_concern": "unread"}]}}
    board.update(over)
    return board


def _rows(candidates, cohorts=None, *, todo_items=(), **over) -> dict:
    loaders = {"classification_gaps": lambda: [], "undisposed": lambda: [], "parked_without_expiry": lambda: [],
               "stale_lead_entities": lambda: 0, "story_gaps": lambda: [], "pending_admission": lambda: {},
               "pending_cohort": lambda: {}, "fact_check_gaps": lambda: [], "fact_anchor_gaps": lambda: [],
               "story_page_gaps": lambda: [], "admission_audit_ledger": lambda: ([], []),
               "pending_going_concern": lambda: {}, "theme_cohorts": cohorts or (lambda: ([], [])), **over}
    params = dict(today=TODAY, leads_store={"leads": {}}, watches=[], todo_items=list(todo_items), hypotheses=[],
                  briefs=[], reading_needs_reread=0, layer_note_reread=0, candidates=candidates, thesis_due=[],
                  loaders=loaders)
    return {r.key: r for r in tl.collect(**params)}


def test_going_concern_cell_counts_only_open_and_held_and_prints_the_rest() -> None:
    assert [r["ticker"] for r in going_concern_gap_rows(_board()["groups"])] == ["AAA", "CCC"]
    row = _rows(_board())["todo.going_concern"]
    assert row.count == 2                                  # 缺 X 與不要不數（還沒過起始門／沒有加碼這件事）
    assert row.work.startswith("AAA、CCC") and "判讀打架 1（CCC）" in row.work
    assert "燈沒讀到 1 檔（DDD）" in row.note             # 取數問題另印，不算進這一格（L12）


def test_proposed_readings_move_from_the_cell_to_waiting_for_you() -> None:
    """判讀已提案、還在 pq2：session 那一側做完了——扣掉、點名編號；「等你決定」不混進「要做的」（AGENTS 等待分離、L12）。
    提案還沒同步成編號照樣扣，但寫明要跑 sync；讀不到待核提案照舊全數計（INV-3）。"""
    items = [{"n": 951, "type": "engine_c_observation", "ref_id": "po_a"},
             {"n": 952, "type": "engine_c_observation", "ref_id": "po_c", "resolved_at": "2026-11-30T01:00:00Z"}]
    row = _rows(_board(), todo_items=items,
                pending_going_concern=lambda: {"AAA": "po_a", "CCC": "po_c"})["todo.going_concern"]
    assert row.count == 0 and row.work is None
    assert "等你核准 2 檔：AAA [951]、CCC（提案未鑄號" in row.note and "燈沒讀到 1 檔（DDD）" in row.note
    broken = _rows(_board(), pending_going_concern=lambda: (_ for _ in ()).throw(OSError("x")))["todo.going_concern"]
    assert broken.count == 2 and "待核提案讀不到（OSError）" in broken.note


def test_pending_field_tickers_reads_both_kinds_of_proposal() -> None:
    from engine_c.pending_observations import pending_field_tickers

    records = [{"proposal_id": "po_1", "payload": {"ticker": "aaa ", "field_name": "going_concern_opinion"}},
               {"proposal_id": "pr_2", "payload": {"kind": "relation", "ticker": "BBB", "field_name": "going_concern_opinion"}},
               {"proposal_id": "po_3", "payload": {"ticker": "CCC", "field_name": "segment_share"}},
               {"proposal_id": "po_4", "payload": {"ticker": "AAA", "field_name": "going_concern_opinion"}}]
    assert pending_field_tickers("going_concern_opinion", records) == {"AAA": "po_1", "BBB": "pr_2"}


def test_going_concern_cell_unread_board_is_not_zero() -> None:
    assert _rows(None)["todo.going_concern"].count is None
    no_sheet = _rows(_board(holdings={"status": "unavailable"}))["todo.going_concern"]
    assert no_sheet.count is None and "持股沒讀到" in no_sheet.reason
    old = _rows(_board(groups={"open": [{"ticker": "AAA", "company_id": "co:aaa"}]}))["todo.going_concern"]
    assert old.count is None and "舊版" in old.reason


def test_no_cohort_cell_counts_open_and_held_that_are_neither_members_nor_excluded() -> None:
    cohorts = [_cohort("電力", (("BBB", "co:bbb"),), ({"name": "丙公司", "reason": "r", "company_ids": ["co:ccc"]},))]
    row = _rows(_board(), lambda: (cohorts, []))["todo.no_cohort"]
    assert (row.count, row.work) == (2, "AAA、DDD")       # BBB 組員、CCC 被排除；缺 X 與不要不數
    waiting = _rows(_board(), lambda: (cohorts, []), pending_cohort=lambda: {"AAA": 960})["todo.no_cohort"]
    assert (waiting.count, waiting.work, waiting.note) == (1, "DDD", "等主題組 AAA [960]")   # 組提案還在 pq2：扣掉、點名
    unreadable = _rows(_board(), lambda: (cohorts, []), pending_cohort=lambda: 1 / 0)["todo.no_cohort"]
    assert unreadable.count == 2 and "等主題組讀不到" in unreadable.note
    broken = _rows(_board(), lambda: (cohorts, ["x.jsonl:3: bad"]))["todo.no_cohort"]
    assert broken.count is None and "壞行 1" in broken.reason      # 壞的那一行可能就是它那一組（INV-3）
    assert _rows(None)["todo.no_cohort"].count is None
    nobody = _rows(_board(groups={"open": [], "held": []}), lambda: (_ for _ in ()).throw(AssertionError("不該讀帳")))
    assert nobody["todo.no_cohort"].count == 0


def test_both_cells_are_maintenance_not_progress() -> None:
    """進展格是使用者定的那幾格（盲點修法 §1 第 2 條）；這兩格清掉不讓候選狀態移動（going concern 讀到紅，起始門自己會擋）。"""
    assert "todo.going_concern" not in tl.PROGRESS_LABELS and "todo.no_cohort" not in tl.PROGRESS_LABELS
    assert tl.LEDGER_KEYS[-2:] == ("todo.going_concern", "todo.no_cohort")

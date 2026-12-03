"""組變了就叫重寫（2026-12-03，failure log #164 第 3 次；使用者「164直接做」）。

事發：12-01 三組換版（電力、CPO、稀土）後，1519.TW、002270.SZ、NVTS、300757.SZ、USAR、6680.HK 的已定價格照寫
「不在主題等權組」或「組還沒定義」；KSHINTL.NS 沒提組、6213.TW 的已定價格比 PCB 組那一行早幾小時寫——重放 12-02 收盤點名 8 檔。
寫入端拒收（#164 原提案）擋不到「寫完之後組才變」，候選板的「敘事該重寫」也沒有這一種原因——12-03 下午 drain 只掃了
電力組的組員（修 3 檔），其餘是寫這個修法時量出來的（量的腳本一度把已撤回的敘事也算進去，以重放為準）。

守的事：
①只比組帳（不讀敘事的字，L16）：已定價那段文字寫下的那一刻這一家是哪幾組的組員，現在又是哪幾組——加入或離開都算，
  組裡加了別家不算；比 company_id（INV-1）；
②「寫下那一刻」＝已定價格這段文字最早出現的那一版（照抄的換版不重算），組帳以那一刻已寫進 ledger 的版本為準；
③進候選列 `rewrite[]`（首屏幾個字「組變了」）、整板清單 kind=cohort、counts；組帳沒載入＝None（沒算，不是沒變，INV-3）。
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from alpha.candidates import assemble_board, rewrite_words
from alpha.narrative import RECORD_VERSION_V2, brief_record, parse_brief_record
from alpha.providers.candidates import board_rewrite, cohort_check, derive_row
from alpha.theme_cohort import (COHORT_CHANGED_PREFIX, CohortMember, ThemeCohort, cohort_change_reason, membership_change,
                                memberships_at)

from test_narrative_stale_24 import CO, EDGE, HELD_NONE, NEW, T, _record, _slots

D = date
T0 = datetime(2026, 11, 12, 5, tzinfo=timezone.utc)          # 已定價那段寫下那天（台北 11-12 下午）
JOIN = datetime(2026, 12, 1, 4, 59, tzinfo=timezone.utc)     # 組換版那一刻（台北 12-01 中午）
TODAY = D(2026, 12, 3)
NOW = datetime(2026, 12, 3, 15, 59, tzinfo=timezone.utc)


def _cohort(cid: str, theme: str, members: list[tuple[str, str]], *, at: datetime, decided: date,
            supersedes: str | None = None) -> ThemeCohort:
    return ThemeCohort(cohort_id=cid, theme=theme,
                       members=tuple(CohortMember(t, c, "測試") for t, c in members), excluded=(), reason="測試",
                       decided_on=decided, pq2_ref=1, created_at=at, supersedes_id=supersedes)


#: 電力組：11-01 一版只有 B、C；12-01 換版加進 T（就是 1519.TW 那一型）
POWER_V1 = _cohort("tc_power1", "AI 資料中心電力", [("B", "co:b"), ("C", "co:c")],
                   at=datetime(2026, 11, 1, 3, tzinfo=timezone.utc), decided=D(2026, 11, 1))
POWER_V2 = _cohort("tc_power2", "AI 資料中心電力", [("B", "co:b"), ("C", "co:c"), (T, CO)], at=JOIN,
                   decided=D(2026, 12, 1), supersedes="tc_power1")


def _change(records, *, written=T0, now=NOW, today=TODAY):
    return membership_change(records, company_id=CO, ticker=T, written_at=written, written_day=written.date(), now=now,
                             today=today)


# ---------------------------------------------------------------------------
# ① 只比組帳
# ---------------------------------------------------------------------------

def test_joining_a_cohort_after_the_text_was_written_is_a_change() -> None:
    change = _change([POWER_V1, POWER_V2])
    assert change == {"written_on": "2026-11-12", "left": [],
                      "joined": [{"theme": "AI 資料中心電力", "cohort_id": "tc_power2", "decided_on": "2026-12-01"}]}
    reason = cohort_change_reason(change)
    assert reason.startswith(COHORT_CHANGED_PREFIX) and "tc_power2" in reason and "2026-11-12" in reason
    assert rewrite_words([reason]) == ["組變了"]


def test_the_join_names_the_first_version_that_included_it() -> None:
    """KSHINTL.NS 那一型：12-01 那一版加進來、12-03 又換一版（加別家、它還在）——印 12-01 那一版，不印現行版。"""
    power_v3 = _cohort("tc_power3", "AI 資料中心電力", [("B", "co:b"), ("C", "co:c"), (T, CO), ("D", "co:d")],
                       at=NOW - timedelta(hours=2), decided=TODAY, supersedes="tc_power2")
    assert _change([POWER_V1, POWER_V2, power_v3])["joined"] == [
        {"theme": "AI 資料中心電力", "cohort_id": "tc_power2", "decided_on": "2026-12-01"}]


def test_the_cohort_adding_somebody_else_is_not_a_change() -> None:
    """本來就在組裡、組加了別家：它的組主張沒錯，不叫重寫（組的中位數是 placeholder，自己會換）。"""
    with_t = _cohort("tc_a", "光纖", [(T, CO)], at=datetime(2026, 10, 1, tzinfo=timezone.utc), decided=D(2026, 10, 1))
    more = _cohort("tc_b", "光纖", [(T, CO), ("X", "co:x")], at=JOIN, decided=D(2026, 12, 1), supersedes="tc_a")
    assert _change([with_t, more]) is None


def test_leaving_a_cohort_is_a_change_and_names_the_version_that_dropped_it() -> None:
    dropped = _cohort("tc_power3", "AI 資料中心電力", [("B", "co:b")], at=NOW - timedelta(hours=2), decided=TODAY,
                      supersedes="tc_power2")
    change = _change([POWER_V1, POWER_V2, dropped], written=JOIN + timedelta(days=1))
    assert change["joined"] == [] and change["left"] == [
        {"theme": "AI 資料中心電力", "cohort_id": "tc_power3", "decided_on": "2026-12-03"}]
    assert "離開「AI 資料中心電力」" in cohort_change_reason(change)


def test_membership_is_matched_by_company_id_not_ticker() -> None:
    """INV-1：組員寫的是交易代號（例：SIVEF），敘事是研究代號——比 company_id。"""
    alias = _cohort("tc_alias", "CPO", [("AEVA.X", CO)], at=JOIN, decided=D(2026, 12, 1))
    assert set(memberships_at([alias], company_id=CO, ticker=T, at=NOW, day=TODAY)) == {"CPO"}
    assert memberships_at([alias], company_id="co:other", ticker="AEVA.X", at=NOW, day=TODAY) == {}


def test_a_version_written_after_the_text_counts_as_after_even_if_decided_earlier() -> None:
    """組帳那一版 12-01 才寫進 ledger、decided_on 寫成 11-10：11-12 寫已定價的人看不到它——算「之後變的」。"""
    backdated = _cohort("tc_back", "稀土", [(T, CO)], at=JOIN, decided=D(2026, 11, 10))
    assert _change([backdated])["joined"][0]["cohort_id"] == "tc_back"


def test_a_future_decided_version_is_not_in_effect_yet() -> None:
    """decided_on 在今天之後的那一版還沒生效（與 `select_current` 同一個挑法）。"""
    future = _cohort("tc_future", "稀土", [(T, CO)], at=JOIN, decided=D(2026, 12, 20))
    assert _change([future]) is None


# ---------------------------------------------------------------------------
# ② 寫下那一刻＝已定價格這段文字最早出現的那一版
# ---------------------------------------------------------------------------

def _version(priced: str, at: datetime, supersedes: str | None = None, **slot_changes: str):
    slots = _slots()
    slots["priced_in"] = {"text": priced, "evidence_refs": ["graph://x"]}
    for key, text in slot_changes.items():
        slots[key] = {"text": text, "evidence_refs": ["graph://x"]}
    return parse_brief_record(_record(slots=slots, stamp=at, supersedes=supersedes))


NOT_IN = "已定價：自家三年 {own_history_basis} 的第 {own_history_pctile} 百分位；不在主題等權組（{cohort_median}）。"
IN = "已定價：自家三年 {own_history_basis} 的第 {own_history_pctile} 百分位；它在「AI 資料中心電力」主題等權組裡（2026-12-01 起），同口徑中位數 {cohort_median}。"


def _row(records, *, cohorts=(POWER_V1, POWER_V2), today=TODAY):
    rows = {("tech:npo", "layer"): {"node": "tech:npo", "unit": "layer", "reading_id": NEW, "status": "current",
                                    "kind": "neither"}}
    return derive_row(T, CO, records=records, today=today, reading_rows=rows, watches=[], lifecycle={}, edge=EDGE,
                      three_questions=None, held=HELD_NONE,
                      cohort_records=list(cohorts) if cohorts is not None else None)


def test_the_row_the_board_list_and_the_count_carry_a_cohort_change() -> None:
    records = [_version(NOT_IN, T0)]
    row = _row(records)
    assert row["cohort_changed"]["joined"][0]["cohort_id"] == "tc_power2"
    assert "組變了" in row["rewrite_words"]
    items = [i for i in board_rewrite([row], []) if i["kind"] == "cohort"]
    assert items == [{"kind": "cohort", "ticker": T, "company_id": CO, "brief_id": records[0].brief_id,
                      "written_on": "2026-11-12", "left": [],
                      "joined": [{"theme": "AI 資料中心電力", "cohort_id": "tc_power2", "decided_on": "2026-12-01"}]}]
    board = assemble_board([row], universe=[T], held=HELD_NONE, narrative_rewrite=board_rewrite([row], []))
    assert board["counts"]["cohort_changed"] == 1


def test_copying_the_priced_text_into_a_new_version_does_not_reset_the_clock() -> None:
    """12-02 只改別格、已定價那段一字不差照抄：那句還是 11-12 寫的「不在組」——照樣叫重寫。"""
    first = _version(NOT_IN, T0)
    copied = _version(NOT_IN, JOIN + timedelta(days=1), first.brief_id, our_bet="賭層的量，改一個字。")
    assert _row([first, copied])["cohort_changed"] is not None


def test_a_withdrawn_then_reinstated_narrative_counts_from_the_reinstatement() -> None:
    """撤回後重新上架、已定價那段照抄：往回走遇到撤回版就停——寫下那天是重新上架那天（12-02，那時它在電力組），
    之後離組要叫重寫；從 11-12 算的話前後都不在組，會漏掉。"""
    plain = "已定價：自家三年 {own_history_basis} 的第 {own_history_pctile} 百分位。"
    first = _version(plain, T0)
    slots = _slots()
    slots["priced_in"] = {"text": plain, "evidence_refs": ["graph://x"]}
    retract = parse_brief_record(brief_record(
        company_id=CO, ticker=T, slots=slots, record_version=RECORD_VERSION_V2,
        rides=[{"node": "tech:npo", "unit": "layer", "reading_id": NEW}], disproof=[],
        answers={"priced_in": "yes", "in_numbers": "yes"},
        candidate_state={"state": "pass", "watch_id": None, "reason": "不要：測試"},
        supersedes_id=first.brief_id, retracted=True, created_at=JOIN - timedelta(days=1)))
    back = _version(plain, JOIN + timedelta(days=1), retract.brief_id)
    dropped = _cohort("tc_power3", "AI 資料中心電力", [("B", "co:b")], at=NOW - timedelta(hours=2), decided=TODAY,
                      supersedes="tc_power2")
    row = _row([first, retract, back], cohorts=(POWER_V1, POWER_V2, dropped))
    assert row["brief_id"] == back.brief_id
    assert row["cohort_changed"] == {"written_on": "2026-12-02", "joined": [], "left": [
        {"theme": "AI 資料中心電力", "cohort_id": "tc_power3", "decided_on": "2026-12-03"}]}


def test_rewriting_the_priced_text_after_the_change_clears_it() -> None:
    first = _version(NOT_IN, T0)
    fixed = _version(IN, JOIN + timedelta(days=2), first.brief_id)
    row = _row([first, fixed])
    assert row["cohort_changed"] is None and not any(r.startswith(COHORT_CHANGED_PREFIX) for r in row["rewrite"])


def test_cohorts_not_loaded_is_not_computed_not_unchanged() -> None:
    row = _row([_version(NOT_IN, T0)], cohorts=None)
    assert row["cohort_changed"] is None and "組變了" not in row["rewrite_words"]
    assert cohort_check({"cohort_records": None, "cohort_records_note": "OSError: x"}) == {
        "status": "unavailable", "reason": "OSError: x", "parse_errors": None}
    assert cohort_check({"cohort_records": [], "cohort_parse_errors": ["a.jsonl:3: bad"]})["status"] == "partial"
    assert cohort_check({"cohort_records": [], "cohort_parse_errors": []}) == {
        "status": "ok", "reason": None, "parse_errors": 0}


def test_the_artifact_carries_the_cohort_check_and_an_old_board_reads_as_not_computed() -> None:
    """⑤ 讀的是物化後的候選板：這一格掉在物化層＝⑤ 永遠印「組變了這次沒算」，或更糟——被讀成 0。"""
    from webapp.materialize import build_candidates_artifact

    old = build_candidates_artifact({"counts": {}, "groups": {}, "side_groups": {}})
    assert old["cohort_check"] == {"status": "unavailable", "reason": "板上沒有這一格", "parse_errors": None}
    check = {"status": "partial", "reason": "x.jsonl:3: bad", "parse_errors": 1}
    assert build_candidates_artifact({"counts": {}, "cohort_check": check})["cohort_check"] == check
    # 其他都沒變、只有組帳由讀得到變讀不到：物化檔也算認知變了（新鮮度身分「會變的都要在」）
    ok = build_candidates_artifact({"counts": {}, "cohort_check": {"status": "ok", "reason": None, "parse_errors": 0}})
    assert ok["freshness_identity"] != old["freshness_identity"]

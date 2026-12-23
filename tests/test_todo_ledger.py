"""待做清單（短版 ⑤）與涵蓋登記表（2026-10-22 使用者：「要確保以後的東西都不會被計數漏掉」）。

這支測試的重點是第一段：**系統裡每一種狀態都要登記去處**（⑤ 的哪一格、③、有到期的等事件、機械段、終局、題庫、
Phase plan）。狀態清單一律從各自的 SSOT 列舉——以後誰新增一種 lead／watch／pq2／假說／thesis／候選／讀圖狀態、
或一個佇列段、一種到期類型，沒有登記就在這裡紅（L14：會自己出現的計數器才算防呆）。
"""
from __future__ import annotations

import ast
import inspect
from datetime import date, datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from engine_b import todo_ledger as tl

TODAY = date(2026, 10, 22)
#: 候選板「何時格的裁決點」兩半都核了（2026-11-10）——沒帶這一格的板，⑤ 會多一句「只核了日期」
CHECKPOINT_OK = {"status": "ok", "filings": "ok", "calendar": "ok", "reason": None}
#: 候選板「組變了」算了（2026-12-03，failure log #164 第 3 次）——沒帶這一格的板，⑤ 會多一句「組變了這次沒算」
COHORT_OK = {"status": "ok", "reason": None, "parse_errors": 0}


# ---------------------------------------------------------------------------
# 一、涵蓋登記表：每一種狀態都有去處
# ---------------------------------------------------------------------------

def _vocabularies() -> dict[str, set[str]]:
    from alpha.bet_line import BET_LINE_STATES
    from alpha.candidates import GOING_CONCERN_STATES, GROUPS, SIDE_GROUPS
    from alpha.providers.theme_cohorts import COHORT_STATES
    from alpha.narrative.story import DOUBLING_KINDS
    from alpha.providers.fact_anchors import ANCHOR_SCOPE
    from alpha.providers.fact_checks import FACT_CHECK_GAP_KINDS
    from alpha.providers.stories import STORY_GAP_KINDS
    from alpha.providers.story_pages import STORY_PAGE_GAP_KINDS
    from alpha.structure_reading.staleness import READING_STATUSES
    from alpha.providers.three_lines import STALE_STATES
    from crons.heartbeat import THESIS_STATUSES
    from engine_b import admission_audit
    from engine_b import event_watch as ew
    from engine_b import hypotheses, leads
    from engine_b import queue_segments as qs
    from engine_b import source_scout

    return {
        "scout_landing": set(source_scout.LANDING_STATES),
        "lead": set(leads.ALL_STATUSES),
        "segment": {s.key for s in qs.SEGMENTS},
        "watch": set(qs.WATCH_STATUSES),
        "expiry": set(ew.EXPIRY_CLASSES),
        "dispatch": {str(d) if d else "none" for d in qs.DISPATCH_STATUSES},
        "hypothesis": set(hypotheses.HYPOTHESIS_STATUSES),
        "thesis": set(THESIS_STATUSES),
        "candidate": set(GROUPS) | set(SIDE_GROUPS) | {"no_narrative"},
        "reading": set(READING_STATUSES),
        "story": set(STORY_GAP_KINDS),
        "story_page": set(STORY_PAGE_GAP_KINDS),
        "fact_check": set(FACT_CHECK_GAP_KINDS),
        "fact_anchor": set(ANCHOR_SCOPE),
        "admission_audit": set(admission_audit.AUDIT_STATES),
        "bet_line": set(BET_LINE_STATES),
        "doubling": set(DOUBLING_KINDS),
        "going_concern": set(GOING_CONCERN_STATES),
        "cohort": set(COHORT_STATES),
        "three_lines_card": set(STALE_STATES),
    }


@pytest.mark.parametrize("prefix", ["lead", "segment", "watch", "expiry", "dispatch", "hypothesis", "thesis",
                                    "candidate", "reading", "story", "story_page", "fact_check", "fact_anchor",
                                    "admission_audit", "bet_line", "doubling", "going_concern", "cohort",
                                    "three_lines_card", "scout_landing"])
def test_every_state_in_every_vocabulary_has_a_registered_destination(prefix: str) -> None:
    missing = sorted(v for v in _vocabularies()[prefix] if f"{prefix}:{v}" not in tl.COVERAGE)
    assert not missing, (f"{prefix} 有狀態沒登記去處：{missing}——新增狀態時先在 engine_b/todo_ledger.py 的 COVERAGE "
                         "寫它落在 ⑤ 哪一格、或為什麼不是研究待做（③／等事件／機械段／終局／題庫／Phase plan）")


def test_every_destination_is_a_ledger_cell_or_a_declared_non_todo() -> None:
    bad = {k: v for k, v in tl.COVERAGE.items() if v not in tl.LEDGER_BY_KEY and v not in tl.DESTINATIONS}
    assert not bad


def test_every_ledger_cell_is_the_destination_of_something() -> None:
    """沒有任何狀態指到的格是死格——它恆為 0，會讓人以為那類事情被看著。"""
    targets = set(tl.COVERAGE.values())
    assert not [r.key for r in tl.LEDGER if r.key not in targets]


def test_expiry_classes_constant_matches_the_function_body() -> None:
    from engine_b import event_watch as ew

    tree = ast.parse(inspect.getsource(ew.expiry_class))
    returned = {n.value.value for n in ast.walk(tree) if isinstance(n, ast.Return) and isinstance(n.value, ast.Constant)}
    assert returned == set(ew.EXPIRY_CLASSES)


def test_the_snapshot_carries_every_ledger_cell_and_the_brief_reads_the_ledger() -> None:
    from crons.daily_brief import TODO_COUNTERS
    from crons.heartbeat import SNAPSHOT_KEYS

    assert set(tl.LEDGER_KEYS) <= set(SNAPSHOT_KEYS)
    assert [k for k, _ in TODO_COUNTERS] == list(tl.LEDGER_KEYS)
    # 「等你提供的文件」是使用者的動作：只住 ③b，不算研究待做
    assert "pq2.source_trace_review" not in dict(TODO_COUNTERS)


# ---------------------------------------------------------------------------
# 二、每一格的計數規則
# ---------------------------------------------------------------------------

def _brief(company: str, *, state: str = "missing", brief_id: str = "ib_1", ticker: str = "T", rides=()):
    return SimpleNamespace(company_id=company, ticker=ticker, brief_id=brief_id,
                           candidate_state=SimpleNamespace(state=state, watch_id="ew_x"), rides=tuple(rides),
                           disproof=(), retracted=False)


def _collect(**over):
    params = dict(today=TODAY, leads_store={"leads": {}}, watches=[], todo_items=[], hypotheses=[], briefs=[],
                  reading_needs_reread=0, layer_note_reread=0,
                  candidates={"counts": {}, "new_edges_check": {"status": "ok"},
                              "reading_change_check": {"status": "ok", "unchecked": 0},
                              "checkpoint_check": CHECKPOINT_OK}, thesis_due=[])
    loaders = {"classification_gaps": lambda: [], "undisposed": lambda: [], "parked_without_expiry": lambda: [],
               "stale_lead_entities": lambda: 0, "story_page_gaps": lambda: [],
               "story_page_companies": lambda: set(), "current_stories": lambda: {},
               "admission_audit_ledger": lambda: ([], []), "pending_going_concern": lambda: {},
               "three_line_cards": lambda: {"cards": [], "ledger_errors": []},
               "scout_unlanded": lambda: ([], 0)}
    loaders.update(over.pop("loaders", {}))       # 只換掉測試點名的那幾個；其餘不讀真的 ledger
    params.update(over, loaders=loaders)
    return {row.key: row for row in tl.collect(**params)}


def test_unclassified_leads_are_their_own_cell_and_not_double_counted_in_leads() -> None:
    leads = {"leads": {"a": {"status": "triaged_go"}, "b": {"status": "triaged_go"}, "c": {"status": "researching"}}}
    rows = _collect(leads_store=leads, loaders={"classification_gaps": lambda: [{"lead_id": "b"}],
                                                "undisposed": lambda: [], "parked_without_expiry": lambda: [],
                                                "stale_lead_entities": lambda: 0})
    assert rows["todo.unclassified"].count == 1
    assert rows["todo.leads"].count == 2 and "缺分類" in rows["todo.leads"].note


def test_narrative_source_watches_are_not_counted_as_unchecked() -> None:
    """舊 ⑤ 把敘事來源的醒來同時算進「未檢」與「敘事該重寫」；現在照佇列段分開。"""
    reading = {"watch_id": "ew_1", "status": "fired", "kind": "semantic_condition", "source_ref": "reading:sr_1#1",
               "disproof_ref": "reading:sr_1#1", "woken_by": {"at": "2026-10-20T00:00:00+00:00"}}
    brief = {"watch_id": "ew_2", "status": "fired", "kind": "semantic_condition", "source_ref": "brief:ib_1#1",
             "disproof_ref": "brief:ib_1#1", "woken_by": {"at": "2026-10-21T00:00:00+00:00"}}
    wake = {"watch_id": "ew_3", "status": "fired", "kind": "date", "wake_brief": "co:a"}
    rows = _collect(watches=[reading, brief, wake], briefs=[_brief("co:a")])
    assert rows["todo.semantic"].count == 1 and rows["todo.semantic"].oldest_days == 2
    assert rows["todo.narrative"].count == 1          # 同一家公司（brief: 與 wake_brief）只算一檔
    assert "watch 醒 2 條" in rows["todo.narrative"].work


def test_broken_waits_catch_the_four_kinds_seen_on_2026_10_22() -> None:
    leads = {"leads": {"L1": {"status": "parked", "refs": {"trace_requires_user": "true"}},
                       "L2": {"status": "parked", "refs": {"trace_requires_user": "true", "pq2_ref": "701"}}}}
    watches = [{"watch_id": "ew_9", "status": "active", "wake_brief": "co:pass"},
               {"watch_id": "ew_8", "status": "active", "wake_brief": "co:wait"}]
    hyps = [{"hypothesis_id": "hy_1", "status": "active"}, {"hypothesis_id": "hy_2", "status": "verified"}]
    rows = _collect(leads_store=leads, watches=watches, hypotheses=hyps,
                    briefs=[_brief("co:pass", state="pass"), _brief("co:wait", state="priced_wait", brief_id="ib_2")],
                    loaders={"classification_gaps": lambda: [], "undisposed": lambda: [],
                             "parked_without_expiry": lambda: [{"lead_id": "L9"}], "stale_lead_entities": lambda: 0})
    row = rows["todo.broken_waits"]
    assert row.count == 4                              # 停放沒到期 1＋等使用者沒 pq2 1＋敘事不等的喚醒 1＋假說沒 watch 1
    assert all(w in row.work for w in ("停放沒到期 1", "等使用者卻沒 pq2 1", "敘事不等的喚醒 watch 1", "假說沒 watch 1"))


def test_requires_user_without_pq2_sees_open_todo_items_pointing_back() -> None:
    """對稱面同 `leads.parked_without_expiry`：「向你要文件」的 pq2 項目以 ref_id 指回 lead、lead 不回寫 pq2_ref——
    開著的項目算有 pq2；已結案的不算（2026-10-31 實測 [897]–[899] 三則全被算成接不上）。"""
    leads = {"L1": {"status": "parked", "refs": {"trace_requires_user": "true"}},
             "L2": {"status": "parked", "refs": {"trace_requires_user": "true"}},
             "L3": {"status": "parked", "refs": {"trace_requires_user": "true"}}}
    items = [{"ref_id": "L2", "resolved_at": None}, {"ref_id": "L3", "resolved_at": "2026-10-30T00:00:00+00:00"}]
    assert tl.requires_user_without_pq2(leads, [], items) == ["L1", "L3"]
    rows = _collect(leads_store={"leads": leads}, todo_items=items)
    assert "等使用者卻沒 pq2 2" in rows["todo.broken_waits"].work


def test_a_waiting_narrative_may_have_several_wake_watches() -> None:
    """AXTI：候選狀態指 ew_0148，財報後另登一筆 ew_1433——兩筆都在等，不是孤兒。"""
    watches = [{"watch_id": "ew_0148", "status": "active", "wake_brief": "co:axt"},
               {"watch_id": "ew_1433", "status": "active", "wake_brief": "co:axt"}]
    assert tl.orphan_wake_briefs(watches, [_brief("co:axt", state="priced_wait")]) == []
    assert tl.orphan_wake_briefs(watches, []) == ["ew_0148", "ew_1433"]          # 沒有現行敘事（撤回）


def _board(*items, check: str = "ok", reading_check: dict | None = None):
    return {"counts": {}, "narrative_rewrite": list(items), "new_edges_check": {"status": check},
            "reading_change_check": reading_check or {"status": "ok", "unchecked": 0},
            "checkpoint_check": CHECKPOINT_OK, "cohort_check": COHORT_OK}


def test_a_narrative_riding_a_superseded_reading_needs_a_rewrite() -> None:
    """騎舊讀圖由候選板清單帶進來（kind=rides；候選板是唯一 owner）——⑤ 不自己再讀讀圖算一份。"""
    ride = {"kind": "rides", "ticker": "A", "company_id": "co:a", "brief_id": "ib_1", "node": "tech:x",
            "unit": "layer", "reading_id": "sr_old", "current_reading_id": "sr_new"}
    rows = _collect(candidates=_board(ride, dict(ride, node="tech:y")))
    row = rows["todo.narrative"]
    assert row.count == 1 and "騎舊讀圖 1（A）" in row.work and row.note is None   # 同一檔騎兩份舊讀圖只算一檔


def test_new_edges_the_narrative_never_read_count_once_per_company_and_name_it() -> None:
    """敘事 stale ③：正文寫完後圖上有新邊、敘事沒讀過——點名是哪幾檔（drain 照名字去改）；同一檔同時有 watch 醒
    與新邊沒讀只算一檔。"""
    brief_watch = {"watch_id": "ew_2", "status": "fired", "kind": "semantic_condition", "source_ref": "brief:ib_1#1",
                   "disproof_ref": "brief:ib_1#1", "woken_by": {"at": "2026-10-21T00:00:00+00:00"}}
    edges = {"kind": "new_edges", "ticker": "T", "company_id": "co:a", "brief_id": "ib_1",
             "edges": [{"src": "co:a", "relation": "SUPPLIES", "dst": "co:b", "at": "2026-10-20", "docs": ["d1"]}]}
    other = dict(edges, ticker="B", company_id="co:b", brief_id="ib_2")
    row = _collect(watches=[brief_watch], briefs=[_brief("co:a")], candidates=_board(edges, other))["todo.narrative"]
    assert row.count == 2 and "新邊沒讀 2（B、T）" in row.work and "watch 醒 1 條" in row.work


def test_reading_kind_and_supply_count_changes_are_named_and_counted_once_per_company() -> None:
    """敘事 stale ②④（2026-11-03）：候選板清單 kind=reading_kind／supply_count——⑤ 點名是哪幾檔；同一檔兩種都有只算一檔。"""
    base = {"ticker": "AEVA", "company_id": "co:aeva", "brief_id": "ib_1", "node": "tech:npo", "unit": "layer",
            "body_reading_id": "sr_old", "current_reading_id": "sr_new"}
    row = _collect(candidates=_board(dict(base, kind="reading_kind"), dict(base, kind="supply_count"),
                                     dict(base, kind="supply_count", ticker="COHR", company_id="co:cohr")))["todo.narrative"]
    assert row.count == 2 and row.note is None
    assert "判讀變了 1（AEVA）" in row.work and "家數變了 2（AEVA、COHR）" in row.work


def test_a_passed_checkpoint_is_named_and_counted_once_per_company() -> None:
    """何時格的裁決點已過（2026-11-10，failure log #150）：候選板清單 kind=checkpoint——⑤ 點名是哪幾檔；同一檔另有別的
    原因（騎舊讀圖）只算一檔。"""
    cp = {"kind": "checkpoint", "ticker": "PSIX", "company_id": "co:psix", "brief_id": "ib_1", "checkpoint_kind": "filing",
          "since": "2026-10-28", "form": "10-Q", "filed": "2026-11-05", "lead_id": "lead_x"}
    ride = {"kind": "rides", "ticker": "PSIX", "company_id": "co:psix", "brief_id": "ib_1", "node": "tech:x",
            "unit": "layer", "reading_id": "sr_old", "current_reading_id": "sr_new"}
    row = _collect(candidates=_board(cp, ride, dict(cp, ticker="AAOI", company_id="co:aaoi")))["todo.narrative"]
    assert row.count == 2 and row.note is None
    assert "裁決點過了 2（AAOI、PSIX）" in row.work and "騎舊讀圖 1（PSIX）" in row.work


def test_cohort_change_is_retired_from_narrative_rewrite() -> None:
    """Phase 9A Step 9A.4：組變了（kind=cohort）已停辦，不再觸發 todo.narrative，也不再報組帳雜訊。"""
    joined = {"kind": "cohort", "ticker": "GLW", "company_id": "co:corning", "brief_id": "ib_1", "written_on": "2026-10-05",
              "joined": [{"theme": "光纖", "cohort_id": "tc_1", "decided_on": "2026-10-28"}], "left": []}
    cp = {"kind": "checkpoint", "ticker": "GLW", "company_id": "co:corning", "brief_id": "ib_1", "checkpoint_kind": "date",
          "since": "2026-10-05", "checkpoint": "2026-11-01"}
    row = _collect(candidates=_board(joined, cp, dict(joined, ticker="USAR", company_id="co:usar")))["todo.narrative"]
    assert row.count == 1 and row.note is None
    assert "裁決點過了 1（GLW）" in row.work and "組變了" not in (row.work or "")


def test_kinds_the_ledger_does_not_own_are_not_counted_twice() -> None:
    """連結斷與 watch 待重寫 ⑤ 自己由 watch registry 算；候選板清單裡的同一件事不再加一次。"""
    board = _board({"kind": "link", "ticker": "A", "company_id": "co:a"},
                   {"kind": "watch", "ticker": "A", "company_id": "co:a", "watch_id": "ew_1"})
    assert _collect(candidates=board)["todo.narrative"].count == 0


@pytest.mark.parametrize("candidates, note", [
    (None, "候選板未讀到——騎舊讀圖、判讀／家數變了、新邊沒讀、裁決點過了、前提失效沒算進來"),
    ({"counts": {}, "narrative_rewrite": [], "new_edges_check": {"status": "unavailable", "reason": "SystemExit"},
      "reading_change_check": {"status": "ok", "unchecked": 0}, "checkpoint_check": CHECKPOINT_OK},
     "新邊沒讀這次沒算（候選板沒讀到圖）"),
    ({"counts": {}, "narrative_rewrite": []},                                          # 改版前的舊 artifact：三種都沒算
     "新邊沒讀這次沒算（候選板沒讀到圖）；判讀／家數變了這次沒算（候選板沒讀到讀圖紀錄，或是舊板）；"
     "裁決點過了只核了日期——申報、佔位字那一半這次沒核（舊板沒有這一格）"),
    ({"counts": {}, "narrative_rewrite": [], "new_edges_check": {"status": "ok"},
      "reading_change_check": {"status": "ok", "unchecked": 2}, "checkpoint_check": CHECKPOINT_OK},
     "判讀／家數變了有 2 格沒比成（正文寫時騎的讀圖紀錄找不到）"),
    ({"counts": {}, "narrative_rewrite": [], "new_edges_check": {"status": "ok"},             # lead 池讀不到（2026-11-10）
      "reading_change_check": {"status": "ok", "unchecked": 0},
      "checkpoint_check": {"status": "partial", "filings": "unavailable", "calendar": "ok",
                           "reason": "lead 池讀不到（OSError: x）"}},
     "裁決點過了只核了日期——申報那一半這次沒核（lead 池讀不到（OSError: x））"),
])
def test_new_edges_not_checked_is_said_not_printed_as_zero(candidates, note) -> None:
    """圖或候選板讀不到時「新邊沒讀」是沒算，不是 0（INV-3）——而且**印出來**：0 的格也帶著註記。"""
    rows = _collect(candidates=candidates)
    assert rows["todo.narrative"].count == 0 and rows["todo.narrative"].note == note
    zero_line = tl.render_cells(list(rows.values()))[1]
    assert f"敘事該重寫（{note}）" in zero_line


def test_an_unreadable_source_is_none_not_zero() -> None:
    def boom():
        raise OSError("ledger 不在")

    rows = _collect(loaders={"classification_gaps": boom, "undisposed": lambda: [],
                             "parked_without_expiry": lambda: [], "stale_lead_entities": lambda: 0},
                    reading_needs_reread=None)
    assert rows["todo.unclassified"].count is None and "OSError" in rows["todo.unclassified"].reason
    assert rows["todo.reading"].count is None
    text = "\n".join(tl.render_cells(list(rows.values())))
    assert "未讀到（不是 0）" in text and "缺分類" in text.split("未讀到")[1]


def test_thesis_due_counts_only_what_has_not_been_minted() -> None:
    pool = [{"type": "thesis_lifecycle", "title": "thesis axt_inp 該核查", "resolved_at": None}]
    rows = _collect(todo_items=pool, thesis_due=["axt_inp", "sivers"])
    assert rows["todo.thesis_due"].count == 1 and rows["todo.thesis_due"].work == "sivers"


def test_story_gaps_helper_still_works_while_ledger_cell_is_retired() -> None:
    """Phase 9A Step 9A.4：9 格短故事維護（todo.story）移出 ⑤ 轉 retired_admin；底層 story_gaps 函式仍保留相容。"""
    from alpha.providers.stories import STORY_GAP_KINDS, story_gaps

    briefs = [_brief("co:a", brief_id="ib_new", ticker="A"), _brief("co:b", brief_id="ib_b", ticker="B"),
              _brief("co:c", brief_id="ib_c", ticker="C")]
    gaps = story_gaps(briefs, stories={"ib_c": {"story_id": "st_c"}}, all_story_briefs={"ib_old": "co:a"})
    assert [(g["ticker"], g["kind"]) for g in gaps] == [("A", "stale"), ("B", "never")]
    assert {g["kind"] for g in gaps} == set(STORY_GAP_KINDS)
    assert "todo.story" not in tl.LEDGER_BY_KEY
    assert tl.COVERAGE["story:never"] == "retired_admin" and tl.COVERAGE["story:stale"] == "retired_admin"


def _page_gap_rows(ticker: str, decl: dict, brief) -> list[dict]:
    """照 `story_pages.gaps_now` 的形狀，用真的 `page_gaps` 做一檔的對不上（不讀帳）。"""
    from alpha.providers.story_pages import page_gaps

    record = {"brief_id": "ib_old", "page_id": f"sp_{ticker.lower()}", "created_at": "2026-10-15T00:00:00+00:00",
              "declaration": decl}
    return [{"ticker": ticker, "company_id": f"co:{ticker.lower()}", "page_id": record["page_id"], **g,
             "since": "2026-10-15"} for g in page_gaps(record, brief)]


def test_story_page_gaps_count_tickers_one_fixture_per_kind() -> None:
    """⑤「故事頁該對版」＝`python -m alpha story-page gaps` 同一個判定（L16）：三種各一檔；一檔兩種算一檔、兩種都點名。"""
    from alpha.providers.story_pages import STORY_PAGE_GAP_KINDS

    current = SimpleNamespace(brief_id="ib_old", created_on=date(2026, 10, 1), rides=(SimpleNamespace(node="tech:a"),))
    newer = SimpleNamespace(brief_id="ib_new", created_on=date(2026, 10, 20), rides=(SimpleNamespace(node="tech:a"),))
    gaps = [*_page_gap_rows("A", {"rides": ["tech:a"]}, newer),                                   # 敘事換版
            *_page_gap_rows("B", {"rides": ["tech:a"], "waits": [{"key": "w1", "watch_id": None}]}, current),
            *_page_gap_rows("C", {"rides": ["tech:x"], "graph_gaps": [{"text": "缺一層", "lead_ids": []}],
                                  "waits": [{"key": "w2", "watch_id": None}]}, current)]
    assert [(g["ticker"], g["kind"]) for g in gaps] == [("A", "stale"), ("B", "unregistered_wait"),
                                                        ("C", "unregistered_wait"), ("C", "ride_mismatch")]
    assert {g["kind"] for g in gaps} == set(STORY_PAGE_GAP_KINDS)
    row = _collect(loaders={"story_page_gaps": lambda: gaps})["todo.story_page"]
    assert row.count == 3                                                   # 算檔，不算件（C 有兩種）
    assert row.work =="A（敘事換版）、B（等待沒登記）、C（等待沒登記／押的單位對不上）"
    assert row.oldest_days == (TODAY - date(2026, 10, 15)).days
    assert tl.LEDGER_BY_KEY["todo.story_page"].owner == "round"
    assert [c["label"] for c in tl.round_left([row])] == ["故事頁該對版"]


def test_story_page_ledger_unreadable_is_not_zero_and_other_cells_still_print() -> None:
    """帳讀不到＝未讀到（INV-3）；這一格的 loader 丟例外不拖垮整張表（plan 8.3 第④問）。"""
    def boom():
        raise ValueError("故事頁的帳有 1 行讀不懂")

    rows = _collect(loaders={"story_page_gaps": boom, "classification_gaps": lambda: [{"lead_id": "L1"}]})
    assert rows["todo.story_page"].count is None and "ValueError" in rows["todo.story_page"].reason
    assert rows["todo.unclassified"].count == 1                                  # 隔壁那一格照算
    lines = tl.render_cells(list(rows.values()))
    assert any(line.startswith("- ⚠ 未讀到") and "故事頁該對版" in line for line in lines)   # 未讀到另列，不是 0
    assert not any(line.startswith("- 0 的格") and "故事頁該對版" in line for line in lines)


def test_retired_admin_cells_are_removed_from_ledger_and_routed_in_coverage() -> None:
    """Phase 9A Step 9A.4：八個重複行政填空／舊門檻格自 LEDGER 移除，並在 COVERAGE 全數明確指向 retired_admin。"""
    retired_cells = (
        "todo.fact_anchor", "todo.fact_check", "todo.story", "todo.bet_line",
        "todo.bet_vague", "todo.no_check_day", "todo.no_cohort", "todo.edge_no_narrative",
    )
    assert not (set(retired_cells) & set(tl.LEDGER_BY_KEY))
    assert not (set(retired_cells) & set(_collect()))
    for cov_key in ("fact_anchor:held", "fact_anchor:open", "fact_check:brief", "fact_check:story",
                    "story:never", "story:stale", "bet_line:not_written", "bet_line:stale",
                    "doubling:vague", "check_day:none", "cohort:none", "brief:cohort_changed",
                    "candidate:no_narrative", "segment:forward_view_backlog"):
        assert tl.COVERAGE[cov_key] == "retired_admin", cov_key


def test_pending_admission_tickers_resolves_the_focus_through_the_research_action(monkeypatch) -> None:
    from alpha.providers import closure as provider

    actions = {"ra_a": {"payload": {"focus_company_id": "co:robotechnik_intelligent"}}}
    monkeypatch.setattr("intake.actions.read_action", lambda ref_id: actions[ref_id])
    monkeypatch.setattr(provider, "_research_ticker", lambda cid, registry=None: {
        "co:robotechnik_intelligent": "300757.SZ"}.get(cid))
    pool = {"items": [{"n": 905, "type": "ra_admission", "ref_id": "ra_a"},
                      {"n": 906, "type": "ra_admission", "ref_id": "ra_missing"},          # 讀不到那一號就不算
                      {"n": 700, "type": "ra_admission", "ref_id": "ra_a", "resolved_at": "2026-11-01"},
                      {"n": 897, "type": "source_trace_review", "ref_id": "ra_a"}]}
    assert provider.pending_admission_tickers(pool) == {"300757.SZ": 905}


def test_pending_admission_tickers_skips_a_superseded_packet(monkeypatch) -> None:
    """2026-12-05：[1025] 被 [1027] 取代（prepare --supersedes）、還沒 drop——⑤ 註記印「6656.T 等入圖 [1025]」，
    指向 apply 會拒收的那一號。被取代的包不算等入圖，同一檔落到新版的編號。"""
    from alpha.providers import closure as provider

    actions = {"ra_old": {"payload": {"focus_company_id": "co:inspec"}, "superseded_by": {"action_id": "ra_new"}},
               "ra_new": {"payload": {"focus_company_id": "co:inspec"}}}
    monkeypatch.setattr("intake.actions.read_action", lambda ref_id: actions[ref_id])
    monkeypatch.setattr(provider, "_research_ticker", lambda cid, registry=None: {"co:inspec": "6656.T"}.get(cid))
    pool = {"items": [{"n": 1025, "type": "ra_admission", "ref_id": "ra_old"},
                      {"n": 1027, "type": "ra_admission", "ref_id": "ra_new"}]}
    assert provider.pending_admission_tickers(pool) == {"6656.T": 1027}


def test_scout_posts_without_a_landing_are_a_round_cell(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """找帳號判成「是」還沒有去向的是研究的一輪要清的一格（使用者 2026-12-14「go A」；前一晚：「我在意的是flow 不漏」）。
    計數就是 `source_scout.unlanded`（`nominate --unlanded` 同一份判定，L16）；最老天數從**找到那一刻**算，不是貼文的發布日
    （缺口字搜的是近 90 天的舊貼文——拿發布日算，第一天就會亮「最老 ≥ 7 天」的警報）。"""
    from engine_b import source_scout as ss

    assert tl.LEDGER_BY_KEY["todo.scout_landing"].owner == "round" and "todo.scout_landing" in tl.ROUND_KEYS
    assert tl.LEDGER[-1].key == "todo.scout_landing"            # 新的格加在最後（9D 不可越線第 1 條：既有的順序不動）
    waiting = [{"candidate_id": "g1", "found_at": "2026-10-20T03:00:00+00:00", "post_published_at": "2026-08-01T00:00:00Z"},
               {"candidate_id": "g2", "found_at": "2026-10-21T03:00:00+00:00", "post_published_at": "2026-07-01T00:00:00Z"}]
    row = _collect(loaders={"scout_unlanded": lambda: (waiting, 0)})["todo.scout_landing"]
    assert (row.count, row.oldest_days, row.reason) == (2, (TODAY - date(2026, 10, 20)).days, None)
    assert _collect()["todo.scout_landing"].count == 0

    # 沒換掉讀帳的那一支時，讀的就是找帳號自己的三份帳（接線是真的，不是只有注入的那條路）
    scout = tmp_path / "scout"
    monkeypatch.setattr(ss, "SCOUT_DIR", scout)
    monkeypatch.delenv(ss.OWNER_ENV, raising=False)
    now = datetime(2026, 10, 22, 3, 0, tzinfo=timezone.utc)
    for cid, route in (("g1", "gap"), ("t1", "trail"), ("b1", "backfill")):
        ss._append(scout / "candidates.jsonl", {"candidate_id": cid, "route": route, "handle": "h",  # noqa: SLF001
                                                 "found_at": "2026-10-20T03:00:00+00:00"})
        ss.mark(scout, cid, "yes", by="tester", now=now)

    def from_the_real_ledger() -> int | None:
        others = {"classification_gaps": lambda: [], "undisposed": lambda: [], "parked_without_expiry": lambda: [],
                  "stale_lead_entities": lambda: 0, "story_page_gaps": lambda: [], "story_page_companies": lambda: set(),
                  "current_stories": lambda: {}, "admission_audit_ledger": lambda: ([], []),
                  "pending_going_concern": lambda: {}, "three_line_cards": lambda: {"cards": [], "ledger_errors": []}}
        cells = tl.collect(today=TODAY, leads_store={"leads": {}}, watches=[], todo_items=[], hypotheses=[], briefs=[],
                           reading_needs_reread=0, layer_note_reread=0, candidates=None, thesis_due=[], loaders=others)
        return {r.key: r for r in cells}["todo.scout_landing"].count

    assert from_the_real_ledger() == 2                          # 倒著找的「是」不用記去向
    ss.land(scout, "g1", "have", "lead_abc 已經有這件事", by="tester", now=now)
    ss.land(scout, "t1", "skip", "同一則新聞稿的轉貼", by="tester", now=now)
    assert from_the_real_ledger() == 0


def test_unreadable_scout_ledger_is_unread_not_zero() -> None:
    """三份帳任何一份有讀不懂的行＝不知道哪幾則記過去向：那一格是未讀到（None），不是 0（INV-3）——
    它歸一輪，未讀到會留在「這一輪沒清完」裡，不會被當成清完。變異：把 `if bad:` 那一段拿掉 → count 變 1、本條紅。"""
    rows = _collect(loaders={"scout_unlanded": lambda: ([{"candidate_id": "g1"}], 2)})
    cell = rows["todo.scout_landing"]
    assert cell.count is None and "2 行讀不懂" in cell.reason and "至少 1 則" in cell.reason
    assert "todo.scout_landing" in {r["key"] for r in tl.round_left(list(rows.values()))}

    def boom():
        raise OSError("disk")

    assert _collect(loaders={"scout_unlanded": boom})["todo.scout_landing"].count is None


# ---------------------------------------------------------------------------
# 三、一輪的終點與下一步貼（Phase 9E Step 9E.1；修訂 A14「研究的一輪有終點」）
# ---------------------------------------------------------------------------

def _counts(**values):
    base = {k: 0 for k in tl.LEDGER_KEYS}
    base.update({f"todo.{k}": v for k, v in values.items()})
    return base


def _ledger(**cells):
    """LedgerCount 序列：每格 (count, oldest_days)；沒寫的格全 0。"""
    out = []
    for row in tl.LEDGER:
        count, oldest = cells.get(row.key.removeprefix("todo."), (0, None))
        out.append(tl.LedgerCount(row.key, row.label, count, oldest_days=oldest))
    return out


CLEAN = {"finished_at": "2026-12-10T07:26:00+08:00", "by": "scheduled", "stopped_why": None, "round_left": []}
NO_ONE = {"decide": 0, "choose": 0, "docs": 0}


def test_every_cell_has_an_owner_from_the_closed_vocabulary() -> None:
    """每格標歸誰（L16：分類跟著格走）；做深那一邊只有兩格、順手的只有舊尺；被動格由這一欄導出，不留第二套分類。"""
    assert {row.owner for row in tl.LEDGER} <= set(tl.OWNERS)
    assert set(tl.DEEP_KEYS) == {"todo.deep_dive", "todo.three_lines_card"}
    assert tl.PASSIVE_KEYS == {"todo.retired_ruler"}
    assert set(tl.ROUND_KEYS) == set(tl.LEDGER_KEYS) - set(tl.DEEP_KEYS) - tl.PASSIVE_KEYS
    assert set(tl.STOP_REASONS) == {"time", "early", "quota", "error"}    # 沒有「這一輪的身分不能做」
    assert not hasattr(tl, "PROGRESS_LABELS") and not hasattr(tl, "next_prompt_legacy")


def test_a_finished_round_with_nothing_left_says_so_and_asks_nothing() -> None:
    text = tl.next_prompt(_ledger(), record=CLEAN, yours=NO_ONE)
    assert text.startswith("今天沒有要貼的（研究面最新到 12-10 07:26（排程那一輪跑完，流進來的都到終局）")
    assert "/research-drain" not in text


def test_new_inflow_after_a_clean_round_never_asks_you_to_drain() -> None:
    """系統不得因為「又流進新東西」叫你再清一次（修訂 A14）。變異：把這一句改成推 /research-drain → 本條紅。"""
    text = tl.next_prompt(_ledger(semantic=(3, 0), leads=(2, 1)), record=CLEAN, yours=NO_ONE)
    assert "研究面最新到 12-10 07:26" in text and "收尾後淨增 5 件，下次自動續查未確認" in text
    assert "/research-drain" not in text and "要清的" not in text


@pytest.mark.parametrize("by", ["interactive", "scheduled"])
def test_handoff_does_not_infer_account_exhaustion_from_quality_stop(by) -> None:
    # 12/23 互動輪重複推導後停下。兩個入口都會將品質降級和額度限制記成同一個鍵。
    rec = {**CLEAN, "by": by, "stopped_why": "quota", "round_left": [
        {"key": "todo.leads", "label": "待查線索", "count": 77, "oldest_days": 2}]}
    text = tl.next_prompt(_ledger(leads=(77, 2)), record=rec, yours=NO_ONE)
    assert "待查線索 77" in text and "額度用完" not in text
    assert "用量限制或研究品質下降" in text and "未區分" in text
    assert rec["stopped_why"] == "quota"


def test_a_round_that_stopped_early_names_the_cells_and_the_reason() -> None:
    left = [{"key": "todo.semantic", "label": "未檢", "count": 3, "oldest_days": 1}]
    rec = {**CLEAN, "stopped_why": "time", "round_left": left}
    text = tl.next_prompt(_ledger(semantic=(3, 1)), record=rec, yours=NO_ONE, next_run="12/11 Daily 後")
    assert "這一輪沒清完：未檢 3（收工時刻到）。系統預計 12/11 Daily 後續查" in text
    assert "/research-drain" not in text
    assert "之後新進" not in text                                          # 現值沒比收尾那一刻多
    assert "原因沒記到" in tl.next_prompt(_ledger(semantic=(3, 1)), record={**rec, "stopped_why": None}, yours=NO_ONE)
    # 格名照 key 取現行的：改名前寫下的紀錄（12-11 那一筆存「待深挖 lead」）不得把舊名印回來（9E.1 第 5 點）
    old = {**rec, "round_left": [{"key": "todo.leads", "label": "待深挖 lead", "count": 76, "oldest_days": 0}]}
    text = tl.next_prompt(_ledger(leads=(76, 0)), record=old, yours=NO_ONE)
    assert "待查線索 76" in text and "待深挖" not in text


def test_a_skipped_scheduled_round_says_it_did_not_run_and_where_research_stands() -> None:
    text = tl.next_prompt(_ledger(), record=CLEAN, yours=NO_ONE, missed_today="跳過（05:52）：工作目錄不乾淨")
    assert text.startswith("排程 drain 今天沒跑（跳過（05:52）：工作目錄不乾淨）——最新只到 12-10 07:26（排程那一輪）")
    assert "下次自動續查未確認" in text and "/research-drain" not in text


def test_yours_and_the_deep_side_are_listed_but_never_counted_as_the_round() -> None:
    text = tl.next_prompt(_ledger(deep_dive=(1, None), three_lines_card=(2, None)), record=CLEAN,
                          yours={"decide": 2, "choose": 1, "docs": 0}, decision_batch="837 go")
    assert "剩你的：待你決定 2（先貼 `837 go`）｜可開待你選 1" in text and "等你給文件" not in text
    assert "研究進度（含點名）：本週已開 1／2、卡該改版 2" in text
    assert "之後新進" not in text and not text.startswith("今天沒有要貼的")
    assert "待你決定 未讀到" in tl.next_prompt(_ledger(), record=CLEAN, yours={"decide": None, "choose": 0, "docs": 0})
    assert "剩你的：讀不到" in tl.next_prompt(_ledger(), record=CLEAN, yours=None)


def test_only_three_alerts_ask_for_you() -> None:
    """會叫人的只有警報：反證觸及超過 48 小時、同一件 ≥ 7 天沒到終局、排程那一輪連兩天沒跑完。"""
    assert "⚠ 反證觸及 1 條超過 48 小時沒處置" in tl.next_prompt(
        _ledger(disproof_touched=(1, 2)), record=CLEAN, yours=NO_ONE)
    assert "⚠" not in tl.next_prompt(_ledger(disproof_touched=(1, 1)), record=CLEAN, yours=NO_ONE)
    assert "⚠ 未檢最老一件 7 天還沒到終局" in tl.next_prompt(_ledger(semantic=(2, 7)), record=CLEAN, yours=NO_ONE)
    assert "⚠" not in tl.next_prompt(_ledger(semantic=(2, 6)), record=CLEAN, yours=NO_ONE)
    assert "⚠ 排程那一輪連兩天沒跑完" in tl.next_prompt(_ledger(), record=CLEAN, yours=NO_ONE, missed_two_days=True)
    # 做深那一邊與順手的再老也不叫人
    assert "⚠" not in tl.next_prompt(_ledger(three_lines_card=(1, 30), retired_ruler=(71, 30)), record=CLEAN, yours=NO_ONE)


def test_the_old_ruler_cell_is_passive_and_never_moves_the_round() -> None:
    """修訂 A9 的被動格：照數，但不算進一輪的終點、不叫人。變異：把舊尺改歸 round → 本條紅。"""
    assert tl.LEDGER_BY_KEY["todo.retired_ruler"].owner == "passive"
    assert tl.next_prompt(_ledger(retired_ruler=(71, None)), record=CLEAN, yours=NO_ONE).startswith("今天沒有要貼的")
    assert tl.round_left(_ledger(retired_ruler=(71, None))) == []


def test_unread_is_not_zero_and_a_missing_record_is_said_not_guessed() -> None:
    counts = _counts()
    counts["todo.semantic"] = None
    assert "⚠ 未讀到（不是 0）：未檢" in tl.next_prompt(counts, record=CLEAN, yours=NO_ONE)
    text = tl.next_prompt(_ledger(), record=None, record_problem="近 7 天沒有任何一輪的收尾紀錄", yours=NO_ONE)
    assert text.startswith("上一輪的收尾紀錄讀不到（近 7 天沒有任何一輪的收尾紀錄）") and "/research-drain" not in text
    # 舊格式（9E.1 之前）沒記沒清完的：照實說、列現值，分不出是不是之後新進
    old = tl.next_prompt(_ledger(pending_triage=(27, 0)), record={**CLEAN, "round_left": None}, yours=NO_ONE)
    assert "這份紀錄沒記沒清完的）——現在還沒到終局：未 triage 27（分不出是收尾前就在、還是之後新進）" in old


def test_the_snapshot_path_has_no_ages_so_it_raises_no_age_alerts() -> None:
    text = tl.next_prompt(_counts(semantic=3), record=CLEAN, yours=NO_ONE)
    assert "收尾後淨增 3 件" in text and "⚠" not in text


def test_round_record_clears_the_reason_when_nothing_is_left_and_rejects_unknown_words() -> None:
    moment = datetime(2026, 12, 11, 7, 20, tzinfo=timezone.utc)
    clean = tl.round_record(_ledger(three_lines_card=(1, None)), finished_at=moment, by="scheduled", stopped_why="time")
    assert clean["round_left"] == [] and clean["stopped_why"] is None
    assert clean["deep"] == [{"key": "todo.three_lines_card", "label": "三條線卡該改版", "count": 1}]
    left = tl.round_record(_ledger(semantic=(None, None)), finished_at=moment, by="interactive", stopped_why="error")
    assert left["round_left"][0]["count"] is None and left["stopped_why"] == "error"      # 讀不到算沒清完
    with pytest.raises(ValueError):
        tl.round_record(_ledger(), finished_at=moment, by="cron", stopped_why=None)
    with pytest.raises(ValueError):
        tl.round_record(_ledger(), finished_at=moment, by="scheduled", stopped_why="cannot")


def test_latest_round_picks_the_last_finished_round_of_either_kind(tmp_path) -> None:
    import json

    def put(name, payload):
        (tmp_path / name).write_text(json.dumps(payload), encoding="utf-8")

    put("drain_run_2026-12-09.json", {"status": "ok", "finished_at": "2026-12-09T07:00:00+08:00"})       # 舊格式
    put("drain_run_2026-12-10.json", {"status": "skipped", "finished_at": "2026-12-10T05:52:00+08:00"})  # 跳過不算一輪
    rec, problem = tl.latest_round(today=date(2026, 12, 10), out_dir=tmp_path)
    assert problem is None and rec["finished_at"].startswith("2026-12-09") and rec["round_left"] is None
    put("round_close_2026-12-10.json", {"finished_at": "2026-12-10T15:00:00+08:00", "by": "interactive",
                                        "stopped_why": None, "round_left": []})
    rec, _ = tl.latest_round(today=date(2026, 12, 10), out_dir=tmp_path)
    assert rec["by"] == "interactive" and rec["round_left"] == []
    put("drain_run_2026-12-11.json", {"status": "timeout", "finished_at": "2026-12-11T08:00:00+08:00",
                                      "stopped_why": None, "round_left": None})
    rec, _ = tl.latest_round(today=date(2026, 12, 11), out_dir=tmp_path)
    assert rec["stopped_why"] == "time" and rec["round_left"] is None        # 沒結帳的由執行狀態推
    (tmp_path / "drain_run_2026-12-12.json").write_text("{half", encoding="utf-8")
    assert tl.latest_round(today=date(2026, 12, 12), out_dir=tmp_path)[0]["finished_at"].startswith("2026-12-11")
    assert tl.latest_round(today=date(2027, 1, 30), out_dir=tmp_path) == (None, "近 7 天沒有任何一輪的收尾紀錄")


# --- 一輪流量（9E.1 第 6 點）：最近兩次收尾之間各格流進幾件、到終局幾件、沒清完幾件 ---

_W0, _W1 = "2026-12-10T07:26:00+08:00", "2026-12-11T06:57:00+08:00"


def _flow_store():
    """窗內：2 則分類、1 則離開待查（停放）；窗外各 1 則（不得算進來）；待查轉研究中不算到終局。"""
    return {"leads": {
        "a": {"triage": {"decided_at": "2026-12-10T10:00:00+08:00"},
              "transitions": [{"at": "2026-12-10T11:00:00+08:00", "from": "triaged_go", "to": "researching"},
                              {"at": "2026-12-10T12:00:00+08:00", "from": "researching", "to": "parked"}]},
        "b": {"triage": {"decided_at": "2026-12-11T06:00:00+08:00"}},
        "c": {"triage": {"decided_at": "2026-12-10T07:00:00+08:00"},
              "transitions": [{"at": "2026-12-11T07:00:00+08:00", "from": "triaged_go", "to": "parked"}]}}}


def _flow_watches():
    return [{"kind": "semantic_condition", "judgment": {"at": "2026-12-10T09:00:00+08:00"},
             "judgments": [{"at": "2026-12-10T08:00:00+08:00"}, {"at": "2026-12-09T08:00:00+08:00"}]},
            {"kind": "trace", "judgment": {"at": "2026-12-10T09:00:00+08:00"},          # 不是語意 watch：不算未檢
             "wake_judgments": [{"at": "2026-12-10T20:00:00+08:00"}, {"at": "2026-12-11T08:00:00+08:00"}]}]


def test_terminal_counts_only_count_things_that_left_inside_the_window() -> None:
    since, until = tl._moment(_W0), tl._moment(_W1)
    assert tl.terminal_counts(since=since, until=until, leads_store=_flow_store(), watches=_flow_watches()) == {
        "todo.pending_triage": 2, "todo.leads": 1, "todo.semantic": 2, "todo.wake_hold": 1}


def test_flow_line_derives_new_arrivals_from_two_closes_and_says_when_it_cannot() -> None:
    start = {"finished_at": _W0, "by": "scheduled", "round_left": [
        {"key": "todo.leads", "count": 5}, {"key": "todo.narrative", "count": 3}], "source": "drain_run_2026-12-10.json"}
    end = {"finished_at": _W1, "by": "scheduled", "round_left": [
        {"key": "todo.pending_triage", "count": 1}, {"key": "todo.leads", "count": 7},
        {"key": "todo.undisposed", "count": None}], "source": "drain_run_2026-12-11.json"}
    line = tl.flow_line([end, start], leads_store=_flow_store(), watches=_flow_watches())
    assert line.startswith("一輪流量（12-10 07:26 → 12-11 06:57 排程那一輪收尾）：")
    # 新進＝這一輪收尾 − 上一輪收尾 ＋ 到終局（待查線索 7 − 5 ＋ 1）；沒列的格＝0；讀不到的格不是 0
    assert "待查線索 5→7（到終局 1、新進 3）" in line and "未 triage 0→1（到終局 2、新進 3）" in line
    assert "敘事該重寫 3→0" in line and "（到終局" not in line.split("敘事該重寫")[1].split("｜")[0]
    assert f"{tl.LEDGER_BY_KEY['todo.undisposed'].label} 0→未讀到" in line
    # 上一輪是 9E.1 之前的舊格式：沒有逐格數 → 只印到終局，新進照實說算不出（不印成 0）
    old = {**start, "round_left": None}
    line = tl.flow_line([end, old], leads_store=_flow_store(), watches=_flow_watches())
    assert "待查線索 ?→7（到終局 1）" in line and "新進算不出" in line and "新進 " not in line
    # 帳讀不到：不印到終局（不是 0）
    assert "到終局數不出來" in tl.flow_line([end, start], leads_store=None, watches=None)
    assert tl.flow_line([], leads_store={}, watches=[]) == "一輪流量：近 7 天沒有收尾紀錄"


def test_close_round_writes_the_record_and_refuses_leftovers_without_a_reason(tmp_path, monkeypatch, capsys) -> None:
    from crons import heartbeat as hb

    monkeypatch.setattr(tl, "ROUND_DIR", tmp_path)
    monkeypatch.setattr(hb, "collect_ledger", lambda **_kw: _ledger(semantic=(2, 0)))
    assert tl.close_round_main(["close-round"]) == 2 and not list(tmp_path.glob("round_close_*.json"))
    assert tl.close_round_main(["close-round", "--why", "time"]) == 0
    written = list(tmp_path.glob("round_close_*.json"))
    assert len(written) == 1 and '"stopped_why": "time"' in written[0].read_text(encoding="utf-8")
    monkeypatch.setattr(hb, "collect_ledger", lambda **_kw: None)
    assert tl.close_round_main(["close-round"]) == 1                     # 組不出來不寫一份假的「清完了」


def test_retired_price_kinds_are_no_longer_counted() -> None:
    """2026-11-03（第 18＋16 條）：已回落、重開達成、沒寫重開三種隨等回落退役——候選板清單就算還帶著（舊板）也不數。"""
    reopen = {"kind": "reopen_met", "ticker": "AXTI", "company_id": "co:axt", "brief_id": "ib_1"}
    rows = _collect(candidates=_board(reopen, dict(reopen, kind="no_reopen", ticker="X", company_id="co:x"),
                                      dict(reopen, kind="pulled_back", ticker="Y", company_id="co:y")))
    assert rows["todo.narrative"].count == 0
    assert _collect(candidates=None)["todo.addon_unchecked"].count is None


# ---------------------------------------------------------------------------
# 四、敘事撤回或不再等：喚醒 watch 一起收（failure log #34 ⑥）
# ---------------------------------------------------------------------------

def _record(state: str | None, *, retracted: bool = False):
    return SimpleNamespace(brief_id="ib_new", supersedes_id="ib_old", retracted=retracted, company_id="co:a",
                           ticker="T", acknowledged_touched=(), disproof=(), confirm=(),
                           candidate_state=None if state is None else SimpleNamespace(state=state, watch_id=None))


@pytest.mark.parametrize("record, closed", [
    (_record(None, retracted=True), True), (_record("pass"), True), (_record("open"), True),
    (_record("missing"), False), (_record("priced_wait"), False)])
def test_wake_watches_close_when_the_narrative_stops_waiting(record, closed) -> None:
    from engine_b.narrative_watches import register_brief_watches

    data = {"watches": [{"watch_id": "ew_1", "status": "active", "wake_brief": "co:a"},
                        {"watch_id": "ew_2", "status": "active", "wake_brief": "co:b"}]}
    register_brief_watches(record, data=data, company_brief_ids=["ib_old", "ib_new"])
    assert (data["watches"][0]["status"] == "consumed") is closed
    assert data["watches"][1]["status"] == "active"



def test_deep_dive_counts_what_is_left_of_this_weeks_two() -> None:
    """做深每週 2 檔（2026-12-04 使用者「改，每週 2 檔好了 但有token的情況我也會主動」）：本週（排程時區週一起）登記的
    `directed:deep_dive` lead 不到 2 則就差幾檔——使用者點名的也算、多開不會變負；上週日的、別的來源不算。"""
    from datetime import datetime, time, timedelta, timezone

    from engine_b import event_watch as ew

    tz = ew._local_timezone()
    monday = TODAY - timedelta(days=TODAY.weekday())

    def lead(day: date, ticker: str, *, source: str = tl.DEEP_DIVE_SOURCE, who: str = "session", hour: int = 12) -> dict:
        at = datetime.combine(day, time(hour), tzinfo=tz).astimezone(timezone.utc).isoformat()
        return {"source": source, "first_seen": at, "status": "triaged_go",
                "refs": {"deep_dive_ticker": ticker, "picked_by": who}}

    def cell(*leads: dict):
        return _collect(leads_store={"leads": {f"lead_{i}": one for i, one in enumerate(leads)}})["todo.deep_dive"]

    assert cell().count == tl.DEEP_DIVES_PER_WEEK == 2 and cell().note is None
    # 上週日深夜（排程時區）、別的來源：都不算
    assert cell(lead(monday - timedelta(days=1), "OLD", hour=23), lead(monday, "X", source="directed:detective_X")).count == 2
    # 週一凌晨開的算（換成 UTC 還是上週日）
    early = cell(lead(monday, "AAOI", hour=0))
    assert early.count == 1 and early.note == "本週已開 1：AAOI"
    both = cell(lead(monday, "AAOI"), lead(TODAY, "COHR", who="user"))
    assert both.count == 0 and both.note == "本週已開 2：AAOI、COHR"
    assert cell(lead(monday, "A"), lead(monday, "B"), lead(TODAY, "C")).count == 0


# ---------------------------------------------------------------------------
# 三條線卡該改版（Phase 9C Step 9C.2；使用者 2026-12-09 第 4 題：進，只加一格，只算已持有與可開的）
# ---------------------------------------------------------------------------

def _lines_board(*, holdings: str = "ok") -> dict:
    return {"groups": {"open": [{"ticker": "AAA", "company_id": "co:aaa"}, {"ticker": "BBB", "company_id": "co:bbb"}],
                       "held": [{"ticker": "CCC", "company_id": "co:ccc"}],
                       "pass": [{"ticker": "DDD", "company_id": "co:ddd"}]},
            "holdings": {"status": holdings}, "counts": {}, "new_edges_check": {"status": "ok"},
            "reading_change_check": {"status": "ok", "unchecked": 0}, "checkpoint_check": CHECKPOINT_OK}


def _card(ticker: str, state: str) -> dict:
    return {"ticker": ticker, "company_id": f"co:{ticker.lower()}", "revision": 1,
            "stale": {"state": state, "detail": None}}


def _lines_cell(board, cards=(), errors=()):
    return _collect(candidates=board, loaders={"three_line_cards": lambda: {"cards": list(cards),
                                                                            "ledger_errors": list(errors)}})["todo.three_lines_card"]


def test_three_lines_card_counts_stale_cards_of_open_and_held_only() -> None:
    """母體＝可開與已持有、有卡的；判定照 9B 的 `stale_state`（財報期），新一期財報與資產負債表日太舊都算、各自點名。
    不要那一組（DDD）舊了也不算；沒有卡的可開（BBB 沒卡）不算——沒有卡是「做深還沒做」，不是卡該改版。"""
    cards = [_card("AAA", "newer_filing"), _card("CCC", "period_age"), _card("DDD", "newer_filing"), _card("EEE", "period_age")]
    row = _lines_cell(_lines_board(), cards)
    assert row.count == 2 and row.work == "AAA（已有新一期財報）、CCC（資產負債表日太舊）"
    fresh = _lines_cell(_lines_board(), [_card("AAA", "fresh"), _card("CCC", "fresh")])
    assert fresh.count == 0 and fresh.work is None


def test_three_lines_card_unread_sources_are_not_zero() -> None:
    """板沒讀到、持股沒讀到（已持有那一半數不到）、卡帳有壞行：都是未讀到（None＋理由），不是 0（INV-3）。"""
    assert _lines_cell(None).count is None
    no_sheet = _lines_cell(_lines_board(holdings="unavailable"), [_card("AAA", "newer_filing")])
    assert no_sheet.count is None and "持股" in no_sheet.reason
    broken = _lines_cell(_lines_board(), [_card("AAA", "newer_filing")], errors=["three_line_cards.jsonl:3: 缺 spec"])
    assert broken.count is None and "讀不懂" in broken.reason


def test_three_lines_card_cell_says_only_an_interactive_session_can_clear_it() -> None:
    """改版只在互動 session（`add_card` 拒收無人值守的寫入身分）——歸零的做法要寫明，排程 drain 才不會空轉。"""
    row = tl.LEDGER_BY_KEY["todo.three_lines_card"]
    assert row.unit == "張" and "互動 session" in row.command and "排程 drain 不得寫卡" in row.command
    assert row.owner == "deep"                                            # 一輪不清它（Phase 9E Step 9E.1）

"""Phase 9C Step 9C.3g（修訂 A11「照顧得來的才上頁」）：首頁名單一檔一燈、個股頁只留做完的。

使用者 2026-12-09：「我打開然後只看到一堆沒做過 然後我根本不知道我看到的是不是garbage 我想完全改善這件事」
「這一堆日期 你覺得可以嗎？ 要不要用燈號」「都ok 做完吧」。

守五件事：
1. 「做完」只有一個判法（`alpha.candidates.page_gaps`）：候選板的列與個股頁的產生端都走它；讀不到與沒有不同形（L12）。
2. 名單的燈：有顏色的只給做完的；已持有是 Sheet 的事實照亮；兩種「不可開」對人併成「不可開：卡在 X」。
3. 產生端只產做完的頁、刪掉沒做完的舊頁；差的是「讀不到」的不刪（不拿殘缺的判斷刪頁，INV-3）。
4. 首頁名單讀候選板：每一檔都在、沒有一檔掉出名單；只有做完而且頁在的有連結；路由對沒頁的檔印那一句。
5. 候選板的宇宙不跟著頁目錄縮（寫完自動重算只給一檔時沿用上一版的宇宙）。
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

from starlette.testclient import TestClient

from alpha.candidates import LIST_LIGHTS, PAGE_GAPS, list_light, page_gaps
from alpha.providers.candidates import row_page_gaps
from webapp.api import NOT_DONE_SENTENCE, create_app
from webapp.materialize import build_candidates_artifact, materialize_many, prune_not_done, write_vocabularies
from webapp.store import ArtifactStore, StateArtifactStore

from test_webapp_story_shelf import _payload


# ---------------------------------------------------------------------------
# 1. 做完的判法
# ---------------------------------------------------------------------------

def test_done_means_current_rule_narrative_plus_short_story_plus_card() -> None:
    assert page_gaps([], has_story=True, has_card=True) == []
    assert page_gaps(None, has_story=True, has_card=True) == ["narrative"]             # 沒有敘事：只說差敘事
    assert page_gaps(["還沒分軌"], has_story=True, has_card=True) == ["rule"]
    assert page_gaps([], has_story=False, has_card=False) == ["story", "card"]
    # 讀不到與沒有不同形（L12）：讀不到不產新頁、也不拿來刪舊頁
    assert page_gaps([], has_story=None, has_card=None) == ["story_unread", "card_unread"]
    assert set(PAGE_GAPS) >= {"narrative", "rule", "story", "card", "story_unread", "card_unread"}


def test_a_v1_narrative_counts_as_needing_a_rewrite_not_as_no_narrative() -> None:
    row = {"brief_id": "ib_old", "rule_gaps": None, "story_id": None}
    assert row_page_gaps(row, stories_loaded=True, card={"has_card": True}) == ["rule", "story"]
    assert row_page_gaps({"brief_id": None}, stories_loaded=True, card=None) == ["narrative"]
    # 故事帳或卡帳這一輪沒載入＝讀不到，不是沒有
    current = {"brief_id": "ib_new", "rule_gaps": [], "story_id": "st_1"}
    assert row_page_gaps(current, stories_loaded=False, card=None) == ["story_unread", "card_unread"]
    assert row_page_gaps(current, stories_loaded=True, card={"has_card": True}) == []


# ---------------------------------------------------------------------------
# 2. 名單的燈
# ---------------------------------------------------------------------------

def test_colored_lights_only_for_done_and_held_is_always_blue() -> None:
    assert list_light({"group": "open", "track_label": "B 軌"}, []) == {"key": "open", "label": "可開・B 軌"}
    assert list_light({"group": "open", "track_label": "B 軌"}, ["card"]) == {"key": "not_done", "label": "沒做深"}
    assert list_light({"group": "held"}, ["card"]) == {"key": "held", "label": "已持有"}
    assert list_light({"group": "missing", "missing_label": "客戶占比"}, []) == {"key": "missing", "label": "缺：客戶占比"}
    assert list_light({"group": "pass"}, []) == {"key": "blocked", "label": "不要"}
    assert list_light(None, ["narrative"])["key"] == "not_done"


def test_both_kinds_of_cannot_open_read_the_same_to_the_user() -> None:
    """「不可開・敘事說可開／說不要」對人併成「不可開：卡在 X」（內部兩組照留）。"""
    said_open = list_light({"side": "precondition_failed", "gate_blocked_at": "分軌"}, [])
    said_pass = list_light({"side": "gate_blocked", "gate_blocked_at": "分軌"}, [])
    assert said_open == said_pass == {"key": "blocked", "label": "不可開：卡在 分軌"}
    assert "敘事說" not in said_open["label"]
    # 燈的組序：已持有在上、沒做深在最後（閱讀順序，不是名次）
    assert [k for k, _l, _n in LIST_LIGHTS][0] == "held" and LIST_LIGHTS[-1][0] == "not_done"


# ---------------------------------------------------------------------------
# 3. 產生端只產做完的頁
# ---------------------------------------------------------------------------

def _stub_page_gaps(monkeypatch, gaps):
    import alpha.providers.candidates as provider

    monkeypatch.setattr(provider, "page_gaps_for", lambda context, tickers: gaps if gaps is None else
                        {t: list(gaps.get(t, [])) for t in tickers})


def test_only_done_tickers_get_a_page_and_old_pages_of_the_rest_are_removed(tmp_path, monkeypatch) -> None:
    import webapp.materialize as mat

    store = ArtifactStore(tmp_path)
    for t in ("DONE", "NOPE", "UNREAD"):
        store.write(_payload(t))
    _stub_page_gaps(monkeypatch, {"NOPE": ["card"], "UNREAD": ["card_unread"]})
    made: list[str] = []
    monkeypatch.setattr(mat, "materialize", lambda ticker, **kw: (made.append(ticker), (store.path_for(ticker), {}))[1])
    for loader in ("readings_context", "_seat_node_names", "_anchor_context",
                   "_path_context", "_event_context", "_taglines_loaded", "node_labels_zh",
                   "_story_pages_loaded", "_three_lines_context", "_close_three_lines"):
        monkeypatch.setattr(mat, loader, lambda *a, **k: None)
    monkeypatch.setattr(mat, "_shared_providers", lambda: (None, None))
    not_done: dict[str, list[str]] = {}
    results = materialize_many(["DONE", "NOPE", "UNREAD"], store=store, candidates={"today": "x"}, not_done=not_done)
    assert made == ["DONE"] and [r[0] for r in results] == ["DONE"]
    assert not_done == {"NOPE": ["card"], "UNREAD": ["card_unread"]}
    assert store.tickers() == ["DONE", "UNREAD"]               # 沒做完的舊頁刪了；讀不到的不拿來刪


def test_when_done_cannot_be_judged_every_page_is_made_and_the_reason_is_printed(tmp_path, monkeypatch) -> None:
    import webapp.materialize as mat
    from webapp.__main__ import _not_done_line

    store = ArtifactStore(tmp_path)
    _stub_page_gaps(monkeypatch, None)
    kept = mat._only_done(["AAA", "BBB"], {"absence": {"reason": "as-of 視角"}}, store, out := {})
    assert kept == ["AAA", "BBB"] and "判不出來" in out["*"][0]
    assert "判不出來" in _not_done_line(out)
    assert _not_done_line({}) == "沒做完、不產頁 0 檔"
    assert "差三條線卡 2" in _not_done_line({"A": ["card"], "B": ["card", "story"]})


# ---------------------------------------------------------------------------
# 4. 首頁名單與路由
# ---------------------------------------------------------------------------

_BASE_ROW = {"brief_id": "ib_x", "record_version": "investor-brief/v2", "declared": "open", "derived": "open",
             "side": None, "reason": "r", "preconditions": [], "rewrite": [], "three_words": {}, "note": None}


def _row(ticker: str, group: str, gaps: list[str], **extra) -> dict:
    row = dict(_BASE_ROW, ticker=ticker, company_id=f"co:{ticker.lower()}", group=group, page_gaps=gaps, **extra)
    row["light"] = list_light(row, gaps)
    return row


def _board(tmp_path) -> dict:
    board = {
        "today": "2026-12-09",
        "groups": {"open": [_row("OPEN1", "open", [], track_label="週期時間差"), _row("OPEN0", "open", ["card"])],
                   "missing": [], "pass": [_row("PASS1", "pass", [])],
                   "held": [_row("HELD1", "held", ["card"])]},
        "side_groups": {"precondition_failed": [_row("PF1", "open", [], side="precondition_failed",
                                                     gate_blocked_at="分軌")],
                        "gate_blocked": [_row("GB1", "pass", [], side="gate_blocked", gate_blocked_at="分軌")]},
        "counts": {"done": 4},
        "holdings": {"status": "ok"},
        "universe": ["OPEN1", "OPEN0", "PASS1", "HELD1", "PF1", "GB1", "NONAR"],
        "no_narrative": [{"ticker": "NONAR", "company_id": "co:nonar", "page_gaps": ["narrative"],
                          "light": list_light(None, ["narrative"])}],
        "names": {"OPEN1": "甲公司", "NONAR": None},
    }
    payload = build_candidates_artifact(board, generated_at=datetime(2026, 12, 9, tzinfo=timezone.utc))
    StateArtifactStore(tmp_path / "state").write(payload)
    return payload


def test_attention_group_keeps_all_lights_and_distinguishes_research_pass(tmp_path):
    from webapp.contracts import canonical_digest
    payload = _board(tmp_path)
    payload["groups"]["open"][0]["attention"] = {"label": "背景研究", "separate": True}
    payload["groups"]["pass"][0]["attention"] = {"label": "核心追蹤"}
    payload["attention_check"] = {"levels": ["核心追蹤", "持續觀察", "背景研究"]}
    payload["content_digest"] = canonical_digest(payload)
    StateArtifactStore(tmp_path / "state").write(payload)
    write_vocabularies(ArtifactStore(tmp_path))
    data = TestClient(create_app(tmp_path)).get("/api/v1/stocks").json()["list"]
    assert data["attention_levels"] == payload["attention_check"]["levels"]
    groups = {g["key"]: g for g in data["groups"]}
    assert not groups["mainland"]["expanded"] and groups["mainland"]["count"] == 1
    assert groups["mainland"]["rows"][0]["light"] == "open"
    assert groups["open"]["count"] == 0
    rows = [r for g in groups.values() for r in g["rows"]]
    assert len({r["ticker"] for r in rows}) == len(rows) == data["count"]
    entry = next(r for r in rows if r["ticker"] == "PASS1")
    assert entry["label"] == "研究暫不看好" and entry["attention"] == "核心追蹤"


def test_every_board_ticker_is_on_the_list_once_and_only_done_pages_link(tmp_path) -> None:
    payload = _board(tmp_path)
    store = ArtifactStore(tmp_path)
    for t in ("OPEN1", "PASS1", "OPEN0"):                          # OPEN0 的舊頁還在（沒做完）：名單不給連結
        store.write(_payload(t))
    write_vocabularies(store)
    body = TestClient(create_app(tmp_path)).get("/api/v1/stocks").json()
    lst = body["list"]
    rows = {r["ticker"]: r for g in lst["groups"] for r in g["rows"]}
    board_tickers = {str(r["ticker"]) for rows_ in (*payload["groups"].values(), *payload["side_groups"].values())
                     for r in rows_} | {r["ticker"] for r in payload["no_narrative"]}
    assert set(rows) == board_tickers and lst["count"] == len(board_tickers)      # 輸入數＝名單列數，一檔都沒掉
    assert [g["key"] for g in lst["groups"]] == [k for k, _l, _n in LIST_LIGHTS]
    assert {k: [r["ticker"] for r in g["rows"]] for k, g in ((g["key"], g) for g in lst["groups"])} == {
        "held": ["HELD1"], "open": ["OPEN1"], "missing": [], "blocked": ["GB1", "PASS1", "PF1"],
        "not_done": ["NONAR", "OPEN0"]}                                          # 組內照代號
    assert rows["OPEN1"]["has_page"] is True and rows["OPEN1"]["label"] == "可開・週期時間差"
    assert rows["OPEN1"]["name"] == "甲公司"
    assert rows["OPEN0"]["has_page"] is False and rows["OPEN0"]["gaps"] == ["三條線卡"]
    assert rows["PF1"]["label"] == rows["GB1"]["label"] == "不可開：卡在 分軌"
    assert rows["PF1"]["has_page"] is False and rows["PF1"]["lamps"] == ["頁還沒產"]   # 做完了而頁不在：照實說
    assert rows["HELD1"]["label"] == "已持有" and rows["HELD1"]["has_page"] is False
    assert lst["pages"] == 2
    assert [g["expanded"] for g in lst["groups"]] == [True, True, True, True, False]


def test_the_route_for_a_ticker_without_a_page_says_it_was_not_done(tmp_path) -> None:
    _board(tmp_path)
    store = ArtifactStore(tmp_path)
    store.write(_payload("OPEN1"))
    write_vocabularies(store)
    client = TestClient(create_app(tmp_path))
    res = client.get("/api/v1/stocks/OPEN0")
    assert res.status_code == 404
    err = res.json()["error"]
    assert err["kind"] == "not_done" and err["note"] == NOT_DONE_SENTENCE and err["gaps"] == ["三條線卡"]
    assert client.get("/api/v1/stocks/OPEN1").status_code == 200
    # 做完了而頁讀不到＝讀不到（503，要重跑），不冒充沒做深（L12）
    assert client.get("/api/v1/stocks/PF1").json()["error"]["kind"] == "artifact_unavailable"


def test_an_old_board_without_lights_is_refused_not_read_as_all_undone(tmp_path) -> None:
    payload = _board(tmp_path)
    old = dict(payload, schema_version="stockbot-app/candidates/10")
    (tmp_path / "state" / "candidates.json").write_text(json.dumps(old, ensure_ascii=False), encoding="utf-8")
    lst = TestClient(create_app(tmp_path)).get("/api/v1/stocks").json()["list"]
    assert lst["groups"] == [] and "候選板讀不到" in lst["absence"]


def test_prune_removes_only_pages_the_board_says_are_not_done(tmp_path) -> None:
    payload = dict(_board(tmp_path))
    # 卡帳這一輪讀不到的那一檔：分不出做完沒，不拿來刪頁（INV-3）
    payload["no_narrative"] = [*payload["no_narrative"], {"ticker": "UNREAD", "page_gaps": ["card_unread"]}]
    store = ArtifactStore(tmp_path)
    for t in ("OPEN1", "OPEN0", "HELD1", "ELSEWHERE", "UNREAD"):
        store.write(_payload(t))
    removed = prune_not_done(store, payload)
    assert sorted(removed) == ["HELD1", "OPEN0"]
    assert store.tickers() == ["ELSEWHERE", "OPEN1", "UNREAD"]       # 板上沒有的、讀不到的都不動


# ---------------------------------------------------------------------------
# 5. 宇宙不跟著頁目錄縮
# ---------------------------------------------------------------------------

def test_a_one_ticker_refresh_keeps_the_previous_list_universe(tmp_path) -> None:
    from webapp.__main__ import _board_universe

    _board(tmp_path)
    store, state = ArtifactStore(tmp_path), StateArtifactStore(tmp_path / "state")
    store.write(_payload("OPEN1"))
    universe, note = _board_universe(["AEHR"], store, state, reset=False)
    assert note is None and {"AEHR", "OPEN1", "NONAR", "PF1"} <= set(universe)
    reset, _ = _board_universe(["AEHR"], store, state, reset=True)
    assert reset == ["AEHR", "OPEN1"]                                # daily 的宇宙旗標那一輪重設
    empty, warn = _board_universe(["AEHR"], store, StateArtifactStore(tmp_path / "none"), reset=False)
    assert empty == ["AEHR", "OPEN1"] and "補齊" in warn

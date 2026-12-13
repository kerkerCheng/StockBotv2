"""「成績單」頁（2026-10-28 使用者照推薦：追蹤表與帳號計分表併成一頁；brainstorm 2026-10-28 定案 7）。

守四件事：
1. **照我們說過的話分組、組只有一份**：組＝敘事能宣告的四種候選狀態（`CANDIDATE_STATES_DECLARABLE`，0 也印）；
   字彙外或沒記下的狀態照列在後面——每一列恰好一組，不會從成績單安靜消失（INV-3）。
2. **不排、不算**：組內照 artifact 的列序（代號），不照報酬排（G1）；路由不算任何組平均——2026-12-13 起每組帶一塊
   `summary`，是 outcome 腳本算好的那一格照抄；「現在」的狀態字跟著字彙走
   （撤回、舊版這兩個出口的標籤住 `alpha.candidates.PAPER_STATE_EXITS`，L16）。
3. **讀不到的分開說**：positions 讀不到＝503；計分表／讀圖讀不到＝那一段寫讀不到、別段照出；字彙表沒有分組＝照出現的狀態分、說原因。
4. **畫面**：導覽列 5 頁、`#/account-scorecard` 落到成績單最下面那一段（2026-12-12 起是「誰在指路」）、點圖不排序。
"""
from __future__ import annotations

import re
from pathlib import Path

from starlette.testclient import TestClient

from alpha.candidates import GROUP_LABELS, PAPER_STATE_EXITS, RETIRED_STATE_LABELS
from alpha.narrative.contracts import CANDIDATE_STATES_DECLARABLE
from webapp.api import create_app
from webapp.materialize import write_vocabularies
from webapp.store import ArtifactStore, StateArtifactStore

from test_webapp_positions import fake_positions_payload

ROOT = Path(__file__).resolve().parents[1]


def _paper_row(ticker: str, anchor: str | None, current: str, ret: float | None) -> dict:
    return {"lane": "paper", "ticker": ticker, "company_id": f"co:{ticker.lower()}", "anchor_date": "2026-10-05",
            "anchor_state": anchor, "current_state": current, "absolute_return": ret, "pre_anchor_return": None,
            "excess_QQQ": None, "note": [] if ret is not None else ["還量不到"]}


PAPER = [
    _paper_row("AAA", "pass", "retracted", -0.2),
    _paper_row("BBB", "missing", "missing", 0.3),
    _paper_row("CCC", "pass", "pass", 0.1),
    _paper_row("DDD", "missing", "legacy_v1", None),
    _paper_row("EEE", "weird_state", "pass", 0.0),
    _paper_row("FFF", None, "retracted", None),
    _paper_row("GGG", "priced_wait", "open", 0.05),       # 11-03 前宣告的等回落（退役字）：照當時的字分組
]


PREDICTIONS = {
    "counts": {"held": 1, "open": 0, "rewritten": 0, "non_assertion": 1}, "wrong_total": 1,
    "rows": [
        {"node": "mat:inp_epiwafer", "unit": "layer", "kind": "volume", "outcome": "held", "wrong_kind": None},
        {"node": "mat:zzz_unlabelled", "unit": "socket", "kind": "moat", "outcome": "reversed", "wrong_kind": "emerged_later"},
        {"node": "comp:x", "unit": "layer", "kind": "neither", "outcome": "non_assertion", "wrong_kind": None},
        {"node": "comp:y", "unit": "layer", "kind": "volume", "outcome": "mystery", "wrong_kind": None},
    ],
}


def _client(tmp_path, *, vocab: bool = True, readings: bool = True) -> TestClient:
    lanes = {"live": {"n": 0, "rows": [], "empty_text": "還沒有列"},
             "paper": {"n": len(PAPER), "measured": 4, "rows": PAPER, "measurement_start": "2026-10-05"}}
    state = StateArtifactStore(tmp_path / "state")
    state.write(fake_positions_payload(lanes=lanes))
    if vocab:
        write_vocabularies(ArtifactStore(tmp_path))
    if readings:
        from webapp.structure_readings import build_structure_readings_artifact
        state.write(build_structure_readings_artifact(rows=[], predictions=PREDICTIONS))
    return TestClient(create_app(tmp_path))


# ---------------------------------------------------------------------------
# 1. 照我們說過的話分組
# ---------------------------------------------------------------------------

def test_claims_partition_every_paper_row_and_the_declared_four_always_print(tmp_path) -> None:
    body = _client(tmp_path).get("/api/v1/report-card").json()
    claims = body["claims"]
    keys = [c["key"] for c in claims]
    n = len(CANDIDATE_STATES_DECLARABLE)
    assert keys[:n] == list(CANDIDATE_STATES_DECLARABLE)                      # 宣告得出的三種在前，0 也印
    assert [c["label"] for c in claims[:n]] == [GROUP_LABELS[k] for k in CANDIDATE_STATES_DECLARABLE]
    by = {c["key"]: c for c in claims}
    assert by["open"]["n"] == 0 and by["open"]["rows"] == []                 # 我們沒說過可開＝0，不是沒資料
    assert sorted(t for c in claims for t in (r["ticker"] for r in c["rows"])) == sorted(r["ticker"] for r in PAPER)
    assert "weird_state" in by and by["weird_state"]["declared"] is False    # 字彙外：照列，不消失
    assert by["unrecorded"]["rows"][0]["ticker"] == "FFF"                     # 沒記下：自己一組
    # 退役字（2026-11-03 第 18＋16 條）：當時說等回落就照等回落分組、印當時的字（INV-6），「現在」照今天的讀法
    assert by["priced_wait"]["label"] == RETIRED_STATE_LABELS["priced_wait"] and by["priced_wait"]["declared"] is False
    assert by["priced_wait"]["rows"][0]["current_label"] == GROUP_LABELS["open"]
    assert by["pass"]["n"] == 2 and by["pass"]["measured"] == 2
    assert by["missing"]["n"] == 2 and by["missing"]["measured"] == 1


# ---------------------------------------------------------------------------
# 2. 不排、不算
# ---------------------------------------------------------------------------

def test_group_rows_keep_the_artifact_order_and_no_average_is_computed(tmp_path) -> None:
    body = _client(tmp_path).get("/api/v1/report-card").json()
    by = {c["key"]: c for c in body["claims"]}
    assert [r["ticker"] for r in by["pass"]["rows"]] == ["AAA", "CCC"]       # 照 artifact 的列序，不照報酬（−20% 在 +10% 前）
    for c in body["claims"]:
        assert not any(k in c for k in ("mean", "median", "average", "rank")), c["key"]


def test_group_summary_is_copied_from_the_outcome_script_not_computed_here(tmp_path) -> None:
    """2026-12-13 使用者「上」：每組的等權與同期比 QQQ 上頁。數字**照抄** outcome 腳本的 `by_anchor_state`（跟每週一短版
    ④ 那一行同一格）——故意放一個跟逐列對不起來的值，證明路由沒有自己算；沒記下狀態那一組對到腳本的 `unknown`；
    舊 artifact 沒有這一塊＝None（畫面那一行不印），不是 0。"""
    by_state = {"pass": {"n": 2, "aggregate": {"absolute": 0.777, "excess": -0.123, "benchmark": "QQQ", "measured": 2},
                         "measurement_start": "2026-10-05", "small_sample": True},
                "unknown": {"n": 1, "aggregate": {"absolute": None, "excess": None, "measured": 0}}}
    lanes = {"live": {"n": 0, "rows": []},
             "paper": {"n": len(PAPER), "measured": 4, "rows": PAPER, "by_anchor_state": by_state}}
    state = StateArtifactStore(tmp_path / "state")
    state.write(fake_positions_payload(lanes=lanes))
    write_vocabularies(ArtifactStore(tmp_path))
    body = TestClient(create_app(tmp_path)).get("/api/v1/report-card").json()
    by = {c["key"]: c for c in body["claims"]}
    assert by["pass"]["summary"] == by_state["pass"]                           # 0.777 不是 (−0.2＋0.1)/2：照抄
    assert by["unrecorded"]["summary"] == by_state["unknown"]
    assert by["missing"]["summary"] is None and by["open"]["summary"] is None
    old = {c["key"]: c for c in _client(tmp_path / "old").get("/api/v1/report-card").json()["claims"]}
    assert all(c["summary"] is None for c in old.values())


def test_the_page_payload_carries_each_row_once_and_only_printed_columns(tmp_path) -> None:
    """同一批列不送兩次（paper 逐列只在 `claims`、圖預測逐份只在 `prediction_groups`）；每列只帶畫面印的欄——
    查核欄（敘事 id、錨點來源字串）留在 artifact。"""
    rows = [{**r, "brief_id": "ib_x", "anchor_source": "paper@…"} for r in PAPER]
    lanes = {"live": {"n": 0, "rows": []}, "paper": {"n": len(rows), "measured": 4, "rows": rows}}
    state = StateArtifactStore(tmp_path / "state")
    state.write(fake_positions_payload(lanes=lanes))
    write_vocabularies(ArtifactStore(tmp_path))
    from webapp.structure_readings import build_structure_readings_artifact
    state.write(build_structure_readings_artifact(rows=[], predictions=PREDICTIONS))
    body = TestClient(create_app(tmp_path)).get("/api/v1/report-card").json()
    assert "rows" not in body["positions"]["lanes"]["paper"] and body["positions"]["lanes"]["paper"]["n"] == len(rows)
    assert set(body["positions"]["lanes"]) == {"live", "paper"}
    shipped = [r for c in body["claims"] for r in c["rows"]]
    assert len(shipped) == len(rows) and not any("brief_id" in r or "anchor_source" in r for r in shipped)
    assert "rows" not in body["predictions"] and body["predictions"]["wrong_total"] == 1
    assert sum(g["n"] for g in body["prediction_groups"]) == len(PREDICTIONS["rows"])


def test_current_state_labels_follow_the_vocabulary(tmp_path) -> None:
    body = _client(tmp_path).get("/api/v1/report-card").json()
    rows = {r["ticker"]: r for c in body["claims"] for r in c["rows"]}
    assert rows["AAA"]["current_label"] == PAPER_STATE_EXITS["retracted"]
    assert rows["DDD"]["current_label"] == PAPER_STATE_EXITS["legacy_v1"]
    assert rows["CCC"]["current_label"] == GROUP_LABELS["pass"] and rows["BBB"]["anchor_label"] == GROUP_LABELS["missing"]


def test_predictions_group_by_outcome_and_only_the_unjudged_collapse_to_a_count(tmp_path) -> None:
    """圖預測對錯表：組序照預測表自己的字彙、字彙外的照列在後面；不算對錯的由 `UNJUDGED_OUTCOMES` 宣告（L16）；
    層名照中文名表、沒有就印代號（不猜）；有錯的那一組帶 `wrong`（畫面預設打開）。"""
    from alpha.structure_reading.predictions import OUTCOMES, UNJUDGED_OUTCOMES
    from webapp.materialize import node_labels_zh

    body = _client(tmp_path).get("/api/v1/report-card").json()
    groups = body["prediction_groups"]
    keys = [g["key"] for g in groups]
    assert keys == [k for k in OUTCOMES if k in {"held", "reversed", "non_assertion"}] + ["mystery"]
    by = {g["key"]: g for g in groups}
    assert {k for k, g in by.items() if not g["judged"]} == {k for k in by if k in UNJUDGED_OUTCOMES}
    assert by["reversed"]["wrong"] is True and by["held"]["wrong"] is False
    held = by["held"]["rows"][0]
    assert held["node_label"] == (node_labels_zh().get("mat:inp_epiwafer") or "mat:inp_epiwafer")
    assert by["reversed"]["rows"][0]["node_label"] == "mat:zzz_unlabelled"            # 沒有中文名：印代號，不猜
    assert held["kind_label"] != "volume"                                              # 讀法印中文
    assert sum(g["n"] for g in groups) == len(PREDICTIONS["rows"])                     # 一份不少


def test_the_outcome_script_only_emits_exits_the_vocabulary_names() -> None:
    """「現在」的出口由 outcome 腳本寫——它寫的每一個出口都必須在 `PAPER_STATE_EXITS` 裡（否則成績單印出英文鍵）。"""
    source = (ROOT / "scripts" / "outcome_if_settled_today.py").read_text(encoding="utf-8")
    block = source.split("current_state = (", 1)[1].split("\n        company_id", 1)[0]
    emitted = set(re.findall(r'"([a-z_0-9]+)"', block))
    assert emitted and emitted <= set(PAPER_STATE_EXITS), emitted


# ---------------------------------------------------------------------------
# 3. 讀不到的分開說
# ---------------------------------------------------------------------------

def test_missing_pieces_are_absences_and_missing_positions_is_503(tmp_path) -> None:
    body = _client(tmp_path, readings=False).get("/api/v1/report-card").json()
    assert body["absences"]["structure_readings"]["kind"] == "upstream_unavailable"
    assert body["claims"] and "scorecard" not in body and "scorecard_retired" not in body
    # 發現地圖沒物化：那一段說讀不到（缺席有種類），不是空的一段（Phase 9D Step 9D.3）
    assert body["discovery_map"] is None and body["absences"]["discovery_map"]["kind"] == "upstream_unavailable"
    empty = TestClient(create_app(tmp_path / "nothing"))
    assert empty.get("/api/v1/report-card").status_code == 503


def test_without_the_vocabulary_groups_follow_the_data_and_say_why(tmp_path) -> None:
    body = _client(tmp_path, vocab=False).get("/api/v1/report-card").json()
    assert body["claims_absence"]["kind"] == "vocabulary_unavailable"
    assert {c["key"] for c in body["claims"]} == {"pass", "missing", "weird_state", "unrecorded", "priced_wait"}  # 0 的組這次不印
    assert sum(c["n"] for c in body["claims"]) == len(PAPER)


# ---------------------------------------------------------------------------
# 4. 畫面
# ---------------------------------------------------------------------------

def test_frontend_report_card_page() -> None:
    static = ROOT / "webapp" / "static"
    source = (static / "app.js").read_text(encoding="utf-8")
    html = (static / "index.html").read_text(encoding="utf-8")
    labels = re.findall(r'<a href="#/[^"]*" data-view="[^"]+"[^>]*>([^<]+)</a>', html)
    assert labels == ["公司", "每日", "圖", "成績單", "資產配置"], labels
    assert 'href="#/account-scorecard"' not in html and 'href="#/positions"' in html
    assert "target === 'account-scorecard'" in source and "renderReportCard('accounts')" in source
    assert "function renderScorecard(" not in source and "function renderPositions(" not in source
    assert "function scorecardAccounts(" not in source and "function excessTriple(" not in source
    assert "function renderReportCard(" in source and "function claimDots(" in source
    assert "function renderScorecardRetired(" not in source and "function renderDiscoveryMap(" in source
    assert ".sort(" not in source


def test_frontend_glance_leads_with_one_number_and_computes_nothing() -> None:
    """2026-12-13 使用者：「有沒有一個指標能一目了然，現在看不太出來」——頁首一塊：主角是當時說「可開」那一組同期比 QQQ
    （跟每週一短版 ④ 那一行同一格），其餘各組並排當對照。照抄 `claims[].summary`：不相加、不相減、不排序（組序照字彙表）；
    小樣本的組不畫條、數字照印（不消失）；真的買的那條線是空的就不再放一個空小節；預測表的舊路徑（沒分組照整張印）拆掉。"""
    source = (ROOT / "webapp" / "static" / "app.js").read_text(encoding="utf-8")

    def fn(name: str) -> str:
        return source.split(f"function {name}(", 1)[1].split("\n}\n", 1)[0]

    assert "const HEADLINE_CLAIM = 'open';" in source
    glance = fn("reportCardGlance")
    assert ".reduce(" not in glance and ".sort(" not in glance
    assert "g.summary" in glance and "small_sample" in glance and "沒畫的" in glance and "max_days_held" in glance
    assert "g.key === HEADLINE_CLAIM || !g.summary.small_sample" in glance
    page = fn("renderReportCard")
    assert page.index("reportCardGlance(payload)") < page.index("reportCardGist(payload") < page.index("renderPositionLanes(")
    assert "group.summary" in fn("claimGroup")
    assert "if (lane === 'live' && !entry.n && !entry.absence" in fn("renderPositionLanes")
    assert "PREDICTION_WRONG_COLUMN" not in source and "舊路徑（沒有分組" not in source


def test_stylesheet_has_no_rule_for_a_class_nothing_produces() -> None:
    """2026-12-13 大掃除：樣式表裡 80 個沒有任何頁面會產生的 class（舊排名表、舊帳號計分表、舊論證卡、舊圖表）拆掉。
    這裡守的是其中幾個代表不再回來；`badge-ready`／`badge-blocked` 是 `statusBadge` 拼出來的（字面 grep 不到），必須留著。"""
    css = (ROOT / "webapp" / "static" / "styles.css").read_text(encoding="utf-8")
    for dead in (".excess-triple", ".account-detail", ".rank-num", ".pick-rank", ".argument-card", ".scale-row", ".ruler-axis",
                 ".mix-row", ".path-hop", ".counter-bar"):
        assert dead not in css, dead
    assert ".badge-ready {" in css and ".badge-blocked {" in css
    assert "'badge badge-' +" in (ROOT / "webapp" / "static" / "app.js").read_text(encoding="utf-8")

"""`positions` state artifact：照抄 outcome 腳本與 Decision Store 計數器，不重算、不重排語意。

守的是這一頁最容易被讀錯的兩件事：
① **兩種報酬的錨點語意不同**——shadow 以入圖日為錨，不含進場判斷，不構成選股能力的證據；
② **樣本效度先於數字**——錨點跨度短就不得視為 N 個獨立樣本。
fixture 離線（不連 yfinance、不開 Decision Store）。
"""
from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from webapp.api import create_app
from webapp.contracts import STATE_KINDS, ArtifactUnavailable, validate_state_artifact
from webapp.materialize import build_positions_artifact, materialize_view
from webapp.store import ArtifactStore, StateArtifactStore

from test_webapp_materialize import fake_view

ROOT = Path(__file__).resolve().parents[1]

_COUNTERS = {
    "eligible_cohorts": 21, "legacy_eligible_cohorts": 3, "total_cohorts": 28,
    "shadow_measurable_cohorts": 19, "shadow_anchored_cohorts": 28,
    "outcomes": 8, "measured_outcomes": 8, "live_choices": 1, "live_fills": 1,
    "duplicate_cohort_companies": 0, "orphan_cohorts": 9,
}


def _row(ticker, absolute, *, pre=None, excess=None, anchor="2026-08-18", current="2026-09-08"):
    return {"ticker": ticker, "company_id": f"co:{ticker.lower()}",
            "anchor_date": date.fromisoformat(anchor), "current_date": date.fromisoformat(current),
            "anchor_raw": 316.23, "anchor_ccy": "USD", "anchor_source": f"shadow@{anchor}",
            "current_raw": 281.86, "pre_anchor_return": pre, "absolute_return": absolute,
            "bench_QQQ": 0.002, "excess_QQQ": excess, "bench_SOXX": -0.02, "note": []}


def fake_results():
    return [
        _row("COHR", -0.109, pre=0.104, excess=-0.111),
        _row("AXTI", 0.442, pre=-0.39, excess=0.377, anchor="2026-07-28"),
        _row("SIVE.ST", None, pre=None, excess=None),      # 無報酬：不得被當成 0
    ]


def fake_live_rows():
    return [{"ticker": "COHR", "company_id": "co:cohr", "executed_at": date(2026, 8, 18),
             "price": 316.23, "shares": 10.0, "currency": "USD", "current": 281.86,
             "current_currency": "USD", "live_return": -0.1087, "shadow_return": -0.109}]


def fake_health(**kw):
    base = {"paired": 20, "judgment_anchors": 0, "first": date(2026, 7, 21), "last": date(2026, 9, 1),
            "span_days": 42, "weeks": 7, "span_warn_days": 90, "pre_median": 0.008,
            "post_median": 0.036, "chasing": 8, "chasing_tickers": ["COHR", "AEVA"],
            "pre_anchor_days": 30}
    base.update(kw)
    return base


_KEEP = object()


def fake_power_law():
    """D15 三量的假資料：一檔扛起全部、其餘拖累，且分母還沒出現——真實資料今天的形狀。"""
    return {
        "n": 2, "peak_measured": 2, "measurement_start": "2026-07-21", "max_days_held": 57,
        "maturity": {"12m": {"matured": 0, "reached_2x": 0, "share": None, "tickers": []},
                     "24m": {"matured": 0, "reached_2x": 0, "share": None, "tickers": []}},
        "reached_2x_ever": 1, "reached_2x_now": 0, "basket_total_return": 0.1665,
        "top_contributor": {"ticker": "AXTI", "absolute_return": 0.5037, "peak_return": 1.2444,
                            "contribution": 0.2519, "rest_contribution": -0.0854, "rest_n": 1},
        "threshold": 1.0, "known_biases": ["觀察期短"],
    }


def fake_bet_convergence():
    """V4 賭注收斂的最小真實形狀（2026-09-19）：三種 state 各一，`no_bet` 只進計數不進 rows。"""
    return {
        "scanned": 22, "n_bets": 3, "measurable": 2,
        "toward_us": 1, "away_from_us": 0, "unchanged": 1, "direction_undefined": 0,
        "not_yet_observable": 1, "no_bet": 19,
        "shortest_window_days": 1, "longest_window_days": 3, "longest_days_waiting": 0,
        "rows": [
            {"ticker": "COHR", "bet_since": "2026-09-15", "state": "toward_us",
             "moved": 0.02, "gap_at_start": 0.34, "closed_fraction": 0.058, "n_points": 4,
             "start_date": "2026-09-15", "now_date": "2026-09-18", "window_days": 3},
            {"ticker": "AXTI", "bet_since": "2026-09-17", "state": "unchanged",
             "moved": 0.0, "gap_at_start": -0.27, "closed_fraction": -0.0, "n_points": 2,
             "start_date": "2026-09-17", "now_date": "2026-09-18", "window_days": 1},
            {"ticker": "LITE", "bet_since": "2026-09-19", "state": "not_yet_observable",
             "reason": "起算日 2026-09-19 之後尚無共識抓取", "days_waiting": 0},
        ],
        "rule": "起算日＝賭注寫下那天（不是判斷日）",
        "known_biases": ["觀測窗短時「共識沒動」幾乎是必然", "n_bets 是個位數", "同向不等於同因"],
    }


def fake_positions_payload(*, results=None, health=_KEEP, live_rows=None, power_law=_KEEP,
                           bet_convergence=_KEEP, **kw):
    rows = fake_results() if results is None else results
    return build_positions_artifact(
        rows, [{"ticker": "UNITREE", "cohort_id": "dc_x", "status": "unavailable"}],
        has_benchmark=True,
        aggregate={"n": 2, "absolute": 0.1665, "excess": 0.133, "benchmark": "QQQ",
                   "measured": 2, "total": len(rows)},
        # `power_law` 在 builder 是**必要參數而非預設 None**（2026-09-18）：預設值會讓
        # 「呼叫端忘了傳」與「這次真的沒算」同形（L12），而 artifact 是 APP 唯一讀得到的東西。
        power_law=fake_power_law() if power_law is _KEEP else power_law,
        # V4 同理：也是必要參數，理由與 `power_law` 那一行同一條。
        bet_convergence=fake_bet_convergence() if bet_convergence is _KEEP else bet_convergence,
        health=fake_health() if health is _KEEP else health,
        live_rows=fake_live_rows() if live_rows is None else live_rows,
        paper_only=["AXTI", "SIVE.ST"], counters=_COUNTERS, benchmarks=("QQQ", "SOXX"), **kw)


# ---------------------------------------------------------------------------
# 照抄與序列化
# ---------------------------------------------------------------------------

def test_every_number_is_copied_and_dates_are_serialised() -> None:
    results = fake_results()
    payload = fake_positions_payload(results=results)
    by_ticker = {r["ticker"]: r for r in payload["rows"]}
    for src in results:
        got = by_ticker[src["ticker"]]
        assert got["absolute_return"] is src["absolute_return"]
        assert got["pre_anchor_return"] is src["pre_anchor_return"]
        assert got["excess_return"] is src["excess_QQQ"]
        assert got["anchor_date"] == src["anchor_date"].isoformat()
    assert payload["counters"]["eligible_cohorts"] == 21
    assert payload["aggregate"]["absolute"] == 0.1665


def test_rows_are_sorted_by_return_and_missing_sorts_last_not_as_zero() -> None:
    """沒有報酬的列不得被當成 0 排進中間——那會讓「沒量到」看起來像「持平」。"""
    payload = fake_positions_payload()
    assert [r["ticker"] for r in payload["rows"]] == ["AXTI", "COHR", "SIVE.ST"]
    assert payload["rows"][-1]["absolute_return"] is None


def test_two_anchor_semantics_are_stated_not_merged() -> None:
    payload = fake_positions_payload()
    assert "以**實際成交價**為錨點" in payload["notes"]["two_anchors"]
    assert "不構成選股能力的證據" in payload["notes"]["two_anchors"]
    live = payload["live"]["rows"][0]
    assert live["live_return"] != live["shadow_return"], "兩種報酬不得共用一個數字"
    joined = " ".join(payload["this_is_not"])
    assert "不是績效報告" in joined and "入圖日" in joined


def test_sample_validity_travels_with_the_numbers() -> None:
    """樣本效度必須跟著數字走——否則有效 n≈1 的觀測會被讀成 N 個獨立驗證。"""
    payload = fake_positions_payload()
    health = payload["anchor_health"]
    assert health["judgment_anchors"] == 0
    assert health["span_days"] < health["span_warn_days"]
    assert health["first"] == "2026-07-21" and health["last"] == "2026-09-01"
    assert "不得視為 N 個獨立樣本" in payload["notes"]["sample_validity"]
    assert "不是等更久" in payload["notes"]["judgment_anchor"]


def test_monitoring_gap_is_surfaced_not_assumed_covered() -> None:
    payload = fake_positions_payload()
    assert "不在" in payload["notes"]["monitoring"] and "event_search_requests" in payload["notes"]["monitoring"]


def test_identity_tracks_which_cohorts_are_measured_not_the_prices() -> None:
    a = fake_positions_payload()
    moved = fake_results()
    moved[0] = dict(moved[0], absolute_return=-0.5, excess_QQQ=-0.5)
    b = fake_positions_payload(results=moved)
    assert b["freshness_identity"] == a["freshness_identity"], "價格動了不算認知變了"
    assert b["content_digest"] != a["content_digest"]
    c = fake_positions_payload(live_rows=[])
    assert c["freshness_identity"] != a["freshness_identity"], "多／少一筆真實成交是認知變了"


def test_kind_registered_and_validates() -> None:
    assert "positions" in STATE_KINDS
    payload = fake_positions_payload()
    assert validate_state_artifact("positions", payload) is payload
    with pytest.raises(ArtifactUnavailable, match="content_digest"):
        validate_state_artifact("positions", dict(payload, rows=[]))


def test_no_health_section_when_nothing_is_paired() -> None:
    payload = fake_positions_payload(health=None)
    assert payload["anchor_health"] is None


# ---------------------------------------------------------------------------
# 抽取後的純函式：markdown 與 APP 讀同一份
# ---------------------------------------------------------------------------

def test_outcome_script_exposes_the_shared_pure_helpers() -> None:
    """`collect`／`equal_weight_aggregate`／`live_lane_rows`／`anchor_health` 是共用入口。

    ⚠ 它們存在的理由是 L16：同一份計算有第二個消費端時，兩邊要讀**同一個函式**——
    APP 端另算一份的話，第二份會立刻開始偏離。
    """
    source = (ROOT / "scripts" / "outcome_if_settled_today.py").read_text(encoding="utf-8")
    for fn in ("def collect(", "def equal_weight_aggregate(", "def live_lane_rows(", "def anchor_health("):
        assert fn in source, fn
    # main() 只剩「collect → render」，沒有第二份邏輯
    body = source.split("def main() -> int:", 1)[1].split("\ndef ", 1)[0]
    assert "collect(" in body and "_render(" in body
    assert "yf." not in body and "_load_shadows" not in body


def test_materialize_positions_is_read_only() -> None:
    """materialize 只呼叫 collect()，不呼叫 render——所以不 append 排序快照、不寫聚合檔。"""
    source = (ROOT / "webapp" / "materialize.py").read_text(encoding="utf-8")
    block = source.split("def materialize_positions(", 1)[1].split("\ndef ", 1)[0]
    assert "outcome.collect()" in block
    for forbidden in ("_render", "_append_ranking_snapshot", "_persist_aggregate"):
        assert forbidden not in block, f"materialize 不得觸發寫入：{forbidden}"


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------

@pytest.fixture()
def client(tmp_path):
    ArtifactStore(tmp_path).write(materialize_view(fake_view("COHR")))
    StateArtifactStore(tmp_path / "state").write(fake_positions_payload())
    return TestClient(create_app(tmp_path))


def test_report_card_only_carries_what_the_page_reads(client) -> None:
    """2026-12-10（Phase 9C Step 9C.6）：獨立的 `/api/v1/positions` 拆掉（404，不留別名）——畫面讀成績單那一條。
    2026-12-13（使用者：「成績單頁面舊的部分要刪嗎? 現在應該拆光了?」）：成績單那一條只送畫面讀的欄——舊店的逐列、計數、
    賭注收斂、入圖日那條線照留在 artifact（心跳與 outcome 腳本讀），不再每次送到手機；照抄、不重算。"""
    assert client.get("/api/v1/positions").status_code == 404
    body = client.get("/api/v1/report-card").json()
    payload = fake_positions_payload()
    positions = body["positions"]
    assert positions["kind"] == "positions"
    for old in ("rows", "live", "counters", "bet_convergence", "aggregate", "power_law", "notes", "nav_exposure"):
        assert old in payload and old not in positions, old
    assert positions["theme_cohort"] == payload.get("theme_cohort") and positions["price_budget"] == payload.get("price_budget")
    assert body["analyst_view_tickers"] == ["COHR"]


def test_positions_artifact_no_longer_copies_the_outcome_series() -> None:
    """`aggregate_series`（outcome 腳本落的等權時序抄一份，約 0.9 MB）全庫沒有讀者——拿掉；時序本身照舊住 outcome 腳本落的檔。"""
    assert "aggregate_series" not in fake_positions_payload()
    source = (ROOT / "webapp" / "materialize.py").read_text(encoding="utf-8")
    assert "def _outcome_series(" not in source and '"aggregate_series":' not in source


def test_absent_is_503_with_its_own_remedy(tmp_path) -> None:
    ArtifactStore(tmp_path).write(materialize_view(fake_view("COHR")))
    response = TestClient(create_app(tmp_path)).get("/api/v1/report-card")
    assert response.status_code == 503
    error = response.json()["error"]
    assert error["state_kind"] == "positions" and "materialize --positions" in error["remedy"]
    assert "還沒有任何真實部位" in error["note"]


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
def test_mutation_verbs_rejected(client, method: str) -> None:
    assert client.request(method, "/api/v1/report-card").status_code == 405


def test_meta_declares_the_report_card_not_positions(client) -> None:
    endpoints = client.get("/api/v1/meta").json()["endpoints"]
    assert "GET /api/v1/report-card" in endpoints and "GET /api/v1/positions" not in endpoints


def _js_function(source: str, name: str) -> str:
    block = source.split(f"function {name}(", 1)[1]
    return re.split(r"\n(?:async )?function ", block, maxsplit=1)[0]


def test_frontend_puts_sample_validity_before_the_numbers() -> None:
    """排版順序本身是判準：每條線先印樣本數與量測起始日，再印報酬；power-law 三量跟著每條線走（AGENTS 追蹤表必印）。

    2026-10-07 使用者（「舊店…連你都不會看就也沒必要給我看了…不是收起來 是拿掉」）：舊店 ①–⑤ 與 history 線不再印。"""
    source = (ROOT / "webapp" / "static" / "app.js").read_text(encoding="utf-8")
    # 2026-10-28：追蹤表頁併進「成績單」（renderReportCard）；兩條線那一段照舊由 renderPositionLanes 畫
    assert "function renderReportCard" in source and "function renderPositions(" not in source
    # 只看程式碼、不看註解（拿掉的理由寫在註解裡，提到舊名字是紀錄不是畫面）
    page = "\n".join(line for name in ("renderReportCard", "renderPositionLanes")
                     for line in _js_function(source, name).splitlines() if not line.strip().startswith("//"))
    for retired in ("這批數字能證明什麼", "推薦籃子整體", "賭注收斂", "old-store", "舊店的真實成交紀錄"):
        assert retired not in page, retired
    assert "const LANE_ORDER = ['live', 'paper'];" in source            # history 線不印
    summary = _js_function(source, "laneSummaryText")
    assert summary.index("算得出報酬") < summary.index("等權"), "樣本數必須排在報酬之前"
    # 第二基準（registration 2026-11-03 ②）在主題組那一格之後並印；舊 artifact 沒有這一格要照說
    assert summary.index("比自己所屬的題材組") < summary.index("比觀察名單等權") and "artifact 還沒有這一格" in summary
    assert "].join(" not in summary, "一行一件事：不再用「｜」串成一長條（2026-12-13 使用者：手機上讀不動）"
    power = _js_function(source, "lanePowerLawText")
    for field in ("basket_total_return", "top_contributor", "rest_contribution", "maturity", "還沒有一檔滿"):
        assert field in power, field
    # 2026-12-13：每次都一樣的記帳說明不上頁（分母怎麼算、主題等權組清單、beta 事件不進這條線、已知偏差那一句）
    for bookkeeping in ("notes || {}).lanes", "missing_members", "beta_events", "known_biases", "trade_log", "v2 敘事"):
        assert bookkeeping not in page, bookkeeping
    for token in ("該買", "建議買", "績效", ".sort("):
        assert token not in page and token not in power, token
    html = (ROOT / "webapp" / "static" / "index.html").read_text(encoding="utf-8")
    assert 'href="#/positions"' in html

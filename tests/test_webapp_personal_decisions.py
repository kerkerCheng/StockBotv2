"""個人決定是歷史。敘事換版、背景研究及到期不覆蓋上次選擇。"""
from datetime import date
import json

import pytest
from starlette.testclient import TestClient

from portfolio import looked_log
from webapp.api import create_app
from webapp.contracts import canonical_digest
from webapp.materialize import _attach_open_choice, build_candidates_artifact
from webapp.store import ArtifactStore, StateArtifactStore
from test_home_list_a11 import _board
from test_webapp_story_shelf import _payload

TODAY = date(2026, 12, 20)


def _entry(brief="ib_old", choice="不要", why="這次先不買。", hour=9):
    receipt = {"company_id": "co:test", "research_ticker": "OLD", "narrative": "present",
               "declared": {"brief_id": brief}, "derived": {"candidate_as_of": "2026-12-18",
               "candidate": {"company_id": "co:test", "group": "open", "brief_id": brief}}}
    return looked_log.build_entry(symbol="OLD", choice=choice, why=why, receipt=receipt,
                                  today=date(2026, 12, 18), recorded_at=f"2026-12-18T{hour:02}:00:00+08:00",
                                  until=TODAY if choice == "等到條件" else None)


def _serve(tmp_path, records, trades=(), *, ticker="OPEN1", brief="ib_current", as_of=None):
    board = _board(tmp_path)
    row = next(r for rows in board["groups"].values() for r in rows if r["ticker"] == ticker)
    row.update(company_id="co:test", brief_id=brief)
    page = _payload(ticker)
    page["view"]["candidate"]["lines"][0]["datum"]["value"] = dict(row)
    page["as_of"] = as_of
    page["content_digest"] = canonical_digest(page)
    ArtifactStore(tmp_path).write(page)
    path = tmp_path / "looked_log.jsonl"
    for target, lines in ((path, records), (tmp_path / "trade_log.jsonl", trades)):
        target.write_text("".join((s if isinstance(s, str) else json.dumps(s)) + "\n" for s in lines), encoding="utf8")
    _attach_open_choice(board, today=TODAY, looked_path=path)
    payload = build_candidates_artifact(board)
    StateArtifactStore(tmp_path / "state").write(payload)
    client = TestClient(create_app(tmp_path))
    listing = client.get("/api/v1/stocks").json()["list"]
    detail = client.get("/api/v1/stocks/" + ticker).json()
    rows = {r["ticker"]: r for group in listing["groups"] for r in group["rows"]}
    assert "券商資訊" not in json.dumps([rows, detail], ensure_ascii=False)
    assert rows["OPEN0"]["personal_decision"] == ({"choice": None} if board["personal_decisions"] is not None
                                                    else {"absence": "決策紀錄未載入"})
    return rows[ticker], detail["personal_decision"]


@pytest.mark.parametrize("ticker", ["OPEN1", "PASS1"])
def test_history_survives_research_revision_and_pass(tmp_path, ticker):
    row, detail = _serve(tmp_path, [_entry(hour=11, why="後來的理由"), _entry(hour=8)], ticker=ticker)
    assert row["personal_decision"] == detail == {
        "choice": "不要", "date": "2026-12-18", "why": "後來的理由", "until": None,
        "expired": False, "new_research": True}
    assert "還沒選" not in row["lamps"]
    assert ("本版待確認" in row["lamps"]) == (ticker == "OPEN1")


def test_wait_expiry_does_not_erase_the_reason_or_date(tmp_path):
    row, detail = _serve(tmp_path, [_entry(choice="等到條件", why="等客戶公告")], brief="ib_old")
    assert detail["until"] == TODAY.isoformat() and detail["expired"] and not detail["new_research"]
    assert detail["why"] == "等客戶公告" and "本版待確認" in row["lamps"]


def test_only_buy_with_research_receipt_counts_and_broker_notes_stay_private(tmp_path):
    buy = {"side": "buy", "executed_at": "2026-12-19T11:00:00+08:00", "note": "券商資訊",
           "research_receipt": {"company_id": "co:test", "side": "buy", "why": "已確認交貨",
                                "declared": {"brief_id": "ib_current"}, "narrative": "present"}}
    row, detail = _serve(tmp_path, [_entry()], [buy, {**buy, "side": "sell"}, {"side": "buy", "note": "券商資訊"}])
    assert detail == row["personal_decision"]
    assert detail["choice"] == "買進" and detail["why"] == "已確認交貨" and not detail["new_research"]


def test_empty_unreadable_and_historical_are_not_the_same(tmp_path):
    row, detail = _serve(tmp_path, [])
    assert detail == row["personal_decision"] == {"choice": None}
    for records, trades in (([_entry(), "broken"], []), ([_entry()], ["broken"])):
        row, detail = _serve(tmp_path, records, trades)
        assert "absence" in detail and detail == row["personal_decision"]
    row, detail = _serve(tmp_path, [_entry()], as_of="2026-11-01")
    assert row["personal_decision"]["choice"] == "不要" and "absence" in detail


def test_decision_missing_on_old_board_is_not_no_history(tmp_path):
    _board(tmp_path)
    client = TestClient(create_app(tmp_path))
    listing = client.get("/api/v1/stocks").json()["list"]
    assert all(r["personal_decision"].get("absence") for g in listing["groups"] for r in g["rows"])


def test_current_and_changed_decisions_are_separate_from_research(tmp_path):
    row, detail = _serve(tmp_path, [_entry(brief="ib_current", why="<b>維持原判斷</b>")])
    assert "還沒選" not in row["lamps"] and not detail["new_research"]
    assert detail["why"] == "<b>維持原判斷</b>"
    assert row["label"] == "可開・週期時間差"


def test_decision_is_shown_before_research_and_only_as_text():
    from pathlib import Path

    js = (Path(__file__).resolve().parents[1] / "webapp/static/app.js").read_text(encoding="utf8")
    detail = js.split("async function renderDetail(", 1)[1].split("\n}", 1)[0]
    assert detail.index("personalDecision(payload.personal_decision") < detail.index("researchRecap(view")
    assert "personalDecision(r.personal_decision)" in js and "renderList('decisions')" in js
    panel = js.split("function personalDecision(", 1)[1].split("\n}", 1)[0]
    assert "d.why" in panel and "innerHTML" not in panel and "fetch(" not in panel

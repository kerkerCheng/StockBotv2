"""Phase 9C Step 9C.4：首頁最上面的大買家健康度條、可開列的「這一版還沒選」。

守五件事：
1. 健康度條只照抄需求錨序列：每一條最新一季的值、年增、可知日，與比它新的那一季缺哪一家；讀不到說讀不到（INV-3）。
   **只印不判**：artifact 與前端都沒有燈、顏色、合成分數。
2. 健康度條是一個 state kind：登記在契約、物化有同名旗標、daily ⑬ 帶它、API 照抄、首頁印在大盤同期之前。
3. 「還沒選」的判法只有一份（`portfolio.looked_log.split_open_choice`）：心跳的「可開待你選」與物化寫進候選板的 `choice`
   都呼叫它——兩邊名單一一對上（9C.5 拿掉短版 ③ 逐檔列的前置，plan §0 第 5 條）。
4. 看了沒買的帳讀不到或舊板沒算：可開組印警告、計數印「未驗」——不是「都選過了」。
5. 首頁的程式裡沒有任何依數值排序候選的程式碼。
"""
from __future__ import annotations

import re
from datetime import date, datetime, timezone
from pathlib import Path

from starlette.testclient import TestClient

from portfolio import looked_log as ll
from webapp.api import create_app
from webapp.buyer_health import BUYER_HEALTH_THIS_IS_NOT, build_buyer_health_artifact, series_row
from webapp.contracts import STATE_KINDS, STATE_SCHEMA_VERSIONS
from webapp.materialize import _attach_open_choice, build_candidates_artifact, materialize_buyer_health
from webapp.store import StateArtifactStore

from test_home_list_a11 import _board

ROOT = Path(__file__).resolve().parents[1]
APP_JS = (ROOT / "webapp" / "static" / "app.js").read_text(encoding="utf-8")


def _js_body(name: str) -> str:
    return APP_JS.split(f"function {name}(", 1)[1].split("\n}\n", 1)[0]


def _series(key: str, points: list[dict], gaps: list[dict] | None = None, absence: dict | None = None) -> dict:
    return {"key": key, "label": key.upper(), "proxy": "代理", "currency": "USD", "points": points,
            "gaps": gaps or [], "absence": absence}


def _ctx() -> dict:
    capex = _series("capex", [
        {"period": "2026Q1", "value": 9.0e10, "yoy": 0.5, "known_on": "2026-05-01"},
        {"period": "2026Q2", "value": 1.0e11, "yoy": 0.6, "known_on": "2026-08-01"},
    ], gaps=[{"period": "2025Q4", "missing": ["OLD"], "reason": "舊的缺口"},
             {"period": "2026Q3", "missing": ["AMZN"], "reason": "缺 AMZN（as-of 那天還沒申報或沒有這一期）"},
             {"period": "2026Q4", "missing": ["AMZN", "MSFT"], "reason": "缺 AMZN、MSFT"}])
    empty = _series("coreweave", [], absence={"kind": "not_yet_recorded", "reason": "沒有任何一季"})
    return {"config": {"series": {"capex": {}, "coreweave": {}}}, "series": {"coreweave": empty, "capex": capex},
            "as_of": "2026-12-09"}


# ---------------------------------------------------------------------------
# 1. 健康度條只照抄
# ---------------------------------------------------------------------------

def test_a_series_row_is_the_latest_quarter_and_who_is_missing_after_it() -> None:
    row = series_row(_ctx()["series"]["capex"])
    assert row["latest"] == {"period": "2026Q2", "value": 1.0e11, "value_text": "1,000 億美元", "yoy": 0.6,
                             "known_on": "2026-08-01"}
    # 最新一季的下一季還缺誰（再往後的不搶它的位置）；比它舊的缺口不算（那一季不是在等）
    assert row["pending"]["period"] == "2026Q3" and row["pending"]["missing"] == ["AMZN"]
    only_old = series_row(_series("x", [{"period": "2026Q2", "value": 1.0, "yoy": None, "known_on": None}],
                                  gaps=[{"period": "2025Q4", "missing": ["OLD"], "reason": "舊"}]))
    assert only_old["pending"] is None
    empty = series_row(_ctx()["series"]["coreweave"])
    assert empty["latest"] is None and empty["absence"]["kind"] == "not_yet_recorded"


def test_a_single_company_series_says_the_next_quarter_is_missing_once_the_filing_window_passes() -> None:
    """2026-12-09 真實案例：NVIDIA 遞了 NT 10-Q（failure log #204），10 月那一季沒申報——序列裡沒有缺口可抄（一家都還沒報），
    條上原本只印 07-26 那一季、看起來跟正常一樣（L13）。下一季期末過了 40 天還沒有申報值，就照實寫還缺誰。"""
    nvda = _series("nvidia", [{"period": "2026-07-26", "period_end": "2026-07-26", "value": 9.6e10, "yoy": 1.06,
                               "known_on": "2026-08-26"}])
    nvda["components"] = [{"ticker": "NVDA", "periods": 39}]
    late = series_row(nvda, today=date(2026, 12, 9))
    assert late["pending"]["missing"] == ["NVDA"] and late["pending"]["period"] == "約 2026-10-25"
    assert "還沒有申報值" in late["pending"]["reason"] and "逾期" not in late["pending"]["reason"]   # 陳述，不判定
    assert series_row(nvda, today=date(2026, 12, 4))["pending"] is None          # 期限那天（含）之前不寫
    assert series_row(nvda)["pending"] is None                                    # 沒給日子就不推


def test_the_artifact_keeps_config_order_and_says_when_the_anchor_is_unreadable() -> None:
    payload = build_buyer_health_artifact(_ctx(), generated_at=datetime(2026, 12, 9, tzinfo=timezone.utc))
    assert [r["key"] for r in payload["rows"]] == ["capex", "coreweave"]          # 設定檔的順序，不是值的大小
    assert payload["kind"] == "buyer_health" and payload["schema_version"] == STATE_SCHEMA_VERSIONS["buyer_health"]
    assert payload["absence"] is None and payload["this_is_not"] == list(BUYER_HEALTH_THIS_IS_NOT)
    gone = build_buyer_health_artifact({"absence": {"kind": "upstream_unavailable", "reason": "Engine C 讀不到"}})
    assert gone["rows"] == [] and gone["absence"]["reason"] == "Engine C 讀不到"
    # 只印不判：沒有燈、分數、判定的鍵
    flat = repr(payload)
    for word in ("light", "score", "verdict", "lamp", "signal"):
        assert f"'{word}'" not in flat, word


# ---------------------------------------------------------------------------
# 2. 一個 state kind，從物化到首頁
# ---------------------------------------------------------------------------

def test_buyer_health_is_a_state_kind_with_a_flag_and_rides_daily_step_13() -> None:
    from crons.daily_task import DAILY_STEPS
    from webapp.__main__ import _STATE_FLAGS, build_parser

    assert "buyer_health" in STATE_KINDS and "buyer_health" in _STATE_FLAGS
    assert build_parser().parse_args(["materialize", "--buyer-health"]).buyer_health is True
    step = next(s for s in DAILY_STEPS if s.key == "13_materialize")
    assert "--buyer-health" in step.argv


def test_the_home_api_copies_the_bar_and_says_when_it_is_missing(tmp_path) -> None:
    client = TestClient(create_app(tmp_path))
    missing = client.get("/api/v1/stocks").json()["buyer_health"]
    assert missing["rows"] == [] and "讀不到" in missing["absence"] and "--buyer-health" in missing["remedy"]
    materialize_buyer_health(store=StateArtifactStore(tmp_path / "state"), anchors=_ctx())
    bar = client.get("/api/v1/stocks").json()["buyer_health"]
    assert [r["key"] for r in bar["rows"]] == ["capex", "coreweave"] and bar["absence"] is None
    assert bar["rows"][0]["latest"]["value"] == 1.0e11


def test_the_home_page_prints_the_bar_first_and_never_colors_it() -> None:
    body = _js_body("renderList")
    assert body.index("renderBuyerHealth(data.buyer_health)") < body.index("renderBenchmarks(data.benchmarks)")
    bar = _js_body("renderBuyerHealth")
    for word in ("className = 'up'", "'down'", "light", "score", "warn"):
        assert word not in bar, word
    # 大買家的路由指到健康度條（plan §3 第 11 條）
    assert "健康度條" in (ROOT / "webapp" / "api.py").read_text(encoding="utf-8").split('"kind": "no_page"', 1)[1][:400]


# ---------------------------------------------------------------------------
# 3. 「還沒選」只有一個判法
# ---------------------------------------------------------------------------

def _entry(company: str, brief: str, choice: str, until: date | None, at: int = 1) -> ll.LookedEntry:
    return ll.LookedEntry(decision_id=f"lk_{company}_{at}", recorded_at=datetime(2026, 12, at, tzinfo=timezone.utc),
                          date=date(2026, 12, at), symbol=company, company_id=company, research_ticker=None,
                          choice=choice, why="理由", until=until, brief_id=brief, was_open=True)


def _open_rows() -> list[dict]:
    return [{"ticker": t, "company_id": f"co:{t.lower()}", "brief_id": f"ib_{t.lower()}"}
            for t in ("NEW", "NOPE", "WAIT", "BACK", "REV")]


def _standing() -> dict:
    return ll.standing([
        _entry("co:nope", "ib_nope", "不要", None),
        _entry("co:wait", "ib_wait", "等到條件", date(2026, 12, 20)),
        _entry("co:back", "ib_back", "等到條件", date(2026, 12, 9)),             # 今天到期：列回來重問
        _entry("co:rev", "ib_rev_old", "不要", None),                            # 單純換版不再問
    ])


def test_split_open_choice_is_the_one_rule() -> None:
    pending, waiting = ll.split_open_choice(_open_rows(), _standing(), today=date(2026, 12, 9))
    assert [r["ticker"] for r in pending] == ["NEW", "BACK"]
    assert pending[1]["wait_expired"] == {"until": "2026-12-09", "why": "理由"}
    assert [(r["ticker"], last.until.isoformat()) for r, last in waiting] == [("WAIT", "2026-12-20")]


def test_latest_choice_survives_multiple_versions_until_actual_deadline():
    entries = [_entry("co:rev", "ib_0", "不要", None),
               _entry("co:rev", "ib_1", "等到條件", date(2026, 12, 25), at=2)]
    for key in ("ib_0", "ib_1", "ib_5"):
        rows = [dict(_open_rows()[-1], brief_id=key)]
        pending, waiting = ll.split_open_choice(rows, ll.standing(entries), today=date(2026, 12, 24))
        assert not pending and waiting[0][1] == entries[-1]
        pending, waiting = ll.split_open_choice(rows, ll.standing(entries), today=date(2026, 12, 25))
        assert not waiting and pending[0]["wait_expired"]["until"] == "2026-12-25"
    entries.append(_entry("co:rev", "ib_0", "不要", None, at=2))
    assert ll.split_open_choice(rows, ll.standing(entries), today=date(2026, 12, 26)) == ([], [])


def test_heartbeat_and_materialize_both_call_the_one_rule() -> None:
    heartbeat = (ROOT / "crons" / "heartbeat.py").read_text(encoding="utf-8")
    for name in ("open_choice_rows", "open_choice_waiting"):
        body = heartbeat.split(f"def {name}(", 1)[1].split("\ndef ", 1)[0]
        assert "ll.split_open_choice(" in body and "ll.hides(" not in body, name
    attach = (ROOT / "webapp" / "materialize.py").read_text(encoding="utf-8").split("def _attach_open_choice(", 1)[1]
    assert "ll.split_open_choice(" in attach.split("\ndef ", 1)[0]


def test_the_board_carries_choice_on_open_rows(tmp_path, monkeypatch) -> None:
    board = {"groups": {"open": _open_rows()}}
    monkeypatch.setattr(ll, "load", lambda _path=None: (list(_standing_entries()), []))
    _attach_open_choice(board, today=date(2026, 12, 9))
    got = {r["ticker"]: r["choice"] for r in board["groups"]["open"]}
    assert {t for t, c in got.items() if c["pending"]} == {"NEW", "BACK"}
    assert got["WAIT"]["wait_until"] == "2026-12-20" and got["BACK"]["wait_expired"]["until"] == "2026-12-09"
    assert board["choice_check"] == {"status": "ok", "pending": 2, "waiting": 1, "not_done": 0, "reason": None}


def test_not_done_open_rows_are_not_asked(monkeypatch) -> None:
    """2026-12-10 讀②修正 A（使用者：「可開待我選是啥意思 是叫我去做深嗎？」）：可開但還沒做完的是研究佇列的事——
    不亮「還沒選」、只記檔數；判不出做完沒（舊板沒有 `page_gaps`、或差的是讀不到）的照樣問。"""
    rows = _open_rows()
    rows[0]["page_gaps"] = ["story"]                 # NEW：說得出差短故事 → 不問
    rows[3]["page_gaps"] = []                        # BACK：做完 → 照問
    rows[4]["page_gaps"] = ["card_unread"]           # REV：判不出 → 照問
    board = {"groups": {"open": rows}}
    monkeypatch.setattr(ll, "load", lambda _path=None: (list(_standing_entries()), []))
    _attach_open_choice(board, today=date(2026, 12, 9))
    got = {r["ticker"]: r["choice"] for r in board["groups"]["open"]}
    assert {t for t, c in got.items() if c["pending"]} == {"BACK"}
    assert got["NEW"] == {"pending": False, "wait_until": None, "wait_expired": None, "not_done": True}
    assert board["choice_check"]["pending"] == 1 and board["choice_check"]["not_done"] == 1


def _standing_entries():
    return _standing().values()


def test_an_unreadable_ledger_is_not_everyone_chose(monkeypatch) -> None:
    board = {"groups": {"open": _open_rows()}}

    def broken(_path=None):
        raise UnicodeDecodeError("utf-8", b"", 0, 1, "壞")

    monkeypatch.setattr(ll, "load", broken)
    _attach_open_choice(board)
    assert all(r["choice"] is None for r in board["groups"]["open"])
    assert board["choice_check"]["status"] == "unavailable" and board["choice_check"]["pending"] is None


# ---------------------------------------------------------------------------
# 4. 首頁名單上的「還沒選」
# ---------------------------------------------------------------------------

def test_the_list_lights_not_chosen_only_on_done_open_rows(tmp_path) -> None:
    payload = _board(tmp_path)
    for row in payload["groups"]["open"]:
        done = row["ticker"] == "OPEN1"
        row["choice"] = ({"pending": True, "wait_until": None, "wait_expired": None} if done else
                         {"pending": False, "wait_until": None, "wait_expired": None, "not_done": True})
    payload["choice_check"] = {"status": "ok", "pending": 1, "waiting": 0, "not_done": 1, "reason": None}
    StateArtifactStore(tmp_path / "state").write(_rebuilt(payload))
    lst = TestClient(create_app(tmp_path)).get("/api/v1/stocks").json()["list"]
    rows = {r["ticker"]: r for g in lst["groups"] for r in g["rows"]}
    # OPEN1 做完（在可開組）亮；OPEN0 沒做深（在沒做深組）不亮——2026-12-10 讀②修正 A：沒做完的不是你的球，
    # 名單照樣與短版 ③ 一一對上（③ 也只問做完的）
    assert "還沒選" in rows["OPEN1"]["lamps"] and "還沒選" not in rows["OPEN0"]["lamps"]
    assert "還沒選" not in rows["PASS1"]["lamps"]
    assert lst["choice"] == {"pending": 1, "waiting": 0, "absence": None}


def test_an_old_board_without_choice_says_so(tmp_path) -> None:
    _board(tmp_path)                                               # 沒有 choice_check 的板（舊板）
    lst = TestClient(create_app(tmp_path)).get("/api/v1/stocks").json()["list"]
    assert lst["choice"]["pending"] is None and "舊板" in lst["choice"]["absence"]
    body = _js_body("renderList")
    assert "還沒選讀不到" in body and "'未驗'" in body


def _rebuilt(payload: dict) -> dict:
    board = {k: payload[k] for k in ("groups", "side_groups", "counts", "holdings", "universe", "no_narrative",
                                     "names", "choice_check")}
    board["today"] = "2026-12-09"
    return build_candidates_artifact(board, generated_at=datetime(2026, 12, 9, tzinfo=timezone.utc))


# ---------------------------------------------------------------------------
# 5. 首頁沒有依數值排序
# ---------------------------------------------------------------------------

def test_no_home_code_sorts_candidates_by_value() -> None:
    for name in ("renderList", "listRows", "listRow", "listGroup", "renderBuyerHealth"):
        assert not re.search(r"\.sort\(", _js_body(name)), name
    api = (ROOT / "webapp" / "api.py").read_text(encoding="utf-8")
    home = api.split("def _home_list(", 1)[1].split("\ndef ", 1)[0]
    sorts = re.findall(r"(?:sorted\(|\.sort\()[^\n]*", home)
    assert sorts and all('key=lambda e: e["ticker"]' in line for line in sorts), sorts   # 組內只照代號

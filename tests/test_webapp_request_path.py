"""**Request path 是不是真的只是一次讀檔？** 四種互相獨立的證明。

產品 invariant：**LLM changes cognition; APP reads cognition.**
一條 HTTP request **不得**跑 LLM、寫 authority、抓外部資料、跑任何金融模型，
也不得因為 cache miss／stale 就偷偷重建。

四種證明刻意不同源——任何一種單獨都會被繞過：

1. **import 靜態掃描**：serve 端三個模組的 import 清單是 allowlist。
2. **runtime 模組哨兵**：實際打一輪 request，斷言 `sys.modules` **沒有**多出任何模型模組。
   （靜態掃描擋不掉函式內的延遲 import。）
3. **檔案系統快照**：request 前後對 artifact 目錄與 private ledger 取雜湊，斷言一格未動。
   （這條擋的是「寫入」與「cache miss 自動重建」——兩者都會改到檔案。）
4. **socket 封殺**：request 期間 `socket.socket` 直接 raise，斷言回應照樣正確。
   （這條擋的是「打 API 抓現價／共識」與「連 Neo4j」。）
"""
from __future__ import annotations

import ast
import hashlib
import socket
from datetime import date, datetime, timezone
import sys
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from webapp.api import create_app
from webapp.buyer_health import build_buyer_health_artifact
from webapp.materialize import build_candidates_artifact, materialize_view, no_page_entry, write_vocabularies
from webapp.store import ArtifactStore, StateArtifactStore

from test_webapp_materialize import fake_view
from test_webapp_beta import fake_beta_payload
from test_webapp_graph_walk_watches import fake_graph_walk_payload
from test_webapp_positions import fake_positions_payload
from test_webapp_candidates import fake_candidates_payload
from test_webapp_structure_table import fake_table_payload
from test_webapp_layer_notes import fake_layer_notes_payload
from webapp.daily import build_daily_artifact
from webapp.structure_readings import build_structure_readings_artifact

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "webapp"

#: 每一個跨標的 state 路由（path → artifact 的 kind）。下面四種證明都走**這一份**，而且有一條測試守它與路由表相等——
#: 2026-10-02（Step 5.5）之前這四份清單是各自手寫的，`/structure-readings`（Phase 1 加的）從來沒被四種證明走過（L17）。
#: 2026-12-10（Phase 9C Step 9C.6）：/structure-table、/graph-walk、/positions、/structure-readings、/candidates 五條拆掉
#: （畫面不讀；圖頁與成績單由下面兩條接好）——它們的 state kind 照留、照樣由下面的 COMPOSED_ROUTES 走到。
STATE_ROUTES: dict[str, str] = {
    "/api/v1/beta": "beta",
    "/api/v1/layer-notes": "layer_notes",
    "/api/v1/daily": "daily",
}
#: 在請求時**接**好幾份已 materialize 的 artifact 的路由（不是一份 state kind，所以不在上面那張表）。
#: 2026-10-28 「圖」頁：讀圖＋結構表＋層說明＋走圖＋個股頁；同日「成績單」：追蹤表＋計分表＋圖預測對錯表——
#: 四種證明照樣每一種都要走到它們（L17：新增的路由不得漏證明）。值＝回應裡必有的鍵（斷網那條證明用它認得是真的回應）。
COMPOSED_ROUTES: dict[str, str] = {"/api/v1/graph": "zones", "/api/v1/report-card": "claims"}

#: serve 端的三個模組。`materialize.py` 與 `__main__.py` **不在此列**——它們本來就會跑模型。
SERVE_MODULES = ("api.py", "store.py", "contracts.py")

SERVE_IMPORT_ALLOWLIST = {
    "api.py": {
        # 2026-10-28：`datetime`（stdlib）——首頁「接下來兩週會揭曉」比重看日與今天；不重算任何研究數字。
        "__future__", "json", "os", "datetime", "pathlib", "typing",
        "starlette.applications", "starlette.exceptions", "starlette.requests",
        "starlette.responses", "starlette.routing",
        ".contracts", ".store",
    },
    "store.py": {"__future__", "json", "os", "tempfile", "datetime", "pathlib", "typing", ".contracts"},
    "contracts.py": {"__future__", "hashlib", "json", "os", "dataclasses", "datetime", "typing"},
}

#: 一條 request 走完之後**絕對不該**出現在 `sys.modules` 裡的東西。
FORBIDDEN_RUNTIME_MODULES = (
    "anthropic", "openai", "neo4j", "yfinance", "requests", "psycopg2", "sqlite3",
    "alpha.valuation.model", "alpha.implied_return.model", "alpha.fundamental.model",
    # ⚠ 2026-09-23（Phase 0 Step 0b.1b）：`alpha.entry.model` 已刪除（F 組退役），從清單移除。
    "alpha.models.session_assessor", "alpha.refresh.resolver",
    "alpha.context", "alpha.providers.graph_neo4j", "alpha.providers.fundamentals",
    "briefing.alpha_view.builder", "briefing.alpha_view.sources", "briefing.analyst_view.compose",
    "webapp.materialize", "engine_c", "decision_lab", "fetchers",
    # 2026-12-07（Phase 9B Step 9B.1）：三條線的算式與取數——放行一個新的財務算式的同一個 change，補上「request path 碰不到它」。
    "alpha.three_lines", "alpha.providers.three_lines",
    # 2026-12-07（Step 9B.3）：卡的 HTML 版會載入三條線的算式模組——要放上 APP 就由物化那一步產生片段，request path 不現排。
    "alpha.three_lines_page",
)


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    out: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            out.add(("." * node.level) + (node.module or ""))
    return out


#: Phase 9C 加的三條請求分支（結案 R2 F1：原本四種證明一條都沒走到）——健康度條、沒做完的 404、大買家不產頁的 404。
NOT_DONE, NO_PAGE = "UNDONE", "NVDA"


def _candidates_with_a_not_done_row() -> dict:
    """候選板多一列沒做完的（帶 `page_gaps`／`light`／`choice`）：首頁名單的燈與個股的 `not_done` 404 都讀它。"""
    payload = fake_candidates_payload()
    board = {k: payload[k] for k in ("groups", "side_groups", "counts", "holdings", "universe", "no_narrative")}
    undone = dict(payload["groups"]["open"][0], ticker=NOT_DONE, company_id="co:undone", page_gaps=["story"],
                  light={"key": "not_done", "label": "沒做深"},
                  choice={"pending": False, "wait_until": None, "wait_expired": None, "not_done": True})
    board["groups"] = {**board["groups"], "open": [*board["groups"]["open"], undone]}
    board.update(today="2026-09-29", names={NOT_DONE: "還沒做完"},
                 choice_check={"status": "ok", "pending": 0, "waiting": 0, "not_done": 1, "reason": None})
    return build_candidates_artifact(board, generated_at=datetime(2026, 9, 29, tzinfo=timezone.utc))


def _buyer_health_ctx() -> dict:
    series = {"key": "capex", "label": "CAPEX", "proxy": "代理", "currency": "USD", "gaps": [], "absence": None,
              "points": [{"period": "2026Q2", "value": 1.0e11, "yoy": 0.6, "known_on": "2026-08-01"}]}
    return {"config": {"series": {"capex": {}}}, "series": {"capex": series}}


@pytest.fixture()
def app_dir(tmp_path):
    """一個裝了三檔 artifact 的目錄（READY／ABSTAIN／PENCE，涵蓋三種缺席語意）＋9C 的健康度條、沒做完的列、不產頁名單。"""
    store = ArtifactStore(tmp_path)
    store.write(materialize_view(fake_view("READY")))
    store.write(materialize_view(fake_view(
        "ABSTAIN", fair_value=None, absence_kind="deliberate_abstention", readiness_state="blocked",
        blockers=["headline：missing"], reason="刻意不主張目標倍數：無法錨定")))
    store.write(materialize_view(fake_view(
        "PENCE", price=47.518, quote_unit="GBp", fair_value=None, readiness_state="blocked",
        absence_kind="upstream_unavailable", blockers=["headline：missing"], reason="上游缺內部 EPS")))
    # 跨標的 state artifact（ranking）住 analyst 目錄旁的 state/——與 create_app 的解析規則一致。
    StateArtifactStore(tmp_path / "state").write(fake_table_payload())
    StateArtifactStore(tmp_path / "state").write(fake_beta_payload())
    StateArtifactStore(tmp_path / "state").write(fake_graph_walk_payload())
    StateArtifactStore(tmp_path / "state").write(fake_positions_payload())
    StateArtifactStore(tmp_path / "state").write(_candidates_with_a_not_done_row())
    StateArtifactStore(tmp_path / "state").write(build_structure_readings_artifact(rows=[]))
    StateArtifactStore(tmp_path / "state").write(fake_layer_notes_payload())
    StateArtifactStore(tmp_path / "state").write(build_daily_artifact(day=date(2026, 10, 8), brief_md="Daily｜短版"))
    StateArtifactStore(tmp_path / "state").write(build_buyer_health_artifact(
        _buyer_health_ctx(), generated_at=datetime(2026, 12, 9, tzinfo=timezone.utc)))
    # Phase 9D Step 9D.3：成績單接的第三份（發現地圖）——新讀取分支要進夾具，四種證明才真的走到它（9C 結案 R2 F1 的教訓）
    from test_discovery_map_page import write_map_artifact

    write_map_artifact(tmp_path / "state")
    write_vocabularies(store, no_page=no_page_entry({NO_PAGE: "co:nvidia"}))
    return tmp_path


@pytest.fixture()
def served(app_dir):
    return TestClient(create_app(app_dir)), app_dir


# ---------------------------------------------------------------------------
# 證明 1：import 靜態掃描
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("name", SERVE_MODULES)
def test_serve_modules_import_nothing_that_can_recompute(name: str) -> None:
    """空跑檢查：在 `api.py` 加一行 `from alpha.valuation.model import build_valuation` → 這條會紅。"""
    extra = _imports(PKG / name) - SERVE_IMPORT_ALLOWLIST[name]
    assert not extra, f"{name} 多了不該在 request path 的相依：{sorted(extra)}"


def test_serve_modules_never_reach_the_materializer() -> None:
    """serve 端不得 import materialize——那是唯一會跑模型的模組。"""
    for name in SERVE_MODULES:
        source = (PKG / name).read_text(encoding="utf-8")
        assert "from .materialize" not in source and "import materialize" not in source, name


def _code_without_prose(path: Path) -> str:
    """只留**會執行的**原始碼：拿掉 docstring 與註解。

    ⚠ 這一步是必要的，不是方便：`api.py` 的 docstring 逐字列出「這裡不准出現什麼」，
    而那份清單本身會命中 token 掃描——一個把說明文字讀成違規的檢查，攔下的不是它想攔的
    東西（L15-1：該修的是它問問題的方式）。
    """
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            body = getattr(node, "body", None)
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant)                     and isinstance(body[0].value.value, str):
                body[0].value.value = ""
    return ast.unparse(tree)


def test_serve_modules_contain_no_model_tokens() -> None:
    """空跑檢查：在 `store.py` 的**程式碼**（非註解）寫下 `build_valuation` → 這條會紅。"""
    forbidden = ("build_valuation", "build_implied_return", "build_fundamental_model",
                 "fetch_alpha_investment_view", "build_analyst_view", "resolve_refresh",
                 "anthropic", "Anthropic", "messages.create")
    for name in SERVE_MODULES:
        code = _code_without_prose(PKG / name)
        hits = [token for token in forbidden if token in code]
        assert not hits, (name, hits)


# ---------------------------------------------------------------------------
# 證明 2：runtime 模組哨兵（擋函式內的延遲 import）
# ---------------------------------------------------------------------------

def _forbidden(module: str) -> bool:
    return any(module == f or module.startswith(f + ".") for f in FORBIDDEN_RUNTIME_MODULES)


def test_a_full_request_round_imports_no_model_module(served) -> None:
    """⚠ 先把被禁模組從 `sys.modules` 拿掉再打請求，跑完放回：夾具（物化、寫字彙、層說明）本來就會載入其中幾個，
    不拿掉的話請求再 import 它們、哨兵看不到（2026-12-10 Phase 9C 結案 R2 F1 變異檢查實測：夾具先載入 12 個，
    含 `sqlite3`、`engine_c`、`alpha.three_lines_page`——不產頁分支偷 import 卡片模組時這條照樣綠）。"""
    client, _ = served
    evicted = {m: sys.modules.pop(m) for m in [m for m in sys.modules if _forbidden(m)]}
    try:
        before = set(sys.modules)
        for path in ("/api/v1/health", "/api/v1/meta", "/api/v1/stocks",
                     "/api/v1/stocks/READY", "/api/v1/stocks/ABSTAIN", "/api/v1/stocks/PENCE",
                     "/api/v1/stocks/NOPE", f"/api/v1/stocks/{NOT_DONE}", f"/api/v1/stocks/{NO_PAGE}",
                     *STATE_ROUTES, *COMPOSED_ROUTES, "/", "/static/app.js"):
            client.get(path)
        added = set(sys.modules) - before
    finally:
        sys.modules.update(evicted)
    leaked = sorted(m for m in added if _forbidden(m))
    assert not leaked, f"request path 載入了模型／IO 模組：{leaked}"


# ---------------------------------------------------------------------------
# 證明 3：檔案系統快照（擋寫入與 cache-miss 自動重建）
# ---------------------------------------------------------------------------

#: SQLite 的暫存日誌檔——**不是 authority 內容，是 DB 引擎的草稿紙**。
#: 它們存不存在只取決於「此刻有沒有連線開著」，而連線是別支測試開的。
#:
#: ⚠ 事發（2026-09-18）：全套跑時本檔的 private 快照比對會紅，診斷出來的「變化」是
#: `engine_c/...db-wal` 與 `...db-shm` **消失**——前面某支測試的 SQLite 連線在這個視窗
#: 被 checkpoint 掉。**request path 一個字都沒寫。** 一個把 DB 草稿紙讀成「authority 被碰了」
#: 的檢查，攔下的不是它想攔的東西（L15-1：該修的是它問問題的方式）。
#:
#: ⚠ **這不會弱化守衛**：對 Engine C 的真實寫入會先落在 `-wal`，但那條路由**證明 2**
#: （runtime 模組哨兵，`sqlite3` 在 `FORBIDDEN_RUNTIME_MODULES` 裡）擋著——
#: 四種證明刻意不同源，本條放掉這個訊號不留下缺口。
_VOLATILE_SUFFIXES = ("-wal", "-shm", "-journal")


def _tree_digest(root: Path) -> str:
    parts = []
    for path in sorted(root.rglob("*")):
        if path.is_file() and not path.name.endswith(_VOLATILE_SUFFIXES):
            parts.append(f"{path.relative_to(root)}:{hashlib.sha256(path.read_bytes()).hexdigest()}")
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()


def test_tree_digest_actually_notices_a_change(tmp_path) -> None:
    """守衛的守衛：`_tree_digest` 若對任何改動都回同一個值，下面兩條就是空跑。"""
    before = _tree_digest(tmp_path)
    (tmp_path / "x.json").write_text("{}", encoding="utf-8")
    after = _tree_digest(tmp_path)
    assert after != before
    (tmp_path / "x.json").write_text('{"a":1}', encoding="utf-8")
    assert _tree_digest(tmp_path) != after


def test_requests_change_not_a_single_byte_on_disk(served) -> None:
    client, directory = served
    before = _tree_digest(directory)
    for path in ("/api/v1/stocks", "/api/v1/stocks/READY", "/api/v1/stocks/ABSTAIN", *STATE_ROUTES, *COMPOSED_ROUTES):
        assert client.get(path).status_code == 200, path
    for path in (f"/api/v1/stocks/{NOT_DONE}", f"/api/v1/stocks/{NO_PAGE}"):   # 9C 的兩種 404：照抄，不補產頁
        assert client.get(path).status_code == 404, path
    assert _tree_digest(directory) == before
    assert not (directory / f"{NOT_DONE}.json").exists() and not (directory / f"{NO_PAGE}.json").exists()


def test_cache_miss_returns_503_instead_of_rebuilding(served) -> None:
    """**cache miss 不得偷偷重建。** 沒有 artifact 就誠實說沒有，並指出重建是別條責任鏈的事。"""
    client, directory = served
    before = _tree_digest(directory)
    response = client.get("/api/v1/stocks/NEVERBUILT")
    assert response.status_code == 503
    body = response.json()["error"]
    assert body["kind"] == "artifact_unavailable"
    assert "materialize" in body["remedy"]
    # 「讀不到」與「這檔沒有研究結論」不得同形（L12）
    assert "沒有研究結論" in body["note"]
    assert _tree_digest(directory) == before
    assert not (directory / "NEVERBUILT.json").exists()


def test_stale_artifact_is_served_not_rebuilt(served, monkeypatch) -> None:
    client, directory = served
    monkeypatch.setenv("STOCKBOT_APP_MAX_AGE_HOURS", "0.0000001")
    before = _tree_digest(directory)
    body = client.get("/api/v1/stocks/READY").json()
    assert body["freshness"]["state"] == "stale"
    # ⚠ 2026-09-23（Phase 0 Step 0b.1）：`overview.future_target` 退役（那把尺）。
    # **本條要守的是「stale 照樣回內容、但不重建」**，所以改問一個仍在的鍵。
    assert body["overview"]["price"]["value"] is not None            # 照樣回內容
    assert _tree_digest(directory) == before                        # 但沒有重建


def test_private_authority_is_never_touched_by_a_request(served) -> None:
    """request path 不得碰 private ledger——連讀都不該。"""
    client, _ = served
    ledger = ROOT / "library" / "private"
    before = _tree_digest(ledger) if ledger.is_dir() else None
    client.get("/api/v1/stocks")
    after = _tree_digest(ledger) if ledger.is_dir() else None
    assert after == before


# ---------------------------------------------------------------------------
# 證明 4：socket 封殺（擋外部抓取與 DB 連線）
# ---------------------------------------------------------------------------

def test_requests_still_work_with_networking_completely_disabled(app_dir, monkeypatch) -> None:
    """封殺**對外連線**後，request 仍然完整正確——所以它從來沒有靠網路拿過任何東西。

    ⚠ 攔的是 `connect`／`create_connection` 而不是 socket 建構子：TestClient 的 event loop
    自己要用一對 loopback socket，攔建構子會攔到測試腳手架本身而不是被測物
    （L15-1：gate 攔下的必須是它想攔的東西）。連線一律 raise，涵蓋 yfinance／EDGAR／Neo4j
    bolt／任何 HTTP provider。
    """
    with TestClient(create_app(app_dir)) as client:
        client.get("/api/v1/health")          # 先讓 event loop 建好自己的 self-pipe

        def refuse(*args, **kwargs):
            raise AssertionError("request path 嘗試開對外連線——不得抓現價／共識，也不得連 Neo4j")

        monkeypatch.setattr(socket.socket, "connect", refuse)
        monkeypatch.setattr(socket, "create_connection", refuse)
        # gate 自我量測（L14：未量測的機制不得享有默認信任）——先證明封殺真的生效，
        # 否則「網路關掉還是綠的」可能只是因為根本沒關掉。
        with pytest.raises(AssertionError):
            socket.create_connection(("127.0.0.1", 9))

        body = client.get("/api/v1/stocks/READY").json()
        # ⚠ 2026-09-23（Step 0b.1）：`overview.implied_return` 退役；改問仍在的現價。
        assert body["overview"]["price"]["value"] is not None
        listing = client.get("/api/v1/stocks").json()
        assert listing["count"] == 3
        assert listing["buyer_health"]["rows"], "健康度條在斷網下讀成空——它不該靠網路"
        assert NOT_DONE in {r["ticker"] for g in listing["list"]["groups"] for r in g["rows"]}
        assert client.get(f"/api/v1/stocks/{NOT_DONE}").json()["error"]["kind"] == "not_done"
        assert client.get(f"/api/v1/stocks/{NO_PAGE}").json()["error"]["kind"] == "no_page"
        for path, kind in STATE_ROUTES.items():
            assert client.get(path).json()["kind"] == kind, path
        for path, key in COMPOSED_ROUTES.items():
            assert key in client.get(path).json(), path
        card = client.get("/api/v1/report-card").json()
        assert card["discovery_map"]["people"], "「誰在指路」在斷網下讀成空——它不該靠網路"
        assert card["absences"]["discovery_map"] is None
        assert client.get("/api/v1/stocks/NEVERBUILT").status_code == 503


# ---------------------------------------------------------------------------
# 只讀：沒有任何寫入端點
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("method", ["post", "put", "patch", "delete"])
@pytest.mark.parametrize("path", ["/api/v1/stocks", "/api/v1/stocks/READY", *STATE_ROUTES, *COMPOSED_ROUTES, "/"])
def test_no_mutation_verb_is_routed_anywhere(served, method: str, path: str) -> None:
    client, _ = served
    assert getattr(client, method)(path).status_code == 405


def test_every_api_route_is_in_meta_and_walked_by_the_four_proofs(served) -> None:
    """路由表、`/meta` 的 endpoints 清單、上面四種證明走的 `STATE_ROUTES`——三者必須一致。
    新增一個路由卻忘了加進證明，那個路由就沒被證明過是「只讀一次檔」（`/structure-readings` 曾經就是這樣）。"""
    client, _ = served
    routed = {route.path for route in client.app.routes if route.path.startswith("/api/v1/")}
    listed = {entry.split(" ", 1)[1] for entry in client.get("/api/v1/meta").json()["endpoints"]}
    assert routed == listed, {"沒列進 meta": sorted(routed - listed), "meta 多列": sorted(listed - routed)}
    fixed = {"/api/v1/health", "/api/v1/meta", "/api/v1/stocks", "/api/v1/stocks/{ticker}"}
    walked = set(STATE_ROUTES) | set(COMPOSED_ROUTES)
    assert routed - fixed == walked, sorted((routed - fixed) ^ walked)


def test_api_response_is_semantically_equal_to_the_artifact(served) -> None:
    """個股頁原文不動，另附新鮮度、相關性和候選板已物化的個人決定。"""
    client, directory = served
    body = client.get("/api/v1/stocks/READY").json()
    stored, _ = ArtifactStore(directory).read("READY")
    extra = set(body) - set(stored)
    assert extra == {"freshness", "correlation_warning", "personal_decision"}
    for key in stored:
        assert body[key] == stored[key], key

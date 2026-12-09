"""`graph_walk` 與 `watches` state artifact：照抄各自 authority 的輸出，不重新分類、不排序。

fixture 全部離線（不連 Neo4j、不讀真實 registry）：這一層的責任是「一份走圖結果 → 一份 artifact」，
綁在真實資料上只會讓測試在 DB 沒開時變成綠色的空跑（L13-2）。
⚠ 2026-09-26（Phase 2 Step 2.6）：本檔原為 `test_webapp_coverage_watches.py`；`coverage` kind 由 `graph_walk` 取代。
"""
from __future__ import annotations

from pathlib import Path

import pytest
from starlette.testclient import TestClient

from query.coverage_gaps import bucketize, split_research_gaps
from webapp.api import create_app
from webapp.contracts import STATE_KINDS, ArtifactUnavailable, validate_state_artifact
from webapp.materialize import build_graph_walk_artifact, materialize_view
from webapp.store import ArtifactStore, StateArtifactStore

from test_graph_walk import fake_coverage, run_walk
from test_webapp_materialize import fake_view

ROOT = Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------------------
# graph_walk
# ---------------------------------------------------------------------------

def fake_duplicate_buckets():
    """重複節點候選的假資料——用真實抓到的那一對（逐字是同一句話）當樣本。"""
    from query.duplicate_nodes import bucketize as dup_bucketize, pair_candidates

    quote = "our Reliant® product line offers new and refurbished non-leading edge products"
    rows = [
        {"node": "prod:reliant", "name": "Reliant", "abstraction_level": "equipment_epitaxy",
         "degree": 2, "quotes": [{"quote": quote, "locator": "10-K Business", "doc": "doc:1"}]},
        {"node": "prod:reliant_product_line", "name": "Reliant Product Line",
         "abstraction_level": "equipment_epitaxy", "degree": 3,
         "quotes": [{"quote": quote, "locator": "10-K MD&A", "doc": "doc:1"}]},
    ]
    return dup_bucketize(pair_candidates(rows), {}), len(rows)


def fake_walk_result(**overrides):
    buckets, total = fake_duplicate_buckets()
    overrides.setdefault("duplicate_buckets", buckets)
    overrides.setdefault("duplicate_node_total", total)
    return run_walk(**overrides)


def fake_graph_walk_payload(**kw):
    return build_graph_walk_artifact(fake_walk_result(), **kw)


def test_graph_walk_artifact_copies_every_type_and_adds_no_total() -> None:
    result = fake_walk_result()
    payload = fake_graph_walk_payload()
    assert [q["key"] for q in payload["questions"]] == [q["key"] for q in result["questions"]]
    assert payload["counts"] == {q["key"]: {"hit_n": q["hit_n"], "scope_n": q["scope_n"]}
                                 for q in result["questions"]}
    # 每型各自一格——artifact 上沒有任何加總欄位（plan §0 第 7 條）。
    assert not {"total", "hits_total", "nodes"} & set(payload) and not {"total"} & set(payload["counts"])
    assert payload["graph_nodes"] == result["graph_nodes"]
    assert payload["this_is_not"] == result["this_is_not"]


def _layer_stats(sole=("mat:x",), named=("mat:y",)) -> dict:
    return {"baseline": "phase4_2026_10_01", "language": "v1·narrow",
            "supply": {"frozen_n": 3, "frozen_on_graph": 3, "frozen_gone": [], "ns": {"0": 0, "1": 1, "2": 1, "3+": 1},
                       "sole_self_reported": len(sole), "sole_self_reported_nodes": list(sole), "new_nodes": []},
            "enumeration": {"layers": 3, "layers_with_suppliers": 3, "at_least_3": 1,
                            "named_by_non_supplier": len(named), "named_by_non_supplier_layers": list(named),
                            "hits": [], "at_least_3_all_held": 1, "at_least_3_all_held_layers": ["mat:y"],
                            "unresolved_origin_sources": 0},
            "sub_language": {"checked": 2, "stock_n": 2, "stock_unsupported": ["r2"], "stock_gone": [],
                             "new_n": 0, "new_supported": 0, "new_unsupported": []},
            # Phase 6 Step 6.4：`ec_quote_does_not_name_supplier` 退役，換成逐來源口徑的三個鍵
            "relay_language": "v1·base", "corroboration_withheld": {"unnamed": [], "no_name_forms": [], "relay": []},
            "ec_without_naming_quote": [], "evidence_baseline": None, "evidence_vs_baseline": None,
            "summary": "層：測試用的一行"}


def test_graph_walk_artifact_carries_layer_stats_verbatim_and_its_identity_follows_the_counters() -> None:
    """Phase 4 Step 4.4c：層計數器跟著 graph_walk artifact 走（心跳段 3 與結構表頁首讀它）；
    計數器的主要數字進 freshness identity——①②③ 變了，artifact 就算「認知變了」。"""
    result = fake_walk_result()
    payload = build_graph_walk_artifact(dict(result, layer_stats=_layer_stats()))
    assert payload["layer_stats"] == _layer_stats() and payload["schema_version"].endswith("/2")
    same = build_graph_walk_artifact(dict(result, layer_stats=dict(_layer_stats(), summary="改字")))
    moved = build_graph_walk_artifact(dict(result, layer_stats=_layer_stats(sole=())))
    assert same["freshness_identity"] == payload["freshness_identity"]          # 只改字不算
    assert moved["freshness_identity"] != payload["freshness_identity"]         # ① 少一個節點算
    # Phase 6 Step 6.4：哪條邊因為哪個理由沒升外部印證、對 6.0 基準的升降——證據標籤變了就是認知變了
    withheld = dict(_layer_stats(), corroboration_withheld={
        "unnamed": [{"edge": "co:a supplies_to mat:x", "origin": "NVIDIA", "docs": ["d"], "evidence": "needs_review"}],
        "no_name_forms": [], "relay": []})
    changed = dict(_layer_stats(), evidence_vs_baseline={
        "up": [], "down": [{"edge": "co:a supplies_to mat:x", "from": "externally_corroborated", "to": "needs_review"}],
        "same_rank": [], "new": [], "gone": []})
    for layer in (withheld, changed):
        assert build_graph_walk_artifact(dict(result, layer_stats=layer))["freshness_identity"] != \
            payload["freshness_identity"]
    assert fake_graph_walk_payload()["layer_stats"] is None                    # 純 walk() 沒算＝None，不是空的計數


def test_duplicate_hits_keep_their_verbatim_on_both_sides() -> None:
    """L18：重複節點候選的逐字是這一型存在的全部理由——artifact 不得把它壓成 id。"""
    hit = next(q for q in fake_graph_walk_payload()["questions"] if q["key"] == "duplicate_node")["hits"][0]
    assert hit["pair"] == ["prod:reliant", "prod:reliant_product_line"]
    assert hit["left"]["quotes"][0]["quote"].startswith("our Reliant")
    assert hit["right"]["quote_count"] is None or hit["right"]["quotes"]


def test_product_noise_is_counted_but_never_a_research_question() -> None:
    """🔴 桶混了兩種東西：`prod:` 是抽取副產品，不得列為研究題目（alpha-status 的判準）。"""
    q = next(q for q in fake_graph_walk_payload()["questions"] if q["key"] == "no_supplier")
    assert [h["subject"] for h in q["hits"]] == ["tech:gap", "tech:isolated"]
    assert q["extra"]["product_noise"] == ["prod:noise"]


def test_split_is_a_prefix_match_not_a_judgement() -> None:
    real, noise = split_research_gaps(bucketize(fake_coverage())["research_gap"])
    assert {r["node"] for r in real} == {"tech:gap", "tech:isolated"}
    assert {r["node"] for r in noise} == {"prod:noise"}


def test_graph_walk_scope_limit_travels_with_the_data() -> None:
    payload = fake_graph_walk_payload()
    text = " ".join(payload["this_is_not"])
    assert "圖裡既有的節點" in text and "system-decompose" in text
    assert "不是排序" in text


def test_graph_walk_identity_tracks_who_is_hit_not_the_wording() -> None:
    a = fake_graph_walk_payload()
    result = fake_walk_result()
    reworded = dict(result, questions=[dict(q, hits=[dict(h, text=h["text"] + "（改字）") for h in q["hits"]])
                                      for q in result["questions"]])
    b = build_graph_walk_artifact(reworded)
    assert b["freshness_identity"] == a["freshness_identity"]
    assert b["content_digest"] != a["content_digest"]
    c = build_graph_walk_artifact(fake_walk_result(leads={}))
    assert c["freshness_identity"] != a["freshness_identity"]


# ---------------------------------------------------------------------------
# 契約與 API（2026-12-06 Phase 9A Step 9A.3：`watches` 與 `account_scorecard` 退役）
# ---------------------------------------------------------------------------

def test_graph_walk_is_registered_and_retired_kinds_fail_closed() -> None:
    # ⚠ 這一串刻意硬編：新增或退役 state kind 就該讓這個測試紅一次。
    # 2026-12-06 Phase 9A Step 9A.3：退役 watches 與 account_scorecard（10 → 8）。
    # 2026-12-09 Phase 9C Step 9C.4：加 buyer_health（首頁健康度條；8 → 9）。
    assert STATE_KINDS == ("structure_table", "beta", "graph_walk", "positions",
                           "structure_readings", "candidates", "layer_notes", "daily", "buyer_health")
    payload = fake_graph_walk_payload()
    assert validate_state_artifact("graph_walk", payload) is payload
    with pytest.raises(ArtifactUnavailable, match="content_digest"):
        validate_state_artifact("graph_walk", dict(payload, title="改過了"))
    for retired in ("watches", "account_scorecard"):
        with pytest.raises(ArtifactUnavailable, match="未登記"):
            validate_state_artifact(retired, payload)


@pytest.fixture()
def client(tmp_path):
    ArtifactStore(tmp_path).write(materialize_view(fake_view("COHR")))
    store = StateArtifactStore(tmp_path / "state")
    store.write(fake_graph_walk_payload())
    return TestClient(create_app(tmp_path))


def test_endpoints_serve_graph_walk_and_return_404_for_retired_routes(client) -> None:
    walk = client.get("/api/v1/graph-walk").json()
    assert walk["kind"] == "graph_walk" and walk["counts"] == fake_graph_walk_payload()["counts"]
    assert walk["questions"] == fake_graph_walk_payload()["questions"]
    # 已退役路由不留別名：直接 404。
    assert client.get("/api/v1/coverage").status_code == 404
    assert client.get("/api/v1/watches").status_code == 404
    assert client.get("/api/v1/account-scorecard").status_code == 404


def test_absent_graph_walk_is_503_with_remedy(tmp_path) -> None:
    ArtifactStore(tmp_path).write(materialize_view(fake_view("COHR")))
    response = TestClient(create_app(tmp_path)).get("/api/v1/graph-walk")
    assert response.status_code == 503
    error = response.json()["error"]
    assert error["state_kind"] == "graph_walk" and "materialize --graph-walk" in error["remedy"]
    assert not (tmp_path / "state" / "graph_walk.json").exists()


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
def test_mutation_verbs_are_rejected(client, method: str) -> None:
    assert client.request(method, "/api/v1/graph-walk").status_code == 405


def test_meta_declares_graph_walk_and_omits_retired(client) -> None:
    endpoints = client.get("/api/v1/meta").json()["endpoints"]
    assert "GET /api/v1/graph-walk" in endpoints
    for retired in ("GET /api/v1/coverage", "GET /api/v1/watches", "GET /api/v1/account-scorecard"):
        assert retired not in endpoints


def test_frontend_has_the_walk_view_and_no_ranking_of_gaps() -> None:
    """2026-10-28：「在等什麼」頁併進首頁（重看日在卡片與兩週日曆、停滯與追源需處置在心跳 watch 那一行）；
    watches artifact 與 `/api/v1/watches` 照留（上面兩條測試）。
    同日（第三步）「走圖」頁併進「圖」頁：研究缺口逐處印在「還沒讀的地方」、圖的整理工作只印件數；
    graph_walk artifact 與 `/api/v1/graph-walk` 照留（`/api/v1/graph` 在請求時讀它）。"""
    source = (ROOT / "webapp" / "static" / "app.js").read_text(encoding="utf-8")
    assert "function renderGraph(" in source and "function graphHoles" in source
    assert "function renderGraphWalk" not in source and "function renderWatches" not in source
    assert "function renderCoverage" not in source
    for token in (".sort(", "優先度", "最重要", "建議先做"):
        assert token not in source, token
    html = (ROOT / "webapp" / "static" / "index.html").read_text(encoding="utf-8")
    assert 'href="#/graph"' in html
    assert 'href="#/graph-walk"' not in html and 'href="#/watches"' not in html
    assert 'href="#/coverage"' not in html

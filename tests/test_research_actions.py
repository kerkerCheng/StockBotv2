"""Durable Research Action lifecycle, privacy, and report-routing proofs."""

from __future__ import annotations

import copy
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from intake import application
from intake import provenance as intake
from intake import actions as research_actions


BASIS = "Official public filing retained for private research"


def _extraction(
    doc_id: str = "action_doc", *, permission: str = "repo_full", title: str = "Test doc"
) -> dict:
    return {
        "schema_version": "0.1",
        "source_doc": {
            "doc_id": doc_id,
            "title": title,
            "source_type": "filing",
            "evidence_tier": 1,
            "origin_entity": "Test Issuer",
            "storage_permission": permission,
            "permission_basis": BASIS,
            "url": "https://example.com/report",
        },
        "sources": [],
        "nodes": [],
        "edges": [],
        "claims": [],
    }


def _report(marker: str = "ordinary") -> dict:
    return {
        "title": f"Research title {marker}",
        "why_now": f"Why now {marker}",
        "findings": f"Findings {marker}",
        "search_summary": f"Search summary {marker}",
        "l8_notes": f"L8 notes {marker}",
        "counterevidence_and_gaps": f"Counterevidence {marker}",
    }


def _normalized_document(
    doc_id: str = "action_doc",
    *,
    permission: str = "repo_full",
    raw_text: str | None = None,
) -> dict:
    extraction = _extraction(doc_id, permission=permission)
    return {
        "doc_id": doc_id,
        "extraction": extraction,
        "raw_payload": {"raw_text": raw_text} if raw_text is not None else {},
        "storage_permission": permission,
        "permission_basis": BASIS,
        "validation_warnings": [],
    }


def _payload(*documents: dict, marker: str = "ordinary") -> dict:
    return {
        "schema_version": research_actions.ACTION_PAYLOAD_SCHEMA,
        "action_slug": "test-action",
        "report": _report(marker),
        "documents": list(documents or [_normalized_document()]),
    }


def _request_json() -> str:
    document = _normalized_document()
    return json.dumps(
        {
            "schema_version": research_actions.ACTION_PAYLOAD_SCHEMA,
            "action_slug": "test-action",
            "report": _report(),
            # prepare 與 sync 對 focus 用同一個判定（2026-10-08，failure log #3）：沒宣告的 draft 在 prepare 就被擋
            "focus_company_id": "co:axt",
            "documents": [
                {
                    "extraction_json": json.dumps(document["extraction"]),
                    "storage_permission": "repo_full",
                    "permission_basis": BASIS,
                    "raw_text": "licensed raw",
                }
            ],
        }
    )


def _request_for_docs(*doc_ids: str) -> str:
    documents = []
    for doc_id in doc_ids:
        extraction = _extraction(doc_id)
        documents.append(
            {
                "extraction_json": json.dumps(extraction),
                "storage_permission": "repo_full",
                "permission_basis": BASIS,
                "raw_text": f"licensed raw for {doc_id}",
            }
        )
    return json.dumps(
        {
            "schema_version": research_actions.ACTION_PAYLOAD_SCHEMA,
            "action_slug": "multi-doc-action",
            "report": _report(),
            "focus_company_id": "co:axt",
            "documents": documents,
        }
    )


def _durable_fake_loader(calls: list[str], *, fail_once: set[str] | None = None):
    failed: set[str] = set()

    def load(
        extraction_json: str,
        storage_permission: str,
        permission_basis: str,
        *,
        root: Path,
        **raw_payload,
    ) -> dict:
        extraction = json.loads(extraction_json)
        doc_id = extraction["source_doc"]["doc_id"]
        calls.append(doc_id)
        if fail_once and doc_id in fail_once and doc_id not in failed:
            failed.add(doc_id)
            return {
                "status": "pending_graph",
                "doc_id": doc_id,
                "error": "simulated graph outage",
                "resolved_paths": [],
                "finalize_eligible": False,
            }
        provenance = intake.publish_provenance(
            doc_id, extraction, raw_payload, root=root
        )
        intake.mark_graph_complete(doc_id, extraction, root=root)
        return {
            "status": "loaded_or_already_complete",
            "doc_id": doc_id,
            "resolved_paths": provenance["paths"],
            "open_conflict_ids": [],
            "stale_resolution_ids": [],
            "finalize_eligible": provenance["finalize_eligible"],
            "extraction_sha256": intake.canonical_extraction_hash(extraction),
            "counts": {"nodes": 0, "edges": 0, "claims": 0},
            "warnings": [],
        }

    return load


def test_request_contract_is_strict_and_digest_is_canonical() -> None:
    parsed = research_actions.parse_action_request(_request_json())
    assert parsed["action_slug"] == "test-action"

    bad = json.loads(_request_json())
    bad["report"]["typo"] = "must not disappear"
    with pytest.raises(ValueError, match="unknown"):
        research_actions.parse_action_request(json.dumps(bad))

    left = _payload(_normalized_document())
    right = json.loads(json.dumps(left))
    right = {key: right[key] for key in reversed(list(right))}
    assert research_actions.canonical_action_digest(
        left
    ) == research_actions.canonical_action_digest(right)
    right["report"]["findings"] = "changed"
    assert research_actions.canonical_action_digest(
        left
    ) != research_actions.canonical_action_digest(right)


def test_create_exact_status_and_list_have_distinct_disclosure_levels(
    tmp_path: Path,
) -> None:
    raw_secret = "RAW_SENTINEL_MUST_NOT_RETURN"
    report_marker = "REPORT_SENTINEL_EXPECTED_ONLY_BY_ID"
    payload = _payload(_normalized_document(raw_text=raw_secret))
    payload["report"]["findings"] = report_marker
    record = research_actions.create_action(
        payload,
        root=tmp_path,
    )

    exact = research_actions.action_status(record["action_id"], root=tmp_path)
    listing = research_actions.list_action_statuses(root=tmp_path)
    exact_json = json.dumps(exact, ensure_ascii=False)
    list_json = json.dumps(listing, ensure_ascii=False)

    assert exact["state"] == "ready"
    assert exact["age_seconds"] >= 0
    assert report_marker in exact["review_packet"]
    assert raw_secret not in exact_json
    assert report_marker not in list_json
    assert "extraction" not in list_json
    assert listing["actions"][0]["digest_prefix"] == record["action_digest"][:12]
    assert listing["actions"][0]["age_seconds"] >= 0


def test_expired_ready_payload_compacts_on_later_prepare_not_status(
    tmp_path: Path,
) -> None:
    started = datetime(2026, 7, 1, tzinfo=timezone.utc)
    first = research_actions.create_action(_payload(), root=tmp_path, now=started)
    expired_at = started + research_actions.READY_TTL + timedelta(seconds=1)

    status = research_actions.action_status(
        first["action_id"], root=tmp_path, now=expired_at
    )
    assert status["state"] == "expired"
    assert research_actions.read_action(first["action_id"], root=tmp_path)["payload"]

    research_actions.create_action(
        _payload(_normalized_document("second_doc")),
        root=tmp_path,
        now=expired_at,
    )
    compacted = research_actions.read_action(first["action_id"], root=tmp_path)
    assert compacted["state"] == "expired"
    assert compacted["payload"] is None
    assert compacted["review"] == {"title": "Research title ordinary"}


def test_explicit_cleanup_compacts_expired_ready_payload(tmp_path: Path) -> None:
    started = datetime(2026, 7, 1, tzinfo=timezone.utc)
    record = research_actions.create_action(_payload(), root=tmp_path, now=started)

    result = research_actions.cleanup_expired_actions(
        root=tmp_path,
        now=started + research_actions.READY_TTL + timedelta(seconds=1),
    )

    assert result == {"status": "ok", "compacted_count": 1}
    stored = research_actions.read_action(record["action_id"], root=tmp_path)
    assert stored["state"] == "expired"
    assert stored["payload"] is None


def test_active_action_quota_fails_without_partial_publication(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(research_actions, "MAX_NONTERMINAL_ACTIONS", 1)
    research_actions.create_action(_payload(), root=tmp_path)

    with pytest.raises(ValueError, match="staging is full"):
        research_actions.create_action(
            _payload(_normalized_document("second_doc")), root=tmp_path
        )
    assert len(list(research_actions.iter_actions(root=tmp_path))) == 1


def test_live_action_lock_rejects_concurrency_and_stale_lock_is_reclaimed(
    tmp_path: Path,
) -> None:
    record = research_actions.create_action(_payload(), root=tmp_path)
    with research_actions.action_lock(record["action_id"], root=tmp_path):
        with pytest.raises(research_actions.ActionBusyError):
            with research_actions.action_lock(record["action_id"], root=tmp_path):
                pass

    stale = datetime.now(timezone.utc) - research_actions.LOCK_TTL - timedelta(seconds=1)
    lock_path = (
        tmp_path
        / "library"
        / "private"
        / "research_actions"
        / "locks"
        / f"{record['action_id']}.lock"
    )
    lock_path.write_text(
        json.dumps({"token": "stale", "acquired_at": stale.isoformat()}),
        encoding="utf-8",
    )
    with research_actions.action_lock(record["action_id"], root=tmp_path):
        assert lock_path.exists()
    assert not lock_path.exists()


def _mark_documents_complete(record: dict) -> dict:
    for index, execution in enumerate(record["execution"]["documents"]):
        doc = record["document_manifest"][index]
        execution["status"] = "complete"
        execution["result"] = {
            "status": "loaded_or_already_complete",
            "doc_id": doc["doc_id"],
            "resolved_paths": (
                []
                if doc["storage_permission"] == "local_only"
                else [f"extractions/{doc['doc_id']}.json"]
            ),
            "open_conflict_ids": [],
        }
    record["state"] = "partial"
    return record


def test_mixed_report_keeps_full_prose_private_and_stub_server_only(
    tmp_path: Path,
) -> None:
    marker = "PRIVATE_REPORT_SENTINEL"
    record = research_actions.create_action(
        _payload(
            _normalized_document("public_doc"),
            _normalized_document("private_doc", permission="local_only"),
            marker=marker,
        ),
        root=tmp_path,
    )
    record = _mark_documents_complete(record)

    report = research_actions.publish_action_reports(record, root=tmp_path)
    public_text = (tmp_path / report["public_path"]).read_text(encoding="utf-8")
    private_text = (tmp_path / report["private_path"]).read_text(encoding="utf-8")

    assert marker not in public_text
    assert "private_doc" not in public_text
    assert "public_doc" in public_text
    assert marker in private_text
    assert "private_doc" in private_text
    assert "Server-verified apply receipt" in private_text
    assert "- State: `partial`" not in private_text
    assert "## 下一步" not in private_text


@pytest.mark.parametrize(
    ("permissions", "expect_public", "expect_private"),
    [
        (("repo_full",), True, False),
        (("local_only",), False, True),
        (("repo_full", "local_only"), True, True),
    ],
)
def test_report_routing_by_strictest_permission(
    tmp_path: Path,
    permissions: tuple[str, ...],
    expect_public: bool,
    expect_private: bool,
) -> None:
    documents = [
        _normalized_document(f"doc_{index}", permission=permission)
        for index, permission in enumerate(permissions)
    ]
    record = _mark_documents_complete(
        research_actions.create_action(_payload(*documents), root=tmp_path)
    )
    report = research_actions.publish_action_reports(record, root=tmp_path)
    assert bool(report["public_path"]) is expect_public
    assert bool(report["private_path"]) is expect_private


def test_applied_compaction_keeps_review_and_receipts_but_drops_source_bodies(
    tmp_path: Path,
) -> None:
    record = research_actions.create_action(
        _payload(_normalized_document(raw_text="private duplicate")), root=tmp_path
    )
    record = _mark_documents_complete(record)
    record["execution"]["report"] = research_actions.publish_action_reports(
        record, root=tmp_path
    )
    record["state"] = "applied"

    compacted = research_actions.compact_applied_payload(copy.deepcopy(record))
    assert compacted["payload"] is None
    assert compacted["review"] == _report()
    assert compacted["execution"]["documents"][0]["result"]["doc_id"] == "action_doc"


def test_completed_local_only_action_does_not_remain_in_actionable_list(
    tmp_path: Path,
) -> None:
    record = research_actions.create_action(
        _payload(_normalized_document(permission="local_only")), root=tmp_path
    )
    record = _mark_documents_complete(record)
    record["execution"]["report"] = research_actions.publish_action_reports(
        record, root=tmp_path
    )
    record["state"] = "applied"
    record["git"]["status"] = "not_required"
    record = research_actions.compact_applied_payload(record)
    research_actions.save_action(record, root=tmp_path)

    listing = research_actions.list_action_statuses(root=tmp_path)
    exact = research_actions.action_status(record["action_id"], root=tmp_path)

    assert listing["actions"] == []
    assert exact["next_action"].startswith("No action required")


def test_unknown_record_major_fails_closed(tmp_path: Path) -> None:
    record = research_actions.create_action(_payload(), root=tmp_path)
    path = (
        tmp_path
        / "library"
        / "private"
        / "research_actions"
        / f"{record['action_id']}.json"
    )
    stored = json.loads(path.read_text(encoding="utf-8"))
    stored["schema_version"] = "research-action-record/v2"
    path.write_text(json.dumps(stored), encoding="utf-8")

    with pytest.raises(ValueError, match="unsupported"):
        research_actions.read_action(record["action_id"], root=tmp_path)


def test_malformed_same_version_record_fails_closed(tmp_path: Path) -> None:
    record = research_actions.create_action(_payload(), root=tmp_path)
    path = (
        tmp_path
        / "library"
        / "private"
        / "research_actions"
        / f"{record['action_id']}.json"
    )
    stored = json.loads(path.read_text(encoding="utf-8"))
    del stored["execution"]["documents"]
    path.write_text(json.dumps(stored), encoding="utf-8")

    with pytest.raises(ValueError, match="execution document"):
        research_actions.read_action(record["action_id"], root=tmp_path)


class _ReadOnlyGraph:
    """假 driver：只准開 READ session、只准跑唯讀 Cypher；記下每一條查詢（Phase 6 Step 6.2d 的契約）。"""

    _WRITE_WORDS = ("MERGE", "CREATE", "SET ", "DELETE", "REMOVE", "DETACH")

    def __init__(self, nodes: dict | None = None) -> None:
        self.modes: list = []
        self.queries: list[str] = []
        self.nodes = nodes or {}

    def session(self, *, default_access_mode=None):
        self.modes.append(default_access_mode)
        return self

    def __enter__(self):
        return self

    def __exit__(self, *_exc) -> None:
        return None

    def run(self, query: str, **params):
        upper = query.upper()
        assert not any(word in upper for word in self._WRITE_WORDS), f"prepare 跑了寫入的 Cypher：{query}"
        self.queries.append(query)
        if "n.id IN $ids" in query:
            return _Result(dict(self.nodes[i], id=i) for i in params.get("ids") or () if i in self.nodes)
        return _Result()

    def execute_read(self, work):
        """唯讀 transaction（證據等級預告在同一個 transaction 裡讀 assertion、逐字連結、Source 逐字；Phase 6 Step 6.4）。"""
        self.modes.append("execute_read")
        return work(self)

    def close(self) -> None:
        return None


class _Result(list):
    """neo4j Result 的最小形狀：可迭代、`.data()` 回 list。"""

    def data(self):
        return list(self)


def test_prepare_reads_the_graph_read_only_and_never_publishes(
    tmp_path: Path, monkeypatch
) -> None:
    """prepare 不寫圖、不 publish；**可以**開唯讀 session 核對入圖副作用（Phase 6 Step 6.2d）。

    ⚠ 2026-10-03 之前這條是 `…_without_graph_or_publication`：`_driver` 被換成「一開就 AssertionError」，守的是
    「prepare 不碰圖」。6.2d 起 prepare 要以唯讀 session 比對節點與 SourceDoc 的現值——守的東西收窄成「只讀、只用
    READ session、不跑任何寫入 Cypher、不 publish」，由下面的假 driver 逐條斷言。"""
    import neo4j

    graph = _ReadOnlyGraph()
    monkeypatch.setattr(application, "_driver", lambda: graph)
    monkeypatch.setattr(
        application,
        "publish_provenance",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("prepare must not publish provenance")
        ),
    )

    prepared = application._prepare_research_action_impl(
        _request_for_docs("first_doc", "second_doc"), root=tmp_path
    )

    assert prepared["status"] == "ready"
    assert prepared["document_count"] == 2
    assert prepared["action_id"] in prepared["review_packet"]
    assert not (tmp_path / "extractions").exists()
    assert not (tmp_path / "library" / "raw").exists()
    # 副作用核對開的是 READ session（同 URL 多段檢查另開 session、本來就只跑 MATCH——兩者的 Cypher 都由假 driver
    # 逐條擋寫入字眼）；任何一條寫入 Cypher 都會在 `_ReadOnlyGraph.run` 當場 AssertionError
    assert neo4j.READ_ACCESS in graph.modes, "副作用核對要開 READ session"
    assert any("n.id IN $ids" in q for q in graph.queries), "唯讀核對真的跑了"
    record = research_actions.read_action(prepared["action_id"], root=tmp_path)
    assert [d["status"] for d in record["merge_side_effect_check"]["documents"]] == ["checked", "checked"]
    assert "入圖副作用" in prepared["review_packet"]
    # Phase 6 Step 6.4：同一個 READ session 的唯讀 transaction 裡算「入圖後證據等級會變的邊」（夾具文件沒有邊：
    # 核對了、一條都不變——與「沒核對」不同形；有變動的情況由 tests/test_merge_side_effects.py 守）
    evidence = record["merge_side_effect_check"]["evidence"]
    assert evidence == {"status": "checked", "changes": []}
    assert "execute_read" in graph.modes and any("QUOTES" in q for q in graph.queries)
    assert "入圖後沒有任何一條邊的證據等級會變" in prepared["review_packet"]


def test_prepare_says_side_effects_are_unknown_when_the_graph_is_unreachable(
    tmp_path: Path, monkeypatch
) -> None:
    """讀不到圖：prepare 照樣成功，但每份都記 `upstream_unavailable`、packet 印「副作用無法核對」——不是「無副作用」（L13）。"""

    def _down():
        raise OSError("connection refused")

    monkeypatch.setattr(application, "_driver", _down)
    prepared = application._prepare_research_action_impl(_request_for_docs("first_doc"), root=tmp_path)
    assert prepared["status"] == "ready"
    record = research_actions.read_action(prepared["action_id"], root=tmp_path)
    assert [d["status"] for d in record["merge_side_effect_check"]["documents"]] == ["upstream_unavailable"]
    assert "副作用無法核對" in prepared["review_packet"]
    assert "不會改到圖上任何既有" not in prepared["review_packet"]
    # 證據等級預告同一條缺席路：讀不到不是「不會變」（Phase 6 Step 6.4）
    assert record["merge_side_effect_check"]["evidence"]["status"] == "upstream_unavailable"
    assert "證據等級預告無法核對" in prepared["review_packet"] and "沒有任何一條邊的證據等級會變" not in \
        prepared["review_packet"]


def test_prepare_prints_which_existing_values_the_load_would_overwrite(
    tmp_path: Path, monkeypatch
) -> None:
    """圖上已有的節點，本包的宣告會直接 SET 它的 type／abstraction_level／role——packet 要逐欄印出來（Phase 4 #32）。"""
    request = json.loads(_request_for_docs("first_doc"))
    extraction = json.loads(request["documents"][0]["extraction_json"])
    sid = f"{extraction['source_doc']['doc_id']}_s1"
    extraction["sources"] = [{"id": sid, "locator": "p1", "quote": "Test layer is a material."}]
    node = {"id": "mat:test_layer", "type": "Material", "name": "Test layer", "abstraction_level": "materials_substrate",
            "confidence": 0.9, "source_ids": [sid]}
    extraction["nodes"] = [node]
    request["documents"][0]["extraction_json"] = json.dumps(extraction)
    graph = _ReadOnlyGraph(nodes={node["id"]: {
        "type": node["type"], "name": node["name"], "abstraction_level": "a_different_level",
        "role": node.get("role"), "aliases": ["Kept Alias"], "attrs": "{}", "confidence": 0.99}})
    monkeypatch.setattr(application, "_driver", lambda: graph)
    prepared = application._prepare_research_action_impl(json.dumps(request), root=tmp_path)
    assert prepared["status"] == "ready"
    packet = prepared["review_packet"]
    assert f"節點 `{node['id']}` 的 `abstraction_level` 會被覆寫：'a_different_level'" in packet


def test_dry_run_prints_the_same_side_effects_but_writes_nothing_and_mints_nothing(
    tmp_path: Path, monkeypatch
) -> None:
    """failure log #3 修後殘留（2026-10-16 [768][769][770]）：副作用要在 prepare 之前就看得到。乾跑跑同一串檢查、印和 packet
    同一個函式組的「入圖副作用」，但不寫 staging、不配 action id——sync 掃不到它，所以不會為它鑄號。"""
    request = json.loads(_request_for_docs("first_doc"))
    extraction = json.loads(request["documents"][0]["extraction_json"])
    sid = f"{extraction['source_doc']['doc_id']}_s1"
    extraction["sources"] = [{"id": sid, "locator": "p1", "quote": "Test layer is a material."}]
    node = {"id": "mat:test_layer", "type": "Material", "name": "Test layer", "abstraction_level": "materials_substrate",
            "confidence": 0.9, "source_ids": [sid]}
    extraction["nodes"] = [node]
    request["documents"][0]["extraction_json"] = json.dumps(extraction)
    graph = _ReadOnlyGraph(nodes={node["id"]: {
        "type": node["type"], "name": node["name"], "abstraction_level": "a_different_level",
        "role": node.get("role"), "aliases": [], "attrs": "{}", "confidence": 0.9}})
    monkeypatch.setattr(application, "_driver", lambda: graph)

    dry = application._prepare_research_action_impl(json.dumps(request), root=tmp_path, dry_run=True)
    assert dry["status"] == "dry_run"
    assert "action_id" not in dry and dry["would_deduplicate_to"] is None
    overwrite = f"節點 `{node['id']}` 的 `abstraction_level` 會被覆寫：'a_different_level'"
    assert overwrite in dry["side_effects"]
    assert list(research_actions.iter_actions(root=tmp_path)) == [], "乾跑寫了 staging"
    assert not (tmp_path / "extractions").exists() and not (tmp_path / "library" / "raw").exists()

    # 正式 prepare 的 packet 印的是同一段字（同一個 owner），digest 也相同
    real = application._prepare_research_action_impl(json.dumps(request), root=tmp_path)
    assert real["status"] == "ready" and real["action_digest"] == dry["action_digest"]
    assert dry["side_effects"] in real["review_packet"]
    # 之後再乾跑同一份：指得出會被去重到哪一筆（不會多鑄一號）
    again = application._prepare_research_action_impl(json.dumps(request), root=tmp_path, dry_run=True)
    assert again["would_deduplicate_to"] == real["action_id"]
    assert len(list(research_actions.iter_actions(root=tmp_path))) == 1


def test_dry_run_still_rejects_what_prepare_would_reject(tmp_path: Path, monkeypatch) -> None:
    """乾跑不是放寬：正式 prepare 會擋的（這裡是第二份文件不合法），乾跑一樣擋、一樣不寫。"""
    monkeypatch.setattr(application, "_driver", lambda: _ReadOnlyGraph())
    request = json.loads(_request_for_docs("first_doc", "second_doc"))
    request["documents"][1]["extraction_json"] = "{not json"
    dry = application._prepare_research_action_impl(json.dumps(request), root=tmp_path, dry_run=True)
    assert dry["status"] == "rejected"
    assert list(research_actions.iter_actions(root=tmp_path)) == []


def test_prepare_rejects_whole_action_when_later_document_is_invalid(
    tmp_path: Path,
) -> None:
    request = json.loads(_request_for_docs("first_doc", "second_doc"))
    broken = json.loads(request["documents"][1]["extraction_json"])
    broken["source_doc"]["doc_id"] = "../escape"
    request["documents"][1]["extraction_json"] = json.dumps(broken)

    result = application._prepare_research_action_impl(
        json.dumps(request), root=tmp_path
    )

    assert result["status"] == "rejected"
    assert result["document_index"] == 1
    assert list(research_actions.iter_actions(root=tmp_path)) == []


@pytest.mark.usefixtures("isolated_graph_writer")
def test_apply_partial_retry_skips_completed_document_and_compacts_payload(
    tmp_path: Path,
) -> None:
    prepared = application._prepare_research_action_impl(
        _request_for_docs("first_doc", "second_doc"), root=tmp_path
    )
    calls: list[str] = []
    loader = _durable_fake_loader(calls, fail_once={"second_doc"})

    partial = application._apply_research_action_impl(
        prepared["action_id"],
        prepared["action_digest"],
        root=tmp_path,
        load_document=loader,
    )
    applied = application._apply_research_action_impl(
        prepared["action_id"],
        prepared["action_digest"],
        root=tmp_path,
        load_document=loader,
    )

    assert partial["status"] == "partial"
    assert partial["completed_document_count"] == 1
    assert applied["status"] == "applied"
    assert calls == ["first_doc", "second_doc", "second_doc"]
    stored = research_actions.read_action(prepared["action_id"], root=tmp_path)
    assert stored["state"] == "applied"
    assert stored["payload"] is None
    assert stored["git"]["status"] == "pending"
    assert len(stored["git"]["eligible_paths"]) == 5
    assert (
        research_actions.action_status(prepared["action_id"], root=tmp_path)[
            "review_packet"
        ]
        == prepared["review_packet"]
    )


@pytest.mark.usefixtures("isolated_graph_writer")
def test_apply_digest_mismatch_and_replay_do_not_reload(
    tmp_path: Path,
) -> None:
    prepared = application._prepare_research_action_impl(
        _request_for_docs("single_doc"), root=tmp_path
    )
    calls: list[str] = []
    loader = _durable_fake_loader(calls)

    mismatch = application._apply_research_action_impl(
        prepared["action_id"], "0" * 64, root=tmp_path, load_document=loader
    )
    applied = application._apply_research_action_impl(
        prepared["action_id"],
        prepared["action_digest"],
        root=tmp_path,
        load_document=loader,
    )
    replay = application._apply_research_action_impl(
        prepared["action_id"],
        prepared["action_digest"],
        root=tmp_path,
        load_document=lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("replay must not reload")
        ),
    )

    assert mismatch["status"] == "rejected"
    assert calls == ["single_doc"]
    assert applied["status"] == "applied"
    assert replay["status"] == "applied"
    assert replay["replayed"] is True


@pytest.mark.usefixtures("isolated_graph_writer")
def test_report_failure_retry_only_publishes_missing_report(
    tmp_path: Path, monkeypatch
) -> None:
    prepared = application._prepare_research_action_impl(
        _request_for_docs("report_doc"), root=tmp_path
    )
    calls: list[str] = []
    loader = _durable_fake_loader(calls)
    real_publish = research_actions.publish_action_reports
    attempts = 0

    def fail_once(record, *, root):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise OSError("simulated report disk failure")
        return real_publish(record, root=root)

    monkeypatch.setattr(research_actions, "publish_action_reports", fail_once)
    partial = application._apply_research_action_impl(
        prepared["action_id"],
        prepared["action_digest"],
        root=tmp_path,
        load_document=loader,
    )
    applied = application._apply_research_action_impl(
        prepared["action_id"],
        prepared["action_digest"],
        root=tmp_path,
        load_document=loader,
    )

    assert partial["status"] == "partial"
    assert partial["error"]["code"] == "report_publish_failed"
    assert applied["status"] == "applied"
    assert calls == ["report_doc"]
    assert attempts == 2


@pytest.mark.usefixtures("isolated_graph_writer")
def test_unexpected_apply_exception_returns_redacted_recovery_envelope(
    tmp_path: Path, monkeypatch
) -> None:
    prepared = application._prepare_research_action_impl(
        _request_for_docs("unexpected_doc"), root=tmp_path
    )
    loader = _durable_fake_loader([])

    def explode(*_args, **_kwargs):
        raise AssertionError("SENSITIVE_CLIENT_PROSE")

    monkeypatch.setattr(research_actions, "publish_action_reports", explode)
    result = application._apply_research_action_impl(
        prepared["action_id"],
        prepared["action_digest"],
        root=tmp_path,
        load_document=loader,
    )

    assert result["status"] == "partial"
    assert result["error"] == {
        "code": "action_apply_internal",
        "message": "AssertionError",
    }
    assert "SENSITIVE_CLIENT_PROSE" not in json.dumps(result)


@pytest.mark.usefixtures("isolated_graph_writer")
def test_tampered_prepared_payload_fails_before_loader(tmp_path: Path) -> None:
    prepared = application._prepare_research_action_impl(
        _request_for_docs("tamper_doc"), root=tmp_path
    )
    path = (
        tmp_path
        / "library"
        / "private"
        / "research_actions"
        / f"{prepared['action_id']}.json"
    )
    record = json.loads(path.read_text(encoding="utf-8"))
    record["payload"]["report"]["findings"] = "silently changed"
    path.write_text(json.dumps(record), encoding="utf-8")

    result = application._apply_research_action_impl(
        prepared["action_id"],
        prepared["action_digest"],
        root=tmp_path,
        load_document=lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("tampered payload must not load")
        ),
    )

    assert result["status"] == "rejected"
    assert "integrity" in result["error"]

def test_drain_prepares_but_cannot_stamp_or_apply(tmp_path, monkeypatch):
    from engine_b import writer_lock as wl

    monkeypatch.setenv(wl.OWNER_ENV, wl.DRAIN_OWNER)
    packet = research_actions.create_action(_payload(), root=tmp_path)
    packet["execution"]["approval"] = {"pq2_n": 1, "digest": packet["action_digest"]}
    with pytest.raises(wl.WriterOwnerRefused):
        research_actions.save_action(packet, root=tmp_path)
    stored = research_actions.read_action(packet["action_id"], root=tmp_path)
    assert not stored["execution"].get("approval") and stored["state"] == "ready"


def test_drain_compacts_expired_approved_packet_without_changing_stamp(tmp_path, monkeypatch):
    from engine_b import writer_lock as wl

    started = datetime(2026, 7, 1, tzinfo=timezone.utc)
    packet = research_actions.create_action(_payload(), root=tmp_path, now=started)
    stamp = {"pq2_n": 1, "digest": packet["action_digest"]}
    packet["execution"]["approval"] = stamp
    research_actions.save_action(packet, root=tmp_path, now=started)
    monkeypatch.setenv(wl.OWNER_ENV, wl.DRAIN_OWNER)
    research_actions.create_action(_payload(_normalized_document("second_doc")), root=tmp_path,
                                   now=started + research_actions.READY_TTL + timedelta(seconds=1))
    stored = research_actions.read_action(packet["action_id"], root=tmp_path)
    assert stored["state"] == "expired" and stored["execution"]["approval"] == stamp

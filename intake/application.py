"""Research Action 與圖寫入的 **application service**。

## 為什麼它是獨立的 application service

這一整組（prepare／apply／finalize／load extraction、圖寫入就緒檢查、provenance 驗證）
是 domain 與 application 邏輯。歷史上第一個入口是遠端 adapter，它們因此住在 transport
package 裡（2026-09-03 抽出；遠端 adapter 於 2026-09-25 退役刪除，本機 session 直接呼叫本模組）。

## 保留的 domain semantics（**不因入口改變而丟掉**）

bounded research mutation｜provenance（storage_permission／canonical hash）｜
immutable review packet｜**content digest ＝ identity**（stale／tampered payload 在
graph mutation 前拒絕）｜**explicit approval before graph mutation**（四個人工 gate 之一）｜
idempotent apply ＋ 逐文件 checkpoint ＋ filesystem-first｜Research Action state machine。

## 降級為 transport 的（**不得升格為 domain invariant**）

remote provider session｜action quota／30 天過期／5 MiB 上限｜
mobile two-call workflow｜遠端 Git 限制。它們是 ops 限制，不是 domain 規則。
"""
from __future__ import annotations
import copy
import json
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
try:
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
except ImportError:
    pass
import neo4j
from query.graph_context import build_context
from loader.validate import validate as validate_extraction
from loader.load_to_neo4j import (
    DuplicateUrlError,
    check_duplicate_url,
    edge_key,
    evidence_id,
    load as load_to_graph,
)
from loader.edge_resolution import project_edge_keys
from intake.provenance import (
    MAX_EXTRACTION_CHARS,
    ROOT as INTAKE_ROOT,
    canonical_extraction_hash,
    inspect_provenance,
    mark_graph_complete,
    publish_provenance,
    sanitize_source_url,
    validate_doc_id,
    verify_graph_complete,
)
from intake import actions as research_actions

sys.path.insert(0, str(ROOT))

URI = os.environ.get("NEO4J_URI", "bolt://localhost:7687")

USER = os.environ.get("NEO4J_ROUTINE_USER")

PASSWORD = os.environ.get("NEO4J_ROUTINE_PASSWORD")

GRAPH_SCHEMA_VERSION = "2026-07-16-u3b"

def _driver() -> neo4j.Driver:
    from engine_b.writer_lock import require_primary
    require_primary()
    return neo4j.GraphDatabase.driver(URI, auth=(USER, PASSWORD))

def _check_graph_write_readiness(driver) -> None:
    """Fail closed before graph writes when migration/materialization is incomplete."""

    with driver.session(default_access_mode=neo4j.READ_ACCESS) as session:
        state = session.run(
            """
            OPTIONAL MATCH (state:GraphSchemaState {id: 'stockbotv2'})
            RETURN state.version AS version
            """
        ).single()
        unprojected = session.run(
            """
            MATCH ()-[r]->()
            WHERE r.edge_key IS NOT NULL AND r.projected_at IS NULL
            RETURN count(r) AS count
            """
        ).single()["count"]
        legacy = session.run(
            """
            MATCH ()-[r]->()
            WHERE NOT type(r) IN ['CITES', 'ABOUT', 'QUOTES', 'FROM_DOC']
              AND r.edge_key IS NULL
            RETURN count(r) AS count
            """
        ).single()["count"]
        orphaned = session.run(
            """
            MATCH (e)
            WHERE (e:EdgeAssertion OR e:Claim) AND NOT (e)-[:CITES]->(:SourceDoc)
            RETURN count(e) AS count
            """
        ).single()["count"]
    version = state["version"] if state else None
    if version != GRAPH_SCHEMA_VERSION:
        raise RuntimeError(
            f"graph schema is not ready: expected {GRAPH_SCHEMA_VERSION}, got {version!r}"
        )
    # ⚠⚠ `QUOTES`／`FROM_DOC` 於 2026-09-20 加入排除清單——**它們是逐字層的走訪關係，
    # 不是 canonical knowledge edge，本來就沒有 `edge_key` 的概念**（與 `CITES`／`ABOUT` 同性質：
    # `(Source)-[:FROM_DOC]->(SourceDoc)`、`(n)-[:QUOTES]->(Source)`，見 loader/load_to_neo4j.py）。
    #
    # 事發：V1（逐字入圖，2026-09-18）把 1,105 段逐字載進圖，產生 QUOTES 2,968 ＋ FROM_DOC 1,058
    # ＝ **4,026 筆被誤判成 legacy**，於是這個 gate 對**所有** RA 一律回
    # `partial: graph reconciliation is incomplete`——**入圖閘門從那天起全面卡死**。
    # 2026-09-20 執行 pq2 [570] 時才撞到：它是 09-12 prepare 的，V1 之後沒有人 apply 過 RA，
    # 所以中間兩天沒有任何東西會叫。與 2026-09-04 的 `legacy=1` 是同一個閘門、不同的成因
    # （那次是重複節點，見 loader/migrate_entity_dedup_20260904.py）。
    #
    # ⚠ 這不是放寬 gate：`unprojected`（有 edge_key 卻沒投影）與 `orphaned_evidence` 一字未動，
    # legacy 仍然會抓真正未投影的 canonical 關係。改的是**分類錯誤**——把逐字層關係算成
    # 未投影的知識邊。
    if unprojected or legacy or orphaned:
        raise RuntimeError(
            "graph reconciliation is incomplete: "
            f"unprojected={unprojected}, legacy={legacy}, orphaned_evidence={orphaned}"
        )

def _prepare_extraction_impl(
    extraction_json: str,
    storage_permission: str,
    permission_basis: str,
    *,
    raw_text: str | None = None,
    raw_url: str | None = None,
    raw_excerpt: str | None = None,
    root: Path = INTAKE_ROOT,
) -> dict:
    """Run the complete deterministic intake gate without publishing or writing graph."""

    if not isinstance(extraction_json, str):
        return {"status": "rejected", "error": "extraction_json 必須是 JSON 字串"}
    if len(extraction_json) > MAX_EXTRACTION_CHARS:
        return {"status": "rejected", "error": "extraction 超過 1,000,000 字元限制"}
    try:
        doc = json.loads(extraction_json)
    except json.JSONDecodeError as e:
        return {"status": "rejected", "error": f"不是合法 JSON：{e}"}

    if not isinstance(doc, dict):
        return {"status": "rejected", "error": "extraction JSON 必須是 object"}

    source_doc = doc.get("source_doc")
    if not isinstance(source_doc, dict):
        return {"status": "rejected", "error": "source_doc 是必填 object"}
    doc_id = source_doc.get("doc_id")
    try:
        validate_doc_id(doc_id)
    except ValueError as exc:
        return {"status": "rejected", "error": str(exc)}
    source_doc["storage_permission"] = storage_permission
    source_doc["permission_basis"] = permission_basis
    try:
        if raw_url:
            source_doc["url"] = sanitize_source_url(raw_url)
        elif source_doc.get("url"):
            source_doc["url"] = sanitize_source_url(source_doc["url"])
    except ValueError as exc:
        return {"status": "rejected", "doc_id": doc_id, "error": str(exc)}

    # 驗證（validate() 吃檔案路徑，寫入 temp 檔重用其完整邏輯）
    tmp = tempfile.NamedTemporaryFile(
        mode="w", suffix=".json", delete=False, encoding="utf-8"
    )
    try:
        json.dump(doc, tmp, ensure_ascii=False)
        tmp.close()
        try:
            problems = validate_extraction(tmp.name)
        except Exception as e:
            # 驗證器自身異常也必須回成清楚的拒載訊息，不能炸穿成框架錯誤
            return {
                "status": "rejected",
                "doc_id": doc_id,
                "error": (
                    f"驗證器異常（{type(e).__name__}: {e}）；"
                    "請先對照 prompts/extract_system.md 與 schema/vocab.json 核對格式後重試"
                ),
            }
    finally:
        os.unlink(tmp.name)

    hard_errors = [p for p in problems if not p.startswith("WARN")]
    warnings = [p for p in problems if p.startswith("WARN")]
    if hard_errors:
        return {
            "status": "rejected",
            "doc_id": doc_id,
            "error": "驗證未通過",
            "problems": hard_errors,
        }

    # 公司 registry fail-closed（2026-09-02 對齊 enforcement ①）：validate 對未登記
    # co:* 刻意只 WARN（typo vs 未 onboard 由人分流）——但 openlight 實測證明 WARN
    # 沒人讀。prepare 是核准前最後一站：onboard 契約本來就要求 registry 條目隨包
    # staged（co:proterial／co:jl_mag 先例），這裡把慣例變 enforcement。
    _reg_path = Path(__file__).resolve().parent.parent / "config" / "company_identity.json"
    _registry_ids = {
        str(c.get("company_id"))
        for c in json.loads(_reg_path.read_text(encoding="utf-8")).get("companies") or []
    }
    _unregistered = sorted(
        {
            str(n.get("id"))
            for n in doc.get("nodes") or []
            if str(n.get("id") or "").startswith("co:")
            and str(n.get("id")) not in _registry_ids
        }
    )
    if _unregistered:
        return {
            "status": "rejected",
            "doc_id": doc_id,
            "error": (
                f"公司未登記 registry：{_unregistered}——join-key 契約要求先補 "
                "`config/company_identity.json` 條目（private 公司用 research_ticker null，"
                "見 co:proterial 先例）再 prepare；onboard 包的 registry 條目隨包 staged"
            ),
        }

    # 同 URL 多段驗證提前到 prepare（2026-09-02 ROADMAP 交付）：loader 的
    # DuplicateUrlError 原本在 apply 才炸，而 payload 已凍結、只能重 prepare＋
    # 重新請求核准（2026-09-01～02 實測連踩三次：原 [360][361]、[376]、[394]）。
    # 這裡用 loader 同一套判準先擋；Neo4j 不可用時降級放行——apply 端仍是最終防線，
    # prepare 不因需要圖連線而阻斷離線流程。
    try:
        dup_driver = _driver()
        try:
            with dup_driver.session() as dup_session:
                check_duplicate_url(doc.get("source_doc") or {}, dup_session)
        finally:
            dup_driver.close()
    except DuplicateUrlError as exc:
        return {
            "status": "rejected",
            "doc_id": doc_id,
            "error": (
                "同 URL 多段驗證未通過（prepare 端先擋，免得核准後 apply 才發現）："
                f"{exc}"
            ),
        }
    except Exception:  # noqa: BLE001 — 圖連線不可用時降級，apply 端仍會擋
        pass

    raw_payload = {
        key: value
        for key, value in {
            "raw_text": raw_text,
            "raw_url": raw_url,
            "raw_excerpt": raw_excerpt,
        }.items()
        if value is not None
    }
    try:
        provenance = inspect_provenance(
            doc_id,
            doc,
            raw_payload,
            root=root,
        )
    except (OSError, RuntimeError, ValueError) as exc:
        return {
            "status": "rejected",
            "doc_id": doc_id,
            "error": f"provenance validation rejected: {exc}",
            "finalize_eligible": False,
        }
    if provenance["status"] == "conflict":
        return {
            "status": "rejected",
            "doc_id": doc_id,
            "error": f"provenance validation rejected: conflicts={provenance['conflicts']}",
            "finalize_eligible": False,
        }
    return {
        "status": "prepared",
        "doc_id": doc_id,
        "document": doc,
        "raw_payload": provenance["normalised_raw"],
        "provenance_status": provenance["status"],
        "warnings": warnings,
    }

def _load_extraction_impl(
    extraction_json: str,
    storage_permission: str,
    permission_basis: str,
    *,
    raw_text: str | None = None,
    raw_url: str | None = None,
    raw_excerpt: str | None = None,
    root: Path = INTAKE_ROOT,
) -> dict:
    from engine_b.writer_lock import require_writer
    if root.resolve() == INTAKE_ROOT.resolve():
        require_writer(interactive=True)
    prepared = _prepare_extraction_impl(
        extraction_json,
        storage_permission,
        permission_basis,
        raw_text=raw_text,
        raw_url=raw_url,
        raw_excerpt=raw_excerpt,
        root=root,
    )
    if prepared["status"] != "prepared":
        return prepared
    doc_id = prepared["doc_id"]
    doc = prepared["document"]
    raw_payload = prepared["raw_payload"]
    warnings = prepared["warnings"]
    try:
        provenance = publish_provenance(doc_id, doc, raw_payload, root=root)
    except (OSError, RuntimeError, ValueError) as exc:
        return {
            "status": "rejected",
            "doc_id": doc_id,
            "error": f"provenance publish rejected: {exc}",
            "finalize_eligible": False,
        }

    # 落檔的那一版（publish_provenance 剛寫進 extractions/）。⚠ `load_to_graph` 會**就地**把別名 id 換成
    # canonical（identity.entities.resolve_document 改 doc 本身）——收據與回傳的 extraction_sha256 若對
    # 改寫後的 doc 算，就對不上落檔的抽取，重試時 `_verify_action_document_receipt` 永遠報 hash mismatch
    # （2026-10-17 [779]：nvidia_sipho_blog_partner_roles 帶 [730] 併掉的 tech:cpo_fiber_attach）。
    # 驗圖與 projection 仍用改寫後的 doc（它們要的是圖上的 canonical id）。
    stored_doc = copy.deepcopy(doc)
    driver = _driver()
    graph_stage = "not_started"
    try:
        _check_graph_write_readiness(driver)
        with driver.session() as session:
            session.execute_write(lambda tx: load_to_graph(doc, tx))
        # ⚠ 圖從這一行之後就已經變了。後面三步任何一步失敗，**檔案都不能復原**。
        graph_stage = "merged"
        _verify_loaded_doc(driver, doc)
        graph_stage = "verified"
        affected_edge_keys = {
            edge_key(edge["src_id"], edge["relation"], edge["dst_id"])
            for edge in doc.get("edges", [])
        }
        projection = project_edge_keys(driver, affected_edge_keys)
        graph_stage = "projected"
        mark_graph_complete(doc_id, stored_doc, root=root)
        graph_stage = "receipt_written"
    except Exception as e:
        mutated = graph_stage != "not_started"
        return {
            "status": "pending_graph",
            "doc_id": doc_id,
            "error": f"{type(e).__name__}: {e}",
            "resolved_paths": provenance["paths"],
            "finalize_eligible": False,
            "warnings": warnings,
            "graph_stage": graph_stage,
            "graph_mutated": mutated,
            # 先前這裡只寫「recovery 之後重跑」，而沒說 recovery 指什麼——
            # 在圖已變更的情況下，「復原檔案」正是錯的那個動作。
            "next_action": (
                "Graph already holds this version; do NOT restore the extraction or raw "
                "files. Fix the failing step and re-run the same action so files and graph "
                "agree."
                if mutated else
                "Graph was not modified; the stored files are still the pre-apply version. "
                "Fix the cause and re-run the same action."
            ),
        }
    finally:
        driver.close()

    return {
        "status": "loaded_or_already_complete",
        "doc_id": doc_id,
        "graph_stage": graph_stage,
        "graph_mutated": True,
        "resolved_paths": provenance["paths"],
        "open_conflict_ids": projection["open_conflict_ids"],
        "stale_resolution_ids": projection["stale_resolution_ids"],
        "finalize_eligible": provenance["finalize_eligible"],
        "extraction_sha256": canonical_extraction_hash(stored_doc),
        "counts": {
            "nodes": len(doc.get("nodes", [])),
            "edges": len(doc.get("edges", [])),
            "claims": len(doc.get("claims", [])),
        },
        "warnings": warnings,
    }

def _safe_error_message(value: object) -> str:
    message = str(value)
    message = message.replace("\r", " ").replace("\n", " ")
    return message[:2_000]

#: 入圖走到哪一步的封閉字彙（2026-09-12）。**順序即進度**，索引大小有意義。
#:
#: 為什麼需要它：`load_to_graph` 之後還有三步（verify／projection／完成收據），
#: 任何一步失敗都回同一個 `pending_graph`——可是 `merged` 之後**圖已經變了**，
#: 而 `not_started` 時圖還是乾淨的。兩者的復原動作正好相反：
#: 前者只能往前重跑（讓檔案追上圖），後者才可以把檔案復原。
#:
#: 實測代價（2026-09-12，pq2 [542]）：回傳只說 `completed_document_count: 0`，
#: 執行者據此把 extraction 與 raw 復原成 apply 前的版本，**反而做出「圖=新、
#: 檔案=舊」的不一致**；是後來去查那條邊的 `updated_at` 才發現圖早就變了。
GRAPH_STAGES: tuple[str, ...] = (
    "not_started",     # 還沒碰圖——檔案可以安全復原
    "merged",          # MERGE 已提交；**從這裡起，復原檔案是錯的動作**
    "verified",        # 已回查圖中確實有這份文件
    "projected",       # 邊的 projection 已更新
    "receipt_written", # intake_state 完成收據已寫入＝整段成功
)


def _safe_load_result(result: dict) -> dict:
    """Persist only bounded operational fields, never caller payloads."""

    safe = {
        key: result[key]
        for key in (
            "status",
            "doc_id",
            "resolved_paths",
            "open_conflict_ids",
            "stale_resolution_ids",
            "finalize_eligible",
            "extraction_sha256",
            "counts",
            "warnings",
            # L16：分類必須跟著 payload 走。這兩個欄位若不在白名單裡，
            # 它們會在存進 action record 的那一刻被丟掉，下游只好自己猜。
            "graph_stage",
            "graph_mutated",
        )
        if key in result
    }
    if result.get("error"):
        safe["error"] = _safe_error_message(result["error"])
    if result.get("problems"):
        safe["problems"] = [
            _safe_error_message(item) for item in (result.get("problems") or [])[:50]
        ]
    return safe

def _merge_side_effect_receipt(documents: list[dict], *, driver_factory=None) -> dict:
    """prepare 當下：本包每份抽取檔入圖時會改到圖上哪些既有值（Phase 6 Step 6.2d；唯一 owner `loader.merge_side_effects`）。

    唯讀 session；連不上圖時每份都記 `upstream_unavailable`——**不得**記成「無副作用」（L13：成功與失敗不得同形）。
    只印、不放閘：副作用多寡不擋 prepare（入圖仍要這個編號的明確核准）。
    `evidence`（Phase 6 Step 6.4）：入圖後證據等級會變的邊（`loader.merge_side_effects.evidence_after_load`——本包併進當下的
    assertion 與逐字、用分類的唯一 owner 前後各算一次）；讀不到同樣記 `upstream_unavailable`，不是「不會變」。
    """
    from identity.registry import get_registry
    from loader.merge_side_effects import evidence_after_load, fetch_evidence_state, graph_increment, side_effects

    results: list[dict] = []
    try:
        driver = (driver_factory or _driver)()
    except AssertionError:
        raise                       # 測試的絆線（「這裡不該開圖」）不得被當成「連不上圖」吞掉
    except Exception as exc:  # noqa: BLE001
        reason = f"連不上圖（{type(exc).__name__}）——副作用無法核對"
        return {"documents": [{"doc_id": d["doc_id"], "status": "upstream_unavailable", "reason": reason}
                              for d in documents],
                "evidence": {"status": "upstream_unavailable", "reason": reason},
                "increment": {"status": "upstream_unavailable", "reason": reason}}
    evidence: dict = {"status": "upstream_unavailable", "reason": "沒有算到（讀圖在副作用那一步就失敗了）"}
    # 圖上真的多出來的節點／邊／claims（failure log #17）：決策區塊的「圖影響」行讀這一格，不再數文件宣告數
    increment: dict = {"status": "upstream_unavailable", "reason": "沒有算到（讀圖在副作用那一步就失敗了）"}
    try:
        with driver.session(default_access_mode=neo4j.READ_ACCESS) as session:
            for document in documents:
                results.append({"doc_id": document["doc_id"], **side_effects(document["extraction"], session)})
            try:
                state = session.execute_read(fetch_evidence_state)
                evidence = {"status": "checked", "changes": evidence_after_load(
                    state, [d["extraction"] for d in documents], get_registry())}
            except AssertionError:
                raise
            except Exception as exc:  # noqa: BLE001
                state = None
                evidence = {"status": "upstream_unavailable",
                            "reason": f"證據等級預告算不出來（{type(exc).__name__}: {str(exc)[:160]}）"}
            if state is not None:
                try:
                    increment = graph_increment(state, [d["extraction"] for d in documents], session)
                except AssertionError:
                    raise
                except Exception as exc:  # noqa: BLE001
                    increment = {"status": "upstream_unavailable",
                                 "reason": f"增量算不出來（{type(exc).__name__}: {str(exc)[:160]}）"}
    except AssertionError:
        raise
    except Exception as exc:  # noqa: BLE001
        reason = f"讀圖失敗（{type(exc).__name__}）——副作用無法核對"
        done = {r["doc_id"] for r in results}
        results += [{"doc_id": d["doc_id"], "status": "upstream_unavailable", "reason": reason}
                    for d in documents if d["doc_id"] not in done]
    finally:
        driver.close()
    return {"documents": results, "evidence": evidence, "increment": increment}


def _prepare_research_action_impl(
    action_json: str, *, root: Path = INTAKE_ROOT, dry_run: bool = False
) -> dict:
    """`dry_run=True`：每一道檢查照跑（含同 URL 多段、主詞具名、入圖副作用），最後改呼叫 `preview_action`——不寫 staging、
    不配 action id（failure log #3 修後殘留：副作用要在 prepare 之前就看得到，否則修正只能換號）。"""
    try:
        request = research_actions.parse_action_request(action_json)
    except (ValueError, TypeError) as exc:
        return {"status": "rejected", "error": _safe_error_message(exc)}
    # focus company 用 sync 的同一個判定（failure log #3）：prepare 時還沒有綁定的 lead，所以等於要求 RA 自己宣告——
    # 之前這裡放行、sync 才擋，鑄出帶 BLOCKER 的編號只能請使用者 drop（[687]）。
    from intake.focus import resolve_focus

    _focus, blocker = resolve_focus(request.get("focus_company_id"))
    if blocker:
        return {"status": "rejected",
                "error": "focus_company_id 必填（draft 頂層 `focus_company_id`，名冊登記過的 co:*）——" + blocker}

    normalized_documents = []
    for index, document in enumerate(request["documents"]):
        prepared = _prepare_extraction_impl(
            document["extraction_json"],
            document["storage_permission"],
            document["permission_basis"],
            raw_text=document.get("raw_text"),
            raw_url=document.get("raw_url"),
            raw_excerpt=document.get("raw_excerpt"),
            root=root,
        )
        if prepared["status"] != "prepared":
            return {
                "status": "rejected",
                "document_index": index,
                "doc_id": prepared.get("doc_id"),
                "error": _safe_error_message(
                    prepared.get("error") or "document validation failed"
                ),
                "problems": [
                    _safe_error_message(item)
                    for item in (prepared.get("problems") or [])[:50]
                ],
            }
        normalized_documents.append(
            {
                "doc_id": prepared["doc_id"],
                "extraction": prepared["document"],
                "raw_payload": prepared["raw_payload"],
                "storage_permission": document["storage_permission"],
                "permission_basis": document["permission_basis"],
                "validation_warnings": prepared["warnings"],
            }
        )

    payload = {
        "schema_version": research_actions.ACTION_PAYLOAD_SCHEMA,
        "action_slug": request["action_slug"],
        "report": request["report"],
        "documents": normalized_documents,
    }
    if request.get("focus_company_id") is not None:
        payload["focus_company_id"] = request["focus_company_id"]
    if request.get("private_context") is not None:
        payload["private_context"] = request["private_context"]      # E6：只住私有區，公開報告只印段數與雜湊
    if request.get("layer_enumerations") is not None:
        payload["layer_enumerations"] = request["layer_enumerations"]
        # 先在這裡核對一次，把逐條原因回給呼叫端（create_action 會再擋一次——縱深防護）。
        check = research_actions.check_layer_enumerations(payload)
        if check["status"] != "ok":
            return {
                "status": "rejected",
                "error": "layer_enumerations 核對失敗（引文真的沒具名、或不在本包）",
                "problems": [_safe_error_message(item) for item in check["rejections"][:50]],
                "prerequisites": [_safe_error_message(item) for item in check["prerequisites"][:50]],
            }
    # 供貨邊的主詞要在引文裡（failure log #14）：逐條原因回給呼叫端（create_action 會再擋一次——縱深防護）
    subjects = research_actions.check_supply_subjects(payload)
    if subjects["status"] != "ok":
        return {
            "status": "rejected",
            "error": "供貨邊的引文沒具名主詞（L6）",
            "problems": [_safe_error_message(item) for item in subjects["rejections"][:50]],
            "prerequisites": [_safe_error_message(item) for item in subjects["prerequisites"][:50]],
        }
    # 庫內已有幾份由機器數（failure log #58：寫的人自己宣告「0」、實際 8 份）——只印、不放閘
    from intake.library_mentions import receipt as library_mention_receipt

    mentions = library_mention_receipt(request.get("focus_company_id"))
    if dry_run:
        try:
            return research_actions.preview_action(
                payload, root=root, merge_side_effects=_merge_side_effect_receipt(normalized_documents),
                library_mentions=mentions)
        except (OSError, RuntimeError, ValueError) as exc:
            return {"status": "rejected", "error": _safe_error_message(exc)}
    try:
        record = research_actions.create_action(
            payload, root=root, merge_side_effects=_merge_side_effect_receipt(normalized_documents),
            library_mentions=mentions)
    except (OSError, RuntimeError, ValueError) as exc:
        return {"status": "rejected", "error": _safe_error_message(exc)}
    result = {
        "status": "ready",
        "action_id": record["action_id"],
        "action_digest": record["action_digest"],
        "created_at": record["created_at"],
        "expires_at": record["expires_at"],
        "document_count": len(record["document_manifest"]),
        "review_packet": research_actions.render_review_packet(record),
        "next_action": (
            "Show this exact server-rendered packet to the user. Do not call apply "
            "until the user explicitly approves this action ID."
        ),
    }
    if record.get("deduplicated"):
        # 同一份內容已有一筆還能核准的（failure log #3）：回那一筆，sync 不會再多鑄一號
        result["deduplicated"] = True
        result["note"] = "同一份內容（digest 相同）已有一筆 ready 的 Research Action——沿用它，沒有另建"
    return result

def _get_research_action_status_impl(
    action_id: str = "", *, root: Path = INTAKE_ROOT
) -> dict:
    try:
        if not action_id:
            return research_actions.list_action_statuses(root=root)
        return research_actions.action_status(action_id, root=root)
    except FileNotFoundError:
        return {"status": "not_found", "action_id": action_id}
    except (OSError, ValueError) as exc:
        return {
            "status": "rejected",
            "action_id": action_id,
            "error": _safe_error_message(exc),
        }

def _stored_extraction_for_action(document: dict, *, root: Path) -> dict:
    doc_id = validate_doc_id(document["doc_id"])
    if document["storage_permission"] == "local_only":
        path = root / "library" / "private" / "extractions" / f"{doc_id}.json"
    else:
        path = root / "extractions" / f"{doc_id}.json"
    if not path.exists():
        raise ValueError(f"stored extraction missing for completed doc_id: {doc_id}")
    try:
        extraction = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"stored extraction invalid for completed doc_id: {doc_id}") from exc
    if extraction.get("source_doc", {}).get("doc_id") != doc_id:
        raise ValueError(f"stored extraction doc_id mismatch: {doc_id}")
    return extraction

def _verify_action_document_receipt(
    document: dict, execution: dict, *, root: Path
) -> None:
    if execution.get("status") != "complete":
        raise ValueError(f"document checkpoint is incomplete: {document['doc_id']}")
    result = execution.get("result") or {}
    extraction = _stored_extraction_for_action(document, root=root)
    expected_hash = result.get("extraction_sha256")
    if expected_hash != canonical_extraction_hash(extraction):
        raise ValueError(f"document checkpoint hash mismatch: {document['doc_id']}")
    verify_graph_complete(document["doc_id"], extraction, root=root)

def _verify_completed_action(record: dict, *, root: Path) -> None:
    for document, execution in zip(
        record["document_manifest"], record["execution"]["documents"], strict=True
    ):
        _verify_action_document_receipt(document, execution, root=root)
    research_actions.verify_action_reports(record, root=root)

def _apply_response(record: dict, *, replayed: bool = False) -> dict:
    result = dict(record.get("final_result") or {})
    if not result:
        result = {
            "status": record["state"],
            "action_id": record["action_id"],
            "action_digest": record["action_digest"],
        }
    result["state"] = record["state"]
    result["git_status"] = record.get("git", {}).get("status")
    if replayed:
        result["replayed"] = True
    return result

def _sync_source_leads_after_apply(record: Mapping[str, Any]) -> None:
    """apply 成功後把 digest／focus 回寫到綁定的 leads 並推進 applied。

    L16 交付（2026-09-02）：complete-ra 要求 applied lead 帶 `action_digest` 與
    `focus_company_id`，但這兩個值一直只在 apply 端手上——每次都要人手動
    annotate＋advance，漏一次就撞「applied lead 的 action_digest 缺失」。
    分類（digest/focus）從此跟著資料走到消費端。best-effort：leads 檔異常不
    回滾 apply（graph 寫入已 durable），失敗留給既有的手動路徑。
    """
    try:
        from engine_b import leads as leads_mod

        action_id = str(record.get("action_id") or "")
        digest = str(record.get("action_digest") or "")
        payload = record.get("payload") or {}
        focus = str(
            payload.get("focus_company_id") or record.get("focus_company_id") or ""
        )
        if not action_id or not digest:
            return
        store = leads_mod.load()
        touched = False
        for lead in store["leads"].values():
            refs = lead.get("refs") or {}
            if str(refs.get("research_action_id") or "") != action_id:
                continue
            if lead.get("status") != "action_prepared":
                continue
            leads_mod.annotate_refs(
                store,
                lead["lead_id"],
                refs={
                    "action_digest": digest,
                    **({"focus_company_id": focus} if focus else {}),
                },
            )
            leads_mod.advance(store, lead["lead_id"], "applied")
            touched = True
        if touched:
            leads_mod.save(store)
    except Exception as exc:  # noqa: BLE001 — 回寫失敗不動搖 durable apply
        _write_log = logging.getLogger(__name__)
        _write_log.warning("lead sync after apply failed: %s", exc, exc_info=True)

def _apply_research_action_impl(
    action_id: str,
    action_digest: str,
    *,
    root: Path = INTAKE_ROOT,
    load_document=None,
) -> dict:
    try:
        research_actions.validate_action_id(action_id)
        research_actions.validate_action_digest(action_digest)
    except ValueError as exc:
        return {"status": "rejected", "error": _safe_error_message(exc)}
    if root.resolve() == INTAKE_ROOT.resolve():
        from engine_b.writer_lock import require_writer
        require_writer(interactive=True)
    loader = load_document or _load_extraction_impl

    try:
        lock = research_actions.action_lock(action_id, root=root)
        with lock:
            try:
                record = research_actions.read_action(action_id, root=root)
            except FileNotFoundError:
                return {"status": "not_found", "action_id": action_id}
            except (OSError, ValueError):
                return {
                    "status": "rejected",
                    "action_id": action_id,
                    "error": "Research Action record failed integrity validation",
                }

            if record["action_digest"] != action_digest:
                return {
                    "status": "rejected",
                    "action_id": action_id,
                    "error": "action_digest mismatch; no graph mutation occurred",
                }

            if record["state"] in {"applied", "committed_not_pushed", "pushed"}:
                try:
                    _verify_completed_action(record, root=root)
                except (OSError, ValueError) as exc:
                    return {
                        "status": "rejected",
                        "action_id": action_id,
                        "error": _safe_error_message(exc),
                    }
                return _apply_response(record, replayed=True)

            if record["state"] == "expired":
                return {
                    "status": "expired",
                    "action_id": action_id,
                    "error": "prepare a fresh Research Action before approval",
                }
            if record["state"] == "ready" and record.get("superseded_by"):
                # 同一個 session 宣告過被新版取代（failure log #3）：舊版的內容（例如 L8 備註不實的那一版）不得入圖
                return {
                    "status": "rejected",
                    "action_id": action_id,
                    "error": (f"這一筆已被 {record['superseded_by']['action_id']} 取代——drop 這個編號、"
                              "go 新的那一筆；no graph mutation occurred"),
                }
            if record["state"] == "ready" and _parse_action_time(
                record["expires_at"]
            ) <= datetime.now(timezone.utc):
                return {
                    "status": "expired",
                    "action_id": action_id,
                    "error": "prepare a fresh Research Action before approval",
                }
            if record.get("payload") is None:
                return {
                    "status": "rejected",
                    "action_id": action_id,
                    "error": "Research Action payload is unavailable",
                }

            if record["state"] == "applying":
                record["state"] = (
                    "partial"
                    if any(
                        item.get("status") == "complete"
                        for item in record["execution"]["documents"]
                    )
                    else "ready"
                )
            record["state"] = "applying"
            record["execution"]["last_error"] = None
            record = research_actions.save_action(record, root=root)

            for index, document in enumerate(record["payload"]["documents"]):
                execution = record["execution"]["documents"][index]
                if execution.get("status") == "complete":
                    try:
                        _verify_action_document_receipt(
                            record["document_manifest"][index], execution, root=root
                        )
                    except (OSError, ValueError):
                        execution["status"] = "pending"
                        execution["result"] = None
                    else:
                        continue
                try:
                    result = loader(
                        json.dumps(document["extraction"], ensure_ascii=False),
                        document["storage_permission"],
                        document["permission_basis"],
                        root=root,
                        **document["raw_payload"],
                    )
                except Exception as exc:
                    result = {
                        "status": "internal_error",
                        "doc_id": document["doc_id"],
                        "error": type(exc).__name__,
                    }
                safe_result = _safe_load_result(result)
                execution["result"] = safe_result
                if result.get("status") == "loaded_or_already_complete":
                    execution["status"] = "complete"
                    execution["completed_at"] = datetime.now(timezone.utc).isoformat()
                    record = research_actions.save_action(record, root=root)
                    continue
                execution["status"] = "failed"
                record["state"] = "partial"
                record["execution"]["last_error"] = {
                    "code": "document_not_complete",
                    "doc_id": document["doc_id"],
                    "message": safe_result.get("error") or result.get("status"),
                }
                record = research_actions.save_action(record, root=root)
                # ⚠ `completed_document_count: 0` 不等於「圖沒變」：MERGE 之後的
                # 任何一步失敗都會走到這裡，而那時圖已經是新版了（2026-09-12 實測）。
                # 這兩個欄位讓呼叫端不必去翻 execution.documents 才知道能不能復原檔案。
                mutated = bool(safe_result.get("graph_mutated"))
                return {
                    "status": "partial",
                    "action_id": action_id,
                    "action_digest": action_digest,
                    "completed_document_count": sum(
                        item.get("status") == "complete"
                        for item in record["execution"]["documents"]
                    ),
                    "document_count": len(record["execution"]["documents"]),
                    "failed_doc_id": document["doc_id"],
                    "graph_mutated": mutated,
                    "graph_stage": safe_result.get("graph_stage"),
                    "error": record["execution"]["last_error"],
                    "next_action": (
                        "Graph already holds this version; do NOT restore the extraction or "
                        "raw files. Fix the failing step and re-run the same action ID and "
                        "digest."
                        if mutated else
                        "Graph was not modified. Retry the same action ID and digest after "
                        "recovery."
                    ),
                }

            try:
                for manifest_document, execution in zip(
                    record["document_manifest"],
                    record["execution"]["documents"],
                    strict=True,
                ):
                    _verify_action_document_receipt(
                        manifest_document, execution, root=root
                    )
            except (OSError, ValueError) as exc:
                record["state"] = "partial"
                record["execution"]["last_error"] = {
                    "code": "document_receipt_invalid",
                    "message": _safe_error_message(exc),
                }
                research_actions.save_action(record, root=root)
                return {
                    "status": "partial",
                    "action_id": action_id,
                    "action_digest": action_digest,
                    "completed_document_count": sum(
                        item.get("status") == "complete"
                        for item in record["execution"]["documents"]
                    ),
                    "document_count": len(record["execution"]["documents"]),
                    "error": record["execution"]["last_error"],
                    "next_action": "Repair the durable document receipt, then retry exactly.",
                }

            try:
                report = research_actions.publish_action_reports(record, root=root)
            except (OSError, RuntimeError, ValueError) as exc:
                record["state"] = "partial"
                record["execution"]["report"] = {"status": "failed"}
                record["execution"]["last_error"] = {
                    "code": "report_publish_failed",
                    "message": _safe_error_message(exc),
                }
                research_actions.save_action(record, root=root)
                return {
                    "status": "partial",
                    "action_id": action_id,
                    "action_digest": action_digest,
                    "completed_document_count": len(record["execution"]["documents"]),
                    "document_count": len(record["execution"]["documents"]),
                    "error": record["execution"]["last_error"],
                    "next_action": "Retry the same action; completed documents will not reload.",
                }

            record["execution"]["report"] = report
            research_actions.verify_action_reports(record, root=root)
            eligible_paths = research_actions.eligible_action_paths(record)
            record["git"]["eligible_paths"] = eligible_paths
            record["git"]["status"] = "pending" if eligible_paths else "not_required"
            record["state"] = "applied"
            record["applied_at"] = datetime.now(timezone.utc).isoformat()
            conflict_ids = sorted(
                {
                    conflict_id
                    for item in record["execution"]["documents"]
                    for conflict_id in (
                        (item.get("result") or {}).get("open_conflict_ids") or []
                    )
                }
            )
            record["final_result"] = {
                "status": "applied",
                "action_id": action_id,
                "action_digest": action_digest,
                "document_count": len(record["execution"]["documents"]),
                "open_conflict_ids": conflict_ids,
                "report": report,
                "git_status": record["git"]["status"],
                "next_action": (
                    "Open a local session and publish pending intake."
                    if eligible_paths
                    else "No Git publication is required for this local-only action."
                ),
            }
            record = research_actions.compact_applied_payload(record)
            record = research_actions.save_action(record, root=root)
            _sync_source_leads_after_apply(record)
            return _apply_response(record)
    except research_actions.ActionBusyError:
        return {
            "status": "busy",
            "action_id": action_id,
            "error": "another apply is in progress; query status before retrying",
        }
    except Exception as exc:
        message = (
            _safe_error_message(exc)
            if isinstance(exc, (OSError, RuntimeError, ValueError, KeyError, TypeError))
            else type(exc).__name__
        )
        return {
            "status": "partial",
            "action_id": action_id,
            "action_digest": action_digest,
            "error": {"code": "action_apply_internal", "message": message},
            "next_action": "Query status, then retry the same action ID and digest.",
        }

def _parse_action_time(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Research Action timestamp has no timezone")
    return parsed.astimezone(timezone.utc)

def _verify_loaded_doc(driver, doc: dict) -> None:
    """Fail closed unless this document's graph identity is observable."""

    doc_id = doc["source_doc"]["doc_id"]
    expected_assertions = {
        evidence_id(doc_id, edge["id"]) for edge in doc.get("edges", [])
    }
    expected_claims = {
        evidence_id(doc_id, claim["id"]) for claim in doc.get("claims", [])
    }
    expected_edges = {
        edge_key(edge["src_id"], edge["relation"], edge["dst_id"])
        for edge in doc.get("edges", [])
    }
    with driver.session() as session:
        source_doc_count = session.run(
            "MATCH (sd:SourceDoc {id: $id}) RETURN count(sd) AS count",
            id=doc_id,
        ).single()["count"]
        assertions = {
            row["id"]
            for row in session.run(
                "MATCH (a:EdgeAssertion) WHERE a.id IN $ids RETURN a.id AS id",
                ids=sorted(expected_assertions),
            )
        }
        claims = {
            row["id"]
            for row in session.run(
                "MATCH (c:Claim) WHERE c.id IN $ids RETURN c.id AS id",
                ids=sorted(expected_claims),
            )
        }
        edges = {
            row["edge_key"]
            for row in session.run(
                """
                MATCH ()-[r]->()
                WHERE r.edge_key IN $edge_keys
                RETURN r.edge_key AS edge_key
                """,
                edge_keys=sorted(expected_edges),
            )
        }
    problems = []
    if source_doc_count != 1:
        problems.append(f"SourceDoc count={source_doc_count}")
    if assertions != expected_assertions:
        problems.append(f"missing EdgeAssertions={sorted(expected_assertions - assertions)}")
    if claims != expected_claims:
        problems.append(f"missing Claims={sorted(expected_claims - claims)}")
    if edges != expected_edges:
        problems.append(f"missing canonical edges={sorted(expected_edges - edges)}")
    if problems:
        raise RuntimeError("graph reconciliation failed: " + "; ".join(problems))


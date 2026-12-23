"""engine_b.cli：leads 狀態機的命令列入口。"""
from __future__ import annotations

import json
from pathlib import Path

from engine_b import cli, leads


PASS_CLASSIFICATION_ARGS = [
    "--content-type", "structural_fact",
    "--decision-impact", "structure_change",
]
PASS_CLASSIFICATION = {
    "content_type": "structural_fact",
    "decision_impact": "structure_change",
}


def _seed(path: Path) -> str:
    store = leads.empty_store()
    lead_id, _ = leads.register(store, source="edgar:COHR",
                                url="https://x.io/1", title="COHR 8-K")
    leads.save(store, path)
    return lead_id


def test_register_is_url_idempotent(tmp_path, capsys) -> None:
    path = tmp_path / "pending_leads.json"
    args = [
        "--leads", str(path), "register",
        "--source", "theme_scan:sivers",
        "--url", "https://example.com/sivers",
        "--title", "Sivers insider transactions",
        "--published-at", "2026-07-21",
    ]

    assert cli.main(args) == 0
    first = capsys.readouterr().out.strip()
    assert first.endswith("new")
    assert cli.main(args) == 0
    second = capsys.readouterr().out.strip()
    assert second.endswith("existing")
    assert len(leads.load(path)["leads"]) == 1


def test_graph_walk_research_mints_a_lead_and_triages_it_as_interactive(tmp_path, capsys) -> None:
    """Phase 4 Step 4.5b 的鑄號路（research-drain 段 4 ②）：register → annotate 走圖節點與 as_of → triage
    `--classified-by interactive:graph_walk`。走圖命中旁印 open_lead 就是對 `graph_walk_subject` 這一欄。"""
    path = tmp_path / "pending_leads.json"
    url = "graph-walk://sole_supplier_self_reported/tech:semiconductor_manufacturing_equipment"
    assert cli.main(["--leads", str(path), "register", "--source", "graph_walk:sole_supplier_self_reported",
                     "--url", url, "--title", "GF 依賴的半導體設備，除了 AMAT 還有誰？"]) == 0
    lead_id = leads.lead_id_for(url)
    assert cli.main(["--leads", str(path), "annotate", lead_id,
                     "--ref", "graph_walk_subject=tech:semiconductor_manufacturing_equipment",
                     "--ref", "graph_walk_as_of=2026-10-01T21:00:00+00:00"]) == 0
    assert cli.main(["--leads", str(path), "triage", lead_id, "--go", "--tier", "4", "--reason", "走圖第 2 型",
                     *PASS_CLASSIFICATION_ARGS, "--classified-by", "interactive:graph_walk"]) == 0
    lead = leads.load(path)["leads"][lead_id]
    assert lead["published_at"] is None                                   # 合成 URL：不編日期（INV-6、L11-5）
    assert lead["refs"]["graph_walk_subject"] == "tech:semiconductor_manufacturing_equipment"
    assert lead["triage"]["classification"]["classified_by"] == "interactive:graph_walk"
    capsys.readouterr()
    # 字彙外的值在 argparse 就被擋下
    try:
        cli.main(["--leads", str(path), "triage", lead_id, "--go", "--tier", "4", "--reason", "x",
                  *PASS_CLASSIFICATION_ARGS, "--classified-by", "interactive"])
    except SystemExit as exc:
        assert exc.code == 2
    else:
        raise AssertionError("未登記的 --classified-by 必須被拒絕")


def test_directed_research_triages_as_interactive_directed_through_the_cli(tmp_path, capsys) -> None:
    """Phase 5 Step 5.1（#34）：照使用者點名或 plan 指定的題目起研究——argparse 收 `interactive:directed`。"""
    path = tmp_path / "pending_leads.json"
    url = "https://example.com/layer-document"
    assert cli.main(["--leads", str(path), "register", "--source", "directed:phase5-test",
                     "--url", url, "--title", "使用者點名的層文件"]) == 0
    lead_id = leads.lead_id_for(url)
    assert cli.main(["--leads", str(path), "triage", lead_id, "--go", "--tier", "4", "--reason", "使用者點名",
                     *PASS_CLASSIFICATION_ARGS, "--classified-by", "interactive:directed"]) == 0
    assert leads.load(path)["leads"][lead_id]["triage"]["classification"]["classified_by"] == "interactive:directed"
    capsys.readouterr()


def test_triage_then_advance_round_trip(tmp_path, capsys) -> None:
    path = tmp_path / "pending_leads.json"
    lead_id = _seed(path)

    assert cli.main(["--leads", str(path), "triage", lead_id,
                     "--go", "--tier", "2", "--reason", "有新角度",
                     *PASS_CLASSIFICATION_ARGS]) == 0
    assert cli.main(["--leads", str(path), "advance", lead_id, "researching"]) == 0

    store = leads.load(path)
    assert store["leads"][lead_id]["status"] == "researching"
    assert store["leads"][lead_id]["triage"]["decision"] == "go"
    classification = store["leads"][lead_id]["triage"]["classification"]
    assert classification["content_type"] == "structural_fact"
    assert classification["decision_impact"] == "structure_change"
    assert classification["classified_by"] == "triage_semantic_v1"
    assert classification["reason"] == "有新角度"


def test_triage_pass_requires_structured_classification(tmp_path, capsys) -> None:
    path = tmp_path / "pending_leads.json"
    lead_id = _seed(path)

    assert cli.main([
        "--leads", str(path), "triage", lead_id,
        "--go", "--tier", "2", "--reason", "有新角度",
    ]) == 1
    assert leads.load(path)["leads"][lead_id]["status"] == "pending"
    assert "PASS 必須同時指定" in capsys.readouterr().err


def test_capital_commitment_requires_payment_direction(tmp_path, capsys) -> None:
    path = tmp_path / "pending_leads.json"
    lead_id = _seed(path)

    assert cli.main([
        "--leads", str(path), "triage", lead_id,
        "--go", "--tier", "2", "--reason", "長約",
        "--content-type", "capital_commitment",
        "--decision-impact", "candidate_set",
    ]) == 1
    assert leads.load(path)["leads"][lead_id]["status"] == "pending"
    assert "payment_direction" in capsys.readouterr().err


def test_illegal_advance_returns_nonzero_and_does_not_persist(tmp_path) -> None:
    path = tmp_path / "pending_leads.json"
    lead_id = _seed(path)

    # pending 不能直接 applied
    assert cli.main(["--leads", str(path), "advance", lead_id, "applied"]) == 1
    assert leads.load(path)["leads"][lead_id]["status"] == "pending"


def test_list_status_filter_and_counts(tmp_path, capsys) -> None:
    path = tmp_path / "pending_leads.json"
    lead_id = _seed(path)
    cli.main(["--leads", str(path), "triage", lead_id,
              "--no-go", "--tier", "4", "--reason", "純社群猜測"])
    capsys.readouterr()  # flush triage 的成功訊息

    cli.main(["--leads", str(path), "counts"])
    counts = json.loads(capsys.readouterr().out.strip())
    assert counts == {"triaged_no_go": 1}

    assert cli.main(["--leads", str(path), "list", "--status", "pending", "--json"]) == 0
    assert json.loads(capsys.readouterr().out.strip()) == []


def test_harvest_health_only_lists_latest_unresolved_failures(tmp_path, capsys) -> None:
    path = tmp_path / "pending_leads.json"
    store = leads.empty_store()
    leads.record_run(
        store,
        source="edgar:AXTI",
        result="fetch_failed",
        new=0,
        failure_class="access_blocked",
    )
    leads.record_run(store, source="edgar:AXTI", result="ok", new=1)
    leads.record_run(
        store,
        source="customer_ir:casela",
        result="fetch_failed",
        new=0,
        failure_class="tls_failure",
    )
    leads.save(store, path)

    assert cli.main(["--leads", str(path), "harvest-health"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert [row["source"] for row in rows] == ["customer_ir:casela"]


def test_trace_backlog_keeps_legacy_parked_trace_visible(tmp_path, capsys) -> None:
    path = tmp_path / "pending_leads.json"
    store = leads.empty_store()
    lead_id, _ = leads.register(
        store, source="x:test", url="https://x.com/test/status/trace", title="券商截圖"
    )
    leads.advance(
        store,
        lead_id,
        "parked",
        ref={"parked_reason": "trace_backlog_after_bounded_search"},
    )
    leads.save(store, path)

    assert cli.main(["--leads", str(path), "trace-backlog"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert rows == [{
        "lead_id": lead_id,
        "title": "券商截圖",
        "url": "https://x.com/test/status/trace",
        "trace_status": "unstructured",
        "next_trigger": "unspecified",
        "attempts_ref": None,
        "requires_user": False,
        "lane": "event_or_scheduled_pq1",
        # 這筆正是「有入口沒出口」的樣本：不需人工 authority，也沒有任何 Event Watch
        # 在等它。[321] 起等待狀態的 authority 是 registry——沒有 watch 就沒有到期日
        # 會讓它現形，這是四種 wake_state 裡唯一真正的黑洞。
        "wake_state": "unwatched",
        "wake_state_reason": (
            "沒有對應的 Event Watch：不會被任何事件喚醒，也沒有到期日會讓它現形。"
            "需建立 watch 或改設 trace_requires_user"
        ),
        "watch_id": None,
        "expires": None,
        "poll_eligible": False,
        "auto_trigger_reachable": False,
        "unreachable_reason": (
            "沒有對應的 Event Watch：不會被任何事件喚醒，也沒有到期日會讓它現形。"
            "需建立 watch 或改設 trace_requires_user"
        ),
        "review_title": None,
        "review_hint": None,
        # 2026-10-30 缺 X 三分法：文件請求的管道五鍵（lead refs 沒寫就是 None）。
        "review_company": None,
        "review_channel": None,
        "review_search": None,
        "review_window": None,
        "review_flips_state": None,
        # 具名標的：讓「新 lead 是否與此 parked 有關」可確定性比對，
        # 不必每次重讀 next_trigger 自由文字。此例文字無 cashtag 故為空。
        "entities": [],
    }]


def test_trace_requeue_preserves_triage_receipt_and_returns_to_pq1(tmp_path) -> None:
    path = tmp_path / "pending_leads.json"
    store = leads.empty_store()
    lead_id, _ = leads.register(
        store, source="x:test", url="https://x.com/test/status/paywall"
    )
    leads.triage(store, lead_id, go=True, tier=4, reason="先追原報告")
    leads.advance(store, lead_id, "parked", ref={
        "trace_status": "isolated_tier_3",
        "trace_requires_user": "true",
    })

    lead = leads.requeue_trace(
        store,
        lead_id,
        trigger="user_go",
        reason="使用者提供合法 access，重排 pq1",
        requeued_at="2026-07-29T00:00:00+00:00",
    )

    # 2026-09-26（Phase 2 Step 2.9b）：排回不寫 triage——原始那一筆一字不動，排回另記在 `requeued`。
    assert lead["status"] == "triaged_go"
    assert lead["triage"]["reason"] == "先追原報告"
    assert lead["triage"]["decided_at"] != "2026-07-29T00:00:00+00:00"
    assert "triage_history" not in lead
    assert lead["requeued"] == [{"at": "2026-07-29T00:00:00+00:00", "from_status": "parked", "trigger": "user_go",
                                 "reason": "使用者提供合法 access，重排 pq1", "watch_id": None,
                                 "user_requested": True}]
    # 使用者觸發的排回仍是「使用者指定」（旗標從 triage 搬到 requeued，排序讀得到）
    from engine_b import priority
    assert priority.rank_lead(lead).user_authority == 0


def test_trace_requeue_leaves_classification_to_its_consumer_and_never_rejudges() -> None:
    """2026-08-27 XFAB 迴歸的新接法（Phase 2 Step 2.9b，Phase 1 待決 #14＋#17）：排回不寫 triage，
    所以 history 裡的分類不再由排回偷偷搬回來——缺分類的排回 lead 由分類健康審查**單獨標出並指出 consumer**
    （INV-4），history 有 receipt 的走 backfill 的確定性還原；**不重判 go／no_go**。"""
    import importlib.util
    from pathlib import Path as _P

    store = leads.empty_store()
    lead_id, _ = leads.register(
        store, source="x:test", url="https://x.com/test/status/xfab"
    )
    leads.triage(store, lead_id, go=True, tier=4, reason="舊 active receipt")
    leads.advance(store, lead_id, "parked", ref={
        "trace_status": "partial",
        "trace_requires_user": "false",
    })
    old_receipt = {
        "content_type": "structural_fact",
        "decision_impact": "candidate_set",
        "classified_by": "semantic_v1",
        "classified_at": "2026-08-21T00:00:00+00:00",
        "reason": "X-FAB 可能新增 CPO 候選",
    }
    store["leads"][lead_id]["triage_history"] = [{
        "status": "parked",
        "triage": {"classification": old_receipt},
    }]

    lead = leads.requeue_trace(
        store,
        lead_id,
        trigger="event_watch:ew_0042",
        reason="新一手事件觸發 bounded retry",
    )

    assert "classification" not in lead["triage"] and lead["triage"]["reason"] == "舊 active receipt"
    assert lead["requeued"][-1]["watch_id"] == "ew_0042"
    gaps = leads.classification_gaps(store)
    assert [g["lead_id"] for g in gaps] == [lead_id]
    assert gaps[0]["requeued"] is True and gaps[0]["restorable_from_history"] is True
    assert "backfill_lead_classification.py --apply" in gaps[0]["consumer"]

    # consumer 真的接得住：backfill 的 history 還原（確定性、不需要 LLM）補回分類，go／no_go 不動
    spec = importlib.util.spec_from_file_location(
        "backfill", _P(__file__).resolve().parents[1] / "scripts" / "backfill_lead_classification.py")
    backfill = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(backfill)
    assert backfill._restore_active_history(store, now="2026-09-26T00:00:00+00:00") == 1
    assert lead["triage"]["classification"]["decision_impact"] == "candidate_set"
    assert lead["triage"]["decision"] == "go" and leads.classification_gaps(store) == []


def test_requeued_lead_keeps_its_original_classification_for_pq1_ordering() -> None:
    """L11-6 ④：排序讀 `triage.classification`——排回不碰 triage，原始分類照讀，不進缺口、不被 withheld。"""
    from engine_b import priority

    store = leads.empty_store()
    lead_id, _ = leads.register(store, source="x:test", url="https://x.com/test/status/keep")
    leads.triage(store, lead_id, go=True, tier=2, reason="原始 PASS", classification=PASS_CLASSIFICATION)
    leads.advance(store, lead_id, "parked", ref={"trace_status": "partial", "trace_requires_user": "false"})
    before = dict(store["leads"][lead_id]["triage"])
    lead = leads.requeue_trace(store, lead_id, trigger="event_watch:ew_2", reason="重排")
    assert lead["triage"] == before
    assert leads.classification_gaps(store) == []
    assert priority.rank_lead(lead).decision_impact == priority.rank_lead(
        {"triage": {"classification": PASS_CLASSIFICATION}}).decision_impact


def test_requeued_lead_without_any_receipt_points_at_semantic_backfill() -> None:
    store = leads.empty_store()
    lead_id, _ = leads.register(store, source="x:test", url="https://x.com/test/status/none")
    leads.triage(store, lead_id, go=True, tier=4, reason="沒有分類的舊 PASS")
    leads.advance(store, lead_id, "parked", ref={"trace_status": "partial", "trace_requires_user": "false"})
    leads.requeue_trace(store, lead_id, trigger="event_watch:ew_1", reason="重排")
    gap = leads.classification_gaps(store)[0]
    assert gap["requeued"] is True and gap["restorable_from_history"] is False
    assert "--from-json" in gap["consumer"] and "不重判" in gap["consumer"]


def test_advance_records_ref(tmp_path) -> None:
    path = tmp_path / "pending_leads.json"
    lead_id = _seed(path)
    cli.main(["--leads", str(path), "triage", lead_id, "--go", "--tier", "2", "--reason", "x",
              *PASS_CLASSIFICATION_ARGS])
    cli.main(["--leads", str(path), "advance", lead_id, "researching",
              "--ref", "research_action_id=ra_abc"])

    store = leads.load(path)
    assert store["leads"][lead_id]["refs"]["research_action_id"] == "ra_abc"


def test_annotate_records_refs_without_changing_parked_status(tmp_path, capsys) -> None:
    path = tmp_path / "pending_leads.json"
    lead_id = _seed(path)
    cli.main(["--leads", str(path), "advance", lead_id, "parked"])
    capsys.readouterr()

    assert cli.main([
        "--leads", str(path), "annotate", lead_id,
        "--ref", "outcome=official_audio_obtained",
        "--ref", "asr_timestamp=00:08:38-00:09:10",
    ]) == 0

    lead = leads.load(path)["leads"][lead_id]
    assert lead["status"] == "parked"
    assert lead["refs"] == {
        "outcome": "official_audio_obtained",
        "asr_timestamp": "00:08:38-00:09:10",
    }
    assert "status=parked" in capsys.readouterr().out


def test_annotate_rejects_malformed_ref_without_persisting(tmp_path) -> None:
    path = tmp_path / "pending_leads.json"
    lead_id = _seed(path)

    assert cli.main([
        "--leads", str(path), "annotate", lead_id, "--ref", "missing-separator",
    ]) == 1
    assert leads.load(path)["leads"][lead_id]["refs"] == {}


def test_triage_stores_priority_flags(tmp_path) -> None:
    path = tmp_path / "pending_leads.json"
    lead_id = _seed(path)
    cli.main(["--leads", str(path), "triage", lead_id, "--go", "--tier", "3",
              "--reason", "反證", "--contradiction", "--novelty",
              *PASS_CLASSIFICATION_ARGS])
    tri = leads.load(path)["leads"][lead_id]["triage"]
    assert tri["priority_flags"]["contradiction"] is True
    assert tri["priority_flags"]["novelty"] is True
    assert tri["priority_flags"].get("independent_source", False) is False


def test_campaign_triage_passes_selected_and_filters_rest_atomically(
    tmp_path, capsys
) -> None:
    path = tmp_path / "leads.json"
    store = leads.empty_store()
    selected, _ = leads.register(
        store, source="x:test", url="https://x.com/test/status/11"
    )
    filtered, _ = leads.register(
        store, source="x:test", url="https://x.com/test/status/12"
    )
    outsider, _ = leads.register(
        store, source="x:test", url="https://x.com/test/status/13"
    )
    leads.tag_campaign(store, selected, campaign_id="robotics")
    leads.tag_campaign(store, filtered, campaign_id="robotics")
    leads.save(store, path)

    assert cli.main([
        "--leads", str(path), "triage-campaign",
        "--campaign-id", "robotics", "--go-id", selected,
        "--novelty", "--filter-rest", *PASS_CLASSIFICATION_ARGS,
    ]) == 0

    reloaded = leads.load(path)["leads"]
    assert reloaded[selected]["status"] == "triaged_go"
    assert reloaded[selected]["triage"]["priority_flags"] == {
        "novelty": True,
        "user_requested": True,
    }
    assert reloaded[filtered]["status"] == "triaged_no_go"
    assert reloaded[outsider]["status"] == "pending"
    receipt = json.loads(capsys.readouterr().out)
    assert receipt == {"campaign_id": "robotics", "filtered": 1, "passed": 1}


def _routine_with_limit(tmp_path, limit: int = 5) -> str:
    """給 drain 測試一份**自己的** `daily_routine.json`。

    ⚠ 2026-09-17 實測：這四條 drain 測試原本不帶 `--routine-config`，於是隱含讀 production 的
    `config/daily_routine.json`。Phase 2 Step 2.2 把 `drain_limit_per_run` 改成 0（D12：daily 不做研究）
    之後它們立刻全紅——**它們測的是 drain 的排序與 fail-closed，不是當天的 production 預算**。
    修法是讓測試自帶輸入，不是把 production 值改回去（那會讓 config 被測試綁架）。
    """
    import json as _json

    path = tmp_path / "daily_routine_for_test.json"
    path.write_text(_json.dumps({
        "schema_version": "1",
        "pq1": {
            "drain_limit_per_run": limit,
            "tracked_ticker_sources": {
                "thesis_lifecycle": True,
                "decision_cohorts": True,
                "theme_core_companies": False,
            },
        },
    }), encoding="utf-8")
    return str(path)

def test_drain_lists_triaged_go_and_researching_by_priority(tmp_path, capsys) -> None:
    from engine_b import event_watch as ew
    ew.save_watches({"schema_version": 1, "watches": []})
    path = tmp_path / "pending_leads.json"
    store = leads.empty_store()
    a, _ = leads.register(store, source="edgar:AAOI", url="https://x.io/a")
    b, _ = leads.register(store, source="edgar:COHR", url="https://x.io/b")
    c, _ = leads.register(store, source="edgar:LITE", url="https://x.io/c")
    leads.triage(
        store, a, go=True, tier=4, reason="弱",
        classification={"content_type": "financial_fact", "decision_impact": "confidence_only"},
    )
    leads.triage(
        store, b, go=True, tier=1, reason="強",
        priority_flags={"contradiction": True},
        classification=PASS_CLASSIFICATION,
    )
    leads.triage(store, c, go=False, tier=4, reason="no")  # no-go 不該進 drain
    leads.save(store, path)

    assert cli.main(["--leads", str(path), "drain", "--json",
                     "--routine-config", _routine_with_limit(tmp_path)]) == 0
    out = json.loads(capsys.readouterr().out.strip())
    sources = [item["lead"]["source"] for item in out]
    assert "edgar:LITE" not in sources  # no-go 排除
    assert sources[0] == "edgar:COHR"  # 最高 priority 在前
    assert set(sources) == {"edgar:COHR", "edgar:AAOI"}


def test_drain_preserves_questions_by_lead_across_resume(tmp_path, capsys) -> None:
    """同標題或順序變更時，主對話仍能核回各自的原句和初篩問題。"""
    from engine_b import event_watch as ew
    ew.save_watches({"schema_version": 1, "watches": []})
    path = tmp_path / "pending_leads.json"
    store = leads.empty_store()
    expected = {}
    for name, raw, question in [
        ("a", "訂單上修，另提到多通道共用光源。", "共用雷射是否減少每通道用量？"),
        ("b", "報價調高，另提到分開執行兩段推論。", "前後段能否由不同架構負責？"),
    ]:
        key, _ = leads.register(store, source="x:test", url=f"https://example.org/{name}",
                                title="供應商近況", raw_text=raw)
        leads.triage(store, key, go=True, tier=1, reason=question, classification=PASS_CLASSIFICATION.copy())
        expected[key] = raw, question
    first = next(iter(expected))
    leads.advance(store, first, "researching")
    leads.save(store, path)
    for phase in ("both", "after"):
        assert cli.main(["--leads", str(path), "drain", "--limit", "12", "--json",
                         "--routine-config", _routine_with_limit(tmp_path)]) == 0
        rows = json.loads(capsys.readouterr().out)
        batch = [r["lead"] for r in rows if r["kind"] == "lead"]
        assert len(batch) == len(expected)
        assert {x["lead_id"]: (x["raw_text"], x["triage"]["reason"]) for x in batch} == expected
        if phase == "both":
            leads.advance(store, first, "parked", ref={"parked_reason": "模擬已處理的前一題",
                                                       "trace_status": "partial", "trace_requires_user": "false"})
            leads.save(store, path)
            del expected[first]


def test_drain_resumes_researching_leads(tmp_path, capsys) -> None:
    path = tmp_path / "pending_leads.json"
    store = leads.empty_store()
    lead_id, _ = leads.register(store, source="edgar:COHR", url="https://x.io/b")
    leads.triage(
        store, lead_id, go=True, tier=1, reason="x",
        classification=PASS_CLASSIFICATION,
    )
    leads.advance(store, lead_id, "researching")  # 中斷在 pq1 中途
    leads.save(store, path)

    cli.main(["--leads", str(path), "drain", "--json",
              "--routine-config", _routine_with_limit(tmp_path)])
    out = json.loads(capsys.readouterr().out.strip())
    # researching（中斷待續）仍要被 drain 撿回
    assert out[0]["lead"]["status"] == "researching"


def test_classification_health_and_drain_withhold_active_gap(tmp_path, capsys) -> None:
    path = tmp_path / "pending_leads.json"
    store = leads.empty_store()
    missing, _ = leads.register(store, source="x:test", url="https://x.io/missing")
    ready, _ = leads.register(store, source="x:test", url="https://x.io/ready")
    # 低階 API 保留 legacy 相容；production health／drain 必須讓缺口顯形並 withheld。
    leads.triage(store, missing, go=True, tier=1, reason="legacy")
    leads.triage(
        store, ready, go=True, tier=4, reason="classified",
        classification=PASS_CLASSIFICATION,
    )
    leads.save(store, path)

    assert cli.main(["--leads", str(path), "classification-health"]) == 2
    health = json.loads(capsys.readouterr().out)
    assert health["status"] == "error"
    assert [item["lead_id"] for item in health["items"]] == [missing]

    assert cli.main([
        "--leads", str(path), "drain", "--json",
        "--routine-config", _routine_with_limit(tmp_path),
    ]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert [row["lead"]["lead_id"] for row in rows if row["kind"] == "lead"] == [ready]
    withheld = [row for row in rows if row["kind"] == "withheld_unclassified_lead"]
    assert withheld[0]["health"]["lead_id"] == missing


def test_default_priority_list_fails_closed_when_holdings_are_unavailable(
    tmp_path, capsys, monkeypatch
) -> None:
    path = tmp_path / "pending_leads.json"
    leads.save(leads.empty_store(), path)
    monkeypatch.setattr(leads, "DEFAULT_LEADS_PATH", path)

    def fail_held(*, strict: bool = False):
        assert strict is True
        raise cli.PriorityContextError("無法載入 Google Sheet 持股 context")

    monkeypatch.setattr(cli, "_held", fail_held)

    assert cli.main([
        "--leads", str(path), "list", "--by-priority",
    ]) == 2
    assert "pq1 priority context 無法讀取" in capsys.readouterr().err


def test_consume_fired_cli_requeues_and_persists_both_stores(tmp_path, capsys) -> None:
    """段 1 的 consumer 是一條命令：讀 leads＋registry，寫回兩邊，印 receipt。"""
    from engine_b import event_watch as ew

    path = tmp_path / "pending_leads.json"
    store = leads.empty_store()
    parked_id, _ = leads.register(store, source="x:old", url="https://x.com/old/status/7",
                                  title="Waiting for $AXTI primary source")
    leads.triage(store, parked_id, go=True, tier=4, reason="需要追原文",
                 decided_at="2026-08-01T00:00:00+00:00")
    leads.advance(store, parked_id, "parked", ref={
        "parked_reason": "目前只有 tier 3 轉述",
        "trace_status": "isolated_tier_3",
        "trace_next_trigger": "下一份一手文件",
        "trace_requires_user": "false",
    })
    leads.save(store, path)
    data = ew.load_watches()
    watch = next(w for w in data["watches"] if w.get("wake_lead") == parked_id)
    watch["status"] = "fired"
    watch["woken_by"] = {"kind": "related_entity_signal", "lead_id": "lead_event",
                         "shared_entities": ["AXTI"], "at": "2026-09-08T00:00:00+00:00"}
    ew.save_watches(data)

    assert cli.main(["--leads", str(path), "consume-fired", "--dry-run"]) == 0
    dry = json.loads(capsys.readouterr().out)
    assert dry["dry_run"] is True and dry["requeued"] == [parked_id]
    assert leads.load(path)["leads"][parked_id]["status"] == "parked"   # dry-run 不寫

    assert cli.main(["--leads", str(path), "consume-fired"]) == 0
    receipt = json.loads(capsys.readouterr().out)
    assert receipt["requeued"] == [parked_id]
    assert leads.load(path)["leads"][parked_id]["status"] == "triaged_go"
    assert ew.load_watches()["watches"][0]["status"] == "active"


def test_drain_prints_segment_counters_and_lists_fired_hypothesis_checks(tmp_path, capsys) -> None:
    from engine_b import event_watch as ew

    path = tmp_path / "pending_leads.json"
    store = leads.empty_store()
    leads.register(store, source="x:new", url="https://x.io/pending")   # pending → 段 0
    leads.save(store, path)
    ew.save_watches({"schema_version": 1, "watches": [
        {"watch_id": "ew_h", "status": "fired", "kind": "fact_verification",
         "hypothesis_ref": "hyp_1", "fact": "TSMC 3Q26 COUPE 出貨量", "entities": ["TSM"],
         "expires": "2027-01-01", "woken_by": {}},
        {"watch_id": "ew_l", "status": "fired", "kind": "related_entity_signal",
         "wake_lead": "lead_x", "entities": ["X"], "expires": "2027-01-01", "woken_by": {}},
    ]})

    assert cli.main(["--leads", str(path), "drain"]) == 0
    out = capsys.readouterr().out
    assert "段0 pending 分流 1" in out
    assert "lead 型 1" in out and "假設對照 1" in out
    assert "ew_h" in out and "COUPE" in out

    assert cli.main(["--leads", str(path), "drain", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    fired_rows = [r for r in rows if r["kind"] == "fired_watch_pending"]
    assert {r["target"] for r in fired_rows} == {"lead", "hypothesis"}


def test_drain_prints_closure_line_and_says_unread_when_no_artifacts(tmp_path, capsys, monkeypatch) -> None:
    """段 5（每檔閉環）一行：artifact 目錄空的時候要說「未讀到」，不能印 0。"""
    monkeypatch.setenv("STOCKBOT_APP_ARTIFACT_DIR", str(tmp_path / "empty_app"))
    path = tmp_path / "pending_leads.json"
    leads.save(leads.empty_store(), path)
    assert cli.main(["--leads", str(path), "drain"]) == 0
    out = capsys.readouterr().out
    assert "段5 每檔閉環：未讀到" in out
    assert "到終局 0" not in out


def test_advance_and_annotate_parse_string_list_refs_identically(tmp_path) -> None:
    """``--ref`` 的 string_list 解析在 advance 與 annotate 上必須一致。

    先前只有 annotate 認得 registry 登記的 ``string_list``，advance 直接把整串當字串塞進去，
    於是 ``advance --ref onboard_candidate_names=...`` 一律被 registry 擋下——同一個介面、
    同一份 registry、兩種行為（L17：機制的對稱面沒做）。
    """
    path = tmp_path / "pending_leads.json"
    lead_id = _seed(path)
    assert cli.main(["--leads", str(path), "triage", lead_id, "--go", "--tier", "3",
                     "--reason", "t", *PASS_CLASSIFICATION_ARGS]) == 0

    assert cli.main([
        "--leads", str(path), "advance", lead_id, "parked",
        "--ref", "trace_status=not_pursued",
        "--ref", "parked_reason=trace 完成",
        "--ref", "trace_requires_user=no",
        "--ref", "onboard_candidate_names=Furukawa Electric (5801.T); Fujikura (5803.T)",
    ]) == 0
    refs = leads.load(path)["leads"][lead_id]["refs"]
    assert refs["onboard_candidate_names"] == ["Furukawa Electric (5801.T)", "Fujikura (5803.T)"]
    assert refs["parked_reason"] == "trace 完成"

    # JSON 陣列形式（值本身含分號時用）在兩支命令上都要成立。
    assert cli.main([
        "--leads", str(path), "annotate", lead_id,
        "--ref", 'onboard_candidate_names=["A Corp; Ltd", "B Corp"]',
    ]) == 0
    assert leads.load(path)["leads"][lead_id]["refs"]["onboard_candidate_names"] == [
        "A Corp; Ltd", "B Corp",
    ]


def test_drain_limit_zero_selects_nothing_of_every_kind(tmp_path, capsys, monkeypatch) -> None:
    """**`drain_limit_per_run=0` ＝ daily 不做研究（D12），而不是「無上限」。**

    這條取代了 `test_daily_routine_config.py` 原本「0 → ValueError」的斷言。
    原斷言只擋得住有人把 0 寫進 config，擋不住任何一個把 limit 當「沒有上限」用的消費端；
    這一條直接證明 limit=0 時**每一種工作都選不出來**——0 不可能是無上限。

    空跑檢查：把 `_cmd_drain` 的 `lead_batch` 切片改成無上限 → 這條會紅。
    （2026-09-23 Step 0b.4：Decision work order 與 assessment-gap 兩種工作隨研究側退役，kinds 只剩 lead。）
    """
    routine = tmp_path / "daily.json"
    routine.write_text(json.dumps({
        "schema_version": "1",
        "pq1": {
            "drain_limit_per_run": 0,
            "tracked_ticker_sources": {
                "thesis_lifecycle": True,
                "decision_cohorts": True,
                "theme_core_companies": False,
            },
        },
    }), encoding="utf-8")

    path = tmp_path / "pending_leads.json"
    store = leads.empty_store()
    for i in range(5):
        lead_id, _ = leads.register(store, source=f"edgar:T{i}", url=f"https://x.io/{i}")
        leads.triage(
            store, lead_id, go=True, tier=1, reason="強",
            classification=PASS_CLASSIFICATION,
        )
    leads.save(store, path)

    assert cli.main([
        "--leads", str(path), "drain", "--json", "--routine-config", str(routine),
    ]) == 0
    out = json.loads(capsys.readouterr().out.strip())
    selected = [
        row for row in out
        if row.get("kind") in ("lead", "decision_work_order", "assessment_gap_item")
    ]
    assert selected == [], f"limit=0 仍選出了 {len(selected)} 件工作：{selected}"


def test_drain_does_not_call_a_closed_research_layer_an_empty_queue(tmp_path, capsys) -> None:
    """⚠⚠ **「上限為 0」與「真的沒有」不得同形**（L12／L13-2）。

    事發（2026-09-20）：Phase 2（D12）把 `drain_limit_per_run` 歸零讓 daily 不做研究，
    而 drain 一律印「（pq1 佇列已空——無 dispatched work order 或可研究 lead）」。
    當天實測 `drain` 說空、`drain --limit 20` 卻列出 **14 件**——**那句話是假的**。

    代價是具體的：`skills/research-drain/SKILL.md` 逐字規定「順序**只認**
    `engine_b.cli drain` 的輸出」，所以一句假的「已空」會讓整條研究流程靜默停住，
    而且**不會有任何東西變紅**——正是 L13-2 說的「成功與失敗在同一個訊號上同形」。

    ⚠ 這條測試鎖的是**說法**不是**限制**：limit 照舊生效，一件都不會多做。
    """
    path = tmp_path / "pending_leads.json"
    store = leads.empty_store()
    lead_id, _ = leads.register(store, source="edgar:COHR", url="https://x.io/closed")
    leads.triage(store, lead_id, go=True, tier=1, reason="強", classification=PASS_CLASSIFICATION)
    leads.save(store, path)

    assert cli.main(["--leads", str(path), "drain",
                     "--routine-config", _routine_with_limit(tmp_path, limit=0)]) == 0
    out = capsys.readouterr().out
    assert "佇列已空" not in out, "研究層被關掉時說「佇列已空」是假的——那條 lead 還在"
    assert "drain_limit_per_run=0" in out, "要說出為什麼沒有，不是只說沒有"
    assert "1 條" in out, "要印出實際待研究條數，否則讀的人無從分辨兩種情況"
    assert "--limit" in out, "要告訴互動 session 怎麼覆寫"


def test_research_opening_shows_disproof_with_daily_limit_zero(tmp_path, capsys, monkeypatch):
    """照手動及排程開場指令列件。不能靠補查、改 Daily 或讀實際持倉才看見反證。"""
    from crons import scheduled_drain
    from engine_b import event_watch as ew

    monkeypatch.setattr(cli, "_held", lambda **kw: (frozenset(), frozenset()))
    ew.save_watches({"schema_version": 1, "watches": []})
    path = tmp_path / "pending_leads.json"
    store = leads.empty_store()
    for impact in ("confidence_only", "exit_condition"):
        lid, _ = leads.register(store, source="edgar:COHR", url=f"https://example.org/{impact}")
        leads.triage(store, lid, go=True, tier=1, reason="新公告",
                     classification={"content_type": "structural_fact", "decision_impact": impact})
    leads.save(store, path)
    config = _routine_with_limit(tmp_path, limit=0)
    skill = (Path(__file__).resolve().parents[1] / "skills/research-drain/SKILL.md").read_text(encoding="utf8")
    opening = next(line.split("#")[0].strip() for line in skill.splitlines()
                   if line.startswith("& ") and "-m engine_b.cli drain" in line)
    command = opening.split("-m engine_b.cli ")[1].split()
    initial, sep, _ = scheduled_drain.PROMPT.partition("drain --supplements")
    assert command == ["drain", "--limit", "12"]
    assert sep and " -m engine_b.cli " + " ".join(command) in initial
    for args, expected in [(["drain"], []), (command, ["exit_condition", "confidence_only"])]:
        assert cli.main(["--leads", str(path), *args, "--routine-config", config, "--json"]) == 0
        rows = json.loads(capsys.readouterr().out)
        assert [r["lead"]["triage"]["classification"]["decision_impact"]
                for r in rows if r["kind"] == "lead"] == expected


def test_drain_still_says_empty_when_the_queue_is_genuinely_empty(tmp_path, capsys) -> None:
    """**這個機制必須會滅**（L14-4）：真的空的時候照舊說空，否則它就變成恆亮的噪音。"""
    from engine_b import event_watch as ew
    ew.save_watches({"schema_version": 1, "watches": []})
    path = tmp_path / "pending_leads.json"
    leads.save(leads.empty_store(), path)

    assert cli.main(["--leads", str(path), "drain",
                     "--routine-config", _routine_with_limit(tmp_path, limit=5)]) == 0
    out = capsys.readouterr().out
    assert "佇列已空" in out
    assert "drain_limit_per_run=0" not in out


def test_find_needs_every_term_ignores_case_and_never_calls_zero_hits_absent(tmp_path, capsys) -> None:
    """線索帳關鍵字查詢（唯讀；2026-12-14 找帳號的貼文對庫用）：每個字都要出現、不分大小寫、比到理由與 refs；
    0 則照實說「這幾個字沒出現」，不說庫裡沒有這件事（L11⑤）。查完線索帳一個位元組都不變。"""
    path = tmp_path / "pending_leads.json"
    store = leads.empty_store()
    first, _ = leads.register(store, source="web_radar:power", url="https://x.io/sst",
                              title="Heron Power 固態變壓器供貨協議", published_at="2026-11-02")
    second, _ = leads.register(store, source="edgar:COHR", url="https://x.io/cohr", title="COHR 8-K",
                               published_at="2026-11-20")
    leads.annotate_refs(store, second, refs={"parked_reason": "等 Heron 的下一份文件"})
    leads.save(store, path)
    before = path.read_bytes()

    assert cli.main(["--leads", str(path), "find", "heron"]) == 0
    out = capsys.readouterr().out
    assert out.index(second) < out.index(first)                  # 新的在前（固定順序，不是相關度）
    assert "命中 2 則" in out and "線索帳共 2 則" in out
    assert cli.main(["--leads", str(path), "find", "HERON", "固態變壓器"]) == 0
    out = capsys.readouterr().out
    assert first in out and second not in out and "命中 1 則" in out
    assert cli.main(["--leads", str(path), "find", "heron", "--limit", "1"]) == 0
    out = capsys.readouterr().out
    assert second in out and first not in out and "命中 2 則（只列最新 1 則）" in out
    assert cli.main(["--leads", str(path), "find", "沒有這個字"]) == 0
    out = capsys.readouterr().out
    assert "命中 0 則" in out and "不等於庫裡沒有這件事" in out
    assert path.read_bytes() == before

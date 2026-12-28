"""截圖假設層測試（docs/brainstorms/2026-08-31-unverified-screenshot-leads-requirements.md）。"""

from copy import deepcopy
from datetime import date
import json

import pytest

from engine_b import hypotheses as hy
from query.bottleneck import render_what_if, structure_table


def _fresh():
    return {"schema_version": 1, "hypotheses": [], "source_credibility": {}}


@pytest.mark.parametrize("status", ["active", "expired"])
def test_date_reminder_drains_to_one_full_question_without_writes(status, tmp_path, capsys, monkeypatch):
    from engine_b import cli, event_watch as ew, leads

    data = _fresh()
    text = "未證實的供貨假設。" * 12 + "待確認有沒有揭露晶粒供應商"
    hyp = hy.add_hypothesis(data, source_handle="@local", expires="2026-12-24", statement=text)
    hyp["status"] = status
    hy.add_hypothesis(data, source_handle="@other", expires="2026-10-01", statement="不相關")
    before = deepcopy(data)
    monkeypatch.setattr(hy, "load_store", lambda: data)
    monkeypatch.setattr(hy, "save_store", lambda *_: pytest.fail("查題不得寫回"))
    book = {"schema_version": 1, "watches": []}
    watch = ew.add_watch(book, kind="date", until="2027-03-24", expires="2027-04-23",
                         today=date(2026, 12, 25), hypothesis_ref=hyp["hypothesis_id"])
    assert not ew.check_watches(book, today=date(2027, 3, 23))
    assert len(ew.check_watches(book, today=date(2027, 3, 24))) == 1
    ew.save_watches(book)
    monkeypatch.setattr(ew, "save_watches", lambda *_: pytest.fail("查題不得收掉等待"))
    path = tmp_path / "leads.json"
    leads.save(leads.empty_store(), path)
    args = ["--leads", str(path), "drain"]
    assert cli.main(args) == 0
    output = capsys.readouterr().out
    assert watch["watch_id"] in output and "hypotheses question" in output and text not in output
    assert cli.main([*args, "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    pending, = [r["watch"] for r in rows if r.get("target") == "hypothesis"]
    assert pending == {"watch_id": watch["watch_id"]}
    for _ in range(2):
        assert hy.main(["question", pending["watch_id"]]) == 0
        assert json.loads(capsys.readouterr().out) == {
            **pending, "kind": "date", "fact": "", "hypothesis_id": hyp["hypothesis_id"],
            "statement": text, "status": status, "expires": "2026-12-24"}
    assert before == data and ew.load_watches() == book
    assert not ew.check_watches(book, today=date(2027, 3, 25))
    assert watch["status"] == "fired"


@pytest.mark.parametrize("problem", ["missing", "duplicate", "empty", "wrong_target", "consumed",
                                     "no_ref", "bad_fact", "duplicate_watch"])
def test_question_refuses_unmatched_watch_without_falling_back_to_fact(problem, monkeypatch, capsys):
    from engine_b import event_watch as ew

    data = _fresh()
    hyp = hy.add_hypothesis(data, source_handle="@local", expires="2027-01-01", statement="原題")
    watch = {"watch_id": "w", "status": "fired", "kind": "fact_verification",
             "fact": "觸發條件", "hypothesis_ref": hyp["hypothesis_id"]}
    monkeypatch.setattr(hy, "load_store", lambda: data)
    ew.save_watches({"schema_version": 1, "watches": [watch]})
    assert hy.main(["question", "w"]) == 0
    row = json.loads(capsys.readouterr().out)
    assert (row["fact"], row["statement"]) == ("觸發條件", "原題")
    if problem == "missing":
        watch["hypothesis_ref"] = "oa_other"
    elif problem == "duplicate":
        data["hypotheses"].append(hyp.copy())
    elif problem == "empty":
        hyp["statement"] = " "
    elif problem == "wrong_target":
        watch["wake_lead"] = "lead_1"
    elif problem == "consumed":
        watch["status"] = "consumed"
    elif problem == "bad_fact":
        watch["fact"] = {"note": "不可當題文"}
    elif problem == "no_ref":
        watch["hypothesis_ref"] = ""
    watches = [watch, watch.copy()] if problem == "duplicate_watch" else [watch]
    ew.save_watches({"schema_version": 1, "watches": watches})
    with pytest.raises(SystemExit) as exc:
        hy.main(["question", "w"])
    assert exc.value.code == 2 and not capsys.readouterr().out


def test_add_requires_source_and_expiry():
    data = _fresh()
    with pytest.raises(hy.HypothesisError):
        hy.add_hypothesis(data, source_handle="", expires="2027-01-01", statement="x")
    with pytest.raises(hy.HypothesisError):
        hy.add_hypothesis(data, source_handle="@a", expires="", statement="x")
    with pytest.raises(hy.HypothesisError):
        hy.add_hypothesis(
            data, source_handle="@a", expires="2027-01-01", statement="x",
            edges=[{"src_id": "co:x"}],
        )


def test_expire_and_credibility_ledger():
    data = _fresh()
    h1 = hy.add_hypothesis(
        data, source_handle="@leaker", expires="2026-09-01", statement="a",
    )
    h2 = hy.add_hypothesis(
        data, source_handle="@leaker", expires="2027-01-01", statement="b",
    )
    assert hy.expire_stale(data, today=date(2026, 9, 2)) == 1
    assert data["hypotheses"][0]["status"] == "expired"
    # expired 仍可事後驗證（遲到的一手）
    hy.record_verification(data, h1["hypothesis_id"], outcome="hit", receipt="doc:x")
    hy.record_verification(data, h2["hypothesis_id"], outcome="miss", receipt="doc:y")
    ledger = data["source_credibility"]["@leaker"]
    assert ledger == {"hits": 1, "misses": 1}
    # 已終態不可重複驗證
    with pytest.raises(hy.HypothesisError):
        hy.record_verification(data, h1["hypothesis_id"], outcome="hit", receipt="doc:z")


def test_overlay_shape_and_isolation():
    data = _fresh()
    hy.add_hypothesis(
        data, source_handle="@s", expires="2027-01-01", statement="x supplies y",
        edges=[{"src_id": "co:x", "relation": "supplies_to", "dst_id": "tech:y",
                "attributes": {"substitutability": 5, "sole_source": True}}],
    )
    rows = hy.overlay_assertions(data)
    assert len(rows) == 1
    assert rows[0]["origin"] == hy.HYPOTHESIS_ORIGIN
    assert rows[0]["source_type"] == "hypothesis"
    # refuted/expired 的不再疊加
    data["hypotheses"][0]["status"] = "refuted"
    assert hy.overlay_assertions(data) == []


from tests.test_structure_table import _FakeRegistry as _Reg


def _assertion(src, dst, sub, origin="Acme", relation="supplies_to"):
    import json as _json
    return {
        "src": src, "relation": relation, "dst": dst,
        "attributes": _json.dumps({"substitutability": sub}),
        "confidence": 0.8, "origin": origin, "source_type": "transcript",
    }


def test_what_if_diff_detects_structural_change():
    registry = _Reg()
    base_rows = [
        _assertion("co:a", "tech:t1", 5),
        _assertion("co:b", "tech:t2", 4),
    ]
    baseline = structure_table(base_rows, registry, quotes_by_assertion={})
    data = _fresh()
    hy.add_hypothesis(
        data, source_handle="@s", expires="2027-01-01", statement="c is the real choke",
        edges=[{"src_id": "co:c", "relation": "supplies_to", "dst_id": "tech:t3",
                "attributes": {"substitutability": 5, "sole_source": True}}],
    )
    hyp_rows = hy.overlay_assertions(data)
    overlaid = structure_table(base_rows + hyp_rows, registry, quotes_by_assertion={})
    text = render_what_if(baseline, overlaid, hyp_rows)
    # ⚠ 2026-09-23（Step 0b.3）：排序退役，what-if 比的是表上的事實（新列／錨可達性／sub），不是名次。
    assert "co:c" in text and "新進結構表" in text and "名次" not in text
    # 無變化情境
    text_same = render_what_if(baseline, baseline, hyp_rows)
    assert "無變化" in text_same

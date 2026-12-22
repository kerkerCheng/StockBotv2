"""逐件判定指令與實際落帳的原件必須一致。所有寫入限於測試資料。"""
from copy import deepcopy

import pytest

from engine_b import event_watch as ew, leads
from test_announcement_category import _mops_lead
from test_semantic_watch import _two_docs
from test_wake_screen import _reading_watch


def item(kind, name, docs):
    w = _reading_watch("pending")
    if kind == "judge":
        w.pop("wake_reading")
        w.update(kind=ew.SEMANTIC_KIND, condition="是否增加採購")
    w.update(watch_id=name, consumed_leads=list(docs))
    w["woken_by"].update(lead_id=docs[0], matched=list(docs), at="2026-12-01T00:00:00+00:00")
    return w


@pytest.fixture
def isolated(monkeypatch):
    data = {"watches": []}
    writes = []
    store = {k: _mops_lead() for k in ("L1", "L2")}
    monkeypatch.setattr(ew, "load_watches", lambda: deepcopy(data))
    monkeypatch.setattr(ew, "save_watches", lambda changed: writes.append(data.update(changed)))
    monkeypatch.setattr(ew, "_leads_store", lambda: store)
    monkeypatch.setattr(leads, "load", lambda: {"leads": store})
    monkeypatch.setattr("engine_b.impact.pending_owners", lambda _: {})
    return data, writes


NO = ["--touches", "no", "--note", "這份公告只說明申報作業"]


@pytest.mark.parametrize("kind", ["judge", "wake-judge"])
def test_retry_must_not_move_on_to_a_sibling(kind, isolated, capsys):
    data, writes = isolated
    data["watches"] = [item(kind, "w1", ["L1", "L2"])]
    queue = "semantic-queue" if kind == "judge" else "wake-queue"
    assert ew.main([queue]) == 0
    assert f"{kind} w1 --lead L1 " in capsys.readouterr().out
    assert ew.main([kind, "w1", *NO]) == 2
    assert "--lead" in capsys.readouterr().err and not writes
    cmd = [kind, "w1", "--lead", "L1", *NO]
    assert ew.main([*cmd, "--lead", "L2"]) == 2 and not writes
    assert ew.main([*cmd, "--lead", "L1"]) == 2 and not writes
    assert ew.main(cmd) == 0
    assert ew.main([queue]) == 0
    assert f"{kind} w1 --lead L2 " in capsys.readouterr().out
    assert ew.main(cmd) == 2
    assert ew.main([kind, "w1", *NO]) == 2
    assert ew.pending_leads(data["watches"][0]) == ["L2"]
    assert len(writes) == 1
    assert ew.main([kind, "w1", "--lead", "L2", *NO]) == 0
    assert len(writes) == 2 and data["watches"][0]["status"] == "active"


@pytest.mark.parametrize("kind", ["judge", "wake-judge"])
def test_group_targets_one_file_even_with_matching_titles(kind, isolated, capsys):
    data, writes = isolated
    data["watches"] = [item(kind, "w1", ["L1"]), item(kind, "w2", ["L2"])]
    assert ew.main(["semantic-queue" if kind == "judge" else "wake-queue"]) == 0
    output = capsys.readouterr().out
    for i in (1, 2):
        assert f"{kind} w{i} --lead L{i} " in output
    assert ew.main([kind, "w1", "w2", *NO]) == 2
    assert ew.main([kind, "w1", "w1", "--lead", "L1", *NO]) == 2
    assert not writes
    data["watches"][1] = item(kind, "w2", ["L1"])
    assert ew.main([kind, "w1", "w2", *NO]) == 2
    assert ew.main([kind, "w1", "w2", "--lead", "L1", *NO]) == 0
    assert len(writes) == 1
    assert all(w["status"] == "active" for w in data["watches"])


@pytest.mark.parametrize("kind", ["judge", "wake-judge"])
def test_reactivated_question_needs_current_document(kind, isolated):
    data, writes = isolated
    w = item(kind, "w", ["L2"])
    w["reactivations"] = [{"woken_by": {"lead_id": "L1"}}]
    data["watches"] = [w]
    assert ew.main([kind, "w", *NO]) == 2 and not writes
    assert ew.main([kind, "w", "--lead", "L2", *NO]) == 0
    assert len(writes) == 1


@pytest.mark.parametrize("kind", ["judge", "wake-judge"])
def test_late_document_must_not_be_attributed_to_the_first(kind, monkeypatch, isolated, capsys):
    data, writes = isolated
    _, w, store = _two_docs(at_same_moment=False)
    if kind == "wake-judge":
        w.update(kind="entity_filing_signal", wake_reading="mat:inp_substrate")
        w["woken_by"].update(screen="pending", kind=w["kind"])
        store = {"L1": _mops_lead(), "L2": _mops_lead(subject="本公司受邀參加法人說明會")}
        w["entities"] = store["L2"]["entities"]["company_ids"]
        for doc in store.values():
            doc["triage"] = {"decision": "go", "tier": 1}
    data["watches"] = [w]
    monkeypatch.setattr(ew, "_leads_store", lambda: store)
    monkeypatch.setattr(leads, "load", lambda: {"leads": store})
    assert ew.episode_leads(w) == ["L1"] and "L2" in dict(ew.fresh_matches(w, store))
    assert ew.main(["semantic-queue" if kind == "judge" else "wake-queue"]) == 0
    assert "L2" in capsys.readouterr().out
    argv = [kind, w["watch_id"], "--touches", "yes", "--note", "判的是第二件", "--quote", store["L2"]["title"]]
    assert ew.main(argv) == 2 and not writes
    assert ew.main([*argv, "--lead", "L2"]) == 0
    saved = data["watches"][0]
    receipt = saved["judgment"] if kind == "judge" else saved["wake_judgments"][0]
    assert receipt["lead_id"] == "L2" and "L1" in ew.pending_leads(saved)

"""10F.4 從派工、交接、原文、判定到 9E。預篩只供事後對照。"""
from datetime import datetime
import hashlib
import json

import pytest

from engine_b import cli, event_watch as ew, leads, research_handoff as rh, shadow_measurement as sm
from engine_b import semantic_prescreen as sp
from test_semantic_watch import _fired_semantic, _fresh
from test_settle_shadow import SHADOW

SOURCE = dict(source="mops:1234.TW", url="https://example.org/document")
OLD = "公司設備支出。"
NEW = OLD + "\r\n補充下單數量為三台。"
SECRET = "不該出現在派工的提示"


def setup_round(tmp_path, monkeypatch):
    monkeypatch.setattr(sp, "TEXT_DIR", tmp_path / "semantic_text")
    monkeypatch.setattr(cli, "_held", lambda **kw: (frozenset(), frozenset()))
    store = leads.empty_store()
    lid, _ = leads.register(store, **SOURCE, raw_text=OLD)
    store["leads"][lid].update(status="triaged_no_go", triage={"reason": "other"})
    data = _fresh()
    _fired_semantic(data, 2)
    for w in data["watches"]:
        w["woken_by"]["lead_id"] = lid
        w["consumed_leads"] = [lid]
    data["watches"][1]["source_ref"] = "brief:test#1"
    monkeypatch.setattr(leads, "load", lambda *a, **kw: store)
    return store, data, lid


def prepare(store, data, rid):
    return sp.prepare(data, store["leads"], run_id=rid, text_dir=sp.TEXT_DIR)


def answer(data, batch, n):
    result = {"run_id": batch["run_id"], "flags": [
        dict(watch_id=i["watch_id"], lead_id=i["lead_id"], session_id="test", note=SECRET,
             verdict="likely_unrelated") for i in batch["items"][:n]]}
    summary = sp.apply(data, batch, result, run_id=batch["run_id"], settle=SHADOW)
    assert summary["settle_would"] == n


def handoff(tmp_path, batch):
    day = batch["run_date"]
    at = batch["handoff"]["at"]
    record = dict(run_id=batch["run_id"], date=day, started_at=at, status="running",
                  writer_lock={"released_at": at}, steps=[
                      {"key": k, "status": "ok"} for k in ("10a_prescreen_prepare",
                       "10b_integrity_after_prescreen", "17_finalize")])
    hb = tmp_path / "heartbeat"
    hb.mkdir(exist_ok=True)
    for name, value in [("daily_run", record), ("prescreen_batch", batch)]:
        (hb / f"{name}_{day}.json").write_text(json.dumps(value))
    return rh.current(day, hb)


def test_dispatch_does_not_prime_a_blind_answer(tmp_path, monkeypatch, capsys):
    store, data, lid = setup_round(tmp_path, monkeypatch)
    batch = prepare(store, data, "first")
    cmd = ["--leads", str(tmp_path/"leads"), "drain", "--limit", "12", "--json"]

    def queue():
        ew.save_watches(data)
        before = ew.WATCHES_PATH.read_bytes()
        assert cli.main(cmd) == 0
        rows = json.loads(capsys.readouterr().out)
        assert ew.main(["semantic-queue"]) == 0
        rendered = capsys.readouterr().out
        assert before == ew.WATCHES_PATH.read_bytes()
        assert SECRET not in rendered and "likely_unrelated" not in rendered
        return rows, rendered, handoff(tmp_path, batch)

    baseline = queue()
    answer(data, batch, 2)
    assert queue() == baseline
    assert baseline[0] == [{"kind": "fired_watch_pending", "target": target, "watch": {"watch_id": w["watch_id"]}}
                           for target, w in zip(("disproof", "narrative"), data["watches"])]
    assert ew.main(["judge", data["watches"][0]["watch_id"], "--lead", lid, "--touches", "no", "--note", "尚未具名"]) == 0
    saved = ew.load_watches()
    first, second = saved["watches"]
    assert first["judgments"][0]["saw_prescreen"] is False
    assert sm._judgment(first, lid, datetime.fromisoformat(ew.pair_flag(first, lid)["at"]))[0] == "unrelated"
    ew.mark_prescreen_shown(second, [lid])
    ew.judge(saved, second["watch_id"], touches=False, note="已看", leads=store["leads"])
    assert sm._judgment(second, lid, datetime.fromisoformat(ew.pair_flag(second, lid)["at"]))[0] == "saw_prescreen"


@pytest.mark.parametrize("case,expected", [("changed", "version_changed"), ("same", "overturned"),
    ("missing", "version_unverified"), ("old_flag", "version_unverified"), ("damaged", "version_unverified"),
    ("outside_quote", "version_unverified")])
def test_two_questions_two_rounds_keep_original_comparison(tmp_path, monkeypatch, case, expected):
    store, data, lid = setup_round(tmp_path, monkeypatch)
    w, other = data["watches"]
    batch = prepare(store, data, "first")
    assert len(batch["items"]) == 2
    answer(data, batch, 1)
    flag = ew.pair_flag(w, lid)
    if case == "old_flag":
        flag.pop("text_sha256")
    original = dict(flag)
    live = store["leads"]
    if case == "changed":
        assert leads.register(store, **SOURCE, raw_text=NEW) == (lid, False)
        assert "收件已更新" in ew._document_hint(lid, live[lid])
    batch2 = prepare(store, data, "second")
    assert [i["watch_id"] for i in batch2["items"]] == [other["watch_id"]]
    answer(data, batch2, 1)
    ew.save_watches(data)
    report = handoff(tmp_path, batch2)
    assert report["pairs"] == 1 and report["also_pending"] == {lid: [w["watch_id"]]}
    assert not any(name in json.dumps(report) for name in ("likely_unrelated", "semantic_flag", "settle"))
    if case == "missing":
        (sp.TEXT_DIR/f"{lid}.txt").unlink()
    if case == "damaged":
        (sp.TEXT_DIR/f"{lid}.txt").write_text("different")
    j = ew.judge(data, w["watch_id"], touches=True, note="新的研究結論", leads=live,
                 quote="補充下單數量為三台" if case in ("changed", "outside_quote") else "設備支出")
    assert w["status"] == "consumed" and ew.pair_flag(w, lid) == original
    assert sm._judgment(w, lid, datetime.fromisoformat(flag["at"]))[0] == expected
    totals = ew.settle_shadow(data, settle=SHADOW)
    assert totals["would"] == 2 and totals["independent"] == int(case == "same")
    agreement = ew.prescreen_agreement(data)
    assert agreement["said_unrelated_judged_yes"] == int(case == "same")
    if case != "same":
        assert totals[expected] == agreement[expected] == 1 and not totals["overturned"]
    if case == "changed":
        assert j["judged_text_sha256"] == hashlib.sha256(NEW.encode()).hexdigest()
        assert j["prescreen_text_sha256"] == hashlib.sha256(OLD.encode()).hexdigest()
        ew.judge(data, other["watch_id"], touches=False, note="原問題仍未證實", leads=live)
        assert ew.settle_shadow(data, settle=SHADOW)["independent"] == 1

"""同批與逐件輸出等價，合讀不能把同一等待的另一份文件當成已判。"""
import json
import sys
from copy import deepcopy
from datetime import datetime

import pytest

from crons import focus
from engine_b import cli, event_watch as ew, history_review, impact, leads
from engine_b import research_handoff as rh, semantic_prescreen as sp
from tests.test_phase10_capacity import KEY, row, sample, seal


OTHER = "lead_" + "b" * 32


@pytest.fixture
def cases(monkeypatch, tmp_path):
    folder, texts = tmp_path / "heartbeat", tmp_path / "semantic_text"
    folder.mkdir()
    _, watches, live, _ = sample(monkeypatch, texts)
    live[OTHER] = dict(row(OTHER), url="https://example.org/other")
    watches[0].pop("judgments")
    for w in watches:
        w["woken_by"]["matched"] = [OTHER]
        w["semantic_flags"] = {KEY: {"verdict": "SECRET"}}
    monkeypatch.setattr(sp, "screen_pairs", lambda *_: [
        dict(watch=w, condition=w["condition"], lead_id=k, pair="current") for k in live for w in watches])
    batch = sp.prepare({}, live, run_id="run", text_dir=texts,
                       fetcher=lambda r: lambda: "一二三四五六七八九十" + r["lead_id"][-1])
    at = batch["handoff"]["at"]
    day = batch["run_date"] = datetime.fromisoformat(at).astimezone(rh.TPE).date().isoformat()
    watches[0]["judgments"] = [{"lead_id": KEY, "touches": "no", "at": at}]
    watches.append(dict(watches[1], watch_id="ew_prev", condition="OTHER_SECRET",
                        woken_by={"lead_id": OTHER}))
    record = dict(run_id="run", date=day, started_at=at, status="running",
                  writer_lock={"released_at": at}, steps=[dict(key=k, status="ok") for k in
                      ("10a_prescreen_prepare", "10b_integrity_after_prescreen", "17_finalize")])
    (folder / f"daily_run_{day}.json").write_text(json.dumps(record))
    (folder / f"prescreen_batch_{day}.json").write_text(json.dumps(batch))
    monkeypatch.setattr(ew, "load_watches", lambda **kw: {"watches": watches})
    monkeypatch.setattr(leads, "load", lambda: {"leads": live})
    monkeypatch.setattr(impact, "pending_owners", lambda ws, **kw: {
        w["watch_id"]: ["T"] for w in ws if ew.pending_leads(w)})
    return folder, day, live, batch, watches


def test_batch_is_lossless_once_per_document(cases, monkeypatch, capsys):
    folder, day, live, batch, watches = cases
    saved = deepcopy((batch, live, watches))
    original = rh.current
    one = {k: original(day, folder, document=k) for k in live}
    hits = []
    verify = sp.verified_body
    monkeypatch.setattr(sp, "verified_body", lambda d, k, *a, **kw:
                        hits.append(k) or verify(d, k, *a, **kw))
    monkeypatch.setattr(rh, "current", lambda _, **kw: original(day, folder, **kw))
    monkeypatch.setattr(sys, "argv", ["handoff", "--document", KEY, OTHER])
    assert rh.main() == 0
    raw = capsys.readouterr().out
    assert "SECRET" not in raw and sorted(hits) == sorted(live)
    report = json.loads(raw)
    assert report["requested_pairs"] == 4 and len(report["conditions"]) == 2
    docs = report["documents"]
    for k, part in docs.items():
        assert part["questions"] == one[k]["documents"][k]
        assert part["also_pending"] == one[k]["also_pending"]
        assert part["review_tickers"] == one[k]["review_tickers"]
        assert part["condition_ids"] == one[k]["condition_ids"]
        assert part["text_sha256"] == one[k]["text_sha256"]
        assert {i: report["conditions"][i] for i in part["condition_ids"]} == one[k]["conditions"]
    assert docs[KEY]["review_tickers"] == {"ew_1": ["T"]}
    assert docs[OTHER]["review_tickers"] == {"ew_0": ["T"], "ew_1": ["T"]}
    assert docs[KEY]["text_sha256"] != docs[OTHER]["text_sha256"]
    assert docs[OTHER]["also_pending"] == ["ew_prev"]
    assert docs[KEY]["missing_receipts"] == ["ew_1"]
    assert set(docs[OTHER]["missing_receipts"]) == {"ew_0", "ew_1"}
    assert saved == (batch, live, watches)
    monkeypatch.setattr(rh, "current", original)  # 收尾與 CLI 不同，會明傳資料夾。
    summary = rh.summary(day, folder)
    assert "missing_receipts" not in summary and "documents" not in summary
    assert summary["document_count"] == len(docs)


@pytest.mark.parametrize("issue", ["private", "changed", "body", "segment", "repeated", "unknown"])
def test_no_sibling_permission_or_completion(cases, issue):
    folder, day, live, batch, watches = cases
    if issue in ("repeated", "unknown"):
        with pytest.raises((KeyError, ValueError)):
            rh.current(day, folder, document=[KEY, KEY if issue == "repeated" else "unknown"])
        return
    if issue == "private":
        live[OTHER]["refs"] = {"trace_storage_permission": "local_only"}
    if issue == "changed":
        live[OTHER]["url"] += "?v=2"
    if issue == "body":
        (folder.parent / "semantic_text" / f"{OTHER}.txt").write_text("新版", encoding="utf8")
    if issue == "segment":
        for r in batch["items"]:
            if r["lead_id"] == OTHER:
                r["end"] += 1
        seal(batch)
        (folder / f"prescreen_batch_{day}.json").write_text(json.dumps(batch))
    report = rh.current(day, folder, document=[KEY, OTHER])
    refused = report["documents"][OTHER]
    assert not refused["condition_ids"] and not refused["review_tickers"]
    assert refused["text_sha256"] is None and len(refused["questions"]) == 2
    assert refused["also_pending"] == ["ew_prev"] and len(refused["missing_receipts"]) == 2
    assert len(report["documents"][KEY]["condition_ids"]) == 2
    assert "SECRET" not in str(report)


def test_same_intake_has_no_new_history_slot_or_missing_work(tmp_path, monkeypatch, capsys):
    from tests.test_phase10_thin import subject

    path, store = tmp_path / "leads", leads.empty_store()
    lid, watch = subject(store)
    leads.save(store, path)
    monkeypatch.setattr(leads, "DEFAULT_LEADS_PATH", path)
    monkeypatch.setattr(ew, "load_watches", lambda **kw: {"watches": [watch]})
    monkeypatch.setattr(history_review, "manifest", lambda: {lid: {}})
    monkeypatch.setattr(history_review, "outstanding", lambda *_: [{"lead_id": lid, "follow": "SECRET"}])
    monkeypatch.setattr(focus, "sources", lambda day: ("run", {lid: {"title": "SECRET"}}, []))
    args = ["--leads", str(path), "drain", "--limit", "12", "--supplements", "--tracked", ""]
    before = path.read_bytes()
    assert cli.main(args + ["--json"]) == 0
    captured = capsys.readouterr()
    items = json.loads(captured.out)
    assert len(items) == 1 and items[0]["kind"] == "early_probe"
    assert items[0].pop("same_intake") == ["晨查", "歷史"] and "SECRET" not in captured.out
    monkeypatch.setattr(focus, "sources", lambda day: ("run", {lid: {}}, ["缺件"]))
    assert cli.main(args + ["--json"]) == 0
    missing = capsys.readouterr()
    assert "晨查同件對照未核" in missing.err
    other = json.loads(missing.out)
    assert other[0].pop("same_intake") == ["歷史"] and other == items
    assert before == path.read_bytes()

"""補查列件 → 執行器 → 收尾 → 短版。原題回答始終只寫回原帳。"""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json

import pytest

from crons import codex_drain_executor as ce, scheduled_drain as sd
from engine_b import cli, event_watch, history_review, leads, supplement_audit as audit
from tests.test_codex_drain_executor import stream
from tests.test_phase10_coverage import example
from tests.test_phase10_thin import subject, value


COMMAND = "python -m engine_b.cli drain --supplements --limit 12"


def observed(text, exit_code=0, *, command=COMMAND, earlier=(), **flags):
    receipt = ce.Receipt("test")
    for event in stream("ok"):
        item = event.get("item", {})
        if "counts" in item.get("command", ""):
            for previous in earlier:
                receipt.observe(previous)
            item.update(command=command, aggregated_output=text, exit_code=exit_code, **flags)
        receipt.observe(event)
    return receipt.finish(0, token="never")


def collected(text, **kw):
    return observed(text, **kw)["supplements"]


def test_drain_never_dispatches_a_hidden_abbreviated_batch(monkeypatch, capsys):
    monkeypatch.setattr(leads, "load", lambda *a: pytest.fail("縮寫不可進入列件"))
    for flag in ("--supplements", "--limit", "--tracked", "--routine-config", "--json", "--background-preview"):
        for end in range(3, len(flag)):
            option = flag[:end]
            if flag == "--supplements":
                args = [option, "--limit", "12", "--json"]
            elif flag in ("--limit", "--tracked", "--routine-config"):
                args = ["--supplements", option, "12", "--json"]
            else:
                args = [option, "--limit", "12"]
            with pytest.raises(SystemExit) as error:
                cli.main(["drain", *args])
            result = capsys.readouterr()
            assert error.value.code == 2 and option in result.err
            assert not result.out and audit.MARK not in result.err
    parser = cli.build_parser()
    assert parser.parse_args(["drain", "--supplements", "--limit", "12", "--json"]).supplements
    assert parser.parse_args(["drain", "--background-preview", "--limit=12"]).background_preview
    assert parser.parse_args(["--lea", "example", "counts"]).leads == "example"


@pytest.fixture
def run(tmp_path, monkeypatch, capsys):
    from types import SimpleNamespace
    from engine_b import research_review

    store = leads.empty_store()
    lid, watch = subject(store)
    for k in range(3):
        example(store, "轉述", f"https://example.org/{k}")
    example(store, "跨題")
    old, _ = leads.register(store, source="x:history", url="https://example.org/past")
    store["leads"][old].update(status="parked", recall=dict(campaign=history_review.CAMPAIGN, follow="查原稿"))
    path = tmp_path / "pending_leads.json"
    monkeypatch.setattr(leads, "DEFAULT_LEADS_PATH", path)
    monkeypatch.setattr(event_watch, "load_watches", lambda **kw: {"watches": [watch]})
    monkeypatch.setattr(history_review, "manifest", lambda: {old: {"version": "historical"}})
    monkeypatch.setattr(cli, "_held", lambda **kw: pytest.fail("不連線"))
    monkeypatch.setattr(cli, "_same_intake", lambda *args: {})
    monkeypatch.setattr(cli, "_closure_line", lambda: "段5 測試")
    monkeypatch.setattr(research_review, "status", lambda day: SimpleNamespace(detail=lambda: ""))
    leads.save(store, path)
    start = datetime.now(timezone.utc) - timedelta(seconds=1)
    cmd = ["--leads", str(path), "drain", "--limit", "12", "--tracked", ""]
    assert cli.main(cmd + ["--background-preview"]) == 0
    assert audit.MARK not in capsys.readouterr().err
    assert cli.main(cmd + ["--supplements", "--json"]) == 0
    text = capsys.readouterr()
    items = json.loads(text.out)
    scans = collected(text.err + text.out)
    assert collected(text.out + text.err, command=COMMAND + " --json") == scans
    assert cli.main(cmd + ["--supplements"]) == 0
    plain = capsys.readouterr()
    cross, = [item["lead"] for item in items if item["lead"].get("topic") == "跨題"]
    assert "標題第 3 字有「法說」" in cross["question"] and cross["question"] in plain.out
    assert collected(plain.out + plain.err)[0]["dispatch"][1][0][1] == lid
    assert collected(plain.out.replace("\n", "\r\n")) == collected(plain.out)
    assert len(items) == 6 and items[0]["lead"]["lead_id"] == lid
    assert "https:" not in str(scans) and lid in str(scans)
    assert all(item["lead"].get("token") not in str(scans) for item in items[:-1])
    answer(store, items)
    end = datetime.now(timezone.utc) + timedelta(seconds=1)
    return scans, store, dict(start=start, end=end, path=path), text.out + text.err


def answer(store, items):
    for item in items[:-1]:
        row = item["lead"]
        if item["kind"] == "early_probe":
            refs = {"early_check": value(row["token"])}
        else:
            refs = {"coverage_check": row["token"] + "｜受阻｜https://example.org/page｜附件｜缺原文｜另查公告"}
        leads.annotate_refs(store, row["lead_id"], refs=refs)
    leads.annotate_refs(store, items[-1]["lead"]["lead_id"], refs={"recall_outcome": "附件｜查完｜有等待"})


def close(scans, store, args):
    leads.save(store, args["path"])
    raw = args["path"].read_bytes()
    audit.reconcile(scans, **args)
    assert raw == args["path"].read_bytes()
    return sd.supplement_summary(scans)


def test_close_matches_original_batch_and_reports_attempts_separately(run, tmp_path):
    scans, store, args, _ = run
    assert close(scans, store, args) == "｜補查列 6 題（回閱 1、續查 1、受阻 4）"
    day = args["start"].date()
    record = dict(status="ok", started_at=args["start"].isoformat(), finished_at=args["end"].isoformat(),
                  stopped_why="time", stop_reported="time", round_left=[], supplements=scans)
    sd.record_path("run", day, tmp_path).write_text(json.dumps(record), encoding="utf8")
    args["path"].unlink()
    line = sd.describe_day(day, out_dir=tmp_path)
    assert "補查列 6 題（回閱 1、續查 1、受阻 4）" in line
    assert "lead_" not in line and "https:" not in line and "跑完" not in line


@pytest.mark.parametrize("replay", [False, True], ids=["during_lock", "before_lock"])
@pytest.mark.parametrize("stream_error", [False, True], ids=["clean", "error_and_completion"])
def test_scheduled_close_reaches_the_actual_short_status_before_send(
        run, tmp_path, monkeypatch, capsys, replay, stream_error):
    from engine_b import routine_config, todo_ledger as tl, writer_lock as wl

    _, store, args, text = run
    skill = tmp_path / "skills/research-drain/SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("test", encoding="utf8")
    path = tmp_path / "library/leads/pending_leads.json"
    path.parent.mkdir(parents=True)
    lock = tmp_path / "lease"
    sent = []
    events = [{"type": "error", "message": "private-data"}] if stream_error else []

    def fixture(*a, **kw):
        assert wl.holder(lock)["owner"] == wl.DRAIN_OWNER
        if replay:
            leads.save(store, path)
            return dict(observed(text, earlier=events), exit=0)
        current = leads.load(args["path"])
        assert cli.main(["--leads", str(args["path"]), "drain", "--limit", "12", "--tracked", "",
                         "--supplements", "--json"]) == 0
        fresh = capsys.readouterr()
        answer(current, json.loads(fresh.out))
        leads.save(current, path)
        return dict(observed(fresh.err + fresh.out, command=COMMAND + " --json", earlier=events), exit=0)

    def send(day):
        assert wl.holder(lock) is None
        sent.append(sd.describe_day(day, out_dir=tmp_path))
        return {"status": "sent"}

    monkeypatch.setattr(sd, "_stream_cli", fixture)
    monkeypatch.setattr(sd, "not_triggered_reason", lambda *args: None)
    monkeypatch.setattr(sd, "collect_round_ledger", lambda *a: [tl.LedgerCount(k, k, 0) for k in tl.ROUND_KEYS])
    monkeypatch.setattr(ce.cli, "app_binary", lambda: "fixture")
    cfg = dict(routine_config.load_drain(), executor="codex", configured=True, enabled=True)
    starts = iter([args["start"]])
    result = sd.run(out_dir=tmp_path, root=tmp_path, load=lambda: cfg, lock_path=lock,
                    now=lambda: next(starts, datetime.now(timezone.utc)), git=lambda *a: "",
                    guard=lambda *a: {"safe": True}, send_brief=send)
    assert result["status"] == ("failed" if stream_error else "ok"), result.get("reason")
    assert len(sent) == 1
    if stream_error:
        assert result["stopped_why"] == "error" and not result["focus"]
        assert "失敗" in sent[0] and "同時收到錯誤與結束訊號" in sent[0]
        assert not any(x in sent[0] for x in ("跑完", "清完", "private-data", "lead_", "https:"))
    else:
        assert "同時收到錯誤與結束訊號" not in sent[0]
    if replay:
        assert "逐題未核" in sent[0] and "回閱 1" not in sent[0]
    else:
        assert "補查列 6 題（回閱 1、續查 1、受阻 4）" in sent[0]


def test_same_totals_never_substitute_for_the_dispatched_question(run):
    for change in ("old", "future", "token", "kind", "swap", "another", "index", "version"):
        check_substitution(deepcopy(run), change)


def check_substitution(run, change):
    scans, store, args, _ = run
    leads_by_id = store["leads"]
    rows = [r for r in leads_by_id.values() if r.get("coverage_checks")]
    row = rows[0]
    note = row["coverage_checks"][0]
    if change == "old":
        note["at"] = (args["start"] - timedelta(days=1)).isoformat()
    if change == "future":
        note["at"] = (args["end"] + timedelta(days=1)).isoformat()
    if change == "kind":
        note["kind"] = "標題"
    if change in {"version", "token"}:
        note[change] = "changed"
    if change == "index":
        row["coverage_checks"].insert(0, dict(note, token="different"))
    if change == "swap":
        rows[0]["coverage_checks"], rows[1]["coverage_checks"] = rows[1]["coverage_checks"], rows[0]["coverage_checks"]
    if change == "another":
        other = example(store, "轉述", "https://example.org/unassigned")
        other["coverage_checks"] = row.pop("coverage_checks")
    missing = 2 if change == "swap" else 1
    assert f"受阻 {4-missing}、未核 {missing}" in close(scans, store, args), change


def test_restricted_or_changed_original_does_not_borrow_a_different_answer(run):
    scans, store, args, _ = run
    for row in store["leads"].values():
        if row.get("early_checks"):
            row["early_checks"][0]["basis"] = "another-source"
        if row.get("recall_checks"):
            row["recall_checks"][0]["observed"] = "another-source"
    assert "受阻 4、未核 2" in close(scans, store, args)


def test_early_reply_must_match_both_complete_versions(run):
    scans, store, args, text = run
    note = next(r["early_checks"][0] for r in store["leads"].values() if r.get("early_checks"))
    for key in ("version", "basis"):
        original = note[key]
        assert len(original) == 64 and original not in text and original not in str(scans)
        note[key] = original[:-1] + ("a" if original[-1] != "a" else "b")
        assert "回閱 1、受阻 4、未核 1" in close(scans, store, args)
        note[key] = original
    assert "回閱 1、續查 1、受阻 4" in close(scans, store, args)


def test_answers_added_while_listing_are_not_replies_to_the_new_dispatch(run, monkeypatch, capsys):
    _, _, args, _ = run
    current = leads.load(args["path"])
    lid = next(k for k, row in current["leads"].items() if row.get("recall"))

    def while_computing_overlap(*a):
        leads.annotate_refs(current, lid, refs={"recall_outcome": "原件｜更早的同題｜未揭露"})
        return {}

    monkeypatch.setattr(cli, "_same_intake", while_computing_overlap)
    assert cli.main(["--leads", str(args["path"]), "drain", "--limit", "12", "--tracked", "",
                     "--supplements"]) == 0
    plain = capsys.readouterr().out
    scans = collected(plain)
    stamp, items = scans[0]["dispatch"]
    args["end"] = datetime.now(timezone.utc) + timedelta(seconds=1)
    note = current["leads"][lid]["recall_checks"][0]
    assert items[-1][1] == lid and note["at"] <= stamp
    assert "未核 6" in close(scans, current, args)
    note["at"] = stamp
    assert "未核 6" in close(scans, current, args)
    note["at"] = (datetime.fromisoformat(stamp) + timedelta(microseconds=1)).isoformat()
    assert "回閱 1、未核 5" in close(scans, current, args)
    clipped = "\n".join(line for line in plain.splitlines() if line.startswith(("補查盤點 ", audit.MARK)))
    assert collected(clipped) == [{"state": "未核"}]


def test_mixed_or_incomplete_commands_cannot_be_hidden_by_another_batch(run):
    scans, store, args, text = run
    wrapped = (r'''"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe" -Command "'''
               r"""& '.venv\\Scripts\\python.exe' -X utf8 -m engine_b.cli drain --limit 12 --supplements --json" """)
    assert collected(text, command=wrapped) == scans
    for mixed in ("python -m engine_b.cli counts; " + COMMAND, COMMAND + "; " + COMMAND,
                  COMMAND + " | Select-Object -Last 2", COMMAND + " --help", COMMAND + " --supplements",
                  COMMAND + " --limit 12", "python -m engine_b.cli counts"):
        first = {"type": "item.completed", "item": dict(type="command_execution", status="completed",
                 exit_code=0, command=mixed, aggregated_output=text)}
        batches = collected(text, earlier=[first])
        assert "派工未核" in close(batches, store, args)
        assert all("answers" not in batch for batch in batches)
    opened = dict(type="item.started", item=dict(id="open", type="command_execution", command=COMMAND))
    assert "派工未核" in close(collected(text, earlier=[opened]), store, args)
    for flag in ("truncated", "output_truncated", "aggregated_output_truncated"):
        assert collected(text, **{flag: True}) == [{"state": "未核"}]
    for incomplete in (text[10:], text.replace("哪家公司", "哪一家公司"), text.replace("哪家公司", "…")):
        assert incomplete != text
        assert "未核" in close(collected(incomplete), store, args)
    waiting = collected("補查盤點 待新件 0 0 0 0\n")
    assert "回閱 1、續查 1、受阻 4" in close(waiting + scans, store, args)
    assert "重複" in close(scans + deepcopy(scans), store, args)
    assert all("answers" not in batch for batch in scans)


def test_incomplete_or_ambiguous_batch_does_not_claim_results(run):
    scans, store, args, text = run
    assert collected(text, exit_code=1) == [{"state": "未核"}]
    assert "重複" in close(scans + deepcopy(scans), store, args)
    assert "answers" not in scans[0]
    assert "派工未核" in close(collected(text + text), store, args)
    for truncated in (text.split(audit.MARK)[0], text.rstrip()[:-5], text.replace("可接手 1", "可接手 2")):
        assert "未核" in close(collected(truncated), store, args)
    invalid = deepcopy(scans[0])
    invalid["dispatch"][1][1] = invalid["dispatch"][1][0]
    forged = audit.MARK + json.dumps(invalid["dispatch"])
    assert "dispatch" not in audit.capture(text.split(audit.MARK)[0] + forged)
    assert "未計完成" in close(scans, store, dict(args, start=args["end"]))
    args["path"].write_text("{}", encoding="utf8")
    audit.reconcile(scans, **args)
    assert "未計完成" in sd.supplement_summary(scans)

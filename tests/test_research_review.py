"""研究回看只讀既有紀錄。兩端都要能重建遺漏與下一個接手人。"""
import json
from datetime import date, datetime, timezone
from pathlib import Path

from engine_b import research_review as review


START = "<!-- research-review:start 2026-12-17 -->\n"
DAY = date(2026, 12, 18)
BASE = "## 一、2026-12-17（互動）\n**發現**\n- 舊案例｜來源｜只記，結案\n" + START
VERSION = "0123456789ab"
DONE = "- 回看｜已核｜版本-" + VERSION + "｜原件 A 第 3 行｜未改變供應者判讀\n"
LOG = BASE + "## 二、2026-12-18（排程喚醒）\n- 回看｜經驗｜先核兩個買方的機型\n" + DONE


def plan(log=LOG, failures="", day=DAY, **kwargs):
    return review.collect(day, log, failures, kwargs.pop("version", VERSION), **kwargs)


def keys(state):
    return [job.key for job in state.jobs]


def test_no_historical_backfill_but_new_round_and_missing_scheduled_log_carry():
    assert keys(plan(BASE)) == ["版本-" + VERSION]
    assert keys(plan(LOG)) == []
    assert "二" in plan().detail()
    pending = plan(LOG + "## 三、2026-12-18（互動）\n", scheduled_days={DAY, date(2026, 12, 17)})
    assert keys(pending) == ["漏記-三"]
    later = date(2026, 12, 20)
    assert "漏輪-2026-12-20" in keys(plan(day=later, scheduled_days={later}))
    assert "版本-aaaaaaaaaaaa" in keys(plan(version="a" * 12))


def test_monthly_sample_is_stable_with_catchup_even_after_trial_expires():
    log = LOG + "**發現**\n- 新案例｜供應商｜已改\n"
    jan = date(2027, 1, 1)
    dec = keys(plan(log, day=jan))
    assert set(dec) == {"月檢-2026-12-一", "月檢-2026-12-二"}
    assert dec == keys(plan(log, day=date(2027, 1, 21)))
    feb = date(2027, 2, 2)
    assert set(keys(plan(log, day=feb))) == {*dec, "月檢-2027-01-空"}
    done = log + "## 三、2027-02-02（互動）\n- 回看｜無新增｜只核舊案\n"
    done += f"- 回看｜已核｜{dec[0]}｜公告頁 6｜新基期較晚，原判讀不變\n"
    assert set(keys(plan(done, day=feb))) == {dec[1], "月檢-2027-01-空"}
    assert "互動" in plan(done, day=feb, scheduled=False).summary()


def test_same_failure_requires_two_independent_tags_not_two_mentions():
    row = "| 123 | 2026-12-17 | 不解析『第 2 次』這種敘述 | 研究案[A] 研究案[A] | 已修 |"
    assert keys(plan(failures=row)) == []
    twice = row.replace("研究案[A] |", "研究案[B] |")
    assert keys(plan(failures=twice)) == ["缺陷-123-2"]
    done = LOG + "- 回看｜已核｜缺陷-123-2｜公告第七頁｜時間差會改變判斷\n"
    assert keys(plan(done, twice)) == []
    assert keys(plan(done, twice.replace("研究案[B]", "研究案[B] 研究案[C]"))) == ["缺陷-123-3"]


def test_independent_review_is_handed_to_interactive_not_silently_done():
    log = LOG + "- 回看｜漏看上行｜合格名單其實有第二家\n- 回看｜品質異常｜漏了折算基期\n"
    assert set(keys(plan(log))) == {"漏看上行-二", "品質異常-二"}
    log += "- 回看｜待盲測｜漏看上行-二｜新原件頁五｜須比對原包\n"
    state = plan(log)
    assert "互動" in state.summary() and "盲測" in state.summary()
    assert "漏看上行-二" in keys(state)
    assert "合格名單" not in state.summary()
    assert "漏看上行-二" in keys(plan(log + "- 回看｜已核｜漏看上行-二｜自查｜不影響\n"))
    closed = "- 回看｜已盲測｜漏看上行-二｜案例庫第 3 段｜漏了別名\n"
    assert "漏看上行-二" in keys(plan(log + closed))
    assert keys(plan(log + "## 三、2026-12-18（互動）\n- 回看｜經驗｜查別名\n" + closed)) == ["品質異常-二"]


def test_bad_receipts_cannot_hide_work_or_disable_daily():
    state = plan(LOG + "- 回看｜漏看上行｜擴產\n- 回看｜已核｜漏看上行-二｜｜\n")
    assert "漏看上行-二" in keys(state) and state.errors
    assert "⚠" in state.summary()
    assert "讀不到" in review.status(DAY, root=Path("missing-root")).summary()


def test_invalid_line_can_be_repaired_without_rewriting_history():
    log = LOG + "- 回看｜漏看上行｜擴產\n- 回看｜已核｜漏看上行-二｜｜\n"
    assert set(keys(plan(log))) == {"漏看上行-二", "格式-二"}
    fixed = log + "## 三、2026-12-18（互動）\n- 回看｜無新增｜補正回看\n"
    for key in keys(plan(log)):
        fixed += f"- 回看｜已核｜{key}｜原卷乙第 3 頁｜公告日較晚，當時尚不知\n"
    assert not plan(fixed).errors and not keys(plan(fixed))


def test_settings_and_prompts_trigger_but_cases_and_line_endings_do_not(tmp_path):
    config = {"llm": {"executor": "claude", "claude_model": "opus", "claude_effort": "high"}}
    for skill in (review.ROOT / "skills").glob("*/SKILL.md"):
        path = tmp_path / "skills" / skill.parent.name / skill.name
        path.parent.mkdir(parents=True)
        path.write_bytes(b"old\n")
    for name in ("alpha/detective.py", "alpha/narrative/story_page.py", "crons/triage_prompt.md"):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"old\n")
    first = review.fingerprint(tmp_path, config)
    (tmp_path / "skills/research-eval/cases.md").write_bytes(b"case")
    prompt = tmp_path / "skills/detective/SKILL.md"
    prompt.write_bytes(b"old\r\n")
    assert first == review.fingerprint(tmp_path, config)
    prompt.write_bytes(b"new\n")
    second = review.fingerprint(tmp_path, config)
    assert first != second
    config["llm"]["claude_effort"] = "xhigh"
    third = review.fingerprint(tmp_path, config)
    assert second != third
    config["drain"] = {"executor": "codex"}
    assert third != review.fingerprint(tmp_path, config)


def test_real_paths_expiry_and_broken_receipt_do_not_erase_unrelated_work(tmp_path, monkeypatch):
    docs = tmp_path / "docs/reports/phase7"
    docs.mkdir(parents=True)
    (docs / "research-log.md").write_text(LOG, encoding="utf-8")
    (docs / "failure-log.md").write_text("", encoding="utf-8")
    (tmp_path / "config").mkdir()
    cfg = {"drain": {"enabled": True, "trial_from": "2026-12-07", "trial_until": "2027-01-10"}}
    (tmp_path / "config/daily_routine.json").write_text(json.dumps(cfg), encoding="utf-8")
    monkeypatch.setattr(review, "fingerprint", lambda *_: VERSION)
    runs = tmp_path / "library/private/heartbeat"
    runs.mkdir(parents=True)
    (runs / "drain_run_2026-12-19.json").write_text('{"status": "ok"}')
    (runs / "drain_run_2026-12-20.json").write_text('{')
    (runs / "drain_run_2026-12-21.json").write_text('{"status": "skipped"}')
    assert review.status(DAY, root=tmp_path).scheduled
    later = review.status(date(2027, 1, 11), root=tmp_path)
    assert not later.scheduled and later.errors
    assert set(keys(later)) == {"漏輪-2026-12-19", "月檢-2026-12-一"}


def test_drain_and_both_daily_surfaces_show_same_work(tmp_path, monkeypatch, capsys):
    from crons import daily_brief, heartbeat, scheduled_drain
    from engine_b import cli

    work = plan(day=date(2027, 1, 1))
    monkeypatch.setattr(review, "status", lambda today: work)
    leads = tmp_path / "pending_leads.json"
    leads.write_text(json.dumps({"leads": {}, "harvest_log": []}), encoding="utf-8")
    monkeypatch.setattr(cli.leads, "DEFAULT_LEADS_PATH", leads)
    monkeypatch.setattr(cli, "_held", lambda **_: (set(), set()))
    monkeypatch.setattr(cli, "_closure_line", lambda: "")
    monkeypatch.setattr(cli, "_fired_watch_summary", lambda: dict(lead=[], pq2=[], hypothesis=[]))
    assert cli.main(["drain", "--limit", "0"]) == 0
    assert work.detail() in capsys.readouterr().out
    assert cli.main(["drain", "--limit", "0", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == []

    def offline(**_):
        raise cli.PriorityContextError("離線")

    monkeypatch.setattr(cli, "_held", offline)
    assert cli.main(["drain"]) == 2
    assert work.detail() in capsys.readouterr().out
    assert "skills/research-eval/routine.md" in scheduled_drain.PROMPT
    now = datetime(2027, 1, 1, 1, tzinfo=timezone.utc)
    monkeypatch.setattr(heartbeat, "watch_today_counts", lambda **_: dict(woken=0, expired=0, semantic_flagged=0))
    monkeypatch.setattr(heartbeat, "quota_entries", lambda rows, now: [])
    full = heartbeat.build_freshness(now=now, state_dir=tmp_path, leads_path=leads)
    assert work.summary() in full.lines
    short = daily_brief.compose_brief(now=now, summary="Daily", snapshot={}, run_record_path=tmp_path / "missing",
                                      leads_path=leads, heartbeat_dir=tmp_path)
    assert work.summary() in short.split("### ④", 1)[1].split("### ⑤", 1)[0]

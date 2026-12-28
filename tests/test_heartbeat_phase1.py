"""Phase 1 Step 1.8 心跳改版：五段不增不減；新行在資料源缺席時印缺席分型；第一天 diff；題材門檻兩側；
pq2 逐筆的 go／不含字串等於 `GO_AUTHORIZATION`；Discord 摘要行組法；快照鍵是封閉清單且與各自的 SSOT 相等。"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from crons import heartbeat as hb

NOW = datetime(2026, 9, 25, 0, 30, tzinfo=timezone.utc)   # 台北 08:30
TODAY = NOW.astimezone().date()


# ---------------------------------------------------------------------------
# 快照與較昨變動
# ---------------------------------------------------------------------------

def test_snapshot_vocabularies_equal_their_ssot() -> None:
    from engine_b.event_watch import EXPIRY_RESOLUTION_KINDS
    from engine_b.leads import ALL_STATUSES
    from thesis.pending_lifecycle import ALLOWED_TRANSITIONS

    assert set(hb.LEAD_STATUSES) == set(ALL_STATUSES)
    assert set(hb.THESIS_STATUSES) == set(ALLOWED_TRANSITIONS)
    assert set(hb.EXPIRY_KIND_LABELS) == set(EXPIRY_RESOLUTION_KINDS), "到期處置的每一格都要有標籤（L16）"


def test_first_day_says_there_is_no_previous_snapshot() -> None:
    values = {k: 1 for k in hb.SNAPSHOT_KEYS}
    lines = hb.snapshot_diff_lines(values, None, previous_date=None, today=TODAY)
    assert lines == ["較昨變動：尚無上一份快照（第一次產生；之後每天逐項比對，只印變了的）"]


def test_new_keys_are_first_day_not_changes() -> None:
    """Phase 3 Step 3.6（L11-6 ④）：上一份快照根本沒有的鍵＝首日，不得算成「未讀到→N」的變動。"""
    new_keys = [k for k in hb.SNAPSHOT_KEYS if k.startswith("candidate.")]
    before = {k: 1 for k in hb.SNAPSHOT_KEYS if k not in new_keys}
    after = dict({k: 1 for k in hb.SNAPSHOT_KEYS}, **{"pq2.actionable": 3})
    yesterday = (TODAY - timedelta(days=1)).isoformat()
    line = hb.snapshot_diff_lines(after, before, previous_date=yesterday, today=TODAY)[0]
    assert line.startswith("**較昨變動 1 項**") and "pq2 球在你 1→3" in line
    assert f"首日 {len(new_keys)} 項" in line and "未讀到→" not in line
    quiet = hb.snapshot_diff_lines({k: 1 for k in hb.SNAPSHOT_KEYS}, before, previous_date=yesterday, today=TODAY)[0]
    assert quiet.startswith("較昨變動 0") and f"首日 {len(new_keys)} 項" in quiet


def test_candidate_snapshot_keys_come_from_the_candidate_vocabulary() -> None:
    from alpha.providers.candidates import GROUPS, SIDE_GROUPS

    keys = [k for k in hb.SNAPSHOT_KEYS if k.startswith("candidate.")]
    # open_unmeasurable 不在字彙裡（2026-10-30）：附組 edge_unmeasurable 改成只裝宣告可開，舊鍵留給全部量不到的檔。
    # 2026-11-01（ROADMAP「邊緣門檻的遲滯與在門檻上計數器」）：最後兩個是計數器、不是組——不進 GROUPS／SIDE_GROUPS 字彙；
    # 2026-11-03（第 18＋16 條）可開待你選也是計數器（取代同日的只差已定價）；
    # 2026-11-13（failure log #108 第 2 次）板子比事件舊幾筆也是計數器
    assert keys == [f"candidate.{g}" for g in (*GROUPS, *SIDE_GROUPS)] + ["candidate.open_unmeasurable",
                                                                          "candidate.no_narrative",
                                                                          "candidate.not_edge_pending",
                                                                          "candidate.on_threshold",
                                                                          "candidate.open_undecided",
                                                                          "candidate.board_stale_events"]
    assert hb.SNAPSHOT_KEYS["candidate.edge_unmeasurable"] == "候選 邊緣無法量"
    assert hb.SNAPSHOT_KEYS["candidate.on_threshold"] == "候選 在門檻上"


def test_diff_prints_only_changed_keys_and_counts_the_rest() -> None:
    before = {k: 1 for k in hb.SNAPSHOT_KEYS}
    after = dict(before, **{"pq2.actionable": 3, "disproof.watching": None})
    yesterday = (TODAY - timedelta(days=1)).isoformat()
    line = hb.snapshot_diff_lines(after, before, previous_date=yesterday, today=TODAY)[0]
    assert line.startswith("**較昨變動 2 項**")
    assert "pq2 球在你 1→3" in line and "反證在盯 1→未讀到" in line
    assert f"其餘 {len(hb.SNAPSHOT_KEYS) - 2} 項相同" in line
    older = hb.snapshot_diff_lines(before, before, previous_date="2026-09-20", today=TODAY)[0]
    assert older.startswith("較 2026-09-20 變動 0"), "中間斷了就寫出比的是哪一天"


def test_snapshot_is_written_kept_14_days_and_the_previous_one_is_found(tmp_path: Path) -> None:
    old = tmp_path / "2026-09-01.json"
    old.parent.mkdir(parents=True, exist_ok=True)
    old.write_text(json.dumps({"values": {}}), encoding="utf-8")
    hb.write_snapshot(tmp_path, today=TODAY - timedelta(days=1), now=NOW, values={"pq2.actionable": 2})
    hb.write_snapshot(tmp_path, today=TODAY, now=NOW, values={"pq2.actionable": 5})
    assert not old.exists(), "超過 14 天的刪掉"
    previous, when = hb.load_previous_snapshot(tmp_path, today=TODAY)
    assert when == (TODAY - timedelta(days=1)).isoformat() and previous == {"pq2.actionable": 2}, "不拿今天的比今天"


def test_collect_snapshot_never_raises_and_unread_is_none(tmp_path: Path) -> None:
    values = hb.collect_snapshot(now=NOW, state_dir=tmp_path, leads_path=tmp_path / "nope.json",
                                 thesis_path=tmp_path / "nope.json", run_record_path=tmp_path / "nope.json",
                                 capture_dir=tmp_path)
    assert set(values) == set(hb.SNAPSHOT_KEYS)
    assert values["lead.parked"] is None and values["health.red"] is None
    assert "tier.trusted" not in hb.SNAPSHOT_KEYS


# ---------------------------------------------------------------------------
# 段 1：備份、健康審查、invariants
# ---------------------------------------------------------------------------

_HEALTHY_BACKUP = {"status": "ok", "age_days": 0, "backup_id": "b1", "drive_status": "uploaded",
                   "drive_last_uploaded_days": 0, "restore_verified_current": True, "restore_verified_days": 0,
                   "unbacked_files": 3}


@pytest.mark.parametrize("status,expected", [
    (None, "method_not_applicable"),
    ({"status": "never"}, "從來沒有備份過"),
    ({"status": "invalid"}, "讀不懂"),
    (dict(_HEALTHY_BACKUP, age_days=2), "最後 2 天前"),
    (dict(_HEALTHY_BACKUP, age_days=9), "超過 7 天"),
    # 2026-10-06：Drive 沒上傳、這份沒驗還原各自現形（原本只有「超過 7 天」會亮）
    (dict(_HEALTHY_BACKUP, drive_status="skipped", drive_last_uploaded_days=None),
     "Drive skipped（最後成功上傳：本機沒有紀錄）"),
    (dict(_HEALTHY_BACKUP, drive_status="auth_expired", drive_last_uploaded_days=3), "最後成功上傳：3 天前"),
    (dict(_HEALTHY_BACKUP, restore_verified_current=False, restore_verified_days=17),
     "還原驗證 這份沒有（最後一次 17 天前）"),
    (dict(_HEALTHY_BACKUP, restore_verified_current=False, restore_verified_days=None), "這份沒有（從來沒有）"),
])
def test_backup_line_says_which_kind_of_state(monkeypatch, status, expected) -> None:
    import briefing.sources as sources

    monkeypatch.setattr(sources, "load_backup_status", lambda now=None: status)
    assert expected in hb._backup_line(now=NOW)


def test_backup_line_is_quiet_only_when_all_three_hold(monkeypatch) -> None:
    """正常的一天（daily ⑯ 含 Drive、⑯b 驗還原）三格都不亮；任一格不成立就粗體＋⚠，問題逐項寫出。"""
    import briefing.sources as sources

    monkeypatch.setattr(sources, "load_backup_status", lambda now=None: _HEALTHY_BACKUP)
    healthy = hb._backup_line(now=NOW)
    assert not healthy.startswith("⚠") and "Drive 已上傳" in healthy and "還原驗證 這份有" in healthy
    broken = dict(_HEALTHY_BACKUP, drive_status="skipped", restore_verified_current=False)
    monkeypatch.setattr(sources, "load_backup_status", lambda now=None: broken)
    line = hb._backup_line(now=NOW)
    assert line.startswith("⚠ **") and line.endswith("——Drive 沒有這份、這份沒驗還原**")


def _t2_registry(path: Path, rows: list[dict]) -> None:
    path.write_text(json.dumps({"schema_version": 1, "watches": rows}), encoding="utf-8")


def _pollable(watch_id: str, *, created: str, checked: str | None, status: str = "active") -> dict:
    return {"watch_id": watch_id, "status": status, "kind": "related_entity_signal", "created_at": created,
            "poll": {"eligible": True, "last_checked": checked}}


def test_t2_line_and_flag_follow_whether_anyone_polled(tmp_path: Path) -> None:
    """2026-10-06 實測：sweep 移出 daily 後，09-21 之後兩週沒人跑，也沒有任何地方印。該查的存在、且超過
    min_recheck_days 沒有任何一次輪詢 → 粗體＋摘要行旗標；跑過之後就滅。"""
    from engine_b import event_watch as ew

    rows = [_pollable("ew_a", created="2026-08-31", checked="2026-09-01"),
            _pollable("ew_b", created="2026-09-20", checked=None),
            _pollable("ew_c", created="2026-08-31", checked="2026-09-01", status="consumed")]
    _t2_registry(ew.WATCHES_PATH, rows)
    no_record = tmp_path / "missing_run.json"
    line = hb._t2_line(now=NOW, record_path=no_record)
    assert line.startswith("⚠ **T2 輪詢：本輪：今天沒有 daily 執行紀錄")
    assert "命中待檢 0｜可輪詢 2｜該查 2（最久 24 天沒查）" in line
    assert f"最後一次 2026-09-01（{(TODAY - date(2026, 9, 1)).days} 天前）" in line

    rows[0]["poll"]["last_checked"] = TODAY.isoformat()
    _t2_registry(ew.WATCHES_PATH, rows)
    line = hb._t2_line(now=NOW, record_path=no_record)
    assert not line.startswith("⚠") and "該查 1（" in line and "（0 天前）" in line


def test_t2_line_reports_todays_run_and_pending_hits(tmp_path: Path) -> None:
    """兩個問題分開答：今天 daily 的 ⑩g 做了什麼（執行紀錄）、命中待檢幾則（registry）——命中只掛在等待上，判定在互動。"""
    from engine_b import event_watch as ew

    hit = {"url": "https://www.sec.gov/x", "title": "8-K", "at": "2026-09-23T21:40:00+00:00"}
    watch = _pollable("ew_a", created="2026-08-31", checked=TODAY.isoformat())
    watch["poll"]["hits"] = [hit, dict(hit, url="https://www.sec.gov/y", judged={"touches": "no"})]
    _t2_registry(ew.WATCHES_PATH, [watch])
    record = tmp_path / "run.json"
    record.write_text(json.dumps({"steps": [
        {"key": "10d_poll_prepare", "status": "ok"}, {"key": "10e_poll_propose", "status": "ok", "proposed": 1},
        {"key": "10g_poll_apply", "status": "ok", "summary": {
            "batch": 3, "checked": 2, "hits_new": 1, "rejected": 2, "not_searched": 1, "url_not_in_search": 1,
            "duplicate_hit": 0, "over_cap": 0, "searches": 7}}]}), encoding="utf-8")
    line = hb._t2_line(now=NOW, record_path=record)
    assert line.startswith("T2 輪詢：本輪查 2／3 條｜新命中 1 則｜拒收 2（沒真的查 1、網址不在搜尋結果 1、重複 0、超過上限 0）")
    assert "**命中待檢 1**（1 條等待；最老 1 天；" in line            # 已判定的那則不算
    record.write_text(json.dumps({"steps": [
        {"key": "10d_poll_prepare", "status": "ok"},
        {"key": "10e_poll_propose", "status": "failed", "error": "工具權限被拒 1 次（WebSearch）——結果作廢"},
        {"key": "10g_poll_apply", "status": "skipped", "reason": "llm_not_ok：10e_poll_propose 沒有成功"}]}),
        encoding="utf-8")
    assert "本輪沒跑完（10e_poll_propose failed：工具權限被拒" in hb._t2_line(now=NOW, record_path=record)


def test_t2_status_shares_the_sweep_filter() -> None:
    """心跳的「該查」與 `sweep` 給出的清單是同一份篩選（L16）——sweep 只是再截每輪上限。"""
    from engine_b import event_watch as ew

    data = {"watches": [_pollable(f"ew_{i}", created="2026-09-01", checked=None) for i in range(5)]
            + [_pollable("ew_fresh", created="2026-09-01", checked="2026-09-24")]}
    status = ew.t2_status(data, today=date(2026, 9, 25))
    due = ew.sweep_due(data, today=date(2026, 9, 25))
    assert status["due"] == 5 and status["eligible"] == 6
    assert len(due) == min(status["due"], status["budget"])
    assert {w["watch_id"] for w in due} <= {f"ew_{i}" for i in range(5)}


def _capture(tmp_path: Path, name: str, payload) -> None:
    path = tmp_path / f"{name}_{TODAY.isoformat()}.json"
    path.write_text(json.dumps({"schema": "daily-capture-v1", "payload": payload}, ensure_ascii=False),
                    encoding="utf-8")


def test_health_and_invariants_lines_read_todays_captures(tmp_path: Path) -> None:
    assert "今天沒有紀錄" in hb._health_line(now=NOW, capture_dir=tmp_path)
    assert "今天沒有紀錄" in hb._invariants_line(now=NOW, capture_dir=tmp_path)
    _capture(tmp_path, "health", {"sections": [{"title": "重複 SourceDoc", "level": "red"},
                                                {"title": "Graph schema", "level": "green"}]})
    _capture(tmp_path, "invariants", [{"check": "Identity", "status": "PASS"},
                                      {"check": "Expiry", "status": "FAIL"}])
    assert "🔴 1**：重複 SourceDoc" in hb._health_line(now=NOW, capture_dir=tmp_path)
    assert "FAIL 1**：Expiry" in hb._invariants_line(now=NOW, capture_dir=tmp_path)


# ---------------------------------------------------------------------------
# 段 3：題材掃描、pq2 逐筆、到期行、預篩
# ---------------------------------------------------------------------------

def test_theme_scan_last_date_ignores_attachments(tmp_path: Path) -> None:
    from engine_b.theme_scan import last_scan

    assert last_scan(reports_dir=tmp_path, today=TODAY) == {"date": None, "days": None, "file": None}
    for name in ("weekly_scan_2026-09-13.md", "theme_scan_2026-09-20.md",
                 "weekly_scan_2026-09-22_topic.proposal.json", "theme_scan_2026-09-21_notes.md"):
        (tmp_path / name).write_text("x", encoding="utf-8")
    scan = last_scan(reports_dir=tmp_path, today=date(2026, 9, 25))
    assert scan == {"date": "2026-09-20", "days": 5, "file": "theme_scan_2026-09-20.md"}


@pytest.mark.parametrize("days,nudge", [(6, False), (7, True)])
def test_theme_scan_threshold_both_sides_and_banner(monkeypatch, days, nudge) -> None:
    import engine_b.theme_scan as ts

    monkeypatch.setattr(ts, "last_scan", lambda today=None, **k: {"date": "2026-09-18", "days": days, "file": "x"})
    line, flag = hb.theme_scan_line(now=NOW)
    assert flag is nudge and f"{days} 天" in line
    assert line.startswith("**") is nudge, "達門檻才粗體"
    text = hb.render_markdown([], now=NOW, banner=[line] if flag else [])
    assert (f"> ⚠ {line}" in text) is nudge, "達門檻時移到訊息第一行"


def test_theme_scan_never_scanned_is_a_nudge(monkeypatch) -> None:
    import engine_b.theme_scan as ts

    monkeypatch.setattr(ts, "last_scan", lambda today=None, **k: {"date": None, "days": None, "file": None})
    line, flag = hb.theme_scan_line(now=NOW)
    assert flag and "從來沒掃過" in line


def test_pq2_items_use_go_authorization_verbatim_and_cap_at_ten() -> None:
    from engine_b import todo

    items = [{"n": n, "type": "manual", "title": f"事項 {n}"} for n in range(1, 13)]
    items.append({"n": 20, "type": "watch_decision", "title": "等待到期、沒有對照到：x"})
    lines = hb._pq2_item_lines(items, todo_mod=todo)
    auth = todo.go_authorization("manual")
    assert lines[0] == f"  [1] 事項 1｜go＝{auth['go_authorizes']}｜不含：{auth['go_excludes']}"
    assert any("其餘 3 筆" in line for line in lines)
    batch = lines[-1]
    assert "watch_decision 20 在批次裡只能 drop" in batch and "--verb pending --until" in batch
    assert hb._pq2_item_lines([], todo_mod=todo) == []


def test_woken_today_counts_wakes_that_were_requeued_in_the_same_run(monkeypatch) -> None:
    """醒來後當場排回（`woken_by` 清成 null、紀錄進 `reactivations`）也是今天醒過——否則醒了印 0（L13）。
    昨天醒、今天才排回的不算今天；一個 watch 今天醒兩次只算一個。"""
    from engine_b import event_watch as ew

    today = NOW.isoformat()
    yesterday = (NOW - timedelta(days=1)).isoformat()
    watches = [
        {"watch_id": "cur", "status": "fired", "woken_by": {"at": today}},
        {"watch_id": "requeued", "status": "active", "woken_by": None,
         "reactivations": [{"at": today, "woken_by": {"at": today}}]},
        {"watch_id": "twice", "status": "active", "woken_by": {"at": today},
         "reactivations": [{"at": today, "woken_by": {"at": today}}]},
        {"watch_id": "late_requeue", "status": "active", "woken_by": None,
         "reactivations": [{"at": today, "woken_by": {"at": yesterday}}]},
        {"watch_id": "idle", "status": "active", "woken_by": None},
    ]
    monkeypatch.setattr(ew, "load_watches", lambda **_: {"watches": watches})
    monkeypatch.setattr(ew, "counters", lambda _d: {"fired_unconsumed": 0, "semantic_flagged": 0,
                                                    "semantic_pending_check": 0})
    _no_trace_backlog(monkeypatch)
    assert "今日醒 3｜" in hb._watch_today_line(now=NOW)


def _no_trace_backlog(monkeypatch, rows=()) -> None:
    """watch 那一行也數追源 backlog（2026-10-28）——測試不讀真實的 leads store。"""
    from engine_b import leads

    monkeypatch.setattr(leads, "load", lambda **_: {})
    monkeypatch.setattr(leads, "trace_backlog", lambda _store, **_: [dict(r) for r in rows])


def test_watch_line_prints_stalled_and_trace_needing_attention(monkeypatch) -> None:
    """2026-10-28：APP「在等什麼」頁併進首頁前，只有那一頁印的停滯與追源需處置先搬進心跳（Daily 先印得出，畫面才能拿掉）。
    完整心跳每天印（0 也印；讀不到印「讀不到」，不印 0——INV-3）；短版只在不是 0 時印。判準與 watches artifact 同一份（L16）。"""
    from crons import daily_brief
    from engine_b import event_watch as ew
    from engine_b import leads

    base = {"fired_unconsumed": 0, "semantic_flagged": 0, "semantic_pending_check": 0}
    monkeypatch.setattr(ew, "load_watches", lambda **_: {"watches": []})
    monkeypatch.setattr(ew, "counters", lambda _d: {**base, "stalled": 3})
    _no_trace_backlog(monkeypatch, [{"wake_state": s} for s in ("stalled", "expired", "unwatched", "watching", "pq2_manual")])
    assert "｜停滯 3｜追源需處置 3" in hb._watch_today_line(now=NOW)
    assert daily_brief.watch_short_line(now=NOW).endswith("｜停滯 3｜追源需處置 3")

    def gone(**_):
        raise OSError("leads store gone")

    monkeypatch.setattr(leads, "load", gone)
    assert "｜追源需處置 讀不到" in hb._watch_today_line(now=NOW)
    assert "｜追源需處置 讀不到" in daily_brief.watch_short_line(now=NOW)

    monkeypatch.setattr(ew, "counters", lambda _d: {**base, "stalled": 0})
    _no_trace_backlog(monkeypatch, [{"wake_state": "watching"}])
    assert "｜停滯 0｜追源需處置 0" in hb._watch_today_line(now=NOW)        # 完整心跳 0 也印
    short = daily_brief.watch_short_line(now=NOW)
    assert "停滯" not in short and "追源需處置" not in short                 # 短版 0 不印


def test_trace_needs_attention_is_the_one_rule_heartbeat_uses() -> None:
    """2026-12-06 Phase 9A Step 9A.3：`watches` APP 孤兒快取退役，heartbeat 直接消費 `engine_b.leads.trace_needs_attention`。"""
    from engine_b.leads import TRACE_NEEDS_ATTENTION_STATES, trace_needs_attention

    assert TRACE_NEEDS_ATTENTION_STATES == {"stalled", "expired", "unwatched"}
    rows = [{"lead_id": s, "wake_state": s} for s in ("stalled", "expired", "unwatched", "watching", "pq2_manual")]
    assert [r["lead_id"] for r in trace_needs_attention(rows)] == ["stalled", "expired", "unwatched"]
    assert trace_needs_attention(None) == []
    source = (Path(__file__).resolve().parents[1] / "crons" / "heartbeat.py").read_text(encoding="utf-8")
    assert "trace_needs_attention(" in source                               # 心跳不另抄一份狀態集合


def test_expiry_line_parts_add_up_to_the_cumulative_total() -> None:
    from engine_b import event_watch as ew

    today_iso = NOW.isoformat()
    watches = [
        {"status": "expired", "wake_lead": "L1", "expiry_resolution": {"kind": "trace_closed", "at": today_iso},
         "expired_at": today_iso},
        {"status": "expired", "wake_lead": "L2", "expiry_resolution": {"kind": "lead_already_terminal"},
         "expired_at": "2026-01-01T00:00:00+00:00"},
        {"status": "expired", "kind": "fact_verification", "hypothesis_ref": "oa_x", "expired_at": today_iso},
        {"status": "expired", "kind": ew.SEMANTIC_KIND, "source_ref": "thesis:m.md#1", "expired_at": today_iso},
        {"status": "fired", "kind": "fact_verification", "expiry_resolution": {"kind": "touched"},
         "expired_at": "2026-01-01T00:00:00+00:00"},
        {"status": "active"},
    ]
    line = hb._expiry_line(watches, now=NOW, event_watch=ew)
    assert "今日 3｜累計 5" in line
    assert "追源結案 1" in line and "lead 早已終局 1" in line and "判定已發生 1" in line
    assert "待決 watch_decision 1｜等 thesis 複查 1｜等重讀 0" in line


def test_prescreen_line_and_quota_come_from_the_run_record(tmp_path: Path) -> None:
    record = {"steps": [
        {"key": "10a_prescreen_prepare", "status": "ok"},
        {"key": "10b_prescreen_propose", "status": "ok", "max_in_flight": 3, "elapsed_seconds": 41.5,
         "dropped_items": 2, "not_run_items": 7, "stopped": "time_limit"},
        {"key": "10c_prescreen_apply", "status": "ok", "summary": {
            "batch": 4, "flagged": 3, "rejected": 1, "no_text": 2, "no_fetcher": 5, "segmented": 1,
            "not_answered": 0, "unsent": 9,
            "by_verdict": {"likely_touches": 1, "likely_unrelated": 1, "cannot_tell": 1}}},
        {"key": "07a_triage_propose", "status": "ok",
         "calls": [{"rate_limit": {"status": "allowed_warning", "rateLimitType": "five_hour", "resetsAt": 1}}]},
    ]}
    path = tmp_path / "run.json"
    path.write_text(json.dumps(record), encoding="utf-8")
    lines = hb._prescreen_and_quota_lines(now=NOW, record_path=path)
    assert lines[0].startswith("預篩 4｜標旗 3（可能觸及 1／無關 1／看不出 1）｜無全文 2｜無 fetcher 5")
    # 9E.4：分段份數取代截斷；沒送出（丟掉的批／時限到了沒跑）與模型沒回分開印
    assert "｜分段 1 份" in lines[0] and "截斷" not in lines[0]
    assert "沒送出 9（丟掉的批 2、沒跑到 7：總時限到）｜同時 3 個、41.5 秒" in lines[0]
    assert "LLM 額度接近上限**（allowed_warning）" in lines[1] and "5 小時" in lines[1]
    missing = hb._prescreen_and_quota_lines(now=NOW, record_path=tmp_path / "nope.json")
    assert "執行紀錄" in missing[0]


# ---------------------------------------------------------------------------
# 段 2、段 4、摘要行
# ---------------------------------------------------------------------------

def test_new_names_line_is_ordered_by_first_mention_and_only_today(monkeypatch) -> None:
    from engine_b import leads

    today_iso = NOW.isoformat()
    rows = [{"ticker": "NEWB", "first_seen": today_iso, "sample_title": "second"},
            {"ticker": "NEWA", "first_seen": (NOW - timedelta(minutes=5)).isoformat(), "sample_title": "first"},
            {"ticker": "OLD", "first_seen": "2026-09-01T00:00:00+00:00", "sample_title": "old"}]
    monkeypatch.setattr(leads, "load", lambda *a, **k: {"leads": {}})
    monkeypatch.setattr(leads, "onboard_candidates", lambda store: rows)
    line = hb._new_names_line(now=NOW, leads_path=None)
    assert "名字 2**：NEWA（first）、NEWB（second）" in line and "累計被點名但未登記 3" in line
    monkeypatch.setattr(leads, "onboard_candidates", lambda store: rows[2:])
    assert "名字 0" in hb._new_names_line(now=NOW, leads_path=None)


@pytest.mark.parametrize("nav,expected", [
    (None, "還沒有 nav_exposure"),
    ({"status": "unavailable", "failure": "ValueError", "blockers": []}, "不是「沒有持股」"),
    ({"status": "available", "buckets": {"BETA": 0.6, "ALPHA": 0.3, "CASH": 0.1}, "positions": 5,
      "largest": {"ticker": "VWRA", "nav_pct": 0.26}}, "BETA 60.0%、ALPHA 30.0%、CASH 10.0%｜最大單筆 VWRA 26.0%"),
    ({"status": "available", "buckets": {"大盤": 0.9, "槓桿": 0.1}, "positions": 2,
      "largest": {"ticker": "VWRA", "nav_pct": 0.9}}, "不是乘上倍數後的曝險"),   # AGENTS：兩個槓桿指標不得混用
])
def test_nav_line(nav, expected) -> None:
    assert expected in hb._nav_line(nav)


def test_nav_exposure_summary_is_pure_and_keeps_failures() -> None:
    from webapp.materialize import nav_exposure_summary

    summary = nav_exposure_summary({"status": "available", "buckets": {"ALPHA": 0.4}, "cash_pct": 0.1,
                                    "positions": [{"ticker": "A", "nav_pct": 0.1}, {"ticker": "B", "nav_pct": 0.3}]})
    assert summary["largest"]["ticker"] == "B" and summary["positions"] == 2
    failed = nav_exposure_summary({"status": "unavailable", "failure": "ValueError", "blockers": ["x"]})
    assert failed["status"] == "unavailable" and failed["largest"] is None and failed["blockers"] == ["x"]


def test_summary_line_flags(tmp_path: Path, monkeypatch) -> None:
    import briefing.sources as sources

    monkeypatch.setattr(sources, "load_backup_status",
                        lambda now=None: dict(_HEALTHY_BACKUP, age_days=9, drive_status="skipped"))
    from engine_b import event_watch as ew

    _t2_registry(ew.WATCHES_PATH, [_pollable("ew_a", created="2026-08-31", checked="2026-09-01")])
    leads_path = tmp_path / "leads.json"
    leads_path.write_text(json.dumps({"harvest_log": []}), encoding="utf-8")
    record = tmp_path / "run.json"
    record.write_text(json.dumps({"schedule_check": {"status": "mismatch"}, "steps": [
        {"key": "01_harvest", "status": "failed"},
        {"key": "07a_triage_propose", "kind": "llm", "status": "skipped", "reason": "executor=none"}]}),
        encoding="utf-8")
    line = hb.summary_line(now=NOW, snapshot={"pq2.actionable": 4, "disproof.touched_pending": 1, "health.red": 2},
                           run_record_path=record, leads_path=leads_path, theme_nudge=True,
                           theme_line="**距上次掃題材 9 天**（2026-09-16；門檻 7 天）")
    assert line.startswith(f"Daily {TODAY.isoformat()}｜球在你 4")
    for flag in ("harvest 沒跑", "daily 失敗 1 步", "LLM 關閉（executor=none）", "排程不一致",
                 "反證觸及待處置 1", "健康紅燈 2", "距上次掃題材 9 天", "備份：超過 7 天、Drive 沒有這份",
                 f"T2 輪詢 {(TODAY - date(2026, 9, 1)).days} 天沒跑"):
        assert f"｜⚠ {flag}" in line, flag


def test_compose_returns_five_sections_snapshot_and_summary(tmp_path: Path) -> None:
    beat = hb.compose_heartbeat(now=NOW, state_dir=tmp_path, leads_path=tmp_path / "nope.json",
                                thesis_path=tmp_path / "nope.json", run_record_path=tmp_path / "nope.json",
                                capture_dir=tmp_path, snapshot_dir=tmp_path / "snap")
    assert [s.order for s in beat.sections] == [1, 2, 3, 4, 5]
    assert beat.sections[1].lines[0].startswith("較昨變動：尚無上一份快照")
    assert set(beat.snapshot) == set(hb.SNAPSHOT_KEYS) | set(hb.SNAPSHOT_SIDE_KEYS)
    assert beat.summary.startswith("Daily ")
    # 只存不比：side 鍵不在 diff 的清單裡（天天 +1 的最老天數放進去就是恆亮的一項）
    assert not set(hb.SNAPSHOT_SIDE_KEYS) & set(hb.SNAPSHOT_KEYS)


def test_daily_summary_template_reads_the_heartbeat_summary_file(tmp_path: Path) -> None:
    from crons import daily_task as dt

    run = dt.DailyRun(out_dir=tmp_path, clock=lambda: NOW)
    assert run._templates()["summary"] == "每日心跳", "⑱ 沒寫出摘要行就退回固定字串"
    assert run._templates()["summary_file"].endswith(f"heartbeat_{run.date}.summary.txt")
    (tmp_path / f"heartbeat_{run.date}.summary.txt").write_text("Daily 2026-09-25｜球在你 3｜⚠ 健康紅燈 1\n",
                                                               encoding="utf-8")
    assert run._templates()["summary"] == "Daily 2026-09-25｜球在你 3｜⚠ 健康紅燈 1"


def test_theme_scan_config_is_validated(tmp_path: Path) -> None:
    from engine_b.routine_config import load_theme_scan

    path = tmp_path / "c.json"
    path.write_text(json.dumps({"schema_version": "1"}), encoding="utf-8")
    assert load_theme_scan(path) == {"nudge_after_days": 7}
    path.write_text(json.dumps({"theme_scan": {"nudge_after_days": 0}}), encoding="utf-8")
    with pytest.raises(ValueError):
        load_theme_scan(path)
    assert load_theme_scan()["nudge_after_days"] == 7, "repo 的 config 要合法"


def test_quota_line_says_how_much_is_used_when_it_resets_and_prints_once(tmp_path: Path) -> None:
    """2026-10-01 使用者問「LLM 額度是什麼問題」：寫成人話——用了幾成、幾點重置（台北時間）、用完會怎樣；
    兩個 LLM 步驟看到的是同一個帳號額度，只印一行。"""
    limit = {"status": "allowed_warning", "rateLimitType": "seven_day", "utilization": 0.67, "resetsAt": 1791212400}
    record = {"steps": [
        {"key": "07a_triage_propose", "status": "ok", "calls": [{"rate_limit": limit}]},
        {"key": "10b_prescreen_propose", "status": "ok", "calls": [{"rate_limit": limit}]},
    ]}
    path = tmp_path / "run.json"
    path.write_text(json.dumps(record), encoding="utf-8")
    taipei = NOW.astimezone(timezone(timedelta(hours=8)))
    lines = hb._prescreen_and_quota_lines(now=taipei, record_path=path)
    quota = [l for l in lines if "LLM 額度接近上限" in l]
    assert len(quota) == 1
    line = quota[0]
    assert "7 天額度已用 67%" in line and "10-05 23:00 重置" in line
    assert "07a_triage_propose、10b_prescreen_propose" in line and "心跳照發" in line
    # 用量每天一行（2026-11-01）：警告行之後、也只印一次；舊格式只記一窗，另一窗寫「未回報」而不是 0%
    usage = [l for l in lines if l.startswith("LLM 額度：")]
    assert usage == ["LLM 額度：7 天 67%（10-05 23:00 重置）｜5 小時 未回報（舊格式只記一窗）"]
    assert lines.index(usage[0]) > lines.index(line)

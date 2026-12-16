"""互動 session 對本機排程的單向避讓。

事發（2026-08-31）：`AGENTS.md` 早就寫著「排程與互動 session 也算兩個 writer，
不能重疊」，但 06:30 只存在於散文與 OS 排程器設定裡——程式看不到，所以程式不可能
自己避開。repo 內 `filelock`／`flock`／pidfile 全部 0 命中。兩側寫同一組 authority 檔，
重疊時最危險的是**靜默的 lost update**，不是報錯。

驗收條件寫成「時間窗算得對、且跨窗的長 run 會被擋下」，不是「函式回得出一個 bool」——
後者在修好之前就已經成立。
"""

from __future__ import annotations

import json
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from scripts import writer_guard

TPE = ZoneInfo("Asia/Taipei")
SCHEDULE = {
    "timezone": "Asia/Taipei",
    "daily_local_time": "06:30",
    "expected_duration_minutes": 60,
    "guard_margin_minutes": 15,
}


def test_window_covers_margin_before_and_duration_after() -> None:
    now = datetime(2026, 8, 31, 12, 0, tzinfo=TPE)
    start, end = writer_guard._window(SCHEDULE, now)

    assert (start.hour, start.minute) == (6, 15), "起點＝觸發時間減 margin"
    assert (end.hour, end.minute) == (7, 45), "終點＝觸發＋預期時長＋margin"


def test_real_config_declares_a_schedule_window() -> None:
    """時間窗必須留在 config，不得回到只寫在散文裡的狀態。"""
    schedule = writer_guard._load_schedule()

    for key in (
        "timezone",
        "daily_local_time",
        "expected_duration_minutes",
        "guard_margin_minutes",
    ):
        assert key in schedule, key
    start, end = writer_guard._window(schedule, datetime.now(ZoneInfo(schedule["timezone"])))
    assert start < end


def test_check_reports_unsafe_when_the_run_would_cross_the_window(capsys, monkeypatch) -> None:
    """起跑時安全不代表跑到一半安全——跑到一半撞上最難收拾，所以要先算。"""

    # 22:00 起跑、跑 600 分鐘 → 隔天 08:00，會穿過 06:15 的窗。
    class _FixedDatetime(datetime):
        @classmethod
        def now(cls, tz=None):  # noqa: ARG003
            return datetime(2026, 8, 31, 22, 0, tzinfo=TPE)

    monkeypatch.setattr(writer_guard, "datetime", _FixedDatetime)
    monkeypatch.setattr(writer_guard, "_git", lambda *a: "")  # 乾淨的 tree，隔離變因

    code = writer_guard.main(["check", "--minutes", "600"])
    payload = json.loads(capsys.readouterr().out)

    assert code == 2
    assert payload["safe"] is False
    assert any("跨進" in reason for reason in payload["reasons"])


def test_check_is_safe_for_a_short_run_far_from_the_window(capsys, monkeypatch) -> None:
    class _FixedDatetime(datetime):
        @classmethod
        def now(cls, tz=None):  # noqa: ARG003
            return datetime(2026, 8, 31, 14, 0, tzinfo=TPE)

    monkeypatch.setattr(writer_guard, "datetime", _FixedDatetime)
    monkeypatch.setattr(writer_guard, "_git", lambda *a: "")
    # ⚠ 也要隔離**真實鎖檔**。第一版只 monkeypatch 了 `_git`，於是這條測試會在
    # 「排程正在跑（或留下孤兒鎖）」時失敗——2026-09-04 實測踩到：daily 06:32
    # 取鎖後中途結束，鎖未釋放，測試就紅了。
    # 那是環境狀態，不是被測邏輯；讀真實狀態的測試會在最不該紅的時候紅。
    monkeypatch.setattr(writer_guard, "_lock_holder", lambda: None)

    code = writer_guard.main(["check", "--minutes", "60"])
    payload = json.loads(capsys.readouterr().out)

    assert code == 0
    assert payload["safe"] is True
    assert payload["reasons"] == []


def test_check_refuses_when_the_working_tree_is_dirty(capsys, monkeypatch) -> None:
    """不乾淨的 tree 代表可能有另一個 writer 在跑，或上一輪沒收乾淨——兩者都不該疊上去。"""

    class _FixedDatetime(datetime):
        @classmethod
        def now(cls, tz=None):  # noqa: ARG003
            return datetime(2026, 8, 31, 14, 0, tzinfo=TPE)

    monkeypatch.setattr(writer_guard, "datetime", _FixedDatetime)
    monkeypatch.setattr(
        writer_guard, "_git", lambda *a: " M library/leads/todo_pool.json"
    )

    code = writer_guard.main(["check", "--minutes", "60"])
    payload = json.loads(capsys.readouterr().out)

    assert code == 2
    assert any("working tree" in reason for reason in payload["reasons"])


# ---------------------------------------------------------------------------
# 「今天那輪 daily 已經收工」（2026-09-12）
#
# 事發：使用者把 daily 改到 05:30，但 config 還是 06:30，於是窗避讓 06:15–07:45——
# **兩個方向都錯**：05:15–06:15 daily 真的在跑卻回 safe，06:45–07:45 daily 早就收工
# 卻擋住互動 session 約 1.5 小時。時間改掉只解決當下這一次；窗是純時鐘算術，
# 它結構上回答不了「跑完了沒」，所以延遲開跑或手動重跑時同樣的錯會再來一次。
#
# 這四條是**放寬一道 gate 時的收緊面**（`AGENTS.md`：放行與收緊必須同時發生）。
# 驗收寫成「窗內的判定真的翻轉了，而三個不該翻的情境沒有翻」，不是「函式回得出 bool」。


def _at(moment: datetime, monkeypatch, *, marker: datetime | None) -> None:
    """把時點、標記與環境固定下來；呼叫端接著自己跑 `main(["check", ...])`。

    ⚠ 真實鎖檔與 working tree 都要隔離——讀真實狀態的測試會在最不該紅的時候紅
    （2026-09-04 已踩過一次）。"""

    class _FixedDatetime(datetime):
        @classmethod
        def now(cls, tz=None):  # noqa: ARG003
            return moment

    monkeypatch.setattr(writer_guard, "datetime", _FixedDatetime)
    monkeypatch.setattr(writer_guard, "_git", lambda *a: "")
    monkeypatch.setattr(writer_guard, "_lock_holder", lambda: None)
    monkeypatch.setattr(writer_guard, "_load_schedule", lambda: dict(SCHEDULE))
    monkeypatch.setattr(writer_guard, "_daily_run_finished_at", lambda: marker)


def test_window_still_blocks_when_today_has_no_finish_marker(capsys, monkeypatch) -> None:
    """沒有標記＝fail closed。讀不到就當成還沒跑完，窗照常成立。"""
    _at(datetime(2026, 9, 12, 7, 0, tzinfo=TPE), monkeypatch, marker=None)
    code = writer_guard.main(["check", "--minutes", "10"])
    payload = json.loads(capsys.readouterr().out)

    assert code == 2
    assert payload["daily_done_today"] is False
    assert any("避讓窗" in reason for reason in payload["reasons"])


def test_window_clears_once_today_s_daily_has_finished(capsys, monkeypatch) -> None:
    """這一條就是修好的證據：同一個時點、同一個窗，判定從擋下翻成放行。"""
    _at(
        datetime(2026, 9, 12, 7, 0, tzinfo=TPE),
        monkeypatch,
        marker=datetime(2026, 9, 12, 6, 52, tzinfo=TPE),
    )
    code = writer_guard.main(["check", "--minutes", "10"])
    payload = json.loads(capsys.readouterr().out)

    assert code == 0, payload["reasons"]
    assert payload["daily_done_today"] is True
    assert payload["reasons"] == []


def test_yesterday_s_marker_does_not_open_today_s_window(capsys, monkeypatch) -> None:
    """昨天的標記開不了今天的門——否則它只需要被寫對一次，就永遠開著。"""
    _at(
        datetime(2026, 9, 12, 7, 0, tzinfo=TPE),
        monkeypatch,
        marker=datetime(2026, 9, 11, 6, 52, tzinfo=TPE),
    )
    code = writer_guard.main(["check", "--minutes", "10"])
    payload = json.loads(capsys.readouterr().out)

    assert code == 2
    assert payload["daily_done_today"] is False
    assert any("不算今天這輪" in reason for reason in payload["reasons"])


def test_marker_from_before_the_window_does_not_open_it(capsys, monkeypatch) -> None:
    """凌晨手動跑一次留下的標記，不能拿來開 06:15 才開始的窗——那時 daily 還沒跑。"""
    _at(
        datetime(2026, 9, 12, 7, 0, tzinfo=TPE),
        monkeypatch,
        marker=datetime(2026, 9, 12, 3, 10, tzinfo=TPE),
    )
    code = writer_guard.main(["check", "--minutes", "10"])
    payload = json.loads(capsys.readouterr().out)

    assert code == 2
    assert payload["daily_done_today"] is False


def test_scheduled_lock_still_blocks_even_with_a_valid_marker(capsys, monkeypatch) -> None:
    """補償控制：標記只放行時間窗那一條理由。daily 延遲重跑時由鎖擋下，標記不得介入。"""

    class _FixedDatetime(datetime):
        @classmethod
        def now(cls, tz=None):  # noqa: ARG003
            return datetime(2026, 9, 12, 7, 0, tzinfo=TPE)

    monkeypatch.setattr(writer_guard, "datetime", _FixedDatetime)
    monkeypatch.setattr(writer_guard, "_git", lambda *a: "")
    monkeypatch.setattr(writer_guard, "_load_schedule", lambda: dict(SCHEDULE))
    monkeypatch.setattr(
        writer_guard,
        "_daily_run_finished_at",
        lambda: datetime(2026, 9, 12, 6, 52, tzinfo=TPE),
    )
    monkeypatch.setattr(
        writer_guard,
        "_lock_holder",
        lambda: {"owner": "scheduled", "purpose": "daily", "expires_at": "2999-01-01T00:00:00+00:00"},
    )

    code = writer_guard.main(["check", "--minutes", "10"])
    payload = json.loads(capsys.readouterr().out)

    assert code == 2
    assert payload["daily_done_today"] is True, "標記本身有效"
    assert any("writer lock" in reason for reason in payload["reasons"]), "但鎖仍然獨立擋下"


# ---------------------------------------------------------------------------
# 排程 drain 的身分（2026-12-06 B 試跑）
#
# 排程 drain 在另一個行程跑 research-drain。它若也叫 interactive，同 owner＝續期：它拿著鎖時，你在別的視窗跑
# check 也會放行，兩個 writer 疊在一起。身分由環境變數交給它的行程；驗收寫成「誰的鎖擋誰」兩個方向都對。


def _owner_at(monkeypatch, *, env_owner: str | None, lock_owner: str | None) -> None:
    _at(datetime(2026, 12, 8, 7, 0, tzinfo=TPE), monkeypatch, marker=datetime(2026, 12, 8, 6, 46, tzinfo=TPE))
    if env_owner is None:
        monkeypatch.delenv(writer_guard.OWNER_ENV, raising=False)
    else:
        monkeypatch.setenv(writer_guard.OWNER_ENV, env_owner)
    lock = None if lock_owner is None else {"owner": lock_owner, "purpose": "x",
                                            "expires_at": "2999-01-01T00:00:00+00:00"}
    monkeypatch.setattr(writer_guard, "_lock_holder", lambda: lock)


def test_drain_lock_blocks_your_interactive_check(capsys, monkeypatch) -> None:
    _owner_at(monkeypatch, env_owner=None, lock_owner="scheduled_drain")
    code = writer_guard.main(["check", "--minutes", "10"])
    payload = json.loads(capsys.readouterr().out)

    assert code == 2
    assert payload["owner"] == "interactive"
    assert any("scheduled_drain" in reason for reason in payload["reasons"])


def test_drain_is_not_blocked_by_its_own_lock_but_is_by_yours(capsys, monkeypatch) -> None:
    from engine_b import writer_lock as wl
    _owner_at(monkeypatch, env_owner="scheduled_drain", lock_owner="scheduled_drain")
    assert writer_guard.main(["check", "--minutes", "10"]) == 2  # 同名不足以借用
    capsys.readouterr()
    monkeypatch.setenv(wl.BORROW_ENV, "child")
    monkeypatch.setattr(writer_guard, "_lock_holder", lambda: {
        "owner": wl.DRAIN_OWNER, "version": 2, "lease_id": "a"*32,
        "proof": "b"*64, "acquired_at": "2026-01-01T00:00:00+00:00", "renewed_at": "2026-01-01T00:00:00+00:00",
        "expires_at": "2999-01-01T00:00:00+00:00", "delegate": wl._digest("child")})
    assert writer_guard.main(["check", "--minutes", "10"]) == 0
    capsys.readouterr()

    _owner_at(monkeypatch, env_owner="scheduled_drain", lock_owner="interactive")
    code = writer_guard.main(["check", "--minutes", "10"])
    payload = json.loads(capsys.readouterr().out)
    assert code == 2
    assert any("interactive" in reason for reason in payload["reasons"])


def test_unknown_owner_fails_closed(monkeypatch) -> None:
    """讀不出自己是誰，就判斷不了眼前的鎖是不是自己的。"""
    _owner_at(monkeypatch, env_owner="scheduled", lock_owner=None)
    with pytest.raises(SystemExit):
        writer_guard.main(["check", "--minutes", "10"])


# ---------------------------------------------------------------------------
# working tree 不乾淨：是哪些檔、以及排程 drain 可以不擋的那一種（2026-12-09）
#
# 事發：排程 drain 試跑三天跳過兩天，理由都是「working tree 不乾淨」，紀錄裡沒有一個字說是哪些檔。回頭從逐字稿拼：
# 兩次都是前一晚的 session 中斷、沒人在場、鎖沒人拿。12-07 是寫到一半的程式（48 個已追蹤檔），擋是對的；
# 12-08 是四個還沒 commit 的新節錄（閒置九小時），白擋一整輪。
#
# 這是放寬一道 guard，所以驗收寫成兩面：「12-08 那一種真的從擋下翻成放行」，以及「其他每一種都沒有翻」
# （已追蹤檔的改動、範圍外的新檔、剛寫的檔、互動 session、鎖在別人手上、設定關著）。

PARK_RULE = {"enabled": True, "globs": ["library/raw/*.txt"], "idle_minutes": 60}
NOW_1208 = datetime(2026, 12, 8, 7, 0, tzinfo=TPE)  # `_owner_at` 固定的時點：daily 06:46 收工之後
EXCERPTS = ["library/raw/mops_1815_fs_2023_income_statement_excerpt.txt",
            "library/raw/mops_1815_fs_2025_income_statement_excerpt.txt"]


def _status(*entries: str) -> str:
    """`git status --porcelain=v1 -z` 的長相：每筆以 NUL 結尾。"""
    return "".join(entry + "\0" for entry in entries)


def _tree(tmp_path, monkeypatch, *, owner: str | None, status: str, rule=PARK_RULE, age_minutes: float = 540,
          lock_owner: str | None = None) -> None:
    """把 12-08 早上的現場搭起來：`tmp_path` 當 repo 根，狀態列出來的新檔真的寫在裡面、修改時間往前推。"""
    import os

    _owner_at(monkeypatch, env_owner=owner, lock_owner=lock_owner)
    monkeypatch.setattr(writer_guard, "ROOT", tmp_path)
    monkeypatch.setattr(writer_guard, "_git", lambda *a: status if a[0] == "status" else "abc123")
    monkeypatch.setattr(writer_guard, "_park_rule", lambda: rule)
    stamp = NOW_1208.timestamp() - age_minutes * 60
    for field in status.split("\0"):
        if field.startswith("?? "):
            path = tmp_path / field[3:]
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("節錄\n", encoding="utf-8")
            os.utime(path, (stamp, stamp))


def _check(capsys) -> tuple[int, dict]:
    code = writer_guard.main(["check", "--minutes", "315"])
    return code, json.loads(capsys.readouterr().out)


def test_dirty_check_says_which_files(capsys, monkeypatch, tmp_path) -> None:
    """L12：會改變輸出的輸入必須出現在輸出的證據欄位裡——「不乾淨」要指得出是哪些檔、最後什麼時候改的。"""
    _tree(tmp_path, monkeypatch, owner=None, status=_status(" M webapp/app.js", "?? library/raw/a_excerpt.txt"))
    code, payload = _check(capsys)

    assert code == 2 and payload["reason_codes"] == ["dirty_tree"]
    assert payload["dirty"]["count"] == 2 and payload["dirty"]["tracked"] == 1 and payload["dirty"]["untracked"] == 1
    assert payload["dirty"]["sample"] == [" M webapp/app.js", "?? library/raw/a_excerpt.txt"]
    assert payload["dirty"]["newest_change"] == "2026-12-07T22:00:00+08:00"
    assert payload["parked"] == [] and payload["park_refused"] is None, "互動 session 沒有停放這回事"


def test_clean_tree_reports_no_dirty_evidence(capsys, monkeypatch, tmp_path) -> None:
    _tree(tmp_path, monkeypatch, owner="scheduled_drain", status="")
    code, payload = _check(capsys)
    assert code == 0 and payload["dirty"] is None and payload["parked"] == [] and payload["reason_codes"] == []


def test_drain_is_not_blocked_by_parked_new_excerpts(capsys, monkeypatch, tmp_path) -> None:
    """這一條就是修好的證據：12-08 早上的現場（只有前一晚留下的新節錄），判定從擋下翻成放行。"""
    _tree(tmp_path, monkeypatch, owner="scheduled_drain", status=_status(*(f"?? {path}" for path in EXCERPTS)))
    code, payload = _check(capsys)

    assert code == 0, payload["reasons"]
    assert payload["safe"] is True and payload["reasons"] == [] and payload["reason_codes"] == []
    assert payload["parked"] == EXCERPTS, "放行的同時列出是哪些檔——入口要寫進 prompt、跑完要核對"
    assert payload["dirty"]["count"] == 2, "證據照留：它們還在那裡，只是不擋"


def test_the_same_files_still_block_your_interactive_check(capsys, monkeypatch, tmp_path) -> None:
    """停放只對排程 drain 成立：你自己在場，看得到那些檔，該收的自己收。"""
    _tree(tmp_path, monkeypatch, owner=None, status=_status(*(f"?? {path}" for path in EXCERPTS)))
    code, payload = _check(capsys)
    assert code == 2 and payload["reason_codes"] == ["dirty_tree"] and payload["parked"] == []


@pytest.mark.parametrize("status, kwargs, words", [
    # 12-07 那一種：寫到一半的程式——照舊擋，而且說得出是哪一個
    (_status(" M webapp/app.js", f"?? {EXCERPTS[0]}"), {}, "已追蹤的檔被改動（例 webapp/app.js）"),
    (_status(f"A  {EXCERPTS[0]}"), {}, "已追蹤的檔被改動"),                      # 已經 git add 的不算停放
    (_status(f"R  {EXCERPTS[0]}", "library/raw/old_excerpt.txt"), {}, "已追蹤的檔被改動"),
    (_status("?? docs/plans/draft.md"), {}, "不在停放範圍"),
    (_status("?? library/raw/sub/deep_excerpt.txt"), {}, "不在停放範圍"),        # `*` 不跨目錄
    (_status("?? library/raw/dir.txt/inner.py"), {}, "不在停放範圍"),            # 層數要一樣，不是只比前三層
    (_status("?? library/raw/note.meta.json"), {}, "不在停放範圍"),
    (_status("?? xlibrary/raw/a_excerpt.txt"), {}, "不在停放範圍"),              # 從 repo 根對齊
    (_status("?? library/raw/has space.txt"), {}, "不在停放範圍"),               # 檔名只收一般字元
    (_status("?? library/raw/tests.py"), {}, "不在停放範圍"),
    (_status(f"?? {EXCERPTS[0]}"), {"age_minutes": 20}, "20 分鐘前才寫"),        # 可能有人正在寫
    (_status(f"?? {EXCERPTS[0]}"), {"rule": None}, "停放沒開"),
    (_status(*(f"?? library/raw/f{n:02d}.txt" for n in range(41))), {}, "超過停放上限"),
])
def test_everything_else_still_blocks_the_drain(capsys, monkeypatch, tmp_path, status, kwargs, words) -> None:
    _tree(tmp_path, monkeypatch, owner="scheduled_drain", status=status, **kwargs)
    code, payload = _check(capsys)

    assert code == 2 and payload["safe"] is False
    assert payload["reason_codes"] == ["dirty_tree"] and payload["parked"] == []
    assert words in payload["park_refused"], payload["park_refused"]


def test_parked_files_do_not_open_any_other_door(capsys, monkeypatch, tmp_path) -> None:
    """補償控制：停放只放行「working tree 不乾淨」這一條理由；鎖在你手上時照樣擋。"""
    _tree(tmp_path, monkeypatch, owner="scheduled_drain", status=_status(f"?? {EXCERPTS[0]}"),
          lock_owner="interactive")
    code, payload = _check(capsys)
    assert code == 2 and payload["reason_codes"] == ["lock_held"] and payload["parked"] == [EXCERPTS[0]]


def test_real_park_rule_comes_from_the_drain_config(monkeypatch, tmp_path) -> None:
    assert writer_guard._park_rule() == PARK_RULE
    monkeypatch.setattr(writer_guard, "CONFIG", tmp_path / "missing.json")
    assert writer_guard._park_rule() is None, "設定讀不到＝不停放（照舊擋），不是放行"
    (tmp_path / "missing.json").write_text('{"drain": {"enabled": "yes"}}', encoding="utf-8")
    assert writer_guard._park_rule() is None, "設定不合法也一樣"


def test_dirty_entries_parse_what_git_really_prints(tmp_path, monkeypatch) -> None:
    """用真的 git 開一個小 repo：第一筆狀態碼以空白開頭、沒被追蹤的目錄要展開到檔、檔名有空白、改名佔兩格。"""
    import subprocess

    def git(*args: str) -> None:
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "core.autocrlf=false",
                        *args], cwd=tmp_path, check=True, capture_output=True)

    git("init", "-q")
    for name in ("a.py", "old name.txt"):
        (tmp_path / name).write_text("x\n", encoding="utf-8")
    git("add", ".")
    git("commit", "-q", "-m", "init")
    (tmp_path / "a.py").write_text("y\n", encoding="utf-8")
    git("mv", "old name.txt", "new name.txt")
    (tmp_path / "library" / "raw").mkdir(parents=True)
    (tmp_path / "library" / "raw" / "b_excerpt.txt").write_text("z\n", encoding="utf-8")

    monkeypatch.setattr(writer_guard, "ROOT", tmp_path)
    assert sorted(writer_guard._dirty_entries()) == [
        (" M", "a.py"), ("??", "library/raw/b_excerpt.txt"), ("R ", "new name.txt")]


# ---------------------------------------------------------------------------
# 放鎖時提醒「明早排程 drain 會整輪跳過」（Phase 9E Step 9E.7）
#
# 事發 12-07：前一晚的 session 中斷、已追蹤檔沒 commit，隔天 drain 整輪跳過——沒有人在放鎖那一刻被告知。
# 煞車住在真的有人走的路上（收工一定會跑 release）；只提醒、不擋，exit code 照舊。判準與 drain 開工時同一支（不看閒置時間）。

def _release(capsys, monkeypatch) -> tuple[int, dict, str]:
    monkeypatch.setattr(writer_guard, "_lock_release", lambda owner: True)
    code = writer_guard.main(["release"])
    captured = capsys.readouterr()
    return code, json.loads(captured.out), captured.err


def test_release_on_a_clean_tree_says_nothing(capsys, monkeypatch, tmp_path) -> None:
    _tree(tmp_path, monkeypatch, owner=None, status="")
    code, payload, err = _release(capsys, monkeypatch)
    assert code == 0 and payload == {"released": True, "overnight_blockers": None} and err == ""


@pytest.mark.parametrize("age_minutes", [540, 1])
def test_release_with_only_parkable_excerpts_says_nothing(capsys, monkeypatch, tmp_path, age_minutes) -> None:
    """停放範圍內的新節錄不擋 drain——剛寫的也一樣（到明早就閒置夠久了），所以不提醒。"""
    _tree(tmp_path, monkeypatch, owner=None, status=_status(*(f"?? {path}" for path in EXCERPTS)),
          age_minutes=age_minutes)
    code, payload, err = _release(capsys, monkeypatch)
    assert code == 0 and payload["overnight_blockers"] is None and err == ""


@pytest.mark.parametrize("status, example, tracked", [
    (_status(" M webapp/app.js", f"?? {EXCERPTS[0]}"), "webapp/app.js", 1),    # 12-07 那一種
    (_status("?? docs/plans/draft.md"), "docs/plans/draft.md", 0),             # 範圍外的新檔
])
def test_release_with_work_in_progress_warns_and_still_releases(capsys, monkeypatch, tmp_path,
                                                                status, example, tracked) -> None:
    _tree(tmp_path, monkeypatch, owner=None, status=status)
    code, payload, err = _release(capsys, monkeypatch)

    assert code == 0 and payload["released"] is True, "只提醒、不擋放鎖"
    blockers = payload["overnight_blockers"]
    assert blockers["example"] == example and blockers["tracked"] == tracked
    assert blockers["count"] == status.count("\0")
    assert "明早排程 drain 會整輪跳過" in err and writer_guard.SHELF_COMMAND in err and example in err


def test_drain_releasing_its_own_lock_gets_no_overnight_warning(capsys, monkeypatch, tmp_path) -> None:
    """排程 drain 的樹由入口事後核對（`dirty_after`）；提醒是給收工的人看的。"""
    _tree(tmp_path, monkeypatch, owner="scheduled_drain", status=_status(" M webapp/app.js"))
    monkeypatch.setattr(writer_guard, "owns", lambda *_: True)
    code, payload, err = _release(capsys, monkeypatch)
    assert not payload["released"] and payload["borrowed"]
    assert code == 0 and payload["overnight_blockers"] is None and err == ""

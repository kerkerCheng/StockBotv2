"""互動 session 對本機排程的單向避讓檢查。

`AGENTS.md`：「同一 working tree 只讓一個 agent 寫入……排程與互動 session 也算兩個
writer，不能重疊。」但在 2026-08-31 之前，這條規則的執行力**只有「人要記得」**——
06:30 這個時間只存在於散文與 OS 排程器設定，程式看不到，於是程式也不可能自己避開。
repo 內 `filelock`／`flock`／pidfile 全部 0 命中，沒有任何互斥機制。

兩側寫的是同一組本機 authority 檔：`library/leads/pending_leads.json`、
`todo_pool.json`、`event_watches.json`、`hypotheses.json`。重疊時最危險的不是報錯，是**靜默的
lost update**——daily 剛 harvest 進來的 lead 被互動 session 用舊記憶體狀態覆蓋掉，
沒有任何東西會叫。

時間窗是提早避讓；真正的雙向互斥由兩側共用 writer lock 執行。state 不再進 Git，
所以「期間是否出現 publisher commit」已不是有效訊號，也不再提供 verify 子命令。

用法：
    python scripts/writer_guard.py check      # 現在可否開始長時間寫入（exit 2＝不可）
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "config" / "daily_routine.json"

sys.path.insert(0, str(ROOT))
from engine_b.writer_lock import (  # noqa: E402
    DRAIN_OWNER,
    INTERACTIVE_OWNER,
    WriterLockHeld, WriterOwnerRefused, BORROW_ENV, fingerprint, recover, owns, _session,
    acquire as _lock_acquire,
    holder as _lock_holder,
    is_stale as _lock_is_stale,
    release as _lock_release,
    run_finished_at as _daily_run_finished_at,
)

#: 這個行程以誰的身分查鎖、取鎖、放鎖（2026-12-06 B 試跑）。沒設＝互動 session；排程 drain 的行程由
#: `crons/scheduled_drain.py` 設成 `scheduled_drain`，它開的 claude 與其子行程（這支腳本）都繼承。
#: 封閉字彙：其他值 fail closed——讀不出自己是誰，就判斷不了眼前的鎖是不是自己的。
OWNER_ENV = "STOCKBOT_WRITER_OWNER"
SESSION_OWNERS = (INTERACTIVE_OWNER, DRAIN_OWNER)


def _owner() -> str:
    raw = os.environ.get(OWNER_ENV) or ""
    if not raw:
        return INTERACTIVE_OWNER
    if raw not in SESSION_OWNERS:
        raise SystemExit(f"{OWNER_ENV}={raw!r} 不在 {SESSION_OWNERS} 之內——判斷不了眼前的鎖是不是自己的，fail closed")
    return raw


def _load_schedule() -> dict:
    """時間窗讀 `schedule`——**與 Windows 工作同一個來源**（Phase 1 Step 1.2a：時間只住 config，
    `scripts/register_daily_task.py` 由它導出工作、`crons/daily_task.py` 每次比對）。
    驗證走 `engine_b.routine_config.load_schedule`（唯一的驗證器），不合法就 fail closed。"""
    from engine_b.routine_config import load_schedule

    try:
        return load_schedule(CONFIG)
    except (OSError, ValueError) as exc:
        # fail closed：讀不到時間窗就當成不安全，不猜一個預設值。
        raise SystemExit(f"config/daily_routine.json 的 schedule 讀不到或不合法：{exc}；無法判斷排程時間窗")


def _git(*args: str) -> str:
    from engine_b.writer_lock import require_primary
    if ROOT == Path(__file__).resolve().parents[1]:
        require_primary()
    result = subprocess.run(
        ["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8"
    )
    if result.returncode:
        raise WriterOwnerRefused("git 狀態讀取失敗，無法確認可寫入")
    # 只去尾端換行：`status` 第一筆的狀態碼可能以空白開頭（` M path`），整段 strip 會把它吃掉。
    return (result.stdout or "").rstrip("\r\n")


# ---------------------------------------------------------------------------
# working tree 不乾淨：是哪些檔（證據），以及排程 drain 可以不擋的那一種（停放）
#
# 事發（2026-12-07、12-08）：排程 drain 試跑三天跳過兩天，理由都是「working tree 不乾淨」，紀錄裡卻沒有一個字說
# 是哪些檔——回頭只能從逐字稿拼。拼出來兩次都不是「另一個 writer 正在跑」：前一晚的 session 中斷、沒人在場、
# 鎖沒人拿。12-07 是寫到一半的程式（48 個已追蹤檔被改），擋是對的；12-08 是四個還沒 commit 的新節錄
# （`library/raw/*.txt`，閒置九小時），擋掉一整輪研究是白擋。
#
# 所以兩件事：①不乾淨時把「哪些檔」放進輸出（L12：會改變輸出的輸入必須出現在輸出的證據欄位裡）；
# ②**只對排程 drain 的身分**，工作目錄裡沒 commit 的東西全部是「閒置夠久、落在 config 宣告範圍內的新檔」時不算不乾淨，
# 輸出列在 `parked`。它們照樣留在原地、照樣沒被追蹤——drain 不碰它們（入口事後核對），原 session 回來自己收。
#
# ⚠ 不是「入口替它 commit」：`library/raw/*.txt` 也可能是還沒補排除行的逐字稿全文（`.gitignore` 81–87 行就是這樣
# 排除的），程式替人 commit＋push 等於替人公開。也不是「對 drain 行程藏起來」：`core.excludesFile` 與
# `.git/info/exclude` 的優先序都低於 `.gitignore` 的 `!library/raw/*.txt`，藏不住（2026-12-09 實測）。

#: 一次最多停放幾個檔；超過就不像「上一個 session 留下的幾份節錄」，照舊擋。
PARK_MAX_FILES = 40
#: 停放的檔名只收這些字元：路徑要原樣寫進 prompt 與比對，不處理引號、空白與跳脫。
_PLAIN_PATH = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]*")


def _dirty_entries() -> list[tuple[str, str]]:
    """工作目錄裡每一個沒 commit 的東西：(兩碼狀態, 路徑)。`-z`：路徑不加引號；`-uall`：沒被追蹤的目錄展開到檔。"""
    fields = _git("status", "--porcelain=v1", "-z", "-uall").split("\0")
    entries: list[tuple[str, str]] = []
    index = 0
    while index < len(fields):
        field = fields[index]
        index += 1
        if len(field) < 4:
            continue
        code, path = field[:2], field[3:]
        if "R" in code or "C" in code:
            index += 1  # 改名／複製：下一格是原路徑
        entries.append((code, path))
    return entries


def _dirty_evidence(entries: list[tuple[str, str]], tz: ZoneInfo) -> dict:
    newest: float | None = None
    for _code, path in entries:
        try:
            stamp = (ROOT / path).stat().st_mtime
        except OSError:
            continue  # 被刪掉的檔沒有修改時間
        newest = stamp if newest is None else max(newest, stamp)
    untracked = sum(1 for code, _path in entries if code == "??")
    return {
        "count": len(entries),
        "tracked": len(entries) - untracked,
        "untracked": untracked,
        "newest_change": (
            None if newest is None
            else datetime.fromtimestamp(newest, tz).isoformat(timespec="seconds")
        ),
        "sample": [f"{code} {path}" for code, path in entries[:8]],
    }


def _park_rule() -> dict | None:
    """`drain.park_untracked`；沒寫、關著、或設定讀不到都回 None（＝不停放，照舊擋）。"""
    from engine_b.routine_config import load_drain

    try:
        rule = load_drain(CONFIG).get("park_untracked")
    except (OSError, ValueError):
        return None
    return rule if isinstance(rule, dict) and rule.get("enabled") else None


def _glob_hit(path: str, glob: str) -> bool:
    """逐層比對（`*` 不跨 `/`、從 repo 根對齊）：`library/raw/*.txt` 不收 `library/raw/x/y.txt`。"""
    have, want = path.split("/"), glob.split("/")
    return len(have) == len(want) and all(fnmatch.fnmatchcase(a, b) for a, b in zip(have, want))


def _parkable(entries: list[tuple[str, str]], rule: dict | None, now: datetime) -> tuple[list[str], str | None]:
    """(停放的路徑, None)＝沒 commit 的東西全部是上一個 session 留下的新研究檔，排程 drain 可以不碰它們照跑；
    ([], 理由)＝不能這樣看。**全部符合才算**：有一個已追蹤檔被改、一個範圍外的新檔、一個剛寫的檔，就整輪照舊擋。"""
    paths, refused = _park_scope(entries, rule)
    if refused is not None:
        return [], refused
    limit = float(rule["idle_minutes"])
    for path in paths:
        try:
            age = (now.timestamp() - (ROOT / path).stat().st_mtime) / 60
        except OSError:
            return [], f"{path} 讀不到修改時間"
        if age < limit:
            return [], f"{path} {max(age, 0):.0f} 分鐘前才寫（不到 {limit:g} 分），可能有人正在寫"
    return paths, None


def _park_scope(entries: list[tuple[str, str]], rule: dict | None) -> tuple[list[str], str | None]:
    """`_parkable` 不看時間的那一半：範圍、已追蹤檔、上限。放鎖時的提醒也問它——到明早每個檔都閒置夠久了，
    剩下會擋的只有這一半（Phase 9E Step 9E.7；同一套判準，不另寫一份）。"""
    if rule is None:
        return [], "停放沒開（config 的 drain.park_untracked）"
    tracked = [path for code, path in entries if code != "??"]
    if tracked:
        return [], (f"有 {len(tracked)} 個已追蹤的檔被改動（例 {tracked[0]}），"
                    "寫到一半的程式或文件不能繞過")
    paths = [path for _code, path in entries]
    globs = [str(glob) for glob in rule.get("globs") or []]
    outside = [path for path in paths
               if not (_PLAIN_PATH.fullmatch(path) and any(_glob_hit(path, glob) for glob in globs))]
    if outside:
        return [], f"有 {len(outside)} 個新檔不在停放範圍 {globs}（例 {outside[0]}）"
    if len(paths) > PARK_MAX_FILES:
        return [], f"{len(paths)} 個新檔超過停放上限 {PARK_MAX_FILES}，不像是上一個 session 留下的"
    return paths, None


def _window(schedule: dict, now: datetime) -> tuple[datetime, datetime]:
    """回傳今日 daily 的避讓窗 [start, end)。"""
    hour, minute = (int(part) for part in str(schedule["daily_local_time"]).split(":"))
    margin = timedelta(minutes=float(schedule["guard_margin_minutes"]))
    duration = timedelta(minutes=float(schedule["expected_duration_minutes"]))
    fire = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    return fire - margin, fire + duration + margin


def _check(args: argparse.Namespace) -> dict:
    owner = _owner()
    schedule = _load_schedule()
    tz = ZoneInfo(str(schedule["timezone"]))
    now = datetime.now(tz)
    start, end = _window(schedule, now)

    reasons: list[str] = []
    # 每條理由各帶一個封閉字彙的代碼（daily_window／crosses_window／dirty_tree／lock_held）：消費端要分辨
    # 「只有 working tree 不乾淨」時讀代碼，不比對中文句子（L16：分類跟著資料走）。
    codes: list[str] = []

    def refuse(code: str, text: str) -> None:
        codes.append(code)
        reasons.append(text)

    # 「今天那輪 daily 已經收工」——窗與鎖都回答不了這件事（2026-09-12）。
    # 窗是純時鐘算術，鎖只說「現在有沒有人在寫」；於是 daily 早就跑完之後窗仍然
    # 擋著互動 session（實測擋掉約 1.5 小時，那段時間沒有任何 writer）。
    #
    # ⚠ 兩個條件缺一不可，缺了就是一把永久開著的門：
    #   ① 標記必須是**今天**的（本地日期相同）——昨天的標記不能開今天的門；
    #   ② 收工時刻必須**在窗開始之後**——凌晨手動跑一次的標記，不能拿來開 05:15
    #      才開始的那個窗（那正是 daily 還沒跑的時段）。
    # ⚠ 補償控制沿用既有那個、不另開放行條件：標記只放行**時間窗**這一條理由，
    #   下面的 `scheduled` 鎖仍然獨立成立——「daily 延遲重跑」由鎖擋，標記不介入。
    finished_at = _daily_run_finished_at()
    finished_local = finished_at.astimezone(tz) if finished_at is not None else None
    daily_done_today = (
        finished_local is not None
        and finished_local.date() == now.date()
        and finished_local >= start
    )
    if start <= now < end and not daily_done_today:
        refuse(
            "daily_window",
            f"現在（{now:%H:%M} {schedule['timezone']}）落在 daily 避讓窗 "
            f"{start:%H:%M}–{end:%H:%M} 內"
            + ("" if finished_local is None
               else f"（最近一次收工 {finished_local:%m-%d %H:%M}，不算今天這輪）")
        )

    # 長時間 run 會不會跨進窗內——這是本檢查最有價值的一項：
    # 起跑時安全不代表跑到一半安全，而跑到一半才撞上最難收拾。
    horizon = timedelta(minutes=float(args.minutes))
    finish = now + horizon
    next_start = start if now < start else start + timedelta(days=1)
    if finish >= next_start:
        refuse(
            "crosses_window",
            f"預計 {args.minutes} 分鐘的 run 會跨進 {next_start:%m-%d %H:%M} 開始的避讓窗",
        )

    entries = _dirty_entries()
    dirty: dict | None = None
    parked: list[str] = []
    park_refused: str | None = None
    if entries:
        dirty = _dirty_evidence(entries, tz)
        if owner == DRAIN_OWNER:  # 停放只對排程 drain 成立；互動 session 照舊擋（你自己在場，看得到那些檔）
            parked, park_refused = _parkable(entries, _park_rule(), now)
        if not parked:
            refuse(
                "dirty_tree",
                "working tree 不乾淨——另一個 writer 可能正在進行中，或上一輪沒收乾淨",
            )

    # Writer lock（ROADMAP #2）：時間窗防不了延遲開跑（2026-08-29 實測排程 08:21
    # 才收尾），鎖補上這一塊——排程 harvest 一開跑就 acquire(scheduled)，
    # 不管幾點開的跑，check 都看得到。
    lock = _lock_holder()
    if lock is not None and not owns(lock, owner):
        refuse("lock_held", f"writer lock 由 {lock.get('owner')!r} 持有中"
               f"（purpose={lock.get('purpose')!r}，expires_at={lock.get('expires_at')}）"
               + ("，已過期或損毀，須查明舊程序已停止並復原" if _lock_is_stale(lock) else ""))

    payload = {
        "safe": not reasons,
        "owner": owner,
        "now_local": now.isoformat(),
        "timezone": str(schedule["timezone"]),
        "daily_window": [start.isoformat(), end.isoformat()],
        "daily_run_finished_at": finished_local.isoformat() if finished_local else None,
        "daily_done_today": daily_done_today,
        "planned_minutes": args.minutes,
        "head": _git("rev-parse", "HEAD"),
        "writer_lock": lock,
        "reasons": reasons,
        "reason_codes": codes,
        # 沒 commit 的是哪些檔（乾淨＝None）；`parked`＝排程 drain 這一輪不碰、也不被它們擋的新檔；
        # `park_refused`＝排程 drain 為什麼不能把它們當成停放（互動 session 恆為 None）。
        "dirty": dirty,
        "parked": parked,
        "park_refused": park_refused,
    }
    if lock is not None and _lock_is_stale(lock):
        payload["recovery_digest"] = fingerprint()
    return payload


def cmd_check(args: argparse.Namespace) -> int:
    payload = _check(args)
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if payload["safe"] else 2


def cmd_acquire(args: argparse.Namespace) -> int:
    """互動 session（或排程 drain，見 `OWNER_ENV`）取得 writer lock（排程 harvest 撞到會 fail closed 讓開）。"""
    def preflight() -> None:
        result = _check(args)
        if not result["safe"]:
            raise WriterOwnerRefused("、".join(result["reasons"]))

    if _owner() == INTERACTIVE_OWNER and not _session():
        raise WriterOwnerRefused("缺少穩定的 session 身分，請使用同一個 Codex 對話或獨立 STOCKBOT_WRITER_SESSION")
    if _owner() == DRAIN_OWNER and not os.environ.get(BORROW_ENV):
        raise WriterOwnerRefused("排程工具缺少父程序借用憑據")
    try:
        lock = _lock_acquire(
            _owner(),
            ttl_minutes=args.minutes, preflight=preflight,
            purpose=args.purpose or "interactive write phase",
        )
    except WriterLockHeld as exc:
        print(
            json.dumps(
                {"acquired": False, "holder": exc.holder}, ensure_ascii=False, indent=2
            )
        )
        return 2
    print(json.dumps({"acquired": True, "lock": lock}, ensure_ascii=False, indent=2))
    return 0


#: 放鎖提醒裡給的命令（互動專用入口，見 `scripts/wip_shelf.py`）。
SHELF_COMMAND = "python scripts/wip_shelf.py park"


def _overnight_blockers() -> dict | None:
    """放鎖這一刻：主樹裡有沒有會讓明早排程 drain 整輪跳過的東西（`dirty_tree`）。

    事發（2026-12-07）：前一晚的 session 中斷、48 個已追蹤檔沒 commit，隔天排程 drain 整輪跳過——擋是對的，
    但沒有人在放鎖那一刻被告知。判準與 drain 開工時同一支 `_park_scope`（不看閒置時間：到明早都閒置夠久了）。
    None＝不會擋（乾淨，或只剩停放範圍內的新節錄）。"""
    entries = _dirty_entries()
    if not entries:
        return None
    _paths, refused = _park_scope(entries, _park_rule())
    if refused is None:
        return None
    tracked = [path for code, path in entries if code != "??"]
    return {"count": len(entries), "tracked": len(tracked),
            "example": (tracked or [path for _code, path in entries])[0], "why": refused}


def cmd_release(args: argparse.Namespace) -> int:
    owner = _owner()
    if owner == DRAIN_OWNER:
        borrowed = owns(_lock_holder(), owner)
        print(json.dumps({"released": False, "borrowed": borrowed, "overnight_blockers": None}))
        return 0 if borrowed else 2
    released = _lock_release(owner)
    # 只提醒、不擋（exit code 照舊）：煞車要住在真的有人走的路上——收工一定會跑 release。排程 drain 自己放鎖時不提醒
    # （它的樹由入口事後核對，見 `crons/scheduled_drain.py`）。
    blockers = _overnight_blockers() if owner == INTERACTIVE_OWNER else None
    print(json.dumps({"released": released, "overnight_blockers": blockers}, ensure_ascii=False))
    if blockers is not None:
        print(
            f"\n⚠⚠ 主樹還有 {blockers['count']} 個沒 commit 的東西（已追蹤檔改動 {blockers['tracked']} 個，"
            f"例 {blockers['example']}）——**明早排程 drain 會整輪跳過**。\n"
            f"   原因：{blockers['why']}\n"
            f"   Step 沒做完要過夜，就把它收進旁支（主樹回到乾淨、明早照跑；回來再放回）：\n"
            f"     {SHELF_COMMAND}\n"
            f"   做完了的就 commit；`library/raw/*.txt` 閒置的新節錄不擋（停放範圍）。",
            file=sys.stderr,
        )
    return 0 if released else 2


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    check = sub.add_parser("check", help="現在可否開始長時間寫入")
    check.add_argument(
        "--minutes",
        type=float,
        default=120,
        help="預計這段 run 會跑多久（分鐘）；用來判斷會不會跨進避讓窗",
    )
    check.set_defaults(func=cmd_check)

    acq = sub.add_parser("acquire", help="互動 session 取得 writer lock")
    acq.add_argument("--minutes", type=float, default=90, help="TTL（分鐘）")
    acq.add_argument("--purpose", help="要做什麼（現形在對方的 fail closed 訊息裡）")
    acq.set_defaults(func=cmd_acquire)

    rel = sub.add_parser("release", help="釋放互動 session 的 writer lock")
    rel.set_defaults(func=cmd_release)

    recovery = sub.add_parser("recover", help="已查證舊行程樹停止、核對寫入後，復原到期或損毀鎖")
    recovery.add_argument("--expected", required=True)
    recovery.add_argument("--reason", required=True)
    recovery.add_argument("--confirmed-stopped", required=True, action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.command == "recover":
            receipt = recover(args.expected, args.reason)
            print(json.dumps({"recovered": True, "receipt": str(receipt)}))
            return 0
        return int(args.func(args))
    except (WriterOwnerRefused, WriterLockHeld, OSError, ValueError) as exc:
        print(json.dumps({"safe": False, "acquired": False, "reasons": [str(exc)],
                          "reason_codes": ["writer_refused"]}, ensure_ascii=False))
        return 2


if __name__ == "__main__":
    sys.exit(main())

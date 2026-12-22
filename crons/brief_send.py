"""crons/brief_send.py — Discord 短版一天只寄一次：drain 跑完就寄、最晚照寄時刻照寄（Phase 9C Step 9C.5 讀②修正）。

2026-12-10 使用者讀完當天短版問「我要怎麼知道 drain 完沒？」「5 是開工前的數字？…很不直覺」，回「改吧 還是daily也提早一點
這樣我早上才能看到」，並選「07:30 前」：daily 提早到 05:10、drain 約 05:55 開工並被告知 07:20 前收工；短版 drain 跑完就寄、
最晚 07:30 照寄並寫明還在跑；drain 跑完 APP 每日頁跟著更新。

## 為什麼不是 daily 自己等

daily 是窄管線（零工具 LLM、封閉步驟清單），研究在另一個 Windows 工作裡跑（`crons/scheduled_drain.py`）。讓 daily 的行程
空等兩小時，等於把 drain 的時限掛回 daily 身上；所以寄送改成「誰先走到誰寄」，三個叫法都進同一支 `send()`：

- **daily ⑲**（`python -m crons.brief_send daily`）：今天 drain 觸發了 → 不寄、回 `deferred`；否則當場寄 ⑱ 剛寫好的那一份
  （不重組：⑱、⑱b 剛做過）。
- **drain 收尾**（`scheduled_drain.run` 結束時呼叫 `after_drain()`）：還沒寄 → 重組心跳（帶 `--write-snapshot`：明天的
  較昨變動比的是你收到的那一份）、重物化 APP 每日頁、寄；已寄（照寄那一則先走了）→ 只重組（**不**帶 `--write-snapshot`）＋
  重物化每日頁，不寄第二則。
- **照寄**（Windows 工作 `drain.brief_deadline_task_name`，每天 `drain.brief_deadline_local` 跑
  `crons/brief_send.py deadline`）：還沒寄 → 重組、物化、寄（頂端的 drain 那一行照實寫「還在跑」）；已寄 → 什麼都不做。

「寄一次」靠 `brief_send_<日期>.json` 以 O_EXCL 建檔（claim）：誰先建到誰寄，另一個只看得到「已寄」。寄的動作一律走
`scripts/publish_daily_brief.py`（outbound 唯一入口，限制由 `notifications/publisher.py` 強制，不在這裡另開一條）。
寫入只有 `library/private/heartbeat/` 與 `library/private/app/state` 的 derived 檔（同 daily ⑱／⑱b），不寫任何 authority、
不取寫入鎖。紀錄裡的失敗由 `crons/routine_hint.py` 在開 session 時說（Discord 上沒寄出去是沉默，只能在這裡說）。

用法：
    python -m crons.brief_send daily                 # daily ⑲
    python crons/brief_send.py deadline              # 照寄的 Windows 工作（pythonw）
    python -m crons.brief_send send [--force]        # 手動補寄（--force：今天已寄也再寄一次）
    python -m crons.brief_send status                # 印今天的寄送紀錄（唯讀）
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

OUT_DIR = ROOT / "library" / "private" / "heartbeat"
PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
SCHEMA = "brief-send-v1"
#: Windows：子行程不開主控台視窗（照寄工作用 pythonw 跑）。
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
#: 三段各自的時限（分鐘）——和 daily ⑱／⑱b／⑲ 同一組數字（⑱ 2026-12-05 起 8 分鐘，failure log #196）。
RECOMPOSE_MINUTES = 8.0
MATERIALIZE_MINUTES = 2.0
PUBLISH_MINUTES = 3.0
#: drain 收尾時 daily 還在跑（drain 一開跑就被 guard 擋下的那天，daily 的 ⑱ 可能還沒組完）、或照寄那一則還在寄：
#: 等它，最多這麼久——兩邊同時重寫同一份短版，寄出去的可能是寫到一半的檔。
WAIT_MINUTES = 15.0
WAIT_STEP_SECONDS = 10.0
#: 開 session 的提醒：照寄時刻再過這麼久還沒有寄送紀錄，才說「今天沒寄」。
SEND_GRACE_MINUTES = 20

#: (returncode｜None＝逾時或起不來, stdout, stderr)
Runner = Callable[[Sequence[str], float], tuple[int | None, str, str]]


def _python() -> str:
    return str(PYTHON) if PYTHON.is_file() else sys.executable


def _default_runner(argv: Sequence[str], timeout_minutes: float) -> tuple[int | None, str, str]:
    try:
        done = subprocess.run(list(argv), cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=timeout_minutes * 60, creationflags=NO_WINDOW)
    except subprocess.TimeoutExpired:
        return None, "", f"逾時（{timeout_minutes:g} 分鐘）"
    except OSError as exc:
        return None, "", f"{type(exc).__name__}: {exc}"
    return done.returncode, done.stdout or "", done.stderr or ""


def _local_now() -> datetime:
    from crons.scheduled_drain import _tz

    return datetime.now(_tz())


# ---------------------------------------------------------------------------
# 紀錄（一天一份；claim＝O_EXCL 建檔）
# ---------------------------------------------------------------------------

def record_path(day: date, out_dir: Path = OUT_DIR) -> Path:
    return out_dir / f"brief_send_{day.isoformat()}.json"


def brief_paths(day: date, out_dir: Path = OUT_DIR) -> dict[str, Path]:
    """與 daily 的樣板同名（`crons/daily_task.py::DailyRun._templates`）——同一份短版，不另寫一份。"""
    stamp = day.isoformat()
    return {"brief": out_dir / f"heartbeat_{stamp}.md", "summary": out_dir / f"heartbeat_{stamp}.summary.txt",
            "short": out_dir / f"brief_{stamp}.md"}


def load(day: date, out_dir: Path = OUT_DIR) -> tuple[dict[str, Any] | None, str | None]:
    """(紀錄, 問題)。沒有檔＝(None, None)；有檔卻讀不出來＝(None, 理由)——讀不到不是「還沒寄」（INV-3）。"""
    path = record_path(day, out_dir)
    if not path.is_file():
        return None, None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return None, f"{path.name}：{type(exc).__name__}"
    return (data, None) if isinstance(data, dict) else (None, f"{path.name}：不是 object")


def _save(path: Path, payload: Mapping[str, Any]) -> None:
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def claim(day: date, *, by: str, at: datetime, out_dir: Path = OUT_DIR) -> dict[str, Any] | None:
    """建今天的寄送紀錄；已經有人建了回 None（誰先建到誰寄）。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    record = {"schema": SCHEMA, "date": day.isoformat(), "by": by, "claimed_at": at.isoformat(), "finished_at": None,
              "status": "sending", "steps": [], "receipt": None, "refreshed": []}
    try:
        fd = os.open(record_path(day, out_dir), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        return None
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False, indent=2) + "\n")
    return record


# ---------------------------------------------------------------------------
# 三段：重組心跳、物化每日頁、寄
# ---------------------------------------------------------------------------

def _step(name: str, argv: Sequence[str], timeout_minutes: float, runner: Runner) -> tuple[dict[str, Any], str]:
    started = time.monotonic()
    code, stdout, stderr = runner(argv, timeout_minutes)
    row: dict[str, Any] = {"step": name, "ok": code == 0, "exit": code, "seconds": round(time.monotonic() - started, 1)}
    if code != 0:
        row["detail"] = (stderr or stdout).strip()[-300:] or None
    return row, stdout


def recompose(day: date, *, snapshot: bool, out_dir: Path = OUT_DIR, runner: Runner = _default_runner) -> dict[str, Any]:
    """重組心跳與短版（與 daily ⑱ 同一支、同一組檔名）。`snapshot`：只有要寄出去的那一份才寫今天的快照。"""
    paths = brief_paths(day, out_dir)
    argv = [_python(), "-X", "utf8", "-m", "crons.heartbeat", "--out", str(paths["brief"]),
            "--summary-out", str(paths["summary"]), "--brief-out", str(paths["short"])]
    if snapshot:
        argv.append("--write-snapshot")
    row, _out = _step("recompose" + ("+snapshot" if snapshot else ""), argv, RECOMPOSE_MINUTES, runner)
    return row


def materialize_daily(*, runner: Runner = _default_runner) -> dict[str, Any]:
    row, _out = _step("materialize_daily", [_python(), "-X", "utf8", "-m", "webapp", "materialize", "--daily"],
                      MATERIALIZE_MINUTES, runner)
    return row


def summary_text(day: date, out_dir: Path = OUT_DIR) -> str:
    """⑲ 的 --summary：⑱ 寫出的摘要行第一行；沒有就退回固定字串（同 `DailyRun._summary_text`）。"""
    try:
        text = brief_paths(day, out_dir)["summary"].read_text(encoding="utf-8").strip()
    except OSError:
        text = ""
    return text.splitlines()[0][:300] if text else "每日心跳"


def publish(day: date, *, out_dir: Path = OUT_DIR, runner: Runner = _default_runner) -> tuple[dict[str, Any], Any]:
    """走 outbound 唯一入口寄短版 → (步驟列, publisher 的回執 dict｜None)。"""
    argv = [_python(), "-X", "utf8", str(ROOT / "scripts" / "publish_daily_brief.py"),
            "--brief-file", str(brief_paths(day, out_dir)["short"]), "--summary", summary_text(day, out_dir)]
    row, stdout = _step("publish", argv, PUBLISH_MINUTES, runner)
    receipt = None
    for line in reversed(stdout.strip().splitlines()):
        try:
            receipt = json.loads(line)
        except ValueError:
            continue
        break
    if isinstance(receipt, dict) and receipt.get("status") not in ("sent", "deduplicated"):
        row["ok"] = False
        row["detail"] = f"publisher 回 {receipt.get('status')}（{receipt.get('error_code')}）"
    return row, receipt if isinstance(receipt, dict) else None


def send(day: date, *, by: str, recompose_first: bool, out_dir: Path = OUT_DIR, runner: Runner = _default_runner,
         clock: Callable[[], datetime] = _local_now, force: bool = False) -> dict[str, Any]:
    """寄一次。已有人寄過（或正在寄）→ `{"status": "already", ...}`，什麼都不做；`force` 只給手動補寄。"""
    at = clock()
    record = claim(day, by=by, at=at, out_dir=out_dir)
    if record is None:
        if not force:
            existing, problem = load(day, out_dir)
            return {"status": "already", "by": (existing or {}).get("by"), "sent_status": (existing or {}).get("status"),
                    "problem": problem}
        existing, _problem = load(day, out_dir)
        record = dict(existing or {"schema": SCHEMA, "date": day.isoformat(), "refreshed": []})
        record.update(by=by, claimed_at=at.isoformat(), finished_at=None, status="sending", steps=[], receipt=None,
                      forced=True)
        _save(record_path(day, out_dir), record)
    steps: list[dict[str, Any]] = []
    if recompose_first:
        # 重組或物化失敗照寄：手上那一份（⑱ 寫的）總比不寄好；失敗記在 steps，開 session 時說
        steps.append(recompose(day, snapshot=True, out_dir=out_dir, runner=runner))
        steps.append(materialize_daily(runner=runner))
    # 重組可能只變展開內容。實寄回看須連當時那份卡片也對得上。
    from crons.early_cards import file_digest
    record["early_cards_digest"] = file_digest(out_dir, day)
    row, receipt = publish(day, out_dir=out_dir, runner=runner)
    steps.append(row)
    record.update(steps=steps, receipt=receipt, finished_at=clock().isoformat(), status="sent" if row["ok"] else "failed")
    _save(record_path(day, out_dir), record)
    return {"status": record["status"], "by": by, "receipt": receipt, "steps": steps}


# ---------------------------------------------------------------------------
# 三個入口
# ---------------------------------------------------------------------------

def _drain_triggered(day: date, out_dir: Path) -> bool:
    from crons.scheduled_drain import _load
    from crons.scheduled_drain import record_path as drain_record

    trig, _problem = _load(drain_record("trigger", day, out_dir))
    return bool(trig) and trig.get("status") == "triggered"


def daily_entry(day: date, *, out_dir: Path = OUT_DIR, runner: Runner = _default_runner,
                clock: Callable[[], datetime] = _local_now) -> dict[str, Any]:
    """daily ⑲：已寄就不動；drain 觸發了就讓給 drain 收尾（最晚照寄時刻照寄）；否則當場寄 ⑱ 寫好的那一份。"""
    existing, problem = load(day, out_dir)
    if existing is not None or problem is not None:
        return {"status": "already", "by": (existing or {}).get("by"), "sent_status": (existing or {}).get("status"),
                "problem": problem}
    if _drain_triggered(day, out_dir):
        try:
            from engine_b.routine_config import load_drain

            hour, minute = load_drain()["brief_deadline"]
            deadline = f"{hour:02d}:{minute:02d}"
        except (OSError, ValueError, KeyError):
            deadline = "照寄時刻"
        return {"status": "deferred", "reason": f"今天 drain 觸發了：跑完才寄，最晚 {deadline} 照寄（寫明還在跑）"}
    return send(day, by="daily", recompose_first=False, out_dir=out_dir, runner=runner, clock=clock)


def _wait_until(ready: Callable[[], bool], *, sleep: Callable[[float], None]) -> bool:
    waited = 0.0
    while not ready():
        if waited >= WAIT_MINUTES * 60:
            return False
        sleep(WAIT_STEP_SECONDS)
        waited += WAIT_STEP_SECONDS
    return True


def _daily_done(day: date, out_dir: Path) -> bool:
    path = out_dir / f"daily_run_{day.isoformat()}.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return True  # 沒有 daily 紀錄（今天沒跑）或讀不到：不等它
    return not (isinstance(data, dict) and data.get("status") == "running")


def after_drain(day: date, *, out_dir: Path = OUT_DIR, runner: Runner = _default_runner,
                clock: Callable[[], datetime] = _local_now,
                sleep: Callable[[float], None] = time.sleep) -> dict[str, Any]:
    """drain 收尾（跑完、跳過、失敗都呼叫）：還沒寄就重組＋物化＋寄；已寄就只重組（不寫快照）＋重物化 APP 每日頁。"""
    if not _wait_until(lambda: _daily_done(day, out_dir), sleep=sleep):
        waited_note = f"daily 等了 {WAIT_MINUTES:g} 分鐘還在跑，照樣接著做"
    else:
        waited_note = None
    result = send(day, by="drain_end", recompose_first=True, out_dir=out_dir, runner=runner, clock=clock)
    if result["status"] != "already":
        return {**result, "note": waited_note} if waited_note else result
    # 已寄（照寄那一則先走了）：等它寄完再重組，免得兩邊同時寫同一份短版
    if not _wait_until(lambda: (load(day, out_dir)[0] or {}).get("status") != "sending", sleep=sleep):
        return {**result, "problem": "短版仍在寄送，未覆寫原文。APP 尚未更新研究收尾。"}
    prior, _ = load(day, out_dir)
    replay_problem = None
    if prior and prior.get("status") == "sent":
        from crons.early_cards import preserve_sent
        try:
            preserve_sent(out_dir, day, prior)
        except (OSError, ValueError):
            replay_problem = "原寄件未能完整留存，收尾更新後可能無法回看。"
    steps = [recompose(day, snapshot=False, out_dir=out_dir, runner=runner), materialize_daily(runner=runner)]
    existing, problem = load(day, out_dir)
    if existing is not None:
        existing.setdefault("refreshed", []).append({"at": clock().isoformat(), "by": "drain_end", "steps": steps,
                                                      "replay_problem": replay_problem})
        _save(record_path(day, out_dir), existing)
    return {"status": "app_refreshed", "sent_by": (existing or {}).get("by"), "steps": steps,
            "problem": problem or replay_problem}


def deadline_entry(day: date, *, out_dir: Path = OUT_DIR, runner: Runner = _default_runner,
                   clock: Callable[[], datetime] = _local_now) -> dict[str, Any]:
    """照寄：還沒寄就重組＋物化＋寄（drain 還在跑的話頂端那一行照實寫）；已寄什麼都不做。
    daily 自己還在跑（開機晚了、補跑的那天）就讓給它：它的 ⑲ 會寄、或觸發 drain 由 drain 收尾寄——這時候照寄，
    寄出去的是 daily 還沒跑完的半份，而 ⑲ 會因為「已寄」不再寄真的那一份。"""
    if not _daily_done(day, out_dir):
        return {"status": "yielded", "reason": "daily 還在跑：由 daily ⑲（或它觸發的 drain 收尾）寄"}
    return send(day, by="deadline", recompose_first=True, out_dir=out_dir, runner=runner, clock=clock)


# ---------------------------------------------------------------------------
# 給開 session 的提醒與心跳用：今天寄了沒
# ---------------------------------------------------------------------------

_BY_WORDS = {"daily": "daily 收工寄", "drain_end": "drain 跑完寄", "deadline": "照寄（drain 還沒跑完）",
             "manual": "手動補寄"}


def problem_line(day: date, *, now: datetime, out_dir: Path = OUT_DIR) -> str | None:
    """今天短版沒寄出去的那一句（開 session 時說）；寄了、或還沒到該寄的時候回 None。"""
    record, problem = load(day, out_dir)
    if problem:
        return f"今天的寄送紀錄讀不到（{problem}）——不知道短版寄了沒"
    if record is None:
        try:
            from engine_b.routine_config import load_drain

            cfg = load_drain()
            hour, minute = cfg["brief_deadline"]
        except (OSError, ValueError, KeyError):
            return None
        # 照寄時刻再過 SEND_GRACE_MINUTES 還沒有紀錄才說（照寄那一輪要重組心跳，約 3–5 分鐘）
        due = now.replace(hour=hour, minute=minute, second=0, microsecond=0) + timedelta(minutes=SEND_GRACE_MINUTES)
        if now >= due:
            return (f"今天的短版還沒寄（{hour:02d}:{minute:02d} 照寄沒跑？查：schtasks /Query /TN "
                    f"{cfg.get('brief_deadline_task_name')} /V /FO LIST；手動補寄：python -m crons.brief_send send）")
        return None
    if record.get("status") == "failed":
        bad = next((s for s in record.get("steps") or [] if isinstance(s, Mapping) and not s.get("ok")), {})
        return (f"今天的短版沒寄出去（{_BY_WORDS.get(str(record.get('by')), record.get('by'))}：{bad.get('step')} "
                f"{bad.get('detail') or bad.get('exit')}）——手動補寄：python -m crons.brief_send send --force")
    if record.get("status") == "sending":
        return f"今天的短版停在「寄送中」（{record.get('claimed_at')} 開始）——寄送行程可能被中途殺掉"
    return None


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("daily", help="daily ⑲：drain 觸發了就讓給 drain，否則當場寄")
    sub.add_parser("deadline", help="照寄的 Windows 工作：還沒寄就重組、物化、寄")
    manual = sub.add_parser("send", help="手動補寄（重組、物化、寄）")
    manual.add_argument("--force", action="store_true", help="今天已寄也再寄一次")
    sub.add_parser("status", help="印今天的寄送紀錄（唯讀）")
    args = parser.parse_args(argv)
    day = _local_now().date()
    if args.command == "daily":
        result = daily_entry(day)
    elif args.command == "deadline":
        result = deadline_entry(day)
    elif args.command == "send":
        result = send(day, by="manual", recompose_first=True, force=args.force)
    else:
        record, problem = load(day)
        result = record if record is not None else {"status": "none", "problem": problem}
    # 最後一行是 JSON（daily ⑲ 的 kind=publish 把它當回執存進執行紀錄）
    print(json.dumps(result, ensure_ascii=False, default=str))
    return 0 if result.get("status") in ("sent", "already", "deferred", "yielded", "app_refreshed", "none") else 1


if __name__ == "__main__":
    raise SystemExit(main())

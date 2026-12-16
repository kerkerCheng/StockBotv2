"""寫完自動重算（Phase 9C 修訂 A11 Step 9C.3e；使用者 2026-12-09「我以為就是真的開起來的時候算欸」→ 方案「都ok 做完吧」）。

研究 session 的寫入命令（敘事、短故事、故事頁、三條線卡、讀圖）寫成功後呼叫 `request_refresh`：把代號登記進「髒了」的清單，
在背景起一個重算行程（`python -m webapp.refresh`），它跑 `python -m webapp materialize <代號…> --candidates`——寫入命令不等它。
**APP 點開時照樣不算**（request path 不變；AGENTS「APP reads cognition」）：這裡只是把「寫完要手動物化」那一步自動化。

- **同時只跑一個**：工作鎖 `worker.json`（帶心跳時戳；超過 `STALE_MINUTES` 沒更新＝前一個死了，接手）。跑的期間新登記的代號，
  跑完再補一輪；放鎖前後剛好有人登記，再搶一次鎖接著跑。
- **daily 在寫就讓**：寫入鎖的持有者是 daily（`scheduled`）→ 這一輪不跑、清單留著——daily 的 ⑬ 本來就全部重物化；下一次寫入再補。
- **不觸發**：測試中、`STOCKBOT_NO_AUTO_REFRESH=1`、artifact／state 目錄被覆寫（不是預設的那一份）——印一行手動命令。
- **失敗不沉默**（INV-3／L13）：每一輪結果寫 `last.json`（成功／失敗／讓給 daily、哪幾檔、秒數、錯誤尾巴、今天幾輪幾次失敗）；
  `python -m webapp status` 印一行；下一次寫入時上一輪若失敗，回報那一行開頭先說。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from .store import DEFAULT_APP_DIR

_ROOT = Path(__file__).resolve().parents[1]
REFRESH_DIR = DEFAULT_APP_DIR / "refresh"
DISABLE_ENV = "STOCKBOT_NO_AUTO_REFRESH"
#: 目錄被覆寫＝不是 APP 讀的那一份，不在背景動它（測試與多視角快照用這兩個）
DIR_OVERRIDE_ENVS = ("STOCKBOT_APP_ARTIFACT_DIR", "STOCKBOT_APP_STATE_DIR")
STALE_MINUTES = 30
MATERIALIZE_TIMEOUT_S = 1800
MAX_ROUNDS = 10
#: 量過（12-09）：一頁約 26 秒、候選板約 2 分鐘——回報的「約幾分鐘」照這個估，不是承諾
SECONDS_PER_PAGE = 30
SECONDS_BOARD = 120
_LOG_MAX_BYTES = 512 * 1024
_LOG_KEEP_BYTES = 128 * 1024


def _paths(base: Path | None = None) -> dict[str, Path]:
    root = Path(base) if base is not None else REFRESH_DIR
    return {"dirty": root / "dirty.json", "worker": root / "worker.json", "last": root / "last.json",
            "log": root / "worker.log", "mutex": root / "dirty.lock"}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return None


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


class _Mutex:
    """跨行程的小鎖（O_EXCL 建檔）：登記清單、取清單、搶工作鎖都在它裡面。超過 60 秒的殘檔當作前一個死了。"""

    def __init__(self, path: Path) -> None:
        self.path = path

    def __enter__(self) -> "_Mutex":
        self.path.parent.mkdir(parents=True, exist_ok=True)
        deadline = time.monotonic() + 10
        while True:
            try:
                os.close(os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
                return self
            except FileExistsError:
                try:
                    if time.time() - self.path.stat().st_mtime > 60:
                        self.path.unlink(missing_ok=True)
                        continue
                except FileNotFoundError:
                    continue
                if time.monotonic() > deadline:
                    raise TimeoutError(f"{self.path} 被占住超過 10 秒")
                time.sleep(0.05)

    def __exit__(self, *_exc: Any) -> None:
        self.path.unlink(missing_ok=True)


def suppressed_reason() -> str | None:
    """這一次不在背景重算的理由；None＝要跑。"""
    if os.environ.get(DISABLE_ENV) == "1":
        return f"{DISABLE_ENV}=1"
    if os.environ.get("PYTEST_CURRENT_TEST") or "pytest" in sys.modules:
        return "測試中"
    for env in DIR_OVERRIDE_ENVS:
        if os.environ.get(env):
            return f"{env} 覆寫了目錄"
    return None


def mark_dirty(tickers: Iterable[str], *, readings: bool = False, source: str, base: Path | None = None) -> dict[str, Any]:
    """登記髒了的代號（候選板每次都算；讀圖寫入多算讀圖那一份）。同一檔重複登記只留第一次的時間與來源。"""
    p = _paths(base)
    now = _now().isoformat(timespec="seconds")
    with _Mutex(p["mutex"]):
        cur = _read_json(p["dirty"]) or {}
        names = dict(cur.get("tickers") or {})
        for ticker in tickers:
            names.setdefault(str(ticker), {"requested_at": now, "source": source})
        cur = {"tickers": names, "board": True, "readings": bool(cur.get("readings")) or readings,
               "first_requested_at": cur.get("first_requested_at") or now}
        _write_json(p["dirty"], cur)
    return cur


def take_dirty(base: Path | None = None) -> dict[str, Any] | None:
    """取走整份清單（取走就刪；之後登記的進下一輪）。"""
    p = _paths(base)
    with _Mutex(p["mutex"]):
        cur = _read_json(p["dirty"])
        p["dirty"].unlink(missing_ok=True)
    return cur or None


def worker_alive(base: Path | None = None, *, now: datetime | None = None) -> bool:
    beat = (_read_json(_paths(base)["worker"]) or {}).get("beat_at")
    if not beat:
        return False
    try:
        age = ((now or _now()) - datetime.fromisoformat(beat)).total_seconds()
    except ValueError:
        return False
    return age < STALE_MINUTES * 60


def _merge_back(p: dict[str, Path], job: dict[str, Any]) -> None:
    """把一批沒跑完的放回清單（呼叫端已持 `_Mutex`）。"""
    cur = _read_json(p["dirty"]) or {}
    names = dict(job.get("tickers") or {})
    names.update(cur.get("tickers") or {})
    _write_json(p["dirty"], {"tickers": names, "board": True,
                             "readings": bool(cur.get("readings")) or bool(job.get("readings")),
                             "first_requested_at": job.get("first_requested_at") or cur.get("first_requested_at")})


def _claim_worker(p: dict[str, Path]) -> bool:
    """搶工作鎖。前一個行程死了（心跳過期）而手上有一批沒跑完的，先放回清單再接手——不丟（INV-3）。"""
    base = p["worker"].parent
    with _Mutex(p["mutex"]):
        if worker_alive(base):
            return False
        prev = _read_json(p["worker"]) or {}
        if prev.get("job"):
            _merge_back(p, prev["job"])
        now = _now().isoformat(timespec="seconds")
        _write_json(p["worker"], {"pid": os.getpid(), "started_at": now, "beat_at": now})
        return True


def _beat(p: dict[str, Path], job: dict[str, Any] | None = None) -> None:
    """心跳；帶著手上這一批（行程被收掉時，下一個接手的人放回清單）。"""
    cur = _read_json(p["worker"]) or {}
    _write_json(p["worker"], {**cur, "beat_at": _now().isoformat(timespec="seconds"), "job": job})


def _daily_writing() -> bool:
    """寫入鎖在 daily 手上（而且沒過期）。讀不到鎖＝不擋（物化寫的是 ignored 的 artifact，不是 authority）。"""
    try:
        from engine_b.writer_lock import SCHEDULED_OWNER, holder, is_stale

        lock = holder()
    except Exception:  # noqa: BLE001
        return False
    return bool(lock) and lock.get("owner") == SCHEDULED_OWNER and not is_stale(lock)


def _trim_log(path: Path) -> None:
    try:
        if path.stat().st_size > _LOG_MAX_BYTES:
            data = path.read_bytes()[-_LOG_KEEP_BYTES:]
            path.write_bytes(data)
    except FileNotFoundError:
        pass


def _tail(path: Path, lines: int = 4) -> list[str]:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return []
    return [ln[:200] for ln in text.splitlines() if ln.strip()][-lines:]


def materialize_command(job: dict[str, Any]) -> list[str]:
    tickers = sorted((job.get("tickers") or {}))
    return [sys.executable, "-X", "utf8", "-m", "webapp", "materialize", *tickers, "--candidates",
            *(["--structure-readings"] if job.get("readings") else [])]


def _materialize(job: dict[str, Any], p: dict[str, Path]) -> dict[str, Any]:
    cmd = materialize_command(job)
    started = time.monotonic()
    p["log"].parent.mkdir(parents=True, exist_ok=True)
    _trim_log(p["log"])
    with p["log"].open("a", encoding="utf-8") as log:
        log.write(f"\n=== {_now().isoformat(timespec='seconds')} {' '.join(cmd[3:])}\n")
        log.flush()
        try:
            rc: int | str = subprocess.run(cmd, cwd=str(_ROOT), stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                                           timeout=MATERIALIZE_TIMEOUT_S).returncode
        except subprocess.TimeoutExpired:
            rc = "timeout"
    ok = rc == 0
    return {"status": "ok" if ok else "failed", "returncode": rc, "tickers": sorted(job.get("tickers") or {}),
            "readings": bool(job.get("readings")), "seconds": round(time.monotonic() - started),
            "error_tail": [] if ok else _tail(p["log"])}


def _record_last(p: dict[str, Path], result: dict[str, Any]) -> None:
    prev = _read_json(p["last"]) or {}
    today = datetime.now().astimezone().date().isoformat()
    day = dict(prev.get("day") or {})
    if day.get("date") != today:
        day = {"date": today, "runs": 0, "failed": 0, "deferred": 0}
    if result["status"] == "deferred_to_daily":
        day["deferred"] = day.get("deferred", 0) + 1
    else:
        day["runs"] = day.get("runs", 0) + 1
        day["failed"] = day.get("failed", 0) + (result["status"] == "failed")
    _write_json(p["last"], {**result, "finished_at": _now().isoformat(timespec="seconds"), "day": day})


def run_worker(base: Path | None = None, *, runner: Any = None) -> int:
    """背景那一個行程：搶鎖 → 一輪一輪取清單物化 → 清單空了放鎖；放鎖前後又有人登記就再搶一次。
    `runner`＝測試注入的物化（預設真的起 `python -m webapp materialize`）。"""
    p = _paths(base)
    run = runner or _materialize
    rounds = 0
    while rounds < MAX_ROUNDS:
        if not _claim_worker(p):
            return 0
        try:
            while rounds < MAX_ROUNDS:
                if _daily_writing():
                    _record_last(p, {"status": "deferred_to_daily", "tickers": sorted(
                        ((_read_json(p["dirty"]) or {}).get("tickers") or {}))})
                    return 0
                job = take_dirty(base)
                if job is None:
                    break
                rounds += 1
                _beat(p, job)
                _record_last(p, run(job, p))
                _beat(p, None)
        finally:
            p["worker"].unlink(missing_ok=True)
        if not p["dirty"].exists():
            return 0
    return 0


def spawn_worker() -> None:
    """起背景行程，不等它。Windows：不開視窗、自成一組、能脫離就脫離工作物件（排程收工時不被一起收掉）。"""
    cmd = [sys.executable, "-X", "utf8", "-m", "webapp.refresh"]
    # 背景刷新只需讀取來源，不能繼承互動對話或排程的正式寫入憑據。
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("STOCKBOT_WRITER_")
           and k.upper() not in ("CODEX_THREAD_ID", "CODEX_SESSION_ID")}
    kwargs: dict[str, Any] = {"env": env, "cwd": str(_ROOT), "stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL,
                              "stderr": subprocess.DEVNULL, "close_fds": True}
    if os.name == "nt":
        flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
        try:
            subprocess.Popen(cmd, creationflags=flags | subprocess.CREATE_BREAKAWAY_FROM_JOB, **kwargs)
            return
        except OSError:
            pass
        subprocess.Popen(cmd, creationflags=flags, **kwargs)
    else:
        subprocess.Popen(cmd, start_new_session=True, **kwargs)


def _eta_minutes(tickers: list[str]) -> int:
    return max(1, -(-(SECONDS_BOARD + SECONDS_PER_PAGE * len(tickers)) // 60))


def _last_failure_line(base: Path | None = None) -> str | None:
    last = _read_json(_paths(base)["last"]) or {}
    if last.get("status") != "failed":
        return None
    tail = (last.get("error_tail") or [""])[-1]
    return (f"  ⚠ 上一輪背景重算失敗（{str(last.get('finished_at'))[:16]}，{'、'.join(last.get('tickers') or []) or '候選板'}"
            f"；{tail[:100]}）——log：{_paths(base)['log']}")


def request_refresh(tickers: Iterable[str], *, readings: bool = False, source: str,
                    spawn: Any = None, base: Path | None = None) -> list[str]:
    """寫入命令寫成功後呼叫；回給人看的字（呼叫端印到 stderr）。**不 raise**：排不起來就說排不起來——寫已經成功了。"""
    names = sorted({str(t) for t in tickers if t})
    manual = " ".join(["python -m webapp materialize", *names, "--candidates",
                       *(["--structure-readings"] if readings else [])])
    reason = suppressed_reason()
    if reason:
        return [f"  自動重算這次不跑（{reason}）；要上頁就手動：{manual}"]
    out = []
    try:
        failed = _last_failure_line(base)
        if failed:
            out.append(failed)
        mark_dirty(names, readings=readings, source=source, base=base)
        if worker_alive(base):
            how = "背景重算正在跑，跑完接著補"
        else:
            (spawn or spawn_worker)()
            how = "背景重算已起"
    except Exception as exc:  # noqa: BLE001 — 寫已成功；排不起來照實說、給手動命令
        return out + [f"  ⚠ 背景重算沒排起來（{type(exc).__name__}: {str(exc)[:120]}）；手動：{manual}"]
    what = ("、".join(names) + "＋候選板") if names else "候選板"
    return out + [f"  ↻ {how}：{what}（約 {_eta_minutes(names)} 分鐘後 APP 換新，不必手動物化；"
                  "結果看 python -m webapp status 最後一行）"]


def status(base: Path | None = None) -> dict[str, Any]:
    p = _paths(base)
    dirty = _read_json(p["dirty"]) or {}
    worker = _read_json(p["worker"]) or {}
    running = worker_alive(base)
    return {"last": _read_json(p["last"]), "running": running,
            "pending_tickers": sorted((dirty.get("tickers") or {})), "pending_board": bool(dirty),
            "pending_since": dirty.get("first_requested_at"),
            # 工作鎖還在、心跳卻過期＝上一個背景行程沒跑完就被收掉（手上那一批在下一次寫入時放回清單）
            "stopped_midway": sorted(((worker.get("job") or {}).get("tickers") or {})) if worker and not running else None}


def status_line(base: Path | None = None) -> str:
    s = status(base)
    last = s["last"] or {}
    parts = []
    if not last:
        parts.append("還沒跑過")
    else:
        word = {"ok": "成功", "failed": "失敗", "deferred_to_daily": "讓給 daily"}.get(last.get("status"), "？")
        parts.append(f"最近一輪 {str(last.get('finished_at'))[:16]} {word}"
                     f"（{'、'.join(last.get('tickers') or []) or '候選板'}）")
        day = last.get("day") or {}
        parts.append(f"{day.get('date')} {day.get('runs', 0)} 輪／失敗 {day.get('failed', 0)}／讓給 daily {day.get('deferred', 0)}")
    if s["running"]:
        parts.append("正在跑")
    if s["stopped_midway"] is not None:
        parts.append(f"⚠ 上一個背景行程沒跑完就停了（{'、'.join(s['stopped_midway']) or '候選板'}；下一次寫入時補）")
    if s["pending_board"]:
        parts.append(f"待重算 {len(s['pending_tickers'])} 檔＋候選板（{str(s['pending_since'])[:16]} 起）")
    return "寫完自動重算：" + "｜".join(parts)


if __name__ == "__main__":
    raise SystemExit(run_worker())

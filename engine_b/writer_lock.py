"""正式主樹的單 writer 協定。角色決定權限，每輪的持有憑據才准續期、借用與釋放。
JSON 記錄長工持有狀態。檔案互斥保護短暫的檢查與變更。逾時後須查明行程狀態才復原。
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import secrets
import time
from collections.abc import Callable
import os
import socket
import tempfile
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

_ROOT = Path(__file__).resolve().parent.parent
LOCK_PATH = _ROOT / "library" / "leads" / ".writer_lock.json"

# 量測依據（2026-09-02，23 個正常日的 git publisher commit）：daily 全程中位數
# 約 19 分、p90 約 30 分、最長 43 分。TTL 取 90 分＝最長實測的兩倍餘裕——
# 逾期後停止正式提交，人工核對程序樹與寫入才能復原。
DEFAULT_TTL_MINUTES = 90.0

SCHEDULED_OWNER = "scheduled"
INTERACTIVE_OWNER = "interactive"
#: 排程 drain（2026-12-06 B 試跑：daily 收工後由 Windows 工作 `StockBotv2-Drain` 在**另一個行程**跑 research-drain）。
#: 角色限制可用工具；每輪取鎖另驗憑據，子命令只借用。
DRAIN_OWNER = "scheduled_drain"
#: 寫入身分的環境變數（daily 的子行程＝scheduled、排程 drain＝scheduled_drain；沒設＝互動）。
OWNER_ENV = "STOCKBOT_WRITER_OWNER"


class WriterOwnerRefused(RuntimeError):
    """這支工具不收眼前的寫入身分（fail closed；不是鎖被別人拿著）。"""


def env_owner(allowed: tuple[str, ...]) -> str:
    """工具內部持鎖用的身分：讀 `STOCKBOT_WRITER_OWNER`，沒設＝interactive；不在 `allowed` 之內 fail closed。
    `allowed` 由呼叫端寫死——放行哪幾種寫入身分是那支工具的 sandbox 決定（例：日韓財報只收 interactive／scheduled，
    排程 drain 照舊寫不進去；OPERATIONS「財報落後自動補」2026-12-15）。"""
    owner = (os.environ.get(OWNER_ENV) or "").strip() or INTERACTIVE_OWNER
    if owner not in allowed:
        raise WriterOwnerRefused(f"{OWNER_ENV}={owner!r} 不在 {allowed} 之內——這支工具不給這個身分寫（fail closed）")
    return owner


def require_interactive_owner() -> None:
    """人工決定只接受互動身分。借鎖者即使遺失身分變數也不能代行。"""
    env_owner((INTERACTIVE_OWNER,))
    if os.environ.get(BORROW_ENV) or (holder() or {}).get("owner") == DRAIN_OWNER:
        raise WriterOwnerRefused("排程研究期間不得代行人工決定")


class WriterLockHeld(RuntimeError):
    """本輪無法取得或借用。holder 記錄占用者或無法取得的原因。"""

    def __init__(self, holder: dict[str, Any]):
        self.holder = holder
        super().__init__(
            f"writer lock 由 {holder.get('owner')!r} 持有中"
            f"（purpose={holder.get('purpose')!r}，expires_at={holder.get('expires_at')}）"
        )


def _now() -> datetime:
    return datetime.now(timezone.utc)


def holder(path: Path | None = None) -> dict[str, Any] | None:
    """目前鎖內容；None＝沒有鎖。損毀的鎖檔回 `{"invalid": True}` 現形（L12：
    「沒有鎖」與「鎖檔壞掉」不是同一件事），損毀不准自動接手。"""
    p = path or LOCK_PATH
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not data.get("owner"):
            raise ValueError("lock 格式非法")
        return data
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return {"invalid": True}


def is_stale(lock: dict[str, Any] | None, *, now: datetime | None = None) -> bool:
    """過期或損毀都要停下查明，不等於可接手。"""
    if lock is None:
        return True
    if lock.get("invalid") or lock.get("quarantined"):
        return True
    # 舊格式原本不帶代次與憑據，等到期才能復原。新版缺版本欄位仍要能識別損毀。
    if lock.get("version") is None and any(k in lock for k in ("proof", "delegate", "lease_id", "renewed_at")):
        return True
    # pid、hostname 與 purpose 只供診斷，不能證明持有權，缺少時也不擋正常收尾。
    if lock.get("version") == _VERSION:
        if (lock.get("owner") not in (INTERACTIVE_OWNER, SCHEDULED_OWNER, DRAIN_OWNER)
                or not isinstance(lock.get("lease_id"), str) or not re.fullmatch("[0-9a-f]{32}", lock["lease_id"])
                or any(not isinstance(lock.get(k), str) or not re.fullmatch("[0-9a-f]{64}", lock[k])
                       for k in ("proof", "delegate"))):
            return True
        try:
            if any(datetime.fromisoformat(lock[k]).tzinfo is None
                   for k in ("acquired_at", "renewed_at", "expires_at")):
                return True
        except (KeyError, TypeError, ValueError):
            return True
    try:
        expires = datetime.fromisoformat(str(lock["expires_at"]))
    except (KeyError, ValueError, TypeError):
        return True
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    return (now or _now()) >= expires


def _write_lock(payload: dict[str, Any], path: Path) -> None:
    """atomic 寫檔（tempfile + os.replace），沿用 repo 慣例。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent,
        prefix=f".{path.name}.", suffix=".tmp", delete=False,
    )
    temp_path = Path(handle.name)
    try:
        with handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
    finally:
        temp_path.unlink(missing_ok=True)


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


# 角色是權限，憑據只代表持有某一輪。排程的子命令只拿可借用的派生值。
BORROW_ENV = "STOCKBOT_WRITER_BORROW"
SESSION_ENV = "STOCKBOT_WRITER_SESSION"
FINALIZE_ENV = "STOCKBOT_WRITER_FINALIZE"
_PROCESS_KEY = secrets.token_hex(32)
# 同一個長行程一旦讀過某輪憑據，不可在睡醒後自動改用同一對話的新憑據。
_BOUND: dict[Path, str] = {}
_PRIMARY = (Path.home() / "code" / "StockBotv2").resolve()
_LOCAL_LOCK = LOCK_PATH
_VERSION = 2


def require_primary() -> None:
    """正式入口只認本機排程主樹。其他 checkout 的測試必須顯式傳 fixture 路徑。"""
    if (_ROOT != _PRIMARY or not (_ROOT / ".git").is_dir()
            or LOCK_PATH.resolve() != _ROOT / "library/leads/.writer_lock.json"):
        raise WriterOwnerRefused("非正式主樹，拒絕連接或寫入正式狀態；請使用隔離 fixture")


def require_writer(*, interactive: bool = False) -> dict[str, Any]:
    """正式入口的持有者檢查。不取鎖、不代替各自的人工授權。"""
    require_primary()
    roles = (INTERACTIVE_OWNER,) if interactive else (INTERACTIVE_OWNER, SCHEDULED_OWNER, DRAIN_OWNER)
    owner = env_owner(roles)
    current = holder()
    if not current or not owns(current, owner):
        raise WriterOwnerRefused("本輪沒有持有有效 writer lock，拒絕寫入")
    return current


@contextmanager
def interactive_commit(lease_id: str) -> Iterator[None]:
    """檔案提交前驗明互動身分與開始操作時的代次，直到 replace 完成才允許釋放。"""
    require_primary()
    with _exclusive(LOCK_PATH):
        if require_writer(interactive=True)["lease_id"] != lease_id:
            raise WriterOwnerRefused("持有代次已變，請重新查核再提交")
        yield


def official_path(path: Path) -> bool:
    return any(p.is_relative_to(root / "library") or p == root / "engine_c/stockbot.db"
               for root in (_ROOT, _PRIMARY) for p in (path.resolve(), path.absolute()))


@contextmanager
def append_ledger(path: Path):
    """正式研究帳的單次追加與釋放不可交錯。一般 fixture 仍用傳入的獨立檔案。"""
    if official_path(path):
        with _exclusive(LOCK_PATH):
            require_writer()
            with path.open("a", encoding="utf-8") as handle:
                yield handle
    else:
        with path.open("a", encoding="utf-8") as handle:
            yield handle


def _check_path(p: Path) -> None:
    primary = _PRIMARY / "library/leads/.writer_lock.json"
    if p.absolute() == _LOCAL_LOCK or p.resolve() in (_LOCAL_LOCK, primary):
        require_primary()
        if p.resolve() != primary:
            raise WriterOwnerRefused("正式鎖的實體路徑錯誤")


@contextmanager
def _exclusive(path: Path) -> Iterator[None]:
    """只鎖固定 sidecar，不能鎖接著會被 replace 的 JSON。行程退出由 OS 解鎖。"""
    _check_path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_name(path.name + ".mutex").open("a+b") as stream:
        if os.name == "nt":
            import msvcrt
            if not stream.tell():
                stream.write(b"0")
                stream.flush()
            stream.seek(0)
            lock = lambda: msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            lock = lambda: fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        deadline = time.monotonic() + 5
        while True:
            try:
                lock()
                break
            except OSError as exc:
                if time.monotonic() >= deadline:
                    raise WriterLockHeld({"owner": "mutex", "purpose": "互斥逾時或無法上鎖"}) from exc
                time.sleep(0.01)
        yield  # 關閉唯一 descriptor 時解除


def _session() -> str:
    return (os.environ.get("CODEX_THREAD_ID") or os.environ.get("CODEX_SESSION_ID")
            or os.environ.get(SESSION_ENV) or "").strip()


def _handle(path: Path) -> Path:
    return path.with_name(path.name + ".sessions") / _digest(_session())


def _credential(owner: str, path: Path, key: str | None = None, *, create: bool = False) -> str:
    if key:
        return key
    if owner == INTERACTIVE_OWNER and _session():
        handle = _handle(path)
        if create:
            secret = secrets.token_hex(32)
            _write_lock({"key": secret}, handle)
            _BOUND[handle] = secret
            return secret
        try:
            secret = json.loads(handle.read_text(encoding="utf-8"))["key"]
            if not isinstance(secret, str) or not secret:
                return ""
            return _BOUND.setdefault(handle, secret)
        except (OSError, ValueError, TypeError, KeyError):
            return ""
    # 單一行程工具與 fixture。正式的跨行程 CLI 缺 session 不得依角色認領。
    return _PROCESS_KEY


def borrow_key(key: str) -> str:
    return _digest("borrow/" + key)


def _valid(current: dict[str, Any], owner: str, path: Path, *, key: str | None = None,
           now: datetime | None = None, borrow: bool = True) -> bool:
    if (current.get("version") != _VERSION or not current.get("lease_id")
            or current.get("owner") != owner or is_stale(current, now=now)):
        return False
    token = _credential(owner, path, key)
    if token and _digest(token) == current.get("proof"):
        return True
    child = os.environ.get(BORROW_ENV)
    return bool(borrow and key is None and child and _digest(child) == current.get("delegate"))


def owns(current: dict[str, Any] | None, owner: str, *, path: Path | None = None) -> bool:
    return bool(current and _valid(current, owner, path or LOCK_PATH))


def _acquire(owner: str, path: Path, *, ttl_minutes: float, purpose: str, now: datetime | None,
             key: str | None, nested: bool = False, renew_only: bool = False,
             preflight: Callable[[], None] | None = None) -> tuple[dict[str, Any], bool]:
    if owner not in (INTERACTIVE_OWNER, SCHEDULED_OWNER, DRAIN_OWNER) or not math.isfinite(ttl_minutes) or ttl_minutes <= 0:
        raise ValueError("owner 與正數 TTL 必填")
    with _exclusive(path):
        current = holder(path)
        moment = now or _now()
        if current:
            if not _valid(current, owner, path, key=key, now=moment):
                raise WriterLockHeld(current)
            if nested or not _valid(current, owner, path, key=key, now=moment, borrow=False):
                return current, False
        else:
            if (renew_only or (not key and os.environ.get(BORROW_ENV))
                    or (path.resolve() == _PRIMARY / "library/leads/.writer_lock.json"
                        and owner != INTERACTIVE_OWNER and not key)):
                raise WriterLockHeld({"owner": "missing", "purpose": "原持有者已離開，不得重新取鎖"})
            if preflight:
                preflight()
            token = _credential(owner, path, key, create=True)
            current = {"owner": owner, "version": _VERSION, "lease_id": secrets.token_hex(16),
                       "proof": _digest(token), "delegate": _digest(borrow_key(token)),
                       "purpose": purpose, "pid": os.getpid(), "hostname": socket.gethostname(),
                       "acquired_at": moment.isoformat()}
        fresh = "expires_at" not in current
        expires = moment + timedelta(minutes=ttl_minutes)
        if not fresh:
            expires = max(expires, datetime.fromisoformat(current["expires_at"]))
        current.update(expires_at=expires.isoformat(), renewed_at=moment.isoformat())
        _write_lock(current, path)
        return current, fresh


def acquire(owner: str, *, ttl_minutes: float = DEFAULT_TTL_MINUTES, purpose: str = "",
            path: Path | None = None, now: datetime | None = None, key: str | None = None,
            renew_only: bool = False, preflight: Callable[[], None] | None = None) -> dict[str, Any]:
    return _acquire(owner, path or LOCK_PATH, ttl_minutes=ttl_minutes, purpose=purpose,
                    now=now, key=key, renew_only=renew_only, preflight=preflight)[0]


def release(owner: str, *, path: Path | None = None, key: str | None = None,
            lease_id: str | None = None, before_release: Callable[[], None] | None = None) -> bool:
    p = path or LOCK_PATH
    with _exclusive(p):
        current = holder(p)
        if (not current or not _valid(current, owner, p, key=key, borrow=False)
                or (lease_id is not None and current["lease_id"] != lease_id)):
            return False
        if before_release:
            before_release()
        p.unlink()
        if owner == INTERACTIVE_OWNER and _session() and key is None:
            _handle(p).unlink(missing_ok=True)
            _BOUND.pop(_handle(p), None)
        return True


def quarantine(owner: str, *, key: str, path: Path | None = None) -> None:
    """無法證實子程序退出時使借用憑據失效，保留占用紀錄直到人工查核。"""
    p = path or LOCK_PATH
    with _exclusive(p):
        current = holder(p)
        if current and _valid(current, owner, p, key=key, borrow=False):
            current["quarantined"] = "child_exit_unknown"
            _write_lock(current, p)


def fingerprint(path: Path | None = None) -> str:
    return hashlib.sha256((path or LOCK_PATH).read_bytes()).hexdigest()


def recover(expected: str, reason: str, *, path: Path | None = None) -> Path:
    """互動者確認舊行程樹已停止後才可復原。核對所見版本，保存舊鎖與原因。"""
    env_owner((INTERACTIVE_OWNER,))
    p = path or LOCK_PATH
    with _exclusive(p):
        old = holder(p)
        if (not old or not is_stale(old) or not reason.strip() or fingerprint(p) != expected):
            raise WriterOwnerRefused("僅可復原已過期或損毀且摘要相符的鎖，須附查核原因")
        receipt = p.with_name(p.name + ".recovery") / (secrets.token_hex(16) + ".json")
        _write_lock({"at": _now().isoformat(), "reason": reason, "previous": old, "sha256": expected},
                    receipt)
        p.unlink()
        return receipt


@contextmanager
def hold(owner: str, *, ttl_minutes: float = DEFAULT_TTL_MINUTES, purpose: str = "",
         path: Path | None = None) -> Iterator[bool]:
    p = path or LOCK_PATH
    lease, fresh = _acquire(owner, p, ttl_minutes=ttl_minutes, purpose=purpose, now=None,
                            key=None, nested=True)
    try:
        yield fresh
    finally:
        if fresh and not release(owner, path=p, lease_id=lease["lease_id"]):
            raise WriterLockHeld(holder(p) or {"owner": "missing"})


# ---------------------------------------------------------------------------
# Daily「今天這輪跑完了」標記（2026-09-12 使用者指示的 (a) 案）
#
# 為什麼需要第三個訊號：`writer_guard` 的避讓窗是**純時鐘算術**，鎖回答「現在有人
# 在寫」，兩者都回答不了「**今天那輪跑完了沒**」。於是窗在 daily 早就收工之後仍然
# 擋著互動 session——2026-09-12 實測擋掉約 1.5 小時，而那段時間沒有任何 writer。
#
# ⚠ 語意刻意寫成「**跑完了**」而不是「**成功了**」（L12：一個表示不要承載兩種語意）。
# 避讓窗要防的是**同時寫**，跟那輪 daily 成功與否無關；失敗的輪次同樣已經不在寫了。
# 成敗記在 `status` 欄位裡供人看，但**不參與**避讓判斷。
#
# 補償控制沿用既有的那個，不另開放行條件（`AGENTS.md`：放行與收緊必須同時發生）：
# 標記只放行**時間窗**這一條理由，`scheduled` 鎖仍然獨立成立——所以「daily 延遲重跑」
# 這個最危險的情境由鎖擋下，標記擋不住也不需要擋。
RUN_MARKER_PATH = _ROOT / "library" / "leads" / ".daily_run_finished.json"


def mark_run_finished(
    *, status: str, owner: str = SCHEDULED_OWNER, path: Path | None = None
) -> dict[str, Any]:
    """記下「這輪 daily 已經跑完」。寫在 release 的同一點，所以它的準確度與鎖釋放
    完全相同——不是另一個需要被信任的新機制。"""
    payload = {
        "finished_at": _now().isoformat(),
        "status": str(status),
        "owner": str(owner),
        "pid": os.getpid(),
        "hostname": socket.gethostname(),
    }
    _write_lock(payload, path or RUN_MARKER_PATH)
    return payload


def run_finished_at(path: Path | None = None) -> datetime | None:
    """回傳這輪 daily 的收工時刻（UTC aware）；無標記或讀不出來 → None。

    ⚠ **fail closed**：讀不到就當成「還沒跑完」，讓避讓窗照常成立。一個解析不出
    時間的標記若被當成「跑完了」，它就變成一把永久開著的門。
    ⚠ 這裡**不判斷日期**——本模組沒有 schedule 的 timezone，而讓兩個地方各自持有
    一份時區知識正是 SSOT 分裂的起點（本次事故的根因就是時間有兩份）。
    日期與窗的比對留給 `writer_guard`，它本來就讀 `config/daily_routine.json`。
    """
    p = path or RUN_MARKER_PATH
    if not p.is_file():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        moment = datetime.fromisoformat(str(data["finished_at"]))
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)

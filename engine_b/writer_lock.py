"""同一 working tree 的 session 級 advisory writer lock（2026-09-02 ROADMAP #2）。

`AGENTS.md`：「排程與互動 session 也算兩個 writer，不能重疊。」2026-08-31 的
`writer_guard` 只做到**單向避讓**——互動側查排程的時間窗讓開；排程側 0 檢查，
且時間窗對「延遲開跑」失明（實測 2026-08-29 排程 08:21 才跑完 publisher，
06:15–07:45 的避讓窗整個落空）。

本模組把避讓升級為**雙向 advisory lock**：

- 鎖檔 `library/leads/.writer_lock.json`（gitignored；與被保護的共用檔同目錄）。
- **排程側**嵌在既有入口內：`crons/harvest_leads.py` 開跑 acquire(`scheduled`)、
  `scripts/finalize_daily_state.py` 收尾 release。finalizer 只讀寫 repo 內 state／鎖檔，
  留在 workspace-write，不需要 `.codex/rules` escalation（sandbox impact review 結論：
  鎖檔是 repo 內
  一般檔案，workspace-write 已涵蓋，無 identity／ACL／網路／credential 副作用）。
- **互動側**走 `scripts/writer_guard.py acquire／release`；`check` 同時看時間窗
  與本鎖——鎖補上時間窗防不了的延遲開跑，時間窗補上「排程要跑但還沒 acquire」
  的前置幾分鐘。
- **stale-tolerant**：鎖帶 TTL（`expires_at`）；過期或檔案損毀視同 stale，
  下一個 acquire 直接接手並在新鎖上記下 `superseded`——崩潰的 session 最多
  卡住別人一個 TTL，不會永久鎖死。

⚠ 這是 advisory 不是 mandatory：同 owner 的多個 CLI 行程（daily 的十幾個命令、
互動 session 的多次工具呼叫）無法逐行程歸屬，enforcement 落在 session 邊界
（acquire 撞到未過期的外人鎖＝fail closed），不落在每次 save()。
"""
from __future__ import annotations

import json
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
# 夠寬到正常 run 絕不會被接手，夠窄到崩潰後不會把互動 session 卡掉半天。
DEFAULT_TTL_MINUTES = 90.0

SCHEDULED_OWNER = "scheduled"
INTERACTIVE_OWNER = "interactive"
#: 排程 drain（2026-12-06 B 試跑：daily 收工後由 Windows 工作 `StockBotv2-Drain` 在**另一個行程**跑 research-drain）。
#: 它不能也叫 interactive：同 owner＝續期，於是排程 drain 拿著鎖時，你在別的視窗跑 `writer_guard check` 也會放行，
#: 兩個 writer 疊在一起。身分由 `crons/scheduled_drain.py` 以環境變數交給它開的 claude（`scripts/writer_guard.py`）。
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


class WriterLockHeld(RuntimeError):
    """另一個 owner 持有未過期的鎖。attribute `holder` 是對方的鎖內容。"""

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
    「沒有鎖」與「鎖檔壞掉」不是同一件事），但兩者對 acquire 都算可接手。"""
    p = path or LOCK_PATH
    if not p.is_file():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not data.get("owner"):
            raise ValueError("lock 格式非法")
        return data
    except (OSError, ValueError):
        return {"invalid": True}


def is_stale(lock: dict[str, Any] | None, *, now: datetime | None = None) -> bool:
    """過期或損毀＝stale。expires_at 解析不了也算 stale——一個讀不出到期日的鎖
    等於永久鎖，而永久鎖正是本模組要防的形狀。"""
    if lock is None:
        return True
    if lock.get("invalid"):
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


def acquire(
    owner: str,
    *,
    ttl_minutes: float = DEFAULT_TTL_MINUTES,
    purpose: str = "",
    path: Path | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """取得（或續期）advisory lock。

    - 無鎖／stale 鎖 → 接手，stale 的舊 owner 記進 `superseded`；
    - 同 owner 的未過期鎖 → 續期（renew），同 session 重複 acquire 是正常操作；
    - 異 owner 的未過期鎖 → raise WriterLockHeld（fail closed，呼叫端決定
      是等待、放棄還是回報結構化 failure）。
    """
    if not owner:
        raise ValueError("owner 不可為空")
    p = path or LOCK_PATH
    current = holder(p)
    moment = now or _now()
    superseded = None
    expires = moment + timedelta(minutes=float(ttl_minutes))
    if current is not None and not is_stale(current, now=moment):
        if current.get("owner") != owner:
            raise WriterLockHeld(current)
        # 續期**不縮短**（2026-12-06）：排程 drain 的外層以「時限＋15 分」取鎖，session 裡照 skill 再
        # `acquire --minutes <預計時長>` 時若改成較短的那個，跑超過就中途變 stale、別人接手——兩個 writer 疊在一起。
        # 同 `hold()` 不動外層 TTL 的理由；要提早放就 release，不靠縮 TTL。
        held_until = datetime.fromisoformat(str(current["expires_at"]))
        if held_until.tzinfo is None:
            held_until = held_until.replace(tzinfo=timezone.utc)
        expires = max(expires, held_until)
    elif current is not None:
        superseded = {
            "owner": current.get("owner"),
            "expires_at": current.get("expires_at"),
            "invalid": bool(current.get("invalid")),
        }
    payload: dict[str, Any] = {
        "owner": owner,
        "purpose": purpose,
        "pid": os.getpid(),
        "hostname": socket.gethostname(),
        "acquired_at": moment.isoformat(),
        "expires_at": expires.isoformat(),
    }
    if superseded:
        payload["superseded"] = superseded
    _write_lock(payload, p)
    return payload


def release(owner: str, *, path: Path | None = None) -> bool:
    """釋放自己的鎖。回傳 True＝有釋放；無鎖／已是別人的鎖 → False（不搶拆——
    拆別人的鎖等於把 mutual exclusion 靜默關掉）。stale／損毀鎖任何人可清。"""
    p = path or LOCK_PATH
    current = holder(p)
    if current is None:
        return False
    if current.get("owner") != owner and not is_stale(current):
        return False
    p.unlink(missing_ok=True)
    return True


@contextmanager
def hold(
    owner: str,
    *,
    ttl_minutes: float = DEFAULT_TTL_MINUTES,
    purpose: str = "",
    path: Path | None = None,
) -> Iterator[bool]:
    """工具內部要持鎖時用這個，不要自己 acquire／release（Phase 6 待決 #17）。

    同 owner 的未過期鎖已經在（外層 session 先用 `scripts/writer_guard.py acquire` 取得）→
    **不 acquire、不續期、不 release**：外層的鎖連 TTL 都原封不動。先前三支遷移工具自己
    `acquire` 再 `release`，同 owner 再 acquire＝把外層的 TTL 改成較短的那個、release＝直接刪檔，
    於是 2026-10-03 [671] 跑完時把使用者的 session 鎖一起拆了，[672] 寫 lead registry 那一刻沒有持鎖。
    沒有外層鎖 → 照常 acquire、結束 release；異 owner 的未過期鎖照舊 raise `WriterLockHeld`（fail closed）。
    yield 的值＝這一層是否自己取得了鎖。
    """
    p = path or LOCK_PATH
    current = holder(p)
    nested = bool(current and current.get("owner") == owner and not is_stale(current))
    if not nested:
        acquire(owner, ttl_minutes=ttl_minutes, purpose=purpose, path=p)
    try:
        yield not nested
    finally:
        if not nested:
            release(owner, path=p)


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

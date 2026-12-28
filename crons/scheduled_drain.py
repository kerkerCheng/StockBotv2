"""crons/scheduled_drain.py — 排程 drain（B 試跑；2026-12-06 使用者：「好 可以」）。

daily 收工後觸發另一個 Windows 工作 `StockBotv2-Drain`，由它在**另一個行程**無人值守跑一輪 research-drain
（`skills/research-drain/SKILL.md`「排程喚醒」段）。取代 12-04 的 A 試跑：A 是互動 session 裡的 CronCreate 計時器，
排程只活在那個 Claude 行程的記憶體裡——12-06 行程結束、Windows 更新重開機後無聲消失，使用者問了才知道。

## 為什麼 daily 只「按一下」、不自己跑（使用者選 B 而不是把 drain 塞進 daily）

daily 是「LLM 只提議、程式寫入」的窄管線（`crons/llm_step.py`：零工具、禁用 `--permission-mode`）。研究要寫檔、commit、
push，塞進 daily 等於把 daily 的無人值守權限一次加寬到研究層，daily 的封閉清單與時限也都得為它開例外。所以 daily 的 ⑳
只跑 `schtasks /Run`；研究在這個工作自己的行程裡、用自己的權限與紀錄，卡住也不拖 daily。

## 三個入口、兩份紀錄（各自只有一個寫入者）

- `trigger`（daily ⑰b）：`drain` 開著、在試跑期間、daily 在截止時刻前走到這一步 → `schtasks /Run /TN <task_name>`；
  不觸發也寫理由。紀錄 `library/private/heartbeat/drain_trigger_<日期>.json`。
- `run`（Windows 工作的入口，pythonw、沒有主控台視窗）：
  ① `writer_guard check` 不過就記 skipped、**不叫模型**（跳過的理由由程式記，不靠模型說）；working tree 不乾淨時
     連「哪些檔」一起記（2026-12-09：試跑三天跳過兩天，紀錄裡沒有一個字說是哪些檔）。check 回 `parked`＝上一個
     session 留下、還沒 commit 的新研究檔（規則住 `scripts/writer_guard.py`）：這一輪照跑、prompt 寫明不碰它們，
     跑完由程式核對它們的內容沒變、也沒被 `git add`；
  ② 以 `scheduled_drain` 身分取寫入鎖（TTL＝時限＋15 分）——你在別的視窗跑 check／acquire 會被它擋，不再是兩個 interactive；
  ③ 用本機 CLI 原生執行同一份 research-drain。Codex 用 --approve-for-me，Claude 用 auto。
     共用專案目錄、寫入身分、時限與收尾，不接管研究工具，不自動回退。
  ④ 鎖內核帳，寫 `drain_run_<日期>.json` 並記錄放鎖結果。無法確認行程樹退出時隔離，留待查核。
- `status_line()`：短版頂端一行「今天 drain：跑完幾點到幾點／還在跑／跳過／失敗／沒觸發」——斷了當天自己出現，不用你問
  （L13：成功與失敗不得同形；A 試跑時「跳過」和「沒觸發」都不推，兩者長得一樣）。2026-12-10 起短版跟著 drain 走
  （`crons/brief_send.py`）：`run` 收尾後不論結果都交給它寄，所以那一行講的是今天這一輪，不再是昨天。

用法：
    python -m crons.scheduled_drain trigger      # daily ⑰b（真的會 schtasks /Run）
    python crons/scheduled_drain.py run           # Windows 工作的入口（真的會叫模型）
    python -m crons.scheduled_drain status        # 印心跳那一行（唯讀）
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import threading
from datetime import date, datetime, timedelta, tzinfo
from pathlib import Path
from typing import Any, Callable, Mapping

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine_b.writer_lock import DRAIN_OWNER  # noqa: E402

#: 紀錄住 ignored private runtime（同 daily 的執行紀錄）——不是 authority，不進 Git。
OUT_DIR = ROOT / "library" / "private" / "heartbeat"
PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
TRIGGER_SCHEMA = "drain-trigger-v1"
RUN_SCHEMA = "drain-run-v1"
_DIRTY_SAMPLE_LIMIT = 10
#: 與 `scripts/writer_guard.py` 的 `OWNER_ENV` 同一個名字（那邊是讀的一方，這邊是設的一方）。
OWNER_ENV = "STOCKBOT_WRITER_OWNER"
#: Windows：子行程不開主控台視窗（工作用 pythonw 跑，自己沒有主控台；不加這個旗標，每個子行程都會閃一個視窗）。
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
#: 鎖比時限多留的分鐘數：行程被殺之後最多再擋別人這麼久（之後鎖變 stale，須人工核對）。
LOCK_SLACK_MINUTES = 15
DONE_PREFIX = "drain 完成"
SKIP_PREFIX = "排程喚醒跳過"
#: 這一輪自報停下原因的那一行（Phase 9E Step 9E.3；12-11 那一輪收尾寫「時間到」卻早於收工時刻，入口推不出來）。
#: 值是 `engine_b.todo_ledger.STOP_REASONS` 的鍵或白話，或「清完」；認不得的照記原文、不猜。
STOP_PREFIX = "停下原因"
CLEARED_WORDS = ("清完", "做完")
#: 開跑時 init 事件的 permissionMode 必須是它；不是就殺行程。
EXPECTED_PERMISSION_MODE = "auto"

PROMPT = (
    "排程喚醒（B 試跑：daily 收工後由 Windows 工作 StockBotv2-Drain 無人值守觸發）。"
    "讀檔或做任何其他操作前，第一個命令必須是 Step 0，逐字單獨執行 & '.venv/Scripts/python.exe' scripts/writer_guard.py check 。"
    "這次工具呼叫只做這一步，等檢查和整次工具呼叫都成功後再做其他操作。"
    "保留完整 JSON，不用變數、不接管線。必須見 safe=true、owner=scheduled_drain 及本輪持鎖才可工作。拒絕即停止、不重試。"
    "通過後才完整讀取 skills/research-drain/SKILL.md，照「排程喚醒」段跑一輪。"
    "以原生 shell 直接執行既有命令，使用 .venv 的 Python。維持 scheduled_drain 身分，不顯示憑據。"
    "父程序已持鎖並負責放鎖、結帳和寄送，不自行操作排程或釋放鎖。需要連線或提交時，只可對該次必要命令走原生自動審核，不新增永久規則，拒絕就記下未完成原因。"
    "檢查成功才繼續。先查反證、到期與前輪未完，再完成當日新聞與線索追源。"
    "使用者指定的例行研究範圍包含依證據更新 A3 研究敘事。對帳上待重寫的公司，依 skill 核對現行版本、讀圖與一手來源後，"
    "以 python -m alpha brief <T> --add spec.json 追加新版，標明 author=scheduled_drain，保留舊版。範圍含賭注、反證、驗證條件、候選狀態的實質修訂，"
    "以及由同一命令登記、沿用或處置相關有到期日的等待。據實說明變更與寫入影響，核對換版和等待收據。"
    "入圖、Engine C 判讀寫入、獨立 thesis 與其生命週期變更、實盤決定與成交紀錄均須人工核准，排程不得代行。"
    "若涉及上述事項或範圍不明，停在人工 gate。原生審核拒絕時不得繞過，保留未完原因，繼續其他可做的工作。"
    "查線索時與收尾各執行 python -m crons.research_delivery。逐項核故事維護，換版後對照短故事與長頁，按技能處理或交接。"
    "先依技能產出晨間交付。執行 python -m crons.focus packet --page 0，逐頁讀完線索，依 skills/detective/SKILL.md 的增量偵探段查核心、檢觀察，"
    "按 research-drain 的晨間交付格式在收尾兩行之前逐行交關注批次、第 0 頁版次回報內每行關注版本、關注和觀察已檢。"
    "只回傳實際核過的版次，核後換版必須重讀重核或報未完成。完成守門後才可依自動做深條件開一檔。"
    "第 0 頁有累積比較的每家公司都執行 python -m crons.focus compare 代號，逐頁讀完，核對原選擇與現況。"
    "含觀察檔都交關注及累積影響兩行，不以換版、重述或已知事件叫人重選。個人理由只供本機對照，禁止貼到搜尋。"
    "開工檢查通過後依技能盤點新件與已醒等待，執行 python -m engine_b.cli drain --limit 12。"
    "這是單批列件數，做完一批重讀。清完新件與已醒等待後、開始做深之前，另執行 python -m engine_b.cli drain --supplements --limit 12。"
    "待新件就先清新件再查，可接手只取一批。逐件查完或留實際卡點、接手位置，不能用開場的零格代替這次盤點。"
    "撞到 gate 照常掛號後接著做下一件。研究日誌那一節標題寫「（排程喚醒）」。"
    "最後一行之前單獨一行寫：停下原因：清完｜time｜quota｜error（照 skill「排程喚醒」段；不跑 close-round）。"
    "研究回看另記研究日誌，不佔收尾兩行。開工檢查通過後，讀 engine_b.cli drain 的待核項，依 skills/research-eval/routine.md 做完或留明確原因。沒有線索也要回看，不自行開盲測。"
    "回覆的最後一行單獨寫：drain 完成：待你決定 N（本輪新 K）｜<批次行，或「沒有要你批的」>"
)

#: prompt 裡最多列幾個停放的檔名（其餘寫「等共 N 個」；完整清單在 session 自己跑的 writer_guard check 輸出裡）。
PARK_NOTE_MAX = 12


def handoff(day: date, out_dir: Path) -> tuple[dict, str]:
    """只轉交封閉字彙，上一輪的自由文字不送進新 prompt。"""
    from engine_b import todo_ledger as tl

    previous, _ = tl.latest_round(today=day, out_dir=out_dir)
    if not previous or previous.get("round_left") is None:
        return {"known": False}, ""
    keys = list(dict.fromkeys(r["key"] for r in previous["round_left"]
                             if isinstance(r, dict) and r.get("key") in tl.ROUND_KEYS))
    fields = {"known": True, "previous": previous["finished_at"], "keys": keys}
    if not keys:
        return fields, ""
    labels = "、".join(tl.LEDGER_BY_KEY[k].label for k in keys)
    return fields, (f"\n上輪有未完類別：{labels}。先照當前待做清單核實，已完成的不再做。"
                    "反證與到期優先，再按最早進入本輪待查的時間接續。逐類回報處理結果或不能完成的原因。")


def wrap_up_note(cfg: Mapping[str, Any]) -> str:
    """收工時刻（2026-12-10，Phase 9C Step 9C.5 讀②修正；使用者選「07:30 前」）：短版等這一輪收尾才寄、最晚照寄時刻照寄，
    所以告訴它幾點收工。**只是告知、不殺行程**——到點硬殺會留半套沒 commit 的研究；時限照舊是 `timeout_minutes`。
    config 沒有這兩格（舊設定、測試）就不加這一段。"""
    wrap, deadline = cfg.get("wrap_up"), cfg.get("brief_deadline")
    if not wrap or not deadline:
        return ""
    return (f"\n\n收工時刻 {wrap[0]:02d}:{wrap[1]:02d}（台北）：到了就不再開新的一項——手上這一項做到終局（packet／誠實 park／"
            "排入 pq1），照排程規則收尾。**收工時刻之前不以「剩的時間做不完下一項」停**："
            "那是預測（skill「排程喚醒」段；H13）——照順序開下一項，到了收工時刻還沒做完就把它帶到上面三種終局之一；"
            "提早停的入口會記成「收工時刻前就自己停了」。使用者的 Discord 短版等你收尾才寄，最晚 "
            f"{deadline[0]:02d}:{deadline[1]:02d} 照寄（寫明還在跑）。開工時間取 Step 0 的 now_local。"
            "之後看台北時間用 PowerShell [DateTimeOffset]::UtcNow.ToOffset([TimeSpan]::FromHours(8))，不要重跑開工檢查。")


def park_note(paths: list[str]) -> str:
    """有停放的檔時接在 PROMPT 後面的一段：它們是誰的、這一輪不准對它們做什麼、收尾怎麼算乾淨。"""
    shown = "、".join(paths[:PARK_NOTE_MAX]) + (f" 等共 {len(paths)} 個" if len(paths) > PARK_NOTE_MAX else "")
    return ("\n\n工作目錄裡有上一個 session 停放、還沒 commit 的新檔（Step 0 的 writer_guard check 已把它們算成不擋，"
            f"輸出的 parked 欄列得出全部）：{shown}。它們不是這一輪的：不改、不刪、不 `git add`、不 commit——"
            "commit 一律指名自己這一輪的檔，不用 `git add -A`、`git add .`；收尾時 `git status` 只剩這幾個檔就算收乾淨。")


#: 不得出現在 argv 的旗標與值（`tests/test_scheduled_drain.py` 斷言）：權限只用 auto 模式——不另開放行、不跳過檢查、
#: 不把權限詢問轉給別的工具、不加目錄或外部工具伺服器、不換成其他權限模式；session 要留在 ~/.claude/projects/ 供稽核。
FORBIDDEN_ARGS: tuple[str, ...] = (
    "--dangerously-skip-permissions", "--allow-dangerously-skip-permissions", "--allowedTools", "--allowed-tools",
    "--permission-prompt-tool", "--add-dir", "--mcp-config", "--bare", "--no-session-persistence",
    "bypassPermissions", "dontAsk", "acceptEdits",
)


# ---------------------------------------------------------------------------
# 共用
# ---------------------------------------------------------------------------

def _tz() -> tzinfo:
    """時區跟 daily 的 `schedule.timezone`（同一個 SSOT）；讀不到就用系統時區，不猜一個固定值。"""
    from zoneinfo import ZoneInfo

    from engine_b.routine_config import load_schedule

    try:
        return ZoneInfo(str(load_schedule()["timezone"]))
    except (OSError, ValueError, KeyError):
        return datetime.now().astimezone().tzinfo  # type: ignore[return-value]


def record_path(kind: str, day: date, out_dir: Path = OUT_DIR) -> Path:
    return out_dir / f"drain_{kind}_{day.isoformat()}.json"


def _save(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _load(path: Path) -> tuple[dict[str, Any] | None, str | None]:
    """(紀錄, 問題)。沒有檔＝(None, None)；有檔卻讀不出來＝(None, 理由)——「讀不到」不得被壓成「沒有」（INV-3）。"""
    if not path.is_file():
        return None, None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return None, f"{path.name}：{type(exc).__name__}"
    if not isinstance(data, dict):
        return None, f"{path.name}：不是 object"
    return data, None


# ---------------------------------------------------------------------------
# trigger（daily ⑰b）
# ---------------------------------------------------------------------------

def not_triggered_reason(cfg: Mapping[str, Any], moment: datetime) -> str | None:
    """不觸發的理由；None＝可以觸發。順序：開關 → 試跑期 → 截止時刻。"""
    if not cfg.get("configured"):
        return "config 沒有 drain 區塊（排程 drain 關閉）"
    if not cfg.get("enabled"):
        return "drain.enabled=false（排程 drain 關閉）"
    today = moment.date()
    if today < cfg["trial_from_date"]:
        return f"試跑還沒開始（{cfg['trial_from_date']} 起）"
    if today > cfg["trial_until_date"]:
        return f"試跑已到期（{cfg['trial_until_date']}）——等你回顧：續、改或停"
    hour, minute = cfg["cutoff"]
    if (moment.hour, moment.minute) >= (hour, minute):
        return (f"daily {moment:%H:%M} 才走到這一步（截止 {hour:02d}:{minute:02d}）——"
                "免得在你開工之後跟你搶同一個工作目錄")
    return None


def _schtasks_run(task_name: str) -> tuple[bool, str]:
    done = subprocess.run(["schtasks", "/Run", "/TN", task_name], capture_output=True, text=True,
                          encoding="mbcs", errors="replace", creationflags=NO_WINDOW)
    text = (done.stdout or done.stderr or "").strip()
    return done.returncode == 0, text or f"exit {done.returncode}"


def trigger(*, now: datetime | None = None, out_dir: Path = OUT_DIR,
            load: Callable[[], Mapping[str, Any]] | None = None,
            run_task: Callable[[str], tuple[bool, str]] = _schtasks_run) -> dict[str, Any]:
    """daily ⑰b：符合條件就啟動 Windows 工作（這一步唯一的動作就是 `schtasks /Run`）；不觸發也寫理由。"""
    from engine_b.routine_config import load_drain

    moment = now or datetime.now(_tz())
    record: dict[str, Any] = {"schema": TRIGGER_SCHEMA, "date": moment.date().isoformat(), "at": moment.isoformat(),
                              "task_name": None, "status": None, "reason": None}
    try:
        cfg = (load or load_drain)()
    except (OSError, ValueError) as exc:
        record.update(status="failed", reason=f"config drain 讀不到或不合法：{exc}")
    else:
        record["task_name"] = cfg.get("task_name")
        reason = not_triggered_reason(cfg, moment)
        if reason is not None:
            record.update(status="not_triggered", reason=reason)
        else:
            ok, detail = run_task(str(cfg["task_name"]))
            record.update(status="triggered" if ok else "failed",
                          reason=None if ok else f"schtasks /Run 失敗：{detail}")
    _save(record_path("trigger", moment.date(), out_dir), record)
    return record


# ---------------------------------------------------------------------------
# run（Windows 工作的入口）
# ---------------------------------------------------------------------------

def claude_argv(cfg: Mapping[str, Any]) -> list[str]:
    """prompt 不在 argv（走 stdin，UTF-8 bytes、不經任何 shell）。stream-json 才看得到 init 事件（能力檢查要它）。"""
    return [str(cfg["claude_path_resolved"]), "-p", "--permission-mode", EXPECTED_PERMISSION_MODE,
            "--model", str(cfg["claude_model"]), "--effort", str(cfg["claude_effort"]),
            "--output-format", "stream-json", "--verbose"]


def child_env(parent: Mapping[str, str] | None = None) -> dict[str, str]:
    """繼承使用者環境（研究要用的金鑰、PATH 都在這裡，和互動視窗一樣），只拿掉 Claude 行程自己的 session 變數
    （`CLAUDECODE`、`CLAUDE_PID`、`CLAUDE_CODE_*`——從某個 session 裡手動跑時才會有；排程器起的行程本來就沒有），
    再標上寫入鎖身分。"""
    source = os.environ if parent is None else parent
    env = {k: v for k, v in source.items()
           if k.upper() not in ("CLAUDECODE", "CLAUDE_PID") and not k.upper().startswith("CLAUDE_CODE_")}
    for name in ("STOCKBOT_WRITER_BORROW", "STOCKBOT_WRITER_FINALIZE", "STOCKBOT_WRITER_SESSION",
                 "CODEX_THREAD_ID", "CODEX_SESSION_ID"):
        env.pop(name, None)
    env[OWNER_ENV] = DRAIN_OWNER
    return env


def _kill_tree(pid: int) -> bool:
    result = subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True,
                            creationflags=NO_WINDOW, timeout=15)
    return result.returncode == 0


class RunnerNotStarted(RuntimeError):
    """僅由建立程序失敗的分支回報，確認尚無子程序。"""


def stream_claude(argv: list[str], *, prompt: str, env: Mapping[str, str], stderr_path: Path,
                  timeout_minutes: float, cwd: Path = ROOT,
                  kill: Callable[[int], bool] = _kill_tree) -> dict[str, Any]:
    return _stream_cli(argv, prompt=prompt, env=env, stderr_path=stderr_path, timeout_minutes=timeout_minutes,
                       cwd=cwd, kill=kill)


def _stream_cli(argv, *, prompt, env, stderr_path, timeout_minutes, cwd, kill, codex=None):
    """兩種原生 CLI 共用同一個程序生命週期。逾時終止整棵行程樹。"""
    stderr_path.parent.mkdir(parents=True, exist_ok=True)
    seen: dict[str, Any] = {"init": None, "result": None, "violation": None, "events": 0}
    # Phase 9E Step 9E.2 第 5 點：模型回合數與工具呼叫次數從 stream 數（只記、不印給人、不擋）。同一則訊息可能分多個事件送，
    # 所以照 message id 與 tool_use id 去重；沒有 id 的照事件數（寧可多算一次，不漏）
    turns: set[str] = set()
    tools: set[str] = set()
    with stderr_path.open("wb") as err:
        try:
            proc = subprocess.Popen(argv, cwd=str(cwd), env=dict(env), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                    stderr=err, creationflags=NO_WINDOW)
        except OSError as exc:
            raise RunnerNotStarted(str(exc)) from exc

        # 停止和收據更新共用一個臨界區。終止程序在區外執行，避免等候端和讀取端互等。
        stop_lock = threading.Lock()
        stopping = False

        def mark_stop(*, guard=False, timeout=False, violation=None) -> bool:
            nonlocal stopping
            if stopping:
                return False
            stopping = True
            seen.update(guard_abort=guard, timed_out=timeout, violation=violation)
            if codex is not None:
                seen.update(guard_issue=codex.guard_issue, stream_issue=codex.stream_issue)
            return True

        def terminate() -> None:
            try:
                stopped = kill(proc.pid)
            except (OSError, subprocess.SubprocessError) as exc:
                seen["tree_kill_error"] = str(exc)
                stopped = False
            if not stopped:
                seen["tree_kill_failed"] = True
                proc.kill()

        def stop(**reason) -> None:
            with stop_lock:
                first = mark_stop(**reason)
            if first:
                terminate()

        def accept(event, issue) -> bool:
            # 首次停止後仍讀到管線結束，只留失敗類型，不收取工作、回覆或用量。
            if stopping:
                if codex is not None and codex.refused:
                    failure = issue or event.get("type")
                    if issue or failure in ("turn.failed", "error"):
                        codex.stream_error(failure)
                        seen["stream_issue"] = codex.stream_issue
                return False
            if not issue:
                seen["events"] += 1
            if codex is not None:
                try:
                    if issue:
                        codex.stream_error(issue)
                    else:
                        codex.observe(event)
                except (TypeError, ValueError, KeyError, AttributeError):
                    codex.stream_error("invalid_event")
                return codex.refused and mark_stop(guard=True)
            if issue:
                return False
            if event.get("type") == "system" and event.get("subtype") == "init" and seen["init"] is None:
                seen["init"] = {k: event.get(k) for k in ("session_id", "model", "permissionMode", "cwd")}
                if event.get("permissionMode") != EXPECTED_PERMISSION_MODE:
                    return mark_stop(violation=(f"init 的 permissionMode 是 {event.get('permissionMode')!r}、"
                                                f"不是 {EXPECTED_PERMISSION_MODE!r}"))
            elif event.get("type") == "result":
                seen["result"] = event
            elif event.get("type") == "assistant":
                message = event.get("message") if isinstance(event.get("message"), Mapping) else {}
                turns.add(str(message.get("id") or f"event-{seen['events']}"))
                for n, block in enumerate(message.get("content") or ()):
                    if isinstance(block, Mapping) and block.get("type") == "tool_use":
                        tools.add(str(block.get("id") or f"event-{seen['events']}-{n}"))
            return False

        def read_events() -> None:
            assert proc.stdout is not None
            for raw in proc.stdout:
                try:
                    event = (codex.decode(raw.decode("utf-8")) if codex is not None
                             else json.loads(raw.decode("utf-8", errors="replace")))
                except ValueError:
                    event = None
                    issue = "invalid_json"
                else:
                    issue = "invalid_event" if not isinstance(event, dict) else None
                with stop_lock:
                    first = accept(event, issue)
                if first:
                    terminate()

        def pump() -> None:
            try:
                read_events()
            except Exception as exc:
                if codex is not None and codex.refused:
                    codex.stream_error("read_after_abort")
                stop(violation="讀取 CLI 收據失敗 " + type(exc).__name__)

        reader = threading.Thread(target=pump, daemon=True)
        reader.start()
        try:
            assert proc.stdin is not None
            proc.stdin.write(prompt.encode("utf-8"))
            proc.stdin.close()
        except OSError:
            pass  # 行程一開就死（例如登入過期）——exit code 與 stderr 會說
        try:
            code: int | None = proc.wait(timeout=timeout_minutes * 60)
        except subprocess.TimeoutExpired:
            stop(timeout=True)
            if seen.get("guard_abort"):
                seen["wait_after_abort"] = True
            try:
                code = proc.wait(timeout=60)
            except subprocess.TimeoutExpired:
                code = None
        reader.join(timeout=60)
    stream_open = reader.is_alive()
    seen.update(stream_turns=len(turns), tool_calls=len(tools))
    if codex is not None and not stream_open:
        from engine_b.writer_lock import BORROW_ENV
        seen.update(codex.finish(code, token=env[BORROW_ENV]))
    seen.setdefault("timed_out", False)
    return {"exit": code, "stream_open": stream_open, **seen}


def _marked_line(text: str, prefix: str) -> str | None:
    """回覆裡最後一行以 prefix 開頭的。容許整行包在粗體或行內碼裡、前面有清單或引言符號；
    行內成對的行內碼照留（批次行 `1030 go` 的反引號不能被剝掉一半）。"""
    found = None
    for raw in str(text or "").splitlines():
        line = raw.strip().lstrip("->").strip()
        while len(line) >= 4 and line.startswith("**") and line.endswith("**"):
            line = line[2:-2].strip()
        if line.count("`") == 2 and line.startswith("`") and line.endswith("`"):
            line = line[1:-1].strip()
        if line.startswith(prefix):
            found = line
    return found


_USAGE_LIMIT = "Codex 用量已達上限"
_UNKNOWN_STREAM = "Codex 執行中斷，原因未明"
_CODEX_FAILURES = {"usage_limit_reached": _USAGE_LIMIT, "rate_limit_exceeded": "Codex 請求頻率受限",
                   "stream_disconnected": "Codex 連線中斷"}


def classify(outcome: Mapping[str, Any], *, timeout_minutes: float) -> dict[str, Any]:
    """一次執行的結果 → status（ok／skipped／failed／timeout／capability_violation）＋理由＋收尾那一行。"""
    stopped = "無法確認子行程已終止" if outcome.get("tree_kill_failed") else "已終止整個行程樹"
    if outcome.get("violation"):
        return {"status": "capability_violation", "reason": f"{outcome['violation']}——{stopped}"}
    if outcome.get("timed_out"):
        return {"status": "timeout", "reason": f"超過 {timeout_minutes:g} 分鐘，{stopped}"}
    result = outcome.get("result")
    if not isinstance(result, Mapping):
        return {"status": "failed", "reason": f"沒有 result 事件（exit {outcome.get('exit')}）——看 stderr 檔"}
    text = str(result.get("result") or "")
    if outcome.get("guard_abort") and text == "writer_check_refused":
        return {"status": "skipped", "reason": "Step 0 writer_guard check 拒絕，已停止本輪"}
    if result.get("is_error") and text == "writer_check_declined":
        return {"status": "failed", "reason": "原生審核拒絕開工檢查，已停止本輪"}
    if result.get("is_error") and result.get("subtype") == "codex_error" and text in _CODEX_FAILURES:
        return {"status": "failed", "reason": _CODEX_FAILURES[text]}
    if result.get("is_error") and outcome.get("guard_issue") == "stream":
        return {"status": "failed", "reason": "開工前執行紀錄中斷或無法核對"}
    if result.get("is_error") and result.get("subtype") == "codex_error" and text in ("error", "turn.failed"):
        return {"status": "failed", "reason": _UNKNOWN_STREAM}
    if result.get("is_error") and text == "missing_writer_check":
        reason = {"format": "命令含開工檢查檔名，無法確認是獨立檢查",
                  "wrapper": "開工工具未完整回報同一次檢查",
                  "other": "開工檢查通過前收到其他操作",
                  "output": "開工檢查結果無法核對"}.get(outcome.get("guard_issue"), "沒有可核對的開工檢查")
        return {"status": "failed", "reason": reason}
    if result.get("is_error") or result.get("subtype") != "success":
        last = next((line.strip() for line in reversed(text.splitlines()) if line.strip()), "")
        return {"status": "failed", "reason": f"{result.get('subtype')}：{last[:200]}"}
    done = _marked_line(text, DONE_PREFIX)
    skip = _marked_line(text, SKIP_PREFIX)
    if skip and not done:
        return {"status": "skipped", "reason": skip.split("：", 1)[-1].strip() or skip}
    return {"status": "ok", "reason": None if done else "回覆最後沒有「drain 完成」那一行", "done_line": done,
            "stop_reported": reported_stop(text)}


def reported_stop(text: str) -> str | None:
    """「停下原因：…」那一行的值 → `STOP_REASONS` 的鍵、"clear"（清完）、或原文（認不得的照記，`stop_reason` 不採用）。沒寫回 None。"""
    from engine_b.todo_ledger import STOP_REASONS

    line = _marked_line(text, STOP_PREFIX)
    if not line:
        return None
    value = line[len(STOP_PREFIX):].lstrip("：:").strip().strip("`").strip()
    # 鍵、白話、與 12-11 那一輪實際寫的「時間到」；後面可以接括號說明（「time（07:20 到）」）
    words = {**{key: key for key in STOP_REASONS}, **{label: key for key, label in STOP_REASONS.items()},
             "時間到": "time", "額度用完": "quota"}
    for word, key in sorted(words.items(), key=lambda item: -len(item[0])):
        if value == word or (value.startswith(word) and value[len(word):][:1] in ("（", "(", " ", "，", "；", "—")):
            return key
    if any(value.startswith(word) for word in CLEARED_WORDS):
        return "clear"
    return value[:40] or None


def _git(*args: str) -> str:
    done = subprocess.run(["git", "-c", "core.fsmonitor=false", *args], cwd=ROOT, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
    return (done.stdout or "").strip()


def _guard(minutes: float, env: Mapping[str, str]) -> dict[str, Any]:
    """用 drain 的身分跑一次 `writer_guard check`（和 session 裡 Step 0 跑的是同一支、同一個身分）。"""
    python = str(PYTHON) if PYTHON.is_file() else sys.executable
    done = subprocess.run([python, "-X", "utf8", str(ROOT / "scripts" / "writer_guard.py"), "check",
                           "--minutes", f"{minutes:g}"], cwd=ROOT, env=dict(env), capture_output=True, text=True,
                          encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
    try:
        payload = json.loads(done.stdout)
    except ValueError:
        return {"safe": False, "reasons": [f"writer_guard check 沒回 JSON（exit {done.returncode}）："
                                           f"{(done.stderr or '').strip()[-200:]}"]}
    if not isinstance(payload, dict):
        return {"safe": False, "reasons": ["writer_guard check 回的不是 object"]}
    payload["safe"] = bool(payload.get("safe")) and done.returncode == 0
    return payload


def _sha256(path: Path) -> str | None:
    """檔案內容的雜湊；讀不到（被刪、被搬走）回 None。"""
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


#: 執行紀錄裡 `guard` 那一格留哪些欄（check 的整份輸出還有時鐘與鎖，那些在別的欄或不需要）。
GUARD_KEEP = ("safe", "reasons", "reason_codes", "owner", "dirty", "parked", "park_refused")


#: 寄送結果留在執行紀錄裡的欄（完整的在 `brief_send_<日期>.json`）。
BRIEF_KEEP = ("status", "by", "sent_by", "problem", "note")


def collect_round_ledger(moment: datetime) -> Any:
    """收尾那一刻的待做清單（`crons.heartbeat.collect_ledger`，心跳與短版 ⑤ 同一份）；組不出來回 None。測試換掉這一支。"""
    from crons.heartbeat import collect_ledger

    return collect_ledger(now=moment, state_dir=None)


#: 失敗理由裡出現這些字＝額度用完（`claude -p` 的 result 事件只給 subtype 與最後一段文字，沒有結構化的原因）。
_QUOTA_WORDS = ("usage limit", "rate limit", "rate_limit", "quota", "credit balance", "limit reached")


def stop_reason(status: str, reason: str | None, *, finished: datetime, cfg: Mapping[str, Any] | None,
                reported: str | None = None) -> str | None:
    """執行狀態 → 沒清完的原因（`engine_b.todo_ledger.STOP_REASONS`）。逾時與失敗照執行狀態；跑完（ok）的先採
    這一輪自報的「停下原因」（`reported_stop`；9E.3 起），沒報或認不得才推：過了收工時刻＝收工時刻到、
    沒到收工時刻＝None（沒清完時印「原因沒記到」，不猜）。自報「清完」而結帳不空，照樣是 None——結帳說了算。
    自報 time 卻早於收工時刻＝`early`（2026-12-15：06:44 自判「下一項做不完」就停，心跳照印「收工時刻到」）。"""
    from engine_b.todo_ledger import STOP_REASONS

    if status == "timeout":
        return "time"
    if status in ("failed", "capability_violation"):
        text = str(reason or "").lower()
        limited = reason == _USAGE_LIMIT or any(word in text for word in _QUOTA_WORDS)
        return "quota" if status == "failed" and limited else "error"
    wrap = (cfg or {}).get("wrap_up")
    local = finished.astimezone(_tz())
    reached = None if not wrap else (local.hour, local.minute) >= (int(wrap[0]), int(wrap[1]))
    if status == "ok" and reported in STOP_REASONS:
        return "early" if reported == "time" and reached is False else reported
    if status == "ok" and reported == "clear":
        return None
    if status == "ok" and wrap:
        return "time" if reached else None
    return None


def round_fields(status: str, reason: str | None, *, finished: datetime,
                 cfg: Mapping[str, Any] | None, reported: str | None = None) -> dict[str, Any]:
    """這一輪的結帳（Phase 9E Step 9E.1；修訂 A14「研究的一輪有終點」）：誰跑的、沒清完的格與原因、做深與順手的。
    數字由 `collect` 在收尾那一刻當場算；組不出來記 `round_left: None` 與原因——**不寫一份假的「清完了」**（INV-3）。"""
    from engine_b import todo_ledger as tl

    why = stop_reason(status, reason, finished=finished, cfg=cfg, reported=reported)
    try:
        ledger = collect_round_ledger(finished)
        problem = None if ledger is not None else "待做清單組不出來"
    except Exception as exc:  # noqa: BLE001 — 結帳組不出來不帶走這一輪的紀錄
        ledger, problem = None, f"{type(exc).__name__}: {str(exc)[:80]}"
    if ledger is None:
        return {"by": "scheduled", "stopped_why": why, "round_left": None, "round_problem": problem}
    rec = tl.round_record(ledger, finished_at=finished, by="scheduled", stopped_why=why)
    if status != "ok" or reported in tl.STOP_REASONS:
        rec["stopped_why"] = why  # 無剩件也不抹掉本輪自報或執行異常
    return {key: rec[key] for key in ("by", "stopped_why", "round_left", "deep", "passive")}


def run(*, out_dir: Path = OUT_DIR, now: Callable[[], datetime] | None = None,
        load: Callable[[], Mapping[str, Any]] | None = None,
        guard: Callable[[float, Mapping[str, str]], Mapping[str, Any]] = _guard,
        runner: Callable[..., Mapping[str, Any]] = stream_claude,
        git: Callable[..., str] = _git, lock_path: Path | None = None, root: Path = ROOT,
        send_brief: Callable[[date], Mapping[str, Any]] | None = None) -> dict[str, Any]:
    """Windows 工作的入口：跑一輪（`_run_drain`）→ 不論跑完、跳過或失敗，都交給 `send_brief` 寄短版（2026-12-10：短版跟著
    drain 走）。`send_brief` 只由 `main` 接上真的那一支（`crons.brief_send.after_drain`）——沒給就不寄，測試不會碰到 Discord。
    `_run_drain` 收尾時已把狀態寫進執行紀錄，所以重組心跳時讀得到這一輪已經收尾；寄送結果事後再補一格 `brief`。"""
    record = _run_drain(out_dir=out_dir, now=now, load=load, guard=guard, runner=runner, git=git,
                        lock_path=lock_path, root=root)
    if send_brief is None:
        return record
    try:
        sent = dict(send_brief(date.fromisoformat(str(record["date"]))))
    except Exception as exc:  # noqa: BLE001 — 寄不出去記下來（開 session 時說），不改這一輪 drain 的狀態
        sent = {"status": "error", "problem": f"{type(exc).__name__}: {exc}"}
    record["brief"] = {key: sent.get(key) for key in BRIEF_KEEP if sent.get(key) is not None}
    _save(record_path("run", date.fromisoformat(str(record["date"])), out_dir), record)
    return record


def _run_drain(*, out_dir: Path = OUT_DIR, now: Callable[[], datetime] | None = None,
               load: Callable[[], Mapping[str, Any]] | None = None,
               guard: Callable[[float, Mapping[str, str]], Mapping[str, Any]] = _guard,
               runner: Callable[..., Mapping[str, Any]] = stream_claude,
               git: Callable[..., str] = _git, lock_path: Path | None = None, root: Path = ROOT) -> dict[str, Any]:
    """一輪：guard → 取鎖並重驗 → 原生 CLI → 核帳 → 放鎖或隔離。例外寫進紀錄（pythonw 沒有主控台）。"""
    from engine_b.routine_config import load_drain
    import secrets
    from engine_b.writer_lock import BORROW_ENV, WriterLockHeld, acquire, borrow_key, quarantine, release

    clock = now or (lambda: datetime.now(_tz()))
    started = clock()
    day = started.date()
    path = record_path("run", day, out_dir)
    record: dict[str, Any] = {
        "schema": RUN_SCHEMA, "date": day.isoformat(), "started_at": started.isoformat(), "finished_at": None,
        "status": "running", "reason": None, "guard": None, "head_before": None, "head_after": None,
        "commits": None, "dirty_after": None, "parked": None, "exit": None, "init": None, "events": None,
        "done_line": None,
        # 依設定啟動一個執行器。設定、實際回報與執行錯誤分開，跳過不冒充已呼叫。
        "executor": None, "configured_model": None, "configured_effort": None,
        "model": None, "session_id": None, "usage": None, "error": None,
        # 一輪的結帳（Phase 9E Step 9E.1；`round_fields`）：跑過的那一輪才有；跳過、設定讀不到、例外中止的照舊沒有
        "by": "scheduled", "stopped_why": None, "round_left": None,
        # Phase 9E Step 9E.3：這一輪自報的「停下原因」原值（`reported_stop`；沒寫是 None）——`stopped_why` 採不採用它見 `stop_reason`
        "stop_reported": None,
        "result_tail": None, "num_turns": None, "cost_usd": None,
        # Phase 9E Step 9E.2：從 stream 數的模型回合數與工具呼叫次數（只記、不印、不擋；舊紀錄沒有這兩鍵）
        "stream_turns": None, "tool_calls": None,
        "stderr_log": str(out_dir / f"drain_run_{day.isoformat()}.stderr.txt"),
    }

    def finish(status: str, reason: str | None = None, **fields: Any) -> dict[str, Any]:
        record.update(status=status, reason=reason, finished_at=clock().isoformat(), **fields)
        if status not in ("ok", "skipped"):
            record["error"] = reason or status
        _save(path, record)
        return record

    # 同日重啟會覆寫當日收據，先讀前一輪。異常不影響既有開工檢查。
    try:
        record["handoff"], resume_note = handoff(day, out_dir)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        record["handoff"], resume_note = {"known": False, "error": type(exc).__name__}, ""
    _save(path, record)
    locked = False
    try:
        try:
            cfg = (load or load_drain)()
        except (OSError, ValueError) as exc:
            return finish("failed", f"config drain 讀不到或不合法：{exc}")
        if not cfg.get("configured") or not cfg.get("enabled"):
            return finish("skipped", "排程 drain 關閉（config 沒有 drain 區塊或 enabled=false）")
        executor = cfg.get("executor", "claude")
        if executor == "codex":
            from crons import codex_drain_executor as codex
            record.update(executor=executor, configured_model=codex.cli.MODEL, configured_effort=codex.cli.EFFORT)
            refused = not_triggered_reason(cfg, started)
            if refused:
                return finish("skipped", refused)
        elif executor == "claude":
            record.update(executor=executor, configured_model=cfg["claude_model"], configured_effort=cfg["claude_effort"])
        else:
            return finish("failed", "不支援的 Drain 執行器")
        env = child_env()
        writer_key = secrets.token_hex(32)
        env[BORROW_ENV] = borrow_key(writer_key)
        lock_minutes = float(cfg["timeout_minutes"]) + LOCK_SLACK_MINUTES
        verdict = dict(guard(lock_minutes, env))
        record["guard"] = {key: verdict.get(key) for key in GUARD_KEEP}
        if not verdict.get("safe"):
            return finish("skipped", "；".join(map(str, verdict.get("reasons") or ["writer_guard check 不過"])))
        # 停放的檔：開跑前記下內容雜湊，跑完核對（guard 放行的是「不碰它們」，不是「可以順手收進來」）。
        parked = [str(item) for item in verdict.get("parked") or []]
        parked_before = {item: _sha256(root / item) for item in parked}
        if parked:
            record["parked"] = {"paths": parked, "changed": None, "tracked": None}
        prompt = PROMPT + resume_note + wrap_up_note(cfg) + (park_note(parked) if parked else "")
        try:
            lease = acquire(DRAIN_OWNER, ttl_minutes=lock_minutes, purpose="排程 drain（crons/scheduled_drain.py run）",
                            path=lock_path, key=writer_key)
        except WriterLockHeld as exc:
            return finish("skipped", f"writer lock 被 {exc.holder.get('owner')!r} 拿走")
        locked = True
        record["writer_lock"] = {"lease_id": lease["lease_id"], "acquired_at": lease["acquired_at"]}
        # 先取鎖再確認停放範圍，避免初檢到取得間工作樹被改。
        checked = dict(guard(lock_minutes, env))
        if not checked.get("safe") or set(checked.get("parked") or []) != set(parked):
            return finish("skipped", "取得鎖後工作樹或避讓條件已變")
        record["head_before"] = git("rev-parse", "HEAD") or None
        record["skill_sha256"] = _sha256(root / "skills/research-drain/SKILL.md")
        if executor == "codex":
            if not record["skill_sha256"]:
                raise RunnerNotStarted("缺少 research-drain skill")
            argv, native_env = codex.invocation(root, env)
        _save(path, record)
        try:
            if executor == "codex":
                # 已取得本輪寫鎖且二次檢查完成。啟動前的盤點不能沿用。
                dispatch_start = max(started, datetime.fromisoformat(lease["acquired_at"]), datetime.now(_tz()))
                outcome = _stream_cli(argv, prompt=prompt, env=native_env, cwd=root, codex=codex.Receipt(lease["lease_id"]),
                                      stderr_path=Path(record["stderr_log"]), kill=_kill_tree,
                                      timeout_minutes=float(cfg["timeout_minutes"]))
                dispatch_end = datetime.now(_tz())
                record.update(commands=outcome.get("commands"), searches=outcome.get("searches"),
                              timed_out=outcome.get("timed_out", False),
                              guard_issue=outcome.get("guard_issue"), stream_issue=outcome.get("stream_issue"),
                              wait_after_abort=outcome.get("wait_after_abort", False),
                              supplements=outcome.get("supplements", []),
                              unverified_focus=outcome.get("unverified_focus", []),
                              activity=outcome.get("activity"),
                              agent_messages=outcome.get("agent_messages"))
            else:
                outcome = runner(claude_argv(cfg), prompt=prompt, env=env, stderr_path=Path(record["stderr_log"]),
                                 timeout_minutes=float(cfg["timeout_minutes"]))
            # 即使需要隔離或後續核帳失敗，仍保留已收到的回合紀錄。
            from crons.llm_step import USAGE_KEYS
            init = outcome.get("init") if isinstance(outcome.get("init"), Mapping) else {}
            result = outcome.get("result") if isinstance(outcome.get("result"), Mapping) else {}
            usage = result.get("usage")
            counts = {k: usage[k] for k in USAGE_KEYS
                      if isinstance(usage, Mapping) and type(usage.get(k)) is int and usage[k] >= 0}
            record.update(exit=outcome.get("exit"), init=outcome.get("init"), events=outcome.get("events"),
                          session_id=init.get("session_id") or result.get("session_id"),
                          model=init.get("model"), usage=outcome.get("usage") if executor == "codex" else counts or None,
                          num_turns=result.get("num_turns"), cost_usd=result.get("total_cost_usd"),
                          stream_turns=outcome.get("stream_turns"), tool_calls=outcome.get("tool_calls"))
            # taskkill 失敗時即使 CLI 已有 exit code，也不能證明整棵行程樹已停止。
            if outcome.get("tree_kill_failed"):
                detail = outcome.get("tree_kill_error") or "taskkill 未成功"
                raise RuntimeError(f"無法確認子行程已終止（{detail}）")
            if type(outcome.get("exit")) is not int or outcome.get("stream_open"):
                raise RuntimeError("無法確定子程序已結束")
        except RunnerNotStarted:  # 僅限建立程序失敗，不能把終止工具找不到當作沒啟動
            raise
        except BaseException:
            locked = False
            quarantine(DRAIN_OWNER, key=writer_key, path=lock_path)
            record["writer_lock"].update(released=False, recovery_required=True)
            raise
        # 保留外層鎖直到盤點工作樹及本輪結帳後。
        verdict = classify(outcome, timeout_minutes=float(cfg["timeout_minutes"]))
        if executor == "codex" and verdict["status"] == "ok" and (
                not verdict.get("done_line") or verdict.get("stop_reported") not in ("clear", "time", "quota", "error")):
            verdict.update(status="failed", reason="Codex 未交完整收尾紀錄")
        head_after = git("rev-parse", "HEAD") or None
        commits = None
        if record["head_before"] and head_after:
            count = git("rev-list", "--count", f"{record['head_before']}..{head_after}")
            commits = int(count) if count.isdigit() else None
        # 停放的檔照樣沒被追蹤、照樣在 status 裡——它們不算「這一輪沒收乾淨」；被改了或被 add 了才是問題，另外記。
        still_parked = {f"?? {item}" for item in parked}
        dirty = [line for line in git("status", "--porcelain", "-uall").splitlines()
                 if line.strip() and line.strip() not in still_parked]
        park_report = None
        if parked:
            tracked_now = {name for name in git("ls-files", "-z", "--", *parked).split("\0") if name}
            park_report = {"paths": parked,
                           "changed": [item for item in parked if _sha256(root / item) != parked_before[item]],
                           "tracked": [item for item in parked if item in tracked_now], "commits": []}
            # 被收進 git 的：程式分不出是 drain 收的還是原 session 這段期間回來自己收的（同一個 git 使用者），
            # 所以把收它們的 commit 記下來——標題一看就知道是誰的（L18：標籤要指得回原始證據）。
            if park_report["tracked"] and record["head_before"] and head_after:
                log = git("log", "--format=%h %s", f"{record['head_before']}..{head_after}", "--", *parked)
                park_report["commits"] = [line.strip() for line in log.splitlines() if line.strip()][:3]
        closing = round_fields(verdict["status"], verdict.get("reason"), finished=clock(), cfg=cfg,
                               reported=verdict.get("stop_reported"))
        from engine_b import research_handoff
        record["question_audit"] = research_handoff.summary(day, out_dir)
        if record.get("supplements"):
            from engine_b import supplement_audit
            supplement_audit.reconcile(record["supplements"], start=dispatch_start, end=dispatch_end,
                                       path=root / "library/leads/pending_leads.json")
        from crons.focus import capture, closing_context
        detail = _marked_line(result.get("result") or "", "未完卡點：")
        blocker = detail.removeprefix("未完卡點：").strip() if detail else None
        if closing.get("round_left") and blocker in ("取件", "解析", "核對", "判讀", "寫入", "權限", "上限", "收尾"):
            record["reported_blocker"] = blocker
        return finish(verdict["status"], verdict.get("reason"), **closing, stop_reported=verdict.get("stop_reported"),
                      focus=capture(result.get("result")), focus_context=closing_context(day),
                      done_line=verdict.get("done_line"),
                      result_tail=str(result.get("result") or "")[-1500:] or None,
                      head_after=head_after, commits=commits, dirty_after=dirty[:_DIRTY_SAMPLE_LIMIT] or None,
                      parked=park_report)
    except Exception as exc:  # noqa: BLE001 — pythonw 沒有主控台，例外不寫進紀錄就等於沒發生
        return finish("failed", f"{type(exc).__name__}: {exc}")
    finally:
        if locked:
            released = release(DRAIN_OWNER, path=lock_path, key=writer_key)
            record["writer_lock"]["released"] = released
            if not released:
                reason = "排程 drain 未能驗明並釋放自己的鎖"
                record.update(status="failed", reason=reason, error=record.get("error") or reason)
            else:
                record["writer_lock"]["released_at"] = datetime.now(_tz()).isoformat()
            _save(path, record)


# ---------------------------------------------------------------------------
# 心跳那一行
# ---------------------------------------------------------------------------

def _hm(raw: Any) -> str:
    try:
        return datetime.fromisoformat(str(raw)).strftime("%H:%M")
    except ValueError:
        return "?"


def _mdhm(raw: Any) -> str:
    try:
        return datetime.fromisoformat(str(raw)).strftime("%m-%d %H:%M")
    except ValueError:
        return "?"


_FAILED_WORDS = {"failed": "失敗", "timeout": "逾時", "capability_violation": "權限模式不對、已終止"}


def _skip_words(run_rec: Mapping[str, Any]) -> str:
    """跳過那天的一句。working tree 不乾淨時印「幾個檔、最後什麼時候改、為什麼不能當成停放（或舉一個檔）」——
    擋下的理由要指得出是哪些檔；其他理由（鎖、避讓窗）照 check 的原句。"""
    guard_rec = run_rec.get("guard") if isinstance(run_rec.get("guard"), Mapping) else {}
    codes = list(guard_rec.get("reason_codes") or [])
    reasons = list(guard_rec.get("reasons") or [])
    evidence = guard_rec.get("dirty")
    if "dirty_tree" not in codes or not isinstance(evidence, Mapping) or len(codes) != len(reasons):
        return str(run_rec.get("reason"))
    text = f"{evidence.get('count')} 個檔沒 commit"
    if evidence.get("newest_change"):
        text += f"（最後改動 {_mdhm(evidence['newest_change'])}）"
    sample = [str(item)[3:] for item in evidence.get("sample") or []]
    if guard_rec.get("park_refused"):
        text += f"——{guard_rec['park_refused']}"
    elif sample:
        text += f"，例 {sample[0]}"
    others = [reason for code, reason in zip(codes, reasons) if code != "dirty_tree"]
    return "；".join([text, *map(str, others)])


#: 觸發後幾分鐘內還沒有執行紀錄算「還沒開跑」（Windows 工作起來要幾秒；之後才算沒起來）。
STARTUP_GRACE_MINUTES = 10


def _since_minutes(raw: Any, now: datetime | None) -> float | None:
    if now is None:
        return None
    try:
        return (now - datetime.fromisoformat(str(raw))).total_seconds() / 60
    except (TypeError, ValueError):
        return None


def _cost_words(raw: Any) -> str:
    try:
        cost = float(raw)
    except (TypeError, ValueError):
        return ""
    return f"｜{cost:.0f} 美元" if cost >= 1 else "｜不到 1 美元"


def unfinished_file_warning(record: dict) -> str:
    """只說明該輪收尾。dirty_after 最多留十個樣本，不從舊收據判斷現在能否開工。"""
    files = record.get("dirty_after")
    if files is None or files == []:
        return ""
    if not isinstance(files, list) or not all(isinstance(f, str) and f.strip() for f in files):
        return "研究收尾時的檔案狀態未核，可能擋住下一輪自動研究"
    count = f"至少 {_DIRTY_SAMPLE_LIMIT}" if len(files) >= _DIRTY_SAMPLE_LIMIT else str(len(files))
    return f"研究收尾時工作目錄沒收乾淨，{count} 個檔案未處理，可能擋住下一輪自動研究"


def _question_handoff_text(audit) -> str:
    """一組是文件與等候問題的配對。只說明本輪的紀錄，不另算研究待辦。"""
    if audit is None:  # 尚未記錄逐題交接的舊版
        return ""
    unknown = "逐題交接未核"
    if not isinstance(audit, dict) or audit.get("problem"):
        return unknown
    total, docs = audit.get("pairs"), audit.get("document_count")
    receipts, counts = audit.get("receipts"), audit.get("counts")
    if not isinstance(receipts, dict) or not isinstance(counts, dict):
        return unknown
    single, absent, multiple = (receipts.get(k, 0) for k in ("single", "absent", "multiple"))
    checked = counts.get("同鍵有紀錄", 0)
    if (any(type(n) is not int or n < 0 for n in (total, *receipts.values(), *counts.values()))
            or single + absent + multiple != total or sum(counts.values()) != total or checked > single
            or (docs is not None and (type(docs) is not int or not 0 <= docs <= total or bool(docs) != bool(total)))):
        return unknown
    if checked == total:
        return ""
    parts = [f"交接 {docs} 份文件共 {total} 組" if docs is not None else f"交接共 {total} 組"]
    if absent:
        parts.append(f"{absent} 組無逐筆紀錄（合讀另核）")
    if multiple:
        parts.append(f"{multiple} 組紀錄重複待核")
    if single > checked:
        parts.append(f"{single - checked} 組有紀錄，版本或限制待核")
    return "｜".join(parts)


def describe_day(day: date, *, out_dir: Path = OUT_DIR, now: datetime | None = None,
                 timeout_minutes: float | None = None) -> str | None:
    """那一天排程 drain 發生了什麼；兩份紀錄都沒有回 None（呼叫端決定那算不算問題）。
    `now`／`timeout_minutes` 只在講**今天**時給：紀錄停在 running、還在時限內＝還在跑；觸發不到幾分鐘＝還沒開跑。"""
    run_rec, run_problem = _load(record_path("run", day, out_dir))
    if run_problem:
        return f"**執行紀錄讀不到**（{run_problem}）"
    if run_rec is not None:
        status = run_rec.get("status")
        start = _hm(run_rec.get("started_at"))
        if status == "ok":
            from engine_b.todo_ledger import timed_close_note

            label = "跑完"
            stop = run_rec.get("stopped_why") or run_rec.get("stop_reported")
            if stop == "error":
                label = "**研究出錯，未完成**"
            elif note := timed_close_note(run_rec):
                label = note
            elif run_rec.get("round_left") or stop not in (None, "clear"):
                label = "已收尾，尚有未完"
            elif "round_left" in run_rec and run_rec["round_left"] is None:
                label = "已退出，結帳未確認"
            handoff = _question_handoff_text(run_rec.get("question_audit"))
            if label == "跑完" and handoff:
                label = "已收尾，逐題交接待核"
            text = f"{label} {start}–{_hm(run_rec.get('finished_at'))}"
            if run_rec.get("commits"):
                text += f"（{run_rec['commits']} 個 commit）"
            done = run_rec.get("done_line")
            # 收尾那一行只取「待你決定 N（本輪新 K）」：批次行就是短版最後那一行，同一件事只印一次
            text += (f"：{str(done).split('：', 1)[-1].split('｜', 1)[0].strip()}" if done
                     else "，**最後沒有「drain 完成」那一行**")
            text += _cost_words(run_rec.get("cost_usd"))
            if handoff and not (handoff == "逐題交接未核" and label == "已收尾，逐題交接待核"):
                text += f"｜{handoff}"
            if run_rec.get("round_left"):
                if stop == "early":
                    text += "｜自報時間不足，早於收工"
                blockage = run_rec.get("reported_blocker")
                if blockage in ("取件", "解析", "核對", "判讀", "寫入", "權限", "上限", "收尾"):
                    text += f"｜自報卡在{blockage}"
                activity = run_rec.get("activity") or {}
                if isinstance(activity, dict) and isinstance(activity.get("seconds"), dict):
                    seconds = activity["seconds"]
                    labels = {"web_search": "網搜", "waiting": "等待查核", "leads": "線索命令",
                              "research": "研究命令", "command": "其他命令", "overlap": "工具重疊"}
                    known = [(v, labels[k]) for k, v in seconds.items() if k in labels and
                             type(v) in (int, float) and 0 < v < 86400]
                    if known and activity.get("unmatched") == 0:
                        sec, label = max(known)
                        text += f"｜可核工具最久為{label} {sec/60:.1f} 分"
            if "supplements" in run_rec:
                text += supplement_summary(run_rec["supplements"])
            if warning := unfinished_file_warning(run_rec):
                text += f"；**{warning}**"
            parked = run_rec.get("parked")
            if isinstance(parked, Mapping) and parked.get("paths"):
                changed, tracked = list(parked.get("changed") or []), list(parked.get("tracked") or [])
                if changed:
                    text += f"；**上一個 session 停放的檔被改或被刪**（{len(changed)} 個，例 {changed[0]}）"
                if tracked:
                    by = str((parked.get("commits") or ["只 git add、還沒 commit"])[0])
                    text += (f"；停放的 {len(tracked)} 個新檔這段期間被收進 git（{by[:60]}）"
                             "——是你那邊的 session 收的就沒事")
                if not changed and not tracked:
                    text += f"；上一個 session 停放的 {len(parked['paths'])} 個新檔沒碰"
            return text
        if status == "skipped":
            return f"跳過（{start}）：{_skip_words(run_rec)}"
        if status == "running":
            since = _since_minutes(run_rec.get("started_at"), now)
            if since is not None and timeout_minutes is not None and since < timeout_minutes + LOCK_SLACK_MINUTES:
                return f"{start} 開跑、**還在跑**（跑完 APP 每日頁會更新；Discord 不再寄第二則）"
            return f"**沒收尾**（{start} 開跑後沒有結束紀錄——行程被終止或關機？）"
        reason = run_rec.get("reason")
        if reason in ("codex_error：error", "codex_error：turn.failed"):
            reason = _UNKNOWN_STREAM
        # 結束訊號不能抵銷前面的錯誤。逐題收據仍可獨立核對，不從最後一段回覆補判。
        if (status == "failed" and reason == _UNKNOWN_STREAM and run_rec.get("executor") == "codex"
                and run_rec.get("stream_issue") == "error" and not run_rec.get("guard_issue")
                and type(run_rec.get("exit")) is int and run_rec["exit"] == 0
                and type(run_rec.get("stream_turns")) is int and run_rec["stream_turns"] == 1):
            reason = "同時收到錯誤與結束訊號，原因未明，整輪未通過驗收"
        text = f"**{_FAILED_WORDS.get(str(status), status)}**（{start} 開跑）：{reason}"
        if status == "failed" and run_rec.get("supplements"):
            text += supplement_summary(run_rec["supplements"])
        if warning := unfinished_file_warning(run_rec):
            text += f"｜{warning}"
        return text
    trig, trig_problem = _load(record_path("trigger", day, out_dir))
    if trig_problem:
        return f"**觸發紀錄讀不到**（{trig_problem}）"
    if trig is None:
        return None
    if trig.get("status") == "not_triggered":
        return f"沒觸發：{trig.get('reason')}"
    if trig.get("status") == "triggered":
        since = _since_minutes(trig.get("at"), now)
        if since is not None and since < STARTUP_GRACE_MINUTES:
            return f"{_hm(trig.get('at'))} 觸發了、還沒開跑"
        name = trig.get("task_name") or "StockBotv2-Drain"
        return f"**觸發了但沒有執行紀錄**（Windows 工作沒起來？查：schtasks /Query /TN {name} /V /FO LIST）"
    return f"**觸發失敗**：{trig.get('reason')}"


#: 今天沒有紀錄時往回找「上一輪」最多幾天。
LOOKBACK_DAYS = 7
#: 試跑到期前幾天起，標題帶「試跑到 MM-DD」（平常不印：每天都一樣的字不印在人讀的那一面）。
TRIAL_NOTICE_DAYS = 7


def status_line(*, today: date, out_dir: Path = OUT_DIR, load: Callable[[], Mapping[str, Any]] | None = None,
                now: datetime | None = None) -> str | None:
    """短版頂端那一行（2026-12-10 讀②修正：短版改在 drain 收尾或照寄時刻才組，所以講的是**今天**這一輪——跑完幾點到幾點、
    還在跑、跳過、沒觸發；原本 06:15 組、講「昨天」，使用者把昨天的 06:15–08:39 讀成今天的）。今天還沒有任何紀錄才印上一輪，
    並寫出是哪一天。關閉時回 None（不印）。試跑到期後每天印「等你回顧」，直到 config 改掉——到期的提醒會自己出現。
    `now` 沒給＝現在（排程時區）；給了 `today` 卻是別天的 `now`（測試回放）也照樣算。"""
    from engine_b.routine_config import load_drain

    try:
        cfg = (load or load_drain)()
    except (OSError, ValueError) as exc:
        return f"排程 drain：**設定讀不到**（{type(exc).__name__}）"
    if not cfg.get("configured") or not cfg.get("enabled"):
        return None
    start, until = cfg["trial_from_date"], cfg["trial_until_date"]
    head = "排程 drain"
    if today > until:
        head += "：**試跑已到期，等你回顧（續、改或停）**"
    elif (until - today).days <= TRIAL_NOTICE_DAYS:
        head += f"（試跑到 {until:%m-%d}）"
    moment = now or datetime.now(_tz())
    timeout = cfg.get("timeout_minutes")
    text = describe_day(today, out_dir=out_dir, now=moment,
                        timeout_minutes=float(timeout) if isinstance(timeout, (int, float)) else None)
    if text is not None:
        return f"{head}｜今天 {text}"
    searched = 0
    for back in range(1, LOOKBACK_DAYS + 1):
        day = today - timedelta(days=back)
        if day < start:
            break
        searched += 1
        previous = describe_day(day, out_dir=out_dir)
        if previous is not None:
            return f"{head}｜今天還沒有紀錄｜上一輪（{day:%m-%d}）{previous}"
    if today < start:
        return f"{head}｜試跑還沒開始（{start:%m-%d} 起）"
    if not searched:
        return f"{head}｜試跑今天開始，今天還沒有紀錄"
    return f"{head}｜**今天和前 {searched} 天都沒有紀錄**（daily 沒跑到觸發那一步？）"


def supplement_summary(scans):
    """核同批收據，不推定已完成。開場或被新件占用的查詢不消耗補查批次。"""
    from engine_b import supplement_audit

    if not isinstance(scans, list) or not scans:
        return "｜做深前補查未盤點"
    if any(not isinstance(s, dict) or s.get("state") not in ("待新件", "可接手") for s in scans):
        return "｜補查派工未核"
    batches = [s for s in scans if isinstance(s, dict) and s.get("state") == "可接手"]
    if not batches:
        return "｜補查未派，先處理新件或等待"
    if len(batches) != 1:
        return "｜補查盤點重複，逐題未核"
    counts = [batches[0].get(k) for k in supplement_audit.COUNTS]
    if not all(type(n) is int and n >= 0 for n in counts) or sum(counts) > 12:
        return "｜補查派工未核"
    if note := supplement_audit.summary(batches[0]):
        return note
    detail = "｜補查列件（未計完成）早期 %d、轉述 %d、跨題 %d、歷史 %d" % tuple(counts)
    return detail + ("，逐題未核" if sum(counts) else "")


def _round_done(day: date, out_dir: Path) -> bool:
    """那一天排程那一輪跑完了沒：跑完（ok）而且沒有沒清完的格。9E.1 之前的舊紀錄沒記沒清完的，ok 就算跑完（不追溯叫人）。"""
    rec, _problem = _load(record_path("run", day, out_dir))
    if not rec or rec.get("status") != "ok":
        return False
    left = rec.get("round_left")
    if rec.get("stopped_why") or rec.get("stop_reported") not in (None, "clear"):
        return False
    return not left if isinstance(left, list) else "round_left" not in rec


def round_inputs(*, today: date, now: datetime | None = None, out_dir: Path = OUT_DIR,
                 load: Callable[[], Mapping[str, Any]] | None = None) -> dict[str, Any]:
    """「下一步貼」要的輪次狀態（短版 ⑤ 與開場提示同一份，L16；Phase 9E Step 9E.1）：最近一輪的收尾紀錄、今天排程
    沒跑的原因（跳過、沒觸發、照寄時刻過了還沒有紀錄）、排程那一輪連兩天沒跑完。排程 drain 關閉時後兩樣不判。"""
    from engine_b import todo_ledger as tl
    from engine_b.routine_config import load_drain

    record, problem = tl.latest_round(today=today, out_dir=out_dir)
    out: dict[str, Any] = {"record": record, "record_problem": problem, "missed_today": None, "missed_two_days": False}
    try:
        cfg = (load or load_drain)()
    except (OSError, ValueError):
        return out
    if not cfg.get("configured") or not cfg.get("enabled") or today < cfg["trial_from_date"]:
        return out
    tomorrow = today + timedelta(days=1)
    if tomorrow <= cfg["trial_until_date"]:
        out["next_run"] = f"{tomorrow:%m/%d} Daily 後"
    moment = (now or datetime.now(_tz())).astimezone(_tz())
    run_rec, _ = _load(record_path("run", today, out_dir))
    trig, _ = _load(record_path("trigger", today, out_dir))
    deadline = cfg.get("brief_deadline")
    past_deadline = bool(deadline) and (moment.hour, moment.minute) >= (int(deadline[0]), int(deadline[1]))
    if (run_rec or {}).get("status") == "skipped" or (run_rec is None and (trig or {}).get("status") == "not_triggered"):
        out["missed_today"] = describe_day(today, out_dir=out_dir, now=moment)
    elif run_rec is None and trig is None and past_deadline:
        out["missed_today"] = "照寄時刻過了，今天還沒有排程 drain 的紀錄（daily 沒跑到觸發那一步？）"
    started_today = run_rec is not None and run_rec.get("status") != "running"
    days = [today, today - timedelta(days=1)] if (started_today or past_deadline) else \
        [today - timedelta(days=1), today - timedelta(days=2)]
    days = [d for d in days if d >= cfg["trial_from_date"]]
    out["missed_two_days"] = len(days) == 2 and not any(_round_done(d, out_dir) for d in days)
    return out


def timing_report(day: date, *, out_dir: Path = OUT_DIR) -> str:
    """只從當日收據讀計時。資料缺段時保留未知，不拿舊的總秒數倒推細項。"""
    import math

    run, error = _load(record_path("run", day, out_dir))
    if not run or run.get("date") != day.isoformat():
        raise ValueError(error or "無同日研究收據")
    a = run.get("activity") or {}
    seconds = a.get("seconds") or {}
    gaps = a.get("gap_seconds")

    def nonnegative(n):
        return type(n) in (int, float) and math.isfinite(n) and n >= 0

    def matches(parts, total):
        return (isinstance(parts, dict) and all(nonnegative(n) for n in (*parts.values(), total))
                and abs(sum(parts.values()) - total) <= .001 * (len(parts) + 1))

    if run.get("stream_issue") or a.get("unmatched") != 0 or not matches(seconds, a.get("elapsed")):
        raise ValueError("工具計時缺漏或總秒數不符")
    untracked = seconds.get("unattributed", 0)
    lines = [f"{day}  工具計時涵蓋 {a['elapsed']:.1f} 秒，未見內層工具 {untracked:.1f} 秒"]
    if gaps is None:
        return lines[0] + "。舊收據無分段，無法追溯。"
    if a.get("outer_unmatched") != 0 or not matches(gaps, untracked):
        raise ValueError("外層事件缺漏或秒數不符，不能細分")
    labels = {"startup": "進入回合前", "shutdown": "回合結束後", "exec": "執行器內",
              "other_tool": "其他外層工具內", "outer_overlap": "外層重疊", "between": "回合內事件間隔"}
    lines.extend(f"  {labels[key]} {n:.1f} 秒" for key, n in sorted(gaps.items()))
    if a.get("completion_only"):
        lines.append(f"另有 {a['completion_only']} 次外層工具只見完成，耗時無法從上述區間拆出")
    windows = a["between_events"]
    if not matches({k: r["seconds"] for k, r in windows.items()}, gaps.get("between", 0)):
        raise ValueError("事件間隔明細不符")
    operations = a["operations"]
    for row in (*windows.values(), *operations.values()):
        if (type(row["count"]) is not int or row["count"] <= 0 or not nonnegative(row["seconds"])
                or not nonnegative(row.get("max", 0)) or row.get("max", 0) > row["seconds"]):
            raise ValueError("計時明細異常")
    for row in operations.values():
        if any(type(row[k]) is not int or not 0 <= row[k] <= row["count"]
               for k in ("failed", "repeat_after_failure")):
            raise ValueError("工具次數不符")
    if "searches" in run and operations.get("web_search", {}).get("count", 0) != run["searches"]:
        raise ValueError("網搜次數不符")
    commands = sum(r["count"] for k, r in operations.items()
                   if k not in ("web_search", "file_change", "collab_tool_call"))
    if "commands" in run and commands != len(run["commands"]):
        raise ValueError("命令次數不符")
    if sum(r["seconds"] for r in operations.values()) + .001 * (len(operations) + 2) < a["elapsed"] - untracked:
        raise ValueError("工具明細不足")
    lines.append("間隔累計最長的五組，僅表示相鄰事件，無法區分模型生成與服務等待")
    for name, row in sorted(windows.items(), key=lambda kv: -kv[1]["seconds"])[:5]:
        lines.append(f"  {name}  {row['count']} 次，共 {row['seconds']:.1f} 秒，最長 {row['max']:.1f} 秒")
    lines.append("工具各自經過時間，平行時重疊，不能加總。重試只計失敗後完全相同的命令")
    for name, row in sorted(operations.items(), key=lambda kv: -kv[1]["seconds"]):
        lines.append(f"  {name}  {row['seconds']:.1f} 秒，{row['count']} 次，"
                     f"失敗 {row['failed']}，重試 {row['repeat_after_failure']}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("trigger", help="daily ⑰b：符合條件就 schtasks /Run（不符合也寫理由）")
    sub.add_parser("run", help="Windows 工作的入口：guard → 取鎖 → 選定執行器 → 放鎖、寫紀錄")
    status = sub.add_parser("status", help="印心跳短版那一行（唯讀）")
    status.add_argument("--timing", type=date.fromisoformat, help="指定研究日期，只讀當日工具與間隔計時")
    args = parser.parse_args(argv)
    if args.command in ("trigger", "run"):
        from engine_b.writer_lock import require_primary
        require_primary()
    if args.command == "trigger":
        record = trigger()
        print(json.dumps(record, ensure_ascii=False))
        return 1 if record["status"] == "failed" else 0
    if args.command == "run":
        from crons.brief_send import after_drain

        record = run(send_brief=after_drain)
        return 0 if record["status"] in ("ok", "skipped") else 1
    if args.timing:
        try:
            print(timing_report(args.timing))
        except (ValueError, KeyError, TypeError, AttributeError, OverflowError):
            print("指定日研究計時未核，請核對當日收據與事件完整性")
            return 1
        return 0
    print(status_line(today=datetime.now(_tz()).date()) or "排程 drain：關閉")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

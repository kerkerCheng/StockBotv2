"""phase_status_hint.py — SessionStart hook：開 session 就說現在該 /phase-run 還是 /phase-plan。

只讀兩份 tracked 文件：`docs/plans/README.md` 的「Phase ↔ plan」對照表，與 active plan 的 §0.5 進度表。
不寫入、不連外；任何解析失敗都安靜跳過（不能讓 session 開不起來）。
雙通道輸出同 `pending_leads_digest.py`：systemMessage 給終端、additionalContext 進 agent context。
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
PLANS_README = ROOT / "docs" / "plans" / "README.md"

_ROW = re.compile(r"^\|\s*(?P<phase>[^|]+?)\s*\|\s*(?P<plan>[^|]+?)\s*\|\s*(?P<status>[^|]+?)\s*\|\s*$")
_LINK = re.compile(r"\]\(([^)]+)\)")
_STEP = re.compile(r"^\|\s*(?P<step>[^|]+?)\s*\|\s*(?P<what>[^|]+?)\s*\|\s*(?P<state>[^|]+?)\s*\|(?:\s*(?P<who>[^|]*?)\s*\|)?")
#: 狀態格裡「續工指標」之後那一段就是下一個 session 該做的事（2026-10-07：hook 原本只印定義欄，
#: 7.1 定義寫的「InP 磊晶層說明（排第一件）」已做完，新 session 會照著做一件做過的事）。
_RESUME = "續工指標"
_RESUME_MAX = 400
#: 狀態欄以封閉字彙開頭、後面常接括號註記（「active（2026-10-01；…）」）。
#: ⚠ 2026-10-01 事發：原本比對 `== "active"`，Phase 4 那一列帶了註記就被當成「沒有 active plan」，
#: hook 叫人去寫 Phase 5 的 plan——執行者照做就會停在一份其實在跑的 plan 前面。
_ACTIVE_STATUS = re.compile(r"^active(?![A-Za-z_])")


def _is_active(status: str) -> bool:
    return bool(_ACTIVE_STATUS.match(status.strip()))


def _phase_rows(text: str) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    in_table = False
    for line in text.splitlines():
        if line.startswith("| Phase |") and "plan 檔" in line:
            in_table = True
            continue
        if in_table:
            if not line.startswith("|"):
                break
            m = _ROW.match(line)
            if not m or set(m.group("phase")) <= {"-"}:
                continue
            link = _LINK.search(m.group("plan"))
            rows.append({
                "phase": m.group("phase").strip(),
                "plan": link.group(1) if link else "",
                "status": m.group("status").strip(),
            })
    return rows


def _resume_pointer(state: str) -> str | None:
    i = state.find(_RESUME)
    if i < 0:
        return None
    text = state[i + len(_RESUME):].lstrip("*：: ")
    text = text.split("〔")[0].strip()
    return (text[:_RESUME_MAX] + "…") if len(text) > _RESUME_MAX else (text or None)


def _next_step(plan_path: Path) -> dict[str, str] | None:
    try:
        text = plan_path.read_text(encoding="utf-8")
    except OSError:
        return None
    seen_header = False
    for line in text.splitlines():
        if line.startswith("| Step |"):
            seen_header = True
            continue
        if seen_header:
            if not line.startswith("|"):
                break
            m = _STEP.match(line)
            if not m or set(m.group("step")) <= {"-"}:
                continue
            # 狀態格以 ✅ 開頭才算做完（2026-12-10：9C.7「◐ …核完才 ✅…」被當成做完，提示印「進度表讀不到」）
            if not m.group("state").lstrip("* ").startswith("✅"):
                return {"step": m.group("step"), "what": m.group("what"), "state": m.group("state"),
                        "who": m.group("who") or ""}
    return None


def _step_text(step: dict[str, str] | None) -> str:
    if not step:
        return "（進度表讀不到，看 git log）"
    pointer = _resume_pointer(step["state"])
    return f"{step['step']}（續工：{pointer}）" if pointer else f"{step['step']}（{step['what']}）"


def _model_text(step: dict[str, str] | None, note: str) -> str:
    # 進度表的「執行者」欄優先：研究 Step 是強模型，便宜模型跑 /phase-run 做到這裡會停下交回——建議便宜等於白跑一趟。
    if step and "強模型" in step.get("who", ""):
        return "強模型（這個 Step 的執行者欄；便宜模型做到這裡會停下交回）"
    return f"便宜（對照表註記優先{'：' + note if note else ''}）"


def active_step_text() -> str | None:
    """active plan 的下一個 Step（含建議模型）；沒有唯一 active plan 或讀不到回 None。短版「下一步貼」也用它。"""
    rows = _phase_rows(PLANS_README.read_text(encoding="utf-8"))
    active = [r for r in rows if _is_active(r["status"])]
    if len(active) != 1:
        return None
    step = _next_step(ROOT / "docs" / "plans" / active[0]["plan"]) if active[0]["plan"] else None
    if not step:
        return None
    note = active[0]["status"].strip()[len("active"):].strip()
    return f"{step['step']}（建議模型：{_model_text(step, note).split('（')[0]}）"


#: 開場時當場算待做清單的時限（秒）：2026-12-10 實量一次約 11 秒；超過就用今天快照的計數、照實說（hook 不能卡住 session）。
LIVE_LEDGER_SECONDS = 20


def _snapshot_values() -> dict[str, Any] | None:
    """今天 daily 快照的值（`todo.*` 與 ③ 的三個數）；沒有今天的快照回 None。"""
    from datetime import date

    path = ROOT / "library" / "private" / "heartbeat" / "snapshots" / f"{date.today().isoformat()}.json"
    try:
        values = json.loads(path.read_text(encoding="utf-8")).get("values") or {}
    except (OSError, ValueError):
        return None
    return values or None


def _yours_now(now: Any) -> dict[str, Any]:
    """「剩你的」三個數當場讀（和心跳 `pq2`／`candidates` 兩段同一組函式：待辦池＋已物化的候選板＋看了沒買的帳）。
    12-10 smoke：計數當場算、這三個讀早上的快照，同一句話裡兩個時刻（可開待你選 3 vs 心跳當場 4）。"""
    from crons.heartbeat import open_choice_rows
    from engine_b import todo as todo_mod
    from portfolio.looked_log import today_local

    pool = todo_mod.load()
    undecided, _problem = open_choice_rows(None, today=today_local(now))
    return {"decide": len(todo_mod.actionable_items(pool)), "choose": None if undecided is None else len(undecided),
            "docs": len(todo_mod.document_requests(pool))}


def _live() -> tuple[Any, dict[str, Any] | None]:
    """當場算一次待做清單（`crons.heartbeat.collect_ledger`）與「剩你的」三個數；超過 `LIVE_LEDGER_SECONDS`
    或組不出來的那一樣回 None（兩樣各自降級）。"""
    import threading
    from datetime import datetime, timezone

    box: dict[str, Any] = {}

    def work() -> None:
        now = datetime.now(timezone.utc)
        try:
            from crons.heartbeat import collect_ledger

            box["ledger"] = collect_ledger(now=now, state_dir=None)
        except Exception:  # noqa: BLE001 — 算不出＝None，呼叫端改用快照並寫明
            box["ledger"] = None
        try:
            box["yours"] = _yours_now(now)
        except Exception:  # noqa: BLE001 — 讀不到＝None，呼叫端改用快照並寫明
            box["yours"] = None

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    thread.join(LIVE_LEDGER_SECONDS)
    return box.get("ledger"), box.get("yours")


def _paste_text(step_text: str | None = None) -> str:
    """「研究面」：與短版 ⑤ 第一行同一個判斷（`engine_b.todo_ledger.next_prompt`＋`scheduled_drain.round_inputs`；
    Phase 9E Step 9E.1）——讀最近一輪的收尾紀錄＋當場算的現值；現值算不出用今天快照的計數並寫明。紀錄讀不到照實說，不退回印舊句。"""
    from datetime import datetime

    sys.path.insert(0, str(ROOT))
    from crons import scheduled_drain as sd
    from engine_b.todo_ledger import next_prompt

    values = _snapshot_values()
    ledger, yours = _live()
    source = ""
    counts: Any = ledger
    if ledger is None:
        snap = {k: v for k, v in (values or {}).items() if str(k).startswith("todo.")}
        counts = snap or None
        source = "（現值算不出，用今天 daily 的計數）" if snap else "（現值與今天的快照都讀不到）"
    if yours is None and values is not None:
        yours = {"decide": values.get("pq2.actionable"), "choose": values.get("candidate.open_undecided"),
                 "docs": values.get("pq2.source_trace_review")}
        if ledger is not None:
            source = "（剩你的那幾個數當場讀不到，用今天 daily 的）"
    moment = datetime.now(sd._tz())
    inputs = sd.round_inputs(today=moment.date(), now=moment)
    return next_prompt(
        counts, record=inputs["record"], record_problem=inputs["record_problem"], yours=yours,
        missed_today=inputs["missed_today"], missed_two_days=inputs["missed_two_days"],
        next_run=inputs.get("next_run")) + source


def main() -> int:
    try:
        rows = _phase_rows(PLANS_README.read_text(encoding="utf-8"))
    except OSError:
        return 0
    if not rows:
        return 0
    active = [r for r in rows if _is_active(r["status"])]
    # 研究面那一句（Phase 9E Step 9E.1）：與 Phase 那一段分開——續工貼 /phase-run 是開發，研究面是一輪到哪、剩你的
    try:
        research = _paste_text()
    except Exception as exc:  # noqa: BLE001 — 判斷不出來照實說，不退回印舊句
        research = f"研究面：組不出來（{type(exc).__name__}）"
    if len(active) == 1:
        plan = active[0]
        step = _next_step(ROOT / "docs" / "plans" / plan["plan"]) if plan["plan"] else None
        # 狀態欄的註記照抄（例：Phase 4「執行者全程強模型」）——「建議模型：便宜」是對照表的預設分工，註記優先。
        note = plan["status"].strip()[len("active"):].strip()
        msg = (
            f"🧭 Phase {plan['phase']} 執行中｜下一個 Step：{_step_text(step)}"
            f"｜建議模型：{_model_text(step, note)}｜續工貼 /phase-run\n{research}"
        )
    elif len(active) > 1:
        msg = "🧭 對照表有兩份以上 active plan——先修 docs/plans/README.md 再開工"
    else:
        pending = [r for r in rows if "尚無" in r["plan"] or r["status"] in {"—", ""}]
        if pending:
            msg = f"🧭 沒有 active plan｜Phase {pending[0]['phase']} 待寫 plan｜建議模型：fable｜貼 /phase-plan"
        else:
            msg = "🧭 所有 Phase 都有 plan 且無 active——看 docs/ROADMAP.md 決定下一步"
    if len(active) != 1:
        msg += f"\n{research}"
    print(json.dumps({
        "systemMessage": msg,
        "hookSpecificOutput": {
            "hookEventName": "SessionStart",
            "additionalContext": "【Phase 狀態——請在第一則回覆開頭轉述】" + msg,
        },
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:  # noqa: BLE001 — hook 絕不能讓 session 開不起來
        sys.exit(0)

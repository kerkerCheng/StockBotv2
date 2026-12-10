"""把 `config/daily_routine.json` 的 `drain` 註冊成 Windows 工作（排程 drain，B 試跑，2026-12-06）。

這個工作**沒有自己的時間觸發**：只由 daily 的 ⑰b（12-10 前是 ⑳；`python -m crons.scheduled_drain trigger`）以 `schtasks /Run` 啟動。
範本照 daily（`scripts/register_daily_task.py`）：`InteractiveToken`（只在使用者已登入時執行）、`IgnoreNew`（同時只跑一份）、
入口是 Python；差在三處——①沒有 Triggers；②`StartWhenAvailable=false`（沒有時間觸發，寫明以免誤會成「錯過就補跑」）；
③入口用 **pythonw.exe**：一輪要跑好幾個小時，主控台視窗被誤關＝整輪被殺（子行程一律 CREATE_NO_WINDOW）。
時限來自 config `drain.execution_time_limit_minutes`（claude 行程自己的時限是 `timeout_minutes`，這一層是保險）。
2026-12-10 起同一支也註冊**照寄**的工作 `drain.brief_deadline_task_name`（每天 `drain.brief_deadline_local` 一次，
`crons/brief_send.py deadline`：短版跟著 drain 走，drain 沒在那之前收尾就照寄）；`--apply`／`--disable` 兩個一起。

用法：
    python scripts/register_drain_task.py            # dry-run：印 XML 與和現行註冊值的差異
    python scripts/register_drain_task.py --apply    # 註冊／更新，讀回比對
    python scripts/register_drain_task.py --disable  # 停用工作（回滾的一半；config 的 drain.enabled 另外改 false）
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from engine_b.routine_config import load_drain  # noqa: E402
from scripts.register_daily_task import current_user  # noqa: E402

ENTRYPOINT = r"crons\scheduled_drain.py run"
_NS = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}

_TEMPLATE = """<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.3" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>StockBotv2 scheduled drain (trial): no trigger of its own; started only by StockBotv2-Daily's last step. Runs crons\\scheduled_drain.py run (writer_guard, own lock identity, claude -p in auto permission mode). Settings come from config/daily_routine.json "drain"; change them there and re-run scripts/register_drain_task.py --apply.</Description>
    <URI>\\{task_name}</URI>
  </RegistrationInfo>
  <Principals>
    <Principal id="Author">
      <UserId>{user}</UserId>
      <LogonType>InteractiveToken</LogonType>
    </Principal>
  </Principals>
  <Settings>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <ExecutionTimeLimit>PT{limit}M</ExecutionTimeLimit>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <StartWhenAvailable>false</StartWhenAvailable>
    <IdleSettings>
      <Duration>PT10M</Duration>
      <WaitTimeout>PT1H</WaitTimeout>
      <StopOnIdleEnd>true</StopOnIdleEnd>
      <RestartOnIdle>false</RestartOnIdle>
    </IdleSettings>
    <UseUnifiedSchedulingEngine>true</UseUnifiedSchedulingEngine>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{pythonw}</Command>
      <Arguments>{arguments}</Arguments>
      <WorkingDirectory>{repo}</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"""


def pythonw(repo: Path = ROOT) -> Path:
    return repo / ".venv" / "Scripts" / "pythonw.exe"


#: 照寄的工作（2026-12-10，Phase 9C Step 9C.5 讀②修正；使用者選「07:30 前」）：每天 `drain.brief_deadline_local` 跑一次，
#: 短版還沒寄就照寄（`crons/brief_send.py deadline`）。範本照 daily 的時間觸發，差在三處：①pythonw（不閃主控台視窗）；
#: ②`StartWhenAvailable=false`——錯過就不補跑：開機晚了那天 daily 會補跑、由它的 ⑲（或它觸發的 drain 收尾）寄，
#: 這時照寄先搶到「一天一次」，寄出去的會是 daily 還沒跑完的半份；③時限 20 分鐘（重組心跳 8＋物化 2＋寄 3，留餘裕）。
DEADLINE_ENTRYPOINT = r"crons\brief_send.py deadline"
DEADLINE_LIMIT_MINUTES = 20

_DEADLINE_TEMPLATE = """<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.3" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>StockBotv2 brief deadline: sends today's Discord short brief once if the scheduled drain has not sent it yet (crons\\brief_send.py deadline). Time comes from config/daily_routine.json drain.brief_deadline_local; change it there and re-run scripts/register_drain_task.py --apply.</Description>
    <URI>\\{task_name}</URI>
  </RegistrationInfo>
  <Principals>
    <Principal id="Author">
      <UserId>{user}</UserId>
      <LogonType>InteractiveToken</LogonType>
    </Principal>
  </Principals>
  <Settings>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <ExecutionTimeLimit>PT{limit}M</ExecutionTimeLimit>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <StartWhenAvailable>false</StartWhenAvailable>
    <IdleSettings>
      <Duration>PT10M</Duration>
      <WaitTimeout>PT1H</WaitTimeout>
      <StopOnIdleEnd>true</StopOnIdleEnd>
      <RestartOnIdle>false</RestartOnIdle>
    </IdleSettings>
    <UseUnifiedSchedulingEngine>true</UseUnifiedSchedulingEngine>
  </Settings>
  <Triggers>
    <CalendarTrigger>
      <StartBoundary>{start_boundary}</StartBoundary>
      <ScheduleByDay>
        <DaysInterval>1</DaysInterval>
      </ScheduleByDay>
    </CalendarTrigger>
  </Triggers>
  <Actions Context="Author">
    <Exec>
      <Command>{pythonw}</Command>
      <Arguments>{arguments}</Arguments>
      <WorkingDirectory>{repo}</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"""


def next_deadline_boundary(cfg: dict, *, now=None) -> str:
    """下一次照寄的時刻（時區跟 daily 的 `schedule.timezone`）；已過今天的時刻就從明天起（同 daily 的理由）。"""
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo

    from engine_b.routine_config import load_schedule

    tz = ZoneInfo(str(load_schedule()["timezone"]))
    moment = (now or datetime.now(tz)).astimezone(tz)
    hour, minute = cfg["brief_deadline"]
    fire = moment.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if fire <= moment:
        fire += timedelta(days=1)
    return fire.isoformat(timespec="seconds")


def build_deadline_xml(cfg: dict, *, repo: Path = ROOT, user: str | None = None, now=None) -> str:
    return _DEADLINE_TEMPLATE.format(
        task_name=escape(str(cfg["brief_deadline_task_name"])),
        user=escape(user or current_user()),
        limit=DEADLINE_LIMIT_MINUTES,
        start_boundary=next_deadline_boundary(cfg, now=now),
        pythonw=escape(str(pythonw(repo))),
        arguments=escape(DEADLINE_ENTRYPOINT),
        repo=escape(str(repo)),
    )


def expected_deadline_fields(cfg: dict, *, repo: Path = ROOT) -> dict:
    hour, minute = cfg["brief_deadline"]
    return {"command": str(pythonw(repo)), "arguments": DEADLINE_ENTRYPOINT,
            "execution_time_limit_minutes": DEADLINE_LIMIT_MINUTES, "triggers": 1, "start_time": f"{hour:02d}:{minute:02d}",
            "enabled": True, "logon_type": "InteractiveToken"}


def build_task_xml(cfg: dict, *, repo: Path = ROOT, user: str | None = None) -> str:
    return _TEMPLATE.format(
        task_name=escape(str(cfg["task_name"])),
        user=escape(user or current_user()),
        limit=int(cfg["execution_time_limit_minutes"]),
        pythonw=escape(str(pythonw(repo))),
        arguments=escape(ENTRYPOINT),
        repo=escape(str(repo)),
    )


def expected_fields(cfg: dict, *, repo: Path = ROOT) -> dict:
    return {"command": str(pythonw(repo)), "arguments": ENTRYPOINT,
            "execution_time_limit_minutes": int(cfg["execution_time_limit_minutes"]), "triggers": 0,
            "enabled": True, "logon_type": "InteractiveToken"}


def parse_task_xml(text: str) -> dict:
    """讀回註冊值。時限比分鐘數：Windows 會把 `PT330M` 正規化成 `PT5H30M`（2026-12-06 第一次 --apply 就撞到）。"""
    from crons.daily_task import _duration_minutes

    root = ET.fromstring(re.sub(r"^\s*<\?xml[^>]*\?>", "", text.strip()))

    def find(path: str) -> str | None:
        node = root.find(path, _NS)
        return node.text.strip() if node is not None and node.text else None

    triggers = root.find("t:Triggers", _NS)
    enabled = find("t:Settings/t:Enabled")
    boundary = find("t:Triggers/t:CalendarTrigger/t:StartBoundary")
    return {"command": find("t:Actions/t:Exec/t:Command"), "arguments": find("t:Actions/t:Exec/t:Arguments"),
            "execution_time_limit_minutes": _duration_minutes(find("t:Settings/t:ExecutionTimeLimit")),
            "triggers": 0 if triggers is None else len(list(triggers)),
            # 照寄那個工作比「每天幾點」：StartBoundary 的日期會跟著註冊那天變，只比時刻
            "start_time": boundary[11:16] if boundary and len(boundary) >= 16 else None,
            "enabled": enabled is None or enabled.lower() == "true",
            "logon_type": find("t:Principals/t:Principal/t:LogonType")}


def _schtasks(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["schtasks", *args], capture_output=True, text=True, encoding="mbcs", errors="replace",
                          shell=False)


def query_actual(task_name: str) -> dict | None:
    from crons.daily_task import _query_task_xml

    text = _query_task_xml(task_name)
    return parse_task_xml(text) if text else None


def diff_fields(expected: dict, actual: dict | None) -> list[str]:
    if actual is None:
        return ["（尚未註冊）"]
    return [f"{k}: {actual.get(k)!r} → {v!r}" for k, v in expected.items() if actual.get(k) != v]


def tasks(cfg: dict) -> list[tuple[str, str, dict]]:
    """要註冊的工作：(名字, XML, 讀回要一致的欄)——drain 本身與照寄（2026-12-10 起兩個一起註冊、一起停用）。"""
    return [(str(cfg["task_name"]), build_task_xml(cfg), expected_fields(cfg)),
            (str(cfg["brief_deadline_task_name"]), build_deadline_xml(cfg), expected_deadline_fields(cfg))]


def apply(cfg: dict) -> int:
    if not pythonw().is_file():
        print(f"找不到 {pythonw()}——venv 不完整，不註冊", file=sys.stderr)
        return 1
    code = 0
    for name, xml, expected in tasks(cfg):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "task.xml"
            path.write_text(xml, encoding="utf-16")
            completed = _schtasks("/Create", "/TN", name, "/XML", str(path), "/F")
        print((completed.stdout or completed.stderr or "").strip())
        if completed.returncode != 0:
            print(f"{name} 註冊失敗（exit {completed.returncode}）", file=sys.stderr)
            code = 1
            continue
        remaining = diff_fields(expected, query_actual(name))
        if remaining:
            print(f"⚠ {name} 註冊後讀回的值與 config 不一致：" + "；".join(remaining), file=sys.stderr)
            code = 1
            continue
        print(f"✓ {name} 與 config 一致：{expected}")
    return code


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true", help="註冊／更新工作並讀回比對")
    mode.add_argument("--disable", action="store_true", help="停用工作（回滾）")
    args = parser.parse_args(argv)
    cfg = load_drain()
    if not cfg.get("configured"):
        print("config 沒有 drain 區塊——沒有東西可註冊", file=sys.stderr)
        return 1
    if args.disable:
        # 兩個一起停：drain 停了，照寄留著也只是每天空跑一次（daily ⑲ 會當場寄）——但回滾就回乾淨
        code = 0
        for name, _xml, _expected in tasks(cfg):
            done = _schtasks("/Change", "/TN", name, "/DISABLE")
            print((done.stdout or done.stderr or "").strip())
            code = code or (0 if done.returncode == 0 else 1)
        return code
    if args.apply:
        return apply(cfg)
    for name, xml, expected in tasks(cfg):
        print(xml)
        diffs = diff_fields(expected, query_actual(name))
        print(f"{name} 與現行註冊值的差異：" + ("無" if not diffs else "；".join(diffs)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

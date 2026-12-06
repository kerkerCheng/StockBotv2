"""把 `config/daily_routine.json` 的 `drain` 註冊成 Windows 工作（排程 drain，B 試跑，2026-12-06）。

這個工作**沒有自己的時間觸發**：只由 daily 的 ⑳（`python -m crons.scheduled_drain trigger`）以 `schtasks /Run` 啟動。
範本照 daily（`scripts/register_daily_task.py`）：`InteractiveToken`（只在使用者已登入時執行）、`IgnoreNew`（同時只跑一份）、
入口是 Python；差在三處——①沒有 Triggers；②`StartWhenAvailable=false`（沒有時間觸發，寫明以免誤會成「錯過就補跑」）；
③入口用 **pythonw.exe**：一輪要跑好幾個小時，主控台視窗被誤關＝整輪被殺（子行程一律 CREATE_NO_WINDOW）。
時限來自 config `drain.execution_time_limit_minutes`（claude 行程自己的時限是 `timeout_minutes`，這一層是保險）。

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
    return {"command": find("t:Actions/t:Exec/t:Command"), "arguments": find("t:Actions/t:Exec/t:Arguments"),
            "execution_time_limit_minutes": _duration_minutes(find("t:Settings/t:ExecutionTimeLimit")),
            "triggers": 0 if triggers is None else len(list(triggers)),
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


def apply(cfg: dict) -> int:
    if not pythonw().is_file():
        print(f"找不到 {pythonw()}——venv 不完整，不註冊", file=sys.stderr)
        return 1
    xml = build_task_xml(cfg)
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "task.xml"
        path.write_text(xml, encoding="utf-16")
        completed = _schtasks("/Create", "/TN", str(cfg["task_name"]), "/XML", str(path), "/F")
    print((completed.stdout or completed.stderr or "").strip())
    if completed.returncode != 0:
        print(f"註冊失敗（exit {completed.returncode}）", file=sys.stderr)
        return 1
    remaining = diff_fields(expected_fields(cfg), query_actual(str(cfg["task_name"])))
    if remaining:
        print("⚠ 註冊後讀回的值與 config 不一致：" + "；".join(remaining), file=sys.stderr)
        return 1
    print(f"✓ {cfg['task_name']} 與 config 一致：{expected_fields(cfg)}")
    return 0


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
        done = _schtasks("/Change", "/TN", str(cfg["task_name"]), "/DISABLE")
        print((done.stdout or done.stderr or "").strip())
        return 0 if done.returncode == 0 else 1
    if args.apply:
        return apply(cfg)
    print(build_task_xml(cfg))
    diffs = diff_fields(expected_fields(cfg), query_actual(str(cfg["task_name"])))
    print("與現行註冊值的差異：" + ("無" if not diffs else "；".join(diffs)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

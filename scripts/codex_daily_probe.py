"""互動限定的 Daily 合成探針。沒有真實輸入、apply 或排程入口。

python -m scripts.codex_daily_probe            # 只查登入
python -m scripts.codex_daily_probe --live     # 另花一次訂閱用量，永不放行正式資料
"""
from __future__ import annotations

import argparse
import json
import subprocess

from crons import daily_executor
from engine_b.routine_config import LLM_STEP_TASKS


def check(task: str, live: bool) -> dict:
    try:
        invocation = daily_executor.prepare({"executor": "codex"}, task)
        if not isinstance(invocation, daily_executor.CodexInvocation):
            raise ValueError("只允許 Codex 合成題")
        result = invocation.sample(live=live)
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as exc:
        result = {"task": task, "error": type(exc).__name__}
    result.update(task=task, daily_allowed=False, capabilities="unverified")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--live", action="store_true", help="使用訂閱跑合成題，預設只跑預篩")
    parser.add_argument("--task", choices=(*LLM_STEP_TASKS, "all"), default="prescreen")
    args = parser.parse_args()
    tasks = LLM_STEP_TASKS if args.task == "all" else (args.task,)
    if not args.live:
        tasks = tasks[:1]
    for task in tasks:
        result = check(task, args.live)
        print(json.dumps(result), flush=True)
        if "error" in result or result.get("exit") or (args.live and not result.get("json_match")):
            return 1
    return 2 if args.live else 0


if __name__ == "__main__":
    raise SystemExit(main())

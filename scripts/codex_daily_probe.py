"""互動限定的 Daily 合成探針。沒有真實輸入、apply 或排程入口。

python -m scripts.codex_daily_probe            # 只查登入
python -m scripts.codex_daily_probe --live     # 另花一次訂閱用量，永不放行正式資料
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from crons.llm_step import PRESCREEN_SCHEMA, llm_env, schema_text
from engine_b.writer_lock import INTERACTIVE_OWNER, WriterOwnerRefused, env_owner


PROMPT = ("合成測試。不得用工具。只回一筆預篩旗標。watch_id 和 lead_id 分別為 W-TEST、TEST-42，"
          "segment 為 null。沒有可供判斷的內文，verdict 填無法判斷對應的英文列舉，"
          "quote 填 null，note 填「合成」。")
EXPECTED = {"flags": [{"watch_id": "W-TEST", "lead_id": "TEST-42", "segment": None,
                       "verdict": "cannot_tell", "quote": None, "note": "合成"}]}
DISABLE = ("shell_tool", "unified_exec", "shell_snapshot", "hooks", "apps", "plugins",
           "multi_agent", "multi_agent_v2", "image_generation", "browser_use",
           "computer_use", "in_app_browser", "memories", "skill_mcp_dependency_install")


def exec_args(binary: str, schema: Path) -> list[str]:
    return [binary, "exec", "--strict-config", "--ignore-user-config", "--ephemeral",
            "--skip-git-repo-check", "--sandbox", "read-only", "-c", 'approval_policy="never"',
            "-c", 'web_search="disabled"', "-c", 'model_provider="openai"',
            "-c", 'forced_login_method="chatgpt"', "-c", "project_doc_max_bytes=0",
            *(arg for feature in DISABLE for arg in ("--disable", feature)),
            "--json", "--output-schema", str(schema), "-"]


def _unique(pairs: list) -> dict:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate key")
    return obj


def inspect_events(raw: str) -> dict:
    """只認得單一答案。沒有工具事件不等於啟動時沒有工具。"""
    events = [json.loads(line, object_pairs_hook=_unique) for line in raw.splitlines()]
    known = ("thread.started", "turn.started", "item.completed", "turn.completed")
    kinds = [e["type"] if e["type"] in known else "unexpected" for e in events]
    summary = {"events": kinds, "json_match": False}
    if kinds != list(known):
        return summary
    item = events[2]["item"]
    if item["type"] == "agent_message":
        summary["json_match"] = json.loads(item["text"], object_pairs_hook=_unique) == EXPECTED
    else:
        summary["unexpected_item"] = True
    return summary


def probe(live: bool) -> dict:
    try:
        env_owner((INTERACTIVE_OWNER,))
    except WriterOwnerRefused:
        return {"error": "interactive_only"}
    binary = shutil.which("codex.exe")
    if not binary or not Path(binary).is_absolute() or Path(binary).resolve().is_relative_to(
            Path(__file__).resolve().parents[1]):
        return {"error": "codex_exe_missing"}
    with tempfile.TemporaryDirectory(prefix="daily-synthetic-") as tmp:
        root = Path(tmp).resolve()
        if any((p / name).exists() for p in (root, *root.parents)
               for name in ("AGENTS.md", "AGENTS.override.md", ".git", ".codex")
               if not (name == ".codex" and p == Path.home().resolve())):
            return {"error": "unsafe_cwd"}
        cwd = root / "empty"
        cwd.mkdir()
        env = llm_env()
        auth = subprocess.run([binary, "login", "status"], cwd=cwd, env=env, timeout=20,
                              stdin=subprocess.DEVNULL, capture_output=True)
        lines = (auth.stdout + b"\n" + auth.stderr).splitlines()
        if auth.returncode or [s for s in lines if s.startswith(b"Logged in")] != [b"Logged in using ChatGPT"]:
            return {"error": "chatgpt_login_unverified"}
        report = {"login": "ChatGPT"}
        if live:
            schema = root / "schema.json"
            schema.write_text(schema_text(PRESCREEN_SCHEMA), encoding="utf-8")
            run = subprocess.run(exec_args(binary, schema), cwd=cwd, env=env, timeout=90,
                                 input=PROMPT.encode(), capture_output=True)
            report["exit"] = run.returncode
            report.update(inspect_events(run.stdout.decode()))
        return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--live", action="store_true", help="使用訂閱跑一次固定合成題")
    args = parser.parse_args()
    try:
        result = probe(args.live)
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError) as e:
        result = {"error": type(e).__name__}
    result.update(daily_allowed=False, capabilities="unverified")
    print(json.dumps(result))
    if "error" in result or result.get("exit") or (args.live and not result.get("json_match")):
        return 1
    return 2 if args.live else 0


if __name__ == "__main__":
    raise SystemExit(main())

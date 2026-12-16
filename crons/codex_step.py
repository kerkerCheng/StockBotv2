"""Codex CLI 適配。僅可用固定合成題，正式批次須先證明能力與搜尋證據。"""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from crons import llm_step
from crons.llm_step import llm_env, schema_text
from engine_b.writer_lock import INTERACTIVE_OWNER, WriterOwnerRefused, env_owner


PROMPT = ("合成測試。不得用工具。只回一筆預篩旗標。watch_id 和 lead_id 分別為 W-TEST、TEST-42，"
          "segment 為 null。沒有可供判斷的內文，verdict 填無法判斷對應的英文列舉，"
          "quote 填 null，note 填「合成」。")
EXPECTED = {"flags": [{"watch_id": "W-TEST", "lead_id": "TEST-42", "segment": None,
                       "verdict": "cannot_tell", "quote": None, "note": "合成"}]}
MODEL = "gpt-6.2-sol"
EFFORT = "low"
SAMPLES = {
    "prescreen": EXPECTED,
    "triage": {"items": [{"lead_id": "TEST-42", "decision": "no_go", "tier": 4, "reason": "合成",
                          "content_type": "no_content", "decision_impact": None, "payment_direction": None,
                          "priority_flags": {"contradiction": False, "novelty": False, "independent_source": False}}]},
    "digest": {"bullets": [], "no_material_change": True},
    "lead_split": {"proposals": [{"lead_id": "TEST-42", "route": "chase", "why": "合成"}]},
    "radar": {"items": [], "no_material_change": True},
    "poll": {"results": [{"watch_id": "W-TEST", "queries": [], "found": False, "items": []}]},
}
DISABLE = ("shell_tool", "unified_exec", "shell_snapshot", "hooks", "apps", "plugins",
           "multi_agent", "multi_agent_v2", "image_generation", "browser_use",
           "computer_use", "in_app_browser", "memories", "skill_mcp_dependency_install")


def block_reason(*, search: bool) -> str:
    reason = "Codex CLI 無法在送出批次前核實完整工具、MCP 和 hook 清單"
    if search:
        reason += "，也未驗證逐次搜尋網址來源"
    return reason


def _strict(node: dict) -> None:
    """只動傳輸副本。原本可省略的鍵改成必填、允許 null。"""
    if node.get("type") == "array":
        _strict(node["items"])
    elif node.get("type") == "object":
        props = node["properties"]
        for name, child in props.items():
            _strict(child)
            if name not in node["required"]:
                props[name] = {"anyOf": [child, {"type": "null"}]}
        node["required"] = list(props)


def transport_schema(task: str) -> dict:
    schema = json.loads(schema_text(llm_step.TASK_SCHEMAS[task]))
    _strict(schema)
    return schema


def normalize(value, original: dict):
    if isinstance(value, list):
        return [normalize(x, original["items"]) for x in value]
    if isinstance(value, dict):
        return {k: normalize(v, original["properties"][k]) for k, v in value.items()
                if v is not None or k in original["required"]}
    return value


def exec_args(binary: str, schema: Path) -> list[str]:
    return [binary, "exec", "--strict-config", "--ignore-user-config", "--ephemeral",
            "--skip-git-repo-check", "--sandbox", "read-only", "-c", 'approval_policy="never"',
            "-c", 'web_search="disabled"', "-c", 'model_provider="openai"',
            "--model", MODEL, "-c", f'model_reasoning_effort="{EFFORT}"',
            "-c", 'forced_login_method="chatgpt"', "-c", "project_doc_max_bytes=0",
            *(arg for feature in DISABLE for arg in ("--disable", feature)),
            "--json", "--output-schema", str(schema), "-"]


def _unique(pairs: list) -> dict:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate key")
    return obj


def inspect_events(raw: str, task: str = "prescreen") -> dict:
    """只認得單一答案。沒有工具事件不等於啟動時沒有工具。"""
    events = [json.loads(line, object_pairs_hook=_unique) for line in raw.splitlines()]
    known = ("thread.started", "turn.started", "item.completed", "turn.completed")
    kinds = [e["type"] if e["type"] in known else "unexpected" for e in events]
    summary = {"events": kinds, "json_match": False}
    if kinds != list(known):
        return summary
    item = events[2]["item"]
    if item["type"] == "agent_message":
        from jsonschema import Draft202012Validator

        value = json.loads(item["text"], object_pairs_hook=_unique)
        original = json.loads(schema_text(llm_step.TASK_SCHEMAS[task]))
        if Draft202012Validator(transport_schema(task)).is_valid(value):
            restored = normalize(value, original)
            summary["json_match"] = (Draft202012Validator(original).is_valid(restored)
                                     and restored == SAMPLES[task])
    else:
        summary["unexpected_item"] = True
    return summary


def probe(live: bool, task: str = "prescreen") -> dict:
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
        report = {"login": "ChatGPT", "task": task}
        if live:
            report.update(configured_model=MODEL, configured_effort=EFFORT)
            schema = root / "schema.json"
            schema.write_text(json.dumps(transport_schema(task), ensure_ascii=False, separators=(",", ":")),
                              encoding="utf-8")
            prompt = PROMPT if task == "prescreen" else (
                "合成格式測試，不得用工具或搜尋。照抄此 JSON，補齊格式要求的缺少欄位為 null。"
                + json.dumps(SAMPLES[task], ensure_ascii=False))
            run = subprocess.run(exec_args(binary, schema), cwd=cwd, env=env, timeout=90,
                                 input=prompt.encode(), capture_output=True)
            report["exit"] = run.returncode
            if run.returncode:
                report.update(error="cli_nonzero", json_match=False)
            else:
                report.update(inspect_events(run.stdout.decode(), task))
        return report

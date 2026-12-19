"""Daily 的 Codex CLI。固定唯讀權限、單回合 JSON、逐次比對搜尋事件。"""
from __future__ import annotations

import json
from functools import cache
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

from jsonschema import Draft202012Validator

from crons import llm_step
from crons.llm_step import llm_env, schema_text
from engine_b.writer_lock import INTERACTIVE_OWNER, SCHEDULED_OWNER, WriterOwnerRefused, env_owner


PROMPT = ("合成測試。不得用工具。只回一筆預篩旗標。watch_id 和 lead_id 分別為 W-TEST、TEST-42，"
          "segment 為 null。沒有可供判斷的內文，verdict 填無法判斷對應的英文列舉，"
          "quote 填 null，note 填「合成」。")
EXPECTED = {"flags": [{"watch_id": "W-TEST", "lead_id": "TEST-42", "segment": None,
                       "verdict": "cannot_tell", "quote": None, "note": "合成"}]}
MODEL = "gpt-6.3-astra"
EFFORT = "xhigh"
SEARCH_TASKS = frozenset({"radar", "poll"})
SAMPLES = {
    "prescreen": EXPECTED,
    "triage": {"items": [{"lead_id": "TEST-42", "decision": "no_go", "tier": 4, "reason": "合成",
                          "filter_kind": "unreadable", "layer_question": None,
                          "content_type": None, "decision_impact": None, "payment_direction": None,
                          "priority_flags": {"contradiction": False, "novelty": False, "independent_source": False}}]},
    "digest": {"bullets": [], "no_material_change": True},
    "lead_split": {"proposals": [{"lead_id": "TEST-42", "route": "chase", "why": "合成"}]},
    "radar": {"items": [], "no_material_change": True},
    "poll": {"results": [{"watch_id": "W-TEST", "queries": [], "found": False, "items": []}]},
}
DISABLE = ("shell_tool", "unified_exec", "shell_snapshot", "hooks", "apps", "plugins",
           "multi_agent", "multi_agent_v2", "image_generation", "browser_use",
           "computer_use", "in_app_browser", "memories", "skill_mcp_dependency_install", "sleep_tool")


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


def exec_args(binary: str, schema: Path, *, search: bool = False) -> list[str]:
    # 原生唯讀 profile 和 --sandbox 互斥。只讓搜尋任務用服務端搜尋，本機網路一律關閉。
    return [binary, "exec", "--strict-config", "--ignore-user-config", "--ephemeral",
            "--skip-git-repo-check", "-c", 'approval_policy="never"', "-c", 'default_permissions="daily"',
            "-c", 'permissions.daily.filesystem={":minimal"="read",":workspace_roots"="read"}',
            "-c", "permissions.daily.network.enabled=false", "-c", "agents.max_depth=0",
            "-c", 'web_search="live"' if search else 'web_search="disabled"', "-c", 'model_provider="openai"',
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
        value = json.loads(item["text"], object_pairs_hook=_unique)
        original = json.loads(schema_text(llm_step.TASK_SCHEMAS[task]))
        if Draft202012Validator(transport_schema(task)).is_valid(value):
            restored = normalize(value, original)
            summary["json_match"] = (Draft202012Validator(original).is_valid(restored)
                                     and restored == SAMPLES[task])
    else:
        summary["unexpected_item"] = True
    return summary


def _environment(parent=None) -> dict[str, str]:
    env = llm_env(parent)
    if "SYSTEMROOT" in env:
        env["SYSTEMDRIVE"] = Path(env["SYSTEMROOT"]).drive
    return env


class CapabilityViolation(ValueError):
    """啟動條件、工具或回合邊界失效，連可部分成功的步驟也必須整步拒收。"""


@cache
def app_binary() -> str:
    """排程沒有互動視窗的 PATH。只認目前使用者安裝的官方 Windows 套件。"""
    env = _environment()
    ps = Path(env["SYSTEMROOT"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    command = "(Get-AppxPackage -Name OpenAI.Codex | Where-Object PublisherId -eq '2p2nqsd0c76g0').InstallLocation"
    found = subprocess.run([str(ps), "-NoProfile", "-NonInteractive", "-Command", command],
                           stdin=subprocess.DEVNULL, env=env, timeout=15, capture_output=True, check=True)
    package = Path(found.stdout.decode().strip())
    binary = package / "app/resources/codex.exe"
    if (not package.is_absolute() or not package.match("WindowsApps/OpenAI.Codex_*__2p2nqsd0c76g0")
            or not binary.is_file() or binary.resolve().is_relative_to(Path(__file__).resolve().parents[1])):
        raise CapabilityViolation("codex_exe_missing")
    return str(binary)


def _preflight(cwd: Path, env: dict) -> str:
    env_owner((INTERACTIVE_OWNER, SCHEDULED_OWNER))
    if (not cwd.is_absolute() or cwd.resolve() != cwd or any(cwd.iterdir())
            or cwd.is_relative_to(Path(__file__).resolve().parents[1])
            or any((p / name).exists() for p in (cwd, *cwd.parents)
                   for name in (".git", ".codex", ".agents", "AGENTS.md", "AGENTS.override.md")
                   if not (name == ".codex" and p == Path.home().resolve()))):
        raise CapabilityViolation("unsafe_cwd")
    binary = app_binary()
    auth = subprocess.run([binary, "login", "status"], cwd=cwd, env=env, timeout=15,
                          stdin=subprocess.DEVNULL, capture_output=True)
    lines = (auth.stdout + b"\n" + auth.stderr).splitlines()
    if auth.returncode or [s for s in lines if s.startswith(b"Logged in")] != [b"Logged in using ChatGPT"]:
        raise CapabilityViolation("chatgpt_login_unverified")
    return binary


def _require(condition) -> None:
    if not condition:
        raise CapabilityViolation("Codex 回合或工具事件不符")


class SearchCollector(llm_step.SearchCollector):
    """只接收已配對的 web_search 完成事件。摘要、模型訊息與開頁都不能補搜尋證據。"""

    def observe(self, item: dict) -> None:
        action = item["action"]
        if action["type"] != "search":
            raise CapabilityViolation("搜尋回合出現非關鍵字搜尋動作")
        queries = action.get("queries") or [action.get("query") or item.get("query")]
        hits = item["results"]
        _require(isinstance(queries, list) and all(isinstance(q, str) and q.strip() for q in queries))
        _require(isinstance(hits, list))
        self.queries.extend(queries)
        self.searches += 1
        event_titles = {}
        for hit in hits:
            url = hit["url"].strip()
            parsed = urlsplit(url)
            _require(parsed.scheme in ("https", "http") and parsed.hostname)
            title = (hit.get("title") or "").strip()
            event_titles.setdefault(url, title)
            self.titles.setdefault(url, title)
        self.events.append(dict(queries=list(queries), urls=sorted(event_titles), titles=event_titles))


def _read_turn(lines, outcome: llm_step.LlmOutcome, observe) -> str:
    """一個 thread 只收一回合，搜尋工具的外層 exec 不得單獨出現。"""
    events = (json.loads(line.decode("utf-8"), object_pairs_hook=_unique) for line in lines)
    end = object()
    first = next(events, {})
    _require(first["type"] == "thread.started" and isinstance(first["thread_id"], str) and first["thread_id"])
    outcome.session_id = first["thread_id"]
    _require(next(events, {}).get("type") == "turn.started")
    wrapper = answer = None
    active = {}
    seen = set()
    count = 0
    for event in events:
        kind = event["type"]
        # 即使搜尋缺席、格式失敗或回合失敗，CLI 已回報的帳仍要留下。空白不推算為零。
        if kind in ("turn.completed", "turn.failed") and isinstance(event.get("usage"), dict):
            usage = event["usage"]
            outcome.usage = {k: usage[k] for k in ("input_tokens", "cached_input_tokens", "output_tokens",
                                                   "reasoning_output_tokens")
                             if type(usage.get(k)) is int and usage[k] >= 0} or None
        if kind in ("turn.failed", "error") or event.get("error"):
            raise RuntimeError("codex_turn_failed")
        if kind == "turn.completed":
            _require(event.get("status") in (None, "completed"))
            _require(answer is not None and next(events, end) is end)
            if observe is not None and not count:
                raise RuntimeError("no_search")
            outcome.num_turns = 1
            return answer
        _require(answer is None and kind in ("item.started", "item.completed"))
        item = event["item"]
        name, key = item["type"], item["id"]
        expected = "in_progress" if kind == "item.started" else "completed"
        _require(item.get("status") in (None, expected) and not item.get("error") and not item.get("is_error"))
        _require(isinstance(key, str) and key)
        if kind == "item.completed" and name in ("agent_message", "reasoning"):
            if name == "agent_message":
                _require(item["phase"] in ("commentary", "final_answer"))
                if item["phase"] == "final_answer":
                    _require(wrapper is None and not active and isinstance(item["text"], str))
                    answer = item["text"]
            continue
        _require(observe is not None)
        if kind == "item.started":
            _require(key not in seen)
            seen.add(key)
        if name == "tool_call" and item["tool"] == "exec":
            if kind == "item.started":
                _require(wrapper is None)
                wrapper, count = key, 0
            else:
                _require(wrapper == key and not active)
                if not count:
                    raise CapabilityViolation("工具呼叫結束前沒有已配對的搜尋事件")
                wrapper = None
            continue
        _require(name == "web_search" and wrapper is not None)
        call = item["call_id"]
        _require(isinstance(call, str) and call)
        if kind == "item.started":
            active[key] = call
        else:
            _require(active.pop(key, None) == call)
            observe(item)
            count += 1
    raise CapabilityViolation("Codex 回合不完整")


def _execute(args, prompt, cwd, env, seconds, outcome, observe):
    proc = subprocess.Popen(args, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, shell=False)
    expired = threading.Event()

    def stop():
        expired.set()
        llm_step.kill_tree(proc)

    timer = threading.Timer(seconds, stop)
    timer.daemon = True
    timer.start()
    try:
        with proc.stdin, proc.stdout:
            proc.stdin.write(prompt.encode("utf-8"))
            proc.stdin.close()
            try:
                answer = _read_turn(proc.stdout, outcome, observe)
            except CapabilityViolation:
                raise
            except (ValueError, TypeError, AttributeError, KeyError, RecursionError) as exc:
                raise CapabilityViolation("Codex 回合或工具事件不符") from exc
            outcome.exit = proc.wait()
            return answer
    finally:
        timer.cancel()
        if proc.poll() is None:
            outcome.killed_before_result = True
            llm_step.kill_tree(proc)
            proc.wait(timeout=5)
        if expired.is_set():
            raise TimeoutError


def run_codex(prompt: str, *, task: str, argv, cwd: Path, env, timeout_minutes: float,
              tools=llm_step.ZERO_TOOLS, observe=None) -> llm_step.LlmOutcome:
    start = time.monotonic()
    search = task in SEARCH_TASKS
    outcome = llm_step.LlmOutcome(codex_policy={"profile": "daily", "web_search": search})
    try:
        _require(not argv and search == (observe is not None)
                 and tools == (llm_step.RADAR_TOOLS if search else llm_step.ZERO_TOOLS))
        env = _environment(env)
        binary = _preflight(cwd, env)
        schema = transport_schema(task)
        if search:
            if task == "radar":
                prompt += ("\n每次工具呼叫都必須實際執行一個關鍵字搜尋並等待結果，第一個呼叫直接搜尋。"
                           "禁止單獨列工具、測試程式、列印、處理結果、呼叫計時器或發出沒有搜尋的空呼叫。"
                           "多個題目照順序一個一個搜尋，分析與整理在回答中完成。")
            prompt += ("\nWebSearch 只用關鍵字搜尋 search，逐次執行，禁止開頁、find 或其他工具。"
                       "逐字保留實際查詢詞和結果網址。至少搜尋一次。\n")
        with tempfile.TemporaryDirectory(prefix="daily-schema-") as tmp:
            path = Path(tmp) / "schema.json"
            path.write_text(json.dumps(schema, ensure_ascii=False), encoding="utf-8")
            remaining = timeout_minutes * 60 - (time.monotonic() - start)
            if remaining <= 0:
                raise TimeoutError
            answer = _execute(exec_args(binary, path, search=search), prompt, cwd, env, remaining, outcome, observe)
        if outcome.exit:
            outcome.error = "codex_cli_nonzero"
            return outcome
        value = json.loads(answer, object_pairs_hook=_unique)
        original = json.loads(schema_text(llm_step.TASK_SCHEMAS[task]))
        if not Draft202012Validator(schema).is_valid(value):
            raise ValueError("transport_schema")
        restored = normalize(value, original)
        if not Draft202012Validator(original).is_valid(restored):
            raise ValueError("task_schema")
        outcome.structured, outcome.status = restored, "ok"
    except (CapabilityViolation, WriterOwnerRefused) as exc:
        reason = "writer_owner_refused" if isinstance(exc, WriterOwnerRefused) else str(exc)
        outcome.status, outcome.violations, outcome.error = "capability_violation", [reason], reason
    except (TimeoutError, subprocess.TimeoutExpired):
        outcome.status, outcome.error = "timeout", "Codex 逾時"
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, AttributeError, subprocess.SubprocessError) as exc:
        # 不印原始 stdout、stderr、提示或模型答案。
        label = str(exc) if str(exc) in ("no_search", "codex_turn_failed", "transport_schema", "task_schema") else type(exc).__name__
        outcome.error = f"Codex 呼叫或格式失敗 ({label})"
    finally:
        outcome.seconds = time.monotonic() - start
    return outcome


def probe(live: bool, task: str = "prescreen") -> dict:
    try:
        env_owner((INTERACTIVE_OWNER,))
    except WriterOwnerRefused:
        return {"error": "interactive_only"}
    with tempfile.TemporaryDirectory(prefix="daily-synthetic-") as tmp:
        root = Path(tmp).resolve()
        cwd = root / "empty"
        cwd.mkdir()
        env = _environment()
        try:
            binary = _preflight(cwd, env)
        except CapabilityViolation as exc:
            return {"error": str(exc)}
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

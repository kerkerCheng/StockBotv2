"""排程直接呼叫本機 Codex。這裡只處理啟動參數與 JSONL 收據，研究由共用 skill 執行。"""
from __future__ import annotations

import json
import re
from pathlib import Path

from crons import codex_step as cli
from engine_b import writer_lock as wl


def invocation(root: Path, env: dict) -> tuple[list[str], dict]:
    """原生 workspace-write ＋自動審核。只交給子行程排程身分和本輪借用憑據。"""
    if env.get(wl.OWNER_ENV) != wl.DRAIN_OWNER or not env.get(wl.BORROW_ENV):
        raise wl.WriterOwnerRefused("排程必須先取得寫入鎖")
    child = cli._environment(env)
    child.update({wl.OWNER_ENV: wl.DRAIN_OWNER, wl.BORROW_ENV: env[wl.BORROW_ENV], "PYTHONUTF8": "1"})
    argv = [cli.app_binary(), "exec", "--cd", str(root), "--approve-for-me", "--ignore-user-config",
            "--strict-config", "--ephemeral", "--model", cli.MODEL, "-c", f'model_reasoning_effort="{cli.EFFORT}"',
            "-c", 'forced_login_method="chatgpt"', "-c", 'model_provider="openai"', "-c", 'web_search="live"',
            "-c", 'windows.sandbox="unelevated"', "-c", "project_doc_max_bytes=131072", "-c", "agents.max_depth=1",
            *(arg for feature in ("hooks", "plugins", "apps", "image_generation", "memories", "browser_use",
                                  "computer_use", "in_app_browser", "skill_mcp_dependency_install", "shell_snapshot")
              for arg in ("--disable", feature)), "--json", "-"]
    return argv, child


def _label(command: str) -> str:
    """只取模組或腳本名供隔天對帳，不存命令全文、參數、輸出或草稿。"""
    python = re.search(r"""\bpython(?:\.exe)?['"]?(?:\s+-[Bu]|\s+-X\s*utf8)*\s+""", command, re.I)
    if not python:
        return "shell"
    args = command[python.end():]
    match = re.match(r"-m\s+([a-zA-Z_][\w.]*)(?:\s+([a-z][a-z_-]*))?\b", args)
    if match:
        return " ".join(x for x in match.groups() if x)
    script = re.match(r"""[^\s;|&]*?\b((?:scripts|crons|fetchers)[\\/][\w-]+\.py)['"]?(?:\s+([a-z_-]+))?""", args)
    if not script:
        return "shell"
    path = script[1].replace("\\", "/")
    return "scripts.writer_guard check" if path == "scripts/writer_guard.py" and script[2] == "check" else path


def _guard_only(command: str) -> bool:
    """只驗獨立檢查，不從任意 PowerShell 片段推測第一件工作或預覽範圍。"""
    cmd = command.strip()
    shell = re.fullmatch(
        r'''(?:"(?:[A-Z]:[\\/\w .()-]+[\\/])?(?:powershell|pwsh)(?:\.exe)?"|(?:powershell|pwsh)(?:\.exe)?)'''
        r'''(?:\s+-NoProfile)?\s+-Command\s+"([^"\r\n]+)"''', cmd, re.I)
    if shell:
        cmd = shell[1].strip()
    normalized = cmd.replace("/", "\\")
    return bool(re.fullmatch(
        r"""(?:&[ \t]+)?(?P<q>['"]?)(?:(?:\.\\)?\.venv\\Scripts\\)?python(?:\.exe)?(?P=q)"""
        r"""(?:[ \t]+(?:-B|-u|-X[ \t]*utf8))*[ \t]+(?P<s>['"]?)(?:\.\\)?scripts\\writer_guard\.py(?P=s)"""
        r"""[ \t]+check(?:[ \t]+--minutes[ \t]+[1-9][0-9]*)?""", normalized, re.I))


def _preview(command: str) -> bool:
    return bool(re.search(r"(?<!\S)(?:--dry-run|--help|-h|--version|--plan|--preview)\b", command))


def _project_command(label: str) -> bool:
    """只辨識專案自有 Python 入口。CLI 執行權與研究順序不依賴此函式。"""
    if label == "shell" or label.startswith(("scripts.writer_guard", "scripts/writer_guard.py")):
        return False
    if "/" in label:
        return True  # _label 已辨識 scripts、crons、fetchers 的腳本
    module = label.split()[0].split(".")
    if not all(part.isidentifier() for part in module):
        return False
    entry = Path(__file__).resolve().parents[1].joinpath(*module)
    return entry.with_suffix(".py").is_file() or (entry / "__main__.py").is_file()


class Activity:
    """以父程序收到事件的單調時間量工具區間。交疊只算一次，空檔不可推為模型思考。"""

    def __init__(self, clock):
        self.clock = clock
        self.begin = self.last = clock()
        self.active = {}
        self.buckets = {}
        self.unmatched = 0

    def tick(self):
        now = self.clock()
        group = ("overlap" if len(self.active) > 1 else next(iter(self.active.values()), "unattributed"))
        self.buckets[group] = self.buckets.get(group, 0) + (now - self.last)
        self.last = now

    def observe(self, event):
        kind, item = event.get("type"), event.get("item") or {}
        if kind not in ("item.started", "item.completed") or not isinstance(item, dict):
            return
        category = item.get("type")
        if category not in ("command_execution", "web_search", "file_change", "collab_tool_call"):
            return
        key = item.get("id")
        if not isinstance(key, str) or not key:
            self.unmatched += 1
            return
        self.tick()
        if kind == "item.started":
            if key in self.active:
                self.unmatched += 1
                return
            if category == "command_execution":
                label = _label(str(item.get("command") or ""))
                category = ("waiting" if label.startswith(("engine_b.event_watch", "engine_b.watch_poll")) else
                            "leads" if label.startswith("engine_b.cli ") else
                            "research" if label.startswith(("alpha ", "query.", "sourcing.", "fetchers/")) else
                            "command")
            self.active[key] = category
        elif self.active.pop(key, None) is None:
            self.unmatched += 1

    def report(self):
        self.tick()
        return {"seconds": {k: round(v, 3) for k, v in self.buckets.items()},
                "unmatched": self.unmatched + len(self.active),
                "elapsed": round(self.last - self.begin, 3)}


class Receipt:
    """原生工具照常執行。只讀取串流事件，失敗或殘缺的回合不能當成研究成功。"""

    def __init__(self, lease_id):
        from time import monotonic
        self.activity = Activity(monotonic)
        self.session = self.answer = self.usage = self.error = None
        self.started = self.completed = False
        self.refused = False
        self.lease_id = lease_id
        self.guard_seen = False
        self.supplements = []
        self.commands = []
        self.searches = self.calls = self.messages = 0

    def observe(self, event):
        self.activity.observe(event)
        kind = event.get("type")
        if self.refused and kind in ("item.started", "item.completed") and event["item"]["type"] in (
                "command_execution", "web_search", "file_change", "collab_tool_call", "mcp_tool_call"):
            self.error = self.error or "work_after_refusal"
        if not self.guard_seen and not self.refused and kind in ("item.started", "item.completed"):
            item = event["item"]
            if (item.get("type") in ("web_search", "file_change", "collab_tool_call", "mcp_tool_call")
                    or (item.get("type") == "command_execution" and not _guard_only(item.get("command") or ""))):
                self.error, self.refused = "missing_writer_check", True
                return
        if kind == "thread.started":
            if self.session or not event.get("thread_id"):
                raise ValueError("thread")
            self.session = event["thread_id"]
        elif kind == "turn.started":
            if not self.session or self.started:
                raise ValueError("turn")
            self.started = True
        elif kind == "turn.completed":
            if not self.started or self.completed or not self.answer:
                raise ValueError("incomplete")
            self.completed = True
            self.usage = event.get("usage")
        elif kind in ("turn.failed", "error"):
            self.error = kind
        elif kind == "item.completed":
            if not self.started or self.completed:
                raise ValueError("out_of_turn")
            item = event["item"]
            category = item["type"]
            if category == "agent_message":
                self.messages += 1
                if item.get("phase") in (None, "final_answer"):
                    self.answer = item["text"]
            elif category == "command_execution":
                command = item["command"]
                label = "scripts.writer_guard check" if _guard_only(command) else _label(command)
                preview = _preview(command)
                entry = {"command": label, "exit": item.get("exit_code"),
                         "preview": preview, "status": item.get("status")}
                if label == "scripts.writer_guard check":
                    # Windows 上 Python 在開不了腳本時也會回 2。以 guard 自己的 JSON 區分拒絕和未啟動。
                    output = item.get("aggregated_output") or ""
                    try:
                        check = json.loads(output)
                    except ValueError:
                        check = None
                    safe = check.get("safe") if isinstance(check, dict) else None
                    lock = check.get("writer_lock") if isinstance(check, dict) else None
                    owner_ok = safe is True and check.get("owner") == wl.DRAIN_OWNER
                    entry["safe"] = bool(owner_ok and self.lease_id and isinstance(lock, dict)
                                         and lock.get("lease_id") == self.lease_id and lock.get("owner") == wl.DRAIN_OWNER)
                    if safe is True and not entry["safe"]:
                        self.error = "wrong_writer_lease" if owner_ok else "wrong_writer_owner"
                        self.refused = True
                    if entry["safe"] and entry["exit"] == 0 and entry["status"] == "completed" and not preview:
                        self.guard_seen = True
                    elif safe is None and entry["exit"] == 0 and not preview:
                        self.error, self.refused = "missing_writer_check", True
                    launch_failed = "can't open file" in output and "writer_guard.py" in output
                    if safe is False or (entry["exit"] == 2 and not launch_failed):
                        self.refused = True
                elif (label == "engine_b.cli drain" and not preview and entry["exit"] == 0
                      and entry["status"] == "completed" and "--supplements" in command):
                    matched = re.findall(r"^補查盤點 (待新件|可接手) (\d+) (\d+) (\d+) (\d+)\s*$",
                                         item.get("aggregated_output") or "", re.MULTILINE)
                    if len(matched) == 1:
                        state, *counts = matched[0]
                        if all(len(n) <= 2 for n in counts) and sum(map(int, counts)) <= 12:
                            self.supplements.append(dict(state=state, **dict(zip(
                                ("early", "relay", "cross", "history"), map(int, counts)))))
                self.commands.append(entry)
            elif category == "web_search":
                self.searches += 1
            elif category in ("tool_call", "collab_tool_call", "file_change"):
                self.calls += 1

    def finish(self, code, *, token):
        # 只驗 skill 的開工與工作證據。這裡不授予命令權限，也不推定個別研究完成。
        def succeeded(c):
            return c["status"] == "completed" and c["exit"] == 0 and not c["preview"]

        # 同一命令可能先有沙盒啟動失敗，再有原生審核後執行成功。明確拒絕已由父程序即時中止。
        guard = next((n for n, c in enumerate(self.commands)
                      if c.get("safe") and succeeded(c)), None)

        error = self.error
        if self.refused:
            error = error or ("writer_check_refused" if guard is None else "writer_check_interrupted")
        elif not self.completed or code != 0:
            error = error or "missing_completion_or_nonzero_exit"
        elif guard is None:
            error = error or "missing_writer_check"
        elif not any(succeeded(c) and _project_command(c["command"])
                     for c in self.commands[guard + 1:]):
            error = error or "no_research_command"
        # 這是要求的啟動參數。exec 的 thread.started 只回 session，不能當成模型回報。
        from crons.focus import capture
        return {"init": {"session_id": self.session, "interface": "codex exec", "approval": "--approve-for-me"},
                "supplements": self.supplements,
                "unverified_focus": capture(self.answer.replace(token, "[redacted]")) if error and self.answer else [],
                "commands": self.commands, "searches": self.searches,
                "activity": self.activity.report(),
                "usage": self.usage, "tool_calls": self.calls + self.searches, "stream_turns": int(self.completed),
                "agent_messages": self.messages,
                "result": {"subtype": "codex_error" if error else "success", "is_error": bool(error),
                           "result": error or self.answer.replace(token, "[redacted]"), "num_turns": int(self.started)}}

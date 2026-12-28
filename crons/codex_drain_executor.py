"""排程直接呼叫本機 Codex。這裡只處理啟動參數與 JSONL 收據，研究由共用 skill 執行。"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
import hashlib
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


def _python_command(command: str, arguments: str) -> str | None:
    """只接受一條獨立的 Python 命令，不解析複合 shell。"""
    if not isinstance(command, str):
        return None
    cmd = command.strip()
    shell = re.fullmatch(
        r'''(?:"(?:[A-Z]:[\\/\w .()-]+[\\/])?(?:powershell|pwsh)(?:\.exe)?"|(?:powershell|pwsh)(?:\.exe)?)'''
        r'''(?:\s+-NoProfile)?\s+-Command\s+"([^"\r\n]+)"''', cmd, re.I)
    if shell:
        # Codex 將 PowerShell 的雙引號參數顯示為雙反斜線。只還原這一層，
        # 不解其他跳脫、不執行字串，整條仍須符合指定的參數。
        cmd = shell[1].strip().replace("\\\\", "\\")
    normalized = cmd.replace("/", "\\")
    if not re.fullmatch(
        r"""(?:&[ \t]+)?(?P<q>['"]?)(?:(?:\.\\)?\.venv\\Scripts\\)?python(?:\.exe)?(?P=q)"""
        r"""(?:[ \t]+(?:-B|-u|-X[ \t]*utf8))*[ \t]+""" + arguments, normalized, re.I):
        return None
    # 只有顯示方式不同的路徑可配成同一對，參數和執行程式必須相同。
    return re.sub(r"[ \t]+", " ", normalized)


def _guard_signature(command: str) -> str | None:
    return _python_command(command, r"""(?P<s>['"]?)(?:\.\\)?scripts\\writer_guard\.py(?P=s)"""
                           r"""[ \t]+check(?:[ \t]+--minutes[ \t]+[1-9][0-9]*)?""")


def _supplement_only(command: str) -> bool:
    cmd = _python_command(command, r"-m[ \t]+engine_b\.cli[ \t]+drain"
                          r"(?:[ \t]+(?:--supplements|--limit(?:[ \t]+|=)12|--json)){2,3}")
    return bool(cmd and cmd.count("--supplements") == cmd.count("--limit") == 1 and cmd.count("--json") <= 1)


def _guard_only(command: str) -> bool:
    return _guard_signature(command) is not None


def _zero(value):
    return type(value) is int and value == 0


def _reported_error(row):
    return ((row.get("is_error") is not None and row["is_error"] is not False)
            or row.get("error") is not None)


def _failed(row):
    return (_reported_error(row) or row.get("status") in ("failed", "declined")
            or (row.get("exit_code") is not None and not _zero(row["exit_code"])))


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


# 僅保留固定名稱。命令、查詢、原件和比對用的摘要不進計時收據。
def _work_group(item):
    if item["type"] != "command_execution":
        return item["type"]
    label = _label(item.get("command") or "")
    if label.startswith(("engine_b.event_watch", "engine_b.watch_poll")):
        return "waiting"
    if label.startswith("engine_b.cli "):
        return "leads"
    if label.startswith(("alpha ", "query.", "sourcing.", "fetchers/")):
        return "research"
    return "command"


def _operation(item, group):
    if item["type"] != "command_execution":
        return group
    label = _label(item.get("command") or "")
    if label in {"engine_b.cli advance", "engine_b.cli drain", "engine_b.cli triage",
                 "engine_b.research_handoff", "engine_b.impact", "crons.focus packet",
                 "crons.focus edges", "crons.focus compare", "alpha brief", "alpha stories",
                 "alpha story-page", "crons.research_delivery", "webapp status"}:
        return label
    return group


class Activity:
    """父程序單調時間。舊分類保持互斥，只在舊的未歸因區間細分外層及事件間隔。"""

    def __init__(self, clock):
        self.clock = clock
        self.begin = self.last = clock()
        self.active = {}
        self.outer = {}
        self.buckets = Counter()
        self.gaps = Counter()
        self.windows = {}
        self.operations = {}
        self.failed_commands = set()
        self.unmatched = self.outer_unmatched = 0
        self.completion_only = 0
        self.phase = self.boundary = "startup"
        self.last_work = None

    def tick(self, following):
        now = self.clock()
        duration = now - self.last
        if self.active:
            group = "overlap" if len(self.active) > 1 else next(iter(self.active.values()))[0]
        else:
            group = "unattributed"
            if self.outer:
                part = "outer_overlap" if len(self.outer) > 1 else next(iter(self.outer.values()))
            else:
                part = self.phase
                if duration > 0 and part == "between":
                    pair = f"{self.boundary} → {following}"
                    row = self.windows.setdefault(pair, {"count": 0, "seconds": 0., "max": 0.})
                    row["count"] += 1
                    row["seconds"] += duration
                    row["max"] = max(row["max"], duration)
            self.gaps[part] += duration
        self.buckets[group] += duration
        self.last = now
        self.boundary = following

    def observe(self, event):
        kind, item = event.get("type"), event.get("item") or {}
        if kind in ("turn.started", "turn.completed"):
            self.tick(kind)
            self.phase = "between" if kind == "turn.started" else "shutdown"
            return
        if kind not in ("item.started", "item.completed") or not isinstance(item, dict):
            return
        category = item.get("type")
        if category in ("agent_message", "reasoning"):
            # 有些版本只給完成事件。僅用於標記邊界，不能倒推此前都在生成。
            self.tick(category)
            return
        key = item.get("id")
        starting = kind == "item.started"
        if category == "tool_call":
            outer = "exec" if item.get("tool") == "exec" else "other_tool"
            if outer == "other_tool" and not starting and (
                    not isinstance(key, str) or key not in self.outer):
                # 部分非 exec 工具只通知完成。留在間隔內，不算成已量到工具耗時。
                self.completion_only += 1
                self.tick("completion_only")
                return
            # 包住命令的 exec 常是下一段空檔的邊界，保留最近完成的工具種類。
            self.tick(outer if starting or not self.last_work else f"{outer}({self.last_work})")
            if starting and not self.outer:
                self.last_work = None
            if not isinstance(key, str) or not key:
                self.outer_unmatched += 1
            elif starting:
                if key in self.outer:
                    self.outer_unmatched += 1
                self.outer[key] = outer
            elif self.outer.pop(key, None) != outer:
                self.outer_unmatched += 1
            return
        if category not in ("command_execution", "web_search", "file_change", "collab_tool_call"):
            return
        if not isinstance(key, str) or not key:
            self.unmatched += 1
            return
        group = _work_group(item)
        op = _operation(item, group)
        self.tick(op)
        if starting:
            if key in self.active:
                self.unmatched += 1
            command = item.get("command")
            signature = None
            if category == "command_execution" and isinstance(command, str) and command:
                signature = hashlib.sha256(command.encode("utf-8", "surrogatepass")).digest()
            # 只有開工前已看到相同命令失敗才算重試。並行中的兄弟命令尚未看到結果。
            self.active[key] = group, op, self.last, category, signature, signature in self.failed_commands
            return
        active = self.active.pop(key, None)
        if active is None or active[3] != category:
            self.unmatched += 1
            return
        self.last_work = active[1]
        # 各指令的完整區間可互相重疊，不能加進互斥總秒數。
        row = self.operations.setdefault(active[1], {"count": 0, "seconds": 0., "failed": 0,
                                                      "repeat_after_failure": 0})
        row["count"] += 1
        row["seconds"] += self.last - active[2]
        failed = _failed(item) or _failed(event)
        row["failed"] += int(failed)
        signature, retry = active[4:]
        if signature is not None:
            row["repeat_after_failure"] += int(retry)
            if failed:
                self.failed_commands.add(signature)
            else:
                self.failed_commands.discard(signature)

    def report(self):
        self.tick("end")
        def rounded(rows):
            return {k: round(v, 3) for k, v in rows.items()}

        return {"seconds": rounded(self.buckets),
                "unmatched": self.unmatched + len(self.active),
                "elapsed": round(self.last - self.begin, 3),
                "gap_seconds": rounded(self.gaps),
                "outer_unmatched": self.outer_unmatched + len(self.outer),
                "completion_only": self.completion_only,
                "between_events": {k: rounded(v) for k, v in self.windows.items()},
                "operations": {k: rounded(v) for k, v in self.operations.items()}}


def _failure_code(event):
    """只讀原生失敗事件。原訊息可能有私人文字，收據只能保留固定代碼。"""
    error = event.get("error") if event["type"] == "turn.failed" else event
    if not isinstance(error, dict):
        return event["type"]
    code = error.get("code")
    if code is not None:
        return code if code in ("usage_limit_reached", "rate_limit_exceeded") else event["type"]
    message = error.get("message")
    if isinstance(message, str):
        first = message.strip().lower()
        if re.match(r"^(?:you've hit your usage limit|usage limit reached)(?:[.:!]|$)", first):
            return "usage_limit_reached"
        if re.match(r"^rate limit exceeded(?:[.:!]|$)", first):
            return "rate_limit_exceeded"
        if first.startswith("stream disconnected before completion:"):
            return "stream_disconnected"
    return event["type"]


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
        self.guard_issue = self.stream_issue = self.pending_guard = None
        self.first_native_error = None
        self.open_exec = self.verified_entry = None
        self.checked_ids = set()
        self.work_exec = set()
        self.supplements = []
        self.open_supplements = {}
        self.commands = []
        self.searches = self.calls = self.messages = 0

    def _reject(self, reason, issue):
        # 這一輪的第一個開工問題是終止原因。後到的事件不能改寫，也不能補驗。
        self.error, self.guard_issue, self.refused = reason, issue, True

    def stream_error(self, reason, *, code=None):
        self.stream_issue = self.stream_issue or reason
        if not self.refused:
            self.error = self.error or code or reason
            if not self.guard_seen:
                self._reject(self.error, "stream")

    @staticmethod
    def decode(raw):
        # 外層事件和內層命令輸出都必須只有一種解讀。
        return json.loads(raw, object_pairs_hook=cli._unique)

    def _check_writer(self, entry, output):
        """只認獨立檢查完整成功。僅 Python 明確未開到腳本，才繼續等同鎖的下一次原生檢查。"""
        entry["safe"] = False
        status, code = entry["status"], entry["exit"]
        if status == "declined":
            return self._reject("writer_check_declined", "declined")
        if not isinstance(output, str) or not self.started or self.completed or entry["preview"]:
            return self._reject("missing_writer_check", "output")
        if (not self.guard_seen and status == "failed" and type(code) is int and code == 2
                and re.fullmatch(
                    r"(?:[a-z]:[\\/][^:\r\n]*[\\/])?python(?:\.exe)?: can't open file "
                    r"'(?:[a-z]:[\\/][^:'\r\n]*[\\/])?scripts[\\/]+writer_guard\.py': "
                    r"\[Errno 2\] No such file or directory", output.strip(), re.I)):
            return
        try:
            check = self.decode(output)
        except ValueError:
            check = None
        safe = check.get("safe") if isinstance(check, dict) else None
        if safe is False:
            reason = "writer_check_interrupted" if self.guard_seen else "writer_check_refused"
            return self._reject(reason, "refused")
        if safe is not True or status != "completed" or not _zero(code):
            return self._reject("missing_writer_check", "output")
        if check.get("owner") != wl.DRAIN_OWNER:
            return self._reject("wrong_writer_owner", "owner")
        lock = check.get("writer_lock")
        if (not self.lease_id or not isinstance(lock, dict) or lock.get("lease_id") != self.lease_id
                or lock.get("owner") != wl.DRAIN_OWNER):
            return self._reject("wrong_writer_lease", "lease")
        if self.open_exec:
            self.verified_entry = entry
        else:
            self.guard_seen = entry["safe"] = True

    def _opening(self, event, item):
        """開工前只接獨立命令，可選的外層 exec 也必須與它一同結束。"""
        starting = event["type"] == "item.started"
        category, key, status = item.get("type"), item.get("id"), item.get("status")
        command = category == "command_execution"
        if "declined" in (event.get("status"), status):
            if not starting and command and status == "declined" and _guard_only(item.get("command")):
                return  # 由完整命令留下拒絕收據。
            return self._reject("writer_check_declined", "declined")
        if command:
            signature = _guard_signature(item.get("command"))
            if not signature:
                issue = "format" if "writer_guard.py" in str(item.get("command")).lower() else "other"
                return self._reject("missing_writer_check", issue)
        # 只有命令完成事件的內層能帶執行結果。它的退出碼及未啟動例外在 _check_writer 逐一核。
        if _failed(event) or _reported_error(item) or ((starting or not command) and _failed(item)):
            return self._reject("missing_writer_check", "output")
        if starting:
            if (status not in (None, "in_progress") or event.get("status") not in (None, "in_progress")
                    or any(r.get("exit_code") is not None or r.get("aggregated_output") not in (None, "")
                           for r in (event, item))):
                return self._reject("missing_writer_check", "output")
        elif event.get("status") not in (None, "completed"):
            return self._reject("missing_writer_check", "output")
        if category in ("agent_message", "reasoning"):
            return
        if not self.started or self.completed:
            return self._reject("missing_writer_check", "output")
        if command:
            if self.verified_entry is not None:
                return self._reject("missing_writer_check", "wrapper")
            if starting:
                if self.pending_guard is not None or not isinstance(key, str) or not key:
                    return self._reject("missing_writer_check", "output")
                self.pending_guard = key, signature
            elif self.pending_guard is not None and self.pending_guard != (key, signature):
                return self._reject("missing_writer_check", "output")
            return
        if category != "tool_call" or item.get("tool") != "exec":
            return self._reject("missing_writer_check", "other")
        if self.pending_guard is not None or not isinstance(key, str) or not key:
            return self._reject("missing_writer_check", "wrapper")
        if starting:
            if self.open_exec:
                return self._reject("missing_writer_check", "wrapper")
            self.open_exec = key, len(self.commands)
        else:
            if (not self.open_exec or self.open_exec[0] != key or status not in (None, "completed")
                    or self.open_exec[1] == len(self.commands)):
                return self._reject("missing_writer_check", "wrapper")
            self.open_exec = None
            if self.verified_entry is not None:
                self.guard_seen = self.verified_entry["safe"] = True
                self.verified_entry = None

    def _conflict(self, event, item):
        """重用已核身分或孤立的外層回覆，不能證明這筆開工仍有效。"""
        self.guard_seen = False
        for entry in self.commands:
            if entry.get("safe"):
                entry["safe"] = False
        if "declined" in (item.get("status"), event.get("status")):
            return self._reject("writer_check_declined", "declined")
        self._reject("missing_writer_check", "wrapper")

    def _sequence(self, event):
        """先對事件歸屬，再驗其結果。已配對的研究工作即使失敗也不改寫開工。"""
        kind = event.get("type")
        if kind not in ("item.started", "item.completed"):
            if self.open_exec and kind == "turn.completed":
                return self._reject("missing_writer_check", "wrapper")
            if kind == "turn.completed" and self.work_exec:
                return self.stream_error("incomplete_work")
            if _failed(event):
                return self.stream_error("invalid_event")
            if not self.guard_seen and kind not in ("thread.started", "turn.started", "turn.completed"):
                return self._reject("missing_writer_check", "other")
            return
        item = event["item"]
        key = item.get("id")
        if key in self.checked_ids:
            return self._conflict(event, item)
        if not self.guard_seen:
            self._opening(event, item)
            if (kind == "item.completed" and item.get("type") in ("tool_call", "command_execution")
                    and isinstance(key, str) and key):
                self.checked_ids.add(key)
            return
        if item.get("type") == "tool_call" and item.get("tool") == "exec":
            if not isinstance(key, str) or not key:
                return self._conflict(event, item)
            if kind == "item.started" and key not in self.work_exec:
                self.work_exec.add(key)
            elif kind == "item.completed" and key in self.work_exec:
                self.work_exec.remove(key)
            else:
                return self._conflict(event, item)
        elif item.get("type") == "agent_message" and (_failed(event) or _failed(item)):
            self.stream_error("invalid_message")

    def observe(self, event):
        kind = event.get("type")
        if kind in ("turn.failed", "error"):
            # 只記父程序首次收到原生錯誤的時刻和先後。拒收後的管線殘留不作診斷。
            if not self.refused and self.first_native_error is None:
                self.first_native_error = {"received_at": datetime.now(timezone.utc).isoformat(),
                                           "completion_seen": self.completed}
            return self.stream_error(kind, code=_failure_code(event))
        if self.refused:
            return
        self._sequence(event)
        if self.refused:
            return
        self.activity.observe(event)
        if kind == "item.started" and event["item"].get("type") == "command_execution":
            item = event["item"]
            command = item.get("command") or ""
            if "--supplements" in command.lower():
                key = item.get("id")
                if not key or key in self.open_supplements:
                    self.supplements.append({"state": "未核"})
                else:
                    self.open_supplements[key] = command
        elif kind == "thread.started":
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
                guard_only = _guard_only(command)
                label = "scripts.writer_guard check" if guard_only else _label(command)
                preview = _preview(command)
                entry = {"command": label, "exit": item.get("exit_code"),
                         "preview": preview, "status": item.get("status")}
                if entry["status"] == "completed" and (_failed(event) or _failed(item)):
                    entry["status"] = "failed"
                if label == "scripts.writer_guard check":
                    self.pending_guard = None
                    if not guard_only:
                        self._reject("missing_writer_check", "format")
                        entry["safe"] = False
                    else:
                        self._check_writer(entry, item.get("aggregated_output"))
                # 第一個命令可能是 counts。只要看見補查就記一筆，不能讓不明批次被下一批蓋掉。
                opened = self.open_supplements.pop(item.get("id"), None)
                output = item.get("aggregated_output") or ""
                if (opened or "--supplements" in command.lower()
                        or isinstance(output, str) and re.search(r"^補查(?:核對|盤點) ", output, re.M)):
                    from engine_b import supplement_audit
                    valid = (opened in (None, command) and _supplement_only(command)
                             and _zero(entry["exit"]) and entry["status"] == "completed"
                             and not any(source.get(k) for source in (event, item)
                                         for k in ("truncated", "output_truncated", "aggregated_output_truncated")))
                    self.supplements.append(supplement_audit.capture(output) if valid else {"state": "未核"})
                self.commands.append(entry)
            elif category == "web_search":
                self.searches += 1
            elif category in ("tool_call", "collab_tool_call", "file_change"):
                self.calls += 1

    def finish(self, code, *, token):
        # 只驗 skill 的開工與工作證據。這裡不授予命令權限，也不推定個別研究完成。
        def succeeded(c):
            return c["status"] == "completed" and _zero(c["exit"]) and not c["preview"]

        # 只有本輪獨立檢查通過才有 safe。失敗後的事件不再加入收據。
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
        activity = self.activity.report()
        if self.first_native_error is not None:
            activity["first_native_error"] = self.first_native_error
        # 這是要求的啟動參數。exec 的 thread.started 只回 session，不能當成模型回報。
        from crons.focus import capture
        return {"init": {"session_id": self.session, "interface": "codex exec", "approval": "--approve-for-me"},
                "supplements": self.supplements + ([{"state": "未核"}] if self.open_supplements else []),
                "unverified_focus": capture(self.answer.replace(token, "[redacted]")) if error and self.answer else [],
                "commands": self.commands, "searches": self.searches,
                "activity": activity,
                "usage": self.usage, "tool_calls": self.calls + self.searches, "stream_turns": int(self.completed),
                "agent_messages": self.messages, "guard_issue": self.guard_issue, "stream_issue": self.stream_issue,
                "result": {"subtype": "codex_error" if error else "success", "is_error": bool(error),
                           "result": error or self.answer.replace(token, "[redacted]"), "num_turns": int(self.started)}}

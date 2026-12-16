"""互動驗證 Codex App Server。只查訂閱與額度，沒有模型回合。"""
from __future__ import annotations

import argparse
import json
import queue
import shutil
import subprocess
import tempfile
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from crons.codex_step import DISABLE
from crons.llm_step import llm_env
from engine_b.writer_lock import INTERACTIVE_OWNER, WriterOwnerRefused, env_owner


class ProbeError(Exception):
    """只帶本機固定錯誤碼，原始 RPC 訊息可能有個資。"""


@contextmanager
def _server(binary, cwd, env):
    argv = [binary, "app-server", "--stdio", "--strict-config",
            "-c", 'approval_policy="never"', "-c", 'sandbox_mode="read-only"',
            "-c", "project_doc_max_bytes=0", "-c", "mcp_servers={}",
            "-c", 'web_search="disabled"', "-c", 'model_provider="openai"',
            *(arg for feature in DISABLE for arg in ("--disable", feature))]
    proc = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL)
    messages = queue.Queue(maxsize=128)

    def read():
        try:
            for line in proc.stdout:
                messages.put_nowait(line)
            messages.put_nowait(None)
        except (queue.Full, OSError, ValueError):
            return

    worker = threading.Thread(target=read, daemon=True)
    deadline = time.monotonic() + 35
    seq = 0

    def request(method, params=None):
        nonlocal seq
        if method not in ("initialize", "initialized", "account/read", "account/rateLimits/read"):
            raise ProbeError("unsupported_method")
        seq += 1
        data = {"method": method, "params": params}
        if method != "initialized":
            data["id"] = seq
        proc.stdin.write(json.dumps(data).encode() + b"\n")
        proc.stdin.flush()
        if "id" not in data:
            return
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                raise ProbeError("timeout")
            raw = messages.get(timeout=left)
            if raw is None:
                raise ProbeError("unexpected_eof")
            msg = json.loads(raw)
            if "id" not in msg:
                continue
            if type(msg["id"]) is not int or msg["id"] != seq or "method" in msg:
                raise ProbeError("unexpected_request")
            if "error" in msg or not isinstance(msg.get("result"), dict):
                raise ProbeError("rpc_failed_" + method)
            return msg["result"]

    try:
        worker.start()
        request("initialize", {"clientInfo": {"name": "stockbot_probe", "version": "1.0"},
                               "capabilities": {"experimentalApi": True}})
        request("initialized", {})
        yield request
    finally:
        try:
            proc.stdin.close()
        except BrokenPipeError:
            pass
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=3)
        worker.join(timeout=1)
        proc.stdout.close()


def _quota(request):
    account = request("account/read", {"refreshToken": False}).get("account")
    if not isinstance(account, dict) or account.get("type") != "chatgpt":
        raise ProbeError("chatgpt_required")
    usage = request("account/rateLimits/read")
    limits = usage.get("rateLimits")
    if not isinstance(limits, dict):
        raise ProbeError("missing_limits")
    plan = account.get("planType")
    if limits.get("planType") and limits["planType"] != plan:
        raise ProbeError("plan_mismatch")
    windows = []
    for key in ("primary", "secondary"):
        row = limits.get(key)
        if row is None:
            continue
        pct, minutes, reset = (row.get(k) for k in ("usedPercent", "windowDurationMins", "resetsAt"))
        if type(pct) is not int or not 0 <= pct <= 100:
            raise ProbeError("invalid_usage")
        if minutes is not None and (type(minutes) is not int or minutes <= 0):
            raise ProbeError("invalid_duration")
        if reset is not None and type(reset) is not int:
            raise ProbeError("invalid_reset")
        windows.append({"minutes": minutes, "used_pct": pct, "resets_at": None if reset is None else
                        datetime.fromtimestamp(reset, timezone.utc).astimezone().isoformat()})
    if not windows:
        raise ProbeError("no_windows")
    allowed = usage.get("ordinaryUsageAllowed")
    if plan not in ("plus", "pro", "prolite", "promax"):
        plan = "other" if isinstance(plan, str) and plan.strip() else None
    return {"login": "ChatGPT", "plan": plan,
            "observed_at": datetime.now().astimezone().isoformat(), "windows": windows,
            "ordinary_usage_allowed": allowed if type(allowed) is bool else None}


def probe():
    env_owner((INTERACTIVE_OWNER,))
    binary = shutil.which("codex.exe")
    if not binary or not Path(binary).is_absolute() or Path(binary).resolve().is_relative_to(
            Path(__file__).resolve().parents[1]):
        raise ProbeError("codex_exe_missing")
    with tempfile.TemporaryDirectory(prefix="stockbot-app-") as tmp:
        cwd = Path(tmp).resolve()
        if any((p / name).exists() for p in (cwd, *cwd.parents)
               for name in ("AGENTS.md", "AGENTS.override.md", ".git", ".codex")
               if not (name == ".codex" and p == Path.home().resolve())):
            raise ProbeError("unsafe_cwd")
        with _server(binary, cwd, llm_env()) as request:
            return _quota(request)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.parse_args()
    try:
        result = probe()
    except ProbeError as exc:
        result = {"error": str(exc)}
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError, queue.Empty,
            subprocess.TimeoutExpired, WriterOwnerRefused) as exc:
        result = {"error": type(exc).__name__}
    print(json.dumps({**result, "daily_allowed": False}))
    return 1 if "error" in result else 0


if __name__ == "__main__":
    raise SystemExit(main())

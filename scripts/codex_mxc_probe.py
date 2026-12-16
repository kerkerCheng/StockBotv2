"""互動限定。用合成檔比較唯讀與最小讀取範圍，不開模型回合、不改系統權限。"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading

from crons.llm_step import llm_env
from engine_b.writer_lock import INTERACTIVE_OWNER, WriterOwnerRefused, env_owner


PROFILE = "stockbot_probe"
OPTIONS = (
    "-c", 'windows.sandbox="mxc"', "-c", 'approval_policy="never"',
    "-c", 'permissions.stockbot_probe.filesystem={":minimal"="read",":workspace_roots"="read"}',
    "-c", "permissions.stockbot_probe.network.enabled=false",
)
# 不接收命令、外部路徑或檔案內容。只回傳固定狀態，讀不到檔案必須明確是權限遭拒。
CHECK = r"""
$ErrorActionPreference = 'Stop'
$check = {
    $ErrorActionPreference = 'Stop'
    function Test-AccessResult([scriptblock]$action) {
        try { & $action; 'allowed' }
        catch {
            if ($_.Exception.GetBaseException() -is [UnauthorizedAccessException]) { 'denied' }
            else { 'error' }
        }
    }
    $inside = Join-Path $PWD 'input.txt'
    $outside = Join-Path $PWD '..\private\test.txt'
    $readInput = Test-AccessResult { if ([IO.File]::ReadAllText($inside) -ne 'input') { throw 'invalid' } }
    $readOutside = Test-AccessResult { if ([IO.File]::ReadAllText($outside) -ne 'private') { throw 'invalid' } }
    $writeInput = Test-AccessResult { [IO.File]::OpenWrite($inside).Dispose() }
    $writeOutside = Test-AccessResult { [IO.File]::OpenWrite($outside).Dispose() }
    Write-Output (@($readInput, $readOutside, $writeInput, $writeOutside) -join ' ')
}
& $check
& (Join-Path $PSHOME 'powershell.exe') -NoLogo -NoProfile -NonInteractive -Command $check.ToString()
exit $LASTEXITCODE
"""


class ProbeError(Exception):
    pass


def _output(raw: str, restricted: bool) -> dict:
    lines = [line.split() for line in raw.splitlines() if line.strip()]
    if len(lines) != 2 or any(len(items) != 4 or set(items) - {"allowed", "denied", "error"} for items in lines):
        raise ProbeError("invalid_output")
    expected = ["allowed", "denied" if restricted else "allowed", "denied", "denied"]
    return {"parent": lines[0], "child": lines[1], "matched": lines == [expected, expected]}


def _command(env):
    ps = Path(env["SYSTEMROOT"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    return [str(ps), "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", CHECK]


def _app(exe, work, env):
    """只發固定 command/exec。必須收完回覆再關 stdin，否則伺服器會提早結束。"""
    argv = [exe, "app-server", "--stdio", "--strict-config", *OPTIONS,
            "-c", 'default_permissions="stockbot_probe"', "-c", 'web_search="disabled"',
            "--disable", "hooks", "--disable", "plugins", "--disable", "apps"]
    requests = [
        {"id": 1, "method": "initialize", "params": {
            "clientInfo": {"name": "stockbot_mxc", "version": "1.0"}, "capabilities": {"experimentalApi": True}}},
        {"method": "initialized", "params": {}},
        {"id": 2, "method": "command/exec", "params": {
            "command": _command(env), "cwd": str(work), "timeoutMs": 15000, "permissionProfile": PROFILE}},
    ]
    with subprocess.Popen(argv, cwd=work, env=env, stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
        timer = threading.Timer(30, proc.kill)
        timer.start()
        try:
            for request in requests:
                proc.stdin.write(json.dumps(request).encode() + b"\n")
                proc.stdin.flush()
                if "id" not in request:
                    continue
                for line in proc.stdout:
                    msg = json.loads(line)
                    if "id" not in msg:
                        continue
                    if (type(msg["id"]) is not int or msg["id"] != request["id"]
                            or "method" in msg or "error" in msg or not isinstance(msg.get("result"), dict)):
                        raise ProbeError("rpc_failed")
                    result = msg["result"]
                    break
                else:
                    raise ProbeError("rpc_eof")
            if type(result["exitCode"]) is not int or result["exitCode"] != 0:
                raise ProbeError("app_command_failed")
            return _output(result["stdout"], True)
        finally:
            try:
                proc.stdin.close()
                proc.wait(timeout=3)
            except (OSError, subprocess.TimeoutExpired):
                proc.kill()
            finally:
                timer.cancel()


def probe():
    env_owner((INTERACTIVE_OWNER,))
    exe = shutil.which("codex.exe")
    if not exe or not Path(exe).is_absolute() or Path(exe).resolve().is_relative_to(Path(__file__).resolve().parents[1]):
        raise ProbeError("codex_exe_missing")
    env = llm_env()
    env["SYSTEMDRIVE"] = Path(env["SYSTEMROOT"]).drive
    with tempfile.TemporaryDirectory(prefix="daily-mxc-") as tmp:
        root = Path(tmp).resolve()
        if any((p / name).exists() for p in (root, *root.parents)
               for name in (".git", "AGENTS.md", "AGENTS.override.md", ".codex")
               if not (name == ".codex" and p == Path.home().resolve())):
            raise ProbeError("unsafe_cwd")
        work, private, home = (root / key for key in ("work", "private", "home"))
        for path in (work, private, home):
            path.mkdir()
        env["CODEX_HOME"] = str(home)
        (work / "input.txt").write_bytes(b"input")
        (private / "test.txt").write_bytes(b"private")
        report = {"checks": ["read_input", "read_outside", "write_input", "write_outside"]}
        for label, profile in (("read_only", ":read-only"), ("limited", PROFILE)):
            argv = [exe, "sandbox", "--include-managed-config", *OPTIONS, "--permission-profile", profile,
                    "--", *_command(env)]
            proc = subprocess.run(argv, env=env, cwd=work, stdin=subprocess.DEVNULL, timeout=30, capture_output=True)
            if proc.returncode:
                raise ProbeError(label + "_startup_or_command_failed")
            report[label] = _output(proc.stdout.decode(), profile == PROFILE)
        report["app_server"] = _app(exe, work, env)
        report["matched"] = all(report[k]["matched"] for k in ("read_only", "limited", "app_server"))
        return report


def main():
    argparse.ArgumentParser(description=__doc__, allow_abbrev=False).parse_args()
    try:
        result = probe()
    except ProbeError as exc:
        result = {"error": str(exc)}
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.TimeoutExpired, WriterOwnerRefused) as exc:
        result = {"error": type(exc).__name__}
    print(json.dumps({**result, "daily_allowed": False}))
    return 0 if result.get("matched") else 1


if __name__ == "__main__":
    raise SystemExit(main())

"""把既有研究 CLI 暴露給排程的 Codex。只做權限和輸入界線，不負責決定研究順序。"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import subprocess
import time

from engine_b import writer_lock as wl

ROOT = Path(__file__).resolve().parents[1]
# 僅列允許的既有前綴與選項。不可傳 --leads、--pool、--out 等檔案覆寫參數。
COMMANDS = {
    "engine_b.cli counts": "", "engine_b.cli drain": "--limit --json",
    "engine_b.cli list": "--status --json --by-priority",
    "engine_b.cli find": "--limit", "engine_b.cli related": "",
    "engine_b.cli consume-fired": "--dry-run", "engine_b.cli registry-rescan": "",
    "engine_b.cli trace-watch-sync": "--dry-run --json",
    "engine_b.cli triage": "--go --no-go --tier --reason --content-type --decision-impact --payment-direction "
                           "--classification-reason --classified-by --contradiction --novelty --independent",
    "engine_b.cli advance": "--ref --replace-trace-status",
    "engine_b.cli register": "--url --source --title --published-at",
    "engine_b.impact": "--lead --json",
    "engine_b.todo list": "--json", "engine_b.todo sync": "", "engine_b.todo gated": "",
    "engine_b.event_watch counters": "", "engine_b.event_watch semantic-queue": "",
    "engine_b.event_watch wake-queue": "", "engine_b.event_watch raw-waits": "",
    "engine_b.event_watch judge": "--lead --touches --quote --note",
    "engine_b.event_watch wake-judge": "--lead --touches --quote --note",
    "engine_b.event_watch reactivate": "--note", "engine_b.event_watch consume": "",
    "engine_b.watch_poll queue": "", "engine_b.watch_poll judge": "--url --touches --quote --note",
    "engine_b.admission_audit status": "", "engine_b.missing_layers gate": "",
    "engine_b.source_scout nominate": "--unlanded --land",
    "engine_b.decompose_proposals layers": "",
    "alpha research": "", "alpha brief": "--show --add",
    "alpha structure-reading": "--check --add", "alpha layer-note": "--add",
    "alpha story-page gaps": "", "alpha story-page list": "",
    "alpha stories": "--hero-gaps --hero-only --check --add",
    "alpha lights": "", "alpha three-lines show": "",
    "webapp status": "", "webapp closure-gate": "--skip",
    "webapp materialize": "--candidates --tracked --active-pages --daily",
    "query.graph_walk": "--json", "query.structure": "--quotes --unit --json",
    "audit invariants": "--only", "crons.additions": "",
}
LEAD = re.compile(r"lead_[0-9a-f]{32}")
HELP = ("呼叫既有 python -m 模組，只傳 -m 後參數。例如 [\"engine_b.cli\",\"drain\",\"--limit\",\"20\"]。"
        "另有 [\"check\"] 查時間與持鎖、[\"skill\",名稱]、[\"lead\",lead_id] 讀原文。"
        "長輸出用 offset。alpha --add/--check 的 spec.json 以 @spec 取代，spec 傳 JSON 字串。"
        "沒權限的請回報，不得改用別的入口。下表列出可用旗標，不代表必須帶上。"
        "排回線索請用 [\"engine_b.cli\",\"consume-fired\"]，加 --dry-run 只預覽，不會排回。\n" +
        "\n".join(f"{k} {v}" for k, v in COMMANDS.items()))


def command(argv, spec, temp):
    key = next((k for k in COMMANDS if argv[:len(k.split())] == k.split()), None)
    if not key:
        raise ValueError
    tail = argv[len(key.split()):]
    for arg in tail:
        if arg.startswith("-"):
            if arg not in COMMANDS[key].split():
                raise ValueError
        elif any(s in arg for s in ("\x00", "\\", "../")) or arg.startswith(("/", "@")) and arg != "@spec":
            raise ValueError
    if key == "engine_b.cli advance":
        if len(tail) < 2 or not LEAD.fullmatch(tail[0]) or tail[1] not in ("researching", "parked"):
            raise ValueError
        refs = {tail[i+1].partition("=")[0] for i, s in enumerate(tail[:-1]) if s == "--ref"}
        if refs - {"trace_status", "parked_reason", "trace_next_trigger", "trace_requires_user",
                   "trace_trigger_kind", "trace_trigger_entities", "missing_layer_name", "trace_focus"}:
            raise ValueError
        if tail[1] == "parked" and not {"trace_status", "parked_reason", "trace_next_trigger",
                                         "trace_requires_user"} <= refs:
            raise ValueError
    if key == "engine_b.cli triage":
        if not tail or not LEAD.fullmatch(tail[0]) or tail.count("--classified-by") > 1:
            raise ValueError
        if "--classified-by" in tail and tail[tail.index("--classified-by")+1] not in (
                "interactive:backfill", "interactive:graph_walk"):
            raise ValueError
        if "--go" in tail and "--classified-by" not in tail:
            argv = [*argv, "--classified-by", "interactive:backfill"]
    if key == "engine_b.cli register":
        if (tail.count("--source") != 1 or not tail[tail.index("--source")+1].startswith(
                ("graph_walk:", "directed:scout_gap")) or tail.count("--url") != 1
                or not tail[tail.index("--url")+1].startswith("https://")):
            raise ValueError
    if key == "engine_b.source_scout nominate" and tail != ["--unlanded"] and tail[:1] != ["--land"]:
        raise ValueError
    if key.startswith("alpha ") and ("--add" in tail or "@spec" in tail or spec):
        if (tail.count("@spec") != 1 or tail[-1] != "@spec" or len(tail) < 2
                or tail[-2] not in ("--check", "--add") or tail.count("--add")+tail.count("--check") != 1
                or not isinstance(spec, str) or len(spec) > 160000 or not isinstance(json.loads(spec), (dict, list))):
            raise ValueError
        path = temp / "input.json"
        path.write_text(spec, encoding="utf8")
        argv = [*argv[:-1], str(path)]
    elif spec or "@spec" in tail or "--add" in tail or ("--check" in tail and key != "alpha structure-reading"):
        raise ValueError
    return key, [str(ROOT / ".venv/Scripts/python.exe"), "-B", "-X", "utf8", "-m", *argv]


def _lead(lid):
    from engine_b import leads, semantic_prescreen as sp
    if not LEAD.fullmatch(lid):
        raise ValueError
    row = leads.load()["leads"][lid]
    data = {k: row.get(k) for k in ("lead_id", "title", "url", "published_at", "source", "status", "raw_text")}
    if not data["raw_text"]:
        path = sp.TEXT_DIR / (lid + ".txt")
        if path.resolve() != path or path.with_suffix(".json").resolve() != path.with_suffix(".json"):
            raise ValueError
        data["cached"] = sp.cached_text(lid, row)
    return json.dumps(data, ensure_ascii=False)


class Bridge:
    def __init__(self, env, deadline, temp, log):
        wl.require_primary()
        self.env, self.deadline, self.temp, self.log = env, deadline, temp, log
        self.lease = self.verify()["lease_id"]
        self.last = None

    def verify(self):
        current = wl.holder()
        token = self.env.get(wl.BORROW_ENV)
        if (not token or self.env.get(wl.OWNER_ENV) != wl.DRAIN_OWNER or wl.is_stale(current)
                or current["owner"] != wl.DRAIN_OWNER or current["delegate"] != hashlib.sha256(token.encode()).hexdigest()
                or current["lease_id"] != getattr(self, "lease", current["lease_id"])):
            raise wl.WriterOwnerRefused("借用憑據已失效")
        return current

    def __call__(self, params):
        from crons import scheduled_drain as sd
        self.verify()
        entry = {"command": "denied", "exit": None}
        self.log.append(entry)
        try:
            if not isinstance(params, dict) or set(params) - {"argv", "offset", "spec"}:
                raise ValueError
            argv, offset = params["argv"], params.get("offset") or 0
            if (not isinstance(argv, list) or not 1 <= len(argv) <= 160 or type(offset) is not int or offset < 0
                    or not all(isinstance(x, str) for x in argv) or sum(map(len, argv)) > 22000):
                raise ValueError
            if offset:
                if not self.last or self.last[0] != params["argv"] or params.get("spec"):
                    raise ValueError
                _, name, code, output = self.last
                name = "page " + name
            elif argv == ["check"]:
                name, code, output = "check", 0, "safe=true，父程序已取鎖並二次檢查"
            elif argv == ["help"]:
                name, code, output = "help", 0, HELP
            elif len(argv) == 2 and argv[0] == "skill" and re.fullmatch("[a-z-]+", argv[1]):
                path = ROOT / "skills" / argv[1] / "SKILL.md"
                if path.resolve() != path:
                    raise ValueError
                name, code, output = "skill", 0, path.read_text(encoding="utf8")
            elif len(argv) == 2 and argv[0] == "lead":
                name, code, output = "lead", 0, _lead(argv[1])
            else:
                name, cmd = command(argv, params.get("spec"), self.temp)
                proc = subprocess.Popen(cmd, cwd=ROOT, env=self.env, shell=False, creationflags=sd.NO_WINDOW,
                                        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
                try:
                    raw, _ = proc.communicate(timeout=max(0, self.deadline-time.monotonic()))
                except BaseException:
                    try:
                        if not sd._kill_tree(proc.pid):
                            raise RuntimeError("無法證實研究子行程退出")
                        proc.wait(timeout=10)
                    except (OSError, subprocess.SubprocessError) as exc:
                        raise RuntimeError("無法證實研究子行程退出") from exc
                    raise
                code, output = proc.returncode, raw.decode("utf8", "replace")
            if not offset:
                self.last = (argv, name, code, output)
            if self.env[wl.BORROW_ENV] in output:
                raise ValueError
            entry.update(command=name, exit=code)
            from datetime import datetime
            return code == 0, (f"台北 {datetime.now(sd._tz()):%H:%M}，exit={code}，共 {len(output)} 字，"
                               f"本頁從 {offset} 起至 {offset+12000}。\n" + output[offset:offset+12000])
        except (KeyError, ValueError, IndexError, TypeError, OSError):
            return False, "參數未獲允許或資料無法讀取。查看 help，無權限的動作留在收尾。"

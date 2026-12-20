"""9E 分段對帳。只讀現有收據與 registry，不執行排程、不授權停放或歸位。"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

from engine_b import event_watch, lead_split

TPE = ZoneInfo("Asia/Taipei")
ROOT = Path(__file__).resolve().parents[1]
STEPS = {"split": ("11g_split_propose", "11i_split_apply"),
         "settle": ("10b_prescreen_propose", "10c_prescreen_apply")}
DAILY_MODELS = ("01c_radar_propose", "07a_triage_propose", "10b_prescreen_propose",
                "10e_poll_propose", "11c_digest_propose", "11g_split_propose")


def daily_evidence(run: dict) -> dict:
    """保留原始計量單位和收據位置，不把缺額度、缺呼叫當零，亦不輸出原始模型文字。"""
    result = {"date": run["date"], "run_id": run["run_id"], "run_status": run.get("status"),
              "executor": run.get("llm_executor"), "steps": {}}
    for key in (*DAILY_MODELS, "17_finalize", "17b_drain_trigger", "18_heartbeat", "19_publish"):
        matches = [s for s in run["steps"] if s.get("key") == key]
        records = []
        for step in matches:
            entry = {k: step.get(k) for k in ("status", "configured_model", "configured_effort",
                                               "proposed", "dropped_items", "not_run_items")}
            entry["seconds"] = step.get("elapsed_seconds", step.get("seconds"))
            entry["executor"] = step.get("executor") or run.get("llm_executor") if key in DAILY_MODELS else None
            calls = step.get("calls")
            entry["calls"] = None if calls is None else [
                {k: c.get(k) for k in ("status", "model", "seconds", "usage", "cost_usd", "is_error")}
                | {"violations": len(c["violations"]) if isinstance(c.get("violations"), list) else None}
                for c in calls]
            records.append(entry)
        result["steps"][key] = records or None
    return result


def _time(value):
    try:
        stamp = datetime.fromisoformat(value)
        return stamp.astimezone(TPE) if stamp.tzinfo else None
    except (ValueError, TypeError):
        return None


@lru_cache(maxsize=128)
def rule_version(root: Path, head: str, task: str) -> str | None:
    """從收據記錄的提交取對應規則，不用今日設定猜過去版本。"""
    if not re.fullmatch("[0-9a-f]{40}", head or ""):
        return None
    name = "lead_split" if task == "split" else "prescreen"
    paths = [f"crons/{name}_prompt.md", f"crons/{name}_schema.json"]
    paths += (["engine_b/lead_split.py"] if task == "split"
              else ["engine_b/semantic_prescreen.py", "engine_b/event_watch.py", "config/event_watch.json"])
    result = subprocess.run(["git", "ls-tree", head, "--", *paths], cwd=root,
                            capture_output=True, timeout=10)
    if result.returncode or len(result.stdout.splitlines()) != len(paths):
        return None
    return hashlib.sha256(result.stdout).hexdigest()[:16]


def _read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _parts(batch, result):
    """同文件可能跨次呼叫。必須見到所有段、每段一次且同組。"""
    wanted, answers = defaultdict(list), defaultdict(list)
    for rows, target in ((batch["items"], wanted), (result["flags"], answers)):
        for item in rows:
            target[item["watch_id"], item["lead_id"]].append(item)
    return {pair: (items, answers[pair]) for pair, items in wanted.items()}


def _check_parts(pair, session, parts, calls):
    if pair not in parts:
        return "pair_not_in_batch"
    items, flags = parts[pair]
    n = items[0].get("segments", 1)
    if not isinstance(n, int) or n < 1 or len(items) != n or len(flags) != n:
        return "missing_segment"
    expected = set(range(1, n + 1)) if n > 1 else {None}
    if (any(i.get("segments", 1) != n for i in items)
            or any({i.get("segment") for i in rows} != expected for rows in (items, flags))):
        return "duplicate_or_missing_segment"
    if any(f.get("verdict") != "likely_unrelated" for f in flags):
        return "inconsistent_verdict"
    if not any(f.get("session_id") == session and f.get("segment") in (1, None) for f in flags):
        return "flag_session_mismatch"
    for f in flags:
        hits = calls.get(("settle", f.get("session_id")), [])
        if len(hits) != 1 or hits != calls["settle", session]:
            return "mixed_segment_calls"
    return None


def _judgment(watch, lid, stamp):
    entries = [*(watch.get("judgments") or []), *(watch.get("wake_judgments") or []),
               watch.get("judgment")]
    same = [e for e in entries if isinstance(e, dict) and e.get("lead_id") == lid]
    blind = [e for e in same if e.get("saw_prescreen") is False
             and _time(e.get("at")) and _time(e["at"]) >= stamp]
    if not blind:
        if any(e.get("saw_prescreen") is True for e in same):
            return "saw_prescreen", None
        return ("unverified_judgment" if same else "pending"), None
    if len(blind) != 1 or len(same) != 1 or blind[0].get("touches") not in ("yes", "no"):
        return "ambiguous_judgment", None
    if issue := event_watch.comparison_issue(blind[0], event_watch.pair_flag(watch, lid)):
        return issue, None
    return ("overturned" if blind[0]["touches"] == "yes" else "unrelated"), blind[0]


def drain_attention(hb: Path, start: date, today: date) -> list[dict]:
    """⑤ 看到補跑提示、按下指令、該輪留工作，是三個不同觀測。只量可見證據。"""
    result = []
    for offset in range((today - start).days + 1):
        day = start + timedelta(days=offset)
        path = hb / f"drain_run_{day}.json"
        brief = hb / f"brief_{day}.md"
        record = _read(path) if path.is_file() else {}
        if not isinstance(record, dict) or record.get("date") != str(day):
            record = {}
        left = record.get("round_left")
        settled = (record.get("status") == "ok" and bool(record.get("finished_at"))
                   and isinstance(left, list) and not left and not record.get("stopped_why"))
        prompt = None
        if brief.is_file():
            body = brief.read_text(encoding="utf-8")
            _, header, content = body.partition("### ⑤")
            if header:
                prompt = "/research-drain" in content.split("\n### ", 1)[0]
        result.append({"date": str(day), "run_status": record.get("status"),
                       "stopped_why": record.get("stopped_why"), "round_left": left,
                       "settled": settled if isinstance(left, list) else None,
                       "brief_mentions_command": prompt})
    return result


def measure(root: Path, *, today: date, version=rule_version) -> dict:
    """以目前帳面為準。today 只用於檢查未來日期與日曆天，不提供歷史 as-of。"""
    home = root / "library"
    hb = home / "private/heartbeat"
    split_cfg = _read(root / "config/daily_routine.json")["lead_split"]
    settle_cfg = _read(root / "config/event_watch.json")["settle"]
    starts = {k: date.fromisoformat(cfg["shadow_from"])
              for k, cfg in (("split", split_cfg), ("settle", settle_cfg))}
    ledger = home / "private/lead_split/proposals.jsonl"
    if not ledger.is_file():
        raise FileNotFoundError(ledger)
    proposals = lead_split.read_rows(ledger)
    run_log = home / "private/lead_split/runs.jsonl"
    summaries = defaultdict(list)
    for row in lead_split.read_rows(run_log):
        summaries[row.get("run_id")].append(row)
    store = _read(home / "leads/pending_leads.json")
    watches = _read(home / "leads/event_watches.json")["watches"]
    calls, batches, receipts, gaps, daily = defaultdict(list), {}, [], [], []
    grouped, flagged, issues = defaultdict(list), defaultdict(list), Counter()
    # 切到別的部署再切回，也要獨立起算。某日缺收據另報缺口，不猜測當天的版本。
    deployments, episodes = {}, Counter()
    days = (today - min(starts.values())).days + 1
    for i in range(days):
        day = min(starts.values()) + timedelta(days=i)
        path = hb / f"daily_run_{day}.json"
        if not path.is_file():
            gaps.append([str(day), "daily_missing"])
            continue
        run = _read(path)
        rid = run.get("run_id")
        if not rid or run.get("date") != str(day):
            gaps.append([str(day), "run_identity"])
            continue
        daily.append(daily_evidence(run))
        for task, (step_key, apply_key) in STEPS.items():
            if day < starts[task]:
                continue
            rows = [s for s in run["steps"] if s.get("key") == step_key]
            if len(rows) != 1:
                gaps.append([str(day), task, "missing_or_duplicate_step"])
                continue
            step = rows[0]
            executor = step.get("executor") or run.get("llm_executor")
            configured, effort = step.get("configured_model"), step.get("configured_effort")
            head = run.get("head")
            rules = None if run.get("dirty_count") != 0 else version(root, head, task)
            applied = [s.get("status") for s in run["steps"] if s.get("key") == apply_key]
            if applied != ["ok"] or step.get("status") != "ok" or run.get("status") != "completed":
                gaps.append([str(day), task, "incomplete_run_or_apply"])
            entry = {"date": str(day), "run_id": rid, "task": task, "head": head,
                     "status": step.get("status"), "apply": applied, "seconds": step.get("elapsed_seconds"),
                     "dropped": step.get("dropped_items"), "not_run": step.get("not_run_items"),
                     "proposed": step.get("proposed"), "rules": rules, "executor": executor}
            if task == "split":
                matches = summaries.get(rid, [])
                if len(matches) == 1 and matches[0].get("run_date") == str(day):
                    summary = matches[0]
                    entry.update(inputs=summary.get("batch"), unsent=summary.get("unsent"),
                                 missing=summary.get("missing"), rejected=summary.get("rejected"),
                                 returned=summary.get("proposed"))
                    if summary.get("missing") or summary.get("unsent"):
                        gaps.append([str(day), task, "unanswered_items"])
                    if sum(r.get("run_id") == rid for r in proposals) != summary.get("proposed"):
                        gaps.append([str(day), task, "proposal_count_mismatch"])
                else:
                    gaps.append([str(day), task, "summary_unavailable"])
            receipts.append(entry)
            if step.get("dropped_items") or step.get("not_run_items"):
                gaps.append([str(day), task, "missing_batches"])
            if (executor not in ("codex", "claude") or not configured or not effort or not rules
                    or run.get("llm_executor") not in (None, executor)):
                gaps.append([str(day), task, "unknown_deployment"])
                continue
            steps_calls = step.get("calls") or []
            models = frozenset(c.get("model") or None for c in steps_calls if c.get("status") == "ok")
            if not models:
                continue
            deployment = (executor, configured, effort, rules, models)
            if deployment != deployments.get(task):
                deployments[task] = deployment
                episodes[task] += 1
            for call in steps_calls:
                sid = call.get("session_id")
                if (not sid or call.get("status") != "ok" or call.get("is_error")
                        or call.get("violations") or call.get("killed_before_result")):
                    gaps.append([str(day), task, "call_unusable"])
                    continue
                group = (task, executor, configured, effort, call.get("model") or None, rules, episodes[task])
                calls[task, sid].append((group, str(day), rid))
            if task == "settle":
                files = [hb / f"{prefix}_{day}.json" for prefix in ("prescreen_batch", "prescreen")]
                if not all(f.is_file() for f in files):
                    gaps.append([str(day), task, "missing_batch_evidence"])
                    continue
                batch, result = map(_read, files)
                if any(p.get("run_id") != rid or p.get("run_date") != str(day) for p in (batch, result)):
                    gaps.append([str(day), task, "wrong_batch_evidence"])
                    continue
                batches[rid] = _parts(batch, result)
                if result.get("unsent") or len(batch["items"]) != len(result["flags"]):
                    gaps.append([str(day), task, "unanswered_segments"])
                entry.update(inputs=len(batch["items"]), unsent=len(result.get("unsent") or []),
                             returned=len(result["flags"]))

    def match(task, row):
        time = _time(row.get("at"))
        if not time or not (starts[task] <= time.date() <= today):
            issues[task, "unknown_or_outside_date"] += 1
            return None
        hits = calls.get((task, row.get("session_id")), [])
        if len(hits) != 1:
            issues[task, "ambiguous_or_missing_call"] += 1
            return None
        group, day, rid = hits[0]
        if day != str(time.date()) or (task == "split" and (
                rid != row.get("run_id") or day != row.get("run_date") or row.get("model") != group[4])):
            issues[task, "receipt_mismatch"] += 1
            return None
        return group, day, rid, time

    for row in proposals:
        hit = match("split", row)
        if hit:
            if row.get("valid") and (not row.get("key") or row.get("key") !=
                    f"{row.get('lead_id')}@{row.get('entered_pq1_at')}"):
                issues["split", "wrong_key"] += 1
                continue
            grouped[hit[0]].append(row)
    would = 0
    for watch in watches:
        flags = dict(watch.get("semantic_flags") or {})
        legacy = watch.get("semantic_flag") or {}
        if legacy.get("lead_id"):
            flags.setdefault(legacy["lead_id"], legacy)
        for lid, flag in flags.items():
            cell = flag.get("settle") or {}
            if not cell.get("would"):
                continue
            would += 1
            hit = match("settle", flag)
            if not hit:
                continue
            group, day, rid, time = hit
            err = _check_parts((watch["watch_id"], lid), flag["session_id"], batches.get(rid, {}), calls)
            if err or flag.get("verdict") != "likely_unrelated" or flag.get("lead_id") != lid:
                issues["settle", err or "bad_flag"] += 1
                continue
            status, judge = _judgment(watch, lid, time)
            if judge and "text_sha256" in flag:
                items, _ = batches[rid][watch["watch_id"], lid]
                if any(item.get("text_sha256") != flag["text_sha256"] for item in items):
                    status, judge = "version_unverified", None
            flagged[group].append((day, watch["watch_id"], lid, cell.get("class"), status, judge))

    output = []
    repeats = Counter(k for rows in grouped.values() for k in {r["key"] for r in rows if r.get("valid")})
    for group in [*grouped, *flagged]:
        task, executor, configured, effort, actual, rules, episode = group
        cfg = split_cfg if task == "split" else settle_cfg
        dates = sorted({r["run_date"] for r in grouped[group] if r.get("valid")} if task == "split"
                       else {r[0] for r in flagged[group]})
        earliest = date.fromisoformat(dates[0]) + timedelta(days=cfg["shadow_days"]) if dates else None
        block = {"task": task, "executor": executor, "configured_model": configured, "effort": effort,
                 "model": actual, "rules": rules, "episode": episode, "days_with_samples": dates,
                 "earliest_review": str(earliest) if earliest else None}
        if task == "split":
            rows = sorted(grouped[group], key=lambda r: _time(r["at"]))
            missing_keys = {r["key"] for r in rows if r.get("valid") and
                            lead_split.outcome(r, store) == "missing"}
            stats = lead_split.report(store, [r for r in rows if not r.get("valid")
                                               or r["key"] not in missing_keys], today=today, config=cfg)
            block.update({k: stats[k] for k in ("rows_total", "rejected", "reasons", "proposals", "sample",
                         "violations", "violations_pending", "chase_but_parked", "by_source")})
            unique = stats["proposals"] + len(missing_keys)
            block.update(rows_total=len(rows), proposals=unique, terminal=stats["terminal"],
                         missing=len(missing_keys),
                         pending=stats["proposals"] - stats["terminal"],
                         retries=len(rows) - stats["rejected"] - unique,
                         protected_min=cfg["min_protected_sample"],
                         cross_group_keys=sum(repeats[k] > 1 for k in {r["key"] for r in rows if r.get("valid")}))
        else:
            rows = flagged[group]
            counts = Counter(r[4] for r in rows)
            block.update(would=len(rows), independent=counts["unrelated"] + counts["overturned"],
                         outcomes=dict(counts), classes=dict(Counter(r[3] or "unknown" for r in rows)),
                         judge_source=dict(Counter((j.get("by") or "unknown") for *_, j in rows if j)),
                         overturned=[[wid, lid] for _, wid, lid, _, status, _ in rows if status == "overturned"])
        output.append(block)
    return {"basis": "current_registry", "observed_on": str(today), "authorization": "none",
            "input": {"split": len(proposals), "settle": would}, "groups": output,
            "unattributed": [{"task": k, "reason": reason, "count": count}
                             for (k, reason), count in sorted(issues.items())],
            "receipt_gaps": gaps, "receipts": receipts, "daily": daily,
            "drain_attention": drain_attention(hb, min(starts.values()), today)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT, help="唯讀快照或主樹根目錄")
    args = parser.parse_args()
    try:
        result = measure(args.root.resolve(), today=datetime.now(TPE).date())
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        parser.error(f"無法重建量測，不回傳零樣本：{exc}")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

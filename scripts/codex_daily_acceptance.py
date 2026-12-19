"""指定日期 Daily 的唯讀驗收。只讀當天檔案，不啟動執行器、不寄送、不補跑。"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import date, datetime
import json
from pathlib import Path

from crons.daily_task import DAILY_STEPS, OUT_DIR
from crons.codex_step import SEARCH_TASKS
from crons.llm_step import merge_search_records
from engine_b import leads, radar

# 正式產物檔名、批次欄位與提議欄位。套用步驟與完整性檢查依 Daily 清單核對。
ARTIFACTS = {
    "radar": ("radar", "radar_proposals", "requests", "items"),
    "triage": ("triage", "triage", "payload", "items"),
    "prescreen": ("prescreen", "prescreen", "items", "flags"),
    "poll": ("watch_poll", "watch_poll_proposals", "items", "results"),
    "digest": ("digest", "digest_proposals", "requests", "bullets"),
    "lead_split": ("lead_split", "lead_split_proposals", "items", "proposals"),
}


def _read(folder: Path, name: str, day: str) -> dict:
    data = json.loads((folder / f"{name}_{day}.json").read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(name)
    return data


def _radar_deduplicated(folder, day, proposals, applied):
    """用當輪收據核對去重。不能拿日後會變動的 lead 池當作當時的證明。"""
    receipt = _read(folder, "radar", day)
    summary = applied["summary"]
    accepted, rejected = receipt["accepted"], receipt["rejected"]
    if not isinstance(accepted, list) or not isinstance(rejected, list):
        raise ValueError("雷達明細格式錯誤")
    if (receipt["schema"] != radar.RECEIPT_SCHEMA or receipt["date"] != day
            or receipt["run_id"] != proposals["run_id"] or receipt["sessions"] != proposals["sessions"]
            or receipt["summary"] != summary or applied["rejected"] != rejected[:30]):
        raise ValueError("雷達收據與本輪不符")
    for counts in (summary, receipt["summary"]):
        if any(type(counts[k]) is not int or counts[k] < 0
               for k in ("proposed", "new", "rejected", *radar.REJECT_REASONS)):
            raise ValueError("雷達計數格式錯誤")
    reasons = Counter(row["reason"] for row in rejected)
    if (summary["proposed"] != len(proposals["items"]) or summary["new"] != len(accepted)
            or summary["rejected"] != len(rejected) or summary["proposed"] != len(accepted) + len(rejected)
            or reasons != Counter({k: summary[k] for k in radar.REJECT_REASONS})):
        raise ValueError("雷達筆數或拒收理由不符")
    if len(rejected) != reasons["duplicate"]:
        raise ValueError("雷達有去重以外的拒收")
    # 同批可能重複提議。與套用端共用正規化規則，逐筆核對網址、次數和線索編號。
    if any(not str(row.get("fact") or "").strip() for row in proposals["items"]):
        raise ValueError("雷達提議缺事實")
    proposed = Counter(leads.lead_id_for(row["url"]) for row in proposals["items"])
    searched = set()
    for url in proposals["search"]["urls"]:
        try:
            searched.add(leads.lead_id_for(url))
        except ValueError:
            continue  # 與 radar.apply 一致，無法解析的搜尋結果不能支持任何提議。
    if (not proposed.keys() <= searched or len({r["lead_id"] for r in accepted}) != len(accepted)
            or any(r["lead_id"] != leads.lead_id_for(r["url"]) for r in accepted + rejected)
            or Counter(r["lead_id"] for r in accepted + rejected) != proposed):
        raise ValueError("雷達網址或線索編號不符")
    return reasons["duplicate"]


def _task(folder, day, run, rows, index):
    step, integrity, apply = DAILY_STEPS[index:index + 3]
    task = step.llm_task
    row, check, applied = (rows.get(s.key, {}) for s in (step, integrity, apply))
    errors = []
    calls = row.get("calls", [])
    summary = applied.get("summary") or {}
    data = {"steps": [x.get("status") for x in (row, check, applied)],
            "calls": len(calls), "configured_model": row.get("configured_model"),
            "configured_effort": row.get("configured_effort"),
            "actual_models": sorted({c["model"] for c in calls if c.get("model")}),
            "usage_reported": sum(bool(c.get("usage")) for c in calls),
            "errors": errors, "apply": {k: v for k, v in summary.items() if type(v) is int}}
    if data["steps"] != ["ok"] * 3 or not summary:
        errors.append("提議、完整性或套用未完成")
    if row.get("executor") != "codex":
        errors.append("執行器不符")
    if (task != "radar" and summary.get("rejected")) or any(summary.get(k) for k in (
            "unanswered", "not_answered", "missing", "unsent", "quote_rejected",
            "url_not_in_search", "wrong_call", "not_searched")):
        errors.append("套用有拒收或缺漏")
    if calls and (not row.get("configured_model") or not row.get("configured_effort")
                  or row["configured_model"] != run.get("llm_model")
                  or row["configured_effort"] != run.get("llm_effort")):
        errors.append("模型或 effort 設定缺漏或不符")
    for n, call in enumerate(calls):
        # 舊版只在 step 留設定。新版逐次也留，兩處必須相符。
        if any(key in call and call[key] != row.get(key)
               for key in ("executor", "configured_model", "configured_effort")):
            errors.append(f"第 {n+1} 次執行設定矛盾")
        if (call.get("status") != "ok" or call.get("error") or call.get("violations")
                or call.get("exit") != 0 or call.get("permission_denials")
                or call.get("codex_policy") != {"profile": "daily", "web_search": task in SEARCH_TASKS}
                or not call.get("session_id") or not call.get("usage")):
            errors.append(f"第 {n+1} 次呼叫失敗或紀錄不完整")
    base, result, source_key, out_key = ARTIFACTS[task]
    batch = _read(folder, base + "_batch", day)
    try:
        proposals = _read(folder, result, day)
    except FileNotFoundError:
        # 失敗的回合通常不會產出提議。保留已取得的呼叫與套用狀態，以免只看到檔案不存在。
        errors.append("缺本輪提議檔")
        return data
    if any(x.get("run_id") != run["run_id"] or x.get("run_date") != day for x in (batch, proposals)):
        errors.append("批次或提議不屬於本輪")
    items, answers = batch[source_key], proposals[out_key]
    if not isinstance(items, list) or not isinstance(answers, list):
        raise ValueError("格式錯誤")
    data.update(input=len(items), proposed=len(answers), unsent=len(proposals.get("unsent", [])))
    if not items:
        data["empty"] = True
        if calls or answers or row.get("proposed") != 0:
            errors.append("空批次與執行紀錄矛盾")
    elif not calls or row.get("batch") != len(items) or row.get("proposed") != len(answers):
        errors.append("批次或提議筆數不符")
    if data["unsent"] or row.get("dropped_batches") or row.get("not_run_batches"):
        errors.append("有丟批或未執行")
    sessions = [c.get("session_id") for c in calls if c.get("status") == "ok"]
    if proposals.get("sessions") != sessions or len(set(sessions)) != len(sessions):
        errors.append("session 對不上")
    if task == "radar":
        try:
            data["deduplicated"] = _radar_deduplicated(folder, day, proposals, applied)
        except (OSError, KeyError, TypeError, AttributeError, json.JSONDecodeError):
            errors.append("雷達套用收據缺漏或毀損")
        except ValueError as exc:
            errors.append(str(exc))
    if task in SEARCH_TASKS:
        searches = proposals["search_calls"]
        if ([s.get("session_id") for s in searches] != sessions
                or any(not s.get("queries") or not s.get("searches")
                       or s.get("urls") != sorted(s["titles"]) for s in searches)
                or proposals.get("search") != merge_search_records(searches)
                or (calls and row.get("searches") != sum(s["searches"] for s in searches))):
            errors.append("逐次搜尋證據不符")
        if task == "poll" and [w for s in searches for w in s["items"]] != [i["watch_id"] for i in items]:
            errors.append("輪詢與等待配對不符")
    elif proposals.get("search_calls") or row.get("searches"):
        errors.append("非搜尋步驟出現搜尋")
    return data


def inspect_day(day: date, folder: Path = OUT_DIR) -> dict:
    stamp = day.isoformat()
    report = {"date": stamp, "status": "pending", "tasks": {}, "errors": [], "other_steps": {}}
    errors = report["errors"]
    try:
        run = _read(folder, "daily_run", stamp)
    except FileNotFoundError:
        return {**report, "reason": "尚無當日 Daily 紀錄"}
    except (OSError, ValueError) as exc:
        return {**report, "status": "failed", "errors": [type(exc).__name__]}
    report.update({k: run.get(k) for k in ("run_id", "started_at", "finished_at", "llm_executor",
                                          "llm_model", "llm_effort")})
    if (not isinstance(run.get("steps"), list) or not isinstance(run.get("schedule_check"), dict)
            or not isinstance(run.get("writer_lock") or {}, dict)):
        return {**report, "status": "failed", "errors": ["Daily 紀錄結構毀損"]}
    if run.get("date") != stamp or not run.get("run_id"):
        return {**report, "status": "failed", "errors": ["日期或 run_id 不符"]}
    if run.get("status") == "running" and not run.get("finished_at"):
        return {**report, "reason": "Daily 尚未收尾"}
    if (run.get("status") != "completed" or not run.get("finished_at") or run.get("pre_loop_error")
            or run.get("integrity_violation")
            or (run.get("schedule_check") or {}).get("status") != "match"
            or (run.get("writer_lock") or {}).get("acquired") is not True):
        errors.append("排程、鎖、完整性或收尾異常")
    if run.get("capability_violation"):
        errors.append("模型回合或工具事件未通過檢查")
    if run.get("llm_executor") != "codex":
        errors.append("非 Codex 正式輪")
    steps = run.get("steps") or []
    rows = {s["key"]: s for s in steps if isinstance(s, dict) and isinstance(s.get("key"), str)}
    if len(rows) != len(steps):
        errors.append("步驟重複或毀損")
    for index, step in enumerate(DAILY_STEPS):
        if step.kind == "llm":
            try:
                report["tasks"][step.llm_task] = _task(folder, stamp, run, rows, index)
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
                report["tasks"][step.llm_task] = {"errors": [f"執行證據缺漏或毀損 {type(exc).__name__}"]}
        elif step.kind not in ("integrity", "apply") and rows.get(step.key, {}).get("status") != "ok":
            report["other_steps"][step.key] = rows.get(step.key, {}).get("status", "missing")
    for name in ("heartbeat", "brief"):
        try:
            if not (folder / f"{name}_{stamp}.md").read_text(encoding="utf8").strip():
                errors.append(name + " 空檔")
        except (OSError, ValueError):
            errors.append(name + " 無法讀取")
    for name in ("brief_send", "drain_trigger", "drain_run"):
        try:
            rec = _read(folder, name, stamp)
            report[name] = rec.get("status") if rec.get("date") == stamp else "wrong_date"
            if name == "drain_run" and report[name] == "ok":
                report["drain_stopped_why"] = rec.get("stopped_why")
                # 命令摘要沒有參數。讀取成功不能抵銷遭拒的命令，也不能證明敘事已換版。
                commands = rec.get("commands")
                if commands is not None:
                    if not isinstance(commands, list) or any(not isinstance(c, dict) for c in commands):
                        raise ValueError("Drain 命令收據格式錯誤")
                    declined = [c for c in commands if c.get("status") == "declined"]
                    report["drain_declined"] = len(declined)
                    report["drain_brief_declined"] = sum(c.get("command") == "alpha brief" for c in declined)
            time_key = {"brief_send": "claimed_at", "drain_trigger": "at", "drain_run": "started_at"}[name]
            if datetime.fromisoformat(rec[time_key]) < datetime.fromisoformat(run["started_at"]):
                errors.append(name + " 收據早於本輪")
            if name == "brief_send" and report[name] == "sent" and not rec.get("finished_at"):
                errors.append("寄送缺完成時間")
        except FileNotFoundError:
            report[name] = "pending"
        except (OSError, KeyError, ValueError, TypeError):
            report[name] = "invalid"
    if not any(t.get("calls") for t in report["tasks"].values()):
        errors.append("沒有可驗收的模型呼叫")
    if errors or any(t["errors"] for t in report["tasks"].values()):
        report["status"] = "failed"
    elif report["brief_send"] in ("pending", "sending"):
        report["status"] = "pending"
    elif (report["other_steps"] or report["brief_send"] != "sent" or report["drain_trigger"] != "triggered"
          or report["drain_run"] not in ("ok", "running") or report.get("drain_stopped_why") == "error"
          or report.get("drain_declined")
          or any(t.get("empty") for t in report["tasks"].values())):
        report["status"] = "review"
    else:
        report["status"] = "ok"
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date", required=True, type=date.fromisoformat)
    args = parser.parse_args(argv)
    result = inspect_day(args.date)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return {"ok": 0, "pending": 2, "review": 3}.get(result["status"], 1)


if __name__ == "__main__":
    raise SystemExit(main())

"""指定日期 Daily 的唯讀驗收。核對當日收據與線索帳，不啟動執行器、不寄送、不補跑。"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import date, datetime
import json
from pathlib import Path

from crons.daily_task import DAILY_STEPS, OUT_DIR
from crons.codex_step import SEARCH_TASKS
from crons.llm_step import merge_search_records
from crons.scheduled_drain import unfinished_file_warning
from engine_b import intake_review, leads, priority, radar
from engine_b.history_review import digest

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


def _radar_run(receipt, day, proposals, batch, *, folder=None):
    """先用逐輪明細重建全日收據。完成後，只有本輪的增量可以與本輪提議核對。"""
    if not any(k in receipt for k in ("earlier_runs", "run_summary", "run_rejected", "input_digest")):
        return receipt  # 舊版只有單輪
    if receipt["input_digest"] != digest([proposals, batch]) or not isinstance(receipt["earlier_runs"], list):
        raise ValueError("雷達輸入版本不符")
    from engine_b.radar_gaps import validate_round
    prior = None
    seen, total, accepted, rejected, queries = set(), {}, [], [], []
    for part in [*receipt["earlier_runs"], receipt]:
        if (part["date"] != day or part["schema"] != radar.RECEIPT_SCHEMA or not part["run_id"]
                or part["run_id"] in seen or not isinstance(part["accepted"], list)
                or not isinstance(part["rejected"], list) or not isinstance(part["queries"], list)):
            raise ValueError("雷達各輪日期、編號或明細不符")
        # 當日第一次可能是舊版。它的全日數亦為該輪數。
        if not seen and "input_digest" not in part:
            current, declined = part["summary"], part["rejected"]
        else:
            current, declined = part["run_summary"], part["run_rejected"]
        n = len(accepted)
        added = part["accepted"][n:]
        words = part["queries"][len(queries):]
        if (not isinstance(declined, list) or part["accepted"][:n] != accepted
                or part["rejected"] != rejected + declined or part["queries"] != queries + words
                or any(type(current[k]) is not int or current[k] < 0
                       for k in ("new", "rejected", "proposed", "queries", *radar.REJECT_REASONS))
                or current["new"] != len(added) or current["rejected"] != len(declined)
                or current["proposed"] != len(added) + len(declined)
                or any(current["new_" + k] != sum(r["scope"] == k for r in added) for k in radar.SCOPES)
                or Counter(r["reason"] for r in declined) != Counter({k: current[k] for k in radar.REJECT_REASONS})
                or current["queries"] != len(words)):
            raise ValueError("雷達逐輪明細與計數不符")
        validate_round(folder, part, prior, proposals if part is receipt else None)
        prior = part
        seen.add(part["run_id"])
        total = radar.day_summary(total, current)
        accepted, rejected, queries = part["accepted"], part["rejected"], part["queries"]
        langs = [radar.query_language(q) for q in queries]
        if (digest(total) != digest(part["summary"]) or part["query_languages"] != langs
                or total["query_languages"] != {k: langs.count(k) for k in radar.QUERY_LANGUAGES}
                or len({r["lead_id"] for r in accepted}) != len(accepted)
                or any(r["lead_id"] != leads.lead_id_for(r["url"]) for r in added)
                or any(r["lead_id"] != leads.lead_id_for(r["url"]) for r in declined
                       if r["reason"] == "duplicate" or "lead_id" in r)):
            raise ValueError("雷達全日收據與各輪不符")
    # 早先各輪只有日收據，本輪還能與搜尋原檔逐字對照。
    if words != [str(q) for q in proposals["search"].get("queries") or ()]:
        raise ValueError("雷達本輪搜尋字不符")
    return dict(receipt, accepted=added, rejected=declined, summary=current)


def _radar_deduplicated(folder, day, proposals, batch, applied):
    """用當輪收據核對去重。不能拿日後會變動的 lead 池當作當時的證明。"""
    issued = _read(folder, "radar", day)
    summary = applied["summary"]
    if "candidate_digest" in summary:
        from engine_b.radar_gaps import FLOW, candidate_digest
        if issued.get("candidate_schema") != FLOW or candidate_digest(issued) != summary["candidate_digest"]:
            raise ValueError("雷達收據與本輪補查依據不符")
    receipt = _radar_run(issued, day, proposals, batch, folder=folder)
    accepted, rejected = receipt["accepted"], receipt["rejected"]
    if not isinstance(accepted, list) or not isinstance(rejected, list):
        raise ValueError("雷達明細格式錯誤")
    if (receipt["schema"] != radar.RECEIPT_SCHEMA or receipt["date"] != day
            or receipt["run_id"] != proposals["run_id"] or receipt["sessions"] != proposals["sessions"]
            or digest(receipt["summary"]) != digest(summary) or applied["rejected"] != rejected[:30]):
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


def _triage_handoff(items, proposals, applied):
    """07b 的拒收只有明確交回補讀的待判件可以由 Drain 補齊。"""
    summary, rejected = applied["summary"], applied["rejected"]
    sent = {row["lead_id"]: row for row in items}
    answers = {row["lead_id"]: row for row in proposals["items"]}
    ids = {row["lead_id"] for row in rejected}
    if (not isinstance(rejected, list) or not ids or len(ids) != len(rejected)
            or len(items) != len(sent) or len(answers) != len(proposals["items"])
            or sent.keys() != answers.keys() or not ids <= sent.keys()
            or any(type(n) is not int or n < 0 for n in (
                summary["processed"], summary["pass"], summary["filter"], summary["rejected"],
                summary["not_answered"], summary.get("recalled", 0)))
            or summary["rejected"] != len(ids) or summary["processed"] != summary["pass"] + summary["filter"]
            or summary.get("recalled", 0) != sum("recall_input" in row for row in items)
            or summary["processed"] + len(ids) + summary.get("recalled", 0) != len(items)):
        raise ValueError("初篩補分筆數或編號不符")
    owners = [(key, call["batch"], call["decided_by"])
              for call in proposals["triage_calls"] for key in call["items"]]
    if Counter(key for key, _, _ in owners) != Counter(sent.keys()):
        raise ValueError("初篩補分與分批收據不符")
    for row in rejected:
        key = row["lead_id"]
        original, answer = sent[key], answers[key]
        reason = intake_review.need_review(original, original, answer, {"leads": sent})
        if (not key or original.get("status") != "pending" or "recall_input" in original
                or type(answer.get("triage_batch")) is not int or not answer.get("decided_by")
                or (key, answer["triage_batch"], answer["decided_by"]) not in owners
                or answer.get("filter_kind") not in ("irrelevant", "opinion", "duplicate", "unreadable")
                or answer.get("decision") != "no_go" or not reason
                or row["reason"] != f"留待同輪研究補分：{reason}"):
            raise ValueError("初篩有補分以外的拒收")
    return sorted(ids)


def _check_handoff(ids, trigger, drain, run, path):
    """補分必須在同輪排程持鎖期間有正式裁決。日後重排時核對留下的歷史收據。"""
    start, end = (datetime.fromisoformat(drain[k]) for k in ("started_at", "finished_at"))
    lock = drain["writer_lock"]
    held = datetime.fromisoformat(lock["acquired_at"])
    at = datetime.fromisoformat(trigger["at"])
    if (drain["by"] != "scheduled" or lock.get("released") is not True
            or not datetime.fromisoformat(run["started_at"]) <= at <= datetime.fromisoformat(run["finished_at"])
            or not at <= start <= held < end <= datetime.fromisoformat(lock["released_at"])
            or held.tzinfo is None):
        raise ValueError("初篩補分與排程時段不符")
    records = leads.load(path)["leads"]
    counts, missing = Counter(), []
    for key in ids:
        lead = records.get(key) or {}
        found = []
        for entry in [*(lead.get("triage_history") or []), lead]:
            decision = entry.get("triage")
            if decision and held <= datetime.fromisoformat(decision["decided_at"]) <= end:
                found.append(decision)
        if lead.get("lead_id") != key or len(found) != 1:
            missing.append(key)
            continue
        receipt = found[0]
        choice = receipt["decision"]
        classification = receipt.get("classification")
        if (choice not in ("go", "no_go") or not isinstance(receipt.get("reason"), str) or not receipt["reason"].strip()
                or type(receipt.get("tier")) is not int or receipt["tier"] not in range(1, 5)
                or (choice == "no_go" and classification is not None)):
            raise ValueError("初篩補分裁決不完整")
        if choice == "go":
            priority.validate_classification(classification, require_receipt=True)
            if (classification["classified_by"] not in leads.CLASSIFIED_BY
                    or not datetime.fromisoformat(receipt["decided_at"]) <= datetime.fromisoformat(
                        classification["classified_at"]) <= end):
                raise ValueError("初篩補分類別收據與排程不符")
        counts[choice] += 1
    return {"deferred": len(ids), "go": counts["go"], "no_go": counts["no_go"], "missing": missing}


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
    if (task not in ("radar", "triage") and summary.get("rejected")) or any(summary.get(k) for k in (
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
    if task == "triage" and (summary.get("rejected") or applied.get("rejected")):
        try:
            data["deferred_ids"] = _triage_handoff(items, proposals, applied)
        except (KeyError, TypeError, AttributeError, ValueError):
            errors.append("初篩有真正拒收或補分明細不符")
    if task == "radar":
        try:
            data["deduplicated"] = _radar_deduplicated(folder, day, proposals, batch, applied)
        except (OSError, KeyError, TypeError, AttributeError, OverflowError, json.JSONDecodeError):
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


def _delivery(folder, stamp, send, run_id, errors):
    """寄件狀態照錄，另核實際可讀的版本。未封存的明細不能算成零筆。"""
    from crons import early_cards

    result = dict(text_verified=False, parts=None, cards=None, research=None)
    try:
        text = early_cards.sent_text(folder, stamp, send)
    except ValueError:
        errors.append("實寄短版與完整分段收據未對上")
        return result
    result.update(text_verified=True, parts=send["receipt"]["sent_parts"])
    # 舊版短報沒有提供薄卡或查核明細，驗收範圍只到實寄文字。
    if not send.get("early_cards_digest") and "**A 軌薄卡**" not in text and "**本輪查核**" not in text:
        return result
    batch = early_cards.read(folder, stamp, text, send=send)
    if batch.get("error"):
        errors.append(batch["error"])
        return result
    if "cards" in batch:
        result["cards"] = len(batch["cards"])
    if batch.get("research_error"):
        errors.append(batch["research_error"])
    elif "research" in batch:
        if batch.get("run_id") != run_id:
            errors.append("實寄查核明細未對上本輪 Daily")
        else:
            result["research"] = sum(len(group) for group in batch["research"])
    return result


def _review_reasons(report):
    """沿用原收據標明待複查之處。空批不能證明上游沒有漏件。"""
    reasons = [f"{key} 狀態為 {status}" for key, status in report["other_steps"].items()]
    if report["brief_send"] != "sent":
        reasons.append("短版未核到成功送達")
    if report["drain_trigger"] != "triggered":
        reasons.append("未核到排程研究已觸發")
    if report["drain_run"] not in ("ok", "running"):
        reasons.append("研究執行紀錄未通過")
    if report.get("drain_stopped_why") == "error":
        reasons.append("研究回報因錯誤停止")
    if report.get("drain_declined"):
        reasons.append(f"研究有 {report['drain_declined']} 次命令遭拒")
    if report.get("drain_file_warning"):
        reasons.append(report["drain_file_warning"])
    for step in DAILY_STEPS:
        task = report["tasks"].get(step.llm_task, {})
        if not task.get("empty"):
            continue
        detail = f"{step.label} 批次為空，本輪未驗到模型呼叫"
        if step.llm_task == "prescreen":
            for key, name in (("no_fetcher", "無取件方法"), ("no_text", "未取到全文"),
                              ("fetch_time_limit", "超過取件時間")):
                if count := task["apply"].get(key):
                    detail += f"，{name} {count}"
        reasons.append(detail)
    return reasons


def inspect_day(day: date, folder: Path = OUT_DIR, *, leads_path: Path | None = None) -> dict:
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
    receipts = {}
    for name in ("brief_send", "drain_trigger", "drain_run"):
        try:
            rec = _read(folder, name, stamp)
            receipts[name] = rec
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
            elif name == "drain_run" and report[name] not in ("wrong_date", "skipped", "running"):
                if warning := unfinished_file_warning(rec):
                    report["drain_file_warning"] = warning
            if name == "brief_send" and report[name] == "sent" and not rec.get("finished_at"):
                errors.append("寄送缺完成時間")
        except FileNotFoundError:
            report[name] = "pending"
        except (OSError, KeyError, ValueError, TypeError):
            report[name] = "invalid"
    if report["brief_send"] == "sent":
        report["delivery"] = _delivery(folder, stamp, receipts["brief_send"], run["run_id"], errors)
    triage = report["tasks"].get("triage", {})
    ids = triage.pop("deferred_ids", [])
    waiting = False
    if ids:
        triage["handoff"] = {"deferred": len(ids)}
        # 同輪逐筆有收據與整輪成功分開檢查。失敗不翻成通過，也不把原件覆蓋說成漏讀。
        if report["drain_trigger"] == "triggered" and report["drain_run"] in ("ok", "failed"):
            try:
                if leads_path is None and folder != OUT_DIR:
                    raise ValueError("驗收副本須指定線索帳")
                triage["handoff"] = _check_handoff(ids, receipts["drain_trigger"], receipts["drain_run"],
                                                   run, leads_path or leads.DEFAULT_LEADS_PATH)
                if triage["handoff"]["missing"]:
                    triage["errors"].append("同輪補分缺件或裁決重複")
                if report["drain_run"] != "ok":
                    triage["errors"].append("逐筆補分已另核，整輪收尾未通過")
            except (OSError, KeyError, TypeError, AttributeError, ValueError, priority.ClassificationVocabularyError):
                triage["errors"].append("同輪補分收據缺漏或毀損")
        elif report["drain_run"] == "running" and report["drain_trigger"] == "triggered":
            waiting = True
        elif report["drain_run"] == "pending" and report["brief_send"] == "pending":
            waiting = True
        else:
            triage["errors"].append("未取得同輪研究補分紀錄")
    if not any(t.get("calls") for t in report["tasks"].values()):
        errors.append("沒有可驗收的模型呼叫")
    if errors or any(t["errors"] for t in report["tasks"].values()):
        report["status"] = "failed"
    elif waiting or report["brief_send"] in ("pending", "sending"):
        report["status"] = "pending"
    elif reasons := _review_reasons(report):
        report["status"] = "review"
        report["review_reasons"] = reasons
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
